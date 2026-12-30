"""Verify an exact metric occurrence and render its evidence for publication."""

import hashlib
import json
import math
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from graphlib import CycleError, TopologicalSorter
from html import escape
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from . import _methods, _metric_records, _paper_build, _registered, _result, metrics
from . import ontology as o
from ._local_scope import local_scope_root
from ._ontology import Result
from ._rate_compiler import RatePlan
from ._rational_spec import RationalPlan
from ._registered import RegisteredPlan
from ._schema import GitCommit, NonEmptyStr, ProtocolModel
from .catalog import CatalogResult
from .evidence import VerificationError
from .ids import MetricId, RunId
from .serialization import document_digest, replace_synchronized, unique_json_object
from .storage import ArtifactStore

__all__ = [
    "MetricCitation",
    "ResultCitation",
    "Paper",
    "citations",
    "document",
    "figure",
    "method",
    "table",
    "verify",
    "verify_result",
]


def _bib_text(text: str) -> str:
    """Escape literal names for standard BibTeX/LaTeX."""
    return text.replace("\n", " ").translate(
        str.maketrans(
            {
                "\\": r"\textbackslash{}",
                "{": r"\{",
                "}": r"\}",
                "#": r"\#",
                "$": r"\$",
                "%": r"\%",
                "&": r"\&",
                "_": r"\_",
                "^": r"\textasciicircum{}",
                "~": r"\textasciitilde{}",
            }
        )
    )


def _citation_key(ref: o.ArtifactRef) -> str:
    """Give a compact display key; the full reference remains authoritative."""
    return f"vp:{document_digest(ref)[:8]}"


def _bib_digest(digest: str) -> str:
    """Retain all hexadecimal characters while allowing LaTeX line breaks."""
    return r"\allowbreak{}".join(digest[i : i + 16] for i in range(0, len(digest), 16))


def _bibtex(key: str, metric: MetricId, year: int, title: str, note: str) -> str:
    return (
        f"@misc{{{key},\n"
        f"  title = {{{{{title}}}}},\n"
        f"  year = {{{year}}},\n"
        f"  key = {{VIPER {_bib_text(metric)}}},\n"
        "  howpublished = {VIPER evidence record},\n"
        f"  note = {{{note}}}\n"
        "}\n"
    )


class MetricCitation(ProtocolModel):
    """Serialize an original metric definition for a methods citation."""

    kind: Literal["metric"] = "metric"
    metric_id: MetricId
    reference: o.ArtifactRef
    definition: o.Definition
    year: int = Field(strict=True, ge=1)

    @model_validator(mode="after")
    def check_identity(self) -> "MetricCitation":
        """Match the reference to its immutable metric definition."""
        if self.definition.purpose != "metric" or self.reference != o.reference(
            self.definition
        ):
            raise ValueError("citation does not identify its metric definition")
        return self

    @property
    def key(self) -> str:
        """Derive a stable BibTeX key from the immutable reference."""
        return _citation_key(self.reference)

    def verify(self, records: o.Records) -> None:
        """Authenticate the referenced record in the original registry."""
        if records.read(self.reference, o.Definition) != self.definition:
            raise VerificationError("changed metric definition")

    def bibtex(self) -> str:
        """Serialize this citation as a standard BibTeX entry."""
        return _bibtex(
            self.key,
            self.metric_id,
            self.year,
            f"{_bib_text(self.metric_id)} (metric definition)",
            f"Definition {_bib_digest(self.reference.digest)}; "
            f"implementation {_bib_digest(self.definition.implementation)}",
        )

    def bibitem(self, key: str | None = None) -> str:
        """Render a compact bibliography item from the immutable method."""
        return (
            rf"\bibitem{{{key or self.key}}}VIPER. "
            rf"\emph{{{_bib_text(self.metric_id.replace('_', ' '))} "
            "(metric definition)}. "
            f"Metric definition, {self.year}."
        )


def _citation_value(result: Result, name: str, value: float) -> None:
    """Require the selected finite binary64 word, including the sign of zero."""
    original = result[name]
    if type(value) is int:
        matches = value == original
    else:
        matches = (
            type(value) is float
            and original is not None
            and value.hex() == original.hex()
        )
    if original is None or not math.isfinite(original) or not matches:
        raise ValueError(f"nonfinite or changed cited value: {name}")


class ResultCitation(ProtocolModel):
    """Serialize exactly one numerical field of an existing metric result."""

    kind: Literal["result"] = "result"
    metric_id: MetricId
    field: NonEmptyStr
    reference: o.ArtifactRef
    value: float = Field(strict=True, allow_inf_nan=False)
    definition: o.ArtifactRef
    run_id: RunId
    source_commit: GitCommit
    year: int = Field(strict=True, ge=1)
    evidence_status: Literal["recorded", "certified", "benchmark"]

    @field_validator("value", mode="before")
    @classmethod
    def check_numeric(cls, value: object) -> object:
        """Reject booleans and integers that cannot be represented exactly."""
        if type(value) is int:
            try:
                if float(value) == value:
                    return value
            except OverflowError:
                pass
        elif type(value) is float and math.isfinite(value):
            return value
        raise ValueError("citation requires one finite binary64 value")

    @model_validator(mode="after")
    def check_selection(self) -> "ResultCitation":
        """Require exactly one field and a whole producer definition."""
        if (
            not self.reference.selector
            or self.reference.selector[-1] != self.field
            or self.definition.selector
        ):
            raise ValueError(
                "citation must select one numerical field and a whole definition"
            )
        return self

    @property
    def key(self) -> str:
        """Derive a stable BibTeX key from the immutable reference."""
        return _citation_key(self.reference)

    @property
    def definition_key(self) -> str:
        """Derive the corresponding method citation key."""
        return _citation_key(self.definition)

    def verify(self, records: o.Records) -> None:
        """Check value and producer identity, without recertifying the computation."""
        result = records.read(
            o.ArtifactRef(
                digest=self.reference.digest, selector=self.reference.selector[:-1]
            ),
            Result,
        )
        call = records.read(result.producer, o.Application)
        if (
            call.definition != self.definition
            or records.read(self.definition, o.Definition).purpose != "metric"
        ):
            raise VerificationError("changed citation definition")
        _citation_value(result, self.field, self.value)

    def bibtex(self) -> str:
        """Serialize this citation as a standard BibTeX entry."""
        return _bibtex(
            self.key,
            self.metric_id,
            self.year,
            f"{_bib_text(self.metric_id)}: {_bib_text(self.field)}",
            f"Value {self.value!r} ({self.evidence_status}); run {self.run_id}; "
            f"evidence {_bib_digest(self.reference.digest)}; "
            f"selector {_bib_text(json.dumps(self.reference.selector))}; "
            f"source commit {_bib_digest(self.source_commit)}",
        )

    def bibitem(self, key: str | None = None) -> str:
        """Render a compact numeric bibliography entry without dropping evidence."""
        title = _bib_text(f"{self.metric_id}: {self.field}".replace("_", " "))
        return (
            rf"\bibitem{{{key or self.key}}}VIPER. \emph{{{title}}}. "
            f"Experiment record, {self.year}. Recorded value: {self.value!r}. "
            rf"Run \texttt{{{self.run_id}}}."
        )


def _citation_fields(
    records: o.Records, ref: o.ArtifactRef, expected: float | dict[str, float]
) -> tuple[o.ArtifactRef, o.Definition, tuple[tuple[str, float], ...]]:
    """Authenticate the original result and its definition; reject changed values."""
    result = records.read(ref, o.Result)
    call = records.read(result.producer, o.Application)
    definition = records.read(call.definition, o.Definition)
    if definition.purpose != "metric" or call.definition.selector:
        raise ValueError("citation does not identify a metric definition")
    fields = tuple(name for name, _ in result.fields)
    if len(set(fields)) != len(fields) or not fields:
        raise ValueError("ambiguous metric fields")
    if isinstance(expected, dict):
        if set(expected) != set(fields):
            raise ValueError("cited fields differ from the original result")
        values = tuple((name, expected[name]) for name in fields)
    elif len(fields) == 1:
        values = ((fields[0], expected),)
    else:
        raise ValueError("select a named metric field")
    for name, value in values:
        _citation_value(result, name, value)
    return call.definition, definition, values


def citations(
    items: tuple[CatalogResult, ...], *, root: Path | None = None
) -> dict[str, MetricCitation | ResultCitation]:
    """Project authenticated numeric observations and their existing definitions."""
    entries: dict[str, MetricCitation | ResultCitation] = {}

    def add(citation: MetricCitation | ResultCitation) -> None:
        previous = entries.get(citation.key)
        if previous is not None and (
            type(previous) is not type(citation)
            or previous.reference != citation.reference
        ):
            raise VerificationError(f"citation key collision: {citation.key}")
        entries.setdefault(citation.key, citation)

    if not any(item.latest_measurements or item.benchmarks for item in items):
        return entries
    with ArtifactStore(root).transaction() as records:
        for item in items:
            observations: list[
                tuple[
                    MetricId,
                    o.ArtifactRef,
                    float | dict[str, float],
                    Literal["recorded", "certified", "benchmark"],
                ]
            ] = [
                (
                    m.metric_id,
                    m.citation,
                    m.value,
                    "certified"
                    if m.observation and m.observation.status == "certified"
                    else "recorded",
                )
                for m in item.latest_measurements
            ]
            for benchmark in item.benchmarks:
                for metric in benchmark.metrics:
                    observations.extend(
                        (
                            (
                                metric.metric_id,
                                metric.candidate_citation,
                                metric.candidate_value,
                                "benchmark",
                            ),
                            (
                                metric.metric_id,
                                metric.confirmation_citation,
                                metric.confirmation_value,
                                "benchmark",
                            ),
                        )
                    )
            for metric_id, ref, value, status in observations:
                try:
                    definition_ref, definition, fields = _citation_fields(
                        records, ref, value
                    )
                except (ValueError, o.PublicationError) as exc:
                    raise VerificationError(f"invalid cited result: {exc}") from exc
                method = MetricCitation(
                    metric_id=metric_id,
                    reference=definition_ref,
                    definition=definition,
                    year=item.run.completed_at.year,
                )
                add(method)
                for name, number in fields:
                    citation = ResultCitation(
                        metric_id=metric_id,
                        field=name,
                        reference=ref.select(name),
                        value=number,
                        definition=definition_ref,
                        run_id=item.run.run_id,
                        source_commit=item.run.source_commit,
                        year=item.run.completed_at.year,
                        evidence_status=status,
                    )
                    add(citation)
    return entries


def _load_citations(ledger: Path) -> dict[str, MetricCitation | ResultCitation]:
    """Derive citations from the exported catalog results, never a duplicate ledger."""
    try:
        rows = json.loads(ledger.read_bytes(), object_pairs_hook=unique_json_object)[
            "results"
        ]
        items = tuple(
            CatalogResult.model_validate(
                {k: v for k, v in row.items() if k != "citations"}
            )
            for row in rows
        )
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise VerificationError("invalid results ledger") from exc
    return citations(items)


def _named_citation_refs(path: Path) -> dict[str, o.ArtifactRef]:
    """Read authored names mapped only to immutable evidence references."""
    if not path.exists():
        return {}
    try:
        raw = tomllib.loads(path.read_text())
        references = {}
        for name, value in raw.items():
            _validate_citation_name(name)
            references[name] = o.ArtifactRef.model_validate(value)
        return references
    except (OSError, TypeError, ValueError) as exc:
        raise VerificationError(f"invalid citation bindings: {path.name}") from exc


def _validate_citation_name(name: str) -> None:
    """Keep paper keys usable in TeX and separate from generated hash keys."""
    if not re.fullmatch(r"[a-z][a-z0-9_.-]*", name):
        raise ValueError(f"invalid semantic citation name: {name}")


def _named_citations(
    entries: dict[str, MetricCitation | ResultCitation], path: Path
) -> dict[str, MetricCitation | ResultCitation]:
    """Resolve names by full reference, never by display digest or numeric value."""
    by_ref = {item.reference: item for item in entries.values()}
    selected = {}
    for name, ref in _named_citation_refs(path).items():
        if ref not in by_ref:
            raise VerificationError(f"citation binding is absent from results: {name}")
        selected[name] = by_ref[ref]
    return selected


def _compile_citations(
    source: Path, ledger: Path
) -> tuple[bytes, list[dict[str, str]]] | None:
    """Compile requested bibliography keys after registry verification."""
    if not source.is_file():
        return None  # Paper build checks the source after binding replay.
    text = re.sub(r"(?<!\\)%[^\n]*", "", source.read_text())
    keys = re.findall(r"\\viperitem\s*\{([^{}]+)\}", text)
    values = re.findall(r"\\vpcite\s*\{([^{}]+)\}\s*\{([^{}]+)\}", text)
    if len(values) != len(re.findall(r"\\vpcite\b", text)):
        raise VerificationError("vpcite requires a citation key and format")
    if any(key not in keys for key, _ in values):
        raise VerificationError("vpcite requires a matching viperitem")
    if not keys:
        return None
    if len(keys) != len(set(keys)):
        raise VerificationError("duplicate viperitem key")
    entries = _load_citations(ledger)
    entries.update(_named_citations(entries, ledger.with_name("citations.toml")))
    commands = [
        r"\newcommand{\viperitem}[1]{%" + "\n"
        r"  \ifcsname viperitem:#1\endcsname%" + "\n"
        r"    \csname viperitem:#1\endcsname%" + "\n"
        r"  \else\PackageError{viper}{Unknown citation #1}{Compile citations first}\fi%"
        + "\n"
        "}\n"
    ]
    if values:
        commands.append(
            r"\newcommand{\vpcite}[2]{%" + "\n"
            r"  \ifcsname vpcite:#1:#2\endcsname%" + "\n"
            r"    \csname vpcite:#1:#2\endcsname~\cite{#1}%" + "\n"
            r"  \else\PackageError{viper}{Unknown value #1 #2}{Compile first}\fi%"
            + "\n}\n"
        )
    bindings = []
    for key in keys:
        citation = entries.get(key)
        if citation is None:
            raise VerificationError(f"unknown or changed citation: {key}")
        commands.append(
            rf"\expandafter\def\csname viperitem:{key}\endcsname"
            f"{{{citation.bibitem(key)}}}" + "\n"
        )
        bindings.append(
            {"kind": "citation", "key": key, "citation": citation.model_dump_json()}
        )
    for key, spec in dict.fromkeys(values):
        citation = entries[key]
        if not isinstance(citation, ResultCitation):
            raise VerificationError("vpcite requires a numerical result citation")
        if spec == "exact":
            value = repr(citation.value)
        elif re.fullmatch(r"\.[0-9]{1,2}[fp]", spec):
            # Percent signs are TeX comment markers, so use p in the source.
            fmt = spec.replace("p", "%")
            value = Paper._format(Fraction.from_float(citation.value), fmt)
        else:
            raise VerificationError("vpcite format must be exact, .4f or .2p")
        commands.append(
            rf"\expandafter\def\csname vpcite:{key}:{spec}\endcsname" + f"{{{value}}}\n"
        )
        bindings.append(
            {"kind": "citation_value", "key": key, "format": spec, "value": value}
        )
    return "".join(commands).encode("utf-8"), bindings


@dataclass(frozen=True)
class _Claim:
    plan: RatePlan | RationalPlan | RegisteredPlan
    scope: o.Data
    result: Result
    verification: str
    origin_checker: str
    rows: tuple[tuple[str, Fraction | str], ...]


_Plan = RatePlan | RationalPlan | RegisteredPlan


def _claim(metric: Callable[..., Any], result: Result) -> _Claim:
    """Authenticate the reachable applications and replay each occurrence once."""
    if type(result) is not Result:
        raise TypeError("expected a Result")
    if (
        not _methods.registered(metric)
        and getattr(getattr(metric, "__viper_metric__", None), "specification", None)
        is None
    ):
        raise VerificationError("publication requires a Lean specification")
    if result.producer is None:
        raise VerificationError("publication requires a verified stage measurement")
    root = o.reference(result)
    if result._issued_ref() != root:
        raise VerificationError("expected the original metric result reference")
    if result.metric_id is None:
        raise VerificationError("publication requires a verified stage measurement")

    # Discover the graph from the sealed argument references, before any numerical
    # replay. Neither numeric equality nor a project name selects trusted code.
    plans: dict[str, tuple[Callable[..., Any], _Plan]] = {}
    graph: dict[str, tuple[str, ...]] = {}
    origins: dict[str, tuple[o.Data, str, str]] = {}
    implementations: dict[str, str] = {}
    pending: list[tuple[o.ArtifactRef, dict[str, Callable[..., Any]]]] = [(root, {})]
    with _metric_records.verification_session():
        verified: list[Result] = []
        root_claim = None
        with _metric_records._records() as records:
            while pending:
                ref, parents = pending.pop()
                if ref.digest in graph:
                    continue
                raw = records.read(ref, Result)
                app = _metric_records._issued_call(records, ref, raw.producer)
                definition = records.read(app.definition, o.Definition)
                identity = definition.implementation
                origin = _origin(records, raw)
                if identity not in plans:
                    trusted = metric if ref == root else parents.get(identity)
                    scope = origin[0]
                    if trusted is None and scope.format == _registered.FORMAT:
                        spec, _, source, _ = _registered._unpack(scope)
                        if not source:
                            trusted = spec
                    if trusted is None:
                        raise VerificationError("missing trusted parent specification")
                    try:
                        compiled = metrics._compile_specification(trusted)
                    except (OSError, ValueError, TypeError, metrics.MetricError) as exc:
                        raise VerificationError(
                            "cannot verify trusted computation specification"
                        ) from exc
                    plans[identity] = trusted, compiled
                _, plan = plans[identity]
                expected = plan._definition()
                expected = expected.model_copy(
                    update={"inputs": (*expected.inputs, "recording")}
                )
                if (
                    expected != definition
                    or tuple(k for k, _ in app.arguments) != expected.inputs
                    or app.arguments[-1][1].selector
                    or (
                        isinstance(plan, RatePlan)
                        and any(r.selector for _, r in app.arguments)
                    )
                ):
                    raise VerificationError(
                        "wrong metric implementation or specification"
                    )
                selected = []
                for _, argument in app.arguments[:-1]:
                    if argument.selector:
                        if (
                            len(argument.selector) != 1
                            or type(argument.selector[0]) is not str
                        ):
                            raise VerificationError("invalid dependency selector")
                        selected.append(argument.digest)
                graph[ref.digest] = tuple(dict.fromkeys(selected))
                origins[ref.digest] = origin
                implementations[ref.digest] = identity
                sources = getattr(plan, "parents", {})
                pending.extend(
                    (o.ArtifactRef(digest=d), sources) for d in graph[ref.digest]
                )

            try:
                order = tuple(TopologicalSorter(graph).static_order())
            except CycleError as exc:
                raise VerificationError("cyclic result dependencies") from exc
            # A cached definition proves its identity, never another consumer's
            # permission to cite it. Check all edges before any numerical replay.
            for digest, dependencies in graph.items():
                sources = getattr(plans[implementations[digest]][1], "parents", {})
                for dependency in dependencies:
                    identity = implementations[dependency]
                    if identity not in sources and not _methods.registered(
                        plans[identity][0]
                    ):
                        raise VerificationError("missing trusted parent specification")

            for digest in order:
                claim = _replay(
                    records,
                    o.ArtifactRef(digest=digest),
                    *plans[implementations[digest]],
                    *origins[digest],
                )
                verified.append(claim.result)
                if digest == root.digest:
                    root_claim = claim
        # Source verification can register Git file proofs. Release the read
        # transaction first, and require the same sealed occurrence at every edge.
        for stored in verified:
            _metric_records.require_stage_membership(stored)
        if root_claim is None:
            raise VerificationError("missing publication root")
        return root_claim


def _origin(records: o.Records, raw: Result) -> tuple[o.Data, str, str]:
    """Authenticate the writer's original check and saved verification scope."""
    owner = o.ArtifactRef(digest=raw.producer.digest)
    checks = records.checks(owner)
    if len(checks) != 1:
        raise VerificationError("expected one specification check")
    verdict = records.read(checks[0], o.VerificationResult)
    call = _metric_records._issued_call(records, checks[0], verdict.producer)
    origin = records.read(call.definition, o.Definition)
    if tuple(k for k, _ in call.arguments) != ("subject", "scope", "evidence"):
        raise VerificationError("different verification inputs")
    scope = records.read(call.arguments[1][1], o.Data)
    if (
        verdict.fields != o.Verdict(decision="passed", reason=scope.format)
        or origin.purpose != "verification"
        or origin.inputs != ("subject", "scope", "evidence")
        or origin.outputs != ("verdict",)
        or any(r.selector for _, r in call.arguments)
        or call.arguments[0] != ("subject", owner)
    ):
        raise VerificationError("different verification scope")
    return scope, checks[0].digest, origin.implementation


def _replay(
    records: o.Records,
    ref: o.ArtifactRef,
    metric: Callable[..., Any],
    plan: _Plan,
    scope: o.Data,
    verification: str,
    origin_checker: str,
) -> _Claim:
    """Validate every argument independently, even when two share one producer."""
    raw = records.read(ref, Result)
    app = records.read(raw.producer, o.Application)
    coords, observation = _metric_records._specification_record(records, ref, raw, app)
    stored = _metric_records._bind(raw, ref, exact=observation.exact, stage=coords)
    if (
        stored.metric_id is None
        or stored.metric_id != metrics.metric_definition(metric).metric_id
    ):
        raise VerificationError(
            "wrong metric implementation or specification: different stage metric"
        )
    if not isinstance(plan, RegisteredPlan):
        _methods.check_name(
            stored.metric_id,
            plan.spec.definition,
            getattr(metric, "__name__", stored.metric_id),
        )
        if scope != plan._scope():
            raise VerificationError("different verification scope")
    expected = tuple(
        (name, arg.digest, arg.selector[0])
        for name, arg in app.arguments[:-1]
        if arg.selector
    )
    if observation.dependencies != expected:
        raise VerificationError("recorded dependencies differ from the application")
    rows: tuple[tuple[str, Fraction | str], ...]
    try:
        if isinstance(plan, RegisteredPlan):
            value, dependencies = plan.replay(records, app, coords, scope)
            stored = _result.attach(stored, value)
            if isinstance(value, _result.Clustering):
                rows = (
                    ("inertia", value.inertia),
                    ("iterations", str(value.iterations)),
                    ("converged", str(value.converged)),
                    ("assignments", str(tuple(value.assignments))),
                    (
                        "centers",
                        str(tuple(tuple(str(x) for x in row) for row in value.centers)),
                    ),
                )
            elif isinstance(value, _result.Bounded):
                rows = (
                    ("rounded binary64", str(stored.value)),
                    ("lower bound", value.lower),
                    ("upper bound", value.upper),
                )
            else:
                rows = (("value", value),)
        else:
            if isinstance(plan, RationalPlan):
                rows, dependencies = plan.replay(records, app, coords, scope)
            else:
                inputs = tuple(records.read(r, o.Data) for _, r in app.arguments[:-1])
                rows = plan._replay(inputs)
                dependencies = ()
            if rows != observation.exact:
                raise VerificationError("measurement fails exact specification replay")
    except ValueError as exc:
        raise VerificationError(str(exc)) from exc
    if dependencies != expected:
        raise VerificationError("replayed dependencies differ from the application")
    return _Claim(plan, scope, stored, verification, origin_checker, rows)


def _title(c: _Claim) -> str:
    if isinstance(c.plan, RegisteredPlan):
        spec = c.plan.spec
        return f"{spec.specification} v{spec.version}"
    return f"Project specification {c.plan.spec.definition}"


def _method(c: _Claim) -> str:
    p = c.plan
    proof = p.contract.theorem if isinstance(p, RatePlan) else "viperMatch"
    if isinstance(p, RegisteredPlan):
        proof = "Lean reference evaluation"
    return "\n".join(
        (
            f"{_title(c)} ({proof})",
            f"Specification SHA-256 {p.spec.sha256}",
            f"Implementation SHA-256 {p.identity}",
            f"Lean checker SHA-256 {c.origin_checker}",
            f"Verification {c.verification}",
            f"Metric result {c.result.ref.digest}",
        )
    )


def _figure(c: _Claim) -> str:
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 540 132" '
        f'data-result="{c.result.ref.digest}" role="img">',
        f"<title>{escape(_title(c))}</title>",
        '<rect width="540" height="132" fill="white"/>',
    ]
    for i, (name, ratio) in enumerate(c.rows):
        y = 20 + 52 * i
        if isinstance(c.plan, RatePlan) and isinstance(ratio, Fraction):
            svg.extend(
                [
                    f'<text x="12" y="{y + 20}">{escape(name)}</text>',
                    f'<rect x="130" y="{y}" width="320" height="28" fill="#e4edf0"/>',
                    f'<rect x="130" y="{y}" width="{float(320 * ratio)}" height="28" '
                    'fill="#08695c"/>',
                    f'<text x="465" y="{y + 20}">{ratio}</text>',
                ]
            )
        else:
            if i:
                continue
            label = (
                f"{name} = {ratio}"
                if isinstance(c.plan, RegisteredPlan)
                else str(ratio)
            )
            svg.append(
                f'<text x="270" y="80" text-anchor="middle" '
                f'font-size="24">{escape(label)}</text>'
            )
    return "\n".join([*svg, "</svg>"])


def figure(*, computation: Callable[..., Any], result: Result) -> str:
    """Render an SVG directly from the verified fields."""
    return _figure(_claim(computation, result))


def table(*, computation: Callable[..., Any], result: Result) -> str:
    """Render the full ordered set of exact measurements as Markdown."""
    c = _claim(computation, result)
    return "\n".join(
        [
            f"<!-- VIPER {c.result.ref.digest} -->",
            "| Field | Value |",
            "|---|---:|",
            *(f"| {k} | {q} |" for k, q in c.rows),
        ]
    )


def method(*, computation: Callable[..., Any], result: Result) -> str:
    """Cite the specific implementation, proof and verified measurement."""
    return _method(_claim(computation, result))


def document(*, computation: Callable[..., Any], result: Result) -> bytes:
    """Create a reproducible HTML figure, data table and methods citation."""
    return _document(_claim(computation, result))


def _document(c: _Claim) -> bytes:
    title = escape(_title(c))
    column = "Value" if isinstance(c.plan, RegisteredPlan) else "Exact value"
    rows = "".join(f"<tr><td>{escape(k)}</td><td>{q}</td></tr>" for k, q in c.rows)
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><title>{title}</title>
<style>body{{max-width:44rem;margin:3rem auto;font:16px system-ui;color:#132f40}}
h1{{font-size:1.4rem}}h2{{font-size:1rem;margin-top:2rem}}
table{{border-collapse:collapse;width:100%}}td,th{{padding:.6rem;text-align:left;
border-bottom:1px solid #c9dbda}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}
</style><h1>{title}</h1>
{_figure(c)}
<table><thead><tr><th>Field</th><th>{column}</th></tr></thead>
<tbody>{rows}</tbody></table>
<h2>Method and evidence</h2><pre>{escape(_method(c))}</pre></html>
""".encode()


def _record_replay(claim: _Claim, content: bytes | None = None) -> None:
    """Attach this host's check to the result while preserving the origin verdict."""
    subject = claim.result.ref
    details = {
        "origin_verification": claim.verification,
        "origin_checker": claim.origin_checker,
    }
    if content is None:
        kind = "viper/result-replay/1"
        details["result_sha256"] = subject.digest
    else:
        kind = "viper/document-replay/1"
        details["document_sha256"] = hashlib.sha256(content).hexdigest()
    evidence = o.Data(
        format=kind,
        content=json.dumps(details, sort_keys=True, separators=(",", ":")).encode(),
    )
    with _metric_records._records(write=True) as records:
        row = records.read(subject, Result)
        owner = o.ArtifactRef(digest=row.producer.digest)
        if records.checks(owner) != (o.ArtifactRef(digest=claim.verification),):
            raise VerificationError("original verification changed during replay")
        producer = records.begin_call(
            "verification",
            claim.plan.checker,
            (
                ("subject", subject),
                ("scope", records.publish(claim.scope)),
                ("evidence", records.publish(evidence)),
            ),
            ("verdict",),
        )
        check = o.VerificationResult(
            producer=producer,
            fields=o.Verdict(decision="passed", reason=evidence.format),
        )
        records.link_check(subject, records.complete(check))


def verify_result(*, computation: Callable[..., Any], result: Result) -> Result:
    """Replay the Lean specification and return the stored result for this occurrence.

    Use the returned result's exact(field) values in a custom figure or table.
    This check covers the data. Use verify() to check a VIPER document's bytes.
    """
    claim = _claim(computation, result)
    if claim.origin_checker != claim.plan.checker:
        _record_replay(claim)
    return claim.result


def verify(content: bytes, *, computation: Callable[..., Any], result: Result) -> bool:
    """Replay locally, comparing every byte with the original checker's citation.

    A different trusted local checker records a separate check on the result
    after the document matches. The original batch keeps its producing verdict.
    """
    if type(content) is not bytes:
        raise VerificationError("document differs from the verified measurement")
    claim = _claim(computation, result)
    if content != _document(claim):
        raise VerificationError("document differs from the verified measurement")
    if claim.origin_checker != claim.plan.checker:
        _record_replay(claim, content)
    return True


class Paper:
    """Compile verified numerical bindings and authenticated bibliography items."""

    def __init__(
        self, source: str | Path, *, results: str | Path | None = None
    ) -> None:
        """Select a trusted TeX source that inputs the adjacent metrics.tex."""
        workspace = local_scope_root()
        self._source = (workspace or Path.cwd()) / source
        if workspace is not None and not self._source.resolve().is_relative_to(
            workspace.resolve()
        ):
            raise ValueError("paper source must be inside the active workspace")
        self._results = (
            (workspace or Path.cwd()) / results
            if results is not None
            else (
                self._source.parent.parent
                if self._source.parent.name == "latex"
                else self._source.parent
            )
            / "evidence"
            / "results.json"
        )
        if workspace is not None and not self._results.resolve().is_relative_to(
            workspace.resolve()
        ):
            raise ValueError("results ledger must be inside the active workspace")
        self._bindings: dict[
            str, tuple[Callable[..., Any], o.ArtifactRef, str, str | None]
        ] = {}

    def cite(
        self,
        name: str,
        *,
        run_id: RunId,
        metric_id: MetricId,
        field: str | None = "value",
    ) -> o.ArtifactRef:
        """Bind a paper-specific name to one exact result or its method.

        Require a unique run, metric and field in the exported results. Use
        field=None for the metric definition. Existing names cannot be moved.
        """
        _validate_citation_name(name)
        entries = _load_citations(self._results)
        matches = {
            item.definition if field is None else item.reference
            for item in entries.values()
            if isinstance(item, ResultCitation)
            and (item.run_id, item.metric_id) == (run_id, metric_id)
            and (field is None or item.field == field)
        }
        if len(matches) != 1:
            raise VerificationError(
                "citation requires exactly one matching evidence reference"
            )
        ref = next(iter(matches))
        path = self._results.with_name("citations.toml")
        named = _named_citation_refs(path)
        if name in named:
            if named[name] != ref:
                raise VerificationError(f"citation name already bound: {name}")
            return ref
        named[name] = ref
        text = "".join(
            f"[{json.dumps(key)}]\ndigest = {json.dumps(value.digest)}\n"
            f"selector = {json.dumps(value.selector, ensure_ascii=False)}\n\n"
            for key, value in sorted(named.items())
        )
        replace_synchronized(path, text.encode("utf-8"))
        return ref

    def bind(
        self,
        name: str,
        *,
        computation: Callable[..., Any],
        result: Result | o.ArtifactRef | str,
        field: str = "value",
        format: str | None = None,
    ) -> None:
        """Pin a whole result and select its field for a LaTeX command.

        Give the command name without a backslash. Omit format for an exact
        integer or fraction, or use e.g. ".3f" for decimals or ".2%" for percent.
        """
        if type(name) is not str or not re.fullmatch(r"[A-Za-z]+", name):
            raise ValueError("LaTeX command name must contain only ASCII letters")
        if name in self._bindings:
            raise ValueError(f"duplicate LaTeX command: {name}")
        if not callable(computation):
            raise TypeError("expected a computation")
        if type(field) is not str or not field:
            raise ValueError("expected a nonempty result field")
        if format is not None and (
            type(format) is not str or not re.fullmatch(r"\.[0-9]{1,2}[f%]", format)
        ):
            raise ValueError(
                "expected a decimal or percentage format such as .3f or .2%"
            )
        if isinstance(result, Result):
            result = result.ref
        if isinstance(result, o.ArtifactRef):
            if result.selector:
                raise ValueError(
                    "provide the whole result and select its field with field="
                )
            result = result.digest
        if type(result) is not str:
            raise TypeError("expected a Result, ArtifactRef or result digest")
        ref = o.ArtifactRef(digest=result)
        self._bindings[name] = computation, ref, field, format

    @staticmethod
    def _format(value: Fraction, spec: str | None) -> str:
        if spec is None:
            if value.denominator == 1:
                return str(value.numerator)
            return rf"\ensuremath{{\frac{{{value.numerator}}}{{{value.denominator}}}}}"
        places = int(spec[1:-1])
        percent = spec.endswith("%")
        scale = 10**places
        # Fraction rounds halfway cases to even without a binary64 conversion.
        rounded = round(value * (100 if percent else 1) * scale)
        whole, remainder = divmod(abs(rounded), scale)
        sign = "-" if rounded < 0 else ""
        decimal = f".{remainder:0{places}d}" if places else ""
        return f"{sign}{whole}{decimal}" + (r"\%" if percent else "")

    def _render(
        self, citations: list[dict[str, str]] | None = None
    ) -> tuple[bytes, list[dict[str, str]]]:
        if not self._bindings and not citations:
            raise ValueError(
                "bind at least one result before building or verifying a paper"
            )
        checked: dict[tuple[int, str], Result] = {}
        commands: list[str] = []
        bindings: list[dict[str, str]] = []
        for name, (computation, ref, field, spec) in sorted(self._bindings.items()):
            key = id(computation), ref.digest
            if key not in checked:
                checked[key] = verify_result(
                    computation=computation, result=metrics.load(ref)
                )
            result = checked[key]
            try:
                value = result.exact(field)
            except (KeyError, ValueError) as exc:
                raise VerificationError(
                    f"{name} requires an exact scalar field {field!r}"
                ) from exc
            if type(value) is not Fraction:
                raise VerificationError(
                    f"{name} requires a defined exact rational field {field!r}"
                )
            commands.append(
                rf"\newcommand{{\{name}}}{{{self._format(value, spec)}}}" + "\n"
            )
            bindings.append(
                {
                    "name": name,
                    "digest": ref.digest,
                    "field": field,
                    "computation": metrics.metric_definition(computation).metric_id,
                    "format": spec or "exact",
                    "value": str(value),
                }
            )
        return ("".join(commands) or "% VIPER metrics\n").encode("ascii"), [
            *bindings,
            *(citations or []),
        ]

    def compile_citations(self) -> Path:
        """Compile selected viperitem entries to the adjacent citations.tex."""
        compiled = _compile_citations(self._source, self._results)
        if compiled is None:
            raise ValueError("paper does not request any viperitem citations")
        output = self._source.with_name("citations.tex")
        if (
            output == self._source
            or output.is_symlink()
            or (output.exists() and not output.is_file())
        ):
            raise VerificationError("citation output must be a regular file")
        _paper_build._publish(output, compiled[0])
        return output

    def build(self, *, logo: bool = False) -> Path:
        """Replay claims and compile the PDF with an optional last-page coil."""
        compiled = _compile_citations(self._source, self._results)
        return _paper_build.build(
            self._source,
            *self._render(compiled[1] if compiled else None),
            logo=logo,
            citations=compiled[0] if compiled else None,
        )

    def verify(self) -> Path:
        """Replay the bindings and check the existing paper against its receipt."""
        compiled = _compile_citations(self._source, self._results)
        return _paper_build.verify(
            self._source,
            *self._render(compiled[1] if compiled else None),
            citations=compiled[0] if compiled else None,
        )
