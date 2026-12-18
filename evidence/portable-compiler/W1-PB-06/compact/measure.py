"""Compare changing v1 expressions on the same authorized binary32 source."""

import json, sys, platform, hashlib
from statistics import median
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from time import perf_counter_ns as clock
import numpy as np
from tests.test_portable_gram import _bank
from viper import _portable_bank as auth, _portable_gram as gram
from viper import portable as p
from viper._portable_plan import Formula

x = np.random.default_rng(241717).standard_normal((19, 2000)).astype("f4")
# Each round connects every new vertex to an earlier one. The selectors,
# archive, checker and first-use order stay fixed, while the edges change.
edges = [[(max(0, i - k), i) for i in range(1, len(x))] for k in range(1, 9)]
bank = _bank(x, [edge for group in edges for edge in group])
c = bank.calls[0]
width = len(edges[0])
requests = [
    replace(bank, calls=(replace(c, fields=c.fields[j * width : (j + 1) * width]),))
    for j in range(8)
]
scale = max(float(v).as_integer_ratio()[1] for v in x.flat)
z = [[int(float(v) * scale) for v in row] for row in x]
expected = tuple(
    Fraction(sum(a * b for a, b in zip(z[i], z[j], strict=True)), scale**2)
    for group in edges
    for i, j in group
)
assert (
    len(set(tuple(expected[i : i + width]) for i in range(0, len(expected), width)))
    == 8
)


# Issuance and the archive fixture are identical for both versions.
root, give = auth.issue(c.pin, c.artifact)
packet = give(tuple(q for _, q in c.bindings))


def demand(f):
    return auth.Demand(c.ordinal, c.pin.pin, root, f, c.bindings)


fields = tuple(r.calls[0].fields for r in requests)
tasks = tuple(demand(fs) for fs in fields)
union = demand(c.fields)


def open_one(task):
    return gram.prepare_bank(bank.scope, (task,), bank.batches, (packet,))


def separate():
    return tuple(v for t in tasks for _, v in open_one(t).evaluate())


def combined():
    return tuple(v for _, v in open_one(union).evaluate())


def sample(fn, count, oracle=None, inner=1):
    times = []
    for _ in range(count):
        t = clock()
        for _ in range(inner):
            y = fn()
        times.append(round((clock() - t) / inner))
        if oracle is not None:
            assert y == oracle
    return times


def digest(y):
    return hashlib.sha256(str(y).encode()).hexdigest()


times = {}
report = dict(
    digest=digest(expected),
    answers=len(expected),
    machine=platform.machine(),
    python=platform.python_version(),
    numpy=np.__version__,
    ns=times,
)


def finish():
    print(
        "Median ms",
        {k: round(median(v) / 1e6, 6) for k, v in times.items()},
        flush=True,
    )
    Path(sys.argv[1]).write_text(json.dumps(report, separators=(",", ":")) + "\n")


from viper import _portable_resident as resident, _portable_energy as energy

args = (bank.scope, (tasks[0],), bank.batches, (packet,))
s = bank.scope


def rebuild():
    axis = c.pin.pin.axis
    return tuple(
        tuple(
            Formula(
                name=f.name,
                expression=p.dot(p.input(f"r{i}", axis), p.input(f"r{j}", axis)),
            )
            for (i, j), f in zip(es, fs, strict=True)
        )
        for es, fs in zip(edges, fields, strict=True)
    )


if sys.argv[1] == "baseline.json":
    with resident.session(*args) as run:

        def hot():
            return tuple(v for fs in fields for _, v in run(s, (fs,)))

        times["resident"] = sample(hot, 11, expected, 4)
        times["resident_group"] = sample(
            lambda: tuple(v for _, v in run(s, (c.fields,))), 11, expected, 4
        )
        times["rebuild"] = sample(
            lambda: tuple(v for fs in rebuild() for _, v in run(s, (fs,))), 5, expected
        )
    finish()
    sys.exit(0)

assert energy._LIB is not None


def compact():
    return tuple(
        tuple(
            resident.Dot(f.name, f"r{i}", f"r{j}")
            for f, (i, j) in zip(fs, es, strict=True)
        )
        for fs, es in zip(fields, edges, strict=True)
    )


asks = compact()
all_fields = tuple(f for group in asks for f in group)


def cold():
    with resident.compiler(*args) as lower:
        return tuple(v for fs in compact() for _, v in lower(s, (fs,)).evaluate(s))


times["cold"] = sample(cold, 7, expected)
with resident.compiler(*args) as lower:

    def compile_all():
        return tuple(lower(s, (fs,)) for fs in asks)

    plans = compile_all()
    grouped = lower(s, (all_fields,))

    def typed():
        return tuple(v for fs in fields for _, v in lower(s, (fs,)).evaluate(s))

    def addresses():
        return tuple(v for plan in plans for _, v in plan.evaluate(s))

    def replay():
        return tuple(v for plan in plans for v in plan.values(s))

    def changing():
        return tuple(v for fs in compact() for _, v in lower(s, (fs,)).evaluate(s))

    def dynamic():
        return tuple(v for fs in compact() for v in lower(s, (fs,)).values(s))

    assert addresses() == replay() == typed() == changing() == dynamic() == expected
    assert [(a.field, a.name) for a, _ in grouped.evaluate(s)] == list(
        enumerate(f.name for f in c.fields)
    )
    times["compile"] = sample(compile_all, 15, None, 10)
    for name, fn in [
        ("typed", typed),
        ("changed", changing),
        ("new_values", dynamic),
        ("addressed", addresses),
        ("ordered", replay),
        ("grouped", lambda: grouped.values(s)),
        ("grouped_addr", lambda: tuple(v for _, v in grouped.evaluate(s))),
    ]:
        times[name] = sample(fn, 15, expected, 10)

    def separate_shared():
        return tuple(plan.shared(s) for plan in plans)

    def grouped_shared():
        return grouped.shared(s)

    def recover(blocks):
        return tuple(Fraction(a, b.denominator) for b in blocks for a in b.numerators)

    saved = separate_shared()
    block = grouped_shared()
    assert recover(saved) == recover([block]) == expected
    assert block.denominator == scale**2
    times["shared"] = sample(separate_shared, 15, saved, 15)
    times["shared_group"] = sample(grouped_shared, 15, block, 15)

    # Benchmark 128 unrelated requests with names, diagonals and reversals.
    queries = np.random.default_rng(727).integers(0, 19, size=(128, 18, 2)).tolist()
    oracle = [
        [
            Fraction(sum(a * b for a, b in zip(z[i], z[j], strict=True)), scale**2)
            for j in range(19)
        ]
        for i in range(19)
    ]
    latency = []
    values = []
    for q in queries:
        t = clock()
        fs = tuple(
            resident.Dot(f"q{i}", f"r{a}", f"r{b}") for i, (a, b) in enumerate(q)
        )
        got = lower(s, (fs,)).evaluate(s)
        latency.append(clock() - t)
        assert [v for _, v in got] == [oracle[i][j] for i, j in q]
        assert [a.name for a, _ in got] == [f"q{i}" for i in range(len(q))]
        values.extend(v for _, v in got)
    report.update(ordered=digest(tuple(values)), distinct=len(queries), latency=latency)
    print(
        "128 new sets median / p95 us",
        median(latency) / 1000,
        sorted(latency)[121] / 1000,
        flush=True,
    )
xx = x.astype("f8")
ix = np.asarray([edge for group in edges for edge in group], dtype=np.intp).T.copy()
groups = [np.asarray(es, dtype=np.intp).T.copy() for es in edges]


def n64():
    return (xx @ xx.T)[ix[0], ix[1]]


def n32():
    return (x @ x.T)[ix[0], ix[1]]


def eight64():
    return tuple((xx @ xx.T)[i, j] for i, j in groups)


def scalar64():
    return [np.dot(xx[i], xx[j]) for es in edges for i, j in es]


# Exploit this synthetic query pattern as a stronger NumPy control.
# A prefix uses row 0, and the other edges are views at lag k.
def lags(rows):
    return tuple(
        (rows[1:k] @ rows[0], np.vecdot(rows[:-k], rows[k:])) for k in range(1, 9)
    )


assert np.allclose(
    np.concatenate([a for pair in lags(xx) for a in pair]),
    n64(),
    rtol=1e-10,
    atol=1e-10,
)
assert np.array_equal(np.concatenate(eight64()), n64())
for k, fn in [
    ("numpy64", n64),
    ("numpy32", n32),
    ("numpy_eight", eight64),
    ("scalar64", scalar64),
    ("lags64", lambda: lags(xx)),
    ("lags32", lambda: lags(x)),
]:
    times[k] = sample(fn, 9, None, 25)
# Interleave the strongest numerical alternatives to reduce frequency bias.
# Every call, including the exact path, produces fresh results.
with resident.compiler(*args) as lower:
    grouped = lower(s, (all_fields,))
    plans = tuple(lower(s, (fs,)) for fs in asks)
    funcs = {
        "shared_group": grouped_shared,
        "shared": separate_shared,
        "numpy64": n64,
        "numpy32": n32,
        "lags64": lambda: lags(xx),
        "lags32": lambda: lags(x),
        "scalar64": scalar64,
        "numpy_eight": eight64,
    }
    rng = np.random.default_rng(1729)
    rounds = {key: [] for key in funcs}
    for r in range(21):
        for key in rng.permutation(list(funcs)):
            oracle_value = (
                block if key == "shared_group" else saved if key == "shared" else None
            )
            rounds[key].extend(sample(funcs[key], 1, oracle_value, 12))
    report["interleaved"] = rounds
    print(
        "Interleaved medians us",
        {k: round(median(v) / 1000, 2) for k, v in rounds.items()},
    )
report["unequal_exact"] = sum(
    Fraction(float(a)) != b for a, b in zip(n64(), expected, strict=True)
)
report["unequal_rounded"] = sum(
    float(a) != float(b) for a, b in zip(n64(), expected, strict=True)
)
finish()
