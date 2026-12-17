"""Persist scientific results and replay their dependencies on request."""

from __future__ import annotations

import secrets
from contextlib import ExitStack
from fractions import Fraction
from pathlib import Path
from typing import Literal, TypeVar

from pydantic import Field

from . import _portable_run as run
from . import diagnostics
from . import ontology as o
from ._cloud import canonical_json_bytes
from ._portable_run import MetricEvidence
from ._portable_summary import (
    Classification,
    Diagnostic,
    Observation,
    SummaryField,
    SummaryPlan,
    summarize,
)
from ._schema import NonEmptyStr, ProtocolModel
from ._storage_registry import StorageRegistryError
from .evidence import VerificationError
from .references import FileIdentity, ResolvedFileRef
from .storage import ArtifactStore


class DiagnosticResult(ProtocolModel):
    """Preserve the whole summary references in first-occurrence order."""

    summaries: tuple[o.ArtifactRef, ...] = Field(min_length=1)

    def selections(self) -> tuple[SummaryPlan, ...]:
        """Resolve the authorized selection behind each group from the local catalog."""
        with o.Catalog(ArtifactStore().registry).transaction() as records:
            return _groups(records, self.summaries)[0]

    @property
    def diagnostic(self) -> Diagnostic:
        """Return the question shared by all groups."""
        return self.selections()[0].diagnostic


View = Literal["table", "figure"]
Projection = tuple[tuple[o.ArtifactRef, ...], ...]


class Report(ProtocolModel):
    """Select one exact field from each group of the ordered diagnostics."""

    title: NonEmptyStr
    kind: View
    field: SummaryField
    diagnostics: tuple[o.ArtifactRef, ...] = Field(min_length=1)

    def project(self) -> Projection:
        """Preserve diagnostic and group positions, including repeated uses."""
        with ExitStack() as stack:
            return _Session(stack, verify=False).project(self.diagnostics, self.field)

    @classmethod
    def save(
        cls,
        *,
        title: str,
        kind: View,
        field: SummaryField,
        diagnostics: tuple[o.ArtifactRef, ...],
    ) -> o.ArtifactRef:
        """Compose a view using saved diagnostics alone."""
        if field not in ("mean", "reversal_fraction"):
            raise VerificationError("expected a verified summary field")
        report = cls(title=title, kind=kind, field=field, diagnostics=diagnostics)
        report.project()
        with o.Catalog(ArtifactStore().registry).transaction(write=True) as records:
            request = records.publish(_request(report))
            return _publish(records, "report", (("request", request),), diagnostics)


Result = MetricEvidence | DiagnosticResult | Report
Bindings = tuple[tuple[str, o.ArtifactRef], ...]
Purpose = Literal["diagnostic", "report"]


def _groups(
    records: o.Records, summaries: tuple[o.ArtifactRef, ...]
) -> tuple[tuple[SummaryPlan, ...], Bindings]:
    """Bind each original computation and exact payload separately from its output."""
    selections: list[SummaryPlan] = []
    groups: set[str] = set()
    arguments: list[tuple[str, o.ArtifactRef]] = []
    for i, ref in enumerate(summaries):
        saved, evidence = run.summary_evidence(records, ref)
        plan = saved.source
        if not isinstance(plan, SummaryPlan):
            raise VerificationError("expected a summary")
        if (
            selections and plan.diagnostic != selections[0].diagnostic
        ) or plan.group in groups:
            raise VerificationError("mixed or repeated diagnostic groups")
        groups.add(plan.group)
        selections.append(plan)
        arguments.append((f"producer_{i}", records.read(ref, o.MetricResult).producer))
        arguments.append((f"evidence_{i}", evidence))
    return tuple(selections), tuple(arguments)


def _request(report: Report) -> o.Data:
    """Commit to the authored view, including repeated input positions."""
    return o.Data(format="viper/report-request/2", content=canonical_json_bytes(report))


def _definition(purpose: Purpose, arguments: Bindings, count: int) -> o.Definition:
    """Fix the ordered input and output roles for this publication."""
    name = "group" if purpose == "diagnostic" else "diagnostic"
    return o.Definition(
        purpose=purpose,
        implementation=FileIdentity.from_bytes(
            f"viper/portable-{purpose}/2".encode()
        ).sha256,
        inputs=tuple(k for k, _ in arguments),
        outputs=tuple(f"{name}_{i}" for i in range(count)),
    )


def _publish(
    records: o.Records,
    purpose: Purpose,
    arguments: Bindings,
    links: tuple[o.ArtifactRef, ...],
) -> o.ArtifactRef:
    """Commit all ordered uses under one independently issued application."""
    definition = _definition(purpose, arguments, len(links))
    app = o.Application(definition=records.publish(definition), arguments=arguments)
    assignment = records.issue(o.Assignment(scope=secrets.token_hex(16), calls=(app,)))
    execution = records.start(
        o.Execution(assignment=assignment, starts=(secrets.token_hex(16),))
    )
    fields = tuple(zip(definition.outputs, links, strict=True))
    return records.complete(
        o.ReferenceResult(producer=execution.select(0), fields=fields)
    )


def _document(ref: o.ArtifactRef) -> DiagnosticResult | Report | None:
    """Admit only the exact ordered outputs and commitments of an issued call."""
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
            purpose = records.read(app.definition, o.Definition).purpose
            links = tuple(v for _, v in result.fields)
            document: DiagnosticResult | Report
            if purpose == "diagnostic":
                document = DiagnosticResult(summaries=links)
                _, arguments = _groups(records, links)
            elif purpose == "report" and len(app.arguments) == 1:
                data = records.read(app.arguments[0][1], o.Data)
                document = Report.model_validate_json(data.content)
                arguments = (("request", o.reference(_request(document))),)
                if document.diagnostics != links:
                    raise VerificationError("different report lineage")
            else:
                raise VerificationError("unexpected scientific result type")
            definition = _definition(purpose, arguments, len(links))
            if (
                app.definition != o.reference(definition)
                or app.arguments != arguments
                or tuple(k for k, _ in result.fields) != definition.outputs
            ):
                raise VerificationError("substituted scientific result or selection")
            return document
    except VerificationError:
        raise
    except (o.PublicationError, StorageRegistryError, ValueError) as exc:
        raise VerificationError("unregistered scientific result") from exc


def _read(result_id: o.ArtifactRef) -> Result:
    """Authenticate one saved result without resolving its upstream inputs."""
    if not isinstance(result_id, o.ArtifactRef):
        raise VerificationError("expected a published ArtifactRef")
    document = _document(result_id)
    return document if document is not None else run.evidence(result_id)


_T = TypeVar("_T", bound=Result)


class _Session:
    """Scope verified dependencies and private checker copies to one operation."""

    def __init__(self, stack: ExitStack, *, verify: bool) -> None:
        self.stack = stack
        self.verify = verify
        self.binaries: dict[ResolvedFileRef, Path] = {}
        self.results: dict[o.ArtifactRef, Result] = {}

    def binary(self, checker: ResolvedFileRef) -> Path:
        """Recover each trusted executable once during this call."""
        if checker not in self.binaries:
            self.binaries[checker] = self.stack.enter_context(
                run.trusted_binary(checker)
            )
        return self.binaries[checker]

    def read(self, ref: o.ArtifactRef, expected: type[_T], *, leaf: bool = False) -> _T:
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
            self.project(result.diagnostics, result.field)
        elif isinstance(result, DiagnosticResult):
            for ref in result.summaries:
                self.read(ref, MetricEvidence)
        elif isinstance(result.source, SummaryPlan):
            plan = result.source
            bound, rows = self.bind(
                plan.diagnostic,
                plan.group,
                tuple(row for row, _ in plan.members),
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
            decision: Classification = "excluded"
            if row.metric_id is not None:
                saved = self.read(row.metric_id, MetricEvidence, leaf=True)
                if not run._matches(saved.checker, checker):
                    raise VerificationError("different measurement checker")
                q = saved.scalar(policy.field)
                rows.append((row.exclusion is None, q))
                if row.exclusion is None:
                    decision = "reversal" if q < 0 else "tie" if q == 0 else "positive"
            members.append((row, decision))
        try:
            return SummaryPlan(
                diagnostic=policy, group=group, members=tuple(members)
            ), rows
        except ValueError as exc:
            raise VerificationError(f"invalid group selection: {exc}") from exc

    def project(
        self, refs: tuple[o.ArtifactRef, ...], field: SummaryField
    ) -> Projection:
        """Extend each summary reference in original order."""
        return tuple(
            tuple(
                summary.select(field)
                for summary in self.read(ref, DiagnosticResult).summaries
            )
            for ref in refs
        )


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
        verified: list[MetricEvidence] = []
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
            verified.append(metric)
        # All summary outcomes and the diagnostic commit or roll back together.
        with o.Catalog(store.registry).transaction(write=True) as records:
            refs = tuple(run.publish_summary(records, saved) for saved in verified)
            plans, arguments = _groups(records, refs)
            if plans != tuple(saved.source for saved in verified):
                raise VerificationError("different diagnostic selection")
            return _publish(records, "diagnostic", arguments, refs)


def load(result_id: o.ArtifactRef) -> DiagnosticResult | Report | o.MetricResult:
    """Read a published result without opening numerical inputs."""
    if not isinstance(result_id, o.ArtifactRef):
        raise VerificationError("expected a published ArtifactRef")
    document = _document(result_id)
    return document if document is not None else run.read_result(result_id)


def audit(result_id: o.ArtifactRef) -> DiagnosticResult | Report | o.MetricResult:
    """Reproduce the complete dependency chain once per distinct ID per call."""
    with ExitStack() as stack:
        session = _Session(stack, verify=True)
        result = _read(result_id)
        session.check(result)
        if isinstance(result, MetricEvidence):
            run.retain_check(result_id, result)
            return run.read_result(result_id)
        return result
