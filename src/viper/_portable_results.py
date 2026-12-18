"""Persist scientific results and replay their dependencies on request."""

from __future__ import annotations

import secrets
from collections.abc import Iterator, Mapping
from contextlib import ExitStack, contextmanager
from fractions import Fraction
from pathlib import Path
from typing import Literal

from . import _portable_run as run
from . import _portable_summary as summary
from . import diagnostics
from . import ontology as o
from ._portable_run import MetricEvidence
from ._portable_summary import Members, summarize
from ._projections import SUMMARY_FIELDS, SummaryField
from ._storage_registry import StorageRegistryError
from .evidence import VerificationError
from .references import ResolvedFileRef, _FileIdentity
from .storage import ArtifactStore

View = Literal["table", "figure"]
Projection = tuple[tuple[o.ArtifactRef, ...], ...]
Bindings = tuple[tuple[str, o.ArtifactRef], ...]
Summaries = dict[
    o.ArtifactRef,
    tuple[
        MetricEvidence,
        o.ArtifactRef,
        tuple[str, dict[str, str], str, Members],
    ],
]
Selections = tuple[str, dict[str, str], dict[str, Members]]
Subject = o.MetricResult | o.ReferenceResult | o.Application


@contextmanager
def _catalog(*, write: bool = False) -> Iterator[o.Records]:
    """Authenticate each request against one consistent local snapshot."""
    try:
        with o.Records.transaction(ArtifactStore().registry, write=write) as records:
            yield records
    except VerificationError:
        raise
    except (o.PublicationError, StorageRegistryError, ValueError) as exc:
        raise VerificationError("unregistered scientific result") from exc


def _groups(
    records: o.Records, summaries: tuple[o.ArtifactRef, ...], cache: Summaries
) -> tuple[Selections, Bindings]:
    """Bind exact evidence and require one interpretation across distinct groups."""
    common = None
    groups: dict[str, Members] = {}
    arguments: list[tuple[str, o.ArtifactRef]] = []
    for i, ref in enumerate(summaries):
        if ref not in cache:
            cache[ref] = run.summary_evidence(records, ref)
        _, evidence, (field, metadata, group, members) = cache[ref]
        if group in groups or (common is not None and common != (field, metadata)):
            raise VerificationError("mixed or repeated diagnostic groups")
        common = field, metadata
        groups[group] = members
        arguments.append((f"producer_{i}", records.read(ref, o.MetricResult).producer))
        arguments.append((f"evidence_{i}", evidence))
    if common is None:
        raise VerificationError("empty diagnostic result")
    return (*common, groups), tuple(arguments)


def _definition(arguments: Bindings, count: int) -> o.Definition:
    return o.Definition(
        purpose="diagnostic",
        implementation=_FileIdentity._from_bytes(b"viper/portable-diagnostic/3").sha256,
        inputs=tuple(k for k, _ in arguments),
        outputs=tuple(f"group_{i}" for i in range(count)),
    )


def _publish(
    records: o.Records, arguments: Bindings, links: tuple[o.ArtifactRef, ...]
) -> o.ArtifactRef:
    """Commit the original group order and the evidence for each summary."""
    definition = _definition(arguments, len(links))
    app = o.Application(definition=records.publish(definition), arguments=arguments)
    assignment = records.issue(o.Assignment(scope=secrets.token_hex(16), calls=(app,)))
    execution = records.start(
        o.Execution(assignment=assignment, starts=(secrets.token_hex(16),))
    )
    fields = tuple(zip(definition.outputs, links, strict=True))
    return records.complete(
        o.ReferenceResult(producer=execution.select(0), fields=fields)
    )


def _diagnostic(
    records: o.Records, ref: o.ArtifactRef, cache: Summaries
) -> tuple[o.ReferenceResult, Selections]:
    """Require the precise producing call and evidence at every group position."""
    result = records.resolve(ref)
    if ref.selector or not isinstance(result, o.ReferenceResult) or not result.fields:
        raise VerificationError("unexpected diagnostic result type")
    app = records.read(result.producer, o.Application)
    if records.read(app.definition, o.Definition).purpose != "diagnostic":
        raise VerificationError("expected a diagnostic result")
    plans, arguments = _groups(records, tuple(v for _, v in result.fields), cache)
    definition = _definition(arguments, len(result.fields))
    if (
        app.definition != o.reference(definition)
        or app.arguments != arguments
        or tuple(k for k, _ in result.fields) != definition.outputs
    ):
        raise VerificationError("substituted scientific result or selection")
    return result, plans


def _presentation(count: int) -> o.Definition:
    """Describe a possible rendering. Saving its inputs performs no execution."""
    return o.Definition(
        purpose="report",
        implementation=_FileIdentity._from_bytes(b"viper/portable-report/3").sha256,
        inputs=("title", "kind", "field", *(f"diagnostic_{i}" for i in range(count))),
        outputs=("view",),
    )


def _project(records: o.Records, app: o.Application, cache: Summaries) -> Projection:
    """Select exact fields in input order, including repeated diagnostics."""
    args = app.arguments
    definition = _presentation(len(args) - 3)
    if (
        len(args) < 4
        or app.definition != o.reference(definition)
        or records.read(app.definition, o.Definition) != definition
        or tuple(name for name, _ in args) != definition.inputs
    ):
        raise VerificationError("invalid report application")

    def text(ref: o.ArtifactRef) -> str:
        value = records.read(ref, o.Data)
        if (
            ref.selector
            or value.format != "text/plain;charset=utf-8"
            or not value.content
        ):
            raise VerificationError("expected nonempty presentation text")
        return value.content.decode()

    _, kind, field = (text(ref) for _, ref in args[:3])
    if kind not in ("table", "figure"):
        raise VerificationError("expected a table or figure")
    if field not in SUMMARY_FIELDS:
        raise VerificationError("expected a verified summary field")
    rows: dict[o.ArtifactRef, tuple[o.ArtifactRef, ...]] = {}
    for _, ref in args[3:]:
        if ref not in rows:
            result, _ = _diagnostic(records, ref, cache)
            rows[ref] = tuple(summary.select(field) for _, summary in result.fields)
    return tuple(rows[ref] for _, ref in args[3:])


def report(
    *,
    title: str,
    kind: View,
    field: SummaryField,
    diagnostics: tuple[o.ArtifactRef, ...],
) -> o.ArtifactRef:
    """Publish a presentation once for each distinct set of ordered arguments."""
    with _catalog(write=True) as records:
        definition = _presentation(len(diagnostics))
        parameters = (title, kind, field)
        if not all(isinstance(value, str) and value for value in parameters):
            raise VerificationError("expected nonempty presentation text")
        inputs = tuple(
            records.publish(
                o.Data(format="text/plain;charset=utf-8", content=value.encode())
            )
            for value in parameters
        )
        app = o.Application(
            definition=records.publish(definition),
            arguments=tuple(
                zip(definition.inputs, (*inputs, *diagnostics), strict=True)
            ),
        )
        _project(records, app, {})
        return records.publish(app)


def project(ref: o.ArtifactRef) -> Projection:
    """Recover the ordered field references of a saved presentation."""
    with _catalog() as records:
        if ref.selector:
            raise VerificationError("expected a whole report application")
        return _project(records, records.read(ref, o.Application), {})


class _Session:
    """Scope verified dependencies and private checker copies to one operation."""

    def __init__(self, stack: ExitStack, *, verify: bool) -> None:
        self.stack = stack
        self.verify = verify
        self.binaries: dict[ResolvedFileRef, Path] = {}
        self.results: dict[o.ArtifactRef, MetricEvidence] = {}
        self.expressions = {}
        self.local_checker = None

    def expression(self, ref):
        from . import _metric_records  # noqa: PLC0415

        if ref not in self.expressions:
            with _catalog() as records:
                saved = _metric_records.expression(records, ref)
            if saved is not None and self.verify:
                check = _metric_records.audit(ref)
                if check.fields.decision != "passed":
                    raise VerificationError("unsuccessful source verification")
            self.expressions[ref] = saved
        return self.expressions[ref]

    def binary(self, checker: ResolvedFileRef) -> Path:
        """Recover each trusted executable once during this call."""
        if checker not in self.binaries:
            self.binaries[checker] = self.stack.enter_context(
                run.trusted_binary(checker)
            )
        return self.binaries[checker]

    def read(self, ref: o.ArtifactRef) -> MetricEvidence:
        """Check each original measurement once per operation."""
        if ref not in self.results:
            saved = run.evidence(ref)
            if isinstance(saved.source, o.Application):
                raise VerificationError("expected original measurement")
            if self.verify:
                self.check(saved)
            self.results[ref] = saved
        return self.results[ref]

    def check(self, result: MetricEvidence) -> None:
        """Rebuild each claim from its sources, including exclusions."""
        if isinstance(result.source, o.Application):
            with _catalog() as records:
                field, _, _, members = summary.unbind(records, result.source)
            rows = self.operands(field, members, result.checker)
            if summarize(rows, self.binary(result.checker)) != result.calculation:
                raise VerificationError("different summary or measurement address")
        else:
            source = ArtifactStore().resolve(result.source)
            run.replay(result, source, self.binary(result.checker))

    def operands(
        self,
        field: str,
        members: Members,
        checker: ResolvedFileRef,
    ) -> list[tuple[bool, Fraction]]:
        """Authenticate every measurement, including the excluded ones."""
        rows = []
        for _, ref, *reason in members:
            if ref is not None:
                expr = self.expression(ref)
                if expr is not None:
                    if (
                        not run._matches(expr.checker, checker)
                        or field not in expr.fields
                    ):
                        raise VerificationError("different checker or metric field")
                    rows.append((not reason, dict(expr.exact)[field]))
                    continue
                saved = self.read(ref)
                if not run._matches(saved.checker, checker):
                    raise VerificationError("different measurement checker")
                rows.append((not reason, saved.scalar(field)))
        return rows


def diagnose(
    groups: Mapping[str, Members],
    *,
    field: str,
    metadata: Mapping[str, str] | None = None,
) -> o.ArtifactRef[o.ReferenceResult]:
    """Apply the exact mean and reversal fraction to each observed partition."""
    checked = summary.validate(groups)
    description = dict(metadata) if metadata is not None else {}
    first = next(
        (
            ref
            for members in checked.values()
            for _, ref, *_ in members
            if ref is not None
        ),
        None,
    )
    with ExitStack() as stack:
        session = _Session(stack, verify=False)
        if first is None or session.expression(first) is not None:
            # Standalone calls retain the checker identity with the request.
            data = run.installed_checker().read_bytes()
            identity = _FileIdentity._from_bytes(data)
            run._trusted_checker(identity)
            key = f"portable/checkers/{identity.sha256}"
            checker = ArtifactStore().write({key: data})[key]
        else:
            checker = session.read(first).checker
        binary = session.binary(checker)
        operands = [
            session.operands(field, members, checker) for members in checked.values()
        ]
        authorized = []
        with _catalog(write=True) as records:
            for group, members in checked.items():
                app = summary.bind(field, description, group, members, publish=records)
                owner = diagnostics.new_origin("summary")
                auth = diagnostics._authorize(owner, run.fingerprint(app, checker))
                run.issue(records, app, auth)
                authorized.append((app, auth))
        verified: list[MetricEvidence] = []
        for (app, auth), rows in zip(authorized, operands, strict=True):
            stats = summarize(rows, binary)
            path = run.result_path(auth.origin)
            metric = MetricEvidence(
                schema_version=3,
                path=path,
                authorization=auth,
                calculation=stats,
                source=app,
                checker=checker,
            )
            verified.append(metric)
        # All summary outcomes and the diagnostic commit or roll back together.
        with _catalog(write=True) as records:
            refs = tuple(run.publish_summary(records, saved) for saved in verified)
            plans, arguments = _groups(records, refs, {})
            if plans[:2] != (field, description) or tuple(plans[2].items()) != tuple(
                checked.items()
            ):
                raise VerificationError("different diagnostic selection")
            return _publish(records, arguments, refs)


def _replay(cache: Summaries) -> None:
    """Release the registry snapshot before running numerical verification."""
    with ExitStack() as stack:
        session = _Session(stack, verify=True)
        for saved, _, _ in cache.values():
            session.check(saved)


def selections(ref: o.ArtifactRef, *, verify: bool = False) -> Selections:
    """Read the field, descriptive metadata and ordered groups of observations."""
    from . import _metric_batch  # noqa: PLC0415

    cache: Summaries = {}
    with _catalog() as records:
        batch = _metric_batch.selections(records, ref, verify=verify)
        if batch is not None:
            return batch
        _, plans = _diagnostic(records, ref, cache)
    if verify:
        _replay(cache)
    return plans


def _read(ref: o.ArtifactRef, cache: Summaries) -> Subject:
    if not isinstance(ref, o.ArtifactRef) or ref.selector:
        raise VerificationError("expected a whole published ArtifactRef")
    with _catalog() as records:
        value = records.resolve(ref)
        if isinstance(value, o.Application):
            _project(records, value, cache)
            return value
        if isinstance(value, o.ReferenceResult):
            return _diagnostic(records, ref, cache)[0]
        if not isinstance(value, o.MetricResult):
            raise VerificationError("unexpected scientific result type")
    return run.read_result(ref)


def load(result_id: o.ArtifactRef) -> Subject:
    """Read a published result or presentation without opening numerical inputs."""
    return _read(result_id, {})


def audit(result_id: o.ArtifactRef) -> Subject:
    """Reproduce the dependency chain once per distinct measurement per call."""
    cache: Summaries = {}
    result = _read(result_id, cache)
    if isinstance(result, o.MetricResult):
        saved = run.evidence(result_id)
        with ExitStack() as stack:
            _Session(stack, verify=True).check(saved)
        run.retain_check(result_id, saved)
    else:
        _replay(cache)
    return result


def audit_metric(ref: o.ArtifactRef) -> o.VerificationResult:
    """Identify the check produced by this exact replay."""
    saved = run.evidence(ref)
    with ExitStack() as stack:
        _Session(stack, verify=True).check(saved)
    identifier = run.retain_check(ref, saved)
    with _catalog() as records:
        check = records.read(identifier, o.VerificationResult)
        return check.model_copy(
            update={"_subject": ref, "_payload": (check.producer, check.fields)}
        )
