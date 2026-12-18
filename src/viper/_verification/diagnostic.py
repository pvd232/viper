"""Verify both batches against independent source rows before comparing scores."""

from __future__ import annotations

import json
import struct
from io import BytesIO
from pathlib import Path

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
from .._diagnostic_session import current
from .._entity_probe import Probe
from .._entity_resolution import packed_source
from .._file_identity import identify_path, open_file
from ..evidence import VerificationError
from ..references import _FileIdentity

Binding = tuple[tuple[str, int, int], ...]
Scores = tuple[int, int | None, int | None]


def _certify_cosine(
    plan: DiagnosticPlan,
    raw: bytes | Path,
    pairs: dict[tuple[Binding, Scores], Scores],
    probe: Probe,
) -> None:
    """Send original rows and both outcomes, including explicit zero-norm claims."""
    if isinstance(raw, Path):
        with open_file(raw, expected=plan.source._identity()) as stream:
            raw = stream.read()
    source = packed_source(plan.source, raw)
    claims = bytearray()
    for binding, (zero, left, right) in pairs:
        (_, left_key, i), (_, right_key, j) = binding
        claims.extend(
            struct.pack(
                "<IIIIIQQ", left_key, i, right_key, j, zero, left or 0, right or 0
            )
        )
    probe.portable(source, bytes(claims), len(pairs))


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
    raw: bytes | Path,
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
    if (
        isinstance(raw, bytes)
        and _FileIdentity._from_bytes(raw) != plan.source._identity()
    ):
        raise VerificationError("diagnostic binding points to changed producer bytes")
    state = current.get()
    if state is not None and state.workers is not None:
        previous = next(iter(state.workers.published.values()), None)
        # Batch.body_reuse_iff. Never use Python float equality here: it
        # collapses the two signs of zero. A hit shares both immutable tuples.
        if (
            previous is not None
            and previous.measurement.plan == records[0][0].plan
            and state.workers.checker == probe.checked_file
            and all(
                r.measurement.observations is previous.measurement.observations
                and r.verification.observations is previous.verification.observations
                for _, r in records
            )
        ):
            if isinstance(raw, Path):
                try:
                    identify_path(raw, expected=plan.source._identity())
                except (OSError, ValueError) as exc:
                    raise VerificationError(
                        "diagnostic binding points to changed producer bytes"
                    ) from exc
            return
    entity = plan.source.declaration.entity
    if entity is None:
        raise VerificationError("missing binding declaration")
    # A miss reconstructs the original key and zero-norm columns independently.
    source = (
        BytesIO(raw)
        if isinstance(raw, bytes)
        else open_file(raw, expected=plan.source._identity())
    )
    try:
        with source as stream, np.load(stream) as archive:
            keys = archive[entity.key_field].tolist()
            # Ignore the sign of zero without flushing subnormal inputs to zero.
            zero_rows = (
                set(
                    np.flatnonzero(
                        ~(archive[entity.row_field].view("<u4") & 0x7FFFFFFF).any(
                            axis=1
                        )
                    ).tolist()
                )
                if plan.domain == "zero_norm"
                else set()
            )
    except (OSError, ValueError) as exc:
        raise VerificationError(
            "diagnostic binding points to changed producer bytes"
        ) from exc
    # Reconstruct positions from the original key column, independently
    # of the producer index and either worker's stated witnesses.
    locations = {int(k): i for i, k in enumerate(keys)}
    if len(locations) != len(keys):
        raise VerificationError("ambiguous source binding")
    # Diagnostic.group_compare_iff covers all actual pairs across owners.
    # Keep the ordered binding in the cache key even for equal scores.
    pairs: dict[tuple[Binding, Scores], Scores] = {}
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
    # group_compare_iff applies again only after every fresh binding and outcome
    # has passed. The key keeps the exact words (including signed zeros), plan
    # digest, ordered roles and current checked executable observation.
    decision: tuple[object, ...] | None = None
    if state is not None:
        decision = (probe.checked_file, records[0][0].plan, tuple(pairs))
        if state.accepted == decision:
            return
    try:
        if plan.policy == "checked_cosine":
            # Portable.reuse_iff permits reuse only after the full binding,
            # plan digest, executable and both score words match this decision.
            _certify_cosine(plan, raw, pairs, probe)
        else:
            probe.check(
                plan.policy.encode("ascii"),
                b"binary64/v1",
                json.dumps(list(pairs.values()), separators=(",", ":")).encode(),
                "compare",
            )
    except (OSError, ValueError, struct.error) as exc:
        raise VerificationError("diagnostic outcome comparison failed") from exc
    if state is not None:
        state.accepted = decision
