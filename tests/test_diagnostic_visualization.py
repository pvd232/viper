"""Inspect the SVG projection of real observations and synthetic scale limits."""

import sys
from fractions import Fraction
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from tests._documentation import ROOT, python_blocks
from tests.test_bound_measurement import make_job
from viper._diagnostic import Outcome, digest
from viper.diagnostics import DiagnosticRecord, execute, receipt, reload
from viper.evidence import VerificationError
from viper.visualization import diagnostic_svg


@pytest.fixture(scope="module")
def record(tmp_path_factory: pytest.TempPathFactory) -> DiagnosticRecord:
    """Check a mix of finite scores and zero-norm inputs with the pinned probe."""
    job = make_job(tmp_path_factory.mktemp("chart"), zero=True)
    paths = dict(root=job.root, artifact=job.path, binary=job.binary, store=job.root)
    ref = execute(job.plan, origin=job.authorizations[0].origin, **paths)
    return reload(job.plan, ref, **paths)


@pytest.mark.documentation(("docs/reference/api.md", "python", (9,)))
def test_original_occurrences(
    record: DiagnosticRecord, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep repeated assignments, role order and undefinedness visible."""
    monkeypatch.chdir(tmp_path)
    program = python_blocks((ROOT / "docs/reference/api.md").read_text())[9]
    exec(compile(program, "docs/reference/api.md", "exec"), {"record": record})
    svg = (tmp_path / "diagnostic.svg").read_text(encoding="utf-8")
    root = ET.fromstring(svg)
    for text in (
        record.measurement.origin.run,
        record.measurement.execution,
        record.plan.policy,
        record.plan.source.artifact_sha256,
    ):
        assert text in svg
    rows = root.findall("{*}g")
    assert record.citation and root.attrib["data-owner"] == record.citation.digest
    assert root.attrib["data-execution"] == record.measurement.execution
    assert [row.attrib["data-ordinal"] for row in rows] == ["0", "1", "2"]
    assert [row.attrib["data-field"] for row in rows] == ["first", "other", "again"]
    assert rows[0].attrib["aria-label"].startswith("0 first left 21 (0)")
    assert rows[2].attrib["aria-label"].startswith("2 again left 21 (0)")
    assert rows[0][4].text == "undefined · zero norm"
    assert rows[1][4].text == repr(record.measurement.observations[1].outcome.value)
    assert len(root.findall(".//{*}circle")) == 1


def test_reject_substitution(record: DiagnosticRecord) -> None:
    """Reject even an equal-valued field with a substituted occurrence."""
    a, b, c = record.measurement.observations
    for rows in (
        (a, b),
        (c, b, a),
        (a, b, c.model_copy(update={"field": a.field})),
        (a, b, c.model_copy(update={"binding": b.binding})),
        (a, b, c.model_copy(update={"ordinal": 0})),
    ):
        wrong = record.measurement.model_copy(update={"observations": rows})
        with pytest.raises(VerificationError):
            diagnostic_svg(record.model_copy(update={"measurement": wrong}))
    plan = record.plan.model_copy(update={"policy": "absolute"})
    with pytest.raises(VerificationError):
        diagnostic_svg(record.model_copy(update={"plan": plan}))


def test_single_attribution(record: DiagnosticRecord) -> None:
    """Escape dynamic text and show only the original score under attribution."""
    label = '"><script>&'
    metric = record.plan.metric.model_copy(update={"metric_id": label})
    plan = record.plan.model_copy(
        update={
            "metric": metric,
            "policy": "attribution",
            "calls": record.plan.calls[:1],
        }
    )
    left = record.measurement.observations[0]
    edits = {"plan": digest(plan), "observations": (left,)}
    single = DiagnosticRecord(
        plan=plan,
        measurement=record.measurement.model_copy(update=edits),
        verification=record.verification.model_copy(update=edits),
    )
    root = ET.fromstring(diagnostic_svg(single))
    assert root.findtext("{*}title", "").startswith(label)
    assert root.find(".//{*}script") is None
    assert root.find(".//{*}circle") is None
    assert root.findall("{*}g")[0][4].text == "undefined · zero norm"


@pytest.mark.parametrize(
    "limits",
    [
        (-sys.float_info.max, -0.0, sys.float_info.max),
        (-(2**-1074), 2**-1074, 5 * 2**-1074),
        (-0.7859, -0.00101, 0.88),
    ],
)
def test_finite_range(
    record: DiagnosticRecord, limits: tuple[float, float, float]
) -> None:
    """Keep all 171 occurrences and avoid overflow across opposite extremes."""
    values = list(limits) * 57
    calls, entries = [], []
    for i, value in enumerate(values):
        name = f"score_{i}"
        update = {"ordinal": i, "field": name, "outcome": Outcome(value=value)}
        calls.append(record.plan.calls[1].model_copy(update={"field": name}))
        entries.append(record.measurement.observations[1].model_copy(update=update))
    plan = record.plan.model_copy(
        update={"calls": tuple(calls), "policy": "attribution"}
    )
    observed = {"plan": digest(plan), "observations": tuple(entries)}
    comparison = tuple(
        item.model_copy(update={"outcome": Outcome(value=9.0)}) for item in entries
    )
    many = DiagnosticRecord(
        plan=plan,
        measurement=record.measurement.model_copy(update=observed),
        verification=record.verification.model_copy(
            update={**observed, "observations": comparison}
        ),
    )
    root = ET.fromstring(diagnostic_svg(many))
    dots = root.findall(".//{*}circle")
    assert len(dots) == 171
    x, y, z = [float(dot.attrib["cx"]) for dot in dots[:3]]
    assert 0 < x < y < z < int(root.attrib["width"])
    low, middle, high = map(Fraction, limits)
    expected = x + float((middle - low) / (high - low)) * (z - x)
    assert dots[1].attrib["cx"] == f"{expected:.2f}"
    assert root.findall("{*}g")[1][4].text == repr(limits[1])
    assert many.measurement.observations[1].outcome is entries[1].outcome
    with pytest.raises(ValueError, match="unpublished"):
        many.select("score_1")


@pytest.mark.documentation(("docs/reference/api.md", "python", (10,)))
def test_successive_requests(tmp_path: Path) -> None:
    """Execute the documented session and retain the first worker identity."""
    job = make_job(tmp_path)
    paths = dict(root=job.root, artifact=job.path, binary=job.binary, store=job.root)
    program = python_blocks((ROOT / "docs/reference/api.md").read_text())[10]
    values: dict[str, Any] = {"plan": job.plan, "paths": paths}
    exec(compile(program, "docs/reference/api.md", "exec"), values)
    ref = values["ref"]
    proof = receipt(ref, store=tmp_path)
    assert (
        proof.bitwise_anchor
        and proof.bitwise_anchor[0] != proof.authorization.measurement
    )
    assert reload(job.plan, ref, **paths).measurement.origin.stage == "second"
