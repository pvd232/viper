"""Exercise exact observations, grouped summaries and saved views across processes."""

import math
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from contextlib import chdir
from fractions import Fraction
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

import pytest

from tests import _compiler as portable
from tests import test_portable_metric_reuse as examples
from tests._documentation import ROOT, python_blocks
from tests.test_portable_plan import _example
from viper import (
    _portable_execution,
    _portable_results,
    _portable_run,
    ontology,
)
from viper._portable_summary import unbind
from viper.evidence import VerificationError
from viper.storage import ArtifactStore

checker = examples.checker


def diagnose(rows, *, group_by="pair"):
    """Apply one fixed field to the explicit observed membership."""
    return portable.diagnose(
        rows,
        field="gap",
        metadata={
            "question": "How often does the order reverse?",
            "group_by": group_by,
            "inclusion": "Include all measured pairs except explicit holdouts.",
            "interpretation": "A negative gap indicates a swap.",
        },
    )


@pytest.fixture(scope="module")
def published(tmp_path_factory: pytest.TempPathFactory, checker: Path):
    """Retain independent measurements that exercise both kinds of rounding loss."""
    root = tmp_path_factory.mktemp("science")
    with chdir(root):
        (root / "viper.toml").write_text('[storage]\ndestination = "local"\n')
        path = root / "inputs.npz"
        plan = examples._comparison(checker, path)
        metric = plan
        multi = metric.measure(artifact=path, checker=checker)
        unit = portable.input("a", ("x", "y"))
        refs = []
        for value in (
            Fraction(-1, 2**1075),
            Fraction(),
            Fraction(2**53 + 1, 2**53),
            Fraction(2**52 + 1, 2**52),
            Fraction(),
        ):
            factor = portable.Rational(
                numerator=value.numerator, denominator=value.denominator
            )
            scalar = portable.plan(
                source=plan.source,
                inventory=plan.inventory,
                checker=plan.checker,
                fields={"gap": portable.scale(factor, portable.dot(unit, unit))},
                keys={"a": 100},
            )
            refs.append(scalar.measure(artifact=path, checker=checker))
        path.unlink()
    return root, metric, multi, refs


@pytest.fixture
def data(published, monkeypatch):
    """Reopen the workspace after removing the source files."""
    root, metric, multi, refs = published
    monkeypatch.chdir(root)
    return metric, multi, refs


def test_order_and_decisions(data):
    """Reject ambiguous fields and distinguish negative underflow from an exact tie."""
    metric, multi, (tiny, zero, _, _, other) = data
    logical = portable.audit(multi)
    assert isinstance(logical, portable.Result)
    assert logical == portable.load(multi)
    result = portable.evidence(multi)
    assert isinstance(result, portable.MetricEvidence)
    assert (
        tuple(result.fields)
        == tuple(f.name for f in metric.fields)
        == (
            "a_r_a_s",
            "b_r_b_s",
            "a_r_b_s",
            "b_r_a_s",
            "same",
            "swapped",
            "same_minus_swapped",
        )
    )
    assert result.scalar("same_minus_swapped") == Fraction(3, 10)
    with pytest.raises(VerificationError, match="named"):
        result.scalar()
    with pytest.raises(VerificationError, match="unknown"):
        diagnose({"pair": (("x", multi),)})
    negative = portable.evidence(tiny)
    assert isinstance(negative, portable.MetricEvidence)
    assert negative["gap"] == 0 and math.copysign(1, negative["gap"]) == -1
    assert negative.scalar() == Fraction(-1, 2**1075)
    a, b = portable.evidence(zero), portable.evidence(other)
    assert isinstance(a, portable.MetricEvidence) and isinstance(
        b, portable.MetricEvidence
    )
    assert (
        a.exact == b.exact
        and zero != other
        and zero.select("gap") != other.select("gap")
    )
    saved = diagnose({"pair": (("a", tiny), ("b", zero), ("c", other))})
    finding = portable.audit(saved)
    assert isinstance(finding, ontology.ReferenceResult)
    group = portable.evidence(finding.fields[0][1])
    assert isinstance(group.source, ontology.Application)
    assert group.exact["ties"] == 2
    assert group.exact["reversal_fraction"] == Fraction(1, 3)
    assert portable.exact(finding.fields[0][1].select("denominator")) == 3
    assert portable.value(finding.fields[0][1].select("ties")) == 2
    counts = portable.report(
        title="Ties", kind="table", field="ties", diagnostics=(saved,)
    )
    assert portable.exact(portable.project(counts)[0][0]) == 2
    assert dict(group.source.arguments)["value_0"] == tiny.select("gap")
    assert set(dict(group.source.arguments)) == {
        "metadata",
        "group",
        "subject_0",
        "subject_1",
        "subject_2",
        "value_0",
        "value_1",
        "value_2",
    }
    with patch.object(ArtifactStore, "read", side_effect=AssertionError):
        field, metadata, groups = portable.selections(saved)
        assert field == "gap" and metadata["group_by"] == "pair"
        labels = [
            portable.classify(portable.exact(ref.select(field)), excluded=bool(reason))
            for _, ref, *reason in groups["pair"]
            if ref is not None
        ]
    assert labels == [
        "reversal",
        "tie",
        "tie",
    ]


def test_summary_evidence(data):
    """Round the exact mean once and retain exclusions from an undefined group."""
    _, _, (tiny, _, left, right, _) = data
    ref = diagnose(
        {
            "pair": (("first", left), ("second", right)),
            "empty": (("third", tiny, "held out"), ("fourth", None, "missing fit")),
        }
    )
    saved = portable.load(ref)
    assert isinstance(saved, ontology.ReferenceResult)
    group, excluded = (ref for _, ref in saved.fields)
    field, metadata, groups = portable.selections(ref)
    assert tuple(groups) == ("pair", "empty")
    selected, held_out = groups.values()
    logical = portable.audit(group)
    assert isinstance(logical, portable.Result)
    assert isinstance(group, ontology.ArtifactRef)
    metric = portable.evidence(group)
    assert isinstance(metric, portable.MetricEvidence)
    assert isinstance(metric.source, ontology.Application)
    with ontology.Records.transaction(ArtifactStore().registry) as records:
        assert unbind(records, metric.source) == (field, metadata, "pair", selected)
    assert metric.exact["mean"] == 1 + Fraction(3, 2**54)
    assert metric["mean"] == 1.0000000000000002
    assert portable.value(group.select("reversal_fraction")) == 0
    assert metric.exact["denominator"] == 2
    assert [operand for _, operand, *_ in selected] == [left, right]
    empty_result = portable.audit(excluded)
    assert isinstance(empty_result, portable.Result)
    assert empty_result.fields == (
        ("denominator", 0),
        ("ties", 0),
        ("mean", None),
        ("reversal_fraction", None),
    )
    assert isinstance(excluded, ontology.ArtifactRef)
    empty = portable.evidence(excluded)
    assert isinstance(empty, portable.MetricEvidence)
    assert empty.fields == {
        "denominator": 0,
        "ties": 0,
        "mean": None,
        "reversal_fraction": None,
    }
    assert [member[-1] for member in held_out] == [
        "held out",
        "missing fit",
    ]
    with pytest.raises(VerificationError, match="undefined"):
        empty.scalar("mean")


def test_failed_group(tmp_path: Path, checker: Path, monkeypatch):
    """Retain an explicit failure group even when no producer returned a number."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").write_text('[storage]\ndestination = "local"\n')
    ref = diagnose({"all": (("x", None, "missing fit"),)})
    result = portable.audit(ref)
    assert isinstance(result, ontology.ReferenceResult)
    assert portable.exact(result.fields[0][1].select("mean")) is None
    assert portable.exact(result.fields[0][1].select("reversal_fraction")) is None
    field, _, failed = portable.selections(ref)
    assert field == "gap" and failed == {"all": (("x", None, "missing fit"),)}
    assert portable.classify(None, excluded=True) == "excluded"
    assert portable.selections(portable.diagnose(failed, field="other"))[0] == "other"
    with pytest.raises(ValueError, match="requires a measurement"):
        diagnose({"all": (("x", None),)})


def _offline(root, diagnostic_id):
    """A new interpreter can compose both reports with calculation disabled."""

    def stop(*args, **kwargs):
        """Fail on any attempt to recompute or consult the original input."""
        raise AssertionError("unexpected execution")

    with (
        chdir(root),
        patch.object(_portable_execution, "compute_verified", stop),
        patch.object(_portable_execution, "check_original", stop),
        patch.object(_portable_results, "diagnose", stop),
        patch.object(_portable_results, "summarize", stop),
        patch.object(ArtifactStore, "resolve", stop),
        patch.object(ArtifactStore, "read", stop),
    ):
        ids = []
        for kind in ("table", "figure"):
            ref = portable.report(
                title="Reversals",
                kind=kind,
                field="reversal_fraction",
                diagnostics=(diagnostic_id,),
            )
            report = portable.load(ref)
            assert isinstance(report, ontology.Application)
            assert report.arguments[3:] == (("diagnostic_0", diagnostic_id),)
            assert portable.exact(portable.project(ref)[0][0]) == Fraction(1, 2)
            ids.append(ref)
        return ids


def test_recursive_report(data, monkeypatch):
    """Recheck shared leaves once per audit, including on the next call."""
    _, _, (tiny, zero, *_) = data
    obs = {"pair": (("x", tiny), ("y", zero))}
    first = diagnose(obs)
    second = diagnose(
        {"held out": (("x", tiny, "omitted restart"), ("y", zero))},
        group_by="restart",
    )
    with ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        table, figure = pool.submit(_offline, Path.cwd(), first).result(timeout=90)
    t, f = portable.load(table), portable.load(figure)
    assert isinstance(t, ontology.Application) and isinstance(f, ontology.Application)
    assert table != figure
    assert portable.project(table) == portable.project(figure) and portable.exact(
        portable.project(table)[0][0]
    ) == Fraction(1, 2)
    both = portable.report(
        title="Both",
        kind="table",
        field="reversal_fraction",
        diagnostics=(first, second),
    )
    with patch.object(
        _portable_execution, "check_original", wraps=_portable_execution.check_original
    ) as check:
        report = portable.audit(both)
        assert isinstance(report, ontology.Application)
        assert [
            portable.exact(c) for group in portable.project(both) for c in group
        ] == [
            Fraction(1, 2),
            0,
        ]
        assert check.call_count == 2
        assert portable.audit(both) == report
        assert check.call_count == 4
    monkeypatch.setenv("VIPER_CHECKER_SHA256", "0" * 64)
    assert portable.load(both) == report
    with pytest.raises(VerificationError, match="trusted"):
        portable.audit(both)


def test_reject_substitution(data):
    """A second authorized zero and a new report statistic cannot replace a source."""
    _, _, (_, zero, _, _, other) = data
    first = diagnose({"pair": (("a", zero),)})
    second = diagnose({"pair": (("a", other),)})
    a, b = portable.load(first), portable.load(second)
    assert isinstance(a, ontology.ReferenceResult) and isinstance(
        b, ontology.ReferenceResult
    )
    one, two = a.fields[0][1], b.fields[0][1]
    assert portable.evidence(one).calculation == portable.evidence(two).calculation
    registry = ArtifactStore().registry
    with ontology.Records.transaction(registry, write=True) as records:
        original = records.read(first, ontology.ReferenceResult)
        app = records.read(original.producer, ontology.Application)
        bad = _portable_results._publish(records, app.arguments, (two,))
    with pytest.raises(VerificationError, match="selection"):
        portable.audit(bad)
    ref = portable.report(
        title="View", kind="table", field="mean", diagnostics=(first,)
    )
    report = portable.load(ref)
    assert isinstance(report, ontology.Application)
    with ontology.Records.transaction(registry, write=True) as records:
        # A different input creates a different application. A metric in a
        # diagnostic slot may pass structural binding but fails admission.
        args = report.arguments[:3]
        changed = records.publish(
            ontology.Application(
                definition=report.definition,
                arguments=(*args, ("diagnostic_0", second)),
            )
        )
        invalid = records.publish(
            ontology.Application(
                definition=report.definition, arguments=(*args, ("diagnostic_0", zero))
            )
        )
        with pytest.raises(ontology.PublicationError, match="argument order"):
            records.publish(
                ontology.Application(
                    definition=report.definition,
                    arguments=tuple(reversed(report.arguments)),
                )
            )
    assert changed != ref and portable.project(changed) != portable.project(ref)
    with pytest.raises(VerificationError, match="type"):
        portable.audit(invalid)
    for cls, old in ((report, "cells"), (a, "findings")):
        with pytest.raises(ValueError, match="Extra inputs"):
            type(cls).model_validate({**cls.model_dump(), old: (1,)})
    with pytest.raises(VerificationError, match="type"):
        portable.report(title="Bad", kind="figure", field="mean", diagnostics=(zero,))
    with pytest.raises(VerificationError, match="verified summary"):
        invalid_field = cast(Any, "median")
        portable.report(
            title="Bad", kind="table", field=invalid_field, diagnostics=(first,)
        )
    with patch.object(ArtifactStore, "write") as write:
        with pytest.raises(VerificationError, match="duplicate"):
            diagnose({"ok": (("first", other),), "pair": (("a", zero), ("b", zero))})
        write.assert_not_called()
    with pytest.raises(VerificationError, match="original measurement"):
        diagnose({"pair": (("a", one),)})
    with pytest.raises(VerificationError, match="unregistered"):
        portable.load(first.model_copy(update={"digest": "f" * 64}))


def test_wrong_exact_same_bits(data, monkeypatch):
    """Even two consistent forged operands with the original bits fail Lean replay."""
    _, _, (tiny, *_) = data
    metric = portable.evidence(tiny)
    assert isinstance(metric, portable.MetricEvidence)
    saved = metric.calculation
    assert isinstance(saved, _portable_execution.Record)
    forged = {"exact": (("gap", Fraction(-1, 2**1076)),)}
    wrong = saved.model_copy(
        update={
            key: getattr(saved, key).model_copy(update=forged)
            for key in ("measurement", "verification")
        }
    )
    tampered = metric.model_copy(update={"calculation": wrong})
    monkeypatch.setattr(_portable_run, "load", lambda ref: tampered)
    with pytest.raises(VerificationError, match="exact fields"):
        portable.audit(tiny)


@pytest.mark.documentation(
    ("docs/explanation/portable-compiler-api.md", "python", (0, 1, 2))
)
def test_saved_workflow_in_guide(tmp_path: Path, checker: Path, monkeypatch):
    """Run every published saved-result example against a real retained measurement."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").write_text('[storage]\ndestination = "local"\n')
    path = tmp_path / "source.npz"
    plan = _example(checker, path)
    result_id = plan.measure(artifact=path, checker=checker)
    document = ROOT / "docs/explanation/portable-compiler-api.md"
    namespace: dict[str, Any] = {"result_id": result_id}
    for snippet in python_blocks(document.read_text()):
        exec(compile(snippet, str(document), "exec"), namespace)
    assert namespace["score"] == 1 / 3
    assert namespace["reproduced"].subject == result_id
    assert namespace["reproduced"].fields.decision == "passed"
    assert namespace["replayed"] == namespace["table"]
    assert namespace["rate"] == 0


def test_bad_denominator(data):
    """A summary cannot silently count excluded or missing comparisons."""
    _, _, (tiny, zero, *_) = data
    ref = diagnose({"pair": (("x", tiny), ("y", zero, "held out"))})
    result = portable.load(ref)
    assert isinstance(result, ontology.ReferenceResult)
    group = result.fields[0][1]
    assert isinstance(group, ontology.ArtifactRef)
    saved = portable.evidence(group)
    assert isinstance(saved, portable.MetricEvidence)
    document = saved.model_dump(mode="json")
    document["calculation"][0][1] = "2"
    with pytest.raises(ValueError, match="retained membership"):
        portable.MetricEvidence.model_validate(document)


def test_missing_dependency(data, monkeypatch):
    """A saved projection can be read offline while replay requires the actual input."""
    _, _, (tiny, *_) = data
    finding = diagnose({"pair": (("x", tiny),)})
    ref = portable.report(
        title="View", kind="figure", field="mean", diagnostics=(finding,)
    )
    report = portable.load(ref)

    def unavailable(*args, **kwargs):
        """Simulate a missing original artifact."""
        raise FileNotFoundError("missing original")

    monkeypatch.setattr(ArtifactStore, "resolve", unavailable)
    assert portable.load(ref) == report
    with pytest.raises(FileNotFoundError, match="missing original"):
        portable.audit(ref)


def test_repeated_audit(data):
    """Keep completed checks distinct even when the result and verdict agree."""
    _, ref, _ = data
    registry = ArtifactStore().registry
    with ontology.Records.transaction(registry) as records:
        previous = records.checks(ref)
    original = portable.load(ref)
    assert portable.audit(ref) == portable.audit(ref) == original
    with ontology.Records.transaction(registry) as records:
        checks = records.checks(ref)
        assert checks[:-2] == previous
        assert checks[-2] != checks[-1]
        for check in checks[-2:]:
            verdict = records.read(check, ontology.VerificationResult)
            assert verdict.fields.decision == "passed"
            assert records.read(verdict.producer, ontology.Application).arguments[
                0
            ] == ("subject", ref)


def test_exact_projection_and_repeated_diagnostic(data):
    """Two uses of one result have separate slots even when their targets agree."""
    _, _, (_, _, left, right, _) = data
    ref = diagnose(
        {"pair": (("l", left), ("r", right)), "empty": (("missing", None, "no input"),)}
    )
    with patch.object(ArtifactStore, "read", side_effect=AssertionError("file read")):
        report_id = portable.report(
            title="Repeated", kind="table", field="mean", diagnostics=(ref, ref)
        )
        report = portable.load(report_id)
        assert isinstance(report, ontology.Application)
        groups = portable.project(report_id)
        assert len(groups) == 2 and groups[0] == groups[1]
        mean, missing = groups[0]
        assert portable.exact(mean) == 1 + Fraction(3, 2**54)
        assert portable.exact(mean) != Fraction(portable.value(mean))
        assert portable.exact(missing) is None
        with ontology.Records.transaction(ArtifactStore().registry) as records:
            a = report_id.select("diagnostic_0")
            b = report_id.select("diagnostic_1")
            assert a != b and records.resolve(a) == records.resolve(b) == ref
            assert records.resolve(ref.select("group_0")).select("mean") == mean
        for bad in (
            ref,
            mean.select("mean"),
            ontology.ArtifactRef(digest=mean.digest).select("missing"),
        ):
            with pytest.raises(VerificationError):
                portable.exact(bad)
        assert set(report.model_dump()) == {"definition", "arguments"}
        assert report.arguments[3:] == (("diagnostic_0", ref), ("diagnostic_1", ref))
        with (
            patch.object(ontology.Records, "issue", side_effect=AssertionError),
            patch.object(ontology.Records, "start", side_effect=AssertionError),
            patch.object(ontology.Records, "complete", side_effect=AssertionError),
        ):
            assert (
                portable.report(
                    title="Repeated", kind="table", field="mean", diagnostics=(ref, ref)
                )
                == report_id
            )
            assert (
                portable.report(
                    title="Other", kind="table", field="mean", diagnostics=(ref, ref)
                )
                != report_id
            )
            different = portable.report(
                title="Repeated",
                kind="table",
                field="reversal_fraction",
                diagnostics=(ref, ref),
            )
            assert different != report_id
            assert portable.exact(portable.project(different)[0][0]) == 0
        with pytest.raises(VerificationError, match="invalid report"):
            portable.report(title="Empty", kind="table", field="mean", diagnostics=())
        with pytest.raises(VerificationError, match="table or figure"):
            portable.report(
                title="Bad", kind=cast(Any, "pie"), field="mean", diagnostics=(ref,)
            )
        with pytest.raises(VerificationError, match="presentation text"):
            portable.report(title="", kind="table", field="mean", diagnostics=(ref,))


def test_group_obligations(data):
    """A diagnostic has one question and at most one summary per group."""
    _, _, (_, zero, _, _, other) = data
    a = portable.load(diagnose({"pair": (("z", zero),)}))
    b = portable.load(diagnose({"other": (("x", other),)}, group_by="restart"))
    assert isinstance(a, ontology.ReferenceResult) and isinstance(
        b, ontology.ReferenceResult
    )
    registry = ArtifactStore().registry
    for second in (a, b):
        with ontology.Records.transaction(registry, write=True) as records:
            left = records.read(a.producer, ontology.Application).arguments
            right = records.read(second.producer, ontology.Application).arguments
            bad = _portable_results._publish(
                records,
                (*left, ("producer_1", right[0][1]), ("evidence_1", right[1][1])),
                (a.fields[0][1], second.fields[0][1]),
            )
        with pytest.raises(VerificationError, match="mixed or repeated"):
            portable.selections(bad)


def test_canonical_group_application(data):
    """A forged selector or reordered binding fails even on a valid source."""
    _, _, (tiny, zero, *_) = data
    rows = {"pair": (("a", tiny), ("b", zero, "holdout"), ("c", None, "missing"))}
    original = portable.diagnose(rows, field="gap", metadata={"b": "one", "a": "two"})
    field, metadata, groups = portable.selections(original, verify=True)
    assert (field, metadata, groups) == ("gap", {"a": "two", "b": "one"}, rows)
    with ontology.Records.transaction(ArtifactStore().registry) as records:
        ref = records.resolve(original.select("group_0"))
        app = records.read(
            records.read(ref, ontology.Result).producer, ontology.Application
        )
        args = dict(app.arguments)
        assert args["value_1"] == zero.select("gap") and "value_2" not in args
        assert "field" not in args
        for forged in (
            tuple(reversed(app.arguments)),
            tuple({**args, "value_1": zero.select("other")}.items()),
            tuple({**args, "value_1": tiny.select("gap")}.items()),
            (*app.arguments, ("value_1", args["value_1"])),
        ):
            with pytest.raises(VerificationError):
                unbind(
                    records,
                    ontology.Application(definition=app.definition, arguments=forged),
                )
    with pytest.raises(VerificationError, match="duplicate"):
        portable.diagnose({"pair": (("a", tiny), ("different", tiny))}, field="gap")
    with pytest.raises(VerificationError, match="whole"):
        portable.diagnose({"pair": (("nested", zero.select("gap")),)}, field="gap")

    with pytest.raises(VerificationError, match="duplicate subject"):
        diagnose({"pair": (("a", tiny), ("a", zero, "holdout"))})
    for bad in ({"pair": ()}, {"pair": (("x", None, ""),)}, {"pair": (("", zero),)}):
        with pytest.raises(VerificationError):
            diagnose(bad)


def test_exclusion_per_use(data):
    """A single result may count in one group and carry a reason in another."""
    _, _, (tiny, zero, *_) = data
    uses = {
        "all": (("a", tiny), ("b", zero)),
        "holdout": (("a", tiny, "omitted"), ("b", zero)),
    }
    ref = diagnose(uses)
    assert portable.selections(ref, verify=True)[2] == uses
    result = portable.load(ref)
    assert isinstance(result, ontology.ReferenceResult)
    a, b = (portable.evidence(r) for _, r in result.fields)
    assert a.exact["denominator"] == 2 and b.exact["denominator"] == 1
    assert a.exact["ties"] == b.exact["ties"] == 1
    assert (
        a.exact["reversal_fraction"] == Fraction(1, 2)
        and b.exact["reversal_fraction"] == 0
    )
    for i, wrong in [(1, "1/2"), (1, "3"), (2, None), (3, "1/3"), (3, "1")]:
        forged = a.model_dump(mode="json")
        forged["calculation"][i][1] = wrong
        with pytest.raises(ValueError, match="inconsistent aggregate"):
            portable.MetricEvidence.model_validate(forged)
    reordered = a.model_dump(mode="json")
    reordered["calculation"].reverse()
    with pytest.raises(ValueError, match="different aggregate fields"):
        portable.MetricEvidence.model_validate(reordered)
