"""Distinguish matching evidence, numerical parity and undefined outcomes."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from tests.test_bound_measurement import make_job, paired
from viper._diagnostic import Job, Outcome, digest
from viper._entity_probe import Probe, ResolutionError
from viper._verification.diagnostic import verify_record
from viper.diagnostics import DiagnosticRecord, Policy
from viper.evidence import VerificationError


def verify(job: Job, record: DiagnosticRecord) -> None:
    """Run the same comparison used on reload."""
    verify_record(
        job.plan,
        job.authorization,
        job.path.read_bytes(),
        record,
        Probe(job.binary, job.plan.checker),
    )


def test_zero_norm_reason(tmp_path: Path) -> None:
    """Admit signed zero only after a successful call and keep its reason."""
    job = make_job(tmp_path, zero=True)
    record = paired(job)
    assert record.fields[0].outcome == Outcome(reason="zero_norm")
    assert record.fields[1].outcome.value is not None
    verify(job, record)


def test_reject_failure_as_undefined(tmp_path: Path) -> None:
    """Fabricated undefinedness, conflicting scores and omitted outcomes fail."""
    job = make_job(tmp_path)
    record = paired(job)
    observations = record.verification.observations
    first = observations[0].model_copy(update={"outcome": Outcome(reason="zero_norm")})
    wrong = record.verification.model_copy(
        update={"observations": (first, *observations[1:])}
    )
    with pytest.raises(VerificationError, match="outcome"):
        verify(job, record.model_copy(update={"verification": wrong}))
    with pytest.raises(ValueError, match="outcome"):
        Outcome()
    with pytest.raises(ValueError, match="outcome"):
        Outcome(value=1.0, reason="zero_norm")


def test_verify_expected_binding(tmp_path: Path) -> None:
    """Independence and ownership come from the parent and the original producer."""
    job = make_job(tmp_path)
    record = paired(job)
    verify(job, record)
    actual = record.verification
    source = job.plan.source
    changed = source.declaration.model_copy(update={"loader": None})
    for changes in (
        {"purpose": "measurement"},
        {"origin": actual.origin.model_copy(update={"attempt": 3})},
        {"plan": "0" * 64},
        {"source": source.model_copy(update={"attempt": 2})},
        {"source": source.model_copy(update={"declaration": changed})},
        {"runtime": actual.runtime.model_copy(update={"numpy": "changed"})},
    ):
        bad = actual.model_copy(update=changes)
        with (
            patch.object(Probe, "check") as compare,
            pytest.raises(VerificationError, match="binding"),
        ):
            verify(job, record.model_copy(update={"verification": bad}))
        compare.assert_not_called()


def test_reject_same_score_wrong_binding(tmp_path: Path) -> None:
    """Catch matching forged receipts and an equal-valued field substitution."""
    job = make_job(tmp_path)
    record = paired(job)
    changes = {}
    for purpose in ("measurement", "verification"):
        batch = getattr(record, purpose)
        a, b, c = batch.observations
        last = c.model_copy(update={"binding": b.binding})
        changes[purpose] = batch.model_copy(update={"observations": (a, b, last)})
        with (
            patch.object(Probe, "check") as compare,
            pytest.raises(VerificationError, match="binding"),
        ):
            verify(job, record.model_copy(update=changes))
        compare.assert_not_called()
    x, y, z = record.fields
    for fault in (
        {"ordinal": 1},
        {"execution": record.verification.execution},
        {"outcome": Outcome(value=1.0)},
    ):
        wrong = record.model_copy(update={"fields": (x.model_copy(update=fault), y, z)})
        with (
            patch.object(Probe, "check") as compare,
            pytest.raises(VerificationError, match="binding"),
        ):
            verify(job, wrong)
        compare.assert_not_called()


@pytest.mark.parametrize(
    "policy,delta,ok",
    [
        ("bitwise", 0.0, True),
        ("bitwise", 1e-14, False),
        ("absolute", 1e-14, True),
        ("absolute", 2e-12, False),
        ("attribution", 10.0, True),
    ],
)
def test_allowed_equivalence(
    tmp_path: Path, policy: Policy, delta: float, ok: bool
) -> None:
    """Agreement always refers to the declared relation and unmodified production."""
    job = make_job(tmp_path)
    plan = job.plan.model_copy(update={"policy": policy})
    auth = job.authorization.model_copy(update={"plan": digest(plan)})
    job = job.model_copy(update={"plan": plan, "authorization": auth})
    record = paired(job)
    a, b, c = record.verification.observations
    assert a.outcome.value is not None
    new = a.model_copy(update={"outcome": Outcome(value=a.outcome.value + delta)})
    verification = record.verification.model_copy(update={"observations": (new, b, c)})
    changed = record.model_copy(update={"verification": verification})
    if ok:
        verify(job, changed)
    else:
        with pytest.raises(VerificationError, match="comparison"):
            verify(job, changed)


def test_binary64_wire(tmp_path: Path) -> None:
    """Check signed zeros, subnormals, finite range and malformed domains."""
    job = make_job(tmp_path)
    probe = Probe(job.binary, job.plan.checker)

    def check(policy: bytes, flag: int, x: int, y: int) -> None:
        """Exercise the compiled executable directly."""
        probe.check(
            policy, b"binary64/v1", json.dumps([[flag, x, y]]).encode(), "compare"
        )

    check(b"absolute", 0, 0, 2**63)
    check(b"absolute", 0, 0, 1)
    for policy, flag, x, y in (
        (b"bitwise", 0, 0, 2**63),
        (b"absolute", 0, 0, 1023 << 52),
        (b"attribution", 0, 2047 << 52, 0),
        (b"attribution", 0, 1 << 64, 0),
        (b"bitwise", 2, 0, 0),
    ):
        with pytest.raises(ResolutionError):
            check(policy, flag, x, y)


def test_one_comparison_per_unchanged_assignment(tmp_path: Path) -> None:
    """Repeat one score, then perturb only the last verifier's binary64 word."""
    job = make_job(tmp_path)
    record = paired(job)
    probe = Probe(job.binary, job.plan.checker)
    auth = job.authorization
    with patch.object(probe, "check", wraps=probe.check) as compare:
        verify_record(job.plan, auth, job.path.read_bytes(), record, probe)
        assert len(json.loads(compare.call_args.args[2])) == 2
        first, second, last = record.verification.observations
        changed = last.model_copy(update={"outcome": Outcome(value=2.0)})
        forged = record.verification.model_copy(
            update={"observations": (first, second, changed)}
        )
        with pytest.raises(VerificationError, match="comparison"):
            verify_record(
                job.plan,
                auth,
                job.path.read_bytes(),
                record.model_copy(update={"verification": forged}),
                probe,
            )
        assert len(json.loads(compare.call_args.args[2])) == 3
