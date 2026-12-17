"""Independent oracle, eligibility, fallback, graph and native correspondence."""

import ctypes as ct
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from fractions import Fraction
from itertools import product
from math import isqrt
from typing import Any, cast

import numpy as np
import pytest

from tests import _sharing_cases
from tests.test_portable_gram import _bank
from tests.test_portable_planning import _contrast
from viper import _portable_gram as gram
from viper import _portable_radix as rd
from viper import _portable_sharing as cs
from viper.evidence import VerificationError

_setup = _sharing_cases.sharing_environment
_native = pytest.mark.skipif(
    rd._LIB is None, reason="optional native radix kernel is absent"
)
_ROWS = (((0,), None), ((1,), (0,)), ((2, 3, 2), (0, 1)), ((1, 2), (3,)), ((0,), (0,)))
_PAIRS = np.array(
    list(product(range(len(_ROWS)), repeat=2)) + [(2, 0), (0, 1), (2, 0)], np.int64
)


def _oracle(x, rows, pairs):
    """Compute the declared rational means without lowered integers or floats."""

    def mean(g, j):
        return (
            sum((Fraction(float(x[i, j])) for i in g), Fraction()) / len(g)
            if g
            else Fraction()
        )

    v = [[mean(a, j) - mean(b, j) for j in range(x.shape[1])] for a, b in rows]
    return tuple(
        sum((a * b for a, b in zip(v[i], v[j], strict=True)), Fraction())
        for i, j in pairs
    )


def _input(n):
    return (
        np.random.default_rng(1023 + n).uniform(-0.49, 0.49, (4, n)).astype(np.float32)
    )


@pytest.mark.parametrize(
    "n", [0, 1, 2, 7, 8, 9, 15, 16, 17, 31, 32, 33, 127, 257, 2001]
)
def test_reference(n, monkeypatch):
    """Arbitrary-precision fallback survives non-contiguous inputs and mutation."""
    x = _input(n)[:, ::-1]
    pairs = _PAIRS.copy()
    expected = _oracle(x, _ROWS, pairs)
    monkeypatch.setattr(rd, "_LIB", None)
    batch = rd.prepare32(x, _ROWS, pairs)
    x.fill(0)
    pairs.fill(0)
    assert batch.decision.selected.mode == "python"
    assert tuple(batch.values()) == expected


@_native
@pytest.mark.parametrize("n", [1, 2, 7, 8, 9, 15, 16, 17, 63, 96, 257, 2000, 2049])
def test_every_candidate(n, monkeypatch):
    """Force prices only after eligibility and replay every candidate independently."""
    x = _input(n)
    if n > 1:
        x[0, 0] = np.nextafter(np.float32(2**-39), np.float32(1))
    oracle = _oracle(x, _ROWS, _PAIRS)
    auto = rd.prepare32(x, _ROWS, _PAIRS, uses=75)
    choices = auto.decision.options
    assert tuple(auto.values()) == oracle
    for option in choices:
        with monkeypatch.context() as change:
            change.setattr(
                rd,
                "_price",
                lambda candidate, *_, target=option: int(candidate != target),
            )
            batch = rd.prepare32(x, _ROWS, _PAIRS, lanes=1)
            assert batch.decision.options == choices
            assert batch.decision.selected == option
            assert tuple(batch.values()) == oracle


@_native
def test_matrix_and_tie(monkeypatch):
    """The matrix route restores negative, reversed and repeated exact outputs."""
    x = _input(57)
    monkeypatch.setattr(
        rd, "_price", lambda candidate, *_: int(candidate.mode != "matrix")
    )
    batch = rd.prepare32(x, _ROWS, _PAIRS)
    assert batch.decision.selected.mode == "matrix"
    assert tuple(batch.values()) == _oracle(x, _ROWS, _PAIRS)
    monkeypatch.setattr(rd, "_price", lambda *_: 1)
    tie = rd.prepare32(x, _ROWS, _PAIRS)
    assert tie.decision.winner == 0
    assert tie.decision.options == batch.decision.options


@_native
def test_width_and_reuse():
    """A single precision outlier and a full-width bank require different plans."""
    x = _input(2000)
    rows = (((0,), (1,)), ((2,), (3,)), ((1, 2, 3), (2, 0)))
    # Sparse requests isolate the comparison of the pairwise dot kernels.
    rows += tuple(
        ((i,), (j,)) for i, j in [(0, 2), (0, 3), (1, 2), (1, 3), (2, 1), (3, 1)]
    )
    pairs = np.array(
        [(i, (i + 1) % 9) for i in range(9)] + [(i, (i + 3) % 9) for i in range(9)],
        np.int64,
    )
    x[0, 0] = np.nextafter(np.float32(2**-39), np.float32(1))
    x[1, 1] = np.float32(0.51)
    for dense in [False, True]:
        if dense:
            x[0, :] = x[0, 0]
        first = rd.prepare32(x, rows, pairs)
        hot = rd.prepare32(x, rows, pairs, uses=128)
        assert first.decision.options == hot.decision.options
        assert first.decision.selected.mode == ("wide" if dense else "direct")
        assert hot.decision.selected.mode == ("toom" if dense else "two")
        assert first.decision.selected.bulk == (2000 if dense else 1999)
        assert tuple(first.values()) == tuple(hot.values()) == _oracle(x, rows, pairs)


@_native
def test_native_independence():
    """Read-only aliases can have writable parents. Results are private per run."""
    x = _input(65)
    expected = _oracle(x, _ROWS, _PAIRS)
    view = x.view()
    view.flags.writeable = False
    pairs = _PAIRS.copy()
    batch = rd.prepare32(view, _ROWS, pairs)
    x.fill(0)
    pairs.fill(0)
    got = batch.run()
    assert isinstance(got, np.ndarray)
    got.fill(0)
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert (
            list(pool.map(lambda _: tuple(batch.values()), range(6))) == [expected] * 6
        )


def test_extremes_and_budget():
    """Retain every bit when the fixed-width proof or scratch budget fails."""
    tiny = np.nextafter(np.float32(0), np.float32(1))
    x = np.array(
        [[tiny, -tiny], [np.finfo(np.float32).max, -0.0], [1, 0], [-1, 2]], np.float32
    )
    plain = rd.prepare32(x, _ROWS, _PAIRS)
    assert plain.decision.selected.mode == "python"
    assert tuple(plain.values()) == _oracle(x, _ROWS, _PAIRS)
    assert (
        rd.prepare32(_input(4), _ROWS, _PAIRS, workspace=0).decision.selected.mode
        == "python"
    )
    assert tuple(rd.prepare32(x, _ROWS, np.empty((0, 2), np.int64)).values()) == ()


@pytest.mark.parametrize("bad", [np.inf, -np.inf, np.nan])
def test_invalid_words(bad):
    """Reject non-finite words before selecting a native or Python candidate."""
    x = _input(4)
    x[-1, -1] = bad
    for budget in [0, 2**20]:
        with pytest.raises(VerificationError):
            rd.prepare32(x, _ROWS, _PAIRS, workspace=budget)


def test_inputs():
    """Exclude unsafe indices, wrong dtypes, empty means and boolean counts."""
    a = _input(1)
    for kw in [
        dict(uses=True),
        dict(uses=-1),
        dict(lanes=0),
        dict(lanes=33),
        dict(workspace=-1),
    ]:
        with pytest.raises(ValueError):
            rd.prepare32(a, _ROWS, _PAIRS, **kw)
    for groups in [(((), None),), (((0,), ()),), (((4,), None),), (((-1,), None),)]:
        with pytest.raises(ValueError):
            rd.prepare32(a, groups, _PAIRS)
    for i in [-1, 5]:
        with pytest.raises(IndexError):
            rd.prepare32(a, _ROWS, np.array([[i, 0]], np.int64))
    with pytest.raises(TypeError):
        rd.prepare32(cast(Any, a.astype(np.float64)), _ROWS, _PAIRS)
    with pytest.raises(TypeError):
        rd.prepare32(a, _ROWS, cast(Any, _PAIRS.astype(np.float64)))


def test_graph():
    """Graph lowering retains identity, coefficients, guard inputs and order."""
    for request in (
        _contrast(),
        _contrast(5),
        _bank(_input(3), [(0, 1), (1, 0), (0, 1), (2, 2)]),
    ):
        program = gram.prepare_ordered(request)
        assert program is not None
        assert program.evaluate() == cs.evaluate(request, cs.discover(request))
    assert gram.prepare_ordered(_contrast(7)) is None
    request = _contrast()
    bad = replace(request, calls=(replace(request.calls[0], projection=b"{}"),))
    with pytest.raises(VerificationError):
        gram.prepare_ordered(bad)


@_native
@pytest.mark.parametrize("s", [1, 2, 7, 8, 9, 15, 16, 17, 31, 32, 33, 48, 56])
def test_sparse_signed_storage(s, monkeypatch):
    """Exercise every low-plane width with overlap, signed extremes and odd tails."""
    n = 129
    # floor(log2(sqrt((2^127-1)/129))) = 59. The signed peak is 2^k.
    k = 59 + s
    unit = np.nextafter(np.float32(2.0 ** (23 - k)), np.float32(1))
    a = np.zeros((4, n), np.float32)
    a[0] = np.where(np.arange(n) % 2, -0.5, 0.5)
    a[1, ::7] = unit
    a[1, -1] = -unit
    a[2] = -0.125
    a[3, ::11] = -unit
    a[3, -1] = unit
    rows = (((0,), (1,)), ((2,), (3,)), ((0,), None), ((1,), (1,)), ((3,), (0,)))
    ij = _PAIRS.copy()
    truth = _oracle(a, rows, ij)
    monkeypatch.setattr(rd, "_price", lambda option, *_: int(option.mode != "sparse"))
    b = rd.prepare32(a, rows, ij, lanes=3)
    layout = b.decision.selected
    assert (layout.mode, layout.shift) == ("sparse", s)
    assert layout.nnz == 20 + 13 + 13
    counts = np.array([20, 13, 0, 0, 13])
    assert layout.visits == int(counts[ij].sum())
    assert b.denominator == 1 << (2 * k)
    a.fill(0)
    ij.fill(0)
    assert tuple(b.values()) == truth
    assert tuple(b.values(Fraction(-3, 7))) == tuple(-3 * v / 7 for v in truth)


@_native
def test_sparse_skew_and_budget():
    """Equal storage, different requested supports, including ordered self pairs."""
    n = 257
    x = np.full((3, n), 0.5, np.float32)
    x[2] = np.nextafter(np.float32(2.0**-44), np.float32(1))
    x[1, 0] = -x[2, 0]
    rows = tuple(((i,), None) for i in range(3))
    light = np.array([(0, 1), (1, 0), (1, 0), (1, 1)], np.int64)
    heavy = np.array([(2, 2), (1, 2), (2, 2), (2, 2)], np.int64)
    a = rd.prepare32(x, rows, light, uses=64)
    b = rd.prepare32(x, rows, heavy, uses=64)
    sa, sb = (next(z for z in p.decision.options if z.mode == "sparse") for p in (a, b))
    assert sa.nnz == sb.nnz == n + 1
    assert (sa.visits, sb.visits) == (5, 7 * n + 1)
    assert a.decision.selected == sa and b.decision.selected != sb
    assert tuple(a.values()) == _oracle(x, rows, light)
    assert tuple(b.values()) == _oracle(x, rows, heavy)
    budget = 16 * len(rows) * n + 8 * len(light) * 3 + sa.workspace
    edge = rd.prepare32(x, rows, light, uses=64, workspace=budget)
    assert edge.decision.selected == sa
    tiny = rd.prepare32(x, rows, light, uses=64, workspace=budget - 1)
    assert all(z.mode != "sparse" for z in tiny.decision.options)
    assert tuple(tiny.values()) == tuple(a.values())


@_native
def test_sparse_unequal_means_shared_lifetime(monkeypatch):
    """Reuse exact means with repeated members and overlapping residuals."""
    x = _input(131)
    x[0, ::7] = np.nextafter(np.float32(2.0**-52), np.float32(1))
    x[1, ::11] = -x[0, 0]
    truth = _oracle(x, _ROWS, _PAIRS)
    monkeypatch.setattr(rd, "_price", lambda option, *_: int(option.mode != "sparse"))
    p = rd.prepare32(x, _ROWS, _PAIRS, lanes=3)
    assert p.decision.selected.mode == "sparse"
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert all(v == truth for v in pool.map(lambda _: tuple(p.values()), range(12)))


@_native
def test_sparse_reject_bad_survey(monkeypatch):
    """A faulty count cannot overrun the next row or leave an unreadable list."""
    x = _input(65)
    x[0, ::4] = np.nextafter(np.float32(2.0**-48), np.float32(1))
    lib = rd._LIB
    assert lib is not None
    real = lib.survey
    monkeypatch.setattr(rd, "_price", lambda option, *_: int(option.mode != "sparse"))

    for delta in [-1, 1]:

        def mismatch(meta, take, bank, counts, change=delta):
            real(meta, take, bank, counts)
            buf = ct.cast(counts, ct.POINTER(ct.c_int64))
            assert buf[0] > 0
            buf[0] += change

        monkeypatch.setattr(lib, "survey", mismatch)
        with pytest.raises(RuntimeError, match="inconsistent residual support"):
            rd.prepare32(x, _ROWS, _PAIRS)


def test_sparse_capacity_boundaries():
    """Capacity follows the minimal ceiling guard and both cross terms."""
    for n in (1, 7, 129, 2000):
        cap = min(rd._I64, isqrt(rd._I128 // n))
        for s in (1, 8, 9, 16, 32):
            assert rd._sparse_shift(n, 1, cap << s, 2**25, ()) == s
            assert rd._sparse_shift(n, 1, (cap << s) + 1, 2**25, ()) == s + 1
    assert rd._sparse_shift(8192, 1, 1 << 115, 2**25, ()) == 0
    assert rd._sparse_shift(129, 1, 1 << 116, 2**25, ()) == 0
    assert rd._sparse_shift(129, 1, 1 << 68, 1, ()) == 0


def test_plane_counts_follow_the_product():
    """Three digits require six symmetric pairs or five interpolation points."""
    for d in (1, 2, 3, 4):
        pairs = [(i, j) for i in range(d) for j in range(i, d)]
        assert rd.Layout("matrix", digits=d).planes == len(pairs)
    for mode, d in (("direct", 1), ("wide", 2), ("two", 2), ("toom", 3)):
        powers = {i + j for i in range(d) for j in range(d)}
        assert rd.Layout(mode, digits=d).planes == len(powers)
