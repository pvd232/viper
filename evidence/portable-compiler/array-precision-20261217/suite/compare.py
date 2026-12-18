"""Measure one paired seed against two independent VIPER source exports."""

import hashlib
import importlib
import importlib.util
import json
import os
import platform
import random
import sys
from pathlib import Path
from time import perf_counter_ns as tick

import numpy as np

here = Path(__file__).resolve().parent
repo = Path(os.environ["CANDIDATE"]).resolve()
baseline = Path(os.environ["OLD"]).resolve()
kit = here.parent
sys.path.insert(0, str(kit / "suite"))
audit = importlib.import_module("audit")
bench = importlib.import_module("bench")
cases = importlib.import_module("cases")
terms, rounded = audit.terms, audit.rounded
choose, warm = bench.choose, bench.warm
create, c = cases.create, cases.c
_portable_scalar = importlib.import_module("viper._portable_scalar")
evidence = importlib.import_module("viper.evidence")

assert __debug__
assert Path(c.__file__).resolve().parents[2] == repo


def sha(p):
    """Hash one source or executable."""
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load_previous():
    """Share identical types and load previous with its own native ABI and checkers."""
    root = baseline / "src/viper"
    spec = importlib.util.spec_from_file_location(
        "viper_previous", root / "__init__.py", submodule_search_locations=[str(root)]
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    for shared in (c.tree, c.sharing, _portable_scalar, evidence):
        assert shared.__file__ is not None
        src = Path(shared.__file__).resolve()
        assert sha(src) == sha(baseline / src.relative_to(repo))
        sys.modules[spec.name + "." + shared.__name__.split(".")[-1]] = shared
    old = importlib.import_module("viper_previous._portable_columns")

    assert old.radix._LIB is not None and c.radix._LIB is not None
    assert Path(old.radix._LIB._name).resolve().is_relative_to(baseline)
    assert Path(c.radix._LIB._name).resolve().is_relative_to(repo)
    assert old.moments.screen.available() and c.moments.screen.available()
    return old


def regular(v):
    """Use direct NumPy expressions before calibration."""
    a, *rest = v.data.values()
    if v.name == "dot":
        return lambda: np.sum(a * rest[0], axis=1)
    if v.name == "distance":
        return lambda: np.sum((a - rest[0]) ** 2, axis=1)
    if v.name == "cube":
        return lambda: a**3
    if v.name == "self_ratio":
        return lambda: a / a
    if v.name == "factor":
        return v.control("literal")
    if v.name == "sum":
        return lambda: np.sum(a, axis=1)
    return v.control()


def program(v, module):
    """Include column binding and snapshot time in both first calls."""
    cols = {
        k: module.Column(t.values, t.denominator, t.axis)
        for k, t in v.columns().items()
    }
    return module.prepare(v.expr, cols, v.output, v.arg, rows=v.n)


def measure(v, rng, old):
    """Pair the four methods and compare every result with integer arithmetic."""
    choices = {key: v.control(key) for key in v.alternatives}
    plain = regular(v)
    choices["ordinary"] = plain
    a, *rest = v.data.values()
    if v.name == "product8":
        transposed = np.ascontiguousarray(a.T)
        choices["transpose"] = lambda: np.multiply.reduce(transposed, axis=0)
        choices["reduce"] = lambda: np.multiply.reduce(a, axis=1)
    elif v.name == "literal_shift":
        literal = a.dtype.type(1 / 3)
        choices["typed"] = lambda: np.add(a, literal)
    elif v.name == "ratio":
        b, z = rest

        def inplace():
            temp = np.multiply(a, b)
            np.add(temp, z, out=temp)
            return np.divide(temp, a + b, out=temp)

        choices["reuse"] = inplace
    name, pilot = choose(choices, rng)
    records = {}
    for label, module in rng.sample([("previous", old), ("new", c)], 2):
        start = tick()
        p = program(v, module)
        ready = tick()
        actual = p.run()
        stop = tick()
        records[label] = (p, actual, ready - start, stop - start)
    base, orig, bp, bf = records["previous"]
    plan, out, np_ns, nf = records["new"]
    assert orig.tobytes() == out.tobytes(), v.name
    routes = {
        "product8": "adaptive-product-",
        "literal_shift": "separated-shift-",
        "ratio": "adaptive-circuit-",
    }
    if v.name in routes:
        assert plan.route.startswith(routes[v.name]), (v.name, plan.route)
    times = warm(
        {
            "previous": base.run,
            "new": plan.run,
            "ordinary": plain,
            "tuned": choices[name],
        },
        rng,
        17,
    )
    bits = v.dtype.itemsize * 8
    reference = np.fromiter((rounded(a, b, bits) for a, b in terms(v)), dtype=v.dtype)
    assert (
        out.tobytes() == reference.tobytes() and plan.run().tobytes() == out.tobytes()
    ), v.name
    checks = {}
    for key, fn in [("ordinary", plain), ("tuned", choices[name])]:
        z = fn()
        assert z.dtype == out.dtype and z.shape == out.shape
        checks[key] = int(
            np.count_nonzero(z.view(f"uint{bits}") != out.view(f"uint{bits}"))
        )
    return dict(
        case=v.name,
        dtype=v.dtype.name,
        rows=v.n,
        previous_route=base.route,
        route=plan.route,
        previous_prep=bp,
        new_prep=np_ns,
        previous_first=bf,
        new_first=nf,
        numpy=name,
        calibration=pilot,
        word_differences=checks,
        output_sha256=hashlib.sha256(out.tobytes()).hexdigest(),
        **times,
    ), out


def main(seed):
    """Run each large case once per width and save all timing samples."""
    old = load_previous()
    rng = random.Random(seed)
    tests = [
        v
        for kind in (np.float32, np.float64)
        for v in create(seed, "large", kind)
        if v.family == "normal"
    ]
    rng.shuffle(tests)
    assert len(tests) == 40
    rows = []
    for v in tests:
        stats, _ = measure(v, rng, old)
        rows.append(stats)
    report = dict(
        seed=seed,
        platform=platform.platform(),
        python=platform.python_version(),
        numpy=np.__version__,
        rows=rows,
        native={
            k: sha(Path(m.radix._LIB._name)) for k, m in (("previous", old), ("new", c))
        },
        sources={
            n: sha(repo / "src/viper" / n)
            for n in ("_portable_columns.py", "_portable_radix.c", "_portable_radix.py")
        },
    )
    Path(f"seed-{seed}.json").write_text(json.dumps(report) + "\n")
    print(
        seed,
        len(rows),
        "exact cases",
        sum(r["rows"] for r in rows),
        "outputs",
        flush=True,
    )


if __name__ == "__main__":
    main(int(sys.argv[1]))
