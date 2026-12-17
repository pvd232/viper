"""Persist scientific results and replay their dependencies on request."""

from __future__ import annotations

import secrets
from contextlib import ExitStack
from fractions import Fraction
from pathlib import Path
from typing import Literal, Self, TypeVar

from pydantic import Field, TypeAdapter, model_validator

from . import _portable_run as run
from . import diagnostics
from . import ontology as o
from ._cloud import canonical_json_bytes
from ._portable_plan import Plan
from ._portable_run import MetricEvidence
from ._portable_summary import (
    Diagnostic,
    Member,
    MetricId,
    Observation,
    Statistics,
    SummaryField,
    SummaryPlan,
    summarize,
)
from ._schema import NonEmptyStr, ProtocolModel
from ._storage_registry import StorageRegistryError
from .evidence import VerificationError
from .references import FileIdentity, ResolvedFileRef
from .storage import ArtifactStore, LocalStoreError


class Metric(ProtocolModel):
    """Apply a portable definition to its pinned inputs as a fresh measurement."""

    plan: Plan

    @property
    def fields(self) -> tuple[str, ...]:
        """Return the declared output order."""
        return tuple(f.name for f in self.plan.fields)

    def measure(self, *, artifact: Path, checker: Path) -> o.ArtifactRef:
        """Publish through the same verified path as a standalone run."""
        return run.measure(self.plan, artifact, checker)


SavedId = o.ArtifactRef | ResolvedFileRef


class Finding(ProtocolModel):
    """Keep one group's membership and verified result available offline."""

    selection: SummaryPlan
    summary_id: SavedId
    statistics: Statistics


class DiagnosticResult(ProtocolModel):
    """Retain the policy and the groups in order of first occurrence."""

    findings: tuple[Finding, ...] = Field(min_length=1)

    @property
    def diagnostic(self) -> Diagnostic:
        """Return the question shared by all groups."""
        return self.findings[0].selection.diagnostic

    @model_validator(mode="after")
    def check_groups(self) -> Self:
        """Require one question and one finding per group."""
        if any(f.selection.diagnostic != self.diagnostic for f in self.findings) or len(
            {f.selection.group for f in self.findings}
        ) != len(self.findings):
            raise VerificationError("mixed or repeated diagnostic groups")
        return self


class Cell(ProtocolModel):
    """One table value or plot coordinate, including its complete lookup key."""

    diagnostic_id: SavedId
    group: NonEmptyStr
    summary_id: SavedId
    field: SummaryField
    value: Fraction | None


View = Literal["table", "figure"]


class Report(ProtocolModel):
    """Project one verified field from each group of the selected saved findings."""

    title: NonEmptyStr
    kind: View
    field: SummaryField
    diagnostics: tuple[SavedId, ...] = Field(min_length=1)
    cells: tuple[Cell, ...] = Field(min_length=1)

    @classmethod
    def save(
        cls,
        *,
        title: str,
        kind: View,
        field: SummaryField,
        diagnostics: tuple[SavedId, ...],
    ) -> o.ArtifactRef:
        """Compose a view using saved diagnostic records alone."""
        with ExitStack() as stack:
            session = _Session(stack, verify=False)
            return _publish(
                cls(
                    title=title,
                    kind=kind,
                    field=field,
                    diagnostics=diagnostics,
                    cells=session.project(diagnostics, field),
                )
            )


Result = MetricEvidence | DiagnosticResult | Report
_documents = TypeAdapter(DiagnosticResult | Report)
_PREFIX = "portable/results/"


def _projection(
    document: DiagnosticResult | Report,
) -> tuple[o.Definition, o.Data, o.Data]:
    """Separate the requested view and its ordered operands from rendered cells."""
    if isinstance(document, Report):
        purpose = "report"
        request = document.model_dump_json(exclude={"cells"}).encode()
        names = tuple(f"diagnostic_{i}" for i in range(len(document.diagnostics)))
    else:
        purpose = "diagnostic"
        request = document.model_dump_json(
            include={"findings": {"__all__": {"selection"}}}
        ).encode()
        names = tuple(f"group_{i}" for i in range(len(document.findings)))
    definition = o.Definition(
        purpose=purpose,
        implementation=FileIdentity.from_bytes(
            f"viper/portable-{purpose}/1".encode()
        ).sha256,
        inputs=("request",),
        outputs=("document", *names),
    )
    return (
        definition,
        o.Data(format=f"viper/{purpose}-request/1", content=request),
        o.Data(format=f"viper/{purpose}/1", content=canonical_json_bytes(document)),
    )


def _links(document: DiagnosticResult | Report) -> tuple[o.ArtifactRef, ...]:
    links = (
        document.diagnostics
        if isinstance(document, Report)
        else tuple(f.summary_id for f in document.findings)
    )
    if not all(isinstance(ref, o.ArtifactRef) for ref in links):
        raise VerificationError("expected logical operands")
    return tuple(ref for ref in links if isinstance(ref, o.ArtifactRef))


def _publish(document: DiagnosticResult | Report) -> o.ArtifactRef:
    """Keep each use and its producing result, including repeated selections."""
    definition, request, data = _projection(document)
    with o.Catalog(ArtifactStore().registry).transaction(write=True) as records:
        operation = records.publish(definition)
        app = o.Application(
            definition=operation, arguments=(("request", records.publish(request)),)
        )
        assignment = records.issue(
            o.Assignment(scope=secrets.token_hex(16), calls=(app,))
        )
        execution = records.start(
            o.Execution(assignment=assignment, starts=(secrets.token_hex(16),))
        )
        fields = tuple(
            zip(
                definition.outputs,
                (records.publish(data), *_links(document)),
                strict=True,
            )
        )
        return records.complete(
            o.ReferenceResult(producer=execution.select(0), fields=fields)
        )


def _document(ref: o.ArtifactRef) -> DiagnosticResult | Report | None:
    """Admit the exact producer, input projection, ordered uses and payload."""
    if ref.selector:
        raise VerificationError("expected whole scientific result")
    try:
        with o.Catalog(ArtifactStore().registry).transaction() as records:
            result = records.resolve(ref)
            if isinstance(result, o.MetricResult):
                return None
            if not isinstance(result, o.ReferenceResult) or not result.fields:
                raise VerificationError("unexpected scientific result type")
            app = records.read(result.producer, o.Application)
            data = records.read(result.fields[0][1], o.Data)
            document = _documents.validate_json(data.content)
            definition, request, expected = _projection(document)
            if (
                data != expected
                or app.definition != o.reference(definition)
                or app.arguments != (("request", o.reference(request)),)
                or tuple(k for k, _ in result.fields) != definition.outputs
                or tuple(v for _, v in result.fields[1:]) != _links(document)
            ):
                raise VerificationError("substituted scientific result")
            return document
    except (o.PublicationError, StorageRegistryError, ValueError) as exc:
        raise VerificationError("unregistered scientific result") from exc


def _read(result_id: MetricId) -> Result:
    """Authenticate one saved result without resolving its upstream inputs."""
    if isinstance(result_id, o.ArtifactRef):
        document = _document(result_id)
        return document if document is not None else run.evidence(result_id)
    if not isinstance(
        result_id, ResolvedFileRef
    ) or not result_id.stored_at.path.startswith(_PREFIX):
        return run.load(result_id)
    store = ArtifactStore()
    path = result_id.stored_at.path
    try:
        if path != f"{_PREFIX}{result_id.sha256}.json" or store.registry.references_at(
            path
        ) != {result_id}:
            raise VerificationError("unregistered scientific result")
        raw = store.read(result_id)
        result = _documents.validate_json(raw)
        if canonical_json_bytes(result) != raw:
            raise VerificationError("noncanonical scientific result")
        return result
    except VerificationError:
        raise
    except (ValueError, OSError, StorageRegistryError, LocalStoreError) as exc:
        raise VerificationError("invalid or missing scientific result") from exc


_T = TypeVar("_T", bound=Result)


class _Session:
    """Scope verified dependencies and private checker copies to one operation."""

    def __init__(self, stack: ExitStack, *, verify: bool) -> None:
        self.stack = stack
        self.verify = verify
        self.binaries: dict[ResolvedFileRef, Path] = {}
        self.results: dict[MetricId, Result] = {}

    def binary(self, checker: ResolvedFileRef) -> Path:
        """Recover each trusted executable once during this call."""
        if checker not in self.binaries:
            self.binaries[checker] = self.stack.enter_context(
                run.trusted_binary(checker)
            )
        return self.binaries[checker]

    def read(self, ref: MetricId, expected: type[_T], *, leaf: bool = False) -> _T:
        """Check the required edge type before descending into the next level."""
        if ref in self.results:
            result = self.results[ref]
        else:
            result = _read(ref)
        if not isinstance(result, expected):
            raise VerificationError("unexpected scientific result type")
        if (
            leaf
            and isinstance(result, MetricEvidence)
            and isinstance(result.source, SummaryPlan)
        ):
            raise VerificationError("expected original measurement")
        if ref not in self.results:
            if self.verify:
                self.check(result)
            self.results[ref] = result
        return result

    def check(self, result: Result) -> None:
        """Rebuild each claim from authenticated dependencies, including exclusions."""
        if isinstance(result, Report):
            if self.project(result.diagnostics, result.field) != result.cells:
                raise VerificationError("different report values or lineage")
        elif isinstance(result, DiagnosticResult):
            for finding in result.findings:
                saved = self.read(finding.summary_id, MetricEvidence)
                if (
                    saved.source != finding.selection
                    or saved.calculation != finding.statistics
                ):
                    raise VerificationError("different diagnostic summary or selection")
        elif isinstance(result.source, SummaryPlan):
            plan = result.source
            bound, rows = self.bind(
                plan.diagnostic,
                plan.group,
                tuple(m.observation for m in plan.members),
                result.checker,
            )
            if (
                bound != plan
                or summarize(rows, self.binary(result.checker)) != result.calculation
            ):
                raise VerificationError("different summary or measurement address")
        else:
            source = ArtifactStore().resolve(result.source)
            run.replay(result, source, self.binary(result.checker))

    def bind(
        self,
        policy: Diagnostic,
        group: str,
        observations: tuple[Observation, ...],
        checker: ResolvedFileRef,
    ) -> tuple[SummaryPlan, list[tuple[bool, Fraction]]]:
        """Recover evidence for each occurrence, even an explicitly excluded one."""
        members = []
        rows = []
        for row in observations:
            address = None
            decision = "excluded"
            if row.metric_id is not None:
                saved = self.read(row.metric_id, MetricEvidence, leaf=True)
                if not run._matches(saved.checker, checker):
                    raise VerificationError("different measurement checker")
                q = saved.scalar(policy.field)
                address = (
                    row.metric_id.select(policy.field)
                    if isinstance(row.metric_id, o.ArtifactRef)
                    else saved.address(policy.field)
                )
                rows.append((row.exclusion is None, q))
                if row.exclusion is None:
                    decision = "reversal" if q < 0 else "tie" if q == 0 else "positive"
            members.append(Member(observation=row, address=address, decision=decision))
        try:
            return SummaryPlan(
                diagnostic=policy, group=group, members=tuple(members)
            ), rows
        except ValueError as exc:
            raise VerificationError(f"invalid group selection: {exc}") from exc

    def project(
        self, refs: tuple[SavedId, ...], field: SummaryField
    ) -> tuple[Cell, ...]:
        """Forbid calculations and preserve the identity of every displayed value."""
        if field not in ("mean", "reversal_fraction"):
            raise VerificationError("expected a verified summary field")
        cells = []
        for ref in refs:
            diagnostic = self.read(ref, DiagnosticResult)
            for finding in diagnostic.findings:
                cells.append(
                    Cell(
                        diagnostic_id=ref,
                        group=finding.selection.group,
                        summary_id=finding.summary_id,
                        field=field,
                        value=finding.statistics.exact[field],
                    )
                )
        return tuple(cells)


def diagnose(
    policy: Diagnostic, observations: tuple[Observation, ...]
) -> o.ArtifactRef:
    """Save independently verifiable metric results before publishing the finding."""
    groups: dict[str, list[Observation]] = {}
    for row in observations:
        groups.setdefault(row.group, []).append(row)
    first = next(
        (row.metric_id for row in observations if row.metric_id is not None), None
    )
    if not groups:
        raise VerificationError("specify at least one comparison group")
    with ExitStack() as stack:
        session = _Session(stack, verify=False)
        if first is None:
            # A fully failed group has no measurement from which to recover a checker.
            data = run.installed_checker().read_bytes()
            identity = FileIdentity.from_bytes(data)
            run._trusted_checker(identity)
            key = f"portable/checkers/{identity.sha256}"
            checker = ArtifactStore().write({key: data})[key]
        else:
            checker = session.read(first, MetricEvidence, leaf=True).checker
        binary = session.binary(checker)
        pending: dict[str, bytes] = {}
        verified: list[tuple[str, SummaryPlan, Statistics, MetricEvidence]] = []
        store = ArtifactStore()
        for group, members in groups.items():
            selection, rows = session.bind(policy, group, tuple(members), checker)
            owner = diagnostics.new_origin("summary")
            auth = diagnostics._authorize(owner, selection.fingerprint(checker))
            run._issue(store, selection, auth)
            stats = summarize(rows, binary)
            path = run.result_path(owner)
            metric = MetricEvidence(
                schema_version=3,
                path=path,
                authorization=auth,
                calculation=stats,
                source=selection,
                checker=checker,
            )
            if path in pending:
                raise VerificationError("repeated summary owner")
            pending[path] = canonical_json_bytes(metric)
            verified.append((path, selection, stats, metric))
        # A bad final group must leave no published prefix.
        refs = ArtifactStore().write(pending)
        findings = tuple(
            Finding(
                selection=plan,
                summary_id=run._publish(store, saved, refs[path]),
                statistics=stats,
            )
            for path, plan, stats, saved in verified
        )
        return _publish(DiagnosticResult(findings=findings))


def load(result_id: MetricId) -> Result | o.MetricResult:
    """Recover a logical result or read a historical physical document."""
    if isinstance(result_id, o.ArtifactRef):
        document = _document(result_id)
        return document if document is not None else run.read_result(result_id)
    return _read(result_id)


def audit(result_id: MetricId) -> Result | o.MetricResult:
    """Reproduce the complete dependency chain once per distinct ID per call."""
    with ExitStack() as stack:
        session = _Session(stack, verify=True)
        result = _read(result_id)
        session.check(result)
        if isinstance(result_id, o.ArtifactRef) and isinstance(result, MetricEvidence):
            run.retain_check(result_id, result)
            return run.read_result(result_id)
        return result
