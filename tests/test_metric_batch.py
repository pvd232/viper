"""Verify occurrence binding and exact values across checked metric batches."""

from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from viper import compiler, metrics
from viper import ontology as o
from viper.evidence import VerificationError
from viper.storage import ArtifactStore


def _mean_formula(left, right):
    a, b = left.mean(axis=0), right.mean(axis=0)
    value = a @ b
    return {"first": value, "second": (value * value + 3) / 5}


def _unsupported(left, right):
    a, b = left.mean(axis=0), right.mean(axis=0)
    value = a @ b
    return {"first": value / value}


def test_group_expression() -> None:
    """Lower an independent expression and preserve its exact non-binary ratios."""
    m = np.array([[1, 3], [2, 4], [1, 0]], dtype="<f4")
    groups = [((0, 1), (2,)), ((2,), (0, 1)), ((0,), (1, 2))]
    names, d, rows = compiler.evaluate_groups(
        _mean_formula, m, axis=("a", "b"), roles=("left", "right"), selections=groups
    )
    assert names == ("first", "second")
    assert [[Fraction(v, d) for v in row] for row in rows] == [
        [Fraction(3, 2), Fraction(21, 20)],
        [Fraction(3, 2), Fraction(21, 20)],
        [Fraction(15, 2), Fraction(237, 20)],
    ]
    with pytest.raises(VerificationError, match="divisor"):
        compiler.evaluate_groups(
            _unsupported, m, axis=("a", "b"), roles=("left", "right"), selections=groups
        )


def _start(r, scope, calls):
    request = r.issue(o.Assignment(scope=scope, calls=calls))
    return r.start(o.Execution(assignment=request, starts=(scope,)))


def test_exact_occurrences(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check two positions with identical words on opposite sides of a field block."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").touch()
    with o.Records.transaction(ArtifactStore(tmp_path).registry, write=True) as r:
        metric = r.publish(
            o.Definition(
                purpose="metric", implementation="a" * 64, inputs=(), outputs=("q",)
            )
        )
        calls = (o.Application(definition=metric, arguments=()),) * 65
        execution = _start(r, "measurement", calls)
        rows = tuple(
            (
                r.complete(
                    o.MetricResult(
                        producer=execution.select(i),
                        fields=(("q", 0x3FF0000000000000),),
                    )
                ),
                (("q", Fraction(1) + Fraction(i, 2**65)),),
            )
            for i in range(65)
        )
        with pytest.raises(o.PublicationError):
            compiler.batch_evidence(r, execution, reversed(rows))
        with pytest.raises(ValueError):
            compiler.batch_evidence(r, execution, rows[:64])
        with pytest.raises(VerificationError):
            compiler.batch_evidence(
                r, execution, ((ref, (("q", Fraction(2)),)) for ref, _ in rows)
            )
        evidence = compiler.batch_evidence(r, execution, rows)
        scope = r.publish(o.Data(format="scope", content=b"test"))
        check = r.publish(
            o.Definition(
                purpose="verification",
                implementation="b" * 64,
                inputs=("subject", "scope", "evidence"),
                outputs=("verdict",),
            )
        )
        call = o.Application(
            definition=check,
            arguments=(
                ("subject", execution),
                ("scope", scope),
                ("evidence", evidence),
            ),
        )
        verifier = _start(r, "verification", (call,))
        proof = r.complete(
            o.VerificationResult(
                producer=verifier.select(0),
                fields=o.Verdict(decision="passed", reason="checked"),
            )
        )
        with pytest.raises(VerificationError):
            compiler.exact_batch(r, execution, proof)
        r.link_check(execution, proof)
        assert compiler.exact_batch(r, execution, proof) == tuple(q for _, q in rows)
        other = _start(r, "repeat", calls)
        with pytest.raises(VerificationError):
            compiler.exact_batch(r, other, proof)
    for ref, ((field, value),) in (rows[0], rows[-1]):
        assert metrics.load(ref).exact(field) == value
