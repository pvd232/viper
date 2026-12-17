"""Check pre-refinement bounds, attempt ownership and fail-closed device routing."""

import json
import math
import struct

import numpy as np
import pytest

from viper import _portable_columns as columns
from viper import _portable_moments as moments
from viper import _portable_screen as screen
from viper import _portable_tree as tree

_AXIS = ("x", "y", "z")
_LEFT = tree.VectorInput(binding="left", axis=_AXIS)
_RIGHT = tree.VectorInput(binding="right", axis=_AXIS)
_EXPR = tree.Binary(op="squaredDistance", left=_LEFT, right=_RIGHT)
_MID = 1 + 2.0**-24
_HI = math.nextafter(_MID, math.inf)


def _plan(device, output="binary32"):
    a = np.array([[1, 2.0**-12, 2.0**-30]], dtype=np.float32)
    return columns.prepare(
        _EXPR,
        {
            "left": columns.Column(a, axis=_AXIS),
            "right": columns.Column(np.zeros_like(a), axis=_AXIS),
        },
        output,
        device=device,
    )


def _reply(packet):
    return packet[:16] + struct.pack("<ddff", _MID, _HI, _MID, _HI)


def test_selective_retry_and_reuse():
    """Recover the tail that changes the last bit even on the second run."""
    events = []
    plan = _plan(screen.Device(_reply, True, events.append))
    for _ in range(2):
        result = plan.run()
        assert isinstance(result, np.ndarray)
        assert result.tobytes() == struct.pack("<I", 0x3F800001)
        result.fill(0)
    assert [e.path for e in events] == ["cuda-screen", "exact-cpu"] * 2
    assert len({e.execution for e in events}) == 4
    assert events[0].owner == events[1].owner != events[2].owner == events[3].owner
    assert all(e.rows == (0,) for e in events)


@pytest.mark.parametrize(
    "fault",
    [
        "short",
        "trailing",
        "replay",
        "nan",
        "swapped",
        "outside",
        "low",
        "high",
        "launch",
        "checker",
    ],
)
def test_no_retry_on_bad_proposal(fault, monkeypatch, tmp_path):
    """No invalid proposal can trigger CPU refinement, even if the casts differ."""
    events = []

    def launch(packet):
        if fault == "launch":
            raise RuntimeError("device launch failed")
        data = _reply(packet)
        if fault == "checker":
            monkeypatch.setattr(screen, "_CHECKER", tmp_path / "absent")
            return data
        if fault == "replay":
            return bytes(16) + data[16:]
        if fault == "short":
            return data[:-1]
        if fault == "trailing":
            return data + b"!"
        bad = {
            "nan": (_MID, math.nan, _MID, _HI),
            "swapped": (_HI, _MID, _HI, _MID),
            "outside": (0.0, 0.5, 0.0, 0.5),
            "low": (_MID, _HI, 0.0, _HI),
            "high": (_MID, _HI, _MID, _MID),
        }
        return packet[:16] + struct.pack("<ddff", *bad[fault])

    plan = _plan(screen.Device(launch, True, events.append))
    with pytest.raises((ArithmeticError, RuntimeError, OSError)):
        plan.run()
    assert [e.path for e in events] == ["cuda-screen"]


def test_bad_exact_retry(monkeypatch):
    """A valid enclosure does not excuse a wrong final bit."""
    monkeypatch.setattr(moments, "_refine", lambda *a: np.array([1.0], np.float32))
    with pytest.raises(ArithmeticError, match="Lean rejected binary32"):
        _plan(screen.Device(_reply, True)).run()


def test_authorization_and_capability():
    """A pre-launch miss and an inconclusive result obey the same CPU authority."""
    events = []
    result = _plan(screen.Device(None, True, events.append)).run()
    assert isinstance(result, np.ndarray)
    assert result.tobytes() == struct.pack("<I", 0x3F800001)
    assert [e.path for e in events] == ["exact-cpu"]
    with pytest.raises(ArithmeticError, match="no authorized"):
        _plan(screen.Device(None, False))
    with pytest.raises(ArithmeticError, match="unauthorized"):
        _plan(screen.Device(_reply, False)).run()
    with pytest.raises(ValueError, match="invalid device policy"):
        screen.Device(_reply, json.loads("1"))
    with pytest.raises(ValueError, match="unsupported CUDA request"):
        _plan(screen.Device(_reply, True), "binary64")


def test_agreed_cell_needs_no_host():
    """Both endpoints round to the same word for an exact unit distance."""
    events = []
    data = np.array([[1, 0, 0]], np.float32)

    def reply(packet):
        return packet[:16] + struct.pack("<ddff", 1.0, 1.0, 1.0, 1.0)

    plan = columns.prepare(
        _EXPR,
        {
            "left": columns.Column(data, axis=_AXIS),
            "right": columns.Column(np.zeros_like(data), axis=_AXIS),
        },
        "binary32",
        device=screen.Device(reply, False, events.append),
    )
    data.fill(0)
    result = plan.run()
    assert isinstance(result, np.ndarray)
    assert result.tobytes() == struct.pack("<f", 1.0)
    assert [e.path for e in events] == ["cuda-screen"]
