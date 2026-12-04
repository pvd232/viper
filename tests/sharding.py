"""Run resource-bounded pytest shards and audit their exact coverage."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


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


def shard_nodeids(nodeids: Sequence[str], index: int, count: int) -> frozenset[str]:
    """Distribute sorted test IDs without omission or overlap."""
    if not 1 <= index <= count:
        raise ValueError("invalid shard index or count")
    if len(set(nodeids)) != len(nodeids):
        raise ValueError("duplicate collected test IDs")
    return frozenset(sorted(nodeids)[index - 1 :: count])


def verify_manifests(paths: Sequence[Path], count: int) -> int:
    """Require every shard to report the same collection and exact assignment."""
    if count < 1 or len(paths) != count:
        raise ValueError("missing or extra shard manifests")
    collected: list[str] | None = None
    seen: set[int] = set()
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
            raise ValueError("empty integration collection")
        expected = sorted(shard_nodeids(collected, index, count))
        if manifest["selected"] != expected:
            raise ValueError("shard assignment differs from full collection")
        seen.add(index)
    if seen != set(range(1, count + 1)) or collected is None:
        raise ValueError("missing shard indices")
    return len(collected)


def worker_slots(
    *,
    proc: Path = Path("/proc"),
    cgroups: Path = Path("/sys/fs/cgroup"),
) -> int:
    """Choose Linux worker slots from affinity, memory headroom and ancestor limits."""
    if not hasattr(os, "sched_getaffinity"):
        return 1
    try:
        cpus = len(os.sched_getaffinity(0))
        available = next(
            int(line.split()[1]) * 1024
            for line in (proc / "meminfo").read_text().splitlines()
            if line.startswith("MemAvailable:")
        )
        relative = next(
            line.removeprefix("0::").lstrip("/")
            for line in (proc / "self/cgroup").read_text().splitlines()
            if line.startswith("0::")
        )
        root = cgroups.resolve()
        group = (root / relative).resolve()
        if not group.is_dir() or not group.is_relative_to(root):
            return 1
        for directory in (group, *group.parents):
            quota = directory / "cpu.max"
            if quota.is_file():
                maximum, period = quota.read_text().split()
                if maximum != "max":
                    cpus = min(cpus, int(maximum) // int(period))
            for name in ("memory.max", "memory.high"):
                limit = directory / name
                if limit.is_file() and (value := limit.read_text().strip()) != "max":
                    used = int((directory / "memory.current").read_text())
                    available = min(available, int(value) - used)
            if directory == root:
                break
        # Allow 2.5 GiB per pytest process tree and leave 1 GiB unallocated.
        return max(1, min(cpus, (available - 1024**3) // (2560 * 1024**2)))
    except (OSError, ValueError, StopIteration, ZeroDivisionError):
        return 1


def run_gate(marker: str, root: Path, workers: int) -> int:
    """Run the existing marker-filtered gate and retain all shard evidence."""
    count = 2 * workers if workers > 1 else 1
    for name in ("manifests", "work", "logs", "results"):
        (root / name).mkdir(parents=True)
    print(f"{count} shards, {workers} workers; evidence: {root}", flush=True)

    def run(index: int) -> int:
        name = f"shard-{index}"
        manifest = root / "manifests" / name / "manifest.json"
        with (root / "logs" / f"{name}.log").open("wb") as log:
            result = subprocess.run(
                (
                    sys.executable,
                    "-m",
                    "pytest",
                    "tests",
                    "-q",
                    "-m",
                    marker,
                    "-p",
                    "no:cacheprovider",
                    f"--viper-shard={index}/{count}",
                    f"--viper-shard-manifest={manifest}",
                    f"--basetemp={root / 'work' / name}",
                    f"--junitxml={root / 'results' / (name + '.xml')}",
                    "--durations=25",
                ),
                cwd=Path(__file__).resolve().parents[1],
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )
        print(f"{name}: exit {result.returncode}", flush=True)
        return result.returncode

    with ThreadPoolExecutor(max_workers=workers) as executor:
        codes = list(executor.map(run, range(1, count + 1)))
    summary: dict[str, object] = {
        "marker": marker,
        "workers": workers,
        "shards": count,
        "exit_codes": codes,
    }
    try:
        total = verify_manifests(
            sorted((root / "manifests").rglob("manifest.json")), count
        )
        summary["selected_tests"] = total
        print(f"Exact coverage: {total} selected tests across {count} shards")
    except (OSError, ValueError, KeyError) as exc:
        summary["coverage_error"] = str(exc)
        print(f"Coverage failed: {exc}", file=sys.stderr)
    (root / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return int(any(codes) or "coverage_error" in summary)


def main() -> None:
    """Launch a local gate or audit manifests from an existing gate."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?")
    parser.add_argument("--count", type=int)
    parser.add_argument("--run", metavar="MARKER")
    parser.add_argument(
        "--jobs", type=int, help="Upper bound on automatic worker count"
    )
    args = parser.parse_args()
    if args.run is not None:
        if args.count is not None or (args.jobs is not None and args.jobs < 1):
            parser.error("run mode accepts a positive --jobs limit, not --count")
        root = (
            args.directory or Path(tempfile.mkdtemp(prefix="viper-gate-"))
        ).resolve()
        workers = worker_slots()
        raise SystemExit(run_gate(args.run, root, min(workers, args.jobs or workers)))
    if args.directory is None or args.count is None or args.jobs is not None:
        parser.error("audit mode requires directory and --count")
    total = verify_manifests(sorted(args.directory.rglob("manifest.json")), args.count)
    print(f"Exact coverage: {total} selected tests across {args.count} shards")


if __name__ == "__main__":
    main()
