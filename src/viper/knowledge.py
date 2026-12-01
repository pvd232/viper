"""Define and publish evidence-backed experiment knowledge records."""

from __future__ import annotations

import hashlib
import json
import math
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    model_validator,
)

from ._offload import current_session
from ._schema import SHA256, NonEmptyStr, ProtocolModel
from .ids import MetricId, StageId
from .references import (
    LocalFileRef,
    ResolvedArtifactPointerRef,
    ResolvedFileRef,
    RunResultRef,
)
from .serialization import (
    document_digest,
    parse_yaml_bytes,
    replace_synchronized,
    serialize_document,
)
from .storage import (
    ArtifactStore,
    StorageDestination,
    load_storage_settings,
    local_artifact_store,
)

AssertionId = Annotated[str, StringConstraints(min_length=1)]
VectorViewId = Annotated[str, StringConstraints(min_length=1)]


class DiagnosticComponent(ProtocolModel):
    """Bind one metric value to its immutable measurement."""

    metric_id: MetricId
    measurement: ResolvedFileRef
    value: float = Field(allow_inf_nan=False)


def diagnostic_component_sha256(components: tuple[DiagnosticComponent, ...]) -> str:
    """Hash one ordered diagnostic component tuple."""
    payload = [component.model_dump(mode="json") for component in components]
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


class DiagnosticSignature(ProtocolModel):
    """Store a deterministic metric signature for one stage."""

    schema_version: Literal[1] = 1
    run: RunResultRef
    stage_id: StageId
    components: tuple[DiagnosticComponent, ...] = Field(min_length=1)
    component_sha256: SHA256
    created_at: AwareDatetime

    @model_validator(mode="after")
    def validate_components(self) -> Self:
        """Require stable component order and the exact component digest."""
        keys = tuple(
            (str(item.metric_id), item.measurement.sha256) for item in self.components
        )
        if keys != tuple(sorted(set(keys))):
            raise ValueError("diagnostic components must be unique and sorted")
        if self.component_sha256 != diagnostic_component_sha256(self.components):
            raise ValueError("diagnostic component digest differs")
        return self


JournalEvidenceKind = Literal[
    "run",
    "artifact",
    "measurement",
    "benchmark",
    "diagnostic",
]


class JournalEvidence(ProtocolModel):
    """Cite one immutable record supporting a journal assertion."""

    kind: JournalEvidenceKind
    reference: ResolvedFileRef


class JournalSource(ProtocolModel):
    """Locate an exact UTF-8 passage within a retained Markdown revision."""

    document: ResolvedFileRef = Field(
        description="Retained original UTF-8 Markdown revision."
    )
    byte_start: int = Field(
        ge=0, description="Inclusive byte offset of the exact passage."
    )
    byte_end: int = Field(
        gt=0, description="Exclusive byte offset of the exact passage."
    )
    text_sha256: SHA256 = Field(
        description="Digest of the passage's UTF-8 bytes without normalization."
    )
    section: NonEmptyStr = Field(
        description="Author-written Markdown section containing the passage."
    )
    fields: dict[str, str] = Field(
        default_factory=dict,
        description="Author-written label:value fields, never inferred conclusions.",
    )

    @model_validator(mode="after")
    def validate_span(self) -> Self:
        """Require a nonempty span within the retained document."""
        if not self.byte_start < self.byte_end <= self.document.bytes:
            raise ValueError("journal source span is outside the document")
        return self


class JournalAssertion(ProtocolModel):
    """State one bounded claim and its immutable evidence."""

    schema_version: Literal[1] = 1
    assertion_id: AssertionId
    kind: Literal["observation", "hypothesis", "decision", "exclusion", "note"]
    text: NonEmptyStr
    evidence: tuple[JournalEvidence, ...] = Field(min_length=1)
    status: Literal["proposed", "reviewed", "rejected"]
    authored_by: NonEmptyStr
    created_at: AwareDatetime
    reviewed_by: NonEmptyStr | None = None
    reviewed_at: AwareDatetime | None = None
    source: JournalSource | None = Field(
        default=None,
        description="Exact Markdown source; absent for manually authored assertions.",
    )

    @model_validator(mode="after")
    def validate_source_text(self) -> Self:
        """Bind a parsed assertion to the exact encoded passage bytes."""
        if (
            self.source is not None
            and hashlib.sha256(self.text.encode("utf-8")).hexdigest()
            != self.source.text_sha256
        ):
            raise ValueError("journal assertion text differs from its source digest")
        return self

    @model_validator(mode="after")
    def validate_review(self) -> Self:
        """Keep review identity and exclusion evidence consistent with status."""
        reviewed = self.reviewed_by is not None and self.reviewed_at is not None
        if (self.reviewed_by is None) != (self.reviewed_at is None):
            raise ValueError("journal review fields must appear together")
        if self.status == "proposed" and reviewed:
            raise ValueError("proposed journal assertion cannot be reviewed")
        if self.status != "proposed" and not reviewed:
            raise ValueError("terminal journal assertion requires a reviewer")
        if self.kind == "exclusion" and not any(
            item.kind in {"measurement", "benchmark", "diagnostic"}
            for item in self.evidence
        ):
            raise ValueError(
                "exclusion requires measurement, benchmark, or diagnostic evidence"
            )
        return self


class DiagnosticVectorView(ProtocolModel):
    """Define one ordered diagnostic vector space."""

    kind: Literal["diagnostic"] = "diagnostic"
    view_id: VectorViewId
    version: NonEmptyStr
    metric_ids: tuple[MetricId, ...] = Field(min_length=1)
    dimensions: int = Field(ge=1)
    distance: Literal["cosine"] = "cosine"

    @model_validator(mode="after")
    def validate_metrics(self) -> Self:
        """Require one stable metric order matching the vector width."""
        if self.metric_ids != tuple(sorted(set(self.metric_ids))):
            raise ValueError("diagnostic metrics must be unique and sorted")
        if len(self.metric_ids) != self.dimensions:
            raise ValueError("diagnostic metric count differs from dimensions")
        return self


class JournalEncoderFile(ProtocolModel):
    """Record the exact local model or tokenizer file used for encoding."""

    path: NonEmptyStr = Field(description="File path within the pinned model snapshot.")
    sha256: SHA256 = Field(description="Digest of the loaded file bytes.")
    bytes: int = Field(ge=0, description="Size of the loaded file.")


class JournalEncoderSpec(ProtocolModel):
    """Pin Qwen weights, preprocessing, and the numerical encoding runtime."""

    model_id: Literal["Qwen/Qwen3-Embedding-0.6B"] = Field(
        default="Qwen/Qwen3-Embedding-0.6B",
        description="Selected learned document encoder on Hugging Face.",
    )
    revision: Literal["97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"] = Field(
        default="97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
        description="Immutable Hub commit used to download model and tokenizer.",
    )
    pooling: Literal["last_token"] = Field(
        default="last_token", description="Select the final token's hidden state."
    )
    normalization: Literal["l2"] = Field(
        default="l2",
        description="Normalize the pooled vector to unit Euclidean length.",
    )
    prompt: Literal[""] = Field(
        default="", description="No instruction is prepended to journal passages."
    )
    truncation: Literal[False] = Field(
        default=False,
        description="Reject overlong passages instead of silently dropping text.",
    )
    max_tokens: Literal[8192] = Field(
        default=8192, description="Maximum tokens accepted for one untruncated passage."
    )
    dimensions: Literal[1024] = Field(
        default=1024, description="Width of each learned journal vector."
    )
    device: Literal["cpu"] = Field(
        default="cpu", description="Encoding device, isolated from experiment hardware."
    )
    dtype: Literal["float32"] = Field(
        default="float32", description="Model and pooled-vector numerical precision."
    )
    attention: Literal["eager"] = Field(
        default="eager",
        description="Attention implementation used for repeatable encoding.",
    )
    threads: Literal[1] = Field(
        default=1,
        description="Intra-op and inter-op CPU thread counts in the encoder process.",
    )
    transformers_version: NonEmptyStr = Field(
        description="Observed Transformers distribution version."
    )
    torch_version: NonEmptyStr = Field(
        description="Observed PyTorch distribution version."
    )
    python_version: NonEmptyStr = Field(
        description="Observed Python version in the encoder process."
    )
    platform: NonEmptyStr = Field(
        description="Observed operating-system and hardware platform."
    )
    tokenizers_version: NonEmptyStr = Field(
        description="Observed native tokenizer distribution version."
    )
    safetensors_version: NonEmptyStr = Field(
        description="Observed model-file loader distribution version."
    )
    files: tuple[JournalEncoderFile, ...] = Field(
        min_length=1,
        description="Sorted byte identities of model and tokenizer snapshot files.",
    )

    @model_validator(mode="after")
    def validate_files(self) -> Self:
        """Require a unique stable file inventory including trained weights."""
        paths = tuple(item.path for item in self.files)
        if paths != tuple(sorted(set(paths))):
            raise ValueError("journal encoder files must be unique and sorted")
        if not any(path.endswith(".safetensors") for path in paths):
            raise ValueError("journal encoder requires trained weight files")
        return self


class JournalEncoding(ProtocolModel):
    """Bind one encoder invocation to its source and preprocessing identities."""

    text_sha256: SHA256 = Field(
        description="Digest of the exact UTF-8 input passed to the tokenizer."
    )
    encoder_sha256: SHA256 = Field(
        description="Digest of the pinned encoder, loaded files, and numerical runtime."
    )
    token_count: int = Field(
        ge=1,
        le=8192,
        description="Observed input token count; no truncation is permitted.",
    )


class JournalVectorView(ProtocolModel):
    """Define one journal embedding space and its immutable embedder."""

    kind: Literal["journal"] = "journal"
    view_id: VectorViewId
    version: NonEmptyStr
    embedder: ResolvedArtifactPointerRef | JournalEncoderSpec = Field(
        description="Immutable embedder artifact or pinned learned-encoder settings."
    )
    dimensions: int = Field(ge=1)
    distance: Literal["cosine"] = "cosine"


VectorViewSpec = Annotated[
    DiagnosticVectorView | JournalVectorView,
    Field(discriminator="kind"),
]


class KnowledgeVector(ProtocolModel):
    """Bind finite values to one source record and vector view."""

    schema_version: Literal[1] = 1
    view: VectorViewSpec
    source: ResolvedFileRef
    values: tuple[float, ...] = Field(min_length=1)
    created_at: AwareDatetime
    encoding: JournalEncoding | None = Field(
        default=None,
        description="Exact-input invocation identity for a learned journal vector.",
    )

    @model_validator(mode="after")
    def validate_values(self) -> Self:
        """Require the exact declared width and finite values."""
        if len(self.values) != self.view.dimensions:
            raise ValueError("vector width differs from its view")
        if not all(math.isfinite(value) for value in self.values):
            raise ValueError("vector values must be finite")
        if isinstance(self.view, JournalVectorView) and isinstance(
            self.view.embedder, JournalEncoderSpec
        ):
            if self.view.dimensions != self.view.embedder.dimensions:
                raise ValueError("journal vector dimensions differ from the encoder")
            if self.encoding is None:
                raise ValueError("learned journal vector requires encoding identity")
            digest = document_digest(self.view.embedder)
            if self.view.version != digest or self.encoding.encoder_sha256 != digest:
                raise ValueError("journal vector encoder identity differs")
        elif self.encoding is not None:
            raise ValueError("encoding identity requires a learned journal encoder")
        return self


KnowledgeRecordKind = Literal["diagnostic", "assertion", "vector"]
KnowledgeRecord = DiagnosticSignature | JournalAssertion | KnowledgeVector
KNOWLEDGE_RECORD_TYPES: dict[KnowledgeRecordKind, type[ProtocolModel]] = {
    "diagnostic": DiagnosticSignature,
    "assertion": JournalAssertion,
    "vector": KnowledgeVector,
}


class KnowledgeRecordEnvelope(ProtocolModel):
    """Pair each record with the discriminator stored on disk."""

    schema_version: Literal[1] = 1
    record_kind: KnowledgeRecordKind
    value: KnowledgeRecord

    @model_validator(mode="after")
    def validate_kind(self) -> Self:
        """Require the discriminator to name the concrete record type."""
        if not isinstance(self.value, KNOWLEDGE_RECORD_TYPES[self.record_kind]):
            raise ValueError("knowledge record kind differs from its value")
        return self


class KnowledgeManifest(ProtocolModel):
    """Link one published record to the preceding knowledge manifest."""

    schema_version: Literal[1] = 1
    record: ResolvedFileRef
    previous: ResolvedFileRef | None = None
    published_at: AwareDatetime


class KnowledgePublicationResult(BaseModel):
    """Return the immutable record and manifest references."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    record: ResolvedFileRef
    manifest: ResolvedFileRef


class DiagnosticQuery(BaseModel):
    """Filter diagnostic signatures by run, stage, or metric."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["diagnostics"] = "diagnostics"

    runs: tuple[RunResultRef, ...] = ()
    stage_ids: tuple[StageId, ...] = ()
    metric_ids: tuple[MetricId, ...] = ()
    limit: int = Field(default=50, ge=1, le=500)
    cursor: str | None = None


class AssertionQuery(BaseModel):
    """Filter journal assertions by review and evidence fields."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["assertions"] = "assertions"

    kinds: tuple[
        Literal["observation", "hypothesis", "decision", "exclusion", "note"], ...
    ] = ()
    statuses: tuple[Literal["proposed", "reviewed", "rejected"], ...] = ()
    evidence_kinds: tuple[JournalEvidenceKind, ...] = ()
    limit: int = Field(default=50, ge=1, le=500)
    cursor: str | None = None


class SimilarityQuery(BaseModel):
    """Rank vectors inside one exact view after exact filters."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["similar"] = "similar"

    view_id: VectorViewId
    view_version: NonEmptyStr
    values: tuple[float, ...] = Field(min_length=1)
    metric_ids: tuple[MetricId, ...] = ()
    assertion_statuses: tuple[Literal["proposed", "reviewed", "rejected"], ...] = ()
    limit: int = Field(default=20, ge=1, le=500)

    @model_validator(mode="after")
    def validate_values(self) -> Self:
        """Reject non-finite query vectors."""
        if not all(math.isfinite(value) for value in self.values):
            raise ValueError("similarity values must be finite")
        return self


KnowledgeQuery = Annotated[
    DiagnosticQuery | AssertionQuery | SimilarityQuery,
    Field(discriminator="kind"),
]


class CatalogKnowledgeRecord(BaseModel):
    """Return one immutable reference and its parsed knowledge record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    reference: ResolvedFileRef
    record: KnowledgeRecordEnvelope


class SimilarityMatch(BaseModel):
    """Return one exact-distance vector match and its source record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: CatalogKnowledgeRecord
    vector: ResolvedFileRef
    distance: float = Field(ge=0.0, allow_inf_nan=False)


class KnowledgePage(BaseModel):
    """Return one deterministic page of knowledge records."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[CatalogKnowledgeRecord, ...]
    next_cursor: str | None = None


class SimilarityPage(BaseModel):
    """Return one bounded exact-distance result."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    items: tuple[SimilarityMatch, ...]


@contextmanager
def _repository_lock(root: Path) -> Iterator[None]:
    """Reject concurrent knowledge-head writers with one exclusive lock file."""
    path = root / ".viper/knowledge/head.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as error:
        raise RuntimeError("knowledge head is locked by another publisher") from error
    os.close(descriptor)
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


class KnowledgeStore:
    """Publish knowledge records and one immutable manifest chain."""

    def __init__(self, root: Path, destination: StorageDestination):
        """Bind publication to one root and storage destination."""
        self.root = root.resolve(strict=True)
        self.destination = destination
        self.head = self.root / ".viper/knowledge/head.json"

    def _previous(self) -> ResolvedFileRef | None:
        """Load the current manifest reference when a head exists."""
        if not self.head.is_file():
            return None
        return TypeAdapter(ResolvedFileRef).validate_json(self.head.read_bytes())

    def _record(self, reference: ResolvedFileRef) -> KnowledgeRecordEnvelope:
        """Load and verify one locally published knowledge record."""
        if not isinstance(reference.stored_at, LocalFileRef):
            raise ValueError("knowledge verification currently requires local files")
        raw = local_artifact_store(reference.stored_at).read(reference.stored_at)
        if len(raw) != reference.bytes:
            raise ValueError("knowledge record byte count differs")
        if hashlib.sha256(raw).hexdigest() != reference.sha256:
            raise ValueError("knowledge record digest differs")
        return KnowledgeRecordEnvelope.model_validate(parse_yaml_bytes(raw))

    def _replace_head(self, reference: ResolvedFileRef) -> None:
        """Atomically replace the local discovery pointer."""
        replace_synchronized(self.head, reference.model_dump_json().encode())

    def publish(
        self,
        value: KnowledgeRecord,
    ) -> KnowledgePublicationResult:
        """Validate and publish a record under its concrete type."""
        kind = next(
            kind
            for kind, types in KNOWLEDGE_RECORD_TYPES.items()
            if isinstance(value, types)
        )
        if isinstance(value, JournalAssertion):
            if value.source is not None:
                reference = value.source.document
                if not isinstance(reference.stored_at, LocalFileRef):
                    raise ValueError("journal source verification requires local files")
                raw = local_artifact_store(reference.stored_at).read(
                    reference.stored_at
                )
                if (
                    len(raw) != reference.bytes
                    or hashlib.sha256(raw).hexdigest() != reference.sha256
                ):
                    raise ValueError("journal source document identity differs")
                passage = raw[value.source.byte_start : value.source.byte_end]
                if passage != value.text.encode("utf-8"):
                    raise ValueError(
                        "journal source passage differs from assertion text"
                    )
        elif isinstance(value, KnowledgeVector):
            source = self._record(value.source).value
            expected = (
                DiagnosticSignature
                if isinstance(value.view, DiagnosticVectorView)
                else JournalAssertion
            )
            if not isinstance(source, expected):
                raise ValueError("knowledge vector source differs from its view")
            if value.encoding is not None and isinstance(source, JournalAssertion):
                if (
                    source.source is None
                    or value.encoding.text_sha256 != source.source.text_sha256
                ):
                    raise ValueError(
                        "journal vector text identity differs from its source"
                    )
        envelope = KnowledgeRecordEnvelope(record_kind=kind, value=value)
        raw = serialize_document(envelope)
        record_path = f"knowledge/records/{hashlib.sha256(raw).hexdigest()}.yaml"
        with _repository_lock(self.root):
            record = ArtifactStore(self.root).write(
                {record_path: raw},
                destination=self.destination if current_session() is None else None,
            )[record_path]
            manifest = KnowledgeManifest(
                record=record,
                previous=self._previous(),
                published_at=value.created_at,
            )
            manifest_raw = serialize_document(manifest)
            manifest_path = (
                f"knowledge/manifests/{hashlib.sha256(manifest_raw).hexdigest()}.yaml"
            )
            manifest_ref = ArtifactStore(self.root).write(
                {manifest_path: manifest_raw},
                destination=self.destination if current_session() is None else None,
            )[manifest_path]
            self._replace_head(manifest_ref)
        return KnowledgePublicationResult(record=record, manifest=manifest_ref)


def knowledge(
    *,
    root: Path | None = None,
    destination: StorageDestination | None = None,
) -> KnowledgeStore:
    """Open the knowledge store for one repository."""
    repository_root = (
        Path.cwd().resolve() if root is None else root.resolve(strict=True)
    )
    selected = destination or load_storage_settings(repository_root).destination
    return KnowledgeStore(repository_root, selected)


__all__ = [
    "AssertionQuery",
    "AssertionId",
    "CatalogKnowledgeRecord",
    "DiagnosticComponent",
    "DiagnosticQuery",
    "DiagnosticSignature",
    "DiagnosticVectorView",
    "JournalAssertion",
    "JournalSource",
    "JournalEncoderFile",
    "JournalEncoderSpec",
    "JournalEncoding",
    "JournalEvidence",
    "JournalEvidenceKind",
    "JournalVectorView",
    "KnowledgeManifest",
    "KnowledgePage",
    "KnowledgeQuery",
    "KnowledgePublicationResult",
    "KnowledgeRecord",
    "KnowledgeRecordEnvelope",
    "KnowledgeRecordKind",
    "KnowledgeStore",
    "KnowledgeVector",
    "SimilarityMatch",
    "SimilarityPage",
    "SimilarityQuery",
    "VectorViewId",
    "VectorViewSpec",
    "diagnostic_component_sha256",
    "knowledge",
]
