"""Run one isolated paired seed from the verified v2 kit on two built source exports."""

import hashlib
import importlib
import importlib.util
import json
import os
import platform
import random
import struct
import subprocess
import sys
from pathlib import Path
from time import perf_counter_ns as tick

import numpy as np

here = Path(__file__).resolve().parent
repo = Path(os.environ["CANDIDATE"]).resolve()
baseline = Path(os.environ["OLD"]).resolve()
kit = Path(os.environ["KIT"]).resolve()
sys.path.insert(0, str(kit / "suite"))
audit = importlib.import_module("audit")
bench = importlib.import_module("bench")
cases = importlib.import_module("cases")
terms, rounded = audit.terms, audit.rounded
choose, warm = bench.choose, bench.warm
create, c = cases.create, cases.c
_portable_scalar = importlib.import_module("viper._portable_scalar")
evidence = importlib.import_module("viper.evidence")

operations = (
    "sum",
    "mean",
    "dot",
    "product8",
    "cube",
    "ratio",
    "factor",
    "literal_shift",
    "affine",
)
assert __debug__
assert Path(c.__file__).resolve().parents[2] == repo


def sha(p):
    """Hash one source or executable."""
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load_v2():
    """Share identical types and load v2 with its own native ABI and checkers."""
    manifest = json.loads((kit / "manifest.json").read_text())
    assert (
        manifest["patch"]
        == "016f547445dec82006240912df6301aebd5ca40de5aad2a40a25ca34f2aa07d3"
    )
    for path, digest in manifest["sources"].items():
        assert sha(baseline / path) == digest, path
    root = baseline / "src/viper"
    spec = importlib.util.spec_from_file_location(
        "viper_v2", root / "__init__.py", submodule_search_locations=[str(root)]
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
    old = importlib.import_module("viper_v2._portable_columns")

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
    name, pilot = choose(choices, rng)
    records = {}
    for label, module in rng.sample([("v2", old), ("new", c)], 2):
        start = tick()
        p = program(v, module)
        ready = tick()
        actual = p.run()
        stop = tick()
        records[label] = (p, actual, ready - start, stop - start)
    base, orig, bp, bf = records["v2"]
    plan, out, np_ns, nf = records["new"]
    assert orig.tobytes() == out.tobytes(), v.name
    times = warm(
        {"v2": base.run, "new": plan.run, "ordinary": plain, "tuned": choices[name]},
        rng,
        9,
    )
    reference = np.fromiter((rounded(a, b, 32) for a, b in terms(v)), dtype=np.float32)
    assert (
        out.tobytes() == reference.tobytes() and plan.run().tobytes() == out.tobytes()
    ), v.name
    checks = {}
    for key, fn in [("ordinary", plain), ("tuned", choices[name])]:
        z = fn()
        assert z.dtype == out.dtype and z.shape == out.shape
        checks[key] = int(np.count_nonzero(z.view("uint32") != out.view("uint32")))
    return dict(
        case=v.name,
        rows=v.n,
        v2_route=base.route,
        route=plan.route,
        v2_prep=bp,
        new_prep=np_ns,
        v2_first=bf,
        new_first=nf,
        numpy=name,
        calibration=pilot,
        word_differences=checks,
        output_sha256=hashlib.sha256(out.tobytes()).hexdigest(),
        **times,
    ), out


def attest(v, out, checker):
    """Send original input bits and observed output words to Lean."""
    arrays = [a.reshape(v.n, -1) for a in v.data.values()]
    xs = np.concatenate(arrays, axis=1)
    header = struct.pack("<4sIII", b"VCA1", operations.index(v.name), v.n, xs.shape[1])
    data = (
        header
        + xs.astype("<f4", copy=False).tobytes()
        + out.astype("<f4", copy=False).tobytes()
    )
    reply = subprocess.run([str(checker)], input=data, capture_output=True, timeout=180)
    assert (reply.returncode, reply.stdout, reply.stderr) == (0, b"VCA1\n", b""), (
        v.name,
        reply,
    )
    return dict(
        sha256=hashlib.sha256(data).hexdigest(),
        bytes=len(data),
        word_count=v.n,
        token=reply.stdout.decode().strip(),
        status=reply.returncode,
    )


def main(seed):
    """Measure one seed and store raw blocks alongside the audit digests."""
    old = load_v2()
    checker = repo / "lean/.lake/build/bin/verifyColumns32"
    rng = random.Random(seed)
    tests = [v for v in create(seed, "large", np.float32) if v.family == "normal"]
    rng.shuffle(tests)
    rows = []
    packets = []
    for v in tests:
        stats, out = measure(v, rng, old)
        rows.append(stats)
        if v.name in operations:
            packets.append((v, out, stats))
    assert len(rows) == 20 and len(packets) == len(operations)
    assert {r["case"] for r in rows if r["route"] == "screen32-refine"} == {
        "variance",
        "distance",
    }
    for v, out, stats in packets:
        stats["audit"] = attest(v, out, checker)
    libs = {"new": c, "v2": old}
    source_files = [
        "_portable_columns.py",
        "_portable_radix.c",
        "_portable_radix.py",
        "_portable_moments.py",
        "_portable_screen.py",
    ]
    report = dict(
        seed=seed,
        platform=platform.platform(),
        python=platform.python_version(),
        numpy=np.__version__,
        native={k: sha(Path(m.radix._LIB._name)) for k, m in libs.items()},
        screens={k: sha(m.moments.screen._CHECKER) for k, m in libs.items()},
        checker=sha(checker),
        sources={
            k: {n: sha(Path(str(m.__file__)).parent / n) for n in source_files}
            for k, m in libs.items()
        },
        rows=rows,
    )
    Path(f"seed-{seed}.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        seed,
        len(rows),
        "exact cases",
        sum(r["rows"] for r in rows),
        "results",
        sum(v.n for v, _, _ in packets),
        "signed Lean checks",
        flush=True,
    )


if __name__ == "__main__":
    main(int(sys.argv[1]))
