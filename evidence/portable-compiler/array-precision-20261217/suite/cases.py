"""Generate deterministic expressions and matched-width NumPy controls."""

import hashlib
import json
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import numpy as np

from viper import _portable_columns as c
from viper import _portable_tree as t
from viper._portable_types import Rational


def lit(n, d=1):
    """Build a rational literal."""
    return t.Constant(value=Rational(numerator=n, denominator=d))


def op(k, a, b):
    """Combine two nodes with a binary operation."""
    return t.Binary(op=k, left=a, right=b)


def power(x, n):
    """Raise one node to an integer exponent."""
    return t.Power(base=x, exponent=n)


def red(k, x):
    """Reduce a collection."""
    return t.Reduce(op=k, source=x)


def coord(x):
    """Expose coordinates as a collection."""
    return t.Coordinates(vector=x)


def scal(k):
    """Bind a scalar input."""
    return t.ScalarInput(binding=k)


def vec(k, ax):
    """Bind the named axis of a vector."""
    return t.VectorInput(binding=k, axis=ax)


def sqdist(x, y):
    """Compute squared distance using einsum."""
    d = x - y
    return np.einsum("ij,ij->i", d, d)


def muldiff(x, y):
    """Compute squared distance using vecdot."""
    d = x - y
    return np.vecdot(d, d)


@dataclass
class Case:
    """Pair one expression with its columns and control implementations."""

    name: str
    family: str
    size: str
    expr: object
    data: dict
    output: str
    alternatives: dict
    arg: object = None
    scale: int = 1

    @property
    def n(self):
        """Count independent rows."""
        return len(next(iter(self.data.values())))

    @property
    def dtype(self):
        """Read the input width."""
        return next(iter(self.data.values())).dtype

    def columns(self):
        """Bind the original arrays without changing precision."""
        return {
            k: c.Column(a, self.scale, axis_for(a.shape[-1]) if a.ndim == 2 else None)
            for k, a in self.data.items()
        }

    def control(self, method=None, copy=False):
        """Bind one NumPy implementation to the same inputs."""
        vs = list(self.data.values())
        if copy:
            vs = [v.copy() for v in vs]
        f = self.alternatives[method or next(iter(self.alternatives))]
        return partial(f, *vs)


def axis_for(n):
    """Assign deterministic names to vector coordinates."""
    return tuple(f"c{i}" for i in range(n))


def candidates(fn):
    """Normalize single and multiple controls to named callables."""
    return fn if isinstance(fn, dict) else {"ufunc": fn}


def _freeze(seed, kind, index, *arrays):
    """Pin two tail draws to the retained Mac words and require full input hashes."""
    hashes = json.loads(Path(__file__).with_name("inputs.json").read_text())
    for i, a in enumerate(arrays, start=index):
        key = f"{seed}_{kind.__name__}_{i}"
        # The two libm implementations differ by one bit on these normal draws.
        if i == 3 and kind is np.float64:
            if seed == 8101:
                a.view(np.uint64).flat[215532] = 0xC00F1C4BE480080E
            elif seed == 8103:
                a.view(np.uint64).flat[13157] = 0x400F0630A32D0FCD
        if hashlib.sha256(a.tobytes()).hexdigest() != hashes[key]:
            raise ValueError(f"fixture mismatch for {key}")


def create(seed, shape, kind, grid=False):
    """Yield the expression inventory for this input distribution."""
    n, r, w = {
        "small": (256, 16, 17),
        "middle": (4096, 64, 127),
        "large": (65536, 256, 1024),
    }[shape]
    rng = np.random.default_rng(seed + 100 * w + kind(0).itemsize + int(grid) * 347)
    isint = np.dtype(kind).kind == "i"
    wide = np.dtype(kind).itemsize == 8
    if isint:
        a, b, d = [rng.integers(-500, 501, n, dtype=kind) for _ in range(3)]
        b[b == 0] = 1
        if wide:
            a *= 10000000
        A, B = [rng.integers(-500, 501, (r, w), dtype=kind) for _ in range(2)]
        if wide:
            A *= 10000
            B *= 10000
    elif grid:
        a, b, d = [rng.integers(-31, 32, n).astype(kind) / kind(8) for _ in range(3)]
        b[b == 0] = kind(0.125)
        A, B = [rng.integers(-31, 32, (r, w)).astype(kind) / kind(8) for _ in range(2)]
    else:
        a, b, d = [rng.normal(size=n).astype(kind) for _ in range(3)]
        b[b == 0] = 1
        A, B = [rng.normal(size=(r, w)).astype(kind) for _ in range(2)]
    b[a == -b] = kind(4.5) if not isint else kind(600)
    if shape == "large" and not grid and not isint:
        _freeze(seed, kind, 0, a, b, d, A, B)
    x, y, z = map(scal, "abc")
    ax = axis_for(w)
    U, V = vec("a", ax), vec("b", ax)
    us = coord(U)
    out = "exact" if isint else ("binary64" if wide else "binary32")
    family = "integer" if isint else "grid" if grid else "normal"

    def make(nm, node, data, fn, output=out, grp=family, arg=None, scale=1):
        return Case(
            nm,
            grp,
            shape,
            node,
            dict(zip("abc", data)),
            output,
            candidates(fn),
            arg,
            scale,
        )

    for name, fn in [
        ("add", np.add),
        ("sub", np.subtract),
        ("mul", np.multiply),
        ("div", np.divide),
    ]:
        if name == "div" and isint:
            continue
        yield make(name, op(name, x, y), [a, b], fn)
    affine = op("add", op("mul", x, y), z)
    yield make("affine", affine, [a, b, d], lambda x, y, z: x * y + z)
    fact = op("add", op("mul", x, y), op("mul", x, z))
    yield make(
        "factor",
        fact,
        [a, b, d],
        {
            "factored": lambda x, y, z: x * (y + z),
            "literal": lambda x, y, z: x * y + x * z,
        },
    )
    if not isint:
        yield make(
            "ratio",
            op("div", affine, op("add", x, y)),
            [a, b, d],
            lambda x, y, z: (x * y + z) / (x + y),
        )
        yield make("square", power(x, 2), [a], np.square)
        yield make("reciprocal", power(x, -1), [b], np.reciprocal)
        yield make(
            "cube",
            power(x, 3),
            [a],
            {"multiply": lambda x: x * x * x, "power": lambda x: np.power(x, 3)},
        )
        yield make(
            "literal_shift", op("add", x, lit(1, 3)), [a], lambda x: x + kind(1 / 3)
        )
        yield make(
            "self_ratio",
            op("div", x, x),
            [b],
            {"simplified": lambda x: np.ones_like(x)},
        )
        yield make(
            "coordinate",
            t.Coordinate(vector=U, name=ax[w // 2]),
            [A],
            lambda x: x[:, w // 2].copy(),
        )
        yield make("count", red("count", us), [A], lambda x: np.full(len(x), w, kind))
        yield make(
            "mean",
            red("mean", us),
            [A],
            {
                "mean": lambda x: np.mean(x, axis=1),
                "sum/divide": lambda x: x.sum(1) / kind(w),
            },
        )
        yield make(
            "variance",
            red("populationVariance", us),
            [A],
            {
                "var": lambda x: np.var(x, axis=1),
                "center-dot": lambda x: sqdist(x, x.mean(1, keepdims=True)) / kind(w),
            },
        )
        v = rng.uniform(0.875, 1.125, (r, 8)).astype(kind)
        if shape == "large" and not grid:
            _freeze(seed, kind, 5, v)
        yield make(
            "product8",
            red("product", coord(vec("a", axis_for(8)))),
            [v],
            lambda x: np.prod(x, axis=1),
        )
    sum_inputs = A * 1024 if isint and wide and w < 1024 else A
    yield make(
        "sum",
        red("sum", us),
        [sum_inputs],
        {
            "reduce": lambda x: np.add.reduce(x, axis=1, dtype=kind),
            "einsum": lambda x: np.einsum("ij->i", x),
        },
    )
    dot = op("dot", U, V)
    yield make(
        "dot",
        dot,
        [A, B],
        {
            "einsum": lambda x, y: np.einsum("ij,ij->i", x, y),
            "vecdot": np.vecdot,
            "matmul": lambda x, y: (x[:, None, :] @ y[:, :, None]).reshape(-1),
        },
    )
    yield make(
        "distance",
        op("squaredDistance", U, V),
        [A, B],
        {"diff-einsum": sqdist, "diff-vecdot": muldiff},
    )
