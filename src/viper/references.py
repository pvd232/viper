"""Define immutable storage and exact-file references."""

from __future__ import annotations

import builtins
import hashlib
import re
from typing import Annotated, Generic, Literal, Self, TypeVar, get_args, overload
from urllib.parse import urlsplit

from pydantic import (
    ConfigDict,
    Field,
    HttpUrl,
    TypeAdapter,
    field_validator,
    model_validator,
)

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


class ArtifactPointerRef(GitFileRef):
    """A Git reference to the pointer selecting a promoted artifact."""

    @model_validator(mode="after")
    def validate_pointer_path(self) -> ArtifactPointerRef:
        """Enforce the canonical promoted-input pointer path."""
        _validate_pointer_path(self.path)
        return self


class HuggingFaceFileRef(ProtocolModel):
    """A file stored at an exact Hugging Face repository revision."""

    kind: Literal["huggingface"] = "huggingface"
    repository: NonEmptyStr
    commit: GitCommit
    path: RelPath
    repo_type: Literal["model", "dataset", "space"]


class LocalFileRef(ProtocolModel):
    """Identify one file within a local snapshot.

    workspace, store and commit keep the original snapshot address.
    path selects a file; Viper finds its current local location.
    """

    kind: Literal["local"] = "local"
    workspace: AbsolutePath = Field(
        description="Absolute root of the workspace that owns the local store."
    )
    store: RelPath = ".viper/store"
    commit: SHA256
    path: RelPath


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
    version. A ``HuggingFaceFileRef`` adds a repository-relative ``path`` to select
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


class GcsFileRef(ProtocolModel):
    """A file in one sealed Google Cloud Storage revision."""

    kind: Literal["gcs"] = "gcs"
    bucket: NonEmptyStr
    prefix: RelPath = "viper"
    owner: HumanId
    workspace: HumanId
    revision: SHA256
    path: RelPath


class GcsStageResultSnapshotRef(ProtocolModel):
    """Reference to a saved file collection in Google Cloud Storage.

    Files live under ``gs://{bucket}/{prefix}/{owner}/{workspace}/{revision}/``.
    A ``GcsFileRef`` adds ``path`` beneath that prefix to select one object.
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

CloudFileRef = GcsFileRef | HuggingFaceFileRef
CloudStageResultSnapshotRef = (
    GcsStageResultSnapshotRef | HuggingFaceStageResultSnapshotRef
)
StorageModel = GitFileRef | GcsFileRef | HuggingFaceFileRef | LocalFileRef

StorageRef = Annotated[
    StorageModel,
    Field(discriminator="kind"),
]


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


class FileIdentity(ProtocolModel):
    """Identify one exact byte sequence independently of its location."""

    sha256: SHA256 = Field(description="SHA-256 digest of the file bytes.")
    bytes: int = Field(ge=0, description="Number of bytes in the file.")

    @staticmethod
    def from_bytes(raw: builtins.bytes) -> FileIdentity:
        """Identify an exact byte sequence."""
        return FileIdentity(
            sha256=hashlib.sha256(raw).hexdigest(),
            bytes=len(raw),
        )


class CallableRef(ProtocolModel):
    """Identify a Python callable by its exact source bytes."""

    path: PythonPath
    symbol: Symbol
    sha256: SHA256
    bytes: int = Field(gt=0)


class ResolvedFileRef(FileIdentity):
    """Identify exact file bytes and the reference used to retrieve them."""

    stored_at: StorageRef

    def snapshot_member(self) -> SnapshotFileRef:
        """Return this file's exact identity at its original member path."""
        return SnapshotFileRef(
            path=self.stored_at.path, sha256=self.sha256, bytes=self.bytes
        )


class SnapshotFileRef(FileIdentity):
    """Relative path, expected size, and SHA-256 of one file in a snapshot.

    Pair this with a ``StageResultSnapshotRef`` to locate and verify the file.
    The snapshot supplies the storage address; ``path`` selects its member.
    """

    path: RelPath = Field(description="File path within the snapshot.")


class ResolvedGitFileRef(ResolvedFileRef):
    """Identify an exact file stored at an immutable Git revision."""

    stored_at: GitFileRef  # pyright: ignore[reportIncompatibleVariableOverride]


class StageResultRef(ProtocolModel):
    """Binds one completed stage to its immutable stage-result snapshot."""

    stage_id: StageId
    snapshot: StageResultSnapshotRef
    resolved_spec: SnapshotFileRef


_Role = TypeVar("_Role", bound=DocumentKind)


class Document(ResolvedFileRef, Generic[_Role]):
    """Locate a file with a role fixed by its protocol slot or carried on the wire."""

    kind: _Role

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


BenchmarkSpecFile = Document[Literal["benchmark_spec"]]


BenchmarkFile = Document[Literal["benchmark_result"]]


__all__ = [
    "ArtifactPointerRef",
    "CallableRef",
    "CloudFileRef",
    "CloudStageResultSnapshotRef",
    "Document",
    "FileIdentity",
    "GcsFileRef",
    "GcsStageResultSnapshotRef",
    "GitFileRef",
    "GitSource",
    "HuggingFaceFileRef",
    "HuggingFaceStageResultSnapshotRef",
    "LocalFileRef",
    "LocalStageResultSnapshotRef",
    "PointerFile",
    "BenchmarkFile",
    "BenchmarkSpecFile",
    "ResolvedFileRef",
    "ResolvedGitFileRef",
    "RunFile",
    "PlanFile",
    "InvocationFile",
    "StageResultRef",
    "SnapshotFileRef",
    "StageResultSnapshotRef",
    "StorageModel",
    "StorageRef",
    "storage_file",
]


def storage_file(location: StorageModel, path: RelPath) -> StorageModel:
    """Address another file in the same immutable revision."""
    values = location.model_dump()
    values["path"] = path
    return type(location).model_validate(values)


_SNAPSHOT = TypeAdapter(StageResultSnapshotRef | GitSource)
_STORAGE = TypeAdapter(StorageRef)


@overload
def snapshot_for(location: GitFileRef) -> GitSource: ...
@overload
def snapshot_for(location: LocalFileRef) -> LocalStageResultSnapshotRef: ...
@overload
def snapshot_for(location: CloudFileRef) -> CloudStageResultSnapshotRef: ...
@overload
def snapshot_for(location: LocalFileRef | CloudFileRef) -> StageResultSnapshotRef: ...
@overload
def snapshot_for(location: StorageModel) -> StageResultSnapshotRef | GitSource: ...


def snapshot_for(location: StorageModel) -> StageResultSnapshotRef | GitSource:
    """Return the original snapshot address shared by its file members."""
    return _SNAPSHOT.validate_python(location.model_dump(exclude={"path"}))


@overload
def snapshot_location(
    snapshot: CloudStageResultSnapshotRef, path: RelPath
) -> CloudFileRef: ...
@overload
def snapshot_location(
    snapshot: StageResultSnapshotRef | GitSource, path: RelPath
) -> StorageModel: ...


def snapshot_location(
    snapshot: StageResultSnapshotRef | GitSource, path: RelPath
) -> StorageModel:
    """Construct the exact physical coordinate of a file in a snapshot."""
    return _STORAGE.validate_python({**snapshot.model_dump(), "path": path})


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
