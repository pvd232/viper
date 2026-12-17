"""Build VIPER's Lean targets, replay proofs and check all generated schemas."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEAN = ROOT / "lean"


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
    subprocess.run(["lake", "env", "leanchecker", "-v", *modules], cwd=LEAN, check=True)
    subprocess.run(["lake", "-q", "lean", "VerifyAxioms.lean"], cwd=LEAN, check=True)
    subprocess.run(
        [sys.executable, ROOT / "tools/generate_library.py"], cwd=ROOT, check=True
    )
    subprocess.run(
        [sys.executable, ROOT / "tools/generate_lean_models.py"], cwd=ROOT, check=True
    )


if __name__ == "__main__":
    main()
