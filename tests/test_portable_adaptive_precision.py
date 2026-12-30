"""Compare optimized plans against exact arithmetic at every dispatch boundary."""

import ctypes as ct
import gc
import math
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from types import SimpleNamespace

import numpy as np
import pytest

from viper import _portable_columns as c
from viper import _portable_tree as t
from viper._portable_types import Rational

_NATIVE = c.radix._LIB is not None and c.radix._LIB.adaptive_ready()
_WIDTHS = [(np.float32, "binary32"), (np.float64, "binary64")]


def _binary(op, left, right):
    return t.Binary(op=op, left=left, right=right)


def _product(a, fmt):
    axis = tuple(map(str, range(a.shape[1])))
    leaf = t.VectorInput(binding="factors", axis=axis)
    expr = t.Reduce(op="product", source=t.Coordinates(vector=leaf))
    return c.prepare(expr, {"factors": c.Column(a, axis=axis)}, fmt)


def _shift(a, fmt, p, q):
    literal = t.Constant(value=Rational(numerator=p, denominator=q))
    expr = _binary("add", literal, t.ScalarInput(binding="temperature"))
    return c.prepare(expr, {"temperature": c.Column(a)}, fmt)


def _fraction(x):
    return Fraction(float(x))


def _expect(values, kind):
    if kind is np.float64:
        return np.array([float(v) for v in values], kind)
    return np.array([c._round32(v.numerator, v.denominator) for v in values], kind)


@pytest.mark.parametrize("kind,fmt", _WIDTHS)
@pytest.mark.parametrize("width", range(1, 17))
def test_product(kind, fmt, width):
    """Check every limb width, the unpaired tail, maximal words and signs."""
    a = np.random.default_rng(849 + width).uniform(-1, 1, (33, width)).astype(kind)
    a[0, :] = np.nextafter(kind(1), kind(0))
    a[1, 0] = kind(-0.0)
    a[2, :] = np.finfo(kind).tiny
    a[3, :] = 1
    a[3, 0] = np.finfo(kind).max
    a[4, 0] = np.nextafter(kind(0), kind(1))
    expected = tuple(math.prod(map(_fraction, row)) for row in a)
    exact = _product(a, "exact")
    rounded = _product(a, fmt)
    if _NATIVE:
        assert rounded.route == "adaptive-product-" + fmt
        assert exact.route == "limb-product"
    a.fill(1)
    got = exact.run()
    assert isinstance(got, c.Exact) and got.fractions() == expected
    out = rounded.run()
    assert isinstance(out, np.ndarray)
    assert out.tobytes() == _expect(expected, kind).tobytes()


@pytest.mark.parametrize("kind,fmt", _WIDTHS)
@pytest.mark.skipif(not _NATIVE, reason="adaptive native kernel unavailable")
def test_all_ties(kind, fmt, monkeypatch):
    """Every midpoint must use the fixed-width exact fallback."""
    seen = []
    assert c.radix._LIB is not None
    native = c.radix._LIB.adaptive_products

    def observe(*args):
        count = native(*args)
        seen.append(count)
        return count

    monkeypatch.setattr(c.radix._LIB, "adaptive_products", observe)
    a = np.ones((512, 8), kind)
    a[:, 0] += np.arange(1, 1024, 2, dtype=kind) * np.finfo(kind).eps
    a[:, 1] = kind(1.5)
    a[::3, 2] = -1
    expected = _expect([math.prod(map(_fraction, row)) for row in a], kind)
    out = _product(a, fmt).run()
    assert isinstance(out, np.ndarray) and out.tobytes() == expected.tobytes()
    assert seen == [len(a)]


@pytest.mark.parametrize("p,q", [(65537, 1), (1, 65537)])
def test_binary32_lattice_width(monkeypatch, p, q):
    """Large integer operands must not promote a binary32 result to binary64."""
    monkeypatch.setattr(c.radix, "_LIB", None)
    a = np.array([1, 2, 3], dtype=np.float32)
    plan = _shift(a, "binary32", p, q)
    assert plan.route == "lattice32"
    result = plan.run()
    assert isinstance(result, np.ndarray) and result.dtype == np.float32
    expected = _expect([_fraction(x) + Fraction(p, q) for x in a], np.float32)
    assert result.tobytes() == expected.tobytes()


@pytest.mark.parametrize("kind,fmt", _WIDTHS)
@pytest.mark.parametrize("p,q", [(1, 3), (-2, 5), (13, 37), (1, 257), (1, 8)])
def test_shift_domains(kind, fmt, p, q):
    """Admit a separated grid, retry near cancellation, preserve the snapshot."""
    a = np.linspace(0.75, 4, 1025, dtype=kind)
    plan = _shift(a, fmt, p, q)
    if _NATIVE:
        assert plan.route.startswith("separated-shift-") == (q != 8)
    expected = _expect([_fraction(v) + Fraction(p, q) for v in a], kind)
    a[0] = kind(-p / q)
    other = _shift(a, fmt, p, q)
    assert not other.route.startswith("separated-shift-")
    checked = other.run()
    assert isinstance(checked, np.ndarray)
    assert (
        checked.tobytes()
        == _expect([_fraction(v) + Fraction(p, q) for v in a], kind).tobytes()
    )
    del a
    gc.collect()
    with ThreadPoolExecutor(2) as pool:
        copies = list(pool.map(lambda _: plan.run(), range(4)))
    assert all(
        isinstance(z, np.ndarray) and z.tobytes() == expected.tobytes() for z in copies
    )
    assert len({id(z) for z in copies}) == 4


@pytest.mark.parametrize("kind,fmt", _WIDTHS)
def test_five_independent_leaves(kind, fmt):
    """A ratio can bind five unrelated inputs. Always check its original divisor."""
    raw = np.random.default_rng(228).uniform(-4, 4, (5, 4097)).astype(kind)
    raw[:, 0] = [0.5, 0.5, -0.25, 1, 1]
    raw[4, 1:10] = np.nextafter(-raw[3, 1:10], kind(0))
    leaves = [t.ScalarInput(binding=name) for name in "uvwrs"]
    x, y, z, d, e = leaves
    node = _binary("div", _binary("add", z, _binary("mul", x, y)), _binary("add", d, e))
    inputs = {v.binding: c.Column(a) for v, a in zip(leaves, raw, strict=True)}
    plan = c.prepare(node, inputs, fmt)
    if _NATIVE:
        assert plan.route == "adaptive-circuit-" + fmt and plan.guards == 1
    expected = []
    for row in raw.T:
        a, b, h, m, n = map(_fraction, row)
        expected.append((a * b + h) / (m + n))
    raw[4, -1] = -raw[3, -1]
    with pytest.raises(ZeroDivisionError):
        c.prepare(node, inputs, fmt)
    got = plan.run()
    assert isinstance(got, np.ndarray)
    assert got.tobytes() == _expect(expected, kind).tobytes()


def test_without_library(monkeypatch):
    """The exact interpreter remains available on hosts without the native ABI."""
    monkeypatch.setattr(c.radix, "_LIB", None)
    a = np.array([[1.0, -3.0, 0.25], [0.0, 1.0, 4.0]])
    out = _product(a, "binary64").run()
    assert isinstance(out, np.ndarray)
    assert out.tolist() == [-0.75, 0.0]
    assert not _shift(a[:, 0], "binary64", 1, 3).route.startswith("separated-")


@pytest.mark.parametrize(
    "indices", [(0, 0, 4), (2, 1, 4), (0, 5, 4), (1, 2), (), (0, 1, 2, 3, 4, 4)]
)
def test_reject_invalid_retry_indices(indices, monkeypatch):
    """A duplicated, missing, out-of-range or unsorted retry invalidates the batch."""
    raw = np.ones((5, 5), np.float64)
    x, y, z, d, e = [t.ScalarInput(binding=name) for name in "uvwrs"]
    node = _binary("div", _binary("add", _binary("mul", x, y), z), _binary("add", d, e))
    inputs = {k: c.Column(a) for k, a in zip("uvwrs", raw, strict=True)}

    def corrupt(pointers, out, n, single, buffer):
        # Stay within the allocated buffer even when the count is invalid.
        data = (ct.c_uint32 * n).from_address(buffer)
        for i, position in enumerate(indices[:n]):
            data[i] = position
        return len(indices)

    monkeypatch.setattr(
        c.radix,
        "_LIB",
        SimpleNamespace(adaptive_ready=lambda: 1, adaptive_quotient=corrupt),
    )
    plan = c.prepare(node, inputs, "binary64")
    assert plan.route == "adaptive-circuit-binary64"
    with pytest.raises(ArithmeticError, match="invalid quotient"):
        plan.run()


@pytest.mark.parametrize("bad", [2, 127, 255])
def test_reject_invalid_refinement_flag(bad):
    """An unwritten or malformed flag cannot authorize the exact retry path."""
    flags = np.array([0, 1, bad], dtype=np.uint8)
    with pytest.raises(ArithmeticError, match="invalid refinement"):
        c._retry_rows(flags)
    assert c._retry_rows(flags[:2]).tolist() == [1]


def test_ambiguous_quotient_exact_retry(monkeypatch):
    """A valid ambiguous row must discard its estimate and recompute the exact ratio."""
    raw = np.array(
        [
            [1.0, 2.0, 3.0],
            [1.0, 2.0, 3.0],
            [0.0, 0.0, 0.0],
            [1.0, 1.0, 1.0],
            [2.0, 2.0, 2.0],
        ]
    )
    x, y, z, d, e = [t.ScalarInput(binding=name) for name in "uvwrs"]
    node = _binary("div", _binary("add", _binary("mul", x, y), z), _binary("add", d, e))
    inputs = {k: c.Column(a) for k, a in zip("uvwrs", raw, strict=True)}

    def ambiguous(pointers, out, n, single, buffer):
        data = (ct.c_uint32 * n).from_address(buffer)
        data[:] = range(n)
        output = (ct.c_double * n).from_address(out)
        output[:] = [float("nan")] * n
        return n

    monkeypatch.setattr(
        c.radix,
        "_LIB",
        SimpleNamespace(adaptive_ready=lambda: 1, adaptive_quotient=ambiguous),
    )
    plan = c.prepare(node, inputs, "binary64")
    assert plan.route == "adaptive-circuit-binary64"
    result = plan.run()
    assert isinstance(result, np.ndarray)
    assert result.tolist() == [float(Fraction(i * i, 3)) for i in (1, 2, 3)]
