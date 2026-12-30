"""Verify occurrence binding and exact values across checked metric batches."""

from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from viper import compiler, diagnostics, metrics
from viper import ontology as o
from viper._local_scope import scoped_local_resolution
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
                    o.Result(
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


def _dispatch(root):
    descriptor = o.Data(format="input", content=b"same")
    definition = o.Definition(
        purpose="metric", implementation="a" * 64, inputs=("x",), outputs=("q",)
    )
    return diagnostics.issue_batch(
        root=root, metric=definition, arguments=[{"x": descriptor}] * 2, workers=2
    )


def _publish(root, owner, values, verify):
    return diagnostics.publish_batch(
        owner,
        root=root,
        values=values,
        checker="b" * 64,
        reason="checked",
        verify=verify,
    )


def test_atomic_batch(tmp_path: Path) -> None:
    """Durable starts survive rejected verification and a failed dependent report."""
    owner = _dispatch(tmp_path)
    with diagnostics.read_batch(root=tmp_path) as r:
        execution = r.read(owner, o.Execution)
        assert len(set(execution.starts)) == 2
        request = execution.assignment.digest
        assert r.lookup("execution", request) == owner
        assert r.lookup("result", request) is None
    values = ((("q", Fraction(1, 3)),),) * 2

    def verify(rows):
        if rows != values:
            raise ValueError("independent mismatch")
        return o.Data(format="scope", content=b"independent")

    with pytest.raises(ValueError, match="independent mismatch"):
        with _publish(tmp_path, owner, values[:1], verify):
            pytest.fail("entered publication despite rejection")

    with pytest.raises(VerificationError, match="diagnostics and views"):
        with _publish(tmp_path, owner, values, verify) as batch:
            first, second = batch.measurements
            assert first != second
            diagnostic = batch.diagnostic(
                implementation="c" * 64, fields=(("one", first), ("two", second))
            )
            batch.report(
                implementation="d" * 64, diagnostics={"all": diagnostic}, views={}
            )
    with diagnostics.read_batch(root=tmp_path) as r:
        assert r.lookup("execution", request) == owner
        assert r.lookup("result", request) is None
        assert r.lookup("result", request, 1) is None
        assert not r.checks(owner)
        with pytest.raises(o.PublicationError):
            r.resolve(diagnostic)

    with _publish(tmp_path, owner, values, verify) as batch:
        proof = batch.verification
        first, second = batch.measurements
        with pytest.raises(VerificationError, match="distinct"):
            batch.diagnostic(
                implementation="c" * 64, fields=(("a", first), ("b", first))
            )
        with pytest.raises(VerificationError, match="order"):
            batch.diagnostic(
                implementation="c" * 64,
                fields=(("a", first), ("b", second)),
                sources=(("x", second.select("q")), ("y", first.select("q"))),
            )

    with diagnostics.read_batch(root=tmp_path) as r:
        assert r.checks(owner) == (proof,)
        assert compiler.exact_batch(r, owner, proof) == values
        assert r.lookup("result", request) == first
        assert r.lookup("result", request, 1) == second
    with pytest.raises(VerificationError, match="already published"):
        with _publish(tmp_path, owner, values, verify):
            pytest.fail("duplicate verdict")


def test_batch_infers_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Resolve issue, publication and replay against the same enclosing workspace."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    nested = tmp_path / "nested"
    nested.mkdir()
    monkeypatch.chdir(nested)
    definition = o.Definition(
        purpose="metric", implementation="a" * 64, inputs=("x",), outputs=("q",)
    )
    owner = diagnostics.issue_batch(
        metric=definition,
        arguments=[{"x": o.Data(format="input", content=b"sample")}],
        workers=1,
    )
    values = ((("q", Fraction(1, 3)),),)
    with diagnostics.publish_batch(
        owner,
        values=values,
        checker="b" * 64,
        reason="checked",
        verify=lambda rows: o.Data(format="scope", content=b"ok"),
    ) as batch:
        proof = batch.verification
    with diagnostics.read_batch() as records:
        assert records.checks(owner) == (proof,)
    assert not (nested / ".viper").exists()
    with (
        scoped_local_resolution(tmp_path),
        pytest.raises(VerificationError, match="scoped workspace"),
    ):
        _dispatch(tmp_path / "other")
    assert not (tmp_path / "other").exists()
