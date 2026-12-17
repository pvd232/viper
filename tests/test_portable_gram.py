"""Check exact Gram lowering, strict admission, ordering and integer overflow."""

from dataclasses import replace
from fractions import Fraction

import numpy as np
import pytest

from tests import _sharing_cases
from tests._sharing_cases import SCOPE, call, pair, repeated
from viper import _portable_gram as gram
from viper import _portable_sharing as cs
from viper import portable as p
from viper.evidence import VerificationError

_setup = _sharing_cases.sharing_environment


def _bank(data, pairs):
    """Request plain dots by role with the supplied output order."""
    axis = tuple(f"x{i}" for i in range(data.shape[1]))
    roles = tuple(dict.fromkeys(i for t in pairs for i in t))
    vectors = {i: p.input(f"r{i}", axis) for i in roles}
    fields = [
        (f"s{n}", p.dot(vectors[i], vectors[j])) for n, (i, j) in enumerate(pairs)
    ]
    bindings = [(f"r{i}", (i + 1,)) for i in roles]
    item = call(
        7, fields, bindings, axis=axis, rows=data, labels=tuple(range(1, len(data) + 1))
    )
    return cs.Request(SCOPE, (item,), ("bank",))


def test_gram_request():
    """Cross-check means, source reuse, reversed pairs and duplicate roots."""
    data = np.array([[1, -2, 3], [-1, 2, 5], [4, 8, -3]], dtype="<f4")
    requests = [pair(), _bank(data, [(2, 0), (1, 1), (0, 2), (2, 0), (1, 2)])]
    for request, shift in zip(requests, (None, 0), strict=True):
        ready = gram.prepare(request)
        assert ready is not None and ready.shift == shift
        assert ready.evaluate() == cs.evaluate(request, cs.discover(request))
    assert gram.prepare(repeated()) is None


def test_gram_authentication():
    """Reject corrupted projection before numerical work, even for a nonmatch."""
    for request in (pair(), repeated()):
        bad = (replace(request.calls[0], projection=b"{}"), *request.calls[1:])
        with pytest.raises(VerificationError):
            gram.prepare(replace(request, calls=bad))


def test_gram_all_entries():
    """Include diagonal, lower triangle and duplicate roots at full bank width."""
    data = np.random.default_rng(241717).standard_normal((19, 2000)).astype("<f4")
    pairs = [(i, j) for i in range(18, -1, -1) for j in range(19)]
    request = _bank(data, pairs)
    ready = gram.prepare(request)
    assert ready is not None and ready.shift and ready.norm_bound is not None
    assert ready.norm_bound <= 2**53
    # Independent reference via binary32 integer ratios and Python accumulation.
    scale = max(float(v).as_integer_ratio()[1] for v in data.flat)
    rows = [[int(float(v) * scale) for v in row] for row in data]
    expected = tuple(
        Fraction(sum(a * b for a, b in zip(rows[i], rows[j])), scale**2)
        for i, j in pairs
    )
    data.fill(0)
    first = ready.evaluate()
    assert tuple(x for _, x in first) == expected
    assert [a.name for a, _ in first] == [f"s{i}" for i in range(361)]
    assert ready.evaluate() == first


def test_gram_boundaries():
    """Accept equality at 2^53 and reject overflows before narrowing."""
    b = 1 << 26
    for row, route in [
        ((b, b), "direct"),
        ((b, b, 1), "split"),
        ((-(1 << 40), 1, 2**40 - 1), "split"),
        (((1 << 61) - 1, (1 << 31) - 1, 1), "fallback"),
        ((1 << 127, 1), "fallback"),
    ]:
        k, bound, run = gram._compile((row,), ((0, 0),))
        assert run() == (sum(v * v for v in row),)
        assert ("fallback" if k is None else "split" if k else "direct") == route
        assert bound is None or bound <= 2**53


def test_gram_sparse():
    """Keep small demand linear and test a norm whose naive int64 sum wraps."""
    rows = tuple((i, 1) for i in range(12))
    k, _, run = gram._compile(rows, ((11, 1), (5, 5)))
    assert k is None and run() == (12, 26)
    a = np.full((1, 4096), 1 << 26, dtype=np.int64)
    assert gram._norm(a, 1 << 26) == 1 << 64


def test_gram_randomized():
    """Exercise negative rounding ties, alternative radices and mixed magnitudes."""
    rng = np.random.default_rng(932)
    pairs = tuple((i, j) for i in range(5) for j in range(5))
    for bits in (5, 23, 26, 32, 38, 43, 46, 49, 55, 61):
        rows = tuple(
            tuple(r)
            for r in rng.integers(
                -(1 << bits), 1 << bits, (5, 127), dtype=np.int64
            ).tolist()
        )
        _, _, run = gram._compile(rows, pairs)
        assert run() == tuple(
            sum(x * y for x, y in zip(rows[i], rows[j])) for i, j in pairs
        )
