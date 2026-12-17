"""Check scoped reuse, authenticating the complete request before any dispatch."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import replace
from fractions import Fraction
from shutil import copyfile

import numpy as np
import pytest

from tests import _sharing_cases
from tests._sharing_cases import CHECKER, pair, repeated
from tests.test_portable_gram import _bank
from viper import _portable_energy as energy
from viper import _portable_gram as gram
from viper import _portable_reuse as reuse
from viper import _portable_sharing as cs
from viper.evidence import VerificationError

_setup = _sharing_cases.sharing_environment


def test_once_per_binding(monkeypatch):
    """Count each projection and every arithmetic dispatch across two admissions."""
    r = pair()
    log = []
    verify, total = cs.verify_projection, gram.Gram.mean

    def read(*args):
        log.append("read")
        return verify(*args)

    def mean(g):
        log.append("compute")
        return total(g)

    monkeypatch.setattr(cs, "verify_projection", read)
    monkeypatch.setattr(gram.Gram, "mean", mean)
    for _ in range(2):
        with reuse.session(r, output="mean") as run:
            assert [run(r) for _ in range(3)] == [Fraction(9, 2)] * 3
    assert log == (["read"] * 2 + ["compute"] * 3) * 2


def test_foreign_request():
    """Another owner, batch, execution or equal replacement needs new admission."""
    r = repeated()
    replacements = [
        replace(r, scope=replace(r.scope, **{k: "different"})) for k in vars(r.scope)
    ]
    with reuse.session(r, output="scalar") as run:
        for other in [*replacements, replace(r, batches=("b",)), replace(r)]:
            with pytest.raises(VerificationError, match="foreign"):
                run(other)
        assert run(r) == 40


def test_lifetime(monkeypatch):
    """Restrict even copied execution contexts to the admitting worker lifetime."""
    r = repeated()
    with reuse.session(r, output="scalar") as outer:
        inherited = copy_context()
        with reuse.session(r, output="scalar") as inner:
            with pytest.raises(VerificationError, match="foreign"):
                outer(r)
            assert inner(r) == 40
        with (
            ThreadPoolExecutor(1) as pool,
            pytest.raises(VerificationError, match="foreign"),
        ):
            pool.submit(inherited.run, outer, r).result()
        with monkeypatch.context() as m:
            m.setattr(reuse.os, "getpid", lambda: -1)
            with pytest.raises(VerificationError, match="foreign"):
                outer(r)
        assert outer(r) == 40
    with pytest.raises(VerificationError, match="expired"):
        inherited.run(outer, r)


@pytest.mark.parametrize(
    "field",
    [
        "ordinal",
        "keys",
        "artifact",
        "projection",
        "axis",
        "name",
        "pin",
        "batches",
        "owner",
        "fields",
        "bindings",
        "layout",
    ],
)
def test_mutated_record(field):
    """Change one frozen field in place, then restore it after rejection."""
    r = repeated()
    c = r.calls[0]
    expr = c.fields[0].expression
    assert isinstance(expr, cs.ex.Dot) and isinstance(expr.left, cs.ex.VectorSub)
    changes = {
        "ordinal": (c, "ordinal", True),
        "keys": (c.bindings[0][1], "keys", (4, 12)),
        "artifact": (c, "artifact", c.artifact + b"!"),
        "projection": (c, "projection", b"{}"),
        "axis": (expr.left.left, "axis", ("y", "x")),
        "name": (c.fields[0], "name", "other"),
        "pin": (c.pin.pin, "attempt", True),
        "batches": (r, "batches", ("B",)),
        "owner": (r.scope, "owner", "foreign"),
        "fields": (c, "fields", ()),
        "bindings": (c, "bindings", c.bindings[::-1]),
        "layout": (c.fields[0], "extra", 1),
    }
    obj, name, value = changes[field]
    old = getattr(obj, name, None)
    with reuse.session(r, output="scalar") as run:
        try:
            object.__setattr__(obj, name, value)
            with pytest.raises(VerificationError, match="VR-USE"):
                run(r)
        finally:
            if field == "layout":
                object.__delattr__(obj, name)
            else:
                object.__setattr__(obj, name, old)
        with pytest.raises(VerificationError, match="expired"):
            run(r)


def test_checker_replacement(tmp_path):
    """Replacing the authenticated executable invalidates even a warm plan."""
    r = repeated()
    c = r.calls[0]
    f = tmp_path / "checker"
    copyfile(CHECKER, f)
    f.chmod(0o700)
    r = replace(r, calls=(replace(c, pin=replace(c.pin, checker=f)),))
    with reuse.session(r, output="scalar") as run:
        assert run(r) == 40
        f.rename(tmp_path / "old")
        f.write_bytes(b"changed")
        with pytest.raises(VerificationError, match="checker"):
            run(r)


def test_bad_last_projection():
    """Reject a bad later binding before exposing any reusable plan."""
    r = pair()
    bad = replace(r.calls[1], projection=b"{}")
    with (
        pytest.raises(VerificationError, match="VR-MAP"),
        reuse.session(replace(r, calls=(r.calls[0], bad)), output="mean"),
    ):
        pytest.fail("exposed a partial plan")


def test_changed_during_execution(monkeypatch):
    """A post-dispatch change must prevent the result from escaping."""
    r = repeated()
    prepare = reuse.scalar.prepare

    def intercept(owned):
        plan = prepare(owned)

        def changed():
            result = plan.evaluate()
            object.__setattr__(r, "batches", ("changed",))
            return result

        return replace(plan, evaluate=changed)

    monkeypatch.setattr(reuse.scalar, "prepare", intercept)
    with (
        reuse.session(r, output="scalar") as run,
        pytest.raises(VerificationError, match="changed"),
    ):
        run(r)


@pytest.mark.parametrize("uses", [1, 1000])
def test_live_numerical_work(uses, monkeypatch):
    """Recompute an exact rational from prepared native words on every use."""
    a = np.array([[1, 2], [-3, 4], [5, 0]], dtype="f4")
    r = _bank(a, [(0, 1), (1, 2), (0, 2)])
    calls = []
    original = energy.prepare32

    def capture(x, u):
        p = original(x, u)
        if p is None:
            return None

        def evaluate():
            calls.append(p.mode)
            return p.run()

        return replace(p, run=evaluate)

    monkeypatch.setattr(energy, "prepare32", capture)
    with reuse.session(r, output="mean", uses=uses) as run:
        assert [run(r) for _ in range(7)] == [Fraction(-5, 3)] * 7
    if energy._LIB is not None:
        assert calls == ["prefix" if uses == 1 else "packed"] * 7
