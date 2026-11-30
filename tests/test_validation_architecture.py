"""Tests for validation tiers and Python access boundaries."""

import argparse
import ast
import json
from pathlib import Path

import pytest

from tests.conftest import DOMAIN_BY_MODULE, TIER_BY_MODULE
from tests.sharding import parse_shard, shard_nodeids, verify_manifests
from viper import _subprocess as subprocess
from viper.repository import PathError, resolve_execution_path, resolve_path

ROOT = Path(__file__).parents[1]


def _redundant_private_modules(source_root: Path) -> list[Path]:
    """Find private modules nested beneath an already private package."""
    violations: list[Path] = []
    for path in source_root.rglob("_*.py"):
        if path.name == "__init__.py":
            continue
        relative = path.relative_to(source_root)
        if any(part.startswith("_") for part in relative.parts[:-1]):
            violations.append(relative)
    return sorted(violations)


def _shared_private_symbols(source_root: Path) -> list[tuple[Path, int, str]]:
    """Find Viper-owned private symbols imported across its module boundaries."""
    violations: list[tuple[Path, int, str]] = []
    for path in source_root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            if (
                node.level == 0
                and (node.module or "").split(".")[0] != source_root.name
            ):
                continue
            for imported in node.names:
                if imported.name.startswith("_") and not imported.name.startswith("__"):
                    violations.append(
                        (path.relative_to(source_root), node.lineno, imported.name)
                    )
    return sorted(violations)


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


def test_source_tree_uses_one_private_boundary() -> None:
    """Accept the completed source tree under both access-boundary rules."""
    source_root = Path(__file__).parents[1] / "src" / "viper"

    assert _redundant_private_modules(source_root) == []
    assert _shared_private_symbols(source_root) == []


def test_private_package_rejects_an_underscored_module(tmp_path: Path) -> None:
    """Reject a second private marker beneath a private package."""
    source_root = tmp_path / "viper"
    module = source_root / "_runtime" / "_process.py"
    module.parent.mkdir(parents=True)
    module.write_text("def launch():\n    return None\n", encoding="utf-8")

    assert _redundant_private_modules(source_root) == [Path("_runtime/_process.py")]


@pytest.mark.parametrize(
    "declaration",
    (
        "from ._attempt import _execute_attempt\n",
        "from viper.execution._attempt import _execute_attempt\n",
    ),
)
def test_cross_module_import_rejects_an_underscored_symbol(
    tmp_path: Path, declaration: str
) -> None:
    """Reject relative and absolute imports of a Viper-owned private symbol."""
    source_root = tmp_path / "viper"
    module = source_root / "execution" / "_run.py"
    module.parent.mkdir(parents=True)
    module.write_text(
        declaration,
        encoding="utf-8",
    )

    assert _shared_private_symbols(source_root) == [
        (Path("execution/_run.py"), 1, "_execute_attempt")
    ]


def test_external_private_imports_do_not_define_viper_access_boundaries(
    tmp_path: Path,
) -> None:
    """Accept NumPy constructors without exempting Viper's private helpers."""
    source_root = tmp_path / "viper"
    source_root.mkdir()
    (source_root / "resume.py").write_text(
        "from numpy._core.multiarray import _reconstruct\n"
        "from viper_like.module import _external\n"
        "from viper.resume import _restore\n",
        encoding="utf-8",
    )
    assert _shared_private_symbols(source_root) == [(Path("resume.py"), 3, "_restore")]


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


def test_operations_resolve_project_root_once() -> None:
    """Resolve each selected project root once at its operation boundary."""
    source = ast.parse((ROOT / "src/viper/api.py").read_text(encoding="utf-8"))
    expected_calls = {
        "preflight": 1,
        "execute_stage": 1,
        "freeze_stage_plan": 1,
        "run_request": 1,
        "retry_request": 1,
        "execute_benchmark": 1,
        "plan_diff": 2,
        "verify_run": 1,
        "lineage": 1,
        "compare_runs": 2,
        "verify_benchmark": 1,
        "verify_pointer": 1,
    }
    functions = {
        node.name: node for node in source.body if isinstance(node, ast.FunctionDef)
    }
    for name, expected in expected_calls.items():
        calls = tuple(
            node
            for node in ast.walk(functions[name])
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "_root"
        )
        assert len(calls) == expected, name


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
