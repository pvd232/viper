"""Check formal inventory mismatches and the independent host review signal."""

import ast
from pathlib import Path

import pytest

from tools import generate_library as library

ENTRY: library.Module = (
    "config.py",
    [],
    [
        (
            "Plan",
            "config",
            ["Base"],
            [],
            [
                ("width", "value", "int", "64"),
                ("name", "value", "str", None),
            ],
        )
    ],
)


def _drift(source: str) -> list[str]:
    """Check an in-memory declaration without importing user code."""
    return library.schema_drift(ENTRY, ast.parse(source))


def test_layout_and_formatting() -> None:
    """Equivalent Python syntax and inherited behavior preserve the inventory."""
    assert _drift("class Plan(Base):\n width: (int) = (64)\n name: str") == []


@pytest.mark.parametrize(
    ("source", "detail"),
    [
        ("class New: pass", "New has no Lean declaration"),
        ("", "Plan missing in Python"),
        ("class Plan(Other): pass", "Plan bases"),
        ("class Plan(Base):\n rate: int", "Plan.rate has no Lean field"),
        ("class Plan(Base): pass", "Plan.width missing in Python"),
        ("class Plan(Base):\n width: float = 64", "Plan.width differs"),
        ("class Plan(Base):\n width: int = 65", "Lean width: int = 64"),
        ("class Plan(Base):\n width: int", "Plan.width differs"),
        ("class Plan(Base):\n name: str\n width: int = 64", "field order"),
        ("class Plan(Base):\n width: int\n width: int", "repeated Python field"),
    ],
)
def test_schema_mismatch(source: str, detail: str) -> None:
    """Failures identify the class or field and the direction of drift."""
    assert any(detail in issue for issue in _drift(source))


def test_behavior_outside_inventory() -> None:
    """Find aliases, dynamic models and conditional fields without executing them."""
    tree = ast.parse("""
from pydantic import create_model as make, field_validator as check
Generated = make("Generated", x=(int, ...))
class Plan(Base):
    model_config = ConfigDict(strict=True)
    if enabled:
        x: int
    @check("x")
    def positive(self): return 1
    @pydantic.computed_field
    def scale(self): return 2
    def ordinary(self): return 3
""")
    assert set(library.schema_behavior(tree)) == {
        "Plan declaration",
        "Plan.model_config",
        "Plan.positive",
        "Plan.scale",
        "Plan conditional fields",
        "dynamic schema Generated",
    }


def test_review_compares_behavior(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Report a changed validator even if its signature and every field match."""
    path = "src/viper/config.py"
    old = """class Plan(Base):
    x: int
    @field_validator("x")
    def validate(cls, x): return x
    @model_serializer
    def dump(self): return self.x
"""
    responses = {"rev-parse": "abc", "diff": path, "ls-tree": path, "show": old}

    def output(args: list[str], **_kwargs: object) -> str:
        return responses[args[1]]

    monkeypatch.setattr(library, "ROOT", tmp_path)
    monkeypatch.setattr(library.subprocess, "check_output", output)
    target = tmp_path / path
    target.parent.mkdir(parents=True)
    target.write_text("\n" + old.replace("return x", "return abs(x)"))
    library.review_behavior("base")
    report = capsys.readouterr().out
    assert "Plan.validate changed" in report
    assert "Plan.dump" not in report
    assert "Plan declaration" not in report
    assert "No Lean source changed" in report
    # Copying a host field into the inventory leaves its semantics open.
    responses["diff"] = path + "\0lean/Ontology/Library.lean"
    target.write_text(old.replace("x: int", "x: int = 42"))
    library.review_behavior("base")
    report = capsys.readouterr().out
    assert "Plan declaration changed" in report
    assert "Only the Lean inventory changed" in report
    target.unlink()
    library.review_behavior("base")
    assert "Plan.dump removed" in capsys.readouterr().out


def test_audit_imports_ontology() -> None:
    """Every new ontology module must enter the redundancy scan."""
    root = library.ROOT / "lean"
    reviewed = (root / "VerifyRedundancy.lean").read_text().splitlines()
    paths = [root / "Ontology.lean", *(root / "Ontology").rglob("*.lean")]
    for path in paths:
        module = ".".join(path.relative_to(root).with_suffix("").parts)
        assert f"import {module}" in reviewed
