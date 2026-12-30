"""Check exact Gram lowering, strict admission, ordering and integer overflow."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from fractions import Fraction

import numpy as np
import pytest
from numpy.typing import NDArray

from tests import _compiler as p
from tests import _sharing_cases
from tests._sharing_cases import SCOPE, call, pair, repeated
from viper import _portable_energy as energy
from viper import _portable_gram as gram
from viper import _portable_sharing as cs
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
        assert run.total() == sum(run())
        assert run() == tuple(
            sum(x * y for x, y in zip(rows[i], rows[j])) for i, j in pairs
        )


def _check_moments(request):
    """Compare every reduction with a centered exact rational reference."""
    ready = gram.prepare(request)
    assert ready is not None
    reference = cs.evaluate(request, cs.discover(request))
    assert ready.evaluate() == reference
    xs = [v for _, v in reference]
    total = sum(xs, Fraction())
    mean = total / len(xs)
    variance = sum((v - mean) ** 2 for v in xs) / len(xs)
    moments = ready.moments()
    assert moments.count == len(xs)
    assert moments.denominator == ready.denominator
    assert moments.total() == ready.total() == total
    assert moments.mean() == ready.mean() == mean
    assert moments.population_variance() == ready.population_variance() == variance
    return ready


def test_shared_denominator():
    """Keep odd denominators and weight repeated and reversed pairs separately."""
    x = p.mean("u", _sharing_cases.AX, (0, 1, 2))
    y = p.input("v", _sharing_cases.AX)
    fields = [
        ("a", p.dot(x, y)),
        ("b", p.dot(x, x)),
        ("c", p.dot(y, x)),
        ("d", p.dot(x, y)),
    ]
    item = call(5, fields, [("u", (4, 7, 9)), ("v", (16,))])
    ready = _check_moments(cs.Request(SCOPE, (item,), ("batch",)))
    assert ready.shift == 0 and ready.denominator == 9
    assert _check_moments(pair()).shift is None


def test_fused_order_and_cancellation():
    """Preserve low bits through signed cancellation and a large common offset."""
    data = np.array([[2**40, 1], [2**40, 2], [-(2**40), -1]], dtype="<f4")
    bank = _check_moments(_bank(data, [(0, 1), (0, 2), (0, 0), (1, 0), (0, 1)]))
    assert bank.shift and bank.moments().population_variance() > 0
    close = _check_moments(_bank(data, [(0, 0), (0, 1)]))
    assert close.moments().population_variance() == Fraction(1, 4)
    assert len({float(x) for _, x in close.evaluate()}) == 1
    single = _check_moments(_bank(data, [(0, 0)]))
    assert single.moments().population_variance() == 0


def test_plane_sum_overflow():
    """Repeat an exact 2^53 entry until its signed subtotal would overflow."""
    b = 1 << 26
    for count in (1023, 1024, 1025):
        for sign in (-1, 1):
            k, bound, run = gram._compile(
                ((b, b), (sign * b, sign * b)), ((0, 1),) * count
            )
            assert k == 0 and bound == 2**53
            assert run.total() == sign * count * 2**53
            assert sum(run.stream()) == run.total()
    # A count guard is needed for split planes as well.
    row = (2**47, 2**47)
    k, _, run = gram._compile((row,), ((0, 0),) * 65537)
    assert k and run.total() == 65537 * 2**95


def test_fused_no_materialization(monkeypatch):
    """Linear summaries bypass individual reconstruction and all skip evaluate."""
    data = np.array([[2**39, 3], [-7, 2**38], [1, 2]], dtype="<f4")
    ready = gram.prepare(_bank(data, [(0, 1), (0, 0), (1, 0), (2, 2)]))
    assert ready is not None and ready.shift
    expected = ready.moments()

    def fail(*args):
        raise AssertionError("unexpected per-pair materialization")

    monkeypatch.setattr(gram.Gram, "evaluate", fail)
    monkeypatch.setattr(gram._Kernel, "__call__", fail)
    assert ready.moments() == expected
    linear = replace(ready, numerators=replace(ready.numerators, stream=fail))
    assert linear.total() == expected.total()
    assert linear.mean() == expected.mean()


def test_shared_extremes():
    """Exercise the unbounded route and reject a request with no observations."""
    data = np.array([[2**127, 2**-149], [2**-149, -(2**127)]], dtype="<f4")
    ready = _check_moments(_bank(data, [(0, 0), (1, 1), (1, 0)]))
    assert ready.shift is None
    with pytest.raises(VerificationError, match="VR-USE"):
        gram.prepare(cs.Request(SCOPE, (), ()))


def test_complete_pair_identity(monkeypatch):
    """Select the identity only for a certified complete unordered panel."""
    choices = []
    original = gram._pair_total

    def observe(*args):
        result = original(*args)
        choices.append(result is not None)
        return result

    monkeypatch.setattr(gram, "_pair_total", observe)
    full = ((2, 1), (0, 2), (1, 0))
    small = ((3, 1), (2, 7), (-1, 4))
    wide = ((2**40, 3), (-(2**40), 5), (2**39, -1))
    for rows, pairs, use in [
        (small, full, True),
        (wide, full, True),
        (wide + ((7, 5),), ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (1, 0)), False),
        (small, ((0, 1), (0, 2), (0, 0)), False),
        # Each individual row qualifies. Their sum violates the norm guard.
        (((2**26,), (2**26,)), ((0, 1),), True),
        (((1 << 127, 1), (-(1 << 127), 3)), ((0, 1),), True),
    ]:
        choices.clear()
        _, _, run = gram._compile(rows, pairs)
        assert choices == [use]
        expected = sum(sum(a * b for a, b in zip(rows[i], rows[j])) for i, j in pairs)
        assert run.total() == sum(run()) == expected


def test_complete_pair_statistics():
    """Check every requested summary on the same authenticated full panel."""
    data = np.array([[2**40, 3], [-(2**40), 5], [2**39, -1]], dtype="<f4")
    bank = _check_moments(_bank(data, [(2, 1), (0, 2), (1, 0)]))
    assert bank.shift and bank.mean() == bank.moments().mean()


def _adaptive_rows():
    """Make full-width high and low planes unsafe, with one odd coordinate."""
    v = (9 << 45) + (10 << 20)
    return tuple(
        tuple((-1) ** (i + j) * (v + int(i == j == 0)) for j in range(128))
        for i in range(4)
    )


def test_adaptive_prices():
    """Reprice the same inventory and verify every pair for every winner."""
    rows = _adaptive_rows()
    full = ((3, 0), (0, 1), (0, 2), (2, 1), (3, 1), (2, 3))
    for pairs in (full, full[:-1] + ((1, 0), (2, 2), (0, 1))):
        target = tuple(
            sum(a * b for a, b in zip(rows[i], rows[j], strict=True)) for i, j in pairs
        )
        inventory = None
        for name, price in [
            ("columns", gram.Prices(regroup=0)),
            ("tiles", gram.Prices()),
            ("radix", gram.Prices(launch=10**12)),
            ("integer", gram.Prices(0, 0, 0, 0, 0, 0)),
        ]:
            _, _, run = gram._compile(rows, pairs, price)
            d = run.decision
            assert d is not None
            assert d.winner == d.costs.index(min(d.costs))
            assert d.options[d.winner][0] == name
            if inventory is None:
                inventory = d.options
            assert d.options == inventory
            assert all(b.bound <= 2**53 for _, bs in inventory for b in bs)
            assert run() == target and run.total() == sum(target)


@pytest.mark.parametrize("price", [-1, 0.5, True])
def test_adaptive_price_domain(price):
    """Reject prices outside the nonnegative integer model."""
    with pytest.raises(ValueError):
        gram.Prices(gather=price)


def test_adaptive_cliff():
    """Keep the seeded 128-row panel native when one coordinate needs four bits."""
    data = np.random.default_rng(241717).standard_normal((128, 2000)).astype("<f4")
    z = (data.astype("f8") * 2**44).astype("i8")
    assert np.argwhere(z % 16).tolist() == [[112, 272]]
    pairs = tuple((i, j) for i in range(128) for j in range(i + 1, 128))
    rows = tuple(map(tuple, z.tolist()))
    _, bound, run = gram._compile(rows, pairs)
    assert bound is not None and bound <= 2**53
    d = run.decision
    assert d is not None
    name, groups = d.options[d.winner]
    assert name == "tiles"
    assert [b.width for b in groups] == [1000, 1000]
    groups = dict(d.options)["columns"]
    assert [(b.width, b.removed) for b in groups] == [(1999, 4), (1, 0)]
    result = run()
    assert run.total() == sum(result)
    for entry in ((0, 1), (0, 112), (112, 127), (126, 127)):
        i, j = entry
        assert result[pairs.index(entry)] == sum(
            a * b for a, b in zip(rows[i], rows[j], strict=True)
        )


def test_adaptive_variance():
    """Reconstruct each dot before squaring, including both cross terms."""
    data = np.full((4, 128), (9 << 45) + (1 << 25), dtype="<f4")
    data[0, 0] = 1
    data[1, 1::2] *= -1
    bank = _check_moments(_bank(data, [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)]))
    d = bank.numerators.decision
    assert d is not None and d.options[d.winner][0] in ("columns", "tiles")


def test_adaptive_wide_total():
    """A large column sum may require a wider energy than the source rows."""
    rows = ((2**26,),) * 48
    pairs = tuple((i, j) for i in range(48) for j in range(i + 1, 48))
    _, _, run = gram._compile(rows, pairs)
    assert run.total() == len(pairs) * 2**52 == sum(run())
    d = run.decision
    assert d is not None and d.options[d.winner][1][0].wide_total


def test_energy_general():
    """Cross-check independent shapes, signs, batch tails, and arbitrary bit widths."""
    if energy._LIB is None:
        pytest.skip("optional energy kernel is absent")
    rng = np.random.default_rng(97531)
    cases: list[NDArray[np.int64]] = [
        np.zeros((7, 3, 5), dtype=np.int64),
        np.array([-(1 << 31), (1 << 31) - 1, -(1 << 45)], dtype=np.int64),
        np.full(17, (1 << 61) + 1, dtype=np.int64),
        np.full(65538, (1 << 24) - 1, dtype=np.int64),
    ]
    for bits in (8, 24, 32, 41, 49, 55):
        a = rng.integers(-(1 << bits), 1 << bits, (9, 73), dtype=np.int64)
        cases.extend((a, a[::-2, ::3], a.T))
    modes = set()
    for data in cases:
        expected = sum(int(v) ** 2 for v in data.flat)
        for native, fold in ((1, 4), (0, 0), (1, 10**8)):
            plan = energy.prepare(data, native, fold)
            assert plan is not None
            modes.add(plan.mode)
            assert plan.run() == expected
            assert plan.batch * plan.digit**2 < 1 << 64
            assert expected <= plan.bound < 1 << 128
            assert min(plan.costs, key=lambda t: t[1])[0] == plan.mode
    assert modes == {"compact", "fused"}


def test_energy_guards():
    """Refuse a narrowing cast or an accumulator without a sufficient bound."""
    # Exercise both invalid magnitudes and non-integer storage.
    invalid: tuple[np.ndarray, ...] = (
        np.array([], dtype=np.int64),
        np.array([-(1 << 63)], dtype=np.int64),
        np.array([1 << 62], dtype=np.int64),
        np.full(64, 1 << 61, dtype=np.int64),
        np.array([2.5]),
    )
    for a in invalid:
        assert energy.prepare(a, 1, 4) is None


def test_energy_frozen():
    """The prepared operands survive mutation and concurrent evaluations."""
    if energy._LIB is None:
        pytest.skip("optional energy kernel is absent")
    data = np.arange(-30001, 30000, dtype=np.int64)
    expected = sum(v * v for v in data.tolist())
    plan = energy.prepare(data, 1, 4)
    assert plan is not None
    data.fill(0)
    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(lambda _: plan.run(), range(24))) == [expected] * 24


def test_energy_dispatch(monkeypatch):
    """Keep failures, repeated outputs and the unaccelerated route observable."""
    rng = np.random.default_rng(314159)
    a = rng.integers(-(2**23), 2**23, (11, 317), dtype=np.int64)
    a <<= rng.integers(0, 16, size=a.shape, dtype=np.int64)
    rows = tuple(map(tuple, a.tolist()))
    full = tuple((j, i) for i in range(11) for j in range(i + 1, 11))
    zero_prices = gram.Prices(0, 0, 0, 0, 0, 0)
    for pairs in (full, full[:-1] + (full[0],), full[:-1] + ((2, 2),), full[:2]):
        _, _, run = gram._compile(rows, pairs)
        exact = tuple(
            sum(x * y for x, y in zip(rows[i], rows[j], strict=True)) for i, j in pairs
        )
        assert run() == exact and run.total() == sum(exact)
        if pairs == full and energy._LIB is not None:
            assert run.energies is not None
            assert tuple(e.mode for e in run.energies) == ("compact", "fused")
            assert (
                run.reduction_costs and run.reduction_costs[1] < run.reduction_costs[0]
            )
            # A zero-price tie retains the original reduction.
            _, _, tied = gram._compile(rows, pairs, zero_prices)
            assert tied.reduction_costs == (0, 0) and tied.energies is None
            assert tied.total() == sum(exact)
        else:
            assert run.energies is None
        with monkeypatch.context() as m:
            m.setattr(energy, "_LIB", None)
            # Without the kernel there is no second implementation to price.
            for prices in (gram.Prices(), zero_prices):
                _, _, reference = gram._compile(rows, pairs, prices)
                assert reference.reduction_costs is None
                assert reference.energies is None
                assert reference.total() == sum(exact)


def test_energy_difference():
    """Pair unrelated shapes, retain signs, and propagate an ineligible operand."""
    a = np.array([-1, 2, 3], dtype=np.int64)
    b = np.full((17, 19), (1 << 40) + 3, dtype=np.int64)
    bad = np.full(64, 1 << 61, dtype=np.int64)
    assert energy.difference(a, bad, 1, 4) is None
    if energy._LIB is None:
        pytest.skip("optional energy kernel is absent")
    pair = energy.difference(a, b, 1, 4)
    assert pair is not None
    left, right, delta = pair
    expected = 14 - 17 * 19 * ((1 << 40) + 3) ** 2
    a.fill(0)
    b.fill(0)
    assert delta() == expected == left.run() - right.run()


def _mean_reference(data):
    """Independently sum every dyadic pair with Python integer ratios."""
    scale = max(float(x).as_integer_ratio()[1] for x in data.flat)
    rows = [[int(float(x) * scale) for x in row] for row in data]
    n = len(rows)
    result = sum(
        sum(a * b for a, b in zip(rows[i], rows[j], strict=True))
        for i in range(n)
        for j in range(i)
    )
    return Fraction(result, scale**2 * (n * (n - 1) // 2))


def test_direct_words():
    """Exercise zeros, subnormals, positive shifts, cancellation and striding."""
    if energy._LIB is None:
        pytest.skip("optional energy kernel is absent")
    rng = np.random.default_rng(91728)
    for x in (
        np.array([[0.0, -0.0], [-0.0, 0.0], [0.0, 0.0]], dtype="f4"),
        np.array([[1, 0x807FFFFF], [0x00800000, 0x80000001], [7, 0]], dtype="u4").view(
            "f4"
        ),
        np.array([[0x7F7FFFFF], [0xFF7FFFFF]], dtype="u4").view("f4"),
        rng.standard_normal((7, 79)).astype("f4")[::-2, ::3],
        rng.standard_normal((19, 211)).astype("f4"),
    ):
        target = _mean_reference(x)
        for uses, mode in ((1, "prefix"), (1000, "packed")):
            plan = energy.prepare32(x.view("u4"), uses)
            assert plan and plan.mode == mode
            assert min(plan.costs, key=lambda item: item[1])[0] == mode
            assert plan.run() == target


def test_direct_admission(monkeypatch):
    """Reordering rows is legal only after validating the full pair cover."""
    data = np.random.default_rng(1847).standard_normal((5, 11)).astype("f4")
    pairs = [(j, i) for i in range(5) for j in range(i + 1, 5)][::-1]
    request = _bank(data, pairs)
    target = _mean_reference(data)
    broken = replace(request.calls[0], projection=b"{}")
    with pytest.raises(VerificationError):
        gram.prepare_mean(replace(request, calls=(broken,)))
    assert gram.prepare_mean(repeated()) is None
    if energy._LIB is not None:

        def fail(*args):
            raise AssertionError("a scalar-only reduction built a panel")

        with monkeypatch.context() as m:
            m.setattr(gram, "_full", fail)
            for uses in (1, 1000):
                plan = gram.prepare_mean(request, uses=uses)
                assert plan and plan.run() == target
    with monkeypatch.context() as m:
        m.setattr(energy, "_LIB", None)
        fallback = gram.prepare_mean(request)
        assert fallback and fallback.mode == "panel" and fallback.run() == target


def test_direct_fallback():
    """Preserve repeated and missing pairs, self-dots and the full exponent range."""
    data = np.array([[1, 2], [3, 4], [-2, 0]], dtype="f4")
    full = [(0, 1), (2, 0), (1, 2)]
    for req in (
        _bank(data, [(0, 1), (1, 0), (2, 0)]),
        _bank(data, [(0, 1), (2, 0), (1, 1)]),
        _bank(data, full[:-1]),
        _bank(np.array([[2**-149, 0], [1, -1], [0, -(2**127)]], dtype="f4"), full),
        pair(),
    ):
        expected = gram.prepare(req)
        plan = gram.prepare_mean(req)
        assert expected and plan and plan.mode == "panel"
        assert plan.run() == expected.mean()


def test_direct_reuse():
    """Cache work estimates without retaining data or trusting a previous span."""
    if energy._LIB is None:
        pytest.skip("optional energy kernel is absent")
    a = np.arange(1, 121, dtype="f4").reshape(10, 12)
    for uses in (1, 1000):
        x = a.copy()
        first = energy.prepare32(x.view("u4"), uses)
        assert first
        x *= -2
        second = energy.prepare32(x.view("u4"), uses)
        assert second and second.costs is first.costs
        assert second.run() == 4 * first.run() == _mean_reference(x)
        x[0, 1] = np.inf
        with pytest.raises(VerificationError, match="binary32"):
            energy.prepare32(x.view("u4"), uses)
        x[0, 2] = np.nan
        with pytest.raises(VerificationError, match="binary32"):
            energy.prepare32(x.view("u4"), uses)
        with ThreadPoolExecutor(4) as pool:
            assert (
                list(pool.map(lambda _: first.run(), range(12)))
                == [_mean_reference(a)] * 12
            )
    for invalid in (0, -1, True):
        with pytest.raises(ValueError, match="positive"):
            energy.prepare32(a.view("u4"), invalid)
