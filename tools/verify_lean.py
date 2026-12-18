"""Build VIPER's Lean targets, replay proofs and check all generated schemas."""

import argparse
import subprocess
import sys
from pathlib import Path

from viper._lean_replay import verify

ROOT = Path(__file__).resolve().parents[1]
LEAN = ROOT / "lean"


def main() -> None:
    """Replay library modules and check standalone entry points separately."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "modules", nargs="*", help="Limit replay to these library modules"
    )
    args = parser.parse_args()
    if args.modules:
        verify(LEAN, args.modules, verbose=True)
        return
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

    verify(
        LEAN,
        modules,
        targets=("probe", "verifyPortableOutput", "verifyScreen", "verifyColumns32"),
        verbose=True,
    )
    subprocess.run(["lake", "-q", "lean", "VerifyAxioms.lean"], cwd=LEAN, check=True)
    subprocess.run(
        [sys.executable, ROOT / "tools/generate_library.py"], cwd=ROOT, check=True
    )
    subprocess.run(
        [sys.executable, ROOT / "tools/generate_lean_models.py"], cwd=ROOT, check=True
    )


if __name__ == "__main__":
    main()
