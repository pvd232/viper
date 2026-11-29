"""Partition a selected pytest collection and audit its complete coverage."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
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


def main() -> None:
    """Audit the manifests downloaded from all successful integration jobs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--count", required=True, type=int)
    args = parser.parse_args()
    total = verify_manifests(sorted(args.directory.rglob("manifest.json")), args.count)
    print(f"Exact coverage: {total} selected tests across {args.count} shards")


if __name__ == "__main__":
    main()
