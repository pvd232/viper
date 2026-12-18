"""Evaluate ordered v1 calls and verify one complete serialized batch."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from pydantic import Field, TypeAdapter

from ._portable_checker import evaluate, replay
from ._portable_plan import Formula, Plan, _request, _requirements
from ._portable_projection import BoundPin, Selection, verify_projection
from ._portable_types import FieldBits
from .evidence import VerificationError
from .references import _FileIdentity

Ordinal = Annotated[int, Field(strict=True, ge=0)]
Replies = tuple[tuple[Ordinal, FieldBits], ...]
_replies = TypeAdapter(Replies)


@dataclass(frozen=True, slots=True)
class Call:
    """An ordinal and its caller-authorized v1 plan with the original file."""

    ordinal: int
    plan: Plan
    artifact: Path


@dataclass(frozen=True, slots=True)
class ProjectedCall:
    """Bind each role, in first-use order, to one authenticated source group."""

    ordinal: int
    pin: BoundPin
    artifact: bytes
    fields: tuple[Formula, ...]
    bindings: tuple[tuple[str, Selection], ...]
    projection: bytes


def _projected_request(call: ProjectedCall, checker: Path) -> dict[str, object]:
    """Use a separate local table per role. Keep the original positions in the reply."""
    selection = tuple(q for _, q in call.bindings)
    projected = verify_projection(
        call.pin, call.artifact, selection, call.projection, checker=checker
    )
    try:
        required = _requirements(call.fields)
    except ValueError as exc:
        raise VerificationError("VR-MAP invalid projected role declarations") from exc
    if tuple(required) != tuple(name for name, _ in call.bindings):
        raise VerificationError("VR-MAP binding order differs from the request")
    inputs = []
    for i, (role, positions) in enumerate(required.items()):
        group = projected.groups[i]
        if positions is None:
            if len(group) != 1:
                raise VerificationError("VR-MAP expected one vector")
        elif positions != tuple(range(len(group))):
            raise VerificationError("VR-MAP expected every local group position")
        for j in range(len(group)):
            inputs.append(
                dict(
                    role=role,
                    axis=projected.axis,
                    words=projected.read(i, j).words,
                    position=None if positions is None else j,
                )
            )
    return dict(
        version=1,
        inputs=inputs,
        fields=[f.model_dump(mode="json") for f in call.fields],
    )


Calls = tuple[Call | ProjectedCall, ...]
Requests = list[tuple[int, dict[str, object]]]


def _requests(calls: Calls, checker: Path) -> tuple[_FileIdentity, Requests]:
    """Resolve every source before running the first arithmetic operation."""
    expected = None
    requests: Requests = []
    for call in calls:
        if type(call.ordinal) is not int or call.ordinal < 0:
            raise VerificationError("VR-BATCH invalid ordinal")
        if isinstance(call, ProjectedCall):
            identity = call.pin.pin.checker
            request = _projected_request(call, checker)
        else:
            try:
                plan = Plan.model_validate_json(call.plan.to_bytes())
                identity = plan.checker
                raw, _ = _request(plan, call.artifact)
                request = json.loads(raw)
            except (OSError, ValueError) as exc:
                raise VerificationError("VR-BATCH invalid input binding") from exc
        if expected is not None and identity != expected:
            raise VerificationError("VR-BATCH inconsistent checker identity")
        expected = identity
        requests.append((call.ordinal, request))
    if expected is None:
        raise VerificationError("VR-BATCH empty request")
    return expected, requests


def _verify(
    expected: _FileIdentity, requests: Requests, reply: bytes, checker: Path
) -> Replies:
    """Reject ambiguous JSON numbers, then run the typed Lean decision."""
    if type(reply) is not bytes:
        raise VerificationError("VR-BATCH missing reply")
    try:
        decoded = _replies.validate_json(reply, strict=True)
    except ValueError as exc:
        raise VerificationError("VR-BATCH malformed reply") from exc
    replay("VR-BATCH", checker, expected, requests, reply)
    return decoded


def verify_batch(calls: Calls, reply: bytes, *, checker: Path) -> Replies:
    """Rebuild the trusted request independently of every worker-supplied value."""
    expected, requests = _requests(calls, checker)
    return _verify(expected, requests, reply, checker)


def evaluate_batch(calls: Calls, *, checker: Path) -> bytes:
    """Use separate canonical evaluations. Publish only after whole-list replay."""
    expected, requests = _requests(calls, checker)
    reply = evaluate(checker, expected, requests)
    _verify(expected, requests, reply, checker)
    return reply
