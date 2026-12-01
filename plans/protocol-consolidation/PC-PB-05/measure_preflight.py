"""Measure a fixed local preflight workload before and after consolidation."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from tests.test_authoring import _compiled_plan
from viper import preflight
from viper.authoring import freeze_run_plan

with TemporaryDirectory(prefix="viper-preflight-measure-") as directory:
    root = Path(directory).resolve()
    _, draft = _compiled_plan(root)
    frozen = freeze_run_plan(root, draft)
    run_path = root / frozen.reference.stored_at.path
    source = root / "project/plan.py"
    raw = source.read_bytes()
    counts = Counter()
    read_bytes = Path.read_bytes
    sha256 = hashlib.sha256
    git_bytes = preflight._git_bytes
    instantiate_config = preflight.instantiate_config

    def read(path):
        if path == source:
            counts["source_reads"] += 1
        return read_bytes(path)

    def digest(data=b"", **kwargs):
        if data == raw:
            counts["source_sha256"] += 1
        return sha256(data, **kwargs)

    def git(*args, **kwargs):
        counts["git_file_reads"] += 1
        return git_bytes(*args, **kwargs)

    def config_validation(*args, **kwargs):
        counts["config_validations"] += 1
        return instantiate_config(*args, **kwargs)

    trials = []
    for _ in range(int(sys.argv[1]) if len(sys.argv) > 1 else 3):
        counts.clear()
        with patch.object(Path, "read_bytes", read), patch.object(
            hashlib, "sha256", digest
        ), patch.object(preflight, "_git_bytes", git), patch.object(
            preflight, "instantiate_config", config_validation
        ):
            start = perf_counter()
            report = preflight.preflight_plan(root, run_path, plan=frozen.reference)
            elapsed = perf_counter() - start
        metric = next(check for check in report.checks if check.code == "metric.implementation")
        assert metric.status == "pass", metric
        trials.append({"seconds": elapsed, **dict(counts), "metric_check": metric.status})
    print(json.dumps({"python": sys.version.split()[0], "trials": trials}, indent=2))
