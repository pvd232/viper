"""Verify both batches against independent source rows before comparing scores."""

from __future__ import annotations

import json
import struct
from io import BytesIO

import numpy as np

from .._diagnostic import (
    Authorization,
    DiagnosticPlan,
    DiagnosticRecord,
    Execution,
    Outcome,
    Purpose,
    check_authorizations,
)
from .._entity_probe import Probe, ResolutionError
from ..evidence import VerificationError
from ..references import FileIdentity


def _word(outcome: Outcome) -> int | None:
    """Send exact binary64 words, retaining both signs of zero."""
    if outcome.value is None:
        return None
    return int.from_bytes(struct.pack(">d", outcome.value), "big")


def _worker(
    plan: DiagnosticPlan, auth: Authorization, actual: Execution, purpose: Purpose
) -> None:
    """Require the authorized execution, exact producer and ordered occurrences."""
    if (
        actual.purpose != purpose
        or actual.execution != getattr(auth, purpose)
        or actual.origin != auth.origin
        or actual.plan != auth.plan
        or actual.runtime != plan.runtime
        or actual.source != plan.source
    ):
        raise VerificationError("invocation binding or execution identity differs")
    if tuple(o.ordinal for o in actual.observations) != tuple(range(len(plan.calls))):
        raise VerificationError(
            "diagnostic binding has a missing or duplicate invocation"
        )


def verify_record(
    plan: DiagnosticPlan,
    auth: Authorization,
    raw: bytes,
    record: DiagnosticRecord,
    probe: Probe,
) -> None:
    """Apply the same admission test on reload as before publication."""
    verify_records(plan, raw, ((auth, record),), probe)


def verify_records(
    plan: DiagnosticPlan,
    raw: bytes,
    records: tuple[tuple[Authorization, DiagnosticRecord], ...],
    probe: Probe,
) -> None:
    """Check every worker and occurrence before comparing the entire group."""
    check_authorizations(plan, tuple(auth for auth, _ in records))
    for auth, record in records:
        if record.plan != plan:
            raise VerificationError("diagnostic binding or invocation differs")
        _worker(plan, auth, record.measurement, "measurement")
        _worker(plan, auth, record.verification, "verification")
    if FileIdentity.from_bytes(raw) != plan.source.identity:
        raise VerificationError("diagnostic binding points to changed producer bytes")
    entity = plan.source.declaration.entity
    if entity is None:
        raise VerificationError("missing binding declaration")
    with np.load(BytesIO(raw)) as archive:
        keys = archive[entity.key_field].tolist()
        zero_rows = (
            set(np.flatnonzero(~archive[entity.row_field].any(axis=1)).tolist())
            if plan.domain == "zero_norm"
            else set()
        )
    # Reconstruct positions from the original key column, independently
    # of the producer index and either worker's stated witnesses.
    locations = {int(k): i for i, k in enumerate(keys)}
    if len(locations) != len(keys):
        raise VerificationError("ambiguous source binding")
    # Diagnostic.group_compare_iff covers all actual pairs across owners.
    # Keep the ordered binding in the cache key even for equal scores.
    pairs: dict[tuple[object, ...], tuple[int, int | None, int | None]] = {}
    for i, call in enumerate(plan.calls):
        try:
            expected = tuple((role, k, locations[k]) for role, k in call.request)
        except KeyError as exc:
            raise VerificationError("missing binding key") from exc
        zero = any(row in zero_rows for _, _, row in expected)
        for _, record in records:
            left = record.measurement.observations[i]
            right = record.verification.observations[i]
            # Diagnostic.project_iff identifies this exact measurement as the field.
            for item in (left, right):
                if item.field != call.field or not expected or item.binding != expected:
                    raise VerificationError("invocation binding differs from plan")
                if (item.outcome.reason == "zero_norm") != zero or (
                    item.outcome.value is None
                ) != zero:
                    raise VerificationError("invalid outcome for the admitted inputs")
            pair = (int(zero), _word(left.outcome), _word(right.outcome))
            pairs[(expected, pair)] = pair
    # A single pure comparison pass follows all structural checks, even
    # for multi-field plans. A final invalid binding precludes every comparison.
    try:
        probe.check(
            plan.policy.encode("ascii"),
            b"binary64/v1",
            json.dumps(list(pairs.values()), separators=(",", ":")).encode(),
            "compare",
        )
    except ResolutionError as exc:
        raise VerificationError("diagnostic outcome comparison failed") from exc
