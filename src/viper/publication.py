"""Verify an exact metric occurrence and render its evidence for publication."""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from html import escape
from typing import Any

from . import _metric_records, metrics
from . import ontology as o
from ._ontology import MetricResult
from ._rate_compiler import RatePlan
from ._rational_spec import RationalPlan
from .evidence import VerificationError

__all__ = ["document", "figure", "method", "table", "verify", "verify_result"]


@dataclass(frozen=True)
class _Claim:
    plan: RatePlan | RationalPlan
    result: MetricResult
    verification: str
    origin_checker: str
    rows: tuple[tuple[str, Fraction], ...]


def _claim(metric: Callable[..., Any], result: MetricResult) -> _Claim:
    """Rebuild the proof, authenticate the occurrence, and replay the saved inputs."""
    if type(result) is not MetricResult:
        raise TypeError("expected a MetricResult")
    if (
        getattr(getattr(metric, "__viper_metric__", None), "specification", None)
        is None
    ):
        raise VerificationError("publication requires a Lean specification")
    plan = metrics.compile(metric)
    if not isinstance(plan, (RatePlan, RationalPlan)):
        raise VerificationError("unsupported metric proof")
    ref = o.reference(result)
    if result.ref != ref:
        raise VerificationError("expected the original metric result reference")
    stored = metrics.load(ref)
    if (
        stored.ref != ref
        or stored.status != "certified"
        or stored.fields != result.fields
        or stored.producer != result.producer
        or stored.producer.selector != (0,)
    ):
        raise VerificationError("expected this metric's verified result")
    owner = o.ArtifactRef(digest=stored.producer.digest)
    scope = plan._scope()
    with _metric_records._records() as records:
        app = _metric_records._issued_call(records, ref, stored.producer)
        expected = plan._definition()
        args = app.arguments
        if stored.metric_id is not None:
            if stored.metric_id != metrics.metric_definition(metric).metric_id:
                raise VerificationError("different stage metric")
            expected = expected.model_copy(
                update={"inputs": (*expected.inputs, "recording")}
            )
        if (
            records.read(app.definition, o.Definition) != expected
            or tuple(k for k, _ in args) != expected.inputs
            or any(r.selector for _, r in args)
        ):
            raise VerificationError("wrong metric implementation or specification")
        checks = records.checks(owner)
        if len(checks) != 1:
            raise VerificationError("expected one specification check")
        verdict = records.read(checks[0], o.VerificationResult)
        call = _metric_records._issued_call(records, checks[0], verdict.producer)
        origin = records.read(call.definition, o.Definition)
        if (
            verdict.fields != o.Verdict(decision="passed", reason=scope.format)
            or origin.purpose != "verification"
            or origin.inputs != ("subject", "scope", "evidence")
            or origin.outputs != ("verdict",)
            or tuple(k for k, _ in call.arguments) != origin.inputs
            or any(r.selector for _, r in call.arguments)
            or call.arguments[0] != ("subject", owner)
            or records.read(call.arguments[1][1], o.Data) != scope
        ):
            raise VerificationError("different verification scope")
        inputs = tuple(
            records.read(r, o.Data) for _, r in args[: len(plan._definition().inputs)]
        )
    rows = plan._replay(inputs)
    if rows != tuple((k, stored.exact(k)) for k, _ in stored.fields):
        raise VerificationError("measurement fails exact specification replay")
    return _Claim(plan, stored, checks[0].digest, origin.implementation, rows)


def _method(c: _Claim) -> str:
    p = c.plan
    proof = p.contract.theorem if isinstance(p, RatePlan) else "viperMatch"
    return "\n".join(
        (
            f"{p.spec.definition} ({proof})",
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
        f"<title>{escape(c.plan.spec.definition)}</title>",
        '<rect width="540" height="132" fill="white"/>',
    ]
    for i, (name, ratio) in enumerate(c.rows):
        y = 20 + 52 * i
        if isinstance(c.plan, RatePlan):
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
            svg.append(
                f'<text x="270" y="80" text-anchor="middle" '
                f'font-size="36">{ratio}</text>'
            )
    return "\n".join([*svg, "</svg>"])


def figure(*, metric: Callable[..., Any], result: MetricResult) -> str:
    """Render an SVG directly from the verified fields."""
    return _figure(_claim(metric, result))


def table(*, metric: Callable[..., Any], result: MetricResult) -> str:
    """Render the full ordered set of exact measurements as Markdown."""
    c = _claim(metric, result)
    return "\n".join(
        [
            f"<!-- VIPER {c.result.ref.digest} -->",
            "| Field | Value |",
            "|---|---:|",
            *(f"| {k} | {q} |" for k, q in c.rows),
        ]
    )


def method(*, metric: Callable[..., Any], result: MetricResult) -> str:
    """Cite the specific implementation, proof and verified measurement."""
    return _method(_claim(metric, result))


def document(*, metric: Callable[..., Any], result: MetricResult) -> bytes:
    """Create a reproducible HTML figure, data table and methods citation."""
    return _document(_claim(metric, result))


def _document(c: _Claim) -> bytes:
    title = escape(c.plan.spec.definition)
    rows = "".join(f"<tr><td>{escape(k)}</td><td>{q}</td></tr>" for k, q in c.rows)
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><title>{title}</title>
<style>body{{max-width:44rem;margin:3rem auto;font:16px system-ui;color:#132f40}}
h1{{font-size:1.4rem}}h2{{font-size:1rem;margin-top:2rem}}
table{{border-collapse:collapse;width:100%}}td,th{{padding:.6rem;text-align:left;
border-bottom:1px solid #c9dbda}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}
</style><h1>{title}</h1>
{_figure(c)}
<table><thead><tr><th>Field</th><th>Exact value</th></tr></thead>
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
        row = records.read(subject, MetricResult)
        owner = o.ArtifactRef(digest=row.producer.digest)
        if records.checks(owner) != (o.ArtifactRef(digest=claim.verification),):
            raise VerificationError("original verification changed during replay")
        producer = records.begin_call(
            "verification",
            claim.plan.checker,
            (
                ("subject", subject),
                ("scope", records.publish(claim.plan._scope())),
                ("evidence", records.publish(evidence)),
            ),
            ("verdict",),
        )
        check = o.VerificationResult(
            producer=producer,
            fields=o.Verdict(decision="passed", reason=evidence.format),
        )
        records.link_check(subject, records.complete(check))


def verify_result(*, metric: Callable[..., Any], result: MetricResult) -> MetricResult:
    """Replay the Lean specification and return the stored result for this occurrence.

    Use the returned result's exact(field) values in a custom figure or table.
    This check covers the data. Use verify() to check a VIPER document's bytes.
    """
    claim = _claim(metric, result)
    if claim.origin_checker != claim.plan.checker:
        _record_replay(claim)
    return claim.result


def verify(content: bytes, *, metric: Callable[..., Any], result: MetricResult) -> bool:
    """Replay locally, comparing every byte with the original checker's citation.

    A different trusted local checker records a separate check on the result
    after the document matches. The original batch keeps its producing verdict.
    """
    if type(content) is not bytes:
        raise VerificationError("document differs from the verified measurement")
    claim = _claim(metric, result)
    if content != _document(claim):
        raise VerificationError("document differs from the verified measurement")
    if claim.origin_checker != claim.plan.checker:
        _record_replay(claim, content)
    return True
