"""Exercise native receipt admission and reject a fabricated execution record."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from viper import benchmarks
from viper._terminal import read_local_benchmark_terminal
from viper.execution.results import BenchmarkExecutionResult
from viper.repository import resolve_root


def main() -> None:
    """Publish one authentic terminal, then try a substituted in-memory result."""
    parser = argparse.ArgumentParser()
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    root = resolve_root()
    ref, record = read_local_benchmark_terminal(root, args.receipt)
    confirmation = BenchmarkExecutionResult(
        path=args.receipt, record=record, reference=ref
    )
    forged = confirmation.model_copy(
        update={"record": record.model_copy(update={"status": "failed"})}
    )
    try:
        benchmarks.publish(forged)
    except ValueError as exc:
        if "substituted" not in str(exc):
            raise
    else:
        raise RuntimeError("substituted confirmation was accepted")
    original = benchmarks.publish(confirmation)
    if original != benchmarks.verify(original.id):
        raise RuntimeError("native publication changed on verification")
    print(
        json.dumps(
            {"rejected_substitution": True, "id": original.id, "value": original.value}
        )
    )


if __name__ == "__main__":
    main()
