"""Run a pytest selection on local workers and verify exact coverage."""

import argparse
import json
import os
import sys
import tempfile
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests.sharding import verify_manifests
from viper import _subprocess as subprocess


def run_workers(count: int, args: Sequence[str], reports: Path) -> None:
    """Run a local gate with isolated pytest workspaces and audit the partition."""
    print(f"Shard reports: {reports}", flush=True)
    env = dict(
        os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1"
    )

    def run(index: int) -> int:
        manifest = reports / "manifests" / str(index) / "manifest.json"
        result = reports / str(index) / "results.xml"
        with tempfile.TemporaryDirectory(prefix="viper-pytest-") as work:
            status = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    *args,
                    f"--viper-shard={index}/{count}",
                    f"--viper-shard-manifest={manifest}",
                    f"--basetemp={work}/tmp",
                    "-o",
                    f"cache_dir={work}/cache",
                    f"--junitxml={result}",
                ],
                env=env,
                check=False,
            ).returncode
        # A narrow selection can leave some workers empty. The audit still
        # requires a nonempty global selection and all assigned IDs.
        if (
            status == 5
            and manifest.exists()
            and not json.loads(manifest.read_text())["selected"]
        ):
            return 0
        return status

    with ThreadPoolExecutor(max_workers=count) as pool:
        statuses = list(pool.map(run, range(1, count + 1)))
    if any(statuses):
        raise SystemExit(f"pytest shard exit codes: {statuses}")
    total = verify_manifests(
        list((reports / "manifests").glob("*/manifest.json")), count
    )
    print(f"Exact coverage: {total} selected tests across {count} shards")


def main() -> None:
    """Forward the selection after -- to each pytest worker."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, required=True)
    parser.add_argument("--reports", type=Path)
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.workers < 1 or len(args.pytest_args) < 2 or args.pytest_args[0] != "--":
        parser.error("expected --workers N -- PYTEST_ARGS")
    reports = args.reports
    if reports is None:
        reports = Path(tempfile.mkdtemp(prefix="viper-reports-"))
    else:
        reports.mkdir(parents=True)
    run_workers(args.workers, args.pytest_args[1:], reports)


if __name__ == "__main__":
    main()
