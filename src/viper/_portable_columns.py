"""Lower v2 arithmetic to a bounded CPU program over resolved input columns.

The caller owns source authentication. Each row is an independent binding of
one expression. This layer never issues a receipt or reuses a worker identity.
"""

from __future__ import annotations

import ctypes as ct
import math
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from functools import partial
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import TypeAdapter

from . import _portable_checker as checker
from . import _portable_moments as moments
from . import _portable_radix as radix
from . import _portable_screen as screen
from . import _portable_sharing as sharing
from . import _portable_tree as tree
from ._portable_tree import Constant, ScalarInput
from .evidence import VerificationError
from .references import _FileIdentity

type _Array = np.ndarray
type _Axis = tuple[str, ...]
_SCHEMA = TypeAdapter(tree.Node)
_OPS = {"add": np.add, "sub": np.subtract, "mul": np.multiply, "div": np.divide}


@dataclass(frozen=True, slots=True)
class Column:
    """Bind one scalar per row, or one vector per row with ordered labels."""

    values: _Array
    denominator: int = 1
    axis: _Axis | None = None


@dataclass(frozen=True, slots=True)
class Exact:
    """A batch of rational values with positive shared or row denominators."""

    numerators: _Array
    denominator: int | _Array

    def fractions(self) -> tuple[Fraction, ...]:
        """Reduce the ratios only at the scalar boundary."""
        d = self.denominator
        if isinstance(d, int):
            return tuple(Fraction(int(x), d) for x in self.numerators)
        return tuple(
            Fraction(int(x), int(y)) for x, y in zip(self.numerators, d, strict=True)
        )


@dataclass(frozen=True, slots=True)
class Program:
    """A private immutable input snapshot and a fresh calculation for each call."""

    output: str
    route: str
    operations: tuple[str, ...]
    guards: int
    run: Callable[[], Exact | _Array]


def _snapshot(c: Column) -> Column:
    x = c.values
    if (
        type(x) is not np.ndarray
        or x.dtype.kind not in "iufO"
        or x.dtype.kind == "f"
        and x.dtype not in (np.float32, np.float64)
    ):
        raise ValueError("unsupported array")
    if type(c.denominator) is not int or c.denominator <= 0:
        raise ValueError("positive denominator required")
    if c.axis is None:
        if x.ndim != 1:
            raise ValueError("expected scalar rows")
    elif (
        type(c.axis) is not tuple
        or any(type(k) is not str for k in c.axis)
        or len(set(c.axis)) != len(c.axis)
        or x.ndim != 2
        or x.shape[1] != len(c.axis)
    ):
        raise ValueError("vector axis")
    a = x.copy(order="C")
    if a.dtype.kind == "O" and any(type(v) is not int for v in a.flat):
        raise ValueError("expected integer numerators")
    if a.dtype.kind == "f":
        if not np.isfinite(a).all():
            raise ValueError("nonfinite operand")
        # Exact rational inputs forget the sign of an input zero.
        # Compare encodings so floating denormal modes cannot erase a subnormal.
        words = a.view(np.uint32 if a.dtype == np.float32 else np.uint64)
        words[words == (1 << (8 * a.itemsize - 1))] = 0
    a.setflags(write=False)
    return Column(a, c.denominator, c.axis)


def _integers(c: Column) -> tuple[_Array, int]:
    """Find an exact common lattice from significands, including subnormals."""
    a = c.values
    if a.dtype.kind != "f" or not a.size:
        return a, c.denominator
    m, e = np.frexp(a)
    bits = np.finfo(a.dtype).nmant + 1
    q = np.ldexp(m, bits).astype(np.int64)
    _, lsb = np.frexp(q & -q)
    shift = max(0, int(np.max(np.where(q == 0, 0, bits + 1 - lsb - e))))
    if int(e.max()) + shift <= 63:
        z = np.ldexp(a, shift).astype(np.int64)
    elif int(e.max()) + shift <= 1023:
        # The power-of-two change of units preserves every significand.
        # Defer Python integer expansion until a row requires refinement.
        z = np.ldexp(a.astype(np.float64, copy=False), shift)
    else:

        def convert(x: float) -> int:
            n, d = float(x).as_integer_ratio()
            return n * ((1 << shift) // d)

        z = np.frompyfunc(convert, 1, 1)(a)
    return np.asarray(z), c.denominator << shift


@dataclass(eq=False, frozen=True, slots=True)
class _Node:
    op: str
    args: tuple[_Term, ...]
    limit: int
    width: int = 0


type _Term = int | _Node


def _bound(x: _Term) -> int:
    return abs(x) if isinstance(x, int) else x.limit


@dataclass(frozen=True, slots=True)
class _Ratio:
    n: _Term
    d: _Term = 1


class _Builder:
    """Keep original domain obligations separate from the simplified value."""

    def __init__(self, columns: dict[str, Column]):
        self.columns = columns
        self.data: dict[_Node, _Array] = {}
        self.guards: dict[_Node, None] = {}
        self.nodes: dict[tuple[str, tuple[_Term, ...], int], _Node] = {}
        self.values: dict[tree.Node, _Ratio] = {}

    def node(
        self, op: str, args: tuple[_Term, ...], limit: int, width: int = 0
    ) -> _Node:
        key = (op, args, width)
        return self.nodes.setdefault(key, _Node(op, args, limit, width))

    def leaf(self, c: Column) -> _Ratio:
        x, d = _integers(c)
        limit = max(abs(int(x.min())), abs(int(x.max()))) if x.size else 0
        n = _Node("read", (), limit)
        self.data[n] = x
        return _Ratio(n, d)

    def require(self, t: _Term) -> None:
        if isinstance(t, int):
            if t == 0:
                raise ZeroDivisionError("undefined rational expression")
        else:
            self.guards[t] = None

    def mul(self, a: _Term, b: _Term) -> _Term:
        if isinstance(a, int) and isinstance(b, int):
            return a * b
        if a == 0 or b == 0:
            return 0
        if a == 1:
            return b
        if b == 1:
            return a
        if isinstance(a, int):
            a, b = b, a
        return self.node("mul", (a, b), _bound(a) * _bound(b))

    def add(self, op: str, a: _Term, b: _Term) -> _Term:
        if isinstance(a, int) and isinstance(b, int):
            return a + b if op == "add" else a - b
        if b == 0:
            return a
        if a == 0 and op == "add":
            return b
        if a == b and op == "sub":
            return 0
        # Factoring reduces the operation count while keeping all guards.
        if isinstance(a, _Node) and isinstance(b, _Node) and a.op == b.op == "mul":
            for i, x in enumerate(a.args):
                for j, y in enumerate(b.args):
                    if x == y:
                        return self.mul(x, self.add(op, a.args[1 - i], b.args[1 - j]))
        return self.node(op, (a, b), _bound(a) + _bound(b))

    def normalize(self, q: _Ratio) -> _Ratio:
        """Collapse an integer affine chain over one opaque subexpression.

        Every divisor has already been registered by combine. Never inspect
        live values or cancel the guard when a coefficient becomes zero.
        """
        if not isinstance(q.d, int):
            return q
        base, scale, offset = q.n, 1, 0
        while isinstance(base, _Node) and base.op in ("add", "sub", "mul"):
            left, right = base.args
            if isinstance(right, int):
                if base.op == "mul":
                    scale *= right
                else:
                    offset += scale * (right if base.op == "add" else -right)
                base = left
            elif isinstance(left, int):
                if base.op == "mul":
                    scale *= left
                else:
                    offset += scale * left
                    if base.op == "sub":
                        scale = -scale
                base = right
            else:
                break
        if isinstance(base, int):
            offset += scale * base
            base, scale = 0, 0
        d = q.d
        g = math.gcd(scale, offset, d)
        if d < 0:
            g = -g
        numerator = self.add("add", self.mul(base, scale // g), offset // g)
        return _Ratio(numerator, d // g)

    def combine(self, op: str, a: _Ratio, b: _Ratio) -> _Ratio:
        result = self._combine(op, a, b)
        if isinstance(a.n, int) or isinstance(b.n, int):
            return self.normalize(result)
        return result

    def _combine(self, op: str, a: _Ratio, b: _Ratio) -> _Ratio:
        if op == "div":
            self.require(b.n)
            if a == b:
                return _Ratio(1)
            b = _Ratio(b.d, b.n)
            op = "mul"
        if op == "mul":
            # Cancellation is legal after the original divisor was checked.
            if a.d == b.n:
                return _Ratio(a.n, b.d)
            if a.n == b.d:
                return _Ratio(b.n, a.d)
            return _Ratio(self.mul(a.n, b.n), self.mul(a.d, b.d))
        if a.d == b.d:
            return _Ratio(self.add(op, a.n, b.n), a.d)
        common = (
            math.gcd(a.d, b.d) if isinstance(a.d, int) and isinstance(b.d, int) else 1
        )
        u = a.d // common if isinstance(a.d, int) else a.d
        v = b.d // common if isinstance(b.d, int) else b.d
        return _Ratio(
            self.add(op, self.mul(a.n, v), self.mul(b.n, u)), self.mul(u, b.d)
        )

    def power(self, a: _Ratio, k: int) -> _Ratio:
        if k < 0:
            self.require(a.n)
            a = _Ratio(a.d, a.n)
            k = -k
        result = _Ratio(1)
        while k:
            if k & 1:
                result = self.combine("mul", result, a)
            k >>= 1
            if k:
                a = self.combine("mul", a, a)
        return result

    def vector(self, v: tree.Node) -> tuple[_Ratio, _Axis]:
        if not isinstance(v, tree.VectorInput):
            raise ValueError("expected vector parameter")
        col = self.columns[v.binding]
        if col.axis != v.axis:
            raise ValueError("vector axis mismatch")
        if v not in self.values:
            self.values[v] = self.leaf(col)
        return self.values[v], v.axis

    def dot(self, a: _Ratio, b: _Ratio, width: int) -> _Ratio:
        n = self.node("dot", (a.n, b.n), _bound(a.n) * _bound(b.n) * width, width)
        return _Ratio(n, self.mul(a.d, b.d))

    def reduce(self, op: str, a: _Ratio, width: int) -> _Ratio:
        if op == "count":
            return _Ratio(width)
        if op == "product":
            if width == 0:
                return _Ratio(1)
            n = self.node("product", (a.n,), max(1, _bound(a.n)) ** width, width)
            return _Ratio(n, self.power(_Ratio(a.d), width).n)
        total = _Ratio(self.node("sum", (a.n,), _bound(a.n) * width, width), a.d)
        if op == "sum":
            return total
        if width == 0:
            raise ZeroDivisionError("empty mean")
        mean = self.combine("div", total, _Ratio(width))
        if op == "mean":
            return mean
        second = self.combine("div", self.dot(a, a, width), _Ratio(width))
        return self.combine("sub", second, self.power(mean, 2))

    def lower(self, t: tree.Node) -> _Ratio:
        if t in self.values:
            if isinstance(t, tree.VectorInput):
                raise ValueError("expected scalar")
            return self.values[t]
        if isinstance(t, Constant):
            q = _Ratio(t.value.numerator, t.value.denominator)
        elif isinstance(t, ScalarInput):
            col = self.columns[t.binding]
            if col.axis is not None:
                raise ValueError("expected scalar column")
            q = self.leaf(col)
        elif isinstance(t, tree.Power):
            q = self.power(self.lower(t.base), t.exponent)
        elif isinstance(t, tree.Binary):
            if t.op in ("dot", "squaredDistance"):
                x, axis = self.vector(t.left)
                y, other = self.vector(t.right)
                if axis != other:
                    raise ValueError("unaligned vectors")
                if t.op == "squaredDistance":
                    if x == y:
                        q = _Ratio(0)
                    else:
                        diff = self.combine("sub", x, y)
                        q = self.dot(diff, diff, len(axis))
                else:
                    q = self.dot(x, y, len(axis))
            else:
                q = self.combine(t.op, self.lower(t.left), self.lower(t.right))
        elif isinstance(t, tree.Reduce) and isinstance(t.source, tree.Coordinates):
            x, labels = self.vector(t.source.vector)
            q = self.reduce(t.op, x, len(labels))
        elif isinstance(t, tree.Coordinate):
            _, labels = self.vector(t.vector)
            assert isinstance(t.vector, tree.VectorInput)
            c = self.columns[t.vector.binding]
            q = self.leaf(Column(c.values[:, labels.index(t.name)], c.denominator))
        else:
            raise ValueError("expression requires the full v2 interpreter")
        self.values[t] = q
        return q


def _order(
    roots: tuple[_Term, ...], stop: frozenset[_Node] = frozenset()
) -> list[_Node]:
    seen: dict[_Node, None] = {}

    def visit(x: _Term) -> None:
        if isinstance(x, int) or x in seen:
            return
        if x not in stop:
            for y in x.args:
                visit(y)
        seen[x] = None

    for t in roots:
        visit(t)
    return list(seen)


def _operation(op: str, dtype: type) -> Callable[..., Any]:
    if op == "sum":
        return partial(np.sum, axis=1, dtype=dtype)
    if op == "product":
        return partial(np.prod, axis=1, dtype=dtype)
    if op == "dot":
        if dtype is object:
            return lambda a, b: np.sum(a * b, axis=1, dtype=object)
        return partial(np.einsum, "ij,ij->i")
    return _OPS[op]


def _pack_reductions(
    data: dict[_Node, _Array], order: list[_Node]
) -> dict[_Node, Callable[[], _Array]]:
    """Compile wide integer dot and sum nodes, even below a rational parent."""
    packed: dict[tuple[_Node, int, int], _Array] = {}
    reductions: dict[_Node, Callable[[], _Array]] = {}

    def digits(x: _Term, bits: int, count: int) -> _Array | None:
        if isinstance(x, int):
            return None
        key = (x, bits, count)
        if key in packed:
            return packed[key]
        if x.op == "read":
            a = data[x]
            if a.ndim != 2 or a.dtype.kind not in "iuf":
                return None
            if a.dtype.kind == "f" or x.limit <= 1 << 53:
                # Integer units. Choosing this top leaves no final scaling.
                planes = moments.digit_planes(a, bits * count, bits, count)
            else:
                # Keep the sign in the leading digit of a two's-complement input.
                mask = (1 << bits) - 1
                planes = [a >> (bits * (count - 1))]
                planes += [(a >> (bits * j)) & mask for j in reversed(range(count - 1))]
            result = np.stack(planes, axis=1, dtype=np.float64)
        elif x.op == "mul":
            source, factor = x.args
            if (
                not isinstance(factor, int)
                or not isinstance(source, _Node)
                or source.op != "read"
            ):
                return None
            a = data[source]
            if a.dtype.kind not in "iuf" or a.ndim != 2:
                return None
            if (
                factor <= 0
                or factor & (factor - 1)
                or (a.dtype.kind != "f" and source.limit > 1 << 53)
            ):
                return None
            # Align unequal binary denominators by an exact exponent shift.
            scaled = np.ldexp(a.astype(np.float64, copy=False), factor.bit_length() - 1)
            result = np.stack(
                moments.digit_planes(scaled, bits * count, bits, count), axis=1
            )
        elif x.op == "sub":
            if any(isinstance(a, int) or a.op not in ("read", "mul") for a in x.args):
                return None
            left, right = (digits(a, bits, count) for a in x.args)
            if left is None or right is None:
                return None
            result = left - right
        else:
            return None
        result.setflags(write=False)
        packed[key] = result
        return result

    for node in order:
        if node.op not in ("dot", "sum") or not 64 <= node.width <= 1 << 20:
            continue
        # Reserve a sign-independent factor of two per subtraction.
        logn = (node.width - 1).bit_length()
        bits = (52 - logn) // (2 if node.op == "dot" else 1) - 1
        count = max(
            1, (max(_bound(a) for a in node.args).bit_length() + bits - 1) // bits
        )
        if count > 6:
            continue
        a = digits(node.args[0], bits, count)
        if a is None:
            continue
        if node.op == "sum":
            reductions[node] = partial(moments.plane_sum, a, bits)
        else:
            b = digits(node.args[1], bits, count)
            if b is not None:
                reductions[node] = partial(moments.plane_dot, a, b, bits)
    return reductions


def _kernel(
    data: dict[_Node, _Array], roots: tuple[_Term, ...], dtype: type, size: int
) -> Callable[[], tuple[Any, ...]]:
    """Emit a topological schedule, omitting dead values after domain checks."""
    slots: dict[_Term, int] = {}
    initial: list[Any] = []
    steps: list[tuple[Callable[..., Any], tuple[int, ...]]] = []

    def leaf(x: _Term) -> int:
        if x not in slots:
            slots[x] = len(initial)
            if isinstance(x, int):
                initial.append(x)
            else:
                raw = data[x]
                if dtype is object and raw.dtype.kind == "f":
                    initial.append(np.frompyfunc(int, 1, 1)(raw))
                else:
                    initial.append(raw.astype(dtype, copy=False))
        return slots[x]

    order = _order(roots)
    fused = _pack_reductions(data, order) if dtype is object else {}
    if fused:
        order = _order(roots, frozenset(fused))
    for node in order:
        if node.op == "read":
            leaf(node)
        for a in node.args:
            if isinstance(a, int):
                leaf(a)
    for t in roots:
        if isinstance(t, int):
            leaf(t)
    for node in order:
        if node.op == "read":
            continue
        slots[node] = len(initial) + len(steps)
        if node in fused:
            steps.append((fused[node], ()))
        else:
            steps.append(
                (_operation(node.op, dtype), tuple(slots[a] for a in node.args))
            )
    idx = tuple(slots[t] for t in roots)
    if len(steps) == 1 and idx == (len(initial),):
        f, inds = steps[0]
        call = partial(f, *(initial[i] for i in inds))
        return lambda: (call(),)

    def run() -> tuple[Any, ...]:
        vals = initial.copy()
        for op, ix in steps:
            if not ix:
                vals.append(op())
                continue
            vals.append(
                op(vals[ix[0]]) if len(ix) == 1 else op(vals[ix[0]], vals[ix[1]])
            )
        return tuple(
            vals[i].copy()
            if i < len(initial) and isinstance(vals[i], np.ndarray)
            else vals[i]
            for i in idx
        )

    return run


def _limit(roots: tuple[_Term, ...]) -> int:
    return max(
        [_bound(t) for t in roots]
        + [max([node.limit] + [_bound(x) for x in node.args]) for node in _order(roots)]
    )


def _integer(limit: int) -> type:
    return np.int32 if limit < 1 << 31 else np.int64 if limit < 1 << 63 else object


def _check(builder: _Builder, rows: int) -> None:
    roots = tuple(builder.guards)
    if roots:
        for v in _kernel(builder.data, roots, _integer(_limit(roots)), rows)():
            if np.any(v == 0):
                raise ZeroDivisionError("undefined rational expression")


def _round32(n: int, d: int) -> float:
    """Round the ratio once to binary32, including ties and subnormals."""
    if not n:
        return 0.0
    a = abs(n)
    k = a.bit_length() - d.bit_length()
    k -= int((a << max(0, -k)) < (d << max(0, k)))
    shift = max(k - 23, -149)
    if shift > 104:
        raise OverflowError("binary32 overflow")
    units, rem = divmod(a << max(0, -shift), d << max(0, shift))
    base = d << max(0, shift)
    units += int(2 * rem > base or (2 * rem == base and units % 2))
    if shift == 104 and units == 1 << 24:
        raise OverflowError("binary32 overflow")
    return (
        math.ldexp(float(-units if n < 0 else units), shift)
        if units
        else (-0.0 if n < 0 else 0.0)
    )


def _rounded(v: Exact, kind: type) -> _Array:
    d = v.denominator
    ds = (int(x) for x in d) if isinstance(d, np.ndarray) else (d for _ in v.numerators)
    pairs = zip(v.numerators, ds, strict=True)
    if kind is np.float32:
        return np.fromiter((_round32(int(x), y) for x, y in pairs), kind)
    return np.fromiter((int(x) / y for x, y in pairs), kind)


def _retry_rows(flags: _Array) -> _Array:
    """Only a complete Boolean mask can request exact refinement."""
    at = np.flatnonzero(flags)
    if at.size and flags.max() != 1:
        raise ArithmeticError("invalid refinement mask")
    return at


def _short_product(
    node: tree.Node, cols: dict[str, Column], output: str
) -> Program | None:
    """Retain full significands for exact consumers and ambiguous SIMD lanes."""
    lib = radix._LIB
    if (
        lib is None
        or output not in ("binary32", "binary64", "exact")
        or not isinstance(node, tree.Reduce)
        or node.op != "product"
        or not isinstance(node.source, tree.Coordinates)
        or not isinstance(node.source.vector, tree.VectorInput)
    ):
        return None
    leaf = node.source.vector
    col = cols[leaf.binding]
    if col.axis != leaf.axis:
        raise ValueError("unaligned vectors")
    raw = col.values
    rows, width = raw.shape
    single = raw.dtype == np.float32
    fmt = "binary32" if single else "binary64"
    if (
        col.denominator != 1
        or raw.dtype.kind != "f"
        or output not in (fmt, "exact")
        or rows >= 1 << 31
        or not 1 <= width <= 16
        or not lib.adaptive_ready()
    ):
        return None
    # The scale is exact. No product, rounding decision or result is cached.
    f, exponents = np.frexp(raw)
    exp = exponents.sum(axis=1, dtype=np.int32)
    zero = np.any(f == 0, axis=1)
    sign = np.logical_xor.reduce(np.signbit(f), axis=1)
    packed = np.ascontiguousarray(np.abs(f.T), dtype=np.float64)
    packed.setflags(write=False)
    # data_as retains its owner when the plan outlives its source bindings.
    ptr = packed.ctypes.data_as(ct.c_void_p)
    if output == "exact":
        bits = width * (24 if single else 53)
        stride = (bits + 63) // 64
        bias = max(0, bits - int(exp.min()))
        scale_bits = (exp + bias - bits).tolist()
        negative = sign.tolist()

        def exact() -> Exact:
            words = np.empty((rows, stride), dtype=np.uint64)
            if lib.adaptive_words(ptr, words.ctypes.data, rows, width, single):
                raise ArithmeticError("unsupported floating-point mode")
            nums = np.empty(rows, dtype=object)
            for i, row in enumerate(words):
                word = int.from_bytes(row, "little") << scale_bits[i]
                nums[i] = -word if negative[i] else word
            return Exact(nums, 1 << bias)

        return Program(output, "limb-product", ("product",), 0, exact)

    # A normalized product lies in [2^-width, 1]. Scale only in the
    # normal destination range. Extreme exponents use the rational path.
    low, high = (-126, 127) if single else (-1022, 1023)
    unsafe = np.flatnonzero(((exp < low + width) | (exp > high)) & ~zero)
    exceptional = raw[unsafe].copy()
    exp[unsafe] = 0
    exp[zero] = 0
    scale = np.ldexp(np.where(sign, -1.0, 1.0), exp)
    scale[zero] = 0.0
    scale.setflags(write=False)
    sp = scale.ctypes.data_as(ct.c_void_p)
    kind = raw.dtype.type

    def rounded() -> _Array:
        out = np.empty(rows, kind)
        count = lib.adaptive_products(ptr, sp, out.ctypes.data, rows, width, single)
        if type(count) is not int or not 0 <= count <= rows:
            raise ArithmeticError("unsupported floating-point mode")
        if unsafe.size:
            for i, row in zip(unsafe, exceptional, strict=True):
                q = math.prod((Fraction(float(v)) for v in row), start=Fraction(1))
                out[i] = _round32(q.numerator, q.denominator) if single else float(q)
        return out

    return Program(output, "adaptive-product-" + fmt, ("product",), 0, rounded)


def _quotient(node: tree.Node, cols: dict[str, Column], output: str) -> Program | None:
    """Fuse a multiply-add over a sum. Bindings may be distinct or shared."""
    lib = radix._LIB
    if (
        lib is None
        or output not in ("binary32", "binary64")
        or not isinstance(node, tree.Binary)
        or node.op != "div"
    ):
        return None
    num, den = node.left, node.right
    if (
        not isinstance(num, tree.Binary)
        or num.op != "add"
        or not isinstance(den, tree.Binary)
        or den.op != "add"
    ):
        return None
    mul, addend = num.left, num.right
    if isinstance(addend, tree.Binary) and addend.op == "mul":
        mul, addend = addend, mul
    if not isinstance(mul, tree.Binary) or mul.op != "mul":
        return None
    single = output == "binary32"
    kind = np.float32 if single else np.float64
    arrays: list[_Array] = []
    if not lib.adaptive_ready():
        return None
    for term in (mul.left, mul.right, addend, den.left, den.right):
        if not isinstance(term, ScalarInput):
            return None
        col = cols[term.binding]
        a = col.values
        if col.axis is not None or col.denominator != 1 or a.dtype != kind:
            return None
        if not any(a is earlier for earlier in arrays):
            mag = np.abs(a)
            if float(mag.max()) > 8 or np.any((mag != 0) & (mag < 2.0**-100)):
                return None
        arrays.append(a)
    rows = len(arrays[0])
    if rows >= 1 << 31:
        return None
    # A nonzero difference of the admitted inputs stays normal. Check every
    # original divisor before a cancellation or an approximate quotient.
    divisor = arrays[3] + arrays[4]
    if np.any(divisor == 0):
        raise ZeroDivisionError("undefined rational expression")
    if single and float(np.min(np.abs(divisor))) < 2.0**-100:
        return None
    pointers = (ct.c_void_p * 5)(*(a.ctypes.data for a in arrays))

    def run() -> _Array:
        out = np.empty(rows, kind)
        retry = np.full(rows, rows, dtype=np.uint32)
        count = lib.adaptive_quotient(
            pointers, out.ctypes.data, rows, single, retry.ctypes.data
        )
        if type(count) is not int or not 0 <= count <= rows:
            raise ArithmeticError("invalid quotient screen or floating-point mode")
        # SIMD emits strictly ascending indices. The odd tail always needs
        # exact evaluation, since the pair kernel leaves that row unwritten.
        indices = retry[:count]
        if (rows % 2 and (not count or indices[-1] != rows - 1)) or (
            count and (indices[-1] >= rows or np.any(indices[1:] <= indices[:-1]))
        ):
            raise ArithmeticError("invalid quotient refinement indices")
        if count:
            for i in indices:
                x, y, z, d, e = (Fraction(float(v[i])) for v in arrays)
                q = (x * y + z) / (d + e)
                out[i] = _round32(q.numerator, q.denominator) if single else float(q)
        return out

    return Program(
        output, "adaptive-circuit-" + output, ("mul", "add", "add", "div"), 1, run
    )


def _literal_shift(
    t: tree.Node, cols: dict[str, Column], output: str
) -> Program | None:
    """Round x + p/q once. Retain the exact constant for ambiguous rows."""
    lib = radix._LIB
    if lib is None or output not in ("binary32", "binary64"):
        return None
    if not isinstance(t, tree.Binary) or t.op not in ("add", "sub"):
        return None
    x, literal = t.left, t.right
    if t.op == "add" and isinstance(x, Constant):
        x, literal = literal, x
    if not isinstance(x, ScalarInput) or not isinstance(literal, Constant):
        return None
    single = output == "binary32"
    kind = np.float32 if single else np.float64
    col = cols[x.binding]
    a = col.values
    if col.axis is not None or col.denominator != 1 or a.dtype != kind:
        return None
    p = literal.value.numerator * (1 if t.op == "add" else -1)
    q = literal.value.denominator
    constant = Fraction(p, q)
    if not Fraction(1, 1 << 100) <= abs(constant) <= 1 << 100:
        return None
    # Inspect the encoding so a flush-to-zero mode cannot hide a tiny input.
    word = np.uint32 if single else np.uint64
    mag = a.view(word) & ((1 << (8 * a.itemsize - 1)) - 1)
    lower = kind(2.0**-100).view(word)
    upper = kind(2.0**100).view(word)
    if np.any((mag > upper) | ((mag != 0) & (mag < lower))):
        return None
    hi = float(constant)
    tail = constant - Fraction(hi)
    if tail and abs(tail) < Fraction(1, 1 << 300):
        return None
    lo = float(tail)
    rows = len(a)
    # Every nearby midpoint and input is a multiple of 1/T. For a reduced
    # non-dyadic p/q, the minimum separation is 1/(q*T). Admit the entire
    # snapshot only when the approximation error is strictly smaller.
    bits, precision = (24, 49) if single else (53, 93)
    d = constant.denominator
    e = bits - precision + d.bit_length()
    if (
        e <= 0
        and d & (d - 1)
        and abs(constant) <= 1
        and lib.adaptive_ready()
        and float(np.abs(a).max()) <= 8
    ):
        cut = math.ldexp(1.0, e)
        left = np.nextafter(kind(-hi - 2 * cut), kind(-np.inf))
        right = np.nextafter(kind(-hi + 2 * cut), kind(np.inf))
        if not (
            np.any((np.abs(a) < cut) & (a != 0)) or np.any((a >= left) & (a <= right))
        ):
            ptr = a.ctypes.data_as(ct.c_void_p)

            def direct() -> _Array:
                out = np.empty(rows, kind)
                if lib.adaptive_shift(ptr, out.ctypes.data, rows, single, hi, lo):
                    raise ArithmeticError("unsupported floating-point mode")
                return out

            return Program(output, "separated-shift-" + output, (t.op,), 0, direct)

    lanes = radix.column_lanes(rows, 1, 16384)

    def run() -> _Array:
        out = np.empty(rows, kind)
        retry = np.full(rows, 2, np.uint8)
        lib.round_columns(
            rows,
            1,
            lanes,
            int(single),
            4,
            hi,
            lo,
            a.ctypes.data,
            None,
            None,
            out.ctypes.data,
            retry.ctypes.data,
        )
        at = _retry_rows(retry)
        if at.size:
            n, d = _integers(Column(a[at]))
            nums = np.frompyfunc(int, 1, 1)(n) * q + p * d
            out[at] = _rounded(Exact(np.asarray(nums), d * q), kind)
        return out

    return Program(output, "rational-shift-" + output, (t.op,), 0, run)


def _planes64(node: tree.Reduce, col: Column) -> Program | None:
    """Fuse the per-row grid split, two sums and one final rounded add."""
    lib = radix._LIB
    x = col.values
    if lib is None or x.dtype != np.float64 or col.denominator != 1:
        return None
    rows, width = x.shape
    if not rows or width < 4 or (node.op == "mean" and width & (width - 1)):
        return None
    bias = np.empty(rows, np.float64)
    if not lib.plane_bias(rows, width, x.ctypes.data, bias.ctypes.data):
        return None
    bias.setflags(write=False)
    scale = 1.0 / width if node.op == "mean" else 1.0
    lanes = radix.column_lanes(rows, width, 32768)

    def evaluate() -> _Array:
        out = np.empty(rows, np.float64)
        if not lib.planes64(
            rows, width, lanes, x.ctypes.data, bias.ctypes.data, scale, out.ctypes.data
        ):
            raise ArithmeticError("two-plane reduction requires round-to-nearest")
        return out

    return Program("binary64", "planes64-" + node.op, (node.op,), 0, evaluate)


def _native(t: tree.Node, cols: dict[str, Column], output: str) -> Program | None:
    """Select one-round fusion or a screened row reduction on bounded sources."""
    lib = radix._LIB
    if lib is None or output not in ("binary32", "binary64"):
        return None
    kind = np.float32 if output == "binary32" else np.float64
    single = kind is np.float32
    if isinstance(t, tree.Binary) and t.op == "add":
        u, v = t.left, t.right
        if isinstance(v, tree.Binary) and v.op == "mul":
            u, v = v, u
        if not isinstance(u, tree.Binary) or u.op != "mul":
            return None
        leaves = (u.left, u.right, v)
        action = 2
    elif isinstance(t, tree.Binary) and t.op == "dot":
        leaves = (t.left, t.right)
        action = 1
    elif (
        isinstance(t, tree.Reduce)
        and (
            t.op == "sum"
            or (t.op == "mean" and not single)
            or (single and t.op == "product")
        )
        and isinstance(t.source, tree.Coordinates)
    ):
        leaves = (t.source.vector,)
        action = 3 if t.op == "product" else 0
    else:
        return None
    arrays: list[_Array] = []
    exponent = 0
    axis = None
    # Restrict all intermediate nonzero dyadics to the normal binary64 range.
    # FMA also needs a normal destination for canonicalizing mathematical zero.
    limit = 30 if action == 2 and single else 200
    for node in leaves:
        if action == 2 and isinstance(node, ScalarInput):
            col = cols[node.binding]
            if col.axis is not None:
                raise ValueError("expected scalar")
        elif action != 2 and isinstance(node, tree.VectorInput):
            col = cols[node.binding]
            if col.axis != node.axis or axis is not None and col.axis != axis:
                raise ValueError("unaligned vectors")
            axis = node.axis
        else:
            return None
        x = col.values
        if col.denominator != 1 or x.dtype != kind:
            return None
        if action == 0 and not single and isinstance(t, tree.Reduce):
            plan = _planes64(t, col)
            if plan is not None or t.op == "mean":
                return plan
        mag = np.abs(x)
        peak = float(mag.max(initial=0))
        if action == 3:
            width = x.shape[1]
            if not 1 <= width <= 64:
                return None
            # Every nonzero partial product lies in [2^-900, 2^900].
            limit = min(100, 900 // width)
        if peak > 2.0**limit or np.any((mag != 0) & (mag < 2.0**-limit)):
            return None
        exponent += math.frexp(peak)[1]
        arrays.append(x)
    width = len(axis) if axis is not None else 1
    if not 0 < width <= 1 << 20:
        return None
    rows = len(arrays[0])
    lanes = radix.column_lanes(rows, width, 16384)
    # Eight independent partial sums. The total number of errors is linear
    # in width, but their amplitude and accumulation depth use the shorter
    # lane length. Include all eight merges and one last residual.
    path = (width + 7) // 8 + 16
    err = math.ldexp(float(64 * (width + 16) * path * path), exponent - 106)
    # Exact binary32 products. Each lane has at most ceil(width/8)
    # additions, then seven merges. Four units of roundoff per level
    # cover the reduction and the outward margin for the final endpoints.
    coarse = math.ldexp(float(width * path), exponent - 51) if single else 0.0
    pointers = [a.ctypes.data for a in arrays] + [None] * (3 - len(arrays))

    def refine(at: _Array) -> _Array:
        # Reuse the integer lowering only on affected rows. Large common
        # denominators stay outside the accumulation loop.
        parts = []
        for raw in arrays:
            units, den = _integers(Column(raw[at]))
            nums = (
                np.frompyfunc(int, 1, 1)(units)
                if units.dtype.kind == "f"
                else units.astype(object)
            )
            parts.append((nums, den))
        n, d = parts[0]
        if action in (1, 2):
            n, d = n * parts[1][0], d * parts[1][1]
        if action == 2:
            z, scale = parts[2]
            n, d = n * scale + z * d, d * scale
        elif action == 3:
            n, d = np.prod(n, axis=1, dtype=object), d**width
        else:
            n = np.sum(n, axis=1, dtype=object)
        return _rounded(Exact(np.asarray(n), d), kind)

    def evaluate() -> _Array:
        out = np.empty(rows, kind)
        retry = np.full(rows, 2, np.uint8)
        lib.round_columns(
            rows,
            width,
            lanes,
            int(single),
            action,
            err,
            coarse,
            *pointers,
            out.ctypes.data,
            retry.ctypes.data,
        )
        at = _retry_rows(retry)
        if at.size:
            out[at] = refine(at)
        return out

    return Program(
        output,
        {2: "fma-", 3: "product-"}.get(action, "screen-") + output,
        (t.op,),
        0,
        evaluate,
    )


def _direct(t: tree.Node, cols: dict[str, Column], output: str) -> Program | None:
    """A single rounded operation can use the target format directly."""
    if (
        not isinstance(t, tree.Binary)
        or t.op not in _OPS
        or not isinstance(t.left, ScalarInput)
        or not isinstance(t.right, ScalarInput)
    ):
        return None
    x, y = cols[t.left.binding], cols[t.right.binding]
    if x.axis is not None or y.axis is not None:
        raise ValueError("expected scalar column")
    kind = {"binary32": np.float32, "binary64": np.float64}.get(output)
    if (
        kind is None
        or x.denominator != 1
        or y.denominator != 1
        or x.values.dtype != kind
        or y.values.dtype != kind
    ):
        return None
    a, b = x.values, y.values
    if t.op == "div" and np.any(b == 0):
        raise ZeroDivisionError("undefined rational expression")
    zeros = None
    if t.op in ("mul", "div"):
        mask = np.equal(a, 0)
        if t.op == "mul":
            mask |= np.equal(b, 0)
        if mask.any():
            zeros = mask
    call = partial(_OPS[t.op], a, b)
    # Bypass per-call error-state management when normal range is assured.
    hi = float(np.max(np.abs(a), initial=0))
    other = float(np.max(np.abs(b), initial=0))
    maxval = float(np.finfo(kind).max)
    small = float(np.finfo(kind).tiny)
    if t.op == "div":
        low = float(np.min(np.abs(b), initial=1))
        bounds = (hi / low, float(np.min(np.abs(a), initial=1)) / max(1.0, other))
    elif t.op == "mul":
        bounds = (
            hi * other,
            float(np.min(np.abs(a), initial=1)) * float(np.min(np.abs(b), initial=1)),
        )
    else:
        bounds = (hi + other, small)

    def checked() -> _Array:
        with np.errstate(over="raise", under="ignore"):
            result = call()
        if zeros is not None:
            result[zeros] = 0
        return result

    fast = zeros is None and bounds[0] < maxval and bounds[1] >= small
    return Program(
        output,
        "single-" + output,
        (t.op,),
        int(t.op == "div"),
        call if fast else checked,
    )


def _finish(v: Exact, output: str, arg: Any) -> _Array:
    if output in ("binary32", "binary64"):
        return _rounded(v, np.float32 if output == "binary32" else np.float64)
    if output in ("sign", "above"):
        return (
            np.sign(v.numerators).astype(np.int8)
            if output == "sign"
            else v.numerators > 0
        )
    if isinstance(v.denominator, int):
        nums = v.numerators
    else:
        nums = np.asarray(v.fractions(), dtype=object)
    order = np.argsort(-nums if output == "top" else nums, kind="stable")
    if output == "rank":
        return order
    mask = np.zeros(len(order), bool)
    mask[order[:arg]] = True
    return mask


def _circuit(b: _Builder, q: _Ratio, rows: int, output: str) -> Program | None:
    """Use bounded two-part estimates and refine every undecided output row."""
    lib = radix._LIB
    roots = (q.n, q.d)
    order = _order(roots)
    codes = {"add": 0, "sub": 1, "mul": 2}
    if (
        lib is None
        or rows < 64
        or _limit(roots) > 1 << 400
        or any(x.op not in (*codes, "read") for x in order)
    ):
        return None
    ids: dict[_Term, int] = {}
    for x in order:
        if x.op == "read":
            ids[x] = len(ids)
        for v in x.args:
            if isinstance(v, int):
                ids.setdefault(v, len(ids))
    for term in roots:
        if isinstance(term, int):
            ids.setdefault(term, len(ids))
    steps = [x for x in order if x.op != "read"]
    if len(ids) + len(steps) > 64:
        return None
    operands = []
    for v in ids:
        if isinstance(v, int):
            if int(float(v)) != v:
                return None
            a = np.full(rows, v, np.float64)
        else:
            raw = b.data[v]
            a = np.ascontiguousarray(raw, dtype=np.float64)
            if a.shape != (rows,):
                return None
            if (
                raw.dtype.kind != "f"
                and v.limit > 1 << 53
                and not np.array_equal(np.frompyfunc(int, 1, 1)(a), raw.astype(object))
            ):
                return None
        operands.append(a)
    single = output == "binary32"
    weights: dict[_Term, int] = {v: 0 for v in ids}
    ops = []
    for x in steps:
        left, right = x.args
        weights[x] = (
            2 + weights[left] + weights[right]
            if single
            else 128 + 2 * (weights[left] + weights[right])
        )
        if weights[x] > 1 << 24:
            return None
        ops.append((codes[x.op], ids[left], ids[right]))
        ids[x] = len(ids)
    en, ed = (
        math.ldexp(float(_bound(v)) * weights[v], -53 if single else -106)
        for v in roots
    )
    # An integer subgraph is exact when every intermediate fits in 53 bits.
    # A product-only graph also admits a relative bound, even near zero.
    relative = 0.0
    if single:
        if _limit((q.n,)) <= 1 << 53:
            en = 0.0
        elif all(x.op in ("read", "mul") for x in _order((q.n,))):
            relative = math.ldexp(float(weights[q.n]), -53)
        if _limit((q.d,)) <= 1 << 53:
            ed = 0.0
    meta = np.array(
        [
            rows,
            radix.column_lanes(rows, 1, 2048) if single else min(8, 1 + rows // 2048),
            len(operands),
            len(steps),
            ids[q.n],
            ids[q.d],
        ],
        np.uintp,
    )
    program = np.array(ops, np.int32)
    fields = (np.array([a.ctypes.data for a in operands], np.uintp), tuple(operands))
    kind = np.float32 if output == "binary32" else np.float64

    # Retain the immutable operand buffers alongside their prepared pointers.
    def run() -> _Array:
        result = np.empty(rows, kind)
        retry = np.full(rows, 2, np.uint8)
        lib.run_columns(
            meta.ctypes.data,
            program.ctypes.data,
            fields[0].ctypes.data,
            en,
            ed,
            relative,
            int(single),
            result.ctypes.data,
            retry.ctypes.data,
        )
        at = _retry_rows(retry)
        if at.size:
            data = {v: b.data[v][at] for v in order if v.op == "read"}
            n, d = _kernel(data, roots, object, len(at))()
            ns = np.full(len(at), n, dtype=object) if isinstance(n, int) else n
            if isinstance(d, int):
                ds = np.full(len(at), d, dtype=object)
            else:
                ds = d
            result[at] = _rounded(Exact(np.where(ds < 0, -ns, ns), np.abs(ds)), kind)
        return result

    return Program(
        output,
        "screen-circuit-" + output,
        tuple(t.op for t in steps),
        len(b.guards),
        run,
    )


def _canonical(node: tree.Node) -> tree.Node:
    # Match complete local bodies. General maps, external variables and
    # unequal axes stay in the interpreter. Only total leaves are duplicated.
    if (
        isinstance(node, tree.Power)
        and node.exponent == 2
        and isinstance(node.base, ScalarInput)
    ):
        return tree.Binary(op="mul", left=node.base, right=node.base)
    if not isinstance(node, tree.Reduce) or node.op != "sum":
        return node
    s = node.source
    if (
        isinstance(s, tree.Map)
        and isinstance(s.source, tree.Coordinates)
        and isinstance(s.source.vector, tree.VectorInput)
        and isinstance(s.body, tree.Power)
        and s.body.exponent == 2
        and isinstance(s.body.base, ScalarInput)
        and s.body.base.binding == "x"
    ):
        return tree.Binary(op="dot", left=s.source.vector, right=s.source.vector)
    if (
        isinstance(s, tree.ZipWith)
        and isinstance(s.left, tree.Coordinates)
        and isinstance(s.right, tree.Coordinates)
        and isinstance(s.left.vector, tree.VectorInput)
        and isinstance(s.right.vector, tree.VectorInput)
        and s.left.vector.axis == s.right.vector.axis
        and isinstance(s.body, tree.Binary)
        and s.body.op == "mul"
        and isinstance(s.body.left, ScalarInput)
        and s.body.left.binding == "x"
        and isinstance(s.body.right, ScalarInput)
        and s.body.right.binding == "y"
    ):
        return tree.Binary(op="dot", left=s.left.vector, right=s.right.vector)
    return node


def _positive(b: _Builder, expr: _Term) -> bool:
    # Prove positivity on the immutable snapshot, after all domain guards.
    known: dict[_Node, bool] = {}
    for v in _order((expr,)):
        if v.op == "read":
            known[v] = bool(np.all(b.data[v] > 0))
        else:
            known[v] = v.op in ("mul", "add") and all(
                a > 0 if isinstance(a, int) else known[a] for a in v.args
            )
    return expr > 0 if isinstance(expr, int) else known[expr]


def _specialized(
    node: tree.Node,
    cols: dict[str, Column],
    output: str,
    device: screen.Device | None = None,
) -> Program | None:
    if output not in ("binary32", "binary64"):
        return None
    kind = np.float32 if output == "binary32" else np.float64
    if (
        isinstance(node, tree.Power)
        and node.exponent == -1
        and isinstance(node.base, ScalarInput)
    ):
        v = cols[node.base.binding]
        if v.axis is not None or v.denominator != 1 or v.values.dtype != kind:
            return None
        if np.any(v.values == 0):
            raise ZeroDivisionError("undefined rational expression")

        def reciprocal() -> _Array:
            try:
                with np.errstate(over="raise", under="ignore"):
                    return np.divide(kind(1), v.values)
            except FloatingPointError as error:
                raise OverflowError("reciprocal overflow") from error

        return Program(output, "direct-reciprocal", ("div",), 1, reciprocal)

    leaves: tuple[tree.Node, ...]
    if isinstance(node, tree.Binary) and node.op == "squaredDistance":
        leaves = (node.left, node.right)
    elif (
        isinstance(node, tree.Reduce)
        and node.op in ("mean", "populationVariance")
        and isinstance(node.source, tree.Coordinates)
    ):
        leaves = (node.source.vector,)
    elif isinstance(node, tree.Coordinate):
        leaves = (node.vector,)
    else:
        return None
    arrays: list[_Array] = []
    axis = None
    for leaf in leaves:
        if not isinstance(leaf, tree.VectorInput):
            return None
        col = cols[leaf.binding]
        if col.axis != leaf.axis or (axis is not None and leaf.axis != axis):
            raise ValueError("unaligned vectors")
        if col.values.dtype != kind or col.denominator != 1:
            return None
        axis = leaf.axis
        arrays.append(col.values)
    if not axis:
        return None
    if isinstance(node, tree.Coordinate):
        j = axis.index(node.name)
        return Program(
            output, "coordinate-copy", (node.op,), 0, lambda: arrays[0][:, j].copy()
        )
    width = len(axis)
    if (
        isinstance(node, tree.Reduce)
        and node.op == "mean"
        and width <= 1 << 20
        and width & (width - 1) == 0
    ):
        # Under this guard every nonzero sum and scaled mean stays normal.
        # Scaling by the exact power of two then commutes with final rounding.
        a = np.abs(arrays[0])
        if float(a.max()) <= 2.0**70 and not np.any((a != 0) & (a < 2.0**-70)):
            total = _native(tree.Reduce(op="sum", source=node.source), cols, output)
            if total is not None:

                def average() -> _Array:
                    z = total.run()
                    assert isinstance(z, np.ndarray)
                    z *= kind(1 / width)
                    return z

                return Program(output, "scaled-native-sum", (node.op,), 0, average)

    def finish(num: _Array, den: int) -> _Array:
        return _rounded(Exact(num, den), kind)

    selected = (
        moments.plan(node.op, arrays, finish)
        if device is None
        else moments.device_plan(node.op, arrays, finish, device)
    )
    if selected is None:
        return None
    route, run = selected
    return Program(output, route, (node.op,), 0, run)


def _emit(b: _Builder, q: _Ratio, size: int, output: str, arg: Any) -> Program:
    """Select the narrowest safe machine operations for this output."""
    if output == "above":
        q = b.combine("sub", q, _Ratio(arg.numerator, arg.denominator))
    if isinstance(q.d, int) and q.d < 0:
        q = _Ratio(b.mul(q.n, -1), -q.d)
    if isinstance(q.d, int) and output in ("sign", "rank", "top", "bottom", "above"):
        q = _Ratio(q.n)
    roots = (q.n,) if isinstance(q.d, int) else (q.n, q.d)
    ops = tuple(t.op for t in _order(roots) if t.op != "read")
    bound = _limit(roots)
    dtype = _integer(bound)
    rounded = output in ("binary32", "binary64")
    if rounded:
        kind = np.float32 if output == "binary32" else np.float64
        cap = 1 << (24 if kind == np.float32 else 53)
        if bound <= cap and _bound(q.d) <= cap:
            dtype = kind
        else:
            screened = _circuit(b, q, size, output)
            if screened is not None:
                return screened
    positive = output == "exact" and not isinstance(q.d, int) and _positive(b, q.d)
    kernel = _kernel(b.data, roots, dtype, size)
    direct = dtype in (np.float32, np.float64)

    def run() -> Exact | _Array:
        terms = kernel()
        n = terms[0]
        if isinstance(n, int):
            n = np.full(size, n, dtype=dtype)
        d = q.d if isinstance(q.d, int) else terms[1]
        if direct:
            # NumPy 1.x can promote float32 arrays when a Python integer is
            # large. The lattice bound guarantees exact operands at this width.
            z = (
                n.astype(dtype, copy=False)
                if isinstance(d, int) and d == 1
                else np.divide(n, d, dtype=dtype)
            )
            # Every nonzero magnitude is at least 2^-53 in this route.
            # Rational zero has a unique representation even after multiplication.
            if not isinstance(d, int) or any(
                op in ("mul", "product", "dot") for op in ops
            ):
                np.add(z, 0, out=z)
            return z
        if isinstance(d, np.ndarray) and not positive:
            n = np.where(d < 0, -n, n)
            d = np.abs(d)
        v = Exact(n, d)
        return v if output == "exact" else _finish(v, output, arg)

    route = {
        np.float32: "lattice32",
        np.float64: "lattice64",
        np.int32: "int32",
        np.int64: "int64",
        object: "integer",
    }[dtype]
    return Program(
        output, ("positive-" + route) if positive else route, ops, len(b.guards), run
    )


def prepare(
    expression: tree.Node,
    bindings: dict[str, Column],
    output: str = "exact",
    arg: Fraction | int | None = None,
    *,
    rows: int | None = None,
    device: screen.Device | None = None,
) -> Program:
    """Compile one typed expression over immutable independent binding rows."""
    if type(bindings) is not dict or any(
        type(k) is not str or not k or type(c) is not Column
        for k, c in bindings.items()
    ):
        raise ValueError("invalid bindings")
    cols = {k: _snapshot(c) for k, c in bindings.items()}
    if rows is None:
        rows = len(next(iter(cols.values())).values) if cols else 1
    if (
        type(rows) is not int
        or rows < 1
        or any(len(c.values) != rows for c in cols.values())
    ):
        raise ValueError("inconsistent batch")
    if type(output) is not str or output not in (
        "sign",
        "above",
        "rank",
        "top",
        "bottom",
        "binary32",
        "binary64",
        "exact",
    ):
        raise ValueError("unknown output")
    if output == "above":
        if type(arg) is not Fraction:
            raise ValueError("rational threshold")
    elif output in ("top", "bottom"):
        if type(arg) is not int or not 0 <= arg <= rows:
            raise ValueError("invalid cutoff")
    elif arg is not None:
        raise ValueError("unexpected argument")
    node = _SCHEMA.validate_python(sharing._data(expression), strict=True)
    if not sharing.same(node, expression):
        raise ValueError("invalid expression")
    node = _canonical(node)
    if device is not None:
        if (
            type(device) is not screen.Device
            or output != "binary32"
            or node.op not in ("squaredDistance", "populationVariance")
        ):
            raise ValueError("unsupported CUDA request")
        chosen = _specialized(node, cols, output, device)
        if chosen is None:
            raise ValueError("unsupported CUDA operands")
        return chosen
    single = (
        _direct(node, cols, output)
        or _short_product(node, cols, output)
        or _quotient(node, cols, output)
        or _literal_shift(node, cols, output)
        or _native(node, cols, output)
        or _specialized(node, cols, output)
    )
    if single is not None:
        return single
    builder = _Builder(cols)
    q = builder.lower(node)
    _check(builder, rows)
    return _emit(builder, q, rows, output, arg)


def _literal(x: Any, denominator: int) -> dict[str, Any]:
    """Decode original integer or IEEE storage without using the optimizer."""
    if isinstance(x, np.floating):
        small = x.dtype == np.float32
        width, mantissa, exponent = (32, 23, 8) if small else (64, 52, 11)
        word = int(x.view(np.uint32 if small else np.uint64))
        e = (word >> mantissa) & ((1 << exponent) - 1)
        if e == (1 << exponent) - 1:
            raise VerificationError("VR-OUTPUT nonfinite source")
        n = (word & ((1 << mantissa) - 1)) + ((1 << mantissa) if e else 0)
        if word >> (width - 1):
            n = -n
        power = max(e, 1) - ((1 << (exponent - 1)) - 1) - mantissa
        q = Fraction(n << max(power, 0), denominator << max(-power, 0))
    else:
        q = Fraction(int(x), denominator)
    return {
        "op": "literal",
        "value": {"numerator": q.numerator, "denominator": q.denominator},
    }


def _bind_row(
    expr: dict[str, Any],
    cols: dict[str, Column],
    i: int,
    local: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Close one source row before any rewrite. Respect map and zipWith scope."""
    op = expr["op"]
    if op in ("scalarInput", "vectorInput") and expr["binding"] not in local:
        col = cols.get(expr["binding"])
        if col is None or (op == "scalarInput") != (col.axis is None):
            raise VerificationError("VR-OUTPUT wrong source binding")
        if col.axis is None:
            return _literal(col.values[i], col.denominator)
        if tuple(expr["axis"]) != col.axis:
            raise VerificationError("VR-OUTPUT different coordinate order")
        return {
            "op": "tabulate",
            "axis": col.axis,
            "cells": [_literal(x, col.denominator) for x in col.values[i]],
        }
    result = expr.copy()
    for name, value in expr.items():
        if name == "cells":
            result[name] = [_bind_row(cell, cols, i, local) for cell in value]
        elif isinstance(value, dict) and "op" in value:
            bound = local
            if name == "body":
                bound = local.union(("x", "y") if op == "zipWith" else ("x",))
            result[name] = _bind_row(value, cols, i, bound)
    return result


def checked_run(
    expression: tree.Node,
    bindings: dict[str, Column],
    output: str,
    *,
    binary: Path,
    expected: _FileIdentity,
    rows: int | None = None,
) -> _Array:
    """Run one binary output and recheck every word against the original rows.

    The caller supplies the authenticated columns and checker identity. This
    lower-level entry makes no claim about authorization or device execution.
    """
    if output not in ("binary32", "binary64"):
        raise ValueError("expected binary output")
    width = 32 if output == "binary32" else 64
    if type(bindings) is not dict or any(
        type(v) is not Column for v in bindings.values()
    ):
        raise ValueError("invalid bindings")
    cols = {name: _snapshot(col) for name, col in bindings.items()}
    count = (
        rows
        if rows is not None
        else (len(next(iter(cols.values())).values) if cols else 1)
    )
    original = _SCHEMA.validate_python(sharing._data(expression), strict=True)
    source = original.model_dump(mode="json")
    # The reference has a private snapshot. The kernel receives its own copy.
    answer = prepare(original, cols, output, rows=count).run()
    kind = np.float32 if width == 32 else np.float64
    if (
        type(answer) is not np.ndarray
        or answer.dtype != kind
        or answer.shape != (count,)
    ):
        raise VerificationError("VR-OUTPUT incomplete native result")
    result = answer.copy()
    words = result.view(np.uint32 if width == 32 else np.uint64)
    for first in range(0, count, 64):
        fields = []
        answers = []
        for i in range(first, min(count, first + 64)):
            closed = _bind_row(source, cols, i)
            document = [{"version": 2, "expression": closed}, [], None]
            fields.append((str(i), (width, (False, document))))
            answers.append((str(i), (int(words[i]), None)))
        # Single-kernel audit. The Lean interpreter independently evaluates
        # each original document. Only the managed route owns two executions.
        checker.confirm("VR-WORDS", binary, expected, (fields, answers))
    return result
