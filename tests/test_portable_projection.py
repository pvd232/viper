"""Reconstruct authenticated occurrences from independent matrix and tensor files."""

from __future__ import annotations

import hashlib
import json
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest

from tests import _compiler as portable
from tests.test_entity_resolution import ROOT, _source
from viper import _subprocess as subprocess
from viper._cloud import canonical_json_bytes
from viper._file_identity import identify_path
from viper._portable_batch import ProjectedCall, evaluate_batch, verify_batch
from viper._portable_plan import Formula
from viper._portable_projection import (
    BoundPin,
    Pin,
    Projection,
    Selection,
    project,
    verify_projection,
)
from viper.artifact_values import _FileObject
from viper.evidence import VerificationError
from viper.references import _FileIdentity

INVENTORY = b"approved inventory"
AXIS = ("a", "b")
GROUP = Selection(restart=1, keys=(13,))
USES = (GROUP, Selection(restart=1, keys=(15,)), GROUP)


@pytest.fixture(scope="module")
def checker() -> Path:
    """Exercise the same pinned executable for successes and counterexamples."""
    subprocess.run(
        ["lake", "build", "verifyPortableOutput"], cwd=ROOT / "lean", check=True
    )
    return ROOT / "lean/.lake/build/bin/verifyPortableOutput"


def _fixture(
    checker: Path, *, tensor: bool = True, fault: str = ""
) -> tuple[Pin, bytes]:
    """Pin actual archive and array bytes, even for malformed source controls."""
    words = np.array([[0x80000000, 1], [0x80000000, 1], [0x3F800000, 0]], dtype="<u4")
    values = words.view("<f4")
    labels = np.array([4, 9, 12], dtype="<i4")
    axis = AXIS
    if tensor:
        labels = np.array([[13, 13, 15], [13, 15, 13]], dtype="<i4")
        values = np.stack([values[::-1], values])
    if fault == "shape":
        labels = labels.T.copy()
    if fault == "duplicate":
        labels[1] = labels[0]
    if fault == "axis":
        axis = ("a", "a")
    if fault == "dtype":
        values = values.astype("<f8")
    if fault == "nan":
        values.flat[-1] = np.nan
    stream = BytesIO()
    np.savez(stream, axis=np.array(axis), labels=labels, values=values)
    raw = stream.getvalue()
    return Pin(
        declaration_sha256="d" * 64,
        run="01J00000000000000000000000",
        attempt=1,
        stage="fit",
        output="vectors",
        artifact=_FileIdentity._from_bytes(raw),
        inventory=_FileIdentity._from_bytes(INVENTORY),
        checker=identify_path(checker)[0],
        interpretation="tensor-v1" if tensor else "matrix-v1",
        axis_field="axis",
        label_field="labels",
        value_field="values",
        axis=axis,
        shape=values.shape,
        label_dtype=labels.dtype.str,
        labels_sha256=hashlib.sha256(labels.tobytes()).hexdigest(),
        values_sha256=hashlib.sha256(values.tobytes()).hexdigest(),
    ), raw


def _reject(
    pin: Pin,
    raw: bytes,
    checker: Path,
    wire: bytes,
    *,
    selection: tuple[Selection, ...] = USES,
    inventory: bytes = INVENTORY,
    reason: str = "VR-MAP",
) -> None:
    """Check both the failed rule and the absence of a published group."""
    published = []
    with pytest.raises(VerificationError, match=reason):
        published.append(
            verify_projection(
                pin, raw, selection, wire, inventory=inventory, checker=checker
            )
        )
    assert not published


def test_matrix_and_tensor_agree(checker: Path) -> None:
    """Retain original signed zero, subnormal, label, key, position and repeated use."""
    matrix, table = _fixture(checker, tensor=False)
    tensor, data = _fixture(checker)
    left = project(
        matrix,
        table,
        (Selection(restart=0, keys=(4, 12)),),
        inventory=INVENTORY,
        checker=checker,
    )
    right = project(tensor, data, USES, inventory=INVENTORY, checker=checker)
    assert right == verify_projection(
        tensor,
        data,
        USES,
        canonical_json_bytes(right),
        inventory=INVENTORY,
        checker=checker,
    )
    assert right.groups[0] == right.groups[2]
    assert (
        [m.words for m in left.groups[0]]
        == [m.words for m in right.groups[0]]
        == [(0x80000000, 1), (0x3F800000, 0)]
    )
    assert [(m.restart, m.column, m.label) for m in right.groups[0]] == [
        (1, 0, 13),
        (1, 2, 13),
    ]
    assert [(m.column, m.label) for m in left.groups[0]] == [(0, 4), (2, 12)]
    assert right.read(1, 0).words == right.read(0, 0).words
    for index in ((0, -1), (-1, 0), (3, 0), (0, 2)):
        with pytest.raises(VerificationError, match="VR-MAP"):
            right.read(*index)


def test_substitute_equal_row(checker: Path) -> None:
    """Do not equate two identical vectors at distinct source locations."""
    for tensor, selection in (
        (True, USES),
        (False, (Selection(restart=0, keys=(4,)),)),
    ):
        pin, raw = _fixture(checker, tensor=tensor)
        good = project(pin, raw, selection, inventory=INVENTORY, checker=checker)
        for change in (
            {"column": 1},
            {"label": 15 if tensor else 9},
            {"restart": 0 if tensor else 1},
            {"words": [0, 1]},
        ):
            obj = json.loads(canonical_json_bytes(good))
            obj["groups"][0][0].update(change)
            _reject(
                pin,
                raw,
                checker,
                canonical_json_bytes(Projection.model_validate_json(json.dumps(obj))),
                selection=selection,
                reason="VR-MAP rejected by Lean",
            )


def test_truncate_group(checker: Path) -> None:
    """Reject a missing, extra, duplicate or permuted member or an omitted use."""
    pin, raw = _fixture(checker)
    good = project(pin, raw, USES, inventory=INVENTORY, checker=checker)
    a, b = good.groups[0]
    for first in ((a,), (a, b, b), (a, a), (b, a), (a, good.read(1, 0), b)):
        bad = good.model_copy(update={"groups": (first, *good.groups[1:])})
        _reject(
            pin,
            raw,
            checker,
            canonical_json_bytes(bad),
            reason="VR-MAP rejected by Lean",
        )
    _reject(
        pin,
        raw,
        checker,
        canonical_json_bytes(good.model_copy(update={"groups": good.groups[:-1]})),
    )


def test_change_alignment(checker: Path) -> None:
    """Check source authentication, assignment shape, types, labels and selection."""
    pin, raw = _fixture(checker)
    wire = canonical_json_bytes(
        project(pin, raw, USES, inventory=INVENTORY, checker=checker)
    )
    for change in (
        {"attempt": 2},
        {"output": "other"},
        {"axis": AXIS[::-1]},
        {"labels_sha256": "0" * 64},
        {"values_sha256": "0" * 64},
        {"interpretation": "matrix-v1"},
        {"shape": (3, 2, 2)},
        {"label_dtype": "<i8"},
        {"checker": pin.inventory},
    ):
        _reject(pin.model_copy(update=change), raw, checker, wire)
    _reject(pin, raw + b"x", checker, wire)
    _reject(pin, raw, checker, wire, inventory=b"stale")
    _reject(pin, raw, checker, b"{")
    _reject(pin, raw, checker, wire.replace(b'{"axis":', b'{"axis":[],"axis":', 1))
    for fault in ("shape", "axis", "dtype", "nan", "duplicate"):
        source, archive = _fixture(checker, tensor=fault != "duplicate", fault=fault)
        query = (
            GROUP
            if source.interpretation == "tensor-v1"
            else Selection(restart=0, keys=(4,))
        )
        published = []
        with pytest.raises(VerificationError, match="VR-MAP"):
            published.append(
                project(source, archive, (query,), inventory=INVENTORY, checker=checker)
            )
        assert not published
    for bad in (
        Selection(restart=2, keys=(13,)),
        Selection(restart=1, keys=(99,)),
        Selection(restart=1, keys=(13, 13)),
    ):
        with pytest.raises(VerificationError, match="VR-MAP"):
            project(pin, raw, (bad,), inventory=INVENTORY, checker=checker)


def test_producer_to_typed_batch(checker: Path) -> None:
    """Check a noncontiguous group before feeding local rows to the v1 mean."""
    spec, raw = _fixture(checker)
    producer = _source(_FileObject(spec.artifact, lambda: BytesIO(raw)))
    pin = Pin.from_producer(
        producer,
        spec.inventory,
        checker=checker,
        expected_checker=spec.checker,
        interpretation="tensor-v1",
        axis_field="axis",
        label_field="labels",
        value_field="values",
        axis=AXIS,
        shape=spec.shape,
        labels_sha256=spec.labels_sha256,
        values_sha256=spec.values_sha256,
    )
    selection = Selection.tensor(restart=2, label=13)
    assert selection == GROUP
    with pytest.raises(VerificationError, match="VR-MAP"):
        Selection.tensor(restart=0, label=13)
    result = project(pin, raw, (selection,))
    assert result == verify_projection(pin, raw, (selection,), result.to_bytes())
    assert [m.column for m in result.groups[0]] == [0, 2]
    x = portable.mean("x", AXIS, (0, 1))
    fields = (Formula(name="norm", expression=portable.dot(x, x)),)

    def call(wire: bytes) -> ProjectedCall:
        return ProjectedCall(9, pin, raw, fields, (("x", selection),), wire)

    calls = (call(result.to_bytes()),)
    wire = evaluate_batch(calls, checker=checker)
    assert verify_batch(calls, wire, checker=checker) == (
        (9, (("norm", 0x3FD0000000000000),)),
    )
    bad = result.model_copy(update={"groups": (result.groups[0][::-1],)})
    published = []
    with pytest.raises(VerificationError, match="VR-MAP rejected by Lean"):
        published.append(verify_batch((call(bad.to_bytes()),), b"[]", checker=checker))
    assert not published


def test_matrix_membership(checker: Path) -> None:
    """Reject duplicate, absent and out-of-order keys on a well-formed matrix."""
    pin, raw = _fixture(checker, tensor=False)
    for keys in ((4, 4), (4, 99), (12, 4), ()):
        published = []
        with pytest.raises(VerificationError, match="VR-MAP rejected by Lean"):
            published.append(
                project(
                    pin,
                    raw,
                    (Selection(restart=0, keys=keys),),
                    inventory=INVENTORY,
                    checker=checker,
                )
            )
        assert not published


def test_inconsistent_projected_role(checker: Path) -> None:
    """A scalar input and a collection cannot share the same declared role."""
    spec, raw = _fixture(checker)
    pin = BoundPin(spec, checker)
    wire = project(pin, raw, (GROUP,)).to_bytes()
    term = portable.dot(portable.input("x", AXIS), portable.mean("x", AXIS, (0,)))
    fields = (Formula(name="score", expression=term),)
    calls = (ProjectedCall(9, pin, raw, fields, (("x", GROUP),), wire),)
    with pytest.raises(VerificationError, match="VR-MAP"):
        evaluate_batch(calls, checker=checker)
    with pytest.raises(VerificationError, match="VR-MAP"):
        verify_batch(calls, b"[]", checker=checker)
