"""Build the Lean restart checker and record this host's verified binary64 results."""

import hashlib
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEAN = ROOT / "lean"
LAKE = shutil.which("lake") or str(Path.home() / ".elan/bin/lake")
TARGET = "verifyPortableOutput"


def _digest(data: bytes) -> str:
    """Return the SHA-256 digest of an exact byte sequence."""
    return hashlib.sha256(data).hexdigest()


def _source_digest() -> str:
    """Bind both hosts to the same Lean sources, build settings and Python runner."""
    paths = [
        *sorted((LEAN / "Portable").glob("*.lean")),
        LEAN / "VerifyPortableOutput.lean",
        LEAN / "lakefile.toml",
        LEAN / "lake-manifest.json",
        LEAN / "lean-toolchain",
        Path(__file__).resolve(),
    ]
    sources = {
        path.relative_to(ROOT).as_posix(): _digest(path.read_bytes()) for path in paths
    }
    return _digest(json.dumps(sources, sort_keys=True).encode())


def main() -> None:
    """Run the native verifier and emit digests with the ordered binary64 report."""
    subprocess.run(
        [LAKE, "-q", "build", TARGET],
        cwd=LEAN,
        stdout=sys.stderr,
        check=True,
    )
    checker = LEAN / ".lake/build/bin" / TARGET
    report = json.loads(subprocess.check_output([checker], cwd=LEAN))
    results = report["results"]
    if not results:
        raise RuntimeError("Lean returned no numerical results")

    # Preserve role and result ordering in both cross-host comparisons.
    input_bytes = json.dumps(report["inputs"], separators=(",", ":")).encode()
    result_bytes = json.dumps(results, separators=(",", ":")).encode()
    evidence = {
        "environment": {
            "os": platform.system(),
            "architecture": platform.machine(),
            "lean": subprocess.check_output(
                [LAKE, "env", "lean", "--version"],
                cwd=LEAN,
                text=True,
            ).strip(),
        },
        "source_sha256": _source_digest(),
        "input_sha256": _digest(input_bytes),
        "checker_sha256": _digest(checker.read_bytes()),
        "result_sha256": _digest(result_bytes),
        "results": [
            {"name": name, "binary64": f"0x{bits:016x}"} for name, bits in results
        ],
    }
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
