"""Tests for validation tiers and Python access boundaries."""

import argparse
import ast
import json
from pathlib import Path

import pytest

from tests.conftest import DOMAIN_BY_MODULE, TIER_BY_MODULE
from tests.sharding import (
    parse_shard,
    recorded_timings,
    shard_nodeids,
    verify_manifests,
)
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
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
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


def test_timing_shards_balance_slow_examples() -> None:
    """Pair long examples with short ones independent of collection order."""
    costs = {"a": 9000, "b": 3000, "c": 7000, "d": 1000}
    nodes = list(costs)
    assert shard_nodeids(nodes, 1, 2, costs) == {"a", "d"}
    assert shard_nodeids(nodes[::-1], 2, 2, costs) == {"b", "c"}
    assert shard_nodeids([*nodes, "new"], 1, 2, costs) == {"a", "d", "new"}
    with pytest.raises(ValueError, match="duplicate"):
        shard_nodeids([*nodes, "a"], 1, 2, costs)


def test_recorded_timings_preserve_parameter_ids(tmp_path: Path) -> None:
    """Ignore failed and skipped samples and combine successful observations."""
    (tmp_path / "results.xml").write_text(
        "<testsuite>"
        '<testcase classname="tests.test_cli" name="test_run[a/b.py]" time="2"/>'
        '<testcase classname="tests.test_cli" name="test_run[a/b.py]" time="4"/>'
        '<testcase classname="tests.test_cli" name="test_bad"><failure/></testcase>'
        '<testcase classname="tests.test_cli" name="test_skip"><skipped/></testcase>'
        "</testsuite>"
    )
    assert recorded_timings([tmp_path]) == {"tests/test_cli.py::test_run[a/b.py]": 3000}
