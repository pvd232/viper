"""Differential and lifetime tests for generic packed operations."""

import ctypes
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from tests import _sharing_cases
from tests.test_portable_bank import _open
from tests.test_portable_gram import _bank
from viper import _packed_diagnostics as pd
from viper import _portable_radix as rd
from viper import _portable_resident as resident
from viper import _subprocess as subprocess
from viper.evidence import VerificationError

_setup = _sharing_cases.sharing_environment
LIB: ctypes.CDLL


@pytest.fixture(autouse=True, scope="module")
def _native_words(tmp_path_factory):
    """Build private scratch code for these tests, or exercise a sanitizer build."""
    global LIB
    if "PACKED_LIB" in os.environ:
        LIB = pd._load(os.environ["PACKED_LIB"])
        return
    source = Path(pd.__file__).with_name("_packed_words.c")
    target = tmp_path_factory.mktemp("packed") / "words.so"
    flag = "-dynamiclib" if sys.platform == "darwin" else "-shared"
    subprocess.run(
        [
            os.environ.get("CC", "cc"),
            "-std=c11",
            "-O3",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fPIC",
            flag,
            str(source),
            "-o",
            str(target),
        ],
        check=True,
    )
    LIB = pd._load(target)


def bank(nums, w):
    """Prepare an integer source with an arbitrary denominator."""
    raw = pd.words(nums, w) if w else tuple(nums)
    return SimpleNamespace(
        run=lambda: raw,
        denominator=35,
        decision=SimpleNamespace(selected=SimpleNamespace(mode="generic")),
    )


@pytest.mark.parametrize("w", [1, 2, 3, 4, 6, 9])
@pytest.mark.parametrize("seed", range(5))
def test_multiword(seed, w):
    """Compare native arithmetic to unrestricted signed Python integers."""
    rng = random.Random(w * 797 + seed)
    high = 1 << (64 * w - 1)
    nums = [0, 1, -1, -high, high - 1, -high, 0] + [
        rng.randrange(-high, high) for _ in range(28)
    ]
    k = seed + 1
    indices = np.array(
        [rng.choices(range(len(nums)), k=k) for _ in range(31)], np.int64
    )
    c = [[rng.randrange(-(1 << 63), 1 << 63) for _ in range(k)] for j in range(4)]
    c += [[0] * k, [-(1 << 63)] * k, [1] * k]
    d, run = pd.projection(LIB, bank(nums, w), indices, c, 19)
    expected = [
        [sum(a * nums[idx] for a, idx in zip(row, j, strict=True)) for row in c]
        for j in indices
    ]
    indices[:] = 0
    t = run()
    assert d == 35 * 19
    assert [[pd.signed(x) for x in r] for r in t] == expected
    assert np.array_equal(run(), t)
    for j in range(len(c)):
        groups([r[j] for r in expected], t, j, rng)
    groups(nums, pd.words(nums, w)[:, None, :], 0, rng)


def groups(values, tab, j, rng):
    """Check overlap, complements, duplicates, ties and extreme ranks."""
    n = len(values)
    sets = [[], list(range(n)), [0], [n - 1], list(range(1, n))]
    sets += [sorted(rng.sample(range(n), rng.randrange(n + 1))) for _ in range(10)]
    mask = np.array([[i in s for i in range(n)] for s in sets], bool)
    plan = pd.Grouping(mask)
    mask[:] = False
    sign, order, cnt, sums, var = pd.summarize(LIB, plan, tab, j)
    assert order.tolist() == sorted(range(n), key=values.__getitem__)
    assert sign.tolist() == [(x > 0) - (x < 0) for x in values]
    for i, ix in enumerate([range(n), *sets]):
        vs = [values[h] for h in ix]
        assert cnt[i].tolist() == [len(ix), sum(x < 0 for x in vs), vs.count(0)]
        assert pd.signed(sums[i]) == sum(vs)
        assert pd.signed(var[i]) == len(ix) * sum(x * x for x in vs) - sum(vs) ** 2


@pytest.mark.parametrize("w", [None, 4])
def test_escape(w):
    """Verify unbounded inputs and coefficients beyond signed machine range."""
    a = [-(2**237), 7, 2**209]
    coef = [(2**91, -7), (0, 0)]
    d, run = pd.projection(
        LIB, bank(a, w), np.array([[0, 2], [1, 1]], np.int64), coef, 11
    )
    t = run()
    assert d == 385
    assert pd.signed(t[0, 0]) == (a[0] << 91) - 7 * a[2]
    assert pd.signed(t[1, 0]) == (a[1] << 91) - 49


@pytest.mark.parametrize("g", [0, 2])
def test_empty(g):
    """Zero eligible rows give zero counts, leaving the mean undefined."""
    _, run = pd.projection(LIB, bank([], 1), np.empty((0, 1), np.int64), [[1]], 11)
    res = pd.summarize(LIB, pd.Grouping(np.zeros((g, 0), bool)), run(), 0)
    assert all(not v.any() for v in res)
    assert len(res[2]) == g + 1


def test_malformed():
    """Reject malformed plans before native pointer access."""
    b = bank([7], 1)
    with pytest.raises(ValueError):
        pd.projection(LIB, b, np.array([[0]]), [[True]], 1)
    with pytest.raises(ValueError):
        pd.projection(LIB, b, np.array([[0]]), [[1]], 0)
    with pytest.raises(IndexError):
        pd.projection(LIB, b, np.array([[-1]]), [[1]], 1)
    with pytest.raises(IndexError):
        pd.projection(LIB, b, np.array([[1]]), [[1]], 1)[1]()
    with pytest.raises(TypeError):
        pd.Grouping(np.array([[0]]))
    plan = pd.Grouping(np.ones((1, 1), bool))
    with pytest.raises(ValueError):
        pd.summarize(LIB, plan, np.zeros((1, 1, 1), float), 0)
    with pytest.raises(ValueError):
        pd.summarize(LIB, plan, np.zeros((1, 1, 1), np.uint64), 1)
    with pytest.raises(ValueError):
        plan.offsets[0] = 99
    object.__setattr__(plan, "offsets", plan.offsets.reshape(1, 2))
    with pytest.raises(ValueError):
        pd.summarize(LIB, plan, np.zeros((1, 1, 1), np.uint64), 0)


def test_group_size_before_native_dispatch():
    """Require the whole-table count, including for an empty list of groups."""
    plan = pd.Grouping(np.zeros((0, 2), bool))
    with pytest.raises(ValueError, match="invalid diagnostic selection"):
        pd.summarize(None, plan, np.zeros((1, 1, 1), np.uint64), 0)
    object.__setattr__(plan, "lengths", pd.frozen(np.zeros(0, np.int64)))
    with pytest.raises(ValueError, match="invalid grouping layout"):
        pd.summarize(None, plan, np.zeros((2, 1, 1), np.uint64), 0)


def test_projection_preserves_wide_order_and_scale():
    """Test repeated selections and a coefficient beyond the native signed width."""
    shared = SimpleNamespace(numerators=(2**94, -3), denominator=7)
    ix = np.array([[1, 0, 1]], np.int64)
    scale, table = pd.project_values(LIB, shared, ix, ((2**80, -1, -2),), 3)
    assert (scale, pd.signed(table[0, 0])) == (21, -3 * 2**80 - 2**94 + 6)


def token():
    """Make one session identity for a synthetic worker."""
    return pd.cs.Scope("owner", "workload", "authorization", "purpose", "execution")


def test_seal_lifetime(monkeypatch):
    """Limit execution to the active process, thread, context and scope."""
    events = []
    s = token()

    def prepare(scope):
        events.append(scope)

        def dispatch(q):
            events.append(q)
            return len(events)

        return dispatch

    with pd.resident(s, prepare) as f:
        assert f(s, "a") == 2
        with pytest.raises(VerificationError):
            f(replace(s), "a")
        with pd.resident(s, lambda _: str), pytest.raises(VerificationError):
            f(s, "a")
        with ThreadPoolExecutor(1) as pool, pytest.raises(VerificationError):
            pool.submit(copy_context().run, f, s, "b").result()
        with monkeypatch.context() as m:
            m.setattr(pd.os, "getpid", lambda: -1)
            with pytest.raises(VerificationError):
                f(s, "c")
        assert f(s, "b") == 3
        ctx = copy_context()
    assert events == [s, "a", "b"]
    with pytest.raises(VerificationError):
        ctx.run(f, s, "c")
    with pytest.raises(VerificationError):
        f(s, "a")


@pytest.mark.parametrize("attr", list(vars(token())))
def test_changed(attr):
    """Change one field in place after admission."""
    s = token()
    with pd.resident(s, lambda _: str) as f:
        object.__setattr__(s, attr, "changed")
        with pytest.raises(VerificationError):
            f(s, "a")


def test_postcheck_and_poison():
    """Reject a result if scope changes during evaluation."""
    s = token()
    with pd.resident(
        s, lambda _: lambda _: object.__setattr__(s, "owner", "changed")
    ) as f:
        with pytest.raises(VerificationError):
            f(s, "a")
        object.__setattr__(s, "owner", "owner")
        with pytest.raises(VerificationError):
            f(s, "a")


def test_copy_on_admission():
    """Retain original input bytes even if the source buffer changes."""
    arr = bytearray(b"initial")
    s = token()

    def admit(_):
        frozen = bytes(arr)
        return lambda q: frozen + q

    with pd.resident(s, admit) as f:
        arr[:] = b"swapped"
        assert f(s, b"A") == b"initialA"
        assert f(s, b"B") == b"initialB"


@pytest.mark.parametrize("native", [True, False])
def test_packed_compiler(native, monkeypatch):
    """A private packed projection keeps reversals, signs and the worker lifetime."""
    data = np.array([[0.125, 1.5], [-2, -2], [3, -4]], dtype="<f4")
    args = _open(_bank(data, [(0, 1), (1, 0), (1, 2), (2, 2)]))
    scope = args[0]
    if not native:
        monkeypatch.setattr(rd, "_LIB", None)
    refs = np.array([[1, 2, 3], [0, 0, 2]], np.int64)
    weights = ((1, -1, 2), (3, 0, -2))
    with resident.compiler(*args) as lower:
        plan = lower(scope, (args[1][0].fields,))
        run = plan.project(scope, LIB, refs, weights, 7)
        values = plan.values(scope)
        expected = [
            [
                sum(values[k] * c for k, c in zip(row, coef, strict=True)) / 7
                for coef in weights
            ]
            for row in refs
        ]
        refs.fill(99)
        for _ in range(2):
            den, tab = run(scope)
            assert [
                [Fraction(pd.signed(x), den) for x in row] for row in tab
            ] == expected
            if tab.flags.writeable:
                tab.fill(0)
        with pytest.raises(VerificationError):
            run(replace(scope))
        with pytest.raises(IndexError):
            plan.project(scope, LIB, refs, weights, 7)(scope)
    with pytest.raises(VerificationError):
        run(scope)


def test_signed_two_limbs():
    """Cover carries, cancellation, negative scales and signed leading-word ties."""
    rng = random.Random(1978)
    vs = [rng.randint(-(1 << 85), 1 << 85) for _ in range(101)]
    source = bank(vs, 2)
    source.decision.selected = SimpleNamespace(mode="direct", shift=0, bound=1 << 85)
    indices = np.array([[i, (i + 1) % len(vs)] for i in range(len(vs))], np.int64)
    factors = ((2**36, -(1 << 35)), (-1, 1), (7, 0), (0, 0))
    d, run = pd.projection(LIB, source, indices, factors, 1)
    out = run()
    assert d == 35 and out.shape == (len(vs), 4, 2)
    for row, (i, j) in zip(out, indices, strict=True):
        assert [pd.signed(x) for x in row] == [
            vs[i] * a + vs[j] * b for a, b in factors
        ]
    for values in [[1 << 75, -1 << 75, 1 << 68], [-2, -5, -2, 5, 0, 1, 1, 7]]:
        table = pd.words(values, 2).reshape(len(values), 1, 2)
        groups(values, table, 0, rng)
