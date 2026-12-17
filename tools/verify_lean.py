"""Build VIPER's Lean targets, replay proofs and check all generated schemas."""

import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEAN = ROOT / "lean"


def _replay(modules: list[str]) -> None:
    """Require one successful kernel replay per build target, in any order."""
    result = subprocess.run(
        ["lake", "env", "lean", "VerifyModules.lean"],
        cwd=LEAN,
        env={**os.environ, "VIPER_REPLAY_MODULES": json.dumps(modules)},
        stdout=subprocess.PIPE,
        text=True,
    )
    sys.stdout.write(result.stdout)
    result.check_returncode()
    observed = Counter(
        line.removeprefix("replaying ")
        for line in result.stdout.splitlines()
        if line.startswith("replaying ")
    )
    expected = Counter(modules)
    if not expected or observed != expected:
        raise RuntimeError(
            f"Kernel replay coverage mismatch. Missing {expected - observed}, "
            f"unexpected {observed - expected}"
        )


def main() -> None:
    """Replay library modules and check standalone entry points separately."""
    modules = []
    for source in sorted(LEAN.rglob("*.lean")):
        relative = source.relative_to(LEAN)
        if any(part.startswith(".") for part in relative.parts):
            continue
        if relative.as_posix() in {
            "Main.lean",
            "VerifyScreen.lean",
            "VerifyColumns32.lean",
            "VerifyPortableOutput.lean",
            "VerifyAxioms.lean",
            "VerifyModules.lean",
            "GenerateSchema.lean",
            "GenerateLibrary.lean",
        }:
            continue
        modules.append(".".join(relative.with_suffix("").parts))

    subprocess.run(
        [
            "lake",
            "build",
            "probe",
            "verifyPortableOutput",
            "verifyScreen",
            "verifyColumns32",
            *modules,
        ],
        cwd=LEAN,
        check=True,
    )
    _replay(modules)
    subprocess.run(["lake", "-q", "lean", "VerifyAxioms.lean"], cwd=LEAN, check=True)
    subprocess.run(
        [sys.executable, ROOT / "tools/generate_library.py"], cwd=ROOT, check=True
    )
    subprocess.run(
        [sys.executable, ROOT / "tools/generate_lean_models.py"], cwd=ROOT, check=True
    )


if __name__ == "__main__":
    main()
