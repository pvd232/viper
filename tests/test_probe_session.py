"""Check the process boundary independently of the Lean decision procedure."""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from viper import _entity_probe as wire
from viper._entity_probe import Probe, ResolutionError, label, u32
from viper._file_identity import identify_path

_CHECKER = r"""
import os, struct, sys, time
assert sys.argv[1:] == ["--serve"]
inp = sys.stdin.buffer
os.write(1, b"READY\n" if fault != "start" else b"wrong\n")
if fault == "blocked":
    time.sleep(10)
seen = set()
while header := inp.read(5):
    size, mode = struct.unpack("<IB", header)
    body = inp.read(size)
    assert len(body) == size
    if mode < 2:
        assert body[:4] == struct.pack("<I", 32)
        assert body[36:] == struct.pack("<I", 12) + b"VIPER-PACK-1abc"
        nonce = body[4:36]
    else:
        nonce, a, b, c, end = body.split(b"\n")
        assert (a,b,c,end) == (b"a", b"b", b"c", b"")
    assert nonce not in seen and len(nonce) == 32
    if fault == "ordered":
        assert mode == len(seen)
    seen.add(nonce)
    if fault == "partial":
        os.write(1, b"ACC")
        time.sleep(10)
    if fault == "stderr":
        os.write(2, b"bad")
    if fault == "nonce":
        nonce = b"invalid"
    reply = b"ACCEPT " + nonce + b"\n"
    os.write(1, reply * (2 if fault == "extra" else 1))
if fault == "ordered":
    assert len(seen) == 5
if fault == "exit":
    sys.exit(1)
"""


def _probe(tmp_path: Path, fault: str) -> Probe:
    path = tmp_path / "checker"
    path.write_text(f"#!{sys.executable}\nfault = {fault!r}\n" + _CHECKER)
    path.chmod(0o700)
    return Probe(path, identify_path(path)[0])


def test_private_ordered_session(tmp_path: Path) -> None:
    """One process receives five distinct requests, in the correct mode order."""
    probe = _probe(tmp_path, "ordered")
    with probe, ThreadPoolExecutor(1) as pool:
        with pytest.raises(ResolutionError, match="foreign"):
            pool.submit(probe.packed, b"a", b"b", b"c").result()
        probe.packed(b"a", b"b", b"c")
        probe.packed(b"a", b"b", b"c", full=True)
        probe.check(b"a", b"b", b"c", "signature")
        probe.check(b"a", b"b", b"c", "compare")
        probe.check(b"a", b"b", b"c", "absent")
    assert probe._process is None


@pytest.mark.parametrize("fault", ["start", "nonce", "extra", "stderr", "exit"])
def test_bad_session(tmp_path: Path, fault: str) -> None:
    """A malformed reply or unsuccessful process invalidates the whole check."""
    probe = _probe(tmp_path, fault)
    with pytest.raises(ResolutionError, match="checker rejected"):
        probe.packed(b"a", b"b", b"c")
    assert probe._process is None


@pytest.mark.parametrize("fault", ["blocked", "partial"])
def test_stalled_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Bound both a full write pipe and a stalled response without a newline."""
    probe = _probe(tmp_path, fault)
    with pytest.raises(ResolutionError, match="timed out"), probe:
        child = probe._process
        monkeypatch.setattr(wire, "_TIMEOUT", 0.1)
        probe.packed(b"a" * (2**21 if fault == "blocked" else 1), b"b", b"c")
    assert child is not None and child.poll() is not None


def test_checker_replacement(tmp_path: Path) -> None:
    """A live process cannot keep authorizing after replacement of its pin."""
    probe = _probe(tmp_path, "valid")
    with pytest.raises(ResolutionError, match="changed"), probe:
        probe.packed(b"a", b"b", b"c")
        (tmp_path / "checker").unlink()
        (tmp_path / "checker").write_bytes(b"different binary")
        probe.packed(b"a", b"b", b"c")


def test_wire_limits(tmp_path: Path) -> None:
    """Bound wire sizes and encode original scalars without normalization."""
    assert u32(2**32 - 1) == b"\xff" * 4
    assert label("β") == b"\x02\0\0\0\xce\xb2"
    for value in (False, -1, 2**32):
        with pytest.raises(ResolutionError):
            u32(value)
    for text in ("", "\ud800"):
        with pytest.raises(ResolutionError):
            label(text)
    with pytest.raises(ResolutionError, match="oversized"):
        _probe(tmp_path, "valid").packed(bytes(8 * 1024 * 1024), b"", b"")
