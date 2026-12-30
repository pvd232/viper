"""Define immutable storage and exact-file references."""

from __future__ import annotations

import builtins
import hashlib
import re
from pathlib import Path
from typing import (
    Annotated,
    Generic,
    Literal,
    Self,
    TypeGuard,
    get_args,
    overload,
)
from urllib.parse import urlsplit

from pydantic import (
    ConfigDict,
    Field,
    HttpUrl,
    field_validator,
    model_validator,
)
from typing_extensions import TypeVar

from ._ontology import (
    ArtifactRef,  # noqa: F401
    DocumentKind,
)
from ._schema import (
    SHA256,
    AbsolutePath,
    GitCommit,
    NonEmptyStr,
    ProtocolModel,
    PythonPath,
    RelPath,
    Symbol,
)
from .ids import HumanId, OutputName, StageId


def git_repository_identity(repository: object) -> str:
    """Compare conventional hosted Git URLs without rewriting stored references."""
    original = str(repository)
    if re.search(r"[\x00-\x20\x7f\\]", original):
        return original
    scp = re.fullmatch(r"git@([a-zA-Z0-9.-]+):([^/].*)", original)
    candidate = f"ssh://git@{scp[1]}/{scp[2]}" if scp else original
    try:
        url = urlsplit(candidate)
        host = url.hostname
        if host not in {"github.com", "gitlab.com", "bitbucket.org"}:
            return original
        if "?" in candidate or "#" in candidate:
            return original
        if url.scheme == "ssh":
            if (
                url.username != "git"
                or url.password is not None
                or url.port not in (None, 22)
            ):
                return original
        elif url.scheme == "https":
            if (
                url.username is not None
                or url.password is not None
                or url.port not in (None, 443)
            ):
                return original
        else:
            return original
    except ValueError:
        return original
    path = url.path.removesuffix("/").removesuffix(".git")
    parts = path.removeprefix("/").split("/")
    if (
        len(parts) < 2
        or (host != "gitlab.com" and len(parts) != 2)
        or any(
            part in {".", ".."} or re.fullmatch(r"[a-zA-Z0-9_.-]+", part) is None
            for part in parts
        )
        or parts[-1].endswith(".git")
    ):
        return original
    return f"https://{host}{path}"


def same_git_repository(left: object, right: object) -> bool:
    """Compare source identities while retaining their exact persisted coordinates."""
    return str(left) == str(right) or (
        git_repository_identity(left) == git_repository_identity(right)
    )


class GitSource(ProtocolModel):
    """A repository snapshot identified by an exact Git commit."""

    kind: Literal["git"] = "git"
    repository: HttpUrl
    commit: GitCommit

    @field_validator("repository", mode="before")
    @classmethod
    def normalize_ssh_repository(cls, value: object) -> object:
        """Accept hosted SSH remotes as HTTPS identities; preserve saved HTTP URLs."""
        if isinstance(value, str) and not value.startswith(("http://", "https://")):
            return git_repository_identity(value)
        return value


class GitFileRef(GitSource):
    """A file stored at an exact Git revision."""

    # Physical Git addresses do not retain a logical pointer subtype.
    model_config = ConfigDict(revalidate_instances="subclass-instances")

    path: RelPath


def _validate_pointer_path(path: RelPath) -> None:
    """Require the canonical path for one run-output pointer."""
    parts = path.split("/")
    selection = parts[4].removesuffix(".pointer.yaml") if len(parts) == 5 else ""
    if (
        len(parts) != 5
        or parts[0] != ".viper"
        or parts[1] != "pointers"
        or re.fullmatch(r"[0-9a-f]{64}", parts[2]) is None
        or re.fullmatch(r"[a-z][a-z0-9_]*", parts[3]) is None
        or not parts[4].endswith(".pointer.yaml")
        or re.fullmatch(r"[a-z][a-z0-9_]*", selection) is None
    ):
        raise ValueError(
            "output pointer path must match "
            ".viper/pointers/<run_digest>/<stage_id>/<output_name>.pointer.yaml"
        )


def output_pointer_path(
    *,
    run_digest: SHA256,
    producer_stage_id: StageId,
    output_name: OutputName,
) -> RelPath:
    """Generate the pointer path for one completed run output."""
    path = (
        f".viper/pointers/{run_digest}/{producer_stage_id}/{output_name}.pointer.yaml"
    )
    _validate_pointer_path(path)
    return path


class LocalStageResultSnapshotRef(ProtocolModel):
    """Identify a fixed collection of files in a local Viper store.

    commit is derived from the files' paths, sizes and hashes.
    The registry keeps their complete file list and known local locations.
    """

    kind: Literal["local"] = Field(
        default="local", description="Select the repository-local storage backend."
    )
    workspace: AbsolutePath = Field(
        description="Absolute workspace directory beneath which store is located."
    )
    store: RelPath = Field(
        default=".viper/store", description="Store directory relative to workspace."
    )
    commit: SHA256 = Field(
        description="Snapshot ID derived from file paths, sizes and hashes."
    )


class HuggingFaceStageResultSnapshotRef(ProtocolModel):
    """Reference to a saved file collection at one Hugging Face repository commit.

    ``repository`` and ``repo_type`` select the repository; ``commit`` fixes its
    version. A ``StoredFile`` adds a repository-relative ``path`` to select
    one file. The revision manifest lists the collection's members.
    """

    kind: Literal["huggingface"] = Field(
        default="huggingface", description="Select the Hugging Face storage backend."
    )
    repository: NonEmptyStr = Field(description="Hub repository ID as owner/name.")
    commit: GitCommit = Field(
        description="Exact Git commit containing the saved file collection."
    )
    repo_type: Literal["model", "dataset", "space"] = Field(
        description="Hub repository category used with repository to locate the files."
    )


class GcsStageResultSnapshotRef(ProtocolModel):
    """Reference to a saved file collection in Google Cloud Storage.

    Files live under ``gs://{bucket}/{prefix}/{owner}/{workspace}/{revision}/``.
    A ``StoredFile`` adds ``path`` beneath that prefix to select one object.
    """

    kind: Literal["gcs"] = Field(
        default="gcs", description="Select the Google Cloud Storage backend."
    )
    bucket: NonEmptyStr = Field(description="GCS bucket containing the collection.")
    prefix: RelPath = Field(
        default="viper", description="Object-key prefix preceding owner/workspace."
    )
    owner: HumanId = Field(description="Owner namespace beneath prefix.")
    workspace: HumanId = Field(description="Logical workspace name beneath owner.")
    revision: SHA256 = Field(
        description="Content-derived revision beneath owner/workspace."
    )


StageResultSnapshotRef = Annotated[
    GcsStageResultSnapshotRef
    | HuggingFaceStageResultSnapshotRef
    | LocalStageResultSnapshotRef,
    Field(discriminator="kind"),
]

CloudStageResultSnapshotRef = (
    GcsStageResultSnapshotRef | HuggingFaceStageResultSnapshotRef
)


class StoredFile[Snapshot: StageResultSnapshotRef](ProtocolModel):
    """Select a relative path within a pinned storage snapshot."""

    snapshot: Snapshot
    path: RelPath


CloudFileRef = StoredFile[CloudStageResultSnapshotRef]
StorageRef = GitFileRef | StoredFile[StageResultSnapshotRef]


def is_local_file(value: object) -> TypeGuard[StoredFile[LocalStageResultSnapshotRef]]:
    """Identify a path within a local immutable store."""
    return isinstance(value, StoredFile) and isinstance(
        value.snapshot, LocalStageResultSnapshotRef
    )


def is_cloud_file(value: object) -> TypeGuard[CloudFileRef]:
    """Require an actual cloud snapshot and an explicit member path."""
    return isinstance(value, StoredFile) and isinstance(
        value.snapshot, CloudStageResultSnapshotRef
    )


def is_gcs_file(value: object) -> TypeGuard[StoredFile[GcsStageResultSnapshotRef]]:
    """Identify one object in a sealed GCS revision."""
    return isinstance(value, StoredFile) and isinstance(
        value.snapshot, GcsStageResultSnapshotRef
    )


def is_huggingface_file(
    value: object,
) -> TypeGuard[StoredFile[HuggingFaceStageResultSnapshotRef]]:
    """Identify one Hub member at an exact repository commit."""
    return isinstance(value, StoredFile) and isinstance(
        value.snapshot, HuggingFaceStageResultSnapshotRef
    )


def mismatch(
    raw: bytes, expected_bytes: int, expected_sha256: str
) -> tuple[Literal["byte count", "SHA-256"], int | str] | None:
    """Report the first identity mismatch and its observed value."""
    size = len(raw)
    if size != expected_bytes:
        return "byte count", size
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected_sha256:
        return "SHA-256", digest
    return None


class _FileIdentity(ProtocolModel):
    """Identify one exact byte sequence independently of its location."""

    sha256: SHA256 = Field(description="SHA-256 digest of the file bytes.")
    bytes: int = Field(ge=0, description="Number of bytes in the file.")

    @staticmethod
    def _from_bytes(raw: builtins.bytes) -> _FileIdentity:
        """Identify an exact byte sequence."""
        return _FileIdentity(
            sha256=hashlib.sha256(raw).hexdigest(),
            bytes=len(raw),
        )


class CallableRef(ProtocolModel):
    """Identify a Python callable by its exact source bytes."""

    path: PythonPath
    symbol: Symbol
    sha256: SHA256
    bytes: int = Field(gt=0)


_Address = TypeVar("_Address", bound=StorageRef, default=StorageRef, covariant=True)


class ResolvedFileRef(_FileIdentity, Generic[_Address]):
    """Identify exact file bytes and the reference used to retrieve them."""

    stored_at: _Address

    def snapshot_member(self) -> SnapshotFileRef:
        """Return this file's exact identity at its original member path."""
        return SnapshotFileRef(
            path=self.stored_at.path, sha256=self.sha256, bytes=self.bytes
        )


class SnapshotFileRef(_FileIdentity):
    """Relative path, expected size, and SHA-256 of one file in a snapshot.

    Pair this with a ``StageResultSnapshotRef`` to locate and verify the file.
    The snapshot supplies the storage address; ``path`` selects its member.
    """

    path: RelPath = Field(description="File path within the snapshot.")


class StageResultRef(ProtocolModel):
    """Binds one completed stage to its immutable stage-result snapshot."""

    stage_id: StageId
    snapshot: StageResultSnapshotRef
    resolved_spec: SnapshotFileRef


class Document[Role: DocumentKind](ResolvedFileRef[StorageRef]):
    """Locate a file with a role fixed by its protocol slot or carried on the wire."""

    kind: Role

    @classmethod
    def from_file(cls, file: ResolvedFileRef) -> Self:
        """Bind an untagged file to this slot and reject conflicting document roles."""
        # Preserve an existing kind so validation cannot silently relabel a document.
        return cls.model_validate(file.model_dump())

    @classmethod
    def at(cls, *, sha256: SHA256, bytes: int, stored_at: StorageRef) -> Self:
        """Bind a storage location to the document role expected in this slot."""
        return cls.model_validate(dict(sha256=sha256, bytes=bytes, stored_at=stored_at))

    @model_validator(mode="before")
    @classmethod
    def bind_role(cls, data: object) -> object:
        """A monomorphic slot determines the role of a newly published file."""
        if isinstance(data, dict) and "kind" not in data:
            roles = get_args(cls.model_fields["kind"].annotation)
            if len(roles) == 1:
                return dict(data, kind=roles[0])
        return data

    @model_validator(mode="after")
    def check_path(self) -> Self:
        """Enforce pointer paths independently of the storage backend."""
        if self.kind == "artifact_pointer":
            _validate_pointer_path(self.stored_at.path)
        return self


InvocationFile = Document[Literal["stage_invocation"]]


PointerFile = Document[Literal["artifact_pointer"]]


PlanFile = Document[Literal["run_spec"]]


RunFile = Document[Literal["resolved_run"]]

# A run key selects an immutable publication by manifest, indexed ID, URI or pin.
RunKey = Path | str | RunFile


BenchmarkSpecFile = Document[Literal["benchmark_spec"]]


BenchmarkFile = Document[Literal["benchmark_result"]]

# Only a monomorphic slot may infer its role. Mixed inventories and publication
# journals require the terminal tag before attempting document validation.
TerminalFile = Annotated[RunFile | BenchmarkFile, Field(discriminator="kind")]


__all__ = [
    "CallableRef",
    "CloudFileRef",
    "CloudStageResultSnapshotRef",
    "Document",
    "GcsStageResultSnapshotRef",
    "GitFileRef",
    "GitSource",
    "HuggingFaceStageResultSnapshotRef",
    "LocalStageResultSnapshotRef",
    "PointerFile",
    "BenchmarkFile",
    "TerminalFile",
    "BenchmarkSpecFile",
    "ResolvedFileRef",
    "RunFile",
    "RunKey",
    "PlanFile",
    "InvocationFile",
    "StageResultRef",
    "SnapshotFileRef",
    "StageResultSnapshotRef",
    "StoredFile",
    "StorageRef",
    "storage_file",
]


def storage_file(location: StorageRef, path: RelPath) -> StorageRef:
    """Address another file in the same immutable revision."""
    return snapshot_location(snapshot_for(location), path)


@overload
def snapshot_for(location: GitFileRef) -> GitSource: ...
@overload
def snapshot_for[Snapshot: StageResultSnapshotRef](
    location: StoredFile[Snapshot],
) -> Snapshot: ...


def snapshot_for(location: StorageRef) -> StageResultSnapshotRef | GitSource:
    """Return the pinned address, independent of the member path."""
    if isinstance(location, GitFileRef):
        return GitSource(repository=location.repository, commit=location.commit)
    return location.snapshot


@overload
def snapshot_location(snapshot: GitSource, path: RelPath) -> GitFileRef: ...
@overload
def snapshot_location[Snapshot: StageResultSnapshotRef](
    snapshot: Snapshot, path: RelPath
) -> StoredFile[Snapshot]: ...


def snapshot_location(
    snapshot: StageResultSnapshotRef | GitSource, path: RelPath
) -> StorageRef:
    """Select a member without extending or changing the snapshot."""
    if isinstance(snapshot, GitSource):
        return GitFileRef(
            repository=snapshot.repository, commit=snapshot.commit, path=path
        )
    return StoredFile(snapshot=snapshot, path=path)


def resolve_snapshot_file_ref(
    snapshot: StageResultSnapshotRef | GitSource,
    file: SnapshotFileRef,
) -> ResolvedFileRef:
    """Construct an address for one immutable snapshot member."""
    return ResolvedFileRef(
        sha256=file.sha256,
        bytes=file.bytes,
        stored_at=snapshot_location(snapshot, file.path),
    )
