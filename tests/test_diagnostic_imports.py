"""Keep parent-only dependencies out of diagnostic worker startup."""

import sys

from viper import _subprocess as subprocess


def test_fresh_diagnostic_worker_imports() -> None:
    """Loading a metric's ZeroNorm exception keeps the worker lightweight."""
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
from typing import get_type_hints

before = set(sys.modules)
from viper._workers import diagnostic
from viper.diagnostics import ZeroNorm, plan, source

assert ZeroNorm is diagnostic.ZeroNorm
assert get_type_hints(plan) and get_type_hints(source)
parent = {"viper.authoring", "viper.evidence", "viper.catalog", "httpx"}
unexpected = parent.intersection(set(sys.modules) - before)
assert not unexpected, unexpected
""",
        ],
        check=True,
    )
