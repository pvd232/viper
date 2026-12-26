"""Tests for validation tiers and Python access boundaries."""

import argparse
import ast
import json
import os
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from tests import sharding
from tests.conftest import DOMAIN_BY_MODULE, TIER_BY_MODULE
from tests.sharding import parse_shard, shard_nodeids, verify_manifests
from viper import _subprocess as subprocess
from viper.repository import PathError, resolve_execution_path, resolve_path

ROOT = Path(__file__).parents[1]


def test_imports_are_module_level() -> None:
    """Require direct module-level imports in production code and tests."""
    violations = []
    for root in (ROOT / "src/viper", ROOT / "tests"):
        for path in sorted((*root.rglob("*.py"), *root.rglob("*.pyi"))):
            module = ast.parse(path.read_bytes(), filename=str(path))
            for node in ast.walk(module):
                if (
                    isinstance(node, (ast.Import, ast.ImportFrom))
                    and node not in module.body
                ):
                    violations.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not violations, "\n".join(violations)


def test_every_test_module_has_one_tier_and_domain() -> None:
    """Require every collected test module to declare both classifications."""
    tests_root = Path(__file__).parent
    modules = {path.stem for path in tests_root.glob("test_*.py")}

    assert TIER_BY_MODULE.keys() == DOMAIN_BY_MODULE.keys()
    assert set(TIER_BY_MODULE) == modules
    assert set(TIER_BY_MODULE.values()) <= {
        "unit",
        "contract",
        "integration",
        "release",
    }


def test_project_paths_reject_symlinks(tmp_path: Path) -> None:
    """Reject project paths containing traversal or descendant symlinks."""
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "outside.csv"
    outside.write_text("value\n1\n", encoding="utf-8")
    inputs = root / "inputs"
    inputs.mkdir()
    (inputs / "link.csv").symlink_to(outside)
    with pytest.raises(PathError, match="symlink"):
        resolve_path(root, "inputs/link.csv", operation="read")
    with pytest.raises(PathError, match="escapes"):
        resolve_path(root, "../outside.csv", operation="read")


def test_execution_paths_accept_ancestor_aliases_but_reject_internal_links(
    tmp_path: Path,
) -> None:
    """Normalize workspace aliases without following descendant symlinks."""
    container = tmp_path / "container"
    container.mkdir()
    root = container / "project"
    root.mkdir()
    subprocess.run(("git", "init", "--quiet", str(root)), check=True)
    (root / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    path = root / "spec.yaml"
    path.write_text("plan")
    alias = tmp_path / "alias"
    alias.symlink_to(container, target_is_directory=True)
    aliased = alias / "project/spec.yaml"
    for supplied in (None, alias / "project", root):
        assert resolve_execution_path(aliased, supplied) == (
            root.resolve(),
            path.resolve(),
        )
    linked = root / "linked.yaml"
    linked.symlink_to(path)
    with pytest.raises(PathError, match="symlink"):
        resolve_execution_path(linked)


@pytest.mark.parametrize("value", ["0/8", "9/8", "1/0", "1", "a/8", "1/2/3"])
def test_invalid_test_shard_is_rejected(value: str) -> None:
    """Reject invalid selections instead of silently omitting tests."""
    with pytest.raises(argparse.ArgumentTypeError):
        parse_shard(value)


def test_shards_cover_the_selected_collection(tmp_path: Path) -> None:
    """Require an exact, balanced partition of the original selected IDs."""
    nodes = [f"tests/test_workflow.py::test_case[{i}]" for i in range(279)]
    count = 8
    paths = []
    assigned: set[str] = set()
    sizes = []
    for index in range(1, count + 1):
        assert parse_shard(f"{index}/{count}") == (index, count)
        selected = shard_nodeids(list(reversed(nodes)), index, count)
        assert not assigned.intersection(selected)
        assigned.update(selected)
        sizes.append(len(selected))
        path = tmp_path / f"{index}.json"
        path.write_text(
            json.dumps(
                {
                    "index": index,
                    "count": count,
                    "collected": sorted(nodes),
                    "selected": sorted(selected),
                }
            ),
            encoding="utf-8",
        )
        paths.append(path)
    assert assigned == set(nodes)
    assert max(sizes) - min(sizes) <= 1
    assert verify_manifests(paths, count) == len(nodes)

    with pytest.raises(ValueError, match="missing or extra"):
        verify_manifests(paths[:-1], count)
    with pytest.raises(ValueError, match="duplicate or inconsistent"):
        verify_manifests([paths[0], *paths[:-1]], count)
    original = json.loads(paths[-1].read_text(encoding="utf-8"))
    paths[-1].write_text(json.dumps({**original, "selected": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="assignment differs"):
        verify_manifests(paths, count)
    paths[-1].write_text(
        json.dumps({**original, "collected": original["collected"][:-1]}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="collected different"):
        verify_manifests(paths, count)


def test_worker_slots_respects_host_and_ancestor_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bound concurrent process trees by both host and inherited slice limits."""
    monkeypatch.setattr(os, "sched_getaffinity", lambda _: set(range(8)), raising=False)
    proc = tmp_path / "proc"
    (proc / "self").mkdir(parents=True)
    (proc / "self/cgroup").write_text("0::/project/worker\n")
    (proc / "meminfo").write_text(f"MemAvailable: {11 * 1024**2} kB\n")
    cgroups = tmp_path / "cgroups"
    project = cgroups / "project"
    (project / "worker").mkdir(parents=True)

    def slots() -> int:
        return sharding.worker_slots(proc=proc, cgroups=cgroups)

    assert slots() == 4
    (project / "cpu.max").write_text("250000 100000")
    assert slots() == 2
    (project / "memory.max").write_text(str(3 * 1024**3))
    (project / "memory.current").write_text(str(2 * 1024**3))
    assert slots() == 1
    (project / "memory.max").write_text("max")
    (project / "memory.high").write_text(str(4 * 1024**3))
    assert slots() == 1
    (proc / "meminfo").unlink()
    assert slots() == 1


@pytest.mark.parametrize("failed", [None, 3])
def test_run_gate_retains_and_checks_all_shards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failed: int | None
) -> None:
    """Queue every shard, preserve distinct paths, and propagate test failures."""
    nodes = [f"tests/test_case.py::test_{i}" for i in range(12)]

    def run(command: tuple[str, ...], **kwargs: object) -> CompletedProcess:
        def option(name: str) -> str:
            return next(
                arg.split("=", 1)[1] for arg in command if arg.startswith(name + "=")
            )

        assert command[1:7] == ("-m", "pytest", "tests", "-q", "-m", "not live_cuda")
        index, count = parse_shard(option("--viper-shard"))
        path = Path(option("--viper-shard-manifest"))
        assert Path(option("--basetemp")) == tmp_path / "work" / f"shard-{index}"
        assert Path(option("--junitxml")) == tmp_path / "results" / f"shard-{index}.xml"
        path.parent.mkdir()
        path.write_text(
            json.dumps(
                {
                    "index": index,
                    "count": count,
                    "collected": sorted(nodes),
                    "selected": sorted(shard_nodeids(nodes, index, count)),
                }
            )
        )
        return CompletedProcess(command, int(index == failed))

    monkeypatch.setattr(sharding.subprocess, "run", run)
    assert sharding.run_gate("not live_cuda", tmp_path, 2) == int(failed is not None)
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["selected_tests"] == len(nodes)
    assert summary["exit_codes"] == [0, 0, int(failed == 3), 0]
    assert len(list((tmp_path / "logs").glob("*.log"))) == 4
