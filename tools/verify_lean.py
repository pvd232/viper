"""Build VIPER's Lean targets, replay proofs and check all generated schemas."""

import argparse
import os
import shlex
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
LEAN = ROOT / "lean"


def build_stage_reuse() -> None:
    """Link only the scalar Lean export. Fail if it needs the Lean runtime."""
    subprocess.run(["lake", "build", "+StageProvenance:c"], cwd=LEAN, check=True)
    prefix = subprocess.check_output(["lean", "--print-prefix"], cwd=LEAN, text=True)
    build = LEAN / ".lake/build"
    target = build / "bin/stage_reuse.so"
    target.parent.mkdir(parents=True, exist_ok=True)
    # Use a separate section per function. Discard boxed wrappers, module
    # initialization and unrelated definitions, leaving one integer function.
    flags = [
        "-O3",
        "-fPIC",
        "-ffunction-sections",
        "-fdata-sections",
        "-DLEAN_EXPORTING",
    ]
    with TemporaryDirectory(dir=target.parent) as directory:
        tmp = Path(directory) / target.name
        if sys.platform == "darwin":
            flags += [
                "-dynamiclib",
                "-Wl,-dead_strip",
                "-Wl,-exported_symbol,_viper_result_pair_v2",
                "-Wl,-install_name,@rpath/stage_reuse.so",
            ]
        elif sys.platform == "linux":
            exports = Path(directory) / "exports"
            exports.write_text("{ global: viper_result_pair_v2; local: *; };\n")
            flags += [
                "-shared",
                "-Wl,--gc-sections,-z,defs",
                f"-Wl,--version-script={exports}",
            ]
        else:
            raise RuntimeError("Stage reuse requires macOS or Linux")
        subprocess.run(
            [
                *shlex.split(os.environ.get("CC", "clang")),
                *flags,
                "-I",
                Path(prefix.strip()) / "include",
                build / "ir/StageProvenance.c",
                "-o",
                tmp,
            ],
            check=True,
        )
        # Replacing the file keeps an already-loaded library valid in other processes.
        tmp.replace(target)


def main() -> None:
    """Replay library modules and check standalone entry points separately."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "modules", nargs="*", help="Limit replay to these library modules"
    )
    parser.add_argument(
        "--build-stage-reuse",
        action="store_true",
        help="Build the native reuse decision only",
    )
    args = parser.parse_args()
    if args.build_stage_reuse:
        build_stage_reuse()
        return

    # Wheel builds need only the standard library and the pinned Lean compiler.
    from viper._lean_replay import verify  # noqa: PLC0415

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
            "VerifyRedundancy.lean",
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
        ["lake", "env", "lean", "VerifyRedundancy.lean"], cwd=LEAN, check=True
    )
    subprocess.run(
        [sys.executable, ROOT / "tools/generate_library.py"], cwd=ROOT, check=True
    )
    subprocess.run(
        [sys.executable, ROOT / "tools/generate_lean_models.py"], cwd=ROOT, check=True
    )


if __name__ == "__main__":
    main()
