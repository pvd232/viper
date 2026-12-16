"""Publish portable metric results through VIPER's ordinary artifact store."""

from __future__ import annotations

import json
import os
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, Self

from pydantic import Field, model_validator

from . import _portable_execution as execution
from . import _portable_trace as tracing
from . import diagnostics
from ._cloud import canonical_json_bytes
from ._diagnostic import Authorization, Origin
from ._file_identity import identify_path, open_file
from ._portable_plan import Plan
from ._schema import ProtocolModel, RelPath
from ._storage_registry import StorageRegistryError
from ._verification.paths import run_root
from .artifact_values import ArtifactPointer
from .evidence import VerificationError
from .metrics import MeasurementAddress
from .references import FileIdentity, ResolvedFileRef
from .repository import resolve_path
from .runs import RunAttempt, RunPlan
from .storage import ArtifactStore, LocalStoreError
from .workspace import RunWorkspaceLock


def result_path(owner: Origin, run: RunPlan | None = None) -> str:
    """Use one deterministic verification path per authorized output."""
    if run is not None and run.run_id != owner.run:
        raise VerificationError("different producing run")
    root = owner.run if run is None else run_root(run)
    return (
        f"{root}/attempts/{owner.attempt}/metric_verification/"
        f"{owner.stage}.portable.json"
    )


def _matches(reference: ResolvedFileRef, identity: FileIdentity) -> bool:
    """Compare content independently of the current storage location."""
    return (reference.sha256, reference.bytes) == (identity.sha256, identity.bytes)


class MetricResult(ProtocolModel):
    """One multi-field artifact with both worker traces and all audit dependencies."""

    schema_version: Literal[2] = Field(description="Portable verification format.")
    path: RelPath = Field(description="Owning attempt's registered verification file.")
    authorization: Authorization = Field(
        description="Producing run, approved formula and two execution IDs."
    )
    calculation: execution.Record = Field(
        description="Plan, ordered field bits, input uses and execution traces."
    )
    source: ResolvedFileRef = Field(description="Exact original input for an audit.")
    checker: ResolvedFileRef = Field(description="Pinned Lean checker for an audit.")

    @model_validator(mode="after")
    def check_evidence(self) -> Self:
        """Check internal bindings without opening the input file or invoking Lean."""
        owner = self.authorization.origin
        if not (
            self.path == result_path(owner)
            or self.path.endswith("/" + result_path(owner))
        ):
            raise VerificationError("result path differs from its producing run")
        record = self.calculation
        plan = record.plan
        execution.check_bindings(plan, self.authorization, record)
        if not _matches(self.source, plan.source.identity) or not _matches(
            self.checker, plan.checker
        ):
            raise VerificationError("different portable audit dependencies")
        if tuple(name for name, _ in record.measurement.result) != tuple(
            f.name for f in plan.fields
        ):
            raise VerificationError("different portable result fields")
        for worker in (record.measurement, record.verification):
            scope = tracing.scope(self.authorization, worker.purpose)
            if (
                worker.trace.authorization != scope.authorization
                or worker.trace.execution != worker.execution
                or worker.trace.purpose != worker.purpose
                or worker.trace_sha256 != tracing.digest(worker.trace, worker.result)
            ):
                raise VerificationError("detached portable worker evidence")
        return self

    @property
    def fields(self) -> dict[str, float]:
        """Read the original binary64 values in the order requested."""
        return {
            name: struct.unpack(">d", bits.to_bytes(8, "big"))[0]
            for name, bits in self.calculation.measurement.result
        }

    def __getitem__(self, field: str) -> float:
        """Select one named output for downstream use."""
        return self.fields[field]

    def address(self, field: str) -> MeasurementAddress:
        """Retain the producing run and field ordinal in the verification file."""
        return self.calculation.address(field)._replace(file=self.path)


def decode_result(document: object) -> MetricResult:
    """Decode JSON arrays through the strict wire schema after document resolution."""
    return MetricResult.model_validate_json(json.dumps(document))


def _read_dependency(path: Path, identity: FileIdentity) -> bytes:
    """Capture the verified bytes even if the original path later disappears."""
    with open_file(path, expected=identity) as stream:
        return stream.read()


def execute(
    plan: Plan,
    *,
    artifact: Path,
    checker: Path,
    origin: Origin | None = None,
    run: RunPlan | None = None,
) -> ResolvedFileRef:
    """Publish a verified result last. Its resolved reference is the result ID."""
    store = ArtifactStore()
    owner = origin if origin is not None else diagnostics.new_origin("portable")
    key = result_path(owner, run)
    lock_root = resolve_path(
        store.repository_root, ".viper/locks/metrics", operation="write"
    )
    with RunWorkspaceLock.for_run(lock_root, owner.run):
        if store.registry.references_at(key):
            raise VerificationError("metric output already published")
        auth = diagnostics._authorize(owner, execution.fingerprint(plan))
        record = execution.compute_verified(plan, auth, artifact, checker)

        # Archive verified dependencies before making a result discoverable.
        # Identical file bytes reuse the store's existing content-addressed cache.
        source_name = f"portable/inputs/{plan.source.identity.sha256}.npz"
        checker_name = f"portable/checkers/{plan.checker.sha256}"
        deps = store.write(
            {
                source_name: _read_dependency(artifact, plan.source.identity),
                checker_name: _read_dependency(checker, plan.checker),
            }
        )
        result = MetricResult(
            schema_version=2,
            path=key,
            authorization=auth,
            calculation=record,
            source=deps[source_name],
            checker=deps[checker_name],
        )
        return store.write({key: canonical_json_bytes(result)})[key]


def for_origin(origin: Origin) -> ResolvedFileRef:
    """Find an unambiguous standalone output in the trusted workspace inventory."""
    try:
        matches = ArtifactStore().registry.references_at(result_path(origin))
    except (StorageRegistryError, ValueError, OSError) as exc:
        raise VerificationError("missing metric publication") from exc
    if len(matches) != 1:
        raise VerificationError("missing or ambiguous metric publication")
    return matches.pop()


def for_attempt(
    origin: Origin, attempt: RunAttempt, run: RunPlan | None = None
) -> ResolvedFileRef:
    """Select the exact reference retained by a verified producing run attempt."""
    matches = [
        ref
        for ref in attempt.metric_verification_files
        if ref.stored_at.path == result_path(origin, run)
    ]
    if (
        attempt.status != "succeeded"
        or attempt.attempt_id != origin.attempt
        or not any(stage.stage_id == origin.stage for stage in attempt.resolved_stages)
        or len(matches) != 1
    ):
        raise VerificationError("metric is not bound to the producing attempt")
    return matches[0]


def _match_output(
    run: RunPlan, attempt: RunAttempt, stage: str, selected: ResolvedFileRef
) -> ResolvedFileRef:
    """Require the exact path, size and digest even across storage locations."""
    owner = Origin(
        run=run.run_id,
        attempt=attempt.attempt_id,
        stage=stage,
        file=f"{run.run_id}/attempts/{attempt.attempt_id}/{stage}/observations.json",
    )
    recorded = for_attempt(owner, attempt, run)
    if recorded.snapshot_member() != selected.snapshot_member():
        raise VerificationError("stage result differs from the attempt's metric")
    return selected


def _from_pointer(pointer: ArtifactPointer) -> ResolvedFileRef:
    """Use the same verified producer and snapshot inventory as artifact reads."""
    from ._artifact_selection import artifact_producer  # noqa: PLC0415
    from .execution._materialization import _bound_members  # noqa: PLC0415
    from .storage import workflow  # noqa: PLC0415
    from .verification import select_artifact_in_run  # noqa: PLC0415

    root = ArtifactStore().repository_root
    with workflow(root):
        fetcher, policy, selection, producer = artifact_producer(
            root, pointer.run, pointer.artifact, pointer.benchmark_result, frozenset()
        )
        if producer.result.status != "succeeded":
            raise VerificationError("no successful metric attempt")
        with fetcher:
            attempt, stage, _, _, output = select_artifact_in_run(
                selection, verified_run=producer, policy=policy, fetcher=fetcher
            )
            if output.kind != "file":
                raise VerificationError("metric result must be one artifact file")
            selected = _bound_members(stage, output, fetcher)[None]
            return _match_output(producer.plan.run, attempt, stage.stage_id, selected)


def load(result_id: ResolvedFileRef | ArtifactPointer) -> MetricResult:
    """Load an exact verified output without opening any audit dependencies."""
    managed = isinstance(result_id, ArtifactPointer)
    if isinstance(result_id, ArtifactPointer):
        ref = _from_pointer(result_id)
    elif isinstance(result_id, ResolvedFileRef):
        ref = result_id
    else:
        raise VerificationError("expected a trusted metric result reference")
    try:
        store = ArtifactStore()
        # A file identity tells us which bytes to fetch. The producing attempt
        # or standalone workspace must independently authorize that identity.
        if not managed:
            if ref.stored_at.path.startswith("experiments/"):
                raise VerificationError(
                    "managed metrics require a producing run pointer"
                )
            if store.registry.references_at(ref.stored_at.path) != {ref}:
                raise VerificationError(
                    "unregistered or ambiguous metric result artifact"
                )
        raw = store.read(ref)
        result = MetricResult.model_validate_json(raw)
        if not managed and result.path != result_path(result.authorization.origin):
            raise VerificationError("invalid standalone metric path")
        if ref.stored_at.path != result.path:
            raise VerificationError("different producing run or metric path")
        return result
    except VerificationError:
        raise
    except (ValueError, StorageRegistryError, LocalStoreError, OSError) as exc:
        raise VerificationError("invalid or missing metric result artifact") from exc


def _trusted_checker(identity: FileIdentity) -> None:
    """Require independent approval before executing any stored program bytes."""
    approved = os.environ.get("VIPER_CHECKER_SHA256")
    if approved is None:
        binary = (
            Path(__file__).resolve().parents[2]
            / "lean/.lake/build/bin/verifyPortableOutput"
        )
        if binary.is_file():
            approved = identify_path(binary)[0].sha256
    if identity.sha256 != approved:
        raise VerificationError("audit checker differs from the trusted installation")


def audit(result_id: ResolvedFileRef | ArtifactPointer) -> MetricResult:
    """Recover both dependencies and reproduce the calculation from original bytes."""
    saved = load(result_id)
    plan = saved.calculation.plan
    _trusted_checker(plan.checker)
    store = ArtifactStore()
    source = store.resolve(saved.source)
    with TemporaryDirectory() as folder:
        # Execute only a private copy. Leave the shared artifact cache immutable.
        binary = Path(folder) / "verifyPortableOutput"
        binary.write_bytes(store.read(saved.checker))
        identify_path(binary, expected=plan.checker)
        binary.chmod(0o700)
        execution.check_original(
            plan, saved.authorization, saved.calculation, source, binary
        )
    return saved
