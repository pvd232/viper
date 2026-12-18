"""Check source hashes and bitwise results against the retained runs."""

import hashlib
import subprocess
import sys
from pathlib import Path

from summarize import read

REV = "1cb5feca1a5ef219b77e484a4185adb971d785a0"
HERE = Path(__file__).resolve().parent


def results(folder):
    """Read a complete five-seed run, checking source identity and row coverage."""
    records = read(folder)
    for name in ("_portable_columns.py", "_portable_radix.c", "_portable_radix.py"):
        data = subprocess.check_output(
            ["git", "show", f"{REV}:src/viper/{name}"], cwd=HERE
        )
        if hashlib.sha256(data).hexdigest() != records[0]["sources"][name]:
            raise ValueError(f"unexpected compiler source for {name}")
    entries = {
        (record["seed"], row["case"], row["dtype"]): (row["rows"], row["output_sha256"])
        for record in records
        for row in record["rows"]
    }
    if len(entries) != 200 or sum(n for n, _ in entries.values()) != 7_884_800:
        raise ValueError("incomplete results")
    return entries


if __name__ == "__main__":
    reference = results(HERE / "mac")
    for directory in [HERE / "linux", *map(Path, sys.argv[1:])]:
        if results(directory) != reference:
            raise ValueError(f"mismatched output in {directory}")
        print(f"{directory.name} matches mac for all 200 output hashes")
