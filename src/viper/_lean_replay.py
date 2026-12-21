"""Run the same parallel Lean kernel replay for project and library modules."""

import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

from . import _subprocess as subprocess
from ._binaries import packaged


def verify(
    project: Path,
    modules: list[str],
    *,
    targets: tuple[str, ...] = (),
    verbose: bool = False,
) -> None:
    """Build once and replay every requested module exactly once in parallel."""
    if (
        not modules
        or len(set(modules)) != len(modules)
        or any(
            not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*", m)
            for m in modules
        )
    ):
        raise ValueError("expected distinct Lean module names")
    runner = packaged("VerifyModules.lean") or (
        Path(__file__).resolve().parents[2] / "lean/VerifyModules.lean"
    )
    build = subprocess.run(
        ["lake", "build", *targets, *modules],
        cwd=project,
        stdout=None if verbose else subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if build.returncode:
        raise ValueError(f"Lean build failed: {build.stdout or project}")
    result = subprocess.run(
        ["lake", "env", "lean", str(runner)],
        cwd=project,
        env={**os.environ, "VIPER_REPLAY_MODULES": json.dumps(modules)},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if verbose:
        sys.stdout.write(result.stdout)
    if result.returncode:
        raise ValueError(f"Lean kernel replay failed: {result.stdout}")
    observed = Counter(
        line.removeprefix("replaying ")
        for line in result.stdout.splitlines()
        if line.startswith("replaying ")
    )
    expected = Counter(modules)
    if observed != expected:
        raise RuntimeError(
            f"Kernel replay coverage mismatch. Missing {expected - observed}, "
            f"unexpected {observed - expected}"
        )
