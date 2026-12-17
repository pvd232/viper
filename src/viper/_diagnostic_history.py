"""Project an authenticated diagnostic file onto one sealed, ordered history."""

from __future__ import annotations

import struct
from pathlib import Path

from . import ontology as o
from ._cloud import canonical_json_bytes
from ._diagnostic import (
    Authorization,
    DiagnosticPlan,
    DiagnosticReceipt,
    DiagnosticRecord,
)
from ._storage_registry import StorageRegistry
from .evidence import VerificationError
from .serialization import document_digest


def _request(
    plan: DiagnosticPlan, auth: Authorization
) -> tuple[o.Data, tuple[o.Definition, ...], o.Assignment]:
    """Bind every named invocation to the complete frozen plan before launch."""
    data = o.Data(format="viper/diagnostic-plan/1", content=canonical_json_bytes(plan))
    source = o.reference(data)
    implementation = document_digest(plan.metric)
    definitions = tuple(
        o.Definition(
            purpose="metric",
            implementation=implementation,
            inputs=("plan",),
            outputs=(call.field,),
            nullable=(call.field,) if plan.domain == "zero_norm" else (),
        )
        for call in plan.calls
    )
    calls = tuple(
        o.Application(definition=o.reference(d), arguments=(("plan", source),))
        for d in definitions
    )
    return (
        data,
        definitions,
        o.Assignment(scope="diagnostic/" + auth.origin.file, calls=calls),
    )


def issue(store: Path, plan: DiagnosticPlan, group: tuple[Authorization, ...]) -> None:
    """Reserve the authorized order and independent worker tokens for every origin."""
    with o.Catalog(StorageRegistry(store)).transaction(write=True) as records:
        for auth in group:
            data, definitions, request = _request(plan, auth)
            records.publish(data)
            for definition in definitions:
                records.publish(definition)
            assignment = records.issue(request)
            records.attach(
                "authorization",
                assignment,
                o.Data(
                    format="viper/diagnostic-authorization/1",
                    content=canonical_json_bytes(auth),
                ),
            )


def _history(record: DiagnosticRecord) -> tuple[o.Execution, o.History]:
    measured = record.measurement
    auth = Authorization(
        origin=measured.origin,
        plan=measured.plan,
        measurement=measured.execution,
        verification=record.verification.execution,
    )
    _, _, request = _request(record.plan, auth)
    execution = o.Execution(
        assignment=o.reference(request), starts=(auth.measurement, auth.verification)
    )
    owner = o.reference(execution)
    rows = tuple(
        o.MetricResult(
            producer=owner.select(row.ordinal),
            fields=(
                (
                    row.field,
                    None
                    if row.outcome.value is None
                    else int.from_bytes(struct.pack(">d", row.outcome.value), "big"),
                ),
            ),
        )
        for row in measured.observations
    )
    return execution, o.History(scope=execution.assignment.digest, observations=rows)


def seal(
    store: Path,
    group: tuple[DiagnosticRecord, ...],
    receipts: tuple[DiagnosticReceipt, ...],
) -> tuple[o.ArtifactRef, ...]:
    """Bind all results in one transaction after verification of the entire group."""
    refs = []
    with o.Catalog(StorageRegistry(store)).transaction(write=True) as records:
        for record, proof in zip(group, receipts, strict=True):
            execution, history = _history(record)
            records.start(execution)
            ref = records.seal(history)
            records.attach(
                "diagnostic",
                ref,
                o.Data(
                    format="viper/diagnostic-receipt/1",
                    content=canonical_json_bytes(proof),
                ),
            )
            refs.append(ref)
    return tuple(refs)


def receipt(store: Path, ref: o.ArtifactRef) -> DiagnosticReceipt:
    """Load the worker proof associated with the exact published source."""
    with o.Catalog(StorageRegistry(store)).transaction() as records:
        records.read(ref, o.History)
        target = records.lookup("diagnostic", ref.digest)
        if target is None:
            raise VerificationError("missing diagnostic binding")
        data = records.read(target, o.Data)
        if data.format != "viper/diagnostic-receipt/1":
            raise VerificationError("unexpected diagnostic receipt")
        return DiagnosticReceipt.model_validate_json(data.content)


def check(record: DiagnosticRecord, ref: o.ArtifactRef) -> None:
    """Reject substitution of any producer, ordered invocation or field word."""
    if o.reference(_history(record)[1]) != ref:
        raise VerificationError("diagnostic binding differs from history")
