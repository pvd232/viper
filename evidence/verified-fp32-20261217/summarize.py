"""Recompute performance medians and verify the two sets of raw timing records."""

import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
OPS = {
    "sum",
    "mean",
    "dot",
    "product8",
    "ratio",
    "factor",
    "literal_shift",
    "cube",
    "affine",
}
METHODS = ("v2", "new", "ordinary", "tuned")


def summarize(host):
    """Require all five seeds and pair each timing with controls in the same process."""
    folder = ROOT / host
    grouped = defaultdict(list)
    signatures = {}
    identity = None
    for seed in range(8101, 8106):
        data = json.loads((folder / f"seed-{seed}.json").read_text())
        assert data["seed"] == seed and data["numpy"] == "2.5.5"
        ids = [data[k] for k in ("native", "sources", "checker", "screens")]
        if identity is None:
            identity = ids
        assert identity == ids and data["native"]["new"] != data["native"]["v2"]
        rows = data["rows"]
        assert len(rows) == len(set(r["case"] for r in rows)) == 20
        assert sum(r["rows"] for r in rows) == 788480
        assert {r["case"] for r in rows if "audit" in r} == OPS
        assert {r["case"] for r in rows if r["route"] == "screen32-refine"} == {
            "distance",
            "variance",
        }
        assert sum(r["audit"]["word_count"] for r in rows if "audit" in r) == 328704
        for r in rows:
            a = r.get("audit", {})
            if a:
                assert (
                    a["word_count"] == r["rows"]
                    and a["token"] == "VCA1"
                    and a["status"] == 0
                )
            assert all(len(r["ns"][m]) == 9 and min(r["ns"][m]) > 0 for m in METHODS)
            signatures[seed, r["case"]] = (r["output_sha256"], a.get("sha256"))
            grouped[r["case"]].append(r)
        for name, expected in data["sources"]["new"].items():
            src = ROOT.parents[1] / "src/viper" / name
            if src.exists():
                assert hashlib.sha256(src.read_bytes()).hexdigest() == expected
    result = []
    for name, group in sorted(grouped.items()):
        assert len(group) == 5
        times = {k: [median(r["ns"][k]) / 1000 for r in group] for k in METHODS}
        row = {"host": host, "case": name}
        for k in METHODS:
            row[k + "_us"] = median(times[k])
        for k in ("v2", "new"):
            row[k + "_first_ms"] = median(r[k + "_first"] for r in group) / 1e6
        for k in ("v2", "ordinary", "tuned"):
            gain = [x / y for x, y in zip(times[k], times["new"], strict=True)]
            row[k + "_over_new"] = median(gain)
            row[k + "_wins_for_new"] = sum(g > 1 for g in gain)
        row["calibration"] = json.dumps(
            Counter(r["numpy"] for r in group), sort_keys=True
        )
        result.append(row)
    return result, signatures


def main():
    """Compute the CSV and compare packet and output hashes across CPU targets."""
    assert __debug__
    left, a = summarize("mac")
    right, b = summarize("linux")
    assert a == b and len(a) == 100
    with (ROOT / "paired.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(left[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(left + right)
    print(
        "Five seeds per host, 100 matching output hashes and 45 matching audit packets."
    )
    for label, rows in [("Mac", left), ("Linux", right)]:
        print(
            label,
            [
                (k, round(median(r[k + "_over_new"] for r in rows), 3))
                for k in ("v2", "ordinary", "tuned")
            ],
        )


if __name__ == "__main__":
    main()
