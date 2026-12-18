r"""Measure actual publication replay for two equal scores in a sealed run.

From a checkout with its virtual environment active:

    export PYTHONPATH="$PWD/src"
    D=$(mktemp -d)
    python -m pytest -q --basetemp="$D/pytest" \
        tests/test_metric_stage_public.py::test_registered_computation_chain
    python tools/benchmark_field_provenance.py "$D/pytest"

Both calls verify the same stage. The selected score additionally replays its
K-means parent. Loading the fixture and installing counters are outside timing.
Each call uses a fresh verification session with ordinary system caches warm.
"""

import argparse
import hashlib
import json
import platform
import statistics
import subprocess
from contextlib import chdir
from fractions import Fraction
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

from viper import _metric_records, metrics, publication
from viper._registered import RegisteredPlan
from viper.catalog import Catalog
from viper.computations import Result

ROOT = Path(__file__).resolve().parents[1]


def _source_digest() -> str:
    """Fingerprint the Python source, including local preview changes."""
    digest = hashlib.sha256()
    for file in sorted((ROOT / "src/viper").rglob("*.py")):
        digest.update(file.relative_to(ROOT).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def _measure(mode: str, result: Result, index: int) -> float:
    """Record physical calls while delegating to the real compiler and verifier."""
    with (
        patch.object(
            _metric_records, "_verified_run", wraps=_metric_records._verified_run
        ) as run,
        patch.object(
            RegisteredPlan, "compile", wraps=RegisteredPlan.compile
        ) as compile_plan,
        patch.object(
            RegisteredPlan, "replay", autospec=True, side_effect=RegisteredPlan.replay
        ) as replay,
    ):
        start = perf_counter_ns()
        verified = publication.verify_result(
            computation=metrics.silhouette_score, result=result
        )
        elapsed = (perf_counter_ns() - start) / 1e6
    if verified.ref != result.ref or verified.exact("value") != Fraction(47, 63):
        raise ValueError("different verified score or occurrence")
    compiles = [c.args[0].name for c in compile_plan.call_args_list]
    replays = [c.args[0].spec.name for c in replay.call_args_list]
    print(
        json.dumps(
            dict(
                index=index,
                mode=mode,
                elapsed_ms=elapsed,
                verified_runs=run.call_count,
                nodes=len(replays),
                edges=int(mode == "selected"),
                compiles=compiles,
                replays=replays,
            )
        ),
        flush=True,
    )
    expected = ["kmeans"] if mode == "selected" else []
    if (
        run.call_count != 1
        or sorted(compiles) != ["kmeans", "silhouette_score"]
        or replays != [*expected, "silhouette_score"]
    ):
        raise ValueError("unexpected verification, compilation or replay count")
    return elapsed


def main() -> None:
    """Emit the source, host, individual measurements and medians as JSON Lines."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("basetemp", type=Path, help="pytest base directory")
    parser.add_argument("--repetitions", type=int, default=3)
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("use at least one repetition")
    if Path(publication.__file__).resolve() != ROOT / "src/viper/publication.py":
        parser.error('set PYTHONPATH="$PWD/src" to measure this checkout')
    workspaces = {
        p.resolve() for p in args.basetemp.glob("test_registered_*/registered_chain")
    }
    if len(workspaces) != 1:
        parser.error("expected one registered_chain test workspace")
    workspace = workspaces.pop()
    digest = _source_digest()
    print(
        json.dumps(
            dict(
                base=subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
                ).strip(),
                source_sha256=digest,
                host=platform.platform(),
                python=platform.python_version(),
                fixture="tests/test_metric_stage_public.py::test_registered_computation_chain",
                inputs=json.loads((workspace / "samples.json").read_bytes()),
                repetitions=args.repetitions,
            )
        ),
        flush=True,
    )
    with chdir(workspace):
        entries = {item.step: item.citation for item in Catalog().measurements().items}
        selected = metrics.load(entries[2])
        literal = metrics.load(entries[5])
        if selected.ref == literal.ref:
            raise ValueError("expected two independent occurrences")
        cases = [("literal", literal), ("selected", selected)]
        times: dict[str, list[float]] = {name: [] for name, _ in cases}
        for i in range(args.repetitions):
            for key, value in cases:
                times[key].append(_measure(key, value, i))
            cases.reverse()
    if _source_digest() != digest:
        raise ValueError("source changed during measurements")
    print(
        json.dumps({"median_ms": {k: statistics.median(v) for k, v in times.items()}})
    )


if __name__ == "__main__":
    main()
