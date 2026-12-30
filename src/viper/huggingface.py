"""Store sealed VIPER revisions in Hugging Face repositories."""

from __future__ import annotations

import hashlib
import logging
import os
import time
from collections.abc import Callable, Generator, Iterator, Mapping
from contextlib import contextmanager
from functools import lru_cache, wraps
from io import BytesIO
from pathlib import Path
from threading import get_ident
from typing import Concatenate, Literal

import huggingface_hub
from huggingface_hub import (
    CommitOperationAdd,
    HfApi,
    constants,
    get_session,
    hf_hub_download,
    hf_hub_url,
    hf_raise_for_status,
)
from huggingface_hub.errors import HfHubHTTPError, RepositoryNotFoundError
from huggingface_hub.hf_api import RepoFile
from huggingface_hub.utils import build_hf_headers
from huggingface_hub.utils import httpx as hub_http

from ._cloud import (
    CloudRateLimitError,
    PublicationSource,
    RevisionManifest,
    ViperCloudDestination,
    ViperCloudError,
    ViperCloudProvider,
    canonical_json_bytes,
    discovery_root,
    resolve_publication_source,
    restore_path,
)
from ._hf_publication import check_inventory, check_layout, check_target
from ._schema import SHA256, RelPath, validate_repo_rel_path
from ._storage_locks import file_lock
from .references import (
    CloudFileRef,
    CloudStageResultSnapshotRef,
    HuggingFaceStageResultSnapshotRef,
    SnapshotFileRef,
    StoredFile,
    is_huggingface_file,
    snapshot_for,
    snapshot_location,
)
from .repository import resolve_path

_MANIFEST_PATH: RelPath = "manifest.json"


def configure_hub_network(connections: int) -> None:
    """Limit the shared Hugging Face client's connection pool."""

    def make_client() -> hub_http.Client:
        """Build the client when the Hub first requests a session."""
        return hub_http.Client(
            limits=hub_http.Limits(
                max_connections=connections,
                max_keepalive_connections=connections,
                keepalive_expiry=120,
            ),
            timeout=hub_http.Timeout(120, connect=20),
            follow_redirects=True,
        )

    huggingface_hub.set_client_factory(make_client)


@lru_cache(maxsize=1)
def _configure_transfer_network(connections: int) -> None:
    """Configure the shared Hub pool once for the current transfer limit."""
    if not constants.HF_HUB_DISABLE_XET:
        raise ViperCloudError("copy process requires HF_HUB_DISABLE_XET=1")
    configure_hub_network(connections)


def _retry_after(response: hub_http.Response) -> float:
    """Use the server's numeric Retry-After or the existing conservative default."""
    value = response.headers.get("Retry-After", "").strip()
    return float(int(value) + 1 if value.isdigit() else 3601)


def _hub_failure(message: str, error: Exception) -> ViperCloudError:
    """Preserve the SDK cause while classifying quota delays for the queue."""
    if isinstance(error, HfHubHTTPError) and error.response.status_code == 429:
        return CloudRateLimitError(message, _retry_after(error.response))
    return ViperCloudError(message)


@contextmanager
def _translate_rate_limits(wait: bool) -> Generator[None]:
    """Interrupt the SDK's HTTP backoff before it sleeps on the worker."""
    caller = get_ident()

    def defer(response: hub_http.Response) -> None:
        if response.status_code == 429 and get_ident() == caller:
            raise CloudRateLimitError("Hugging Face rate limit", _retry_after(response))

    # The Hub shares its client across threads. Intercept only this request
    # thread, and leave ordinary interactive callers' retry behavior intact.
    hooks = None if wait else get_session().event_hooks["response"]
    if hooks is not None:
        hooks.append(defer)
    try:
        yield
    except HfHubHTTPError as error:
        if error.response.status_code != 429:
            raise
        raise _hub_failure("Hugging Face rate limit", error) from error
    finally:
        if hooks is not None:
            hooks.remove(defer)


def _hub_call[**P, T](
    method: Callable[Concatenate[HuggingFaceProvider, P], T],
) -> Callable[Concatenate[HuggingFaceProvider, P], T]:
    """Apply the provider's quota policy throughout a synchronous Hub call."""

    @wraps(method)
    def call(self: HuggingFaceProvider, *args: P.args, **kwargs: P.kwargs) -> T:
        with _translate_rate_limits(self.wait_for_rate_limit):
            return method(self, *args, **kwargs)

    return call


@contextmanager
def _stream_hub_file(url: str, headers: dict[str, str]) -> Generator[Iterator[bytes]]:
    """Stream a Hub file in 1 MiB chunks and close the response on exit."""
    with get_session().stream(
        "GET",
        url,
        headers=headers,
        follow_redirects=True,
        timeout=120,
    ) as response:
        hf_raise_for_status(response)
        yield response.iter_bytes(1024 * 1024)


def _serialized[**P, T](
    method: Callable[Concatenate[HuggingFaceProvider, P], T],
) -> Callable[Concatenate[HuggingFaceProvider, P], T]:
    """Share one lock for payloads, discovery and creation across worker processes."""

    @wraps(method)
    def write(self: HuggingFaceProvider, *args: P.args, **kwargs: P.kwargs) -> T:
        # A regional worker must not fall back to the interactive Hub login
        # when its launcher supplied a target but credential injection failed.
        approved = os.environ.get("VIPER_HF_REPOSITORY")
        if approved is not None and self._approved != approved:
            raise ViperCloudError("Missing or conflicting public dataset approval")
        key = hashlib.sha256(f"{self.repo_type}/{self.repository}".encode()).hexdigest()
        path = resolve_path(self.root, f".viper/locks/hf/{key}.lock", operation="write")
        path.parent.mkdir(parents=True, exist_ok=True)
        with file_lock(path):
            return method(self, *args, **kwargs)

    return write


class HuggingFaceProvider(ViperCloudProvider):
    """Store each sealed revision as one immutable Hugging Face commit."""

    def __init__(
        self,
        root: Path,
        repository: str,
        repo_type: Literal["model", "dataset", "space"],
        *,
        api: HfApi | None = None,
        token: str | None = None,
        approved_repository: str | None = None,
    ) -> None:
        """Bind publication to one repository.

        Regional workers pass both the independently approved owner/dataset
        and its scoped Secret Manager token. Omit both for interactive use.
        """
        super().__init__(root)
        if repo_type not in {"model", "dataset", "space"}:
            raise ValueError("Hugging Face repo_type is invalid")
        self.repository = repository
        self.repo_type: Literal["model", "dataset", "space"] = repo_type
        self._approved = approved_repository
        self.portable_discovery = approved_repository is not None
        if approved_repository is not None or token is not None:
            check_target(repository, repo_type, approved_repository)
            if (
                not isinstance(token, str)
                or not token.strip()
                or token != token.strip()
            ):
                raise ViperCloudError("An explicit repository token is required")
            if constants.ENDPOINT != "https://huggingface.co" or (
                api is not None
                and getattr(api, "endpoint", constants.ENDPOINT) != constants.ENDPOINT
            ):
                raise ViperCloudError("Unexpected public Hugging Face endpoint")
        self.api = api if api is not None else HfApi(token=token)
        if api is not None and token is not None:
            if getattr(api, "token", None) not in (None, token):
                raise ViperCloudError("Conflicting Hugging Face credentials")
            api.token = token
        self.stream_files = False
        self.wait_for_rate_limit = approved_repository is None
        self.cache_dir: Path | None = None
        self.upload_threads = 5 if approved_repository is None else 1
        self._manifest_cache: dict[str, RevisionManifest] = {}

    def configure_fetch(
        self, *, cache_dir: Path | None = None, stream: bool = False
    ) -> None:
        """Select the scoped cache or direct streaming for verified reads."""
        if cache_dir is not None:
            self.cache_dir = cache_dir
        if stream:
            self.stream_files = True

    def configure_offload(self) -> None:
        """Stream uploads and return quota delays to the durable queue."""
        self.configure_fetch(stream=True)
        self.wait_for_rate_limit = False

    def configure_transfer(self, cache_dir: Path, connections: int) -> None:
        """Keep the Hub cache in the copy's workspace and limit upload concurrency."""
        _configure_transfer_network(connections)
        self.configure_fetch(cache_dir=cache_dir, stream=True)
        self.upload_threads = 1
        self.wait_for_rate_limit = False

    @property
    def _api_repo_type(self) -> Literal["dataset", "space"] | None:
        """Return the repository type expected by huggingface_hub."""
        return None if self.repo_type == "model" else self.repo_type

    def preflight(self, files: tuple[SnapshotFileRef, ...]) -> None:
        """Check managed inventory before the journal requests a first head."""
        if self._approved is not None:
            check_target(self.repository, self.repo_type, self._approved)
            check_inventory(files)

    @_serialized
    @_hub_call
    def publish_revision(
        self,
        *,
        destination: ViperCloudDestination,
        revision: SHA256,
        sources: Mapping[RelPath, PublicationSource],
        files: tuple[SnapshotFileRef, ...],
        parent_commit: str | None = None,
    ) -> HuggingFaceStageResultSnapshotRef:
        """Commit payloads and their seal manifest as one repository revision."""
        self.preflight(files)
        if self._approved is not None and not parent_commit:
            raise ViperCloudError("Missing journaled Hugging Face parent")
        manifest = RevisionManifest(
            owner=destination.owner,
            workspace=destination.workspace,
            revision=revision,
            files=files,
        )
        if self._approved is not None and tuple(sorted(sources)) != tuple(
            file.path for file in files
        ):
            raise ViperCloudError("Publication sources differ from inventory")
        operations = [
            CommitOperationAdd(
                path_in_repo=f"files/{path}",
                path_or_fileobj=resolve_publication_source(self.root, source),
            )
            for path, source in sorted(sources.items())
        ]
        operations.append(
            CommitOperationAdd(
                path_in_repo=_MANIFEST_PATH,
                path_or_fileobj=canonical_json_bytes(manifest),
            )
        )
        if self._approved is not None:
            for op, file in zip(operations[:-1], files, strict=True):
                if (op.upload_info.size, op.upload_info.sha256.hex()) != (
                    file.bytes,
                    file.sha256,
                ):
                    raise ViperCloudError("Publication bytes differ from inventory")
            self._head(tuple(op.path_in_repo for op in operations))
        elif parent_commit is None:
            self.api.create_repo(
                repo_id=self.repository, repo_type=self._api_repo_type, exist_ok=True
            )
        attempt = 0
        while True:
            try:
                commit = self.api.create_commit(
                    repo_id=self.repository,
                    repo_type=self._api_repo_type,
                    operations=operations,
                    commit_message=f"Publish VIPER revision {revision}",
                    num_threads=self.upload_threads,
                    parent_commit=parent_commit,
                )
                break
            except HfHubHTTPError as error:
                if (
                    error.response.status_code != 429
                    or attempt == 3
                    or not self.wait_for_rate_limit
                ):
                    raise
                attempt += 1
                # A 429 rejects the write; lost responses still reach the journal.
                delay = _retry_after(error.response)
                logging.getLogger(__name__).warning(
                    "Hub rejected commit for %s with HTTP 429; retrying in %ss",
                    self.repository,
                    delay,
                )
                time.sleep(delay)
        return HuggingFaceStageResultSnapshotRef(
            repository=self.repository,
            commit=commit.oid,
            repo_type=self.repo_type,
        )

    @_serialized
    @_hub_call
    def publication_head(self) -> str:
        """Create the repository if needed and return its current commit."""
        if self._approved is not None:
            try:
                return self._head()
            except RepositoryNotFoundError as error:
                if error.response.status_code != 404:
                    raise
            self.api.create_repo(
                repo_id=self.repository,
                repo_type="dataset",
                private=False,
                exist_ok=False,
            )
            return self._head()
        self.api.create_repo(
            repo_id=self.repository,
            repo_type=self._api_repo_type,
            exist_ok=True,
        )
        return self._head()

    def _head(self, additions: tuple[str, ...] = ()) -> str:
        """Return the repository's current commit."""
        if self._approved is not None:
            check_target(self.repository, self.repo_type, self._approved)
        info = self.api.repo_info(self.repository, repo_type=self._api_repo_type)
        if self._approved is not None:
            owner = self.repository.split("/")[0]
            if (
                getattr(info, "id", None) != self.repository
                or getattr(info, "author", None) not in (None, owner)
                or info.private is not False
                or getattr(info, "gated", False)
                or getattr(info, "disabled", False)
            ):
                raise ViperCloudError(
                    "Expected the approved public Hugging Face dataset"
                )
            if additions:
                siblings = getattr(info, "siblings", None)
                if siblings is None:
                    raise ViperCloudError(
                        "Hugging Face repository inventory unavailable"
                    )
                check_layout([*(entry.rfilename for entry in siblings), *additions])
        head = info.sha
        if head is None:
            raise ViperCloudError("destination commit is unavailable")
        return head

    def _read_discovery_at(self, key: RelPath, head: str) -> bytes | None:
        """Read a discovery record at the specified commit."""
        entries = self.api.get_paths_info(
            self.repository, key, revision=head, repo_type=self._api_repo_type
        )
        if not entries:
            return None
        if (
            len(entries) != 1
            or not isinstance(entries[0], RepoFile)
            or entries[0].path != key
        ):
            raise ViperCloudError("Hugging Face discovery address is not a file")
        location = StoredFile(
            snapshot=HuggingFaceStageResultSnapshotRef(
                repository=self.repository, repo_type=self.repo_type, commit=head
            ),
            path=key,
        )
        return self._download(location).read_bytes()

    @_serialized
    @_hub_call
    def write_discovery(
        self, destination: ViperCloudDestination, path: RelPath, raw: bytes
    ) -> None:
        """Create a record or check the existing bytes."""
        key = f"viper/{discovery_root(destination)}/{validate_repo_rel_path(path)}"
        head = self._head((key,))
        for attempt in range(3):
            existing = self._read_discovery_at(key, head)
            if existing is not None:
                if existing != raw:
                    raise ViperCloudError(
                        "Hugging Face discovery record contains different bytes"
                    )
                return
            try:
                self.api.create_commit(
                    repo_id=self.repository,
                    repo_type=self._api_repo_type,
                    operations=[
                        CommitOperationAdd(path_in_repo=key, path_or_fileobj=raw)
                    ],
                    commit_message=f"Register VIPER discovery {path}",
                    parent_commit=head,
                )
                return
            except HfHubHTTPError as error:
                if error.response.status_code not in {409, 412} or attempt == 2:
                    raise
                head = self._head((key,))

    @_hub_call
    def read_discovery(
        self, destination: ViperCloudDestination, path: RelPath
    ) -> bytes | None:
        """Read a discovery record at the current commit."""
        key = f"viper/{discovery_root(destination)}/{validate_repo_rel_path(path)}"
        return self._read_discovery_at(key, self._head())

    def iter_discovery(
        self, destination: ViperCloudDestination, prefix: RelPath
    ) -> Iterator[RelPath]:
        """List discovery keys at one commit."""
        with _translate_rate_limits(self.wait_for_rate_limit):
            root = f"viper/{discovery_root(destination)}/"
            directory = f"{root}{validate_repo_rel_path(prefix)}"
            head = self._head()
            entries = self.api.get_paths_info(
                self.repository, directory, revision=head, repo_type=self._api_repo_type
            )
            if not entries:
                return
            for entry in self.api.list_repo_tree(
                self.repository,
                path_in_repo=directory,
                recursive=True,
                revision=head,
                repo_type=self._api_repo_type,
            ):
                if isinstance(entry, RepoFile):
                    if not entry.path.startswith(f"{directory}/"):
                        raise ViperCloudError(
                            "Hugging Face discovery listing escaped its prefix"
                        )
                    yield validate_repo_rel_path(entry.path.removeprefix(root))

    @_hub_call
    def recover_publication(
        self,
        expected: RevisionManifest,
        previous_head: str | None,
        *,
        head: str | None = None,
    ) -> HuggingFaceStageResultSnapshotRef | None:
        """Find the exact committed files after a lost upload response."""
        if previous_head is None:
            raise ViperCloudError("publication journal differs")
        self.preflight(expected.files)
        if self._approved is not None and head is None:
            head = self._head()
        found = []
        reached_previous = False
        commits = self.api.list_repo_commits(
            self.repository, repo_type=self._api_repo_type, revision=head
        )
        if head is not None and (not commits or commits[0].commit_id != head):
            raise ViperCloudError("remote publication outcome is unresolved")
        for commit in commits:
            if commit.commit_id == previous_head:
                reached_previous = True
                break
            if commit.title != f"Publish VIPER revision {expected.revision}":
                continue
            snapshot = HuggingFaceStageResultSnapshotRef(
                repository=self.repository,
                repo_type=self.repo_type,
                commit=commit.commit_id,
            )
            manifest = self.read_manifest(snapshot)
            if manifest == expected:
                found.append(snapshot)
        if not reached_previous or len(found) > 1:
            raise ViperCloudError("remote publication outcome is unresolved")
        return found[0] if found else None

    @_hub_call
    def _download(
        self, location: StoredFile[HuggingFaceStageResultSnapshotRef]
    ) -> Path:
        """Resolve one exact Hub file into the verified Hub cache."""
        try:
            downloaded = hf_hub_download(
                repo_id=location.snapshot.repository,
                filename=location.path,
                repo_type=None
                if location.snapshot.repo_type == "model"
                else location.snapshot.repo_type,
                revision=location.snapshot.commit,
                cache_dir=self.cache_dir,
                token=self.api.token,
            )
            return Path(downloaded)
        except (OSError, ValueError, hub_http.HTTPError) as error:
            raise _hub_failure(
                "Hugging Face could not retrieve the referenced file", error
            ) from error

    def _member(
        self, location: StoredFile[HuggingFaceStageResultSnapshotRef]
    ) -> SnapshotFileRef:
        if (
            location.snapshot.repository != self.repository
            or location.snapshot.repo_type != self.repo_type
        ):
            raise ViperCloudError("Hugging Face file belongs to another repository")
        manifest = self.read_manifest(snapshot_for(location))
        for member in manifest.files:
            if member.path == location.path:
                return member
        raise ViperCloudError("Hugging Face sealed revision has no requested file")

    def fetch(self, location: CloudFileRef) -> bytes:
        """Read and verify a member of the sealed Hugging Face revision."""
        output = BytesIO()
        self._transfer(location, None, output.write)
        return output.getvalue()

    @_hub_call
    def file_version(self, reference: CloudFileRef) -> str | None:
        """Confirm the file exists at its pinned commit without reading its bytes."""
        if not is_huggingface_file(reference):
            raise TypeError("HuggingFaceProvider requires a Hub member")
        if (
            reference.snapshot.repository != self.repository
            or reference.snapshot.repo_type != self.repo_type
        ):
            raise ViperCloudError("Hugging Face file belongs to another repository")
        path = f"files/{reference.path}"
        try:
            entries = self.api.get_paths_info(
                self.repository,
                path,
                revision=reference.snapshot.commit,
                repo_type=self._api_repo_type,
            )
        except HfHubHTTPError as error:
            if error.response.status_code == 404:
                return None
            raise _hub_failure("Hugging Face metadata lookup failed", error) from error
        if (
            len(entries) != 1
            or not isinstance(entries[0], RepoFile)
            or entries[0].path != path
        ):
            return None
        return reference.snapshot.commit

    def verify_file(self, reference: CloudFileRef, identity: SnapshotFileRef) -> str:
        """Check the complete sealed identity without retaining file bytes."""
        return self._transfer(reference, identity)

    @contextmanager
    def _chunks(
        self, location: StoredFile[HuggingFaceStageResultSnapshotRef]
    ) -> Generator[Iterator[bytes]]:
        """Read chunks from the Hub or its pinned cache."""
        path = f"files/{location.path}"
        if self.stream_files:
            url = hf_hub_url(
                self.repository,
                path,
                repo_type=self._api_repo_type,
                revision=location.snapshot.commit,
            )
            with _stream_hub_file(
                url, build_hf_headers(token=self.api.token)
            ) as chunks:
                yield chunks
        else:
            with self._download(location.model_copy(update={"path": path})).open(
                "rb"
            ) as stream:
                yield iter(lambda: stream.read(1024 * 1024), b"")

    def _transfer(
        self,
        location: CloudFileRef,
        identity: SnapshotFileRef | None,
        write: Callable[[bytes], object] | None = None,
    ) -> str:
        """Validate and stream a sealed file to an optional sink."""
        if not is_huggingface_file(location):
            raise TypeError("HuggingFaceProvider requires a Hub member")
        member = self._member(location)
        if identity is not None and identity != member:
            raise ViperCloudError("cloud file identity changed")
        digest = hashlib.sha256()
        size = 0
        try:
            with self._chunks(location) as chunks:
                for chunk in chunks:
                    size += len(chunk)
                    if size > member.bytes:
                        raise ViperCloudError(
                            "Hugging Face file exceeds its recorded size"
                        )
                    digest.update(chunk)
                    if write is not None:
                        write(chunk)
        except hub_http.HTTPError as error:
            raise _hub_failure("Hugging Face restore failed", error) from error
        if size != member.bytes or digest.hexdigest() != member.sha256:
            raise ViperCloudError("Hugging Face file identity changed")
        return location.snapshot.commit

    def fetch_to_path(
        self, location: CloudFileRef, identity: SnapshotFileRef, destination: Path
    ) -> Path:
        """Materialize a verified file atomically beneath the workspace."""
        with restore_path(self.root, destination) as (target, temporary):
            with temporary.open("wb") as stream:
                self._transfer(location, identity, stream.write)
                stream.flush()
                os.fsync(stream.fileno())
        return target

    def read_manifest(self, snapshot: CloudStageResultSnapshotRef) -> RevisionManifest:
        """Read the file list and owner saved in a snapshot."""
        if not isinstance(snapshot, HuggingFaceStageResultSnapshotRef):
            raise TypeError(
                "HuggingFaceProvider requires a HuggingFaceStageResultSnapshotRef"
            )
        if (
            snapshot.repository != self.repository
            or snapshot.repo_type != self.repo_type
        ):
            raise ViperCloudError("Hugging Face snapshot belongs to another repository")
        manifest = self._manifest_cache.get(snapshot.commit)
        if manifest is None:
            manifest_ref = snapshot_location(snapshot, _MANIFEST_PATH)
            assert is_huggingface_file(manifest_ref)
            manifest = RevisionManifest.model_validate_json(
                self._download(manifest_ref).read_bytes()
            )
            self._manifest_cache[snapshot.commit] = manifest
        return manifest


__all__ = ["HuggingFaceProvider"]
