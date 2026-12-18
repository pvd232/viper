"""Exercise exact cosine certification across the actual worker boundary."""

import hashlib
import json
import struct
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from tests import test_bound_measurement as fixture
from tests.test_entity_resolution import _fit
from viper import _subprocess as subprocess
from viper import diagnostics as d
from viper._entity_probe import Probe, ResolutionError
from viper.evidence import VerificationError


def _plan(
    root: Path, *, correct_batches: int = 2
) -> tuple[d.DiagnosticPlan, dict[str, Path]]:
    """Pin a real bank and a typed scorer that eventually changes one result."""
    rows = np.array(
        [[1, 0, 0], [2**-149, 0, 0], [-1, 0, 0], [0, 1, 0], [0, 0, 0], [3, 4, 0]],
        dtype="<f4",
    )
    keys = (13, 15, 7, 2, 21, 9)
    calls = tuple(
        d.Invocation(field=f"pair_{key}", request=(("left", 13), ("right", key)))
        for key in keys[1:]
    )
    code = (
        fixture.FIXTURE.rsplit("    return ", 1)[0]
        + f"""
    x, y = left.weights.astype(float), right.weights.astype(float)
    value = float(np.dot(x, y) / (np.linalg.norm(x) * np.linalg.norm(y)))
    if value == 1.0 and len(entries) > {correct_batches * len(calls)}:
        return float.fromhex("0x1.fffffffffffffp-1")
    return value
"""
    )
    fit = _fit(keys=keys, words=rows.view("<u4"))
    with patch.object(fixture, "_fit", return_value=fit):
        job = fixture.make_job(root, fixture=code)
    plan = d.DiagnosticPlan.model_validate(
        {**job.plan.model_dump(), "calls": calls, "policy": "checked_cosine"}
    )
    return plan, {
        "root": root,
        "store": root,
        "artifact": job.path,
        "binary": job.binary,
    }


def test_requires_pair_and_zero_norm(tmp_path: Path) -> None:
    """Limit exact cosine to two arguments with defined zero-norm handling."""
    plan, _ = _plan(tmp_path)
    for change in ("arity", "domain"):
        data = plan.model_dump()
        if change == "arity":
            data["metric"]["signature"]["names"] = ("left",)
            for call in data["calls"]:
                call["request"] = call["request"][:1]
        else:
            data["domain"] = "finite"
        with pytest.raises(ValueError, match="checked cosine requires"):
            d.DiagnosticPlan.model_validate(data)
        d.DiagnosticPlan.model_validate({**data, "policy": "bitwise"})


def test_portable_reuse_and_drift(tmp_path: Path) -> None:
    """Cache one accepted check across owners and reject coordinated drift."""
    plan, paths = _plan(tmp_path)
    first, second, third = (d.new_origin("cosine") for _ in range(3))
    with (
        d.session(reuse_workers=True),
        patch.object(
            Probe, "portable", autospec=True, side_effect=Probe.portable
        ) as check,
    ):
        a = d.execute(plan, origin=first, **paths)
        b = d.execute(plan, origin=second, **paths)
        assert (
            d.receipt(a, store=tmp_path).authorization.measurement
            != d.receipt(b, store=tmp_path).authorization.measurement
        )
        for record in d.reload_many(plan, (a, b), **paths):
            values = [item.outcome.value for item in record.measurement.observations]
            assert values == [1.0, -1.0, 0.0, None, 0.6]
            assert values[2] is not None and values[2].hex() == "0x0.0p+0"
            assert record.measurement.observations[3].outcome.reason == "zero_norm"
        check.assert_called_once()
        with pytest.raises(VerificationError, match="comparison failed"):
            d.execute(plan, origin=third, **paths)
        assert check.call_count == 2
    assert not (tmp_path / third.file).exists()


def test_matching_wrong_word(tmp_path: Path) -> None:
    """Two identical answers one representable step below one fail at first use."""
    plan, paths = _plan(tmp_path, correct_batches=0)
    owner = d.new_origin("cosine")
    with pytest.raises(VerificationError, match="comparison failed"):
        d.execute(plan, origin=owner, **paths)
    assert not (tmp_path / owner.file).exists()


def test_portable_frame(tmp_path: Path) -> None:
    """Challenge the compiled checker with malformed and substituted claims."""
    plan, paths = _plan(tmp_path)
    with patch.object(
        Probe, "portable", autospec=True, side_effect=Probe.portable
    ) as check:
        d.execute(plan, origin=d.new_origin("cosine"), **paths)
    probe, source, claims, count = check.call_args.args
    claim = struct.Struct("<IIIIIQQ")
    one = 0x3FF0000000000000
    assert count == 5 and len(claims) == claim.size * count
    assert claim.unpack_from(claims) == (13, 0, 15, 1, 0, one, one)
    # Each valid single claim is independently admissible. Both initial rows
    # point the same way, so exchanging a witness preserves the numerical value.
    probe.portable(source, claims[: claim.size], 1)
    # Cross both fork thresholds. An odd split assigns the extra claim to
    # the right. Corrupt matching words in each range and at the very end.
    good = claims[: claim.size]
    wrong = claim.pack(13, 0, 15, 1, 0, one - 1, one - 1)
    for width in (31, 32, 33, 63, 64, 65):
        probe.portable(source, good * width, width)
    for index in (0, 15, 16, 31, 32, 47, 48, 64):
        with pytest.raises(ResolutionError):
            probe.portable(source, good * index + wrong + good * (64 - index), 65)
    for bad in (
        claims[: claim.size - 1],
        claims[: claim.size + 1],
        claim.pack(13, 1, 15, 1, 0, one, one),
        claim.pack(13, 0, 15, 1, 0, one, one - 1),
        claim.pack(13, 0, 2, 3, 0, 1 << 63, 1 << 63),
        claim.pack(13, 0, 21, 4, 1, 1, 1),
        claim.pack(13, 0, 21, 4, 0, 0, 0),
    ):
        with pytest.raises(ResolutionError):
            probe.portable(source, bad, 1)


def _reload(
    plan: d.DiagnosticPlan, ref: d.ArtifactRef, paths: dict[str, Path]
) -> subprocess.CompletedProcess[bytes]:
    """Start with an empty process and numerical cache."""
    return subprocess.run(
        [sys.executable, "-m", "tests.test_portable_cosine"],
        input=json.dumps(
            (plan.model_dump_json(), ref.model_dump_json(), paths), default=str
        ).encode(),
        capture_output=True,
        timeout=30,
    )


def test_forged_reload_in_new_process(tmp_path: Path) -> None:
    """Recompute the file hash after replacing both answers with the same lie."""
    plan, paths = _plan(tmp_path)
    owner = d.new_origin("cosine")
    ref = d.execute(plan, origin=owner, **paths)
    proof = d.receipt(ref, store=tmp_path)
    accepted = _reload(plan, ref, paths)
    assert accepted.returncode == 0, accepted.stderr
    path = tmp_path / owner.file
    payload = json.loads(path.read_bytes())
    for purpose in ("measurement", "verification"):
        row = payload[purpose]["observations"][-1]
        assert row["outcome"]["value"] == 0.6
        row["outcome"]["value"] = 0.6000000000000001
    raw = json.dumps(payload).encode()
    path.write_bytes(raw)
    forged = proof.model_copy(update={"record_sha256": hashlib.sha256(raw).hexdigest()})
    process = _reload(plan, ref, paths)
    assert process.returncode and b"file changed" in process.stderr
    with (
        patch("viper._diagnostic_history.receipt", return_value=forged),
        pytest.raises(VerificationError, match="outcome comparison failed"),
    ):
        d.reload(plan, ref, **paths)


if __name__ == "__main__":
    saved, reference, names = json.load(sys.stdin)
    d.reload(
        d.DiagnosticPlan.model_validate_json(saved),
        d.ArtifactRef.model_validate_json(reference),
        **{key: Path(value) for key, value in names.items()},
    )
