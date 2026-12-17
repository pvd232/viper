"""Exercise the compact compiler's live worker API with a real tensor and replay."""

import json
import os
import random
import sys
from pipeline import numpy_fields, exact
from dataclasses import replace
from pathlib import Path
from statistics import median
from time import perf_counter_ns as tick

import numpy as np
from viper._portable_plan import Formula
from viper._portable_projection import BoundPin, Pin, Selection
from viper.evidence import VerificationError
from viper.references import FileIdentity

from pipeline import (
    COEF,
    HERE,
    LIB,
    Inventory,
    admit,
    canonical,
    digest,
    pd,
    reopen,
    save_reload,
    seal,
    statistics,
    worker,
)
from portable_selection import ASSIGNMENTS, FIT, OUTPUT, RUN, STAGE, TENSOR, producer
from viper import _portable_bank as bank
from viper import _portable_resident as resident
from viper import portable


def make_pin(panel, inv, data, checker):
    raw = (data / FIT).read_bytes()
    _, job = producer(data, raw)
    inventory = canonical(json.loads(job)["inventory"])
    pin = Pin(
        run=RUN,
        attempt=1,
        stage=STAGE,
        output=OUTPUT,
        artifact=FileIdentity.from_bytes(raw),
        inventory=FileIdentity.from_bytes(inventory),
        checker=FileIdentity.from_bytes(checker.read_bytes()),
        interpretation="tensor-v1",
        axis_field="gene_ids",
        label_field=ASSIGNMENTS,
        value_field=TENSOR,
        axis=panel.genes,
        shape=(12, 30, len(panel.genes)),
        label_dtype="<i4",
        labels_sha256=digest(np.asarray(panel.labels, "<i4").tobytes()),
        values_sha256=digest(inv.x.tobytes()),
        declaration_sha256=inv.identity,
    )
    # The identity is this preview's explicit local declaration.
    return pin, raw


def main():
    data = Path(os.environ["DATA"])
    out = HERE / "evidence"
    main = Path(os.environ["MAIN"])
    checker = main / "lean/.lake/build/bin/verifyPortableOutput"
    role, tag = sys.argv[1:3]
    s = replace(worker(f"{role}-{tag}"), purpose=role)
    t = tick()
    panel = admit(data)
    inv = Inventory(panel)
    pin, raw = make_pin(panel, inv, data, checker)
    bindings = []
    forms = []
    for j, g in enumerate(inv.groups):
        name = f"v{j}"
        sel = Selection(restart=g[0] // 30, keys=(panel.labels[g[0]],))
        bindings.append((name, sel))
        x = portable.mean(name, panel.genes, tuple(range(len(g))))
        forms.append(Formula(name=f"bind{j}", expression=portable.dot(x, x)))
    before = tick()
    root, give = bank.issue(BoundPin(pin, checker), raw)
    packet = give(tuple(q for _, q in bindings))
    demand = bank.Demand(0, pin, root, tuple(forms), tuple(bindings))
    fields = tuple(
        resident.Dot(f"p{j}", f"v{a}", f"v{b}") for j, (a, b) in enumerate(inv.edges)
    )
    issued = tick()

    def reject(fn):
        try:
            fn()
        except VerificationError:
            return
        raise AssertionError("unauthorized handle succeeded")

    tid = digest(canonical(vars(s)))
    fname = HERE / "sandbox" / f"{role}-{tag}.bin"
    samples = []
    with resident.compiler(s, (demand,), ("diagnostics",), (packet,)) as lower:
        admitted = tick()
        program = lower(s, (fields,))
        run = program.project(s, LIB, inv.jobs, COEF, 2)
        bound = tick()

        def sweep(method, d, tab):
            stats = statistics(inv.plan, tab)
            record = seal(inv, tid, method, d, tab, stats)
            replay = save_reload(fname, record)
            reopen(inv, tid, method, d, replay)
            return stats, record

        d, tab = run(s)
        stats, expected = sweep("packed-compiled", d, tab)
        first = tick()
        # Time alternatives inside the same independently authorized process.
        direct_den, direct = exact(inv, 8)
        scalar = numpy_fields(inv, "scalar", [])
        gram = numpy_fields(inv, "gram", [])

        def old():
            return pd.project_shared(LIB, program, s, inv.jobs, COEF, 2)

        paths = {
            "packed-compiled": lambda: run(s),
            "packed-tuple": old,
            "packed-direct8": lambda: (direct_den, direct()),
            "scalar": lambda: (0, scalar()),
            "gram": lambda: (0, gram()),
        }
        rng = random.Random(int(tag))
        timings = {name: [] for name in paths}
        for cycle in range(11):
            for method in rng.sample(list(paths), len(paths)):
                start = tick()
                scale, values = paths[method]()
                numerical = tick()
                check, record = sweep(method, scale, values)
                stop = tick()
                if cycle:
                    timings[method].append([numerical - start, stop - start])
                if method == "packed-compiled":
                    assert record == expected
                if method == "packed-direct8":
                    assert scale == d and np.array_equal(values, tab)
                if method == "packed-tuple" and not cycle:
                    assert scale == d and np.array_equal(values[:, :, :2], tab)
                    assert np.all(
                        values[:, :, 2]
                        == np.where(
                            tab[:, :, 1] >> 63, np.uint64(2**64 - 1), np.uint64(0)
                        )
                    )
                for x, y in zip(check[:3], stats[:3], strict=True):
                    assert np.array_equal(x, y)
        samples = [x[1] for x in timings["packed-compiled"]]
        reject(lambda: run(replace(s)))
        reject(lambda: lower(s, ((resident.Dot("other", "v0", "foreign"),),)))
        changed = lower(
            s, ((resident.Dot("reversed", fields[0].right, fields[0].left),),)
        )
        alt = changed.shared(s)
        assert alt.numerators[0] * d == pd.signed(tab[0, 0]) * alt.denominator
    reject(lambda: run(s))
    fname.unlink()
    # Compare against the separately audited, packed native replay.
    ref = json.loads((out / "receipt.json").read_bytes())
    original, original_stats = reopen(
        inv,
        ref["worker"],
        "packed8",
        int(ref["scale"]),
        ((out / "diagnostics.bin").read_bytes(), ref["record_sha256"]),
    )
    assert all(
        pd.signed(x) * int(ref["scale"]) == pd.signed(y) * d
        for x, y in zip(
            tab.reshape(-1, tab.shape[2]),
            original.reshape(-1, original.shape[2]),
            strict=True,
        )
    )
    for a, b in zip(stats[:3], original_stats[:3], strict=True):
        assert np.array_equal(a, b)
    for power in (1, 2):
        for x, y in zip(stats[2 + power], original_stats[2 + power], strict=True):
            assert pd.signed(x) * int(ref["scale"]) ** power == pd.signed(y) * d**power
    result = {
        "purpose": role,
        "execution": s.execution,
        "pid": os.getpid(),
        "root": root.hex(),
        "table": digest(tab.tobytes()),
        "summary": digest(b"".join(x.tobytes() for x in stats)),
        "timings": timings,
        "record": expected[1],
        "main_sha256": digest(Path(resident.__file__).read_bytes()),
        "checker_sha256": pin.checker.sha256,
        "scope_checks": ["foreign role", "cloned scope", "expired scope"],
        "reversed_request": True,
        "comparisons": len(tab),
        "fields_verified": len(tab) * tab.shape[1],
        "groups": len(stats[2]),
        "packet_bytes": len(packet),
        "denominator": str(d),
        "limbs": tab.shape[2],
        "source_and_declaration_ms": (before - t) / 1e6,
        "issue_ms": (issued - before) / 1e6,
        "admit_ms": (admitted - issued) / 1e6,
        "compile_ms": (bound - admitted) / 1e6,
        "initial_to_replay_ms": (first - t) / 1e6,
        "warm_ms": median(samples) / 1e6,
        "warm_samples_ns": samples,
    }

    print(json.dumps(result))


if __name__ == "__main__":
    main()
