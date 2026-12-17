"""Pair independent compiler runs and verify equality before retaining measurements."""

import json, subprocess, sys
from pathlib import Path
from statistics import median
from itertools import chain

reports = []
for seed in range(1790, 1794):
    current = []
    for role in ("measurement", "verification"):
        r = json.loads(
            subprocess.check_output([sys.executable, "matched.py", role, str(seed)])
        )
        assert r["purpose"] == role and r["execution"] == f"{role}-{seed}"
        current.append(r)
    a, b = current
    assert a["pid"] != b["pid"] and a["record"] != b["record"]
    for k in (
        "main_sha256",
        "checker_sha256",
        "root",
        "table",
        "summary",
        "denominator",
    ):
        assert a[k] == b[k]
    reports.extend(current)
    print(seed, a["warm_ms"], b["warm_ms"], flush=True)
    Path("evidence/matched.json").write_text(json.dumps(reports, indent=2) + "\n")
assert len({r["table"] for r in reports}) == 1
for k in reports[0]["timings"]:
    rows = list(chain.from_iterable(r["timings"][k] for r in reports))
    print(k, len(rows), [round(median(s) / 1e6, 5) for s in zip(*rows)])
print("first", median(r["initial_to_replay_ms"] for r in reports))
