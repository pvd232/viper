"""Verify metric results with the original producer, formula and row identities."""

from __future__ import annotations

import json
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from tests import _compiler as portable
from tests.test_entity_resolution import ROOT, _fit, _source
from tests.test_portable_expression import restart_separation
from viper import _portable_execution, diagnostics
from viper import _subprocess as subprocess
from viper._file_identity import identify_path
from viper.evidence import VerificationError
from viper.references import _FileIdentity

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
        inventory=_FileIdentity._from_bytes(b"test inventory"),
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
    saved: Path, expected: _FileIdentity, artifact: Path, checker: Path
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
    expected = _FileIdentity._from_bytes(data)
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
    expected = _FileIdentity._from_bytes(first.to_bytes())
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
        obj["keys"][0] = 15
    else:
        obj[change]["sha256"] = "0" * 64
    changed = portable.Plan.model_validate_json(json.dumps(obj)).to_bytes()
    with pytest.raises(VerificationError, match="original"):
        portable.Plan.restore(changed, expected=_FileIdentity._from_bytes(data))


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
    with pytest.raises(VerificationError, match="result verification failed"):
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


def test_execute_and_reload_in_fresh_process(tmp_path: Path, checker: Path) -> None:
    """Reopen both original executions from a new interpreter and a trusted plan."""
    artifact = tmp_path / "bank.npz"
    plan = _example(checker, artifact)
    owner = diagnostics.new_origin("portable")
    ref = _portable_execution.execute(
        plan, artifact=artifact, checker=checker, origin=owner, store=tmp_path
    )
    with ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        record = pool.submit(
            _portable_execution.audit,
            plan,
            ref,
            artifact=artifact,
            checker=checker,
            store=tmp_path,
        ).result(timeout=60)
    left, right = record.measurement, record.verification
    assert left.trace.execution == ref.authorization.measurement
    assert right.trace.execution == ref.authorization.verification
    assert left.trace.execution != right.trace.execution
    assert left.trace.authorization == right.trace.authorization
    assert ref.authorization.origin == owner
    assert (
        left.result
        == right.result
        == (
            ("separation", THIRD),
            ("distance", 0x3FF0000000000000),
        )
    )
    assert left.input_uses() == right.input_uses()
    assert [(u.role, u.key, u.row) for u in left.input_uses()[-4:]] == [
        ("B", 40, 3),
        ("C", 50, 4),
        ("B", 40, 3),
        ("C", 50, 4),
    ]
    assert left.trace.purpose == "measurement" and right.trace.purpose == "verification"
    assert record.measurement.result[1][0] == "distance"

    with pytest.raises(VerificationError, match="duplicate invocation"):
        _portable_execution.execute(
            plan, artifact=artifact, checker=checker, origin=owner, store=tmp_path
        )
    # Reversing the difference preserves the numeric answer.
    other = _example(checker, artifact, reverse=True)
    with pytest.raises(VerificationError, match="different portable plan"):
        _portable_execution.audit(
            other, ref, artifact=artifact, checker=checker, store=tmp_path
        )
    with pytest.raises(ValueError, match="byte-count mismatch"):
        _portable_execution.audit(
            plan, ref, artifact=artifact, checker=artifact, store=tmp_path
        )
    raw = artifact.read_bytes()
    artifact.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        _portable_execution.audit(
            plan, ref, artifact=artifact, checker=checker, store=tmp_path
        )
    artifact.write_bytes(raw)

    path = tmp_path / owner.file
    data = path.read_bytes()
    path.write_bytes(data + b" ")
    with pytest.raises(VerificationError, match="file changed"):
        _portable_execution.audit(
            plan, ref, artifact=artifact, checker=checker, store=tmp_path
        )
    path.write_bytes(data)
    path.with_name("authorization.json").write_bytes(b"{}")
    with pytest.raises(VerificationError, match="authorization"):
        _portable_execution.audit(
            plan, ref, artifact=artifact, checker=checker, store=tmp_path
        )


def test_recheck_matching_forgery_on_reload(tmp_path: Path, checker: Path) -> None:
    """Even a replacement file with a matching digest must pass the exact check."""
    artifact = tmp_path / "bank.npz"
    plan = _example(checker, artifact)
    owner = diagnostics.new_origin("portable")
    ref = _portable_execution.execute(
        plan, artifact=artifact, checker=checker, origin=owner, store=tmp_path
    )
    path = tmp_path / owner.file
    original = path.read_bytes()
    for change in ("answers", "rows", "reused_id", "wrong_owner", "purpose"):
        obj = json.loads(original)
        for purpose in ("measurement", "verification"):
            child = obj[purpose]
            if change == "answers":
                child["result"][0][1] ^= 1
            elif change == "rows":
                rows = next(
                    n["rows"] for n in child["trace"]["nodes"] if n["tag"] == "mean"
                )
                assert rows[0][0] == 13 and rows[1][0] == 15
                rows[0][0], rows[1][0] = rows[1][0], rows[0][0]
            elif change == "reused_id":
                child["trace"]["execution"] = ref.authorization.measurement
            elif change == "wrong_owner":
                child["trace"]["authorization"] = "0" * 64
            else:
                child["trace"]["purpose"] = "measurement"
        data = json.dumps(obj).encode()
        path.write_bytes(data)
        forged = ref.model_copy(
            update={"record_sha256": _FileIdentity._from_bytes(data).sha256}
        )
        with pytest.raises(
            VerificationError, match="verification failed|uses|execution"
        ):
            _portable_execution.audit(
                plan, forged, artifact=artifact, checker=checker, store=tmp_path
            )


@pytest.mark.parametrize(
    "change, message",
    [
        ("both_wrong", "result verification failed"),
        ("one_wrong", "workers disagree"),
        ("omitted_use", "input uses"),
        ("prior_execution", "wrong portable execution"),
        ("failed_worker", "worker failed"),
    ],
)
def test_bad_worker_never_publishes(
    tmp_path: Path,
    checker: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
    message: str,
) -> None:
    """Corrupt responses before publication and require a fresh attempt on retry."""
    artifact = tmp_path / "bank.npz"
    plan = _example(checker, artifact)
    origin = diagnostics.new_origin("portable")
    prior = diagnostics.new_origin("previous")
    prior_auth = diagnostics._authorize(
        prior, _FileIdentity._from_bytes(plan.to_bytes()).sha256
    )

    def response(job: _portable_execution._Job, *options: str) -> bytes:
        """Keep worker inputs valid and change only what the parent receives."""
        assert options == ("--portable",)
        if change == "failed_worker" and job.purpose == "verification":
            raise VerificationError("worker failed")
        obj = json.loads(_portable_execution.run_worker(job.model_dump_json().encode()))
        if change == "both_wrong" or (
            change == "one_wrong" and job.purpose == "measurement"
        ):
            obj["result"][0][1] ^= 1
        elif change == "omitted_use":
            obj["trace"]["uses"].pop()
        elif change == "prior_execution":
            obj["trace"]["execution"] = getattr(prior_auth, job.purpose)
        return json.dumps(obj).encode()

    monkeypatch.setattr(diagnostics, "_worker_bytes", response)
    with pytest.raises(VerificationError, match=message):
        _portable_execution.execute(
            plan, artifact=artifact, checker=checker, origin=origin, store=tmp_path
        )
    assert not (tmp_path / origin.file).exists()
    with pytest.raises(VerificationError, match="duplicate invocation"):
        _portable_execution.execute(
            plan, artifact=artifact, checker=checker, origin=origin, store=tmp_path
        )


@pytest.mark.parametrize("delta", [-1, 1])
def test_key_arity(tmp_path: Path, checker: Path, delta: int) -> None:
    """A flattened selection must still cover every required role exactly."""
    plan = _example(checker, tmp_path / "bank.npz")
    obj = json.loads(plan.to_bytes())
    assert "arguments" not in obj
    assert [list(x) for x in plan.selections()][:3] == [
        ["A", 0, 13],
        ["A", 1, 15],
        ["A", 2, 21],
    ]
    obj["keys"] = obj["keys"][:-1] if delta < 0 else obj["keys"] + [13]
    with pytest.raises(ValueError):
        portable.Plan.model_validate_json(json.dumps(obj))
