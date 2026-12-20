"""Read stored files and check their sizes and hashes."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, TypeVar, cast, runtime_checkable

import yaml

import viper._subprocess as subprocess

from .. import keys
from .._modules import verify_artifact_loader_bytes
from .._schema import ArtifactName, RelPath
from .._storage_locks import file_lock
from .._storage_registry import StorageRegistryError
from .._verified_cache import VerifiedObjectCache, verify_resolved_file_bytes
from ..artifact_loaders import (
    ArtifactGuarantee,
    ArtifactLoaderError,
    ArtifactLoaderWorkerContext,
    execute_artifact_loader,
)
from ..artifact_values import (
    ResolvedArtifact,
    ResolvedBundleArtifact,
    ResolvedSingleFileArtifact,
    artifact_members,
)
from ..cloud import ViperCloud
from ..evidence import (
    StorageFetcher,
    VerificationError,
    VerificationPolicy,
    VerifiedArtifact,
    VerifiedSnapshotFile,
)
from ..outputs import OutputSpec
from ..references import (
    GcsStageResultSnapshotRef,
    GitFileRef,
    HuggingFaceStageResultSnapshotRef,
    LocalStageResultSnapshotRef,
    ResolvedFileRef,
    SnapshotFileRef,
    StageResultRef,
    StageResultSnapshotRef,
    StorageRef,
    StoredFile,
    is_cloud_file,
    is_local_file,
    mismatch,
    resolve_snapshot_file_ref,
    same_git_repository,
)
from ..repository import read_local_git_source
from ..reuse import ReuseFileIdentity
from ..roles import DataRole
from ..runs import AttemptFile, RunAttempt, RunPlan, RunResult
from ..serialization import document_digest, parse_yaml_bytes
from ..storage import LocalStoreError, local_artifact_store
from .paths import run_root

_Record = TypeVar("_Record")


class RecordResolver:
    """Read and cache saved records during a verification session.

    References containing a file hash and size are checked before decoding.
    Callers check how the records relate and whether the results meet policy.
    """

    def __init__(self, fetcher: StorageFetcher | None) -> None:
        """Keep decoded records local to the current verification session."""
        self.fetcher = fetcher
        self._raw: dict[StorageRef, bytes] = {}
        self._records: dict[
            tuple[ResolvedFileRef | StageResultRef | StorageRef, object], object
        ] = {}

    def resolve(
        self,
        reference: ResolvedFileRef | StageResultRef | StorageRef,
        decode: Callable[[object], _Record],
        error: str,
    ) -> _Record:
        """Decode the selected record; callers verify its dependencies."""
        key = (reference, decode)
        if key not in self._records:
            try:
                if isinstance(reference, StageResultRef):
                    raw = read_snapshot_file(
                        reference.snapshot,
                        reference.resolved_spec,
                        fetcher=self.fetcher,
                    )
                elif isinstance(reference, ResolvedFileRef):
                    raw = read_resolved_file(reference, fetcher=self.fetcher)
                else:
                    if reference not in self._raw:
                        retrieve = (
                            fetch_storage_bytes
                            if self.fetcher is None
                            else self.fetcher
                        )
                        self._raw[reference] = retrieve(reference)
                    raw = self._raw[reference]
                self._records[key] = decode(parse_yaml_bytes(raw))
            except VerificationError:
                raise
            except (yaml.YAMLError, ValueError) as exc:
                raise VerificationError(error) from exc
        return cast(_Record, self._records[key])


_ARTIFACT_VALIDATION_CACHE: dict[
    tuple[str, str, str, tuple[tuple[str, str, int], ...]],
    ArtifactGuarantee,
] = {}


@runtime_checkable
class _FileReader(Protocol):
    """Retrieve a resolved file through a content-validating cache."""

    def read(self, reference: ResolvedFileRef) -> bytes:
        """Return bytes matching the complete resolved reference."""
        ...


@runtime_checkable
class _ExecutableSourceReader(Protocol):
    """Read executable code from a trusted repository, not just a matching file."""

    def read_executable_source(
        self, location: GitFileRef, policy: VerificationPolicy
    ) -> bytes:
        """Read code only from an approved and authenticated source."""
        ...


@runtime_checkable
class _FilePathReader(Protocol):
    """Find or restore a verified file in the local cache."""

    def path(self, reference: ResolvedFileRef) -> Path:
        """Return a local file matching the complete resolved reference."""
        ...


def fetch_git_file_bytes(
    location: GitFileRef,
    *,
    timeout_seconds: float = 60,
    checkout: Path | None = None,
) -> bytes:
    """Read one file from the exact commit recorded by a Git reference."""
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive")

    git_environment = os.environ.copy()
    git_environment["GIT_TERMINAL_PROMPT"] = "0"

    def run_git(*arguments: str) -> subprocess.CompletedProcess[bytes]:
        try:
            return subprocess.run(
                ("git", *arguments),
                check=True,
                capture_output=True,
                env=git_environment,
                timeout=timeout_seconds,
            )
        except FileNotFoundError as exc:
            raise VerificationError("Git is required to retrieve Git files") from exc
        except subprocess.TimeoutExpired as exc:
            raise VerificationError("Git file retrieval timed out") from exc
        except subprocess.CalledProcessError as exc:
            raise VerificationError(
                "Git could not retrieve the referenced file"
            ) from exc

    def read_from_checkout(checkout_path: Path) -> bytes:
        """Initialize or reuse one locked checkout bound to the referenced commit."""
        checkout_path.parent.mkdir(parents=True, exist_ok=True)
        with file_lock(checkout_path.with_name(f"{checkout_path.name}.lock")):
            return read_from_locked_checkout(checkout_path)

    def read_from_locked_checkout(checkout_path: Path) -> bytes:
        """Read after repairing an absent or interrupted cached checkout."""
        if not (checkout_path / ".git").is_dir():
            init_arguments = ["init", "--quiet"]
            if len(location.commit) == 64:
                init_arguments.append("--object-format=sha256")
            init_arguments.append(str(checkout_path))
            run_git(*init_arguments)
        try:
            origin = (
                run_git("-C", str(checkout_path), "remote", "get-url", "origin")
                .stdout.decode()
                .strip()
            )
        except VerificationError:
            run_git(
                "-C",
                str(checkout_path),
                "remote",
                "add",
                "origin",
                str(location.repository),
            )
            origin = str(location.repository)
        if not same_git_repository(origin, location.repository):
            raise VerificationError("Git checkout repository differs from reference")
        try:
            fetched_commit = (
                run_git("-C", str(checkout_path), "rev-parse", "FETCH_HEAD^{commit}")
                .stdout.decode("ascii")
                .strip()
            )
        except VerificationError:
            fetched_commit = None
        if fetched_commit != location.commit:
            run_git(
                "-C",
                str(checkout_path),
                "fetch",
                "--quiet",
                "--depth=1",
                "origin",
                location.commit,
            )
            fetched_commit = (
                run_git("-C", str(checkout_path), "rev-parse", "FETCH_HEAD^{commit}")
                .stdout.decode("ascii")
                .strip()
            )
        if fetched_commit != location.commit:
            raise VerificationError("Git returned a different commit than requested")

        return run_git(
            "-C",
            str(checkout_path),
            "show",
            f"FETCH_HEAD:{location.path}",
        ).stdout

    if checkout is not None:
        return read_from_checkout(checkout)
    with tempfile.TemporaryDirectory(prefix="viper-provenance-git-") as directory:
        return read_from_checkout(Path(directory))


def fetch_local_file_bytes(location: StoredFile[LocalStageResultSnapshotRef]) -> bytes:
    """Read one file from a repository-local immutable store revision."""
    try:
        return local_artifact_store(location).read(location)
    except (OSError, LocalStoreError) as error:
        raise VerificationError(
            "local immutable file could not be retrieved"
        ) from error


def fetch_storage_bytes(location: StorageRef) -> bytes:
    """Dispatch an immutable storage reference to its retrieval backend."""
    if isinstance(location, GitFileRef):
        return fetch_git_file_bytes(location)
    if is_cloud_file(location):
        try:
            cloud = ViperCloud.for_reference(Path.cwd(), location)
            return cloud.fetch(location)
        except (OSError, ValueError, RuntimeError) as exc:
            raise VerificationError("cloud file could not be retrieved") from exc
    if is_local_file(location):
        return fetch_local_file_bytes(location)
    raise TypeError(f"unsupported storage reference: {type(location).__name__}")


def list_local_snapshot_files(
    snapshot: LocalStageResultSnapshotRef,
) -> tuple[RelPath, ...]:
    """Read the complete snapshot file list through its local store."""
    try:
        return local_artifact_store(snapshot).list_snapshot_files(snapshot)
    except LocalStoreError as error:
        raise VerificationError(f"artifact.bundle: {error}") from error
    except StorageRegistryError as error:
        raise VerificationError(
            "artifact.bundle: local snapshot listing failed"
        ) from error


def list_snapshot_files(
    snapshot: StageResultSnapshotRef,
    *,
    fetcher: StorageFetcher | None = None,
) -> tuple[RelPath, ...]:
    """List one snapshot through its custom or installed storage backend."""
    owner = None if fetcher is None else getattr(fetcher, "__self__", fetcher)
    custom = None if owner is None else getattr(owner, "list_snapshot_files", None)
    if callable(custom):
        try:
            custom_listing = cast(
                Callable[[StageResultSnapshotRef], tuple[RelPath, ...]],
                custom,
            )
            return tuple(custom_listing(snapshot))
        except Exception as exc:
            raise VerificationError(
                "artifact.bundle: custom snapshot listing failed"
            ) from exc
    if isinstance(snapshot, LocalStageResultSnapshotRef):
        return list_local_snapshot_files(snapshot)
    if isinstance(
        snapshot, (GcsStageResultSnapshotRef, HuggingFaceStageResultSnapshotRef)
    ):
        try:
            cloud = ViperCloud.for_reference(Path.cwd(), snapshot)
            return tuple(file.path for file in cloud.list_files(snapshot))
        except (OSError, ValueError, RuntimeError) as exc:
            raise VerificationError("artifact.bundle: snapshot listing failed") from exc
    raise VerificationError("artifact.bundle: unsupported snapshot")


def read_resolved_file(
    reference: ResolvedFileRef,
    *,
    fetcher: StorageFetcher | None = None,
) -> bytes:
    """Retrieve a resolved file and verify its byte count and SHA-256."""
    if isinstance(fetcher, _FileReader):
        return fetcher.read(reference)
    retrieve = fetch_storage_bytes if fetcher is None else fetcher
    raw = retrieve(reference.stored_at)
    return verify_resolved_file_bytes(reference, raw)


def read_attempt_reference(
    reference: AttemptFile,
    run: RunPlan,
    *,
    fetcher: StorageFetcher | None = None,
    records: RecordResolver | None = None,
) -> RunAttempt:
    """Read an attempt record and check its path against the run and attempt IDs."""
    try:
        attempt = (records or RecordResolver(fetcher)).resolve(
            reference,
            RunAttempt.model_validate,
            "attempt.identity: attempt document is invalid",
        )
    except VerificationError as exc:
        raise VerificationError(
            f"attempt.identity: attempt document is invalid: {exc}"
        ) from exc
    expected = f"{run_root(run)}/attempts/{attempt.attempt_id}/resolved.yaml"
    if reference.stored_at.path != expected:
        raise VerificationError(
            "attempt.identity: attempt path differs from its document"
        )
    return attempt


def verify_run_attempt_references(
    resolved_run: RunResult,
    run: RunPlan,
    *,
    fetcher: StorageFetcher | None = None,
    records: RecordResolver | None = None,
) -> tuple[RunAttempt, ...]:
    """Resolve attempt references and enforce terminal history invariants."""
    locations = tuple(reference.stored_at for reference in resolved_run.attempts)
    if len(set(locations)) != len(locations):
        raise VerificationError("attempt.identity: attempt references are duplicated")
    records = records or RecordResolver(fetcher)
    attempts = tuple(
        read_attempt_reference(reference, run, fetcher=fetcher, records=records)
        for reference in resolved_run.attempts
    )
    successful: list[RunAttempt] = []
    previous: RunAttempt | None = None
    for index, attempt in enumerate(attempts):
        if attempt.purpose != "run":
            raise VerificationError(
                "attempt.purpose: resolved run contains confirmation"
            )
        if previous is not None and attempt.attempt_id <= previous.attempt_id:
            raise VerificationError("attempt.order: attempt IDs do not increase")
        if previous is not None and attempt.started_at < previous.completed_at:
            raise VerificationError("attempt.order: attempt execution times overlap")
        if attempt.status == "succeeded":
            successful.append(attempt)
            if index != len(attempts) - 1:
                raise VerificationError("attempt.order: attempt follows a success")
        previous = attempt

    if any(resolved_run.completed_at < attempt.completed_at for attempt in attempts):
        raise VerificationError("attempt.terminal: run predates an attempt completion")
    if resolved_run.status == "succeeded":
        if len(successful) != 1:
            raise VerificationError("attempt.terminal: succeeded run lacks one success")
        if resolved_run.successful_attempt_id != successful[0].attempt_id:
            raise VerificationError(
                "attempt.terminal: successful attempt selector differs"
            )
    else:
        if successful:
            raise VerificationError(
                "attempt.terminal: terminal failure contains success"
            )
        if resolved_run.status == "cancelled" and attempts[-1].status != "cancelled":
            raise VerificationError(
                "attempt.terminal: cancelled run lacks a cancelled final attempt"
            )
        if resolved_run.status == "failed" and attempts[-1].status not in {
            "failed",
            "preempted",
        }:
            raise VerificationError(
                "attempt.terminal: failed run has another final attempt status"
            )
    return attempts


def read_snapshot_file(
    snapshot: StageResultSnapshotRef,
    reference: SnapshotFileRef,
    *,
    fetcher: StorageFetcher | None = None,
) -> bytes:
    """Retrieve and verify one file from a stage-result snapshot."""
    snapshot_observer = getattr(fetcher, "observe_snapshot", None)
    if snapshot_observer is not None:
        snapshot_observer(snapshot, reference)
    try:
        return read_resolved_file(
            resolve_snapshot_file_ref(snapshot, reference), fetcher=fetcher
        )
    except VerificationError:
        raise
    except Exception as exc:
        raise VerificationError(
            f"artifact.representation: snapshot file is unavailable: {reference.path}"
        ) from exc


def snapshot_artifact_files(
    stage: StageResultRef,
    artifact: ResolvedArtifact,
    *,
    fetcher: StorageFetcher | None = None,
) -> tuple[SnapshotFileRef, ...]:
    """Check artifact membership using snapshot metadata."""
    if isinstance(artifact, ResolvedSingleFileArtifact):
        references = (artifact.file,)
    elif isinstance(artifact, ResolvedBundleArtifact):
        roots: set[str] = set()
        for member in artifact.members:
            full_path = member.file.path
            relative_path = member.relative_path
            suffix = f"/{relative_path}"
            if not full_path.endswith(suffix):
                raise VerificationError(
                    "artifact.bundle: member path differs from its relative path"
                )
            roots.add(full_path[: -len(suffix)])
        if len(roots) != 1:
            raise VerificationError(
                "artifact.bundle: members do not share one bundle root"
            )
        bundle_root = next(iter(roots))
        declared_paths = tuple(member.file.path for member in artifact.members)
        published_paths = tuple(
            path
            for path in list_snapshot_files(stage.snapshot, fetcher=fetcher)
            if path.startswith(f"{bundle_root}/")
        )
        if published_paths != declared_paths:
            raise VerificationError(
                "artifact.bundle: published members differ from the resolved list"
            )
        references = tuple(member.file for member in artifact.members)
    else:
        raise TypeError(f"unsupported resolved artifact: {type(artifact).__name__}")

    return references


def verify_snapshot_file(
    snapshot: StageResultSnapshotRef,
    reference: SnapshotFileRef,
    *,
    fetcher: StorageFetcher | None = None,
) -> VerifiedSnapshotFile:
    """Verify a file without loading its payload when a checked path is available."""
    if isinstance(fetcher, _FilePathReader):
        observer = getattr(fetcher, "observe_snapshot", None)
        if observer is not None:
            observer(snapshot, reference)
        try:
            path = fetcher.path(resolve_snapshot_file_ref(snapshot, reference))
        except VerificationError:
            raise
        except Exception as exc:
            raise VerificationError(
                "artifact.representation: snapshot file is unavailable: "
                f"{reference.path}"
            ) from exc
        return VerifiedSnapshotFile(reference=reference, local_path=path)
    return VerifiedSnapshotFile(
        reference=reference,
        content=read_snapshot_file(snapshot, reference, fetcher=fetcher),
    )


def verify_snapshot_artifact(
    stage: StageResultRef,
    artifact: ResolvedArtifact,
    *,
    data_role: DataRole,
    fetcher: StorageFetcher | None = None,
) -> VerifiedArtifact:
    """Verify every file representing one artifact in a stage snapshot."""
    references = snapshot_artifact_files(stage, artifact, fetcher=fetcher)

    resolved_references = tuple(
        resolve_snapshot_file_ref(stage.snapshot, reference) for reference in references
    )
    verified_files = tuple(
        verify_snapshot_file(stage.snapshot, reference, fetcher=fetcher)
        for reference in references
    )
    return VerifiedArtifact(
        artifact=artifact,
        files=verified_files,
        data_role=data_role,
        references=resolved_references,
    )


def load_verified_artifact(
    run: RunPlan,
    declaration: OutputSpec,
    artifact_name: ArtifactName,
    artifact: VerifiedArtifact,
    *,
    policy: VerificationPolicy,
    fetcher: StorageFetcher | None = None,
) -> ArtifactGuarantee:
    """Verify ordinary files directly or invoke the pinned workspace loader."""
    if not policy.permits_source(run.source.repository):
        raise VerificationError(
            "artifact-loader execution requires an explicitly trusted source repository"
        )

    retrieve = fetch_storage_bytes if fetcher is None else fetcher
    owner = getattr(retrieve, "__self__", retrieve)
    observe = getattr(owner, "observe_path", VerifiedObjectCache.observe_path)
    loader_reference = declaration.loader
    if loader_reference is None:
        if artifact_name == keys.RESUME_STATE or not isinstance(
            artifact.artifact, ResolvedSingleFileArtifact
        ):
            raise VerificationError("this output requires an explicit loader")
        (file,) = artifact.files
        expected = artifact.artifact.file
        if file.local_path is not None:
            observe(expected, file.local_path)
        elif file.content is None or mismatch(
            file.content, expected.bytes, expected.sha256
        ):
            raise VerificationError("file content differs from the saved artifact")
        return "artifact.loadability"

    loader_location = GitFileRef(
        repository=run.source.repository,
        commit=run.source.commit,
        path=loader_reference.path,
    )
    if isinstance(owner, _ExecutableSourceReader):
        loader_raw = owner.read_executable_source(loader_location, policy)
    else:
        try:
            loader_raw = read_local_git_source(Path.cwd(), loader_location)
        except (OSError, ValueError):
            loader_raw = fetch_git_file_bytes(loader_location)
    try:
        verify_artifact_loader_bytes(loader_reference, loader_raw)
    except ArtifactLoaderError as exc:
        raise VerificationError(str(exc)) from exc

    cache_key = (
        document_digest(run),
        document_digest(loader_reference),
        artifact_name,
        tuple(
            (
                verified_file.reference.path,
                verified_file.reference.sha256,
                verified_file.reference.bytes,
            )
            for verified_file in artifact.files
        ),
    )
    cached = _ARTIFACT_VALIDATION_CACHE.get(cache_key)
    if cached is not None:
        return cached

    with tempfile.TemporaryDirectory(prefix="viper-artifact-") as directory:
        root = Path(directory)
        members = []
        for index, (name, file) in enumerate(
            zip(artifact_members(artifact.artifact), artifact.files, strict=True)
        ):
            path = file.local_path
            if path is None:
                assert file.content is not None
                path = root / f"member-{index}"
                path.write_bytes(file.content)
            identity = ReuseFileIdentity(
                relative_path=name,
                sha256=file.reference.sha256,
                bytes=file.reference.bytes,
            )
            observed = observe(identity, path)
            members.append((identity, (path, observed)))

        materialized_loader = root / loader_reference.path
        materialized_loader.parent.mkdir(parents=True, exist_ok=True)
        materialized_loader.write_bytes(loader_raw)
        try:
            result = execute_artifact_loader(
                root,
                ArtifactLoaderWorkerContext(
                    workspace_root=root,
                    loader=loader_reference,
                    loader_path=materialized_loader,
                    artifact_name=artifact_name,
                    members=tuple(members),
                    run=run,
                    result_path=root / ".viper" / "artifact-loader-result.json",
                ),
            )
        except ArtifactLoaderError as exc:
            raise VerificationError(str(exc)) from exc
        _ARTIFACT_VALIDATION_CACHE[cache_key] = result
        return result
