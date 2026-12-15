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
    digest,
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
        raise VerificationError("missing or duplicate invocation")


def verify_record(
    plan: DiagnosticPlan,
    auth: Authorization,
    raw: bytes,
    record: DiagnosticRecord,
    probe: Probe,
) -> None:
    """Apply the same admission test before publication and on every reload."""
    if (
        record.plan != plan
        or auth.plan != digest(plan)
        or auth.measurement == auth.verification
    ):
        raise VerificationError("diagnostic binding or invocation differs")
    if FileIdentity.from_bytes(raw) != plan.source.identity:
        raise VerificationError("diagnostic binding points to changed producer bytes")
    _worker(plan, auth, record.measurement, "measurement")
    _worker(plan, auth, record.verification, "verification")
    if len(record.fields) != len(plan.calls):
        raise VerificationError("missing invocation field")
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
    # Diagnostic.compare_representatives_iff permits exactly this reduction.
    # Keep the ordered binding in the cache key even for equal scores.
    pairs: dict[tuple[object, ...], tuple[int, int | None, int | None]] = {}
    for i, call in enumerate(plan.calls):
        left = record.measurement.observations[i]
        right = record.verification.observations[i]
        field = record.fields[i]
        if (
            field.field != call.field
            or field.ordinal != i
            or field.execution != auth.measurement
            or left.field != call.field
            or right.field != call.field
        ):
            raise VerificationError("diagnostic binding refers to another invocation")
        try:
            expected = tuple((role, k, locations[k]) for role, k in call.request)
        except KeyError as exc:
            raise VerificationError("missing binding key") from exc
        if not expected or left.binding != expected or right.binding != expected:
            raise VerificationError("invocation binding differs from plan")
        measured = _word(left.outcome)
        if (
            field.outcome.reason != left.outcome.reason
            or _word(field.outcome) != measured
        ):
            raise VerificationError("diagnostic binding changed the production outcome")
        zero = any(row in zero_rows for _, _, row in expected)
        for item in (left, right):
            if (item.outcome.reason == "zero_norm") != zero or (
                item.outcome.value is None
            ) != zero:
                raise VerificationError("invalid outcome for the admitted inputs")
        pair = (int(zero), measured, _word(right.outcome))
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
