"""Publish portable metric results through VIPER's ordinary artifact store."""

from __future__ import annotations

import json
import os
import secrets
import struct
from collections.abc import Iterator
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, Self

from pydantic import Field, TypeAdapter, model_validator

from . import _portable_execution as execution
from . import _portable_summary as summary
from . import _portable_trace as tracing
from . import diagnostics
from . import ontology as o
from ._cloud import canonical_json_bytes
from ._diagnostic import Authorization, Origin
from ._file_identity import identify_path, open_file
from ._portable_plan import Plan
from ._projections import SUMMARY_FIELDS
from ._schema import ProtocolModel, RelPath
from ._storage_registry import StorageRegistryError
from ._verification.paths import run_root
from .artifact_values import ArtifactPointer
from .evidence import VerificationError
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


class MetricEvidence(ProtocolModel):
    """One ordered measurement or group summary with its audit dependencies."""

    schema_version: Literal[3] = Field(description="Portable verification format.")
    path: RelPath = Field(description="Owning attempt's registered verification file.")
    authorization: Authorization = Field(
        description="Producing run, approved formula and two execution IDs."
    )
    calculation: execution.Record | summary.Fields = Field(
        description="Worker evidence or independently checked grouped statistics."
    )
    source: ResolvedFileRef | o.Application = Field(
        description="Original file or ordered field selection for an audit."
    )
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
        if isinstance(record, tuple):
            if not isinstance(self.source, o.Application) or (
                self.authorization.plan != fingerprint(self.source, self.checker)
            ):
                raise VerificationError("different summary selection or checker")
            names = [key for key, _ in self.source.arguments]
            count = sum(k.startswith("subject_") for k in names)
            excluded = sum(k.startswith("exclusion_") for k in names)
            if tuple(k for k, _ in record) != SUMMARY_FIELDS:
                raise VerificationError("different aggregate fields")
            n, ties, mean, rate = (q for _, q in record)
            if n is None or n != count - excluded or n < 0:
                raise VerificationError("summary differs from retained membership")
            if (
                ties is None
                or ties.denominator != 1
                or not 0 <= ties <= n
                or (mean is None) != (n == 0)
                or (rate is None) != (n == 0)
                or (
                    rate is not None
                    and ((rate * n).denominator != 1 or not 0 <= rate * n <= n - ties)
                )
            ):
                raise VerificationError("inconsistent aggregate fields")
            return self
        if not isinstance(self.source, ResolvedFileRef):
            raise VerificationError("expected original metric input")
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
        if tuple(name for name, _ in record.measurement.exact) != tuple(
            f.name for f in plan.fields
        ):
            raise VerificationError("different exact result fields")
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
    def fields(self) -> dict[str, float | None]:
        """Read the original binary64 values in the order requested."""
        if isinstance(self.calculation, tuple):
            return {k: None if q is None else float(q) for k, q in self.exact.items()}
        return {
            name: struct.unpack(">d", bits.to_bytes(8, "big"))[0]
            for name, bits in self.calculation.measurement.result
        }

    @property
    def exact(self) -> dict[str, Fraction | None]:
        """Retain the sign of gaps too small to survive binary64 rounding."""
        if isinstance(self.calculation, tuple):
            return dict(self.calculation)
        return dict(self.calculation.measurement.exact)

    def scalar(self, field: str | None = None) -> Fraction:
        """Require an explicit name whenever a result contains multiple outputs."""
        if field is None:
            if len(self.exact) != 1:
                raise VerificationError("select one named metric field")
            field = next(iter(self.exact))
        if field not in self.exact:
            raise VerificationError("unknown metric field")
        value = self.exact[field]
        if value is None:
            raise VerificationError("undefined summary field")
        return value

    def __getitem__(self, field: str) -> float:
        """Select one named output for downstream use."""
        value = self.fields[field]
        if value is None:
            raise VerificationError("undefined summary field")
        return value


def decode_result(document: object) -> MetricEvidence:
    """Decode JSON arrays through the strict wire schema after document resolution."""
    return MetricEvidence.model_validate_json(json.dumps(document))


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
    """Return the physical evidence required by a native stage."""
    return _execute(plan, artifact, checker, origin, run)[0]


def measure(plan: Plan, artifact: Path, checker: Path) -> o.ArtifactRef:
    """Publish and return a standalone result through a single worker launch."""
    _, ref = _execute(plan, artifact, checker, None, None)
    if ref is None:
        raise VerificationError("missing standalone measurement")
    return ref


def _execute(
    plan: Plan,
    artifact: Path,
    checker: Path,
    origin: Origin | None,
    run: RunPlan | None,
) -> tuple[ResolvedFileRef, o.ArtifactRef | None]:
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
        # Persist assignment before either worker starts. A failed launch leaves
        # a recoverable authorization, with no completed outcome.
        with o.Catalog(store.registry).transaction(write=True) as records:
            issue(records, plan, auth)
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
        result = MetricEvidence(
            schema_version=3,
            path=key,
            authorization=auth,
            calculation=record,
            source=deps[source_name],
            checker=deps[checker_name],
        )
        physical = store.write({key: canonical_json_bytes(result)})[key]
        # A managed publication requires the verified successful attempt.
        return physical, _publish(store, result, physical) if run is None else None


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


def load(result_id: ResolvedFileRef | ArtifactPointer) -> MetricEvidence:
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
        result = MetricEvidence.model_validate_json(raw)
        if canonical_json_bytes(result) != raw:
            raise VerificationError("noncanonical metric result")
        if not managed and result.path != result_path(result.authorization.origin):
            raise VerificationError("invalid standalone metric path")
        if ref.stored_at.path != result.path:
            raise VerificationError("different producing run or metric path")
        return result
    except VerificationError:
        raise
    except (ValueError, StorageRegistryError, LocalStoreError, OSError) as exc:
        raise VerificationError("invalid or missing metric result artifact") from exc


def installed_checker() -> Path:
    """Locate the verifier for a diagnostic containing only failed comparisons."""
    return (
        Path(__file__).resolve().parents[2]
        / "lean/.lake/build/bin/verifyPortableOutput"
    )


def _trusted_checker(identity: FileIdentity) -> None:
    """Require independent approval before executing any stored program bytes."""
    approved = os.environ.get("VIPER_CHECKER_SHA256")
    if approved is None:
        binary = installed_checker()
        if binary.is_file():
            approved = identify_path(binary)[0].sha256
    if identity.sha256 != approved:
        raise VerificationError("audit checker differs from the trusted installation")


@contextmanager
def trusted_binary(checker: ResolvedFileRef) -> Iterator[Path]:
    """Use a private copy of an independently trusted, content-verified checker."""
    _trusted_checker(checker)
    with TemporaryDirectory() as folder:
        binary = Path(folder) / "verifyPortableOutput"
        binary.write_bytes(ArtifactStore().read(checker))
        identify_path(
            binary, expected=FileIdentity(sha256=checker.sha256, bytes=checker.bytes)
        )
        binary.chmod(0o700)
        yield binary


def replay(saved: MetricEvidence, source: Path, binary: Path) -> None:
    """Recover original rows and independently verify both retained executions."""
    if not isinstance(saved.calculation, execution.Record) or not isinstance(
        saved.source, ResolvedFileRef
    ):
        raise VerificationError("expected original measurement")
    execution.check_original(
        saved.calculation.plan, saved.authorization, saved.calculation, source, binary
    )


_locator = TypeAdapter(
    tuple[ResolvedFileRef | ArtifactPointer, tuple[tuple[str, Fraction], ...]]
)


def fingerprint(app: o.Application, checker: ResolvedFileRef) -> str:
    """Authorize the complete argument order and the exact checker."""
    return FileIdentity.from_bytes(
        canonical_json_bytes(app) + canonical_json_bytes(checker)
    ).sha256


def _request(
    plan: Plan | o.Application, auth: Authorization, records: o.Records | None = None
) -> o.Assignment:
    """Compile a vector formula or use the already bound aggregate application."""
    if isinstance(plan, o.Application):
        app = plan
    else:
        spec = plan.model_dump(mode="json", include={"fields", "version", "rounding"})
        formula = json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
        data = o.Data(format="viper/portable-plan/1", content=plan.to_bytes())
        definition = o.Definition(
            purpose="metric",
            implementation=FileIdentity.from_bytes(formula).sha256,
            inputs=("request",),
            outputs=tuple(f.name for f in plan.fields),
        )
        if records is not None:
            records.publish(definition)
            records.publish(data)
        app = o.Application(
            definition=o.reference(definition),
            arguments=(("request", o.reference(data)),),
        )
    return o.Assignment(scope="portable/" + auth.origin.file, calls=(app,))


def issue(records: o.Records, plan: Plan | o.Application, auth: Authorization) -> None:
    """Bind the approved inputs in the caller's transaction before computation."""
    assignment = records.issue(_request(plan, auth, records))
    records.attach(
        "authorization",
        assignment,
        o.Data(
            format="viper/portable-authorization/1", content=canonical_json_bytes(auth)
        ),
    )


def _plan(saved: MetricEvidence) -> Plan | o.Application:
    if isinstance(saved.calculation, execution.Record):
        return saved.calculation.plan
    if isinstance(saved.source, o.Application):
        return saved.source
    raise VerificationError("invalid summary source")


def _result(saved: MetricEvidence) -> tuple[o.Execution, o.MetricResult]:
    auth = saved.authorization
    request = _request(_plan(saved), auth)
    producer = o.Execution(
        assignment=o.reference(request), starts=(auth.measurement, auth.verification)
    )
    fields = (
        saved.calculation.measurement.result
        if isinstance(saved.calculation, execution.Record)
        else tuple(
            (
                name,
                None
                if value is None
                else int.from_bytes(struct.pack(">d", value), "big"),
            )
            for name, value in saved.fields.items()
        )
    )
    return producer, o.MetricResult(
        producer=o.reference(producer).select(0), fields=fields
    )


_summary_payload = TypeAdapter(tuple[ResolvedFileRef, summary.Fields])


def _operands(
    records: o.Records, ref: o.ArtifactRef
) -> tuple[ResolvedFileRef | ArtifactPointer, tuple[tuple[str, Fraction], ...]]:
    """Read exact fields once from their original owner's local evidence."""
    target = records.lookup("portable", ref.digest)
    if target is None:
        raise VerificationError("missing metric evidence")
    data = records.read(target, o.Data)
    if data.format != "viper/portable-evidence/2":
        raise VerificationError("expected original measurement")
    locator, exact = _locator.validate_json(data.content)
    result = records.read(ref, o.MetricResult)
    rounded = tuple(
        (k, int.from_bytes(struct.pack(">d", float(q)), "big")) for k, q in exact
    )
    if rounded != result.fields or _locator.dump_json((locator, exact)) != data.content:
        raise VerificationError("different exact fields or locator")
    return locator, exact


def publish_summary(records: o.Records, saved: MetricEvidence) -> o.ArtifactRef:
    """Retain exact fields locally. The issued call holds the selection."""
    if not isinstance(saved.calculation, tuple):
        raise VerificationError("expected a summary")
    producer, logical = _result(saved)
    records.start(producer)
    ref = records.complete(logical)
    records.attach(
        "portable",
        ref,
        o.Data(
            format="viper/summary-evidence/2",
            content=_summary_payload.dump_json((saved.checker, saved.calculation)),
        ),
    )
    return ref


def summary_evidence(
    records: o.Records, ref: o.ArtifactRef
) -> tuple[
    MetricEvidence,
    o.ArtifactRef,
    tuple[str, dict[str, str], str, summary.Members],
]:
    """Recover a group and check exact statistics against its selected sources."""
    if ref.selector:
        raise VerificationError("expected a whole summary")
    logical = records.read(ref, o.MetricResult)
    producer = records.read(o.ArtifactRef(digest=logical.producer.digest), o.Execution)
    app = records.read(logical.producer, o.Application)
    field, metadata, group, members = summary.unbind(records, app)
    rows = []
    for _, source, *reason in members:
        if source is None:
            continue
        _, fields = _operands(records, source)
        values = dict(fields)
        if field not in values:
            raise VerificationError("unknown metric field")
        rows.append((not reason, values[field]))
    approval = records.lookup("authorization", producer.assignment.digest)
    target = records.lookup("portable", ref.digest)
    if approval is None or target is None:
        raise VerificationError("unregistered summary")
    auth = records.read(approval, o.Data)
    data = records.read(target, o.Data)
    if (
        auth.format != "viper/portable-authorization/1"
        or data.format != "viper/summary-evidence/2"
    ):
        raise VerificationError("expected summary evidence")
    authorization = Authorization.model_validate_json(auth.content)
    checker, stats = _summary_payload.validate_json(data.content)
    saved = MetricEvidence(
        schema_version=3,
        path=result_path(authorization.origin),
        authorization=authorization,
        calculation=stats,
        source=app,
        checker=checker,
    )
    if (
        summary.statistics(rows) != stats
        or _result(saved) != (producer, logical)
        or records.lookup("result", producer.assignment.digest) != ref
        or records.lookup("execution", producer.assignment.digest)
        != o.reference(producer)
        or canonical_json_bytes(authorization) != auth.content
        or _summary_payload.dump_json((checker, stats)) != data.content
    ):
        raise VerificationError("substituted summary or producer")
    return saved, target, (field, metadata, group, members)


def _publish(
    store: ArtifactStore,
    saved: MetricEvidence,
    locator: ResolvedFileRef | ArtifactPointer,
) -> o.ArtifactRef:
    if not isinstance(saved.calculation, execution.Record):
        raise VerificationError("expected original measurement")
    producer, logical = _result(saved)
    with o.Catalog(store.registry).transaction(write=True) as records:
        records.start(producer)
        ref = records.complete(logical)
        records.attach(
            "portable",
            ref,
            o.Data(
                format="viper/portable-evidence/2",
                content=_locator.dump_json(
                    (locator, saved.calculation.measurement.exact)
                ),
            ),
        )
        return ref


def cite(locator: ResolvedFileRef | ArtifactPointer) -> o.ArtifactRef:
    """Bind a verified native result once, preserving both worker identities."""
    saved = load(locator)
    store = ArtifactStore()
    with o.Catalog(store.registry).transaction(write=True) as records:
        issue(records, _plan(saved), saved.authorization)
    return _publish(store, saved, locator)


def read_result(ref: o.ArtifactRef) -> o.MetricResult:
    """Load the original two-field result without reopening numerical inputs."""
    if ref.selector:
        raise VerificationError("expected a whole metric result")
    with o.Catalog(ArtifactStore().registry).transaction() as records:
        result = records.read(ref, o.MetricResult)
        if records.lookup("portable", ref.digest) is None:
            raise VerificationError("unregistered portable measurement")
        return result


def evidence(ref: o.ArtifactRef) -> MetricEvidence:
    """Reestablish producer, original registry membership and exact word order."""
    result = read_result(ref)
    with o.Catalog(ArtifactStore().registry).transaction() as records:
        target = records.lookup("portable", ref.digest)
        if target is None:
            raise VerificationError("missing metric evidence")
        location = records.read(target, o.Data)
        if location.format == "viper/summary-evidence/2":
            return summary_evidence(records, ref)[0]
        locator, exact_fields = _operands(records, ref)
    saved = load(locator)
    if _result(saved)[1] != result:
        raise VerificationError("substituted measurement or producer")
    if tuple(saved.exact.items()) != exact_fields:
        raise VerificationError("different exact fields")
    return saved


def exact(ref: o.ArtifactRef) -> Fraction | None:
    """Select an exact field, preserving an undefined statistic for an empty group."""
    if len(ref.selector) != 1 or not isinstance(ref.selector[0], str):
        raise VerificationError("expected one named field")
    owner = o.ArtifactRef(digest=ref.digest)
    with o.Catalog(ArtifactStore().registry).transaction() as records:
        target = records.lookup("portable", ref.digest)
        if target is None:
            raise VerificationError("missing metric evidence")
        if records.read(target, o.Data).format == "viper/summary-evidence/2":
            fields = summary_evidence(records, owner)[0].exact
        else:
            fields = dict(_operands(records, owner)[1])
    if ref.selector[0] not in fields:
        raise VerificationError("unknown metric field")
    return fields[ref.selector[0]]


def value(ref: o.ArtifactRef) -> float:
    """Select one finite binary64 value from the original published measurement."""
    if len(ref.selector) != 1 or not isinstance(ref.selector[0], str):
        raise VerificationError("expected one named field")
    saved = read_result(o.ArtifactRef(digest=ref.digest))
    word = dict(saved.fields).get(ref.selector[0])
    if word is None:
        raise VerificationError("unknown or undefined field")
    return struct.unpack(">d", word.to_bytes(8, "big"))[0]


def retain_check(ref: o.ArtifactRef, saved: MetricEvidence) -> o.ArtifactRef:
    """Retain each successful independent audit separately from the measurement."""
    with o.Catalog(ArtifactStore().registry).transaction(write=True) as records:
        definition = records.publish(
            o.Definition(
                purpose="verification",
                implementation=saved.checker.sha256,
                inputs=("subject", "scope", "evidence"),
                outputs=("verdict",),
            )
        )
        scope = records.publish(
            o.Data(
                format="viper/portable-audit/1",
                content=saved.authorization.plan.encode(),
            )
        )
        proof = records.lookup("portable", ref.digest)
        if proof is None:
            raise VerificationError("missing audit evidence")
        call = o.Application(
            definition=definition,
            arguments=(("subject", ref), ("scope", scope), ("evidence", proof)),
        )
        assignment = records.issue(
            o.Assignment(scope=secrets.token_hex(16), calls=(call,))
        )
        check = records.start(
            o.Execution(assignment=assignment, starts=(secrets.token_hex(16),))
        )
        outcome = records.complete(
            o.VerificationResult(
                producer=check.select(0),
                fields=o.Verdict(
                    decision="passed",
                    reason="Both worker traces and exact fields replayed.",
                ),
            )
        )
        records.link_check(ref, outcome)
        return outcome
