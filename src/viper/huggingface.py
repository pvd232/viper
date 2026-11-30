"""Store sealed VIPER revisions in Hugging Face repositories."""

from __future__ import annotations

import hashlib
import importlib
import logging
import os
import tempfile
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from types import ModuleType
from typing import Literal

import httpx
import huggingface_hub
import requests
from huggingface_hub import (
    CommitOperationAdd,
    HfApi,
    get_session,
    hf_hub_download,
    hf_hub_url,
)
from huggingface_hub.errors import HfHubHTTPError
from huggingface_hub.hf_api import RepoFile
from huggingface_hub.utils import build_hf_headers, hf_raise_for_status
from requests.adapters import HTTPAdapter

from ._cloud import (
    PublicationSource,
    RevisionManifest,
    ViperCloudDestination,
    ViperCloudError,
    ViperCloudProvider,
    canonical_json_bytes,
    discovery_root,
    resolve_publication_source,
)
from ._schema import SHA256, RelPath, validate_repo_rel_path
from .references import (
    CloudFileRef,
    CloudStageResultSnapshotRef,
    HuggingFaceFileRef,
    HuggingFaceStageResultSnapshotRef,
    SnapshotFileRef,
    snapshot_for,
)

_MANIFEST_PATH: RelPath = "manifest.json"


def hub_http_module() -> ModuleType:
    """Select the HTTPX generation used by the installed Hub SDK."""
    if type(huggingface_hub.get_session()).__module__.split(".")[0] == "httpx2":
        return importlib.import_module("httpx2")
    return httpx


def configure_hub_network(connections: int) -> None:
    """Configure bounded connections through the installed Hub transport."""
    factory = getattr(huggingface_hub, "set_client_factory", None)
    if factory is not None:
        transport = hub_http_module()

        def client() -> object:
            """Create the shared client for the installed HTTPX generation."""
            return transport.Client(
                limits=transport.Limits(
                    max_connections=connections,
                    max_keepalive_connections=connections,
                    keepalive_expiry=120,
                ),
                timeout=transport.Timeout(120, connect=20),
                follow_redirects=True,
            )

        factory(client)
    else:
        adapter = HTTPAdapter(
            pool_connections=2,
            pool_maxsize=connections,
            pool_block=True,
        )

        def session() -> requests.Session:
            """Give Hub 0 thread-local sessions a shared bounded transport."""
            value = requests.Session()
            value.mount("https://", adapter)
            value.mount("http://", adapter)
            return value

        getattr(huggingface_hub, "configure_http_backend")(session)


@contextmanager
def _stream_hub_file(url: str, headers: dict[str, str]) -> Iterator[Iterator[bytes]]:
    """Yield chunks from the installed Hub HTTP transport."""
    session = get_session()
    if not isinstance(session, requests.Session):
        with session.stream(
            "GET",
            url,
            headers=headers,
            follow_redirects=True,
            timeout=120,
        ) as response:
            hf_raise_for_status(response)
            yield response.iter_bytes(1024 * 1024)
    else:
        with session.get(
            url,
            headers=headers,
            allow_redirects=True,
            stream=True,
            timeout=(20, 120),
        ) as response:
            hf_raise_for_status(response)
            yield response.iter_content(chunk_size=1024 * 1024)


class HuggingFaceProvider(ViperCloudProvider):
    """Store each sealed revision as one immutable Hugging Face commit."""

    def __init__(
        self,
        root: Path,
        repository: str,
        repo_type: Literal["model", "dataset", "space"],
        *,
        api: HfApi | None = None,
    ) -> None:
        """Bind publication to one Hugging Face repository."""
        super().__init__(root)
        if repo_type not in {"model", "dataset", "space"}:
            raise ValueError("Hugging Face repo_type is invalid")
        self.repository = repository
        self.repo_type: Literal["model", "dataset", "space"] = repo_type
        self.api = api or HfApi()
        self.stream_files = False
        self.wait_for_rate_limit = True
        self.cache_dir: Path | None = None
        self.upload_threads = 5
        self._manifest_cache: dict[str, RevisionManifest] = {}

    @property
    def _api_repo_type(self) -> Literal["dataset", "space"] | None:
        """Return the repository type expected by huggingface_hub."""
        return None if self.repo_type == "model" else self.repo_type

    def publish_revision(
        self,
        *,
        destination: ViperCloudDestination,
        revision: SHA256,
        sources: Mapping[RelPath, PublicationSource],
        files: tuple[SnapshotFileRef, ...],
    ) -> HuggingFaceStageResultSnapshotRef:
        """Commit payloads and their seal manifest as one repository revision."""
        manifest = RevisionManifest(
            owner=destination.owner,
            workspace=destination.workspace,
            revision=revision,
            files=files,
        )
        streams: list[BytesIO] = []
        operations: list[CommitOperationAdd] = []
        for path, source in sorted(sources.items()):
            resolved = resolve_publication_source(self.root, source)
            if isinstance(resolved, bytes):
                stream = BytesIO(resolved)
                streams.append(stream)
                payload: str | BytesIO = stream
            else:
                payload = str(resolved)
            operations.append(
                CommitOperationAdd(
                    path_in_repo=f"files/{path}", path_or_fileobj=payload
                )
            )
        manifest_stream = BytesIO(canonical_json_bytes(manifest))
        streams.append(manifest_stream)
        operations.append(
            CommitOperationAdd(
                path_in_repo=_MANIFEST_PATH,
                path_or_fileobj=manifest_stream,
            )
        )
        self.api.create_repo(
            repo_id=self.repository,
            repo_type=self._api_repo_type,
            exist_ok=True,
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
                retry_after = error.response.headers.get("Retry-After", "").strip()
                delay = int(retry_after) + 1 if retry_after.isdigit() else 3601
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

    def publication_head(self) -> str:
        """Create the repository if needed and return its current commit."""
        self.api.create_repo(
            repo_id=self.repository,
            repo_type=self._api_repo_type,
            exist_ok=True,
        )
        return self._head()

    def _head(self) -> str:
        """Return the repository's current commit."""
        head = self.api.repo_info(self.repository, repo_type=self._api_repo_type).sha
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
        location = HuggingFaceFileRef(
            repository=self.repository, repo_type=self.repo_type, commit=head, path=key
        )
        return self._download(location).read_bytes()

    def write_discovery(
        self, destination: ViperCloudDestination, path: RelPath, raw: bytes
    ) -> None:
        """Create a record or check the existing bytes."""
        key = f"viper/{discovery_root(destination)}/{validate_repo_rel_path(path)}"
        head = self._head()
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
                        CommitOperationAdd(
                            path_in_repo=key, path_or_fileobj=BytesIO(raw)
                        )
                    ],
                    commit_message=f"Register VIPER discovery {path}",
                    parent_commit=head,
                )
                return
            except HfHubHTTPError as error:
                if error.response.status_code not in {409, 412} or attempt == 2:
                    raise
                head = self._head()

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

    def find_publication(
        self, expected: RevisionManifest, previous_head: str
    ) -> HuggingFaceStageResultSnapshotRef | None:
        """Find the exact committed files after a lost upload response."""
        found = []
        reached_previous = False
        for commit in self.api.list_repo_commits(
            self.repository, repo_type=self._api_repo_type
        ):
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

    def file_ref(
        self,
        snapshot: CloudStageResultSnapshotRef,
        path: RelPath,
    ) -> HuggingFaceFileRef:
        """Address one canonical path in a Hugging Face commit."""
        if not isinstance(snapshot, HuggingFaceStageResultSnapshotRef):
            raise TypeError(
                "HuggingFaceProvider requires a HuggingFaceStageResultSnapshotRef"
            )
        return HuggingFaceFileRef(
            repository=snapshot.repository,
            commit=snapshot.commit,
            path=path,
            repo_type=snapshot.repo_type,
        )

    def _download(self, location: HuggingFaceFileRef) -> Path:
        """Resolve one exact Hub file into the verified Hub cache."""
        try:
            downloaded = hf_hub_download(
                repo_id=location.repository,
                filename=location.path,
                repo_type=None if location.repo_type == "model" else location.repo_type,
                revision=location.commit,
                cache_dir=self.cache_dir,
            )
            return Path(downloaded)
        except (
            OSError,
            ValueError,
            HfHubHTTPError,
            httpx.HTTPError,
            hub_http_module().HTTPError,
        ) as error:
            raise ViperCloudError(
                "Hugging Face could not retrieve the referenced file"
            ) from error

    def _member(self, location: HuggingFaceFileRef) -> SnapshotFileRef:
        if (
            location.repository != self.repository
            or location.repo_type != self.repo_type
        ):
            raise ViperCloudError("Hugging Face file belongs to another repository")
        manifest = self.read_manifest(snapshot_for(location))
        for member in manifest.files:
            if member.path == location.path:
                return member
        raise ViperCloudError("Hugging Face sealed revision has no requested file")

    def fetch(self, location: CloudFileRef) -> bytes:
        """Read and verify a member of the sealed Hugging Face revision."""
        if not isinstance(location, HuggingFaceFileRef):
            raise TypeError("HuggingFaceProvider requires a HuggingFaceFileRef")
        identity = self._member(location)
        raw = self._download(
            location.model_copy(update={"path": f"files/{location.path}"})
        ).read_bytes()
        if (
            len(raw) != identity.bytes
            or hashlib.sha256(raw).hexdigest() != identity.sha256
        ):
            raise ViperCloudError("Hugging Face file identity changed")
        return raw

    def fetch_to_path(
        self,
        location: CloudFileRef,
        identity: SnapshotFileRef,
        destination: Path,
    ) -> Path:
        """Materialize one Hugging Face file atomically beneath the workspace."""
        target = destination if destination.is_absolute() else self.root / destination
        target = target.resolve()
        if not target.is_relative_to(self.root):
            raise ViperCloudError("Hugging Face destination escapes the workspace")
        if target.exists():
            raise ViperCloudError("Hugging Face destination already exists")
        if not isinstance(location, HuggingFaceFileRef):
            raise TypeError("HuggingFaceProvider requires a HuggingFaceFileRef")
        if identity != self._member(location):
            raise ViperCloudError("Hugging Face file differs from its sealed manifest")
        target.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            dir=target.parent,
            prefix=f".{target.name}.",
        )
        temporary = Path(temporary_name)
        try:
            digest_state = hashlib.sha256()
            size = 0
            with os.fdopen(descriptor, "wb") as target_stream:
                if self.stream_files:
                    url = hf_hub_url(
                        self.repository,
                        f"files/{location.path}",
                        repo_type=self._api_repo_type,
                        revision=location.commit,
                    )
                    with _stream_hub_file(
                        url, build_hf_headers(token=self.api.token)
                    ) as chunks:
                        for chunk in chunks:
                            size += len(chunk)
                            if size > identity.bytes:
                                raise ViperCloudError(
                                    "Hugging Face file exceeds its recorded size"
                                )
                            digest_state.update(chunk)
                            target_stream.write(chunk)
                else:
                    payload = location.model_copy(
                        update={"path": f"files/{location.path}"}
                    )
                    with self._download(payload).open("rb") as source_stream:
                        while chunk := source_stream.read(1024 * 1024):
                            size += len(chunk)
                            if size > identity.bytes:
                                raise ViperCloudError(
                                    "Hugging Face file exceeds its recorded size"
                                )
                            digest_state.update(chunk)
                            target_stream.write(chunk)
                target_stream.flush()
                os.fsync(target_stream.fileno())
            digest = digest_state.hexdigest()
            if temporary.stat().st_size != identity.bytes or digest != identity.sha256:
                raise ViperCloudError("Hugging Face file identity changed")
            os.replace(temporary, target)
        except (
            HfHubHTTPError,
            httpx.HTTPError,
            hub_http_module().HTTPError,
            requests.RequestException,
        ) as error:
            raise ViperCloudError("Hugging Face restore failed") from error
        finally:
            temporary.unlink(missing_ok=True)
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
            manifest_ref = self.file_ref(snapshot, _MANIFEST_PATH)
            manifest = RevisionManifest.model_validate_json(
                self._download(manifest_ref).read_bytes()
            )
            self._manifest_cache[snapshot.commit] = manifest
        return manifest

    def list_files(
        self, snapshot: CloudStageResultSnapshotRef
    ) -> tuple[SnapshotFileRef, ...]:
        """Return each saved file's path, size, and hash."""
        return self.read_manifest(snapshot).files


__all__ = ["HuggingFaceProvider"]
