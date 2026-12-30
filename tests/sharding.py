"""Partition a selected pytest collection and audit its complete coverage."""

from __future__ import annotations

import argparse
import heapq
import json
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from statistics import median


def parse_shard(value: str) -> tuple[int, int]:
    """Parse a one-based shard index and positive shard count."""
    try:
        index, count = (int(part) for part in value.split("/"))
        if 1 <= index <= count:
            return index, count
    except ValueError:
        pass
    raise argparse.ArgumentTypeError(
        "expected shard INDEX/COUNT with 1 <= INDEX <= COUNT"
    )


PROFILE = Path(__file__).with_name("timings.json")
DEFAULT_MS = 100


def recorded_timings(reports: Sequence[Path]) -> dict[str, int]:
    """Take median successful durations from pytest's JUnit reports, in ms."""
    samples: dict[str, list[float]] = defaultdict(list)
    for directory in reports:
        for path in directory.rglob("results.xml"):
            for case in ET.parse(path).iter("testcase"):
                if any(
                    case.find(tag) is not None
                    for tag in ("skipped", "failure", "error")
                ):
                    continue
                # Pytest splits the node ID into a dotted module/class and a
                # test name. Parameter IDs can themselves contain dots or '/'.
                package, module, *classes = case.attrib["classname"].split(".")
                node = "::".join(
                    [f"{package}/{module}.py", *classes, case.attrib["name"]]
                )
                samples[node].append(float(case.attrib["time"]) * 1000)
    if not samples:
        raise ValueError("no successful pytest cases in results.xml reports")
    return {node: round(median(times)) for node, times in samples.items()}


def shard_nodeids(
    nodeids: Sequence[str],
    index: int,
    count: int,
    timings: Mapping[str, int] | None = None,
) -> frozenset[str]:
    """Assign longest tests first to the shard with the least predicted work."""
    if not 1 <= index <= count:
        raise ValueError("invalid shard index or count")
    if len(set(nodeids)) != len(nodeids):
        raise ValueError("duplicate collected test IDs")
    if timings is None:
        timings = json.loads(PROFILE.read_text(encoding="utf-8"))

    # Every worker and the auditor must independently produce the same plan,
    # even when collection order differs or no durations are known.
    loads = [(0, i) for i in range(1, count + 1)]
    selected: set[str] = set()
    costs = {node: timings.get(node, DEFAULT_MS) for node in nodeids}
    for node in sorted(nodeids, key=lambda node: (-costs[node], node)):
        elapsed, worker = loads[0]
        heapq.heapreplace(loads, (elapsed + costs[node], worker))
        if worker == index:
            selected.add(node)
    return frozenset(selected)


def verify_manifests(paths: Sequence[Path], count: int) -> int:
    """Require every shard to report the same collection and exact assignment."""
    if count < 1 or len(paths) != count:
        raise ValueError("missing or extra shard manifests")
    collected: list[str] | None = None
    seen: set[int] = set()
    assigned: set[str] = set()
    for path in paths:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        index = manifest["index"]
        if manifest["count"] != count or index in seen:
            raise ValueError("duplicate or inconsistent shard identity")
        if collected is None:
            collected = manifest["collected"]
        elif manifest["collected"] != collected:
            raise ValueError("shards collected different tests")
        if not collected:
            raise ValueError("empty test collection")
        expected = sorted(shard_nodeids(collected, index, count))
        if manifest["selected"] != expected:
            raise ValueError("shard assignment differs from full collection")
        if assigned.intersection(expected):
            raise ValueError("overlapping shard assignments")
        assigned.update(expected)
        seen.add(index)
    if seen != set(range(1, count + 1)) or collected is None:
        raise ValueError("missing shard indices")
    if assigned != set(collected):
        raise ValueError("incomplete shard coverage")
    return len(collected)


def main() -> None:
    """Refresh the timing profile or audit CI reports."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--count", type=int, help="audit this many CI shards")
    mode.add_argument(
        "--record", nargs="+", type=Path, help="read JUnit report directories"
    )
    args = parser.parse_args()
    if args.record:
        durations = recorded_timings(args.record)
        # Keep the shared profile sparse. Tiny tests cost about 100 ms on average.
        profile = {node: ms for node, ms in durations.items() if ms >= 500}
        print(json.dumps(profile, indent=2, sort_keys=True))
    else:
        if not args.directory:
            parser.error("expected a manifest directory")
        total = verify_manifests(
            sorted(args.directory.rglob("manifest.json")), args.count
        )
        print(f"Exact coverage: {total} selected tests across {args.count} shards")


if __name__ == "__main__":
    main()
