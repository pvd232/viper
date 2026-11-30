"""Read saved run dependencies through their original references."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, SerializeAsAny

from ._cloud import PublicationSource, canonical_json_bytes
from ._git_proof import proof_member_path
from ._offload import current_session
from ._schema import ArtifactName, ProtocolModel
from ._source import RunFetcher
from ._verification.paths import (
    benchmark_spec_path,
    experiment_spec_path,
    run_root,
    variant_spec_path,
)
from .artifact_values import (
    ArtifactPointer,
    ResolvedArtifact,
    ResolvedSingleFileArtifact,
    StageArtifactRef,
)
from .benchmark import BenchmarkResult, BenchmarkSpec
from .experiments import ExperimentSpec, VariantSpec
from .ids import InputName, StageId
from .inputs import ResolvedExternalInputRef, StoredInputRef
from .metrics import MetricVerificationReceipt
from .references import (
    ArtifactPointerRef,
    GitFileRef,
    GitSource,
    LocalStageResultSnapshotRef,
    ResolvedArtifactPointerRef,
    ResolvedBenchmarkResultRef,
    ResolvedBenchmarkSpecRef,
    ResolvedFileRef,
    ResolvedGitFileRef,
    RunPlanRef,
    RunResultRef,
    SnapshotFileRef,
    StageResultRef,
    StageResultSnapshotRef,
    StorageModel,
    resolve_snapshot_file_ref,
    snapshot_for,
    snapshot_location,
)
from .repository import read_source
from .reuse import ResolvedStageReuseRef, StageReuseReceipt
from .runs import ResolvedAttemptRef, RunAttempt, RunPlan, RunResult
from .serialization import (
    load_stage_document,
    load_stage_result_document,
    parse_yaml_bytes,
)
from .stages import StageApplication, StageResult
from .storage import ArtifactStore, snapshot_file
from .verification import select_artifact_in_run, verify_pointer_producer
from .workspace import workspace_policy

_DocumentDecoder = Callable[[object], BaseModel]
SourceSnapshot = StageResultSnapshotRef | GitSource


class _ReadBudget(Protocol):
    """Reuse the existing transfer budget while discovering a graph."""

    def prepare_reader(self, fetcher: RunFetcher) -> None:
        """Configure the clients already used by this reader."""
        ...

    def check(self, snapshot_bytes: int = 0, largest_file: int = 0) -> None:
        """Check space before reading the selected files."""
        ...


class PromotionInventory(ProtocolModel):
    """Name the runs and files that an additional publication must contain."""

    schema_version: Literal[1] = Field(
        default=1, description="Inventory format version."
    )
    roots: tuple[RunResultRef, ...] = Field(
        min_length=1, description="Runs to publish."
    )
    supporting_roots: tuple[
        SerializeAsAny[
            StageResultRef | ResolvedFileRef | RunResultRef | ResolvedBenchmarkResultRef
        ],
        ...,
    ] = Field(
        default=(),
        description="Additional saved runs, stages, and source files.",
    )
    required_files: dict[str, ResolvedFileRef] = Field(
        description="Expected files, keyed by their role in the application."
    )


class RunGraphReader:
    """Follow the complete saved graph through its existing typed references."""

    def __init__(
        self,
        *,
        fetcher: RunFetcher,
        error_type: type[Exception] = ValueError,
    ) -> None:
        """Use the caller's file resolver and error type."""
        self.fetcher = fetcher
        self.error_type = error_type
        self._read_budget: _ReadBudget | None = None
        self.source_files: dict[StorageModel, tuple[int, str]] = {}
        self.source_members: dict[SourceSnapshot, tuple[StorageModel, ...]] = {}
        self.dependencies: dict[SourceSnapshot, set[SourceSnapshot]] = {}
        self.documents: dict[SourceSnapshot, dict[str, BaseModel]] = {}
        self._reading: list[StorageModel] = []

    def _record_file(self, location: StorageModel, size: int, digest: str) -> None:
        """Record a file once and reject conflicting sizes or hashes."""
        previous = self.source_files.get(location)
        if previous is not None and previous != (size, digest):
            raise self.error_type("conflicting source identity")
        self.source_files[location] = (size, digest)

    def discover_snapshot(self, snapshot: SourceSnapshot) -> None:
        """List a snapshot's files before reading any artifact bodies."""
        if snapshot in self.source_members or isinstance(snapshot, GitSource):
            return
        locations = []
        for member in self.fetcher.snapshot_files(snapshot):
            reference = resolve_snapshot_file_ref(snapshot, member)
            self._record_file(reference.stored_at, member.bytes, member.sha256)
            locations.append(reference.stored_at)
        self.source_members[snapshot] = tuple(locations)

    def discover_inventory(
        self, inventory: PromotionInventory
    ) -> tuple[SourceSnapshot, ...]:
        """List the required files and return snapshots in dependency order."""
        for reference in inventory.roots:
            self.discover_reference(reference, RunResult.model_validate)
        for reference in inventory.supporting_roots:
            self.discover_typed(reference)
        for role, reference in inventory.required_files.items():
            actual = self.source_files.get(reference.stored_at)
            if actual is None:
                raise self.error_type(f"inventory item is unreachable: {role}")
            self._record_file(reference.stored_at, reference.bytes, reference.sha256)
        ordered: list[SourceSnapshot] = []
        active: set[SourceSnapshot] = set()
        complete: set[SourceSnapshot] = set()

        def visit(snapshot: SourceSnapshot) -> None:
            """Place each dependency before the snapshot that uses it."""
            if snapshot in active:
                raise self.error_type("storage cycle")
            if snapshot in complete:
                return
            active.add(snapshot)
            for child in sorted(
                self.dependencies.get(snapshot, ()), key=lambda x: x.model_dump_json()
            ):
                visit(child)
            active.remove(snapshot)
            complete.add(snapshot)
            ordered.append(snapshot)

        for snapshot in self.source_members:
            visit(snapshot)
        if self._read_budget is not None:
            self._read_budget.prepare_reader(self.fetcher)
            for locations in self.source_members.values():
                sizes = [self.source_files[file][0] for file in locations]
                self._read_budget.check(sum(sizes), max(sizes, default=0))
        return tuple(ordered)

    def read_document(self, reference: ResolvedFileRef) -> bytes:
        """Read a run document through the supplied fetcher."""
        try:
            if self._read_budget is not None:
                self._read_budget.check(reference.bytes, reference.bytes)
            return self.fetcher.read(reference)
        except Exception as err:
            raise self.error_type("source run graph is unavailable") from err

    @staticmethod
    def document_decoder(reference: ResolvedFileRef) -> _DocumentDecoder | None:
        """Select a document schema from the reference's protocol role."""
        if isinstance(reference, RunResultRef):
            return RunResult.model_validate
        if isinstance(reference, RunPlanRef):
            return RunPlan.model_validate
        if isinstance(reference, ResolvedAttemptRef):
            return RunAttempt.model_validate
        if isinstance(reference, ResolvedArtifactPointerRef):
            return ArtifactPointer.model_validate
        if isinstance(reference, ResolvedStageReuseRef):
            return StageReuseReceipt.model_validate
        if isinstance(reference, ResolvedBenchmarkSpecRef):
            return BenchmarkSpec.model_validate
        if isinstance(reference, ResolvedBenchmarkResultRef):
            return BenchmarkResult.model_validate
        return None

    def discover_reference(
        self,
        reference: ResolvedFileRef,
        decoder: _DocumentDecoder | None = None,
    ) -> None:
        """Record a file and follow the links in its saved document."""
        location = reference.stored_at
        self._record_file(location, reference.bytes, reference.sha256)
        snapshot = snapshot_for(location)
        self.discover_snapshot(snapshot)
        if self._reading:
            parent = snapshot_for(self._reading[-1])
            if parent != snapshot:
                self.dependencies.setdefault(parent, set()).add(snapshot)
        selected_decoder = decoder or self.document_decoder(reference)
        if selected_decoder is None:
            return
        if location in self._reading:
            raise self.error_type("storage cycle")
        documents = self.documents.setdefault(snapshot, {})
        if location.path in documents:
            return
        self._reading.append(location)
        try:
            document = selected_decoder(parse_yaml_bytes(self.read_document(reference)))
            documents[location.path] = document
            if isinstance(document, RunPlan):
                self.discover_plan_members(snapshot, document)
            if isinstance(document, StageResult):
                self.discover_reference(document.application, load_stage_document)
            if isinstance(document, RunAttempt):
                for metric in document.metric_verification_files:
                    self.discover_reference(
                        metric, MetricVerificationReceipt.model_validate
                    )
            if isinstance(document, BenchmarkResult):
                for metric in document.metrics:
                    self.discover_reference(
                        metric.candidate_verification,
                        MetricVerificationReceipt.model_validate,
                    )
                    self.discover_reference(
                        metric.confirmation_verification,
                        MetricVerificationReceipt.model_validate,
                    )
            if isinstance(document, StageReuseReceipt):
                for metric in document.metrics:
                    if metric.verification is not None:
                        self.discover_reference(
                            metric.verification,
                            MetricVerificationReceipt.model_validate,
                        )
            self.discover_typed(document)
        except self.error_type:
            raise
        except Exception as error:
            raise self.error_type("source run graph is unavailable") from error
        finally:
            self._reading.pop()

    def discover_snapshot_document(
        self,
        snapshot: SourceSnapshot,
        identity: SnapshotFileRef,
        decoder: _DocumentDecoder,
    ) -> None:
        """Follow a document using its snapshot, path, size, and hash."""
        self.discover_reference(resolve_snapshot_file_ref(snapshot, identity), decoder)

    def discover_plan_document(
        self,
        snapshot: SourceSnapshot,
        path: str,
        decoder: _DocumentDecoder,
    ) -> None:
        """Read a saved plan file and follow its references."""
        location = snapshot_location(snapshot, path)
        if isinstance(snapshot, GitSource):
            identity = snapshot_file(path, self.fetcher(location))
        else:
            if location not in self.source_members[snapshot]:
                raise self.error_type("plan document is missing from snapshot")
            size, digest = self.source_files[location]
            identity = SnapshotFileRef(path=path, bytes=size, sha256=digest)
        self.discover_snapshot_document(snapshot, identity, decoder)

    def discover_plan_members(
        self,
        snapshot: SourceSnapshot,
        run: RunPlan,
    ) -> None:
        """Register every typed document selected by one frozen run plan."""
        self.discover_plan_document(
            snapshot,
            experiment_spec_path(run.experiment_id),
            ExperimentSpec.model_validate,
        )
        self.discover_plan_document(
            snapshot,
            variant_spec_path(run.experiment_id, run.variant_id),
            VariantSpec.model_validate,
        )
        for stage in run.stages:
            self.discover_snapshot_document(
                snapshot,
                SnapshotFileRef(
                    path=stage.spec,
                    sha256=stage.sha256,
                    bytes=stage.bytes,
                ),
                load_stage_document,
            )
        if run.benchmark_id is not None:
            self.discover_plan_document(
                snapshot,
                benchmark_spec_path(run.benchmark_id),
                BenchmarkSpec.model_validate,
            )

    def discover_stage_reference(self, reference: StageResultRef) -> None:
        """Register the resolved stage document selected by a stage reference."""
        self.discover_snapshot_document(
            reference.snapshot,
            reference.resolved_spec,
            load_stage_result_document,
        )

    def discover_typed(self, value: Any) -> None:
        """Walk typed objects and register every referenced protocol document."""
        if isinstance(value, ArtifactPointerRef):
            raw = self.fetcher(value)
            reference = ResolvedArtifactPointerRef(
                stored_at=value, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw)
            )
            self.discover_reference(reference)
            return
        if isinstance(value, SnapshotFileRef) and self._reading:
            snapshot = snapshot_for(self._reading[-1])
            reference = resolve_snapshot_file_ref(snapshot, value)
            if reference.stored_at in self.source_files:
                self._record_file(reference.stored_at, value.bytes, value.sha256)
            return
        if isinstance(value, StageResultRef):
            self.discover_stage_reference(value)
            return
        if isinstance(value, ResolvedFileRef):
            self.discover_reference(value)
            return
        if isinstance(value, BaseModel):
            for item in value.__dict__.values():
                self.discover_typed(item)
            for item in (value.model_extra or {}).values():
                self.discover_typed(item)
            return
        if isinstance(value, dict):
            for item in value.values():
                self.discover_typed(item)
            return
        if isinstance(value, (list, tuple)):
            for item in value:
                self.discover_typed(item)


def register_stage_artifacts(
    store: ArtifactStore,
    stage_id: StageId,
    snapshot: StageResultSnapshotRef,
    artifacts: Mapping[ArtifactName, ResolvedArtifact],
    captured: Mapping[InputName, SnapshotFileRef],
) -> None:
    """Register whole output artifacts and captured input files once."""
    for name, artifact in artifacts.items():
        store.registry.register_artifact(
            snapshot,
            StageArtifactRef(stage_id=stage_id, artifact_name=name),
            artifact,
        )
    for member in captured.values():
        store.registry.register_artifact(
            snapshot,
            member.path,
            ResolvedSingleFileArtifact(relative_path=member.path, file=member),
        )


def enroll_run(
    root: Path,
    reference: RunResultRef,
    *,
    trusted_source_repositories: frozenset[str] = frozenset(),
    benchmark_result: ResolvedBenchmarkResultRef | None = None,
) -> tuple[StageResultSnapshotRef, ...]:
    """Verify a saved producer and enroll its unchanged dependency graph."""
    session = current_session()
    if session is None:
        raise ValueError("run enrollment requires a workflow")
    source = read_source(root)
    policy = workspace_policy(source, trusted_source_repositories)
    key = (reference, benchmark_result, policy)
    previous = session.enrolled_runs.get(key)
    if previous is not None:
        return previous
    store = ArtifactStore(root)
    fetcher = RunFetcher(root, store, str(source.repository))
    terminal = RunResult.model_validate(parse_yaml_bytes(fetcher.read(reference)))
    plan = RunPlan.model_validate(parse_yaml_bytes(fetcher.read(terminal.spec)))
    pointer = ArtifactPointer(
        run=reference, artifact=plan.estimator, benchmark_result=benchmark_result
    )
    producer = verify_pointer_producer(
        pointer,
        policy=policy,
        fetcher=fetcher,
    )
    if benchmark_result is not None:
        select_artifact_in_run(
            pointer, verified_run=producer, policy=policy, fetcher=fetcher
        )
    reader = RunGraphReader(fetcher=fetcher)
    ordered = reader.discover_inventory(
        PromotionInventory(
            roots=(reference,),
            supporting_roots=() if benchmark_result is None else (benchmark_result,),
            required_files={},
        )
    )
    admitted: list[StageResultSnapshotRef] = []
    for snapshot in ordered:
        if isinstance(snapshot, GitSource):
            files: dict[str, PublicationSource] = {}
            for location, (size, digest) in reader.source_files.items():
                if (
                    not isinstance(location, GitFileRef)
                    or snapshot_for(location) != snapshot
                ):
                    continue
                file = ResolvedGitFileRef(stored_at=location, sha256=digest, bytes=size)
                files[location.path] = fetcher.path(file)
                proof = store.registry.git_file_proof(location)
                if proof is None or proof.reference != file:
                    raise ValueError(
                        "producer Git file has no matching membership proof"
                    )
                files[proof_member_path(file)] = canonical_json_bytes(proof)
            if files:
                published, _ = store._publish(files, path_custody="cache")
                admitted.append(published)
            continue
        members = fetcher.snapshot_files(snapshot)
        if isinstance(snapshot, LocalStageResultSnapshotRef):
            for member in members:
                file = resolve_snapshot_file_ref(snapshot, member)
                adopted = store.adopt_verified_reference(file, fetcher.path(file))
                fetcher.remember_path(file, adopted)
        else:
            store.snapshot_files(snapshot)
        registered = store.registry.snapshot(snapshot)
        if registered is None:
            raise ValueError("producer snapshot was not registered")
        session.admit(registered.inventory)
        admitted.append(snapshot)
    for documents in reader.documents.values():
        for document in documents.values():
            if not isinstance(document, RunAttempt):
                continue
            for stage in document.resolved_stages:
                resolved = reader.documents.get(stage.snapshot, {}).get(
                    stage.resolved_spec.path
                )
                if not isinstance(resolved, StageResult):
                    raise ValueError("producer stage record is missing")
                captured = {
                    name: value.file
                    for name, value in getattr(resolved, "inputs", {}).items()
                    if isinstance(value, ResolvedExternalInputRef)
                }
                register_stage_artifacts(
                    store, stage.stage_id, stage.snapshot, resolved.artifacts, captured
                )
    sources = tuple(dict.fromkeys(admitted))
    session.enrolled_runs[key] = sources
    if reference.stored_at.path == f"{run_root(plan)}/resolved.yaml":
        session.record_terminal(reference)
    if benchmark_result is not None:
        session.record_terminal(benchmark_result)
    return sources


def enroll_plan_inputs(
    root: Path,
    run: RunPlan,
    *,
    stages: Mapping[StageId, StageApplication],
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> None:
    """Protect saved producer inputs before their run is scheduled."""
    if current_session() is None:
        return
    repository = str(read_source(root).repository)
    if repository != str(run.source.repository):
        raise ValueError("Git origin differs from RunPlan.source.repository")
    fetcher = RunFetcher(root, ArtifactStore(root), repository)
    for stage in run.stages:
        spec = stages[stage.stage_id]
        for input_ref in getattr(spec, "inputs", {}).values():
            if not isinstance(input_ref, StoredInputRef):
                continue
            pointer_ref = input_ref.pointer
            raw = (
                fetcher.read(pointer_ref)
                if isinstance(pointer_ref, ResolvedFileRef)
                else fetcher(pointer_ref)
            )
            pointer = ArtifactPointer.model_validate(parse_yaml_bytes(raw))
            enroll_run(
                root,
                pointer.run,
                benchmark_result=pointer.benchmark_result,
                trusted_source_repositories=trusted_source_repositories,
            )
