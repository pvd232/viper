"""Exercise exact module selection against the pinned Lean checker."""

import json
import os
from pathlib import Path

import pytest

from tools import verify_lean
from viper import _lean_replay
from viper import _subprocess as subprocess


def _run(
    root: Path, modules: list[str], *, threads: int = 1
) -> subprocess.CompletedProcess[str]:
    build = root / ".lake/build/lib/lean"
    return subprocess.run(
        ["lean", verify_lean.LEAN / "VerifyModules.lean"],
        cwd=root,
        env={
            **os.environ,
            "LEAN_PATH": str(build),
            "LEAN_NUM_THREADS": str(threads),
            "VIPER_REPLAY_MODULES": json.dumps(modules),
        },
        text=True,
        capture_output=True,
    )


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Compile a real module alongside an invalid, unrequested descendant."""
    tmp_path = tmp_path_factory.mktemp("replay")
    (tmp_path / "lean-toolchain").write_bytes(
        (verify_lean.LEAN / "lean-toolchain").read_bytes()
    )
    build = tmp_path / ".lake/build/lib/lean"
    (build / "Sample").mkdir(parents=True)
    (tmp_path / "Sample.lean").write_text("theorem sample : 1 = 1 := rfl\n")
    subprocess.run(
        ["lean", "-o", build / "Sample.olean", "Sample.lean"],
        cwd=tmp_path,
        check=True,
    )
    (build / "Sample/Stale.olean").write_bytes(b"invalid")
    (build / "Alias.olean").symlink_to(build / "Sample.olean")
    return tmp_path


def test_only_replay_exact_names(project: Path) -> None:
    """A prefix match would also try to load the malformed descendant."""
    result = _run(project, ["Sample"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == ["replaying Sample"]


@pytest.mark.parametrize(
    ("names", "error"),
    [
        ([], "empty replay inventory"),
        (["Sample", "Sample"], "duplicate replay target"),
        (["Sample.Absent"], "missing compiled module"),
        (["Sample", "Sample.Stale"], "kernel replay failed for Sample.Stale"),
    ],
)
def test_invalid_inventory(project: Path, names: list[str], error: str) -> None:
    """Reject omissions, duplicates and errors returned by a replay task."""
    result = _run(project, names, threads=4)
    assert result.returncode != 0
    assert error in result.stdout + result.stderr


def test_reject_redirected_artifact(project: Path) -> None:
    """The target's compiled contents must resolve inside the expected tree."""
    result = _run(project, ["Alias"])
    assert result.returncode != 0
    assert "unexpected module path" in result.stdout + result.stderr


def test_detect_repeated_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """A repeated success cannot replace a missing module with the same count."""
    result = subprocess.CompletedProcess([], 0, stdout="replaying A\nreplaying A\n")
    monkeypatch.setattr(_lean_replay.subprocess, "run", lambda *a, **kw: result)
    with pytest.raises(RuntimeError, match="coverage mismatch"):
        _lean_replay.verify(verify_lean.LEAN, ["A", "B"])
