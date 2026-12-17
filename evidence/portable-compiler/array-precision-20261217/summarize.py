"""Aggregate five paired sessions for first and warm calls."""

import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

SEEDS = list(range(8101, 8106))
BASELINES = ("previous", "ordinary", "tuned")


def read(folder):
    """Require the five seeds to describe one build per host."""
    reports = []
    for seed in SEEDS:
        report = json.loads((folder / f"seed-{seed}.json").read_text())
        if report["seed"] != seed or len(report["rows"]) != 40:
            raise ValueError(f"invalid report for {seed}")
        if reports and any(
            report[k] != reports[0][k]
            for k in ("sources", "native", "platform", "python", "numpy")
        ):
            raise ValueError("inconsistent environment")
        reports.append(report)
    return reports


def main(folder):
    """Report the median of the per-seed time ratios for each expression."""
    reports = read(folder)
    groups = defaultdict(list)
    total = 0
    for report in reports:
        seen = set()
        for row in report["rows"]:
            key = row["case"], row["dtype"]
            if key in seen or any(len(row["ns"][k]) != 17 for k in (*BASELINES, "new")):
                raise ValueError(f"incomplete samples for {key}")
            seen.add(key)
            groups[key].append(row)
            total += row["rows"]
    if len(groups) != 40 or any(len(g) != len(SEEDS) for g in groups.values()):
        raise ValueError("incomplete paired series")
    r = reports[0]
    print(f"## {r['platform']} · Python {r['python']} · NumPy {r['numpy']}\n")
    print(f"{total:,} output positions across {len(groups) * len(SEEDS)} cases.\n")
    print("Ratios above 1 favor VIPER. Times are microseconds per batch.\n")
    print("| Operation | Width | First | Warm | vs previous | vs ordinary | vs tuned |")
    print("|---|---|---:|---:|---:|---:|---:|")
    ratios = defaultdict(list)
    for (name, dtype), rows in sorted(groups.items()):
        warm = [median(row["ns"]["new"]) for row in rows]
        first = median(row["new_first"] for row in rows)
        values = []
        for k in BASELINES:
            speed = median(
                median(row["ns"][k]) / t for row, t in zip(rows, warm, strict=True)
            )
            ratios[dtype, k].append(speed)
            values.append(f"{speed:.3f}×")
        print(
            f"| {name} | {dtype} | {first / 1000:,.2f} | {median(warm) / 1000:,.2f} | "
            + " | ".join(values)
            + " |"
        )
    for dtype in ("float32", "float64"):
        values = [f"{median(ratios[dtype, k]):.3f}×" for k in BASELINES]
        print(f"| **Median** | {dtype} | | | " + " | ".join(values) + " |")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
