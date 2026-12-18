"""Check exact field changes, isolation and source reuse inside a resident worker."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import replace
from random import Random

import numpy as np
import pytest

from tests import _compiler as p
from tests import _sharing_cases
from tests._sharing_cases import AX, pair, repeated
from tests.test_portable_bank import _open
from tests.test_portable_gram import _bank
from viper import _portable_bank as auth
from viper import _portable_gram as gram
from viper import _portable_resident as resident
from viper import _portable_sharing as cs
from viper._portable_plan import Formula
from viper._portable_prepared import source_rows
from viper.evidence import VerificationError

_setup = _sharing_cases.sharing_environment


def _fields(calls):
    return tuple(c.fields for c in calls)


def test_change_fields(monkeypatch):
    """Count source checks and require new products even for repeated requests."""
    x = np.arange(20, dtype="<f4").reshape(5, 4)
    r = _bank(x, [(0, 1), (2, 3), (4, 0)])
    args = _open(r)
    history = []
    verify, bind = auth.verify, gram.prepare_dots

    def opened(*args):
        history.append("open")
        return verify(*args)

    def prepare(rows):
        history.append("prepare")
        calc = bind(rows)

        def execute(edges):
            history.append(edges)
            return calc(edges)

        return execute

    monkeypatch.setattr(auth, "verify", opened)
    monkeypatch.setattr(gram, "prepare_dots", prepare)
    axis = tuple(f"x{i}" for i in range(4))
    a, b = p.input("r4", axis), p.input("r1", axis)
    ask = (
        (
            Formula(name="rev", expression=p.dot(a, b)),
            Formula(name="self", expression=p.dot(b, b)),
            Formula(name="again", expression=p.dot(a, b)),
        ),
    )
    with resident.session(*args) as run:
        for _ in range(2):
            got = run(r.scope, ask)
            assert tuple(a.name for a, _ in got) == ("rev", "self", "again")
            assert tuple(v for _, v in got) == (
                int(x[4] @ x[1]),
                int(x[1] @ x[1]),
                int(x[4] @ x[1]),
            )
    assert history == ["open", "prepare", ((4, 1), (1, 1)), ((4, 1), (1, 1))]


def test_composite():
    """Rebind a mean in new nested formulas and compare the exact reference."""
    scope, calls, batches, packets = _open(repeated())
    c = calls[0]
    a, b = p.mean("g", AX, (0, 1)), p.input("u", AX)
    d = p.vsub(a, b)
    base = p.dot(d, d)
    value = p.scale(
        p.Rational(numerator=-7, denominator=3),
        p.add(base, p.sub(p.dot(a, b), p.dot(b, b))),
    )
    changed = (Formula(name="new", expression=value),)
    with resident.session(scope, calls, batches, packets) as run:
        assert run(scope, _fields(calls))[0][1] == 40
        expected = cs.evaluate_bank(
            scope, (replace(c, fields=changed),), batches, packets
        )
        assert run(scope, (changed,)) == expected and expected[0][1] == -98
        bad = p.scale(
            p.Rational(numerator=0, denominator=1), p.dot(p.input("foreign", AX), b)
        )
        with pytest.raises(VerificationError, match="VR-MAP"):
            run(scope, ((Formula(name="hidden", expression=bad),),))


@pytest.mark.parametrize(
    "case",
    ["missing", "duplicate", "axis", "role", "op", "layout", "positions", "order"],
)
def test_fail_before_dispatch(case, monkeypatch):
    """A bad second batch must prevent even the first multiplication."""
    r = pair()
    s, cs0, bs, packets = _open(r)
    reference = cs.evaluate_bank(s, cs0, bs, packets)
    called = []
    prepare = gram.prepare_dots

    def watch(rows):
        f = prepare(rows)

        def compute(pairs):
            called.append(pairs)
            return f(pairs)

        return compute

    monkeypatch.setattr(gram, "prepare_dots", watch)
    with resident.session(s, cs0, bs, packets) as run:
        fields = _fields(cs0)
        assert run(s, fields) == reference
        called.clear()
        first, second = fields
        f = second[0].model_copy(deep=True)
        x = f.expression
        assert isinstance(x, cs.ex.Dot)
        bad = (first, (f,))
        if case == "missing":
            bad = (first, ())
        elif case == "duplicate":
            bad = (first, (f, f))
        elif case == "axis":
            object.__setattr__(x.left, "axis", AX[::-1])
        elif case == "role":
            object.__setattr__(x.right, "role", "u")
        elif case == "op":
            object.__setattr__(x, "op", "sub")
        elif case == "layout":
            object.__setattr__(x.right, "extra", 3)
        elif case == "positions":
            object.__setattr__(x.left, "expected_positions", (False, 1))
        else:
            bad = fields[::-1]
        with pytest.raises(VerificationError):
            run(s, bad)
        assert called == []


def test_worker_lifetime(monkeypatch):
    """Disallow another execution, inherited contexts, other threads and stale calls."""
    r = repeated()
    args = _open(r)
    fields = _fields(args[1])
    with resident.session(*args) as run:
        saved = copy_context()
        with pytest.raises(VerificationError):
            run(replace(r.scope), fields)
        with ThreadPoolExecutor(1) as pool, pytest.raises(VerificationError):
            pool.submit(saved.run, run, r.scope, fields).result()
        with monkeypatch.context() as m:
            m.setattr(resident.os, "getpid", lambda: -1)
            with pytest.raises(VerificationError):
                run(r.scope, fields)
        with resident.session(*args) as inner:
            with pytest.raises(VerificationError):
                run(r.scope, fields)
            assert inner(r.scope, fields)[0][1] == 40
        original = r.scope.owner
        try:
            object.__setattr__(r.scope, "owner", "foreign")
            with pytest.raises(VerificationError):
                run(r.scope, fields)
        finally:
            object.__setattr__(r.scope, "owner", original)
    with pytest.raises(VerificationError):
        saved.run(run, r.scope, fields)


def test_scope_at_delivery(monkeypatch):
    """Changing authorization during arithmetic cannot release an answer."""
    r = pair()
    s = replace(r.scope)
    args = _open(replace(r, scope=s))
    make = gram.prepare_dots

    def changed(rows):
        execute = make(rows)

        def compute(pairs):
            object.__setattr__(s, "execution", "other")
            return execute(pairs)

        return compute

    monkeypatch.setattr(gram, "prepare_dots", changed)
    with (
        resident.session(*args) as run,
        pytest.raises(VerificationError, match="foreign"),
    ):
        run(s, _fields(args[1]))


def test_source_rejection():
    """Check proof integrity before opening a resident context."""
    scope, calls, batches, packets = _open(pair())
    with (
        pytest.raises(VerificationError, match="VR-MAP"),
        resident.session(scope, calls, batches, (packets[0], packets[1][:-1])),
    ):
        pytest.fail("invalid source admitted")


@pytest.mark.parametrize("case", ["zero", "edge", "fallback", "subnormal", "random"])
def test_integer_units(case):
    """Compare zero, exponent boundaries and wide values to the exact decoder."""
    x = np.array([[0.0, -0.0], [-0.0, 0.0]], dtype="<f4")
    if case == "edge":
        x[:] = [[1, 2**38], [-3, 0]]
    elif case == "fallback":
        x[:] = [[1, 2**39], [2**-149, -(2**127)]]
    elif case == "subnormal":
        x[:] = [[2**-149, -3 * 2**-149], [2**-126, 0]]
    elif case == "random":
        x = np.random.default_rng(1345).standard_normal((2, 2000)).astype("<f4")
    args = _open(_bank(x, [(1, 0), (0, 0), (1, 1)]))
    g = cs.discover_bank(*args)
    assert resident._rows(g) == source_rows(g)
    ready = gram.prepare_bank(*args)
    assert ready is not None
    with resident.session(*args) as run:
        assert run(args[0], _fields(args[1])) == ready.evaluate()


def test_random_subsets():
    """Price and gather sparse, repeated and full requests at different widths."""
    rng = Random(1567)
    for width in [0, 1, 7, 129]:
        for bits in [6, 38, 55, 63, 145]:
            rows = tuple(
                tuple(rng.randrange(-(1 << bits), 1 << bits) for _ in range(width))
                for _ in range(8)
            )
            kernel = gram.prepare_dots(rows)
            for count in [0, 1, 6, 8]:
                pairs = tuple(
                    (j, i) for i in range(count) for j in range(count) if j <= i
                )
                assert tuple(kernel(pairs)) == tuple(
                    sum(x * y for x, y in zip(rows[i], rows[j], strict=True))
                    for i, j in pairs
                )


def test_leaf_replacement():
    """Changing an admitted leaf invalidates the short validation path."""
    a, b = p.input("x", AX), p.input("y", AX)
    f = Formula(name="d", expression=p.dot(a, b))
    known = {}
    cs.validate_formula(f, known)
    cs.validate_formula(f, known)
    object.__setattr__(a, "axis", (1, 2))
    with pytest.raises(VerificationError):
        cs.validate_formula(f, known)


def test_composite_parameters_expire(monkeypatch):
    """A resident pass shares immutable parameters while each rebind starts fresh."""
    scope, calls, batches, packets = _open(repeated())
    a, b = p.mean("g", AX, (0, 1)), p.input("u", AX)
    dot = p.dot(a, b)
    expr = p.sub(dot, dot)
    fields = ((Formula(name="a", expression=expr), Formula(name="b", expression=expr)),)
    prior = cs.validate_formula
    tables = []

    def check(formula, known=None):
        assert known is not None
        tables.append(known)
        return prior(formula, known)

    with resident.session(scope, calls, batches, packets) as run:
        monkeypatch.setattr(cs, "validate_formula", check)
        for _ in range(2):
            assert [v for _, v in run(scope, fields)] == [0, 0]
        assert tables[0] is tables[1] and tables[2] is tables[3]
        assert tables[0] is not tables[2]
        assert set(tables[0]) == {id(a), id(b)}
        object.__setattr__(a, "expected_positions", (0, False))
        with pytest.raises(VerificationError, match="VR-USE"):
            run(scope, fields)
