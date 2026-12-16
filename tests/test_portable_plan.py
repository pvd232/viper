"""Verify portable reports with the original producer, formula and row identities."""

from __future__ import annotations

import json
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from tests.test_entity_resolution import ROOT, _fit, _source
from tests.test_portable_expression import restart_separation
from viper import _subprocess as subprocess
from viper import portable
from viper._file_identity import identify_path
from viper.evidence import VerificationError
from viper.references import FileIdentity

ONE = 0x3F800000
THIRD = 0x3FD5555555555555
COLUMNS = ("x",)


@pytest.fixture(scope="module")
def checker() -> Path:
    """Build the exact Lean executable whose identity the plan will retain."""
    project = ROOT / "lean"
    subprocess.run(["lake", "build", "verifyPortableOutput"], cwd=project, check=True)
    return project / ".lake/build/bin/verifyPortableOutput"


def _example(
    checker: Path,
    artifact: Path,
    *,
    reverse: bool = False,
    ids: tuple[int, ...] = (13, 15, 21),
) -> portable.Plan:
    """Use distinct IDs 13 and 15 with identical weights to expose swapped rows."""
    file = _fit(
        keys=(13, 15, 21, 40, 50, 60),
        words=np.array([[ONE], [ONE], [0], [0], [ONE], [0]], dtype="<u4"),
        genes=COLUMNS,
    )
    artifact.write_bytes(file.read_bytes())
    a = portable.mean("A", COLUMNS, (0, 1, 2))
    b = portable.input("B", COLUMNS)
    c = portable.input("C", COLUMNS)
    d = portable.input("D", COLUMNS)
    delta = portable.vsub(c, b) if reverse else portable.vsub(b, c)
    return portable.plan(
        source=_source(file),
        inventory=FileIdentity.from_bytes(b"test inventory"),
        checker=identify_path(checker)[0],
        fields={
            "separation": restart_separation(a, b, c, d),
            "distance": portable.dot(delta, delta),
        },
        keys={"A": ids, "B": 40, "C": 50, "D": 60},
    )


def _answers(score: int = THIRD) -> bytes:
    """Encode the results one third and one as binary64 integers."""
    return json.dumps(
        [["separation", score], ["distance", 0x3FF0000000000000]]
    ).encode()


def _reload(
    saved: Path, expected: FileIdentity, artifact: Path, checker: Path
) -> tuple[portable.InputUse, ...]:
    """Reconstruct everything from saved data and the separately retained identity."""
    original = portable.Plan.restore(saved.read_bytes(), expected=expected)
    return portable.verify(original, _answers(), artifact=artifact, checker=checker)


def test_verify_in_fresh_process(tmp_path: Path, checker: Path) -> None:
    """Resolve every repeated use by ID, even for equal values and repeated subtrees."""
    artifact = tmp_path / "bank.npz"
    original = _example(checker, artifact)
    data = original.to_bytes()
    saved = tmp_path / "plan.json"
    saved.write_bytes(data)
    expected = FileIdentity.from_bytes(data)
    with ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        uses = pool.submit(_reload, saved, expected, artifact, checker).result(
            timeout=60
        )
    assert [(u.role, u.key, u.row) for u in uses if u.field == "distance"] == [
        ("B", 40, 3),
        ("C", 50, 4),
        ("B", 40, 3),
        ("C", 50, 4),
    ]
    assert [(u.key, u.row) for u in uses if u.role == "A"] == [
        (13, 0),
        (15, 1),
        (21, 2),
    ] * 2
    assert [u.field for u in uses] == ["separation"] * 12 + ["distance"] * 4


def test_equal_scores_different_plans(tmp_path: Path, checker: Path) -> None:
    """Reversing a difference preserves its square but changes the saved plan."""
    artifact = tmp_path / "bank.npz"
    first = _example(checker, artifact)
    other = _example(checker, artifact, reverse=True)
    assert first.source == other.source
    portable.verify(other, _answers(), artifact=artifact, checker=checker)
    expected = FileIdentity.from_bytes(first.to_bytes())
    with pytest.raises(VerificationError, match="original"):
        portable.Plan.restore(other.to_bytes(), expected=expected)


@pytest.mark.parametrize(
    "change", ["run", "attempt", "stage", "key", "checker", "inventory"]
)
def test_replaced_plan_field(tmp_path: Path, checker: Path, change: str) -> None:
    """Reject changes to the producer, arguments, inventory and checker."""
    data = _example(checker, tmp_path / "bank.npz").to_bytes()
    obj = json.loads(data)
    if change in {"run", "attempt", "stage"}:
        obj["source"][change] = {
            "run": "01J00000000000000000000001",
            "attempt": 2,
            "stage": "other",
        }[change]
    elif change == "key":
        obj["arguments"][0]["key"] = 15
    else:
        obj[change]["sha256"] = "0" * 64
    changed = portable.Plan.model_validate_json(json.dumps(obj)).to_bytes()
    with pytest.raises(VerificationError, match="original"):
        portable.Plan.restore(changed, expected=FileIdentity.from_bytes(data))


def test_swapped_equal_rows(tmp_path: Path, checker: Path) -> None:
    """A fresh plan still has to prove that key 15 is at the requested row."""
    artifact = tmp_path / "bank.npz"
    plan = _example(checker, artifact, ids=(15, 13, 21))
    with pytest.raises(VerificationError, match="wrong row"):
        portable.verify(plan, _answers(), artifact=artifact, checker=checker)


def test_verify_rejects_changes(tmp_path: Path, checker: Path) -> None:
    """Catch a one-bit error, a substitute executable and a changed artifact."""
    artifact = tmp_path / "bank.npz"
    plan = _example(checker, artifact)
    with pytest.raises(VerificationError, match="report verification failed"):
        portable.verify(plan, _answers(THIRD ^ 1), artifact=artifact, checker=checker)
    with pytest.raises(ValueError, match="byte-count mismatch"):
        portable.verify(plan, _answers(), artifact=artifact, checker=artifact)
    raw = artifact.read_bytes()
    artifact.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        portable.verify(plan, _answers(), artifact=artifact, checker=checker)


@pytest.mark.parametrize("change", ["missing", "extra", "wrong_count", "boolean"])
def test_exact_key_selection(tmp_path: Path, checker: Path, change: str) -> None:
    """Require one integer key for each named input and each selected row."""
    plan = _example(checker, tmp_path / "bank.npz")
    keys: dict[str, int | tuple[int, ...]] = {
        "A": (13, 15, 21),
        "B": 40,
        "C": 50,
        "D": 60,
    }
    if change == "missing":
        del keys["A"]
    elif change == "extra":
        keys["other"] = 13
    elif change == "wrong_count":
        keys["A"] = (13, 15)
    else:
        keys["C"] = True
    with pytest.raises(ValueError):
        portable.plan(
            source=plan.source,
            inventory=plan.inventory,
            checker=plan.checker,
            fields={item.name: item.expression for item in plan.fields},
            keys=keys,
        )


def test_formula_must_match_source_columns(tmp_path: Path, checker: Path) -> None:
    """Matching formula arguments can still disagree with the file's columns."""
    artifact = tmp_path / "bank.npz"
    original = _example(checker, artifact)
    wrong = portable.input("B", ("y",))
    plan = portable.plan(
        source=original.source,
        inventory=original.inventory,
        checker=original.checker,
        fields={"length_squared": portable.dot(wrong, wrong)},
        keys={"B": 40},
    )
    with pytest.raises(VerificationError, match="columns"):
        portable.verify(
            plan, b'[["length_squared",0]]', artifact=artifact, checker=checker
        )
