"""Project a verified native stream once, before any consumer filters its rows."""

from __future__ import annotations

import json
import sqlite3
import struct
from collections.abc import Iterator
from itertools import groupby
from pathlib import Path
from typing import Any

from . import ontology as o
from ._deferred import _metric_records, storage
from ._metric_call import NativeObservation, SpecificationObservation
from ._metric_signature import ArraySignature
from ._schema import ProtocolModel
from .metrics import (
    MetricSpec,
    RecordedMetric,
    is_recomputed_metric,
    recorded_id,
    recorded_observation,
    recorded_value,
    stage_recording,
)
from .references import ResolvedFileRef
from .reuse import reuse_digest
from .serialization import document_digest


def citations(
    stream: tuple[RecordedMetric, ...],
    metric: MetricSpec | None,
    records: o.Records | None = None,
) -> tuple[o.ArtifactRef, ...]:
    """Use a whole result for a file metric and a sealed owner for a training stream."""
    if not stream:
        raise o.PublicationError("empty measurement stream")
    first = stream[0]
    independent = metric is not None and is_recomputed_metric(metric)
    if independent and len(stream) != 1:
        raise o.PublicationError("expected one independent measurement")
    if metric is not None and metric.metric_id != recorded_id(first):
        raise o.PublicationError("different metric definition")
    first_entry = stage_recording(first)
    spec = (
        metric.signature.specification
        if metric is not None and isinstance(metric.signature, ArraySignature)
        else None
    )
    if spec is not None and first_entry is None:
        raise o.PublicationError("missing metric specification proof")
    if first_entry:
        refs = []
        for position, row in enumerate(stream):
            detail = stage_recording(row)
            if (
                detail is None
                or detail.position != position
                or detail.named != first_entry.named
                or detail.metric_id != recorded_id(first)
                or tuple(k for k, _ in row.fields) != tuple(k for k, _ in first.fields)
            ):
                raise o.PublicationError("inconsistent stage metric stream")
            if metric is not None:
                obs = detail.observation
                if spec is not None and spec.kind == "project-lean":
                    if (
                        not isinstance(obs, NativeObservation)
                        or obs.reason != "unverified_lean"
                        or obs.operation != spec.definition
                        or obs.plan != spec.plan
                        or obs.framework != "Lean"
                        or detail.named
                        or len(obs.sources) != 5
                        or obs.sources[0] != spec.specification_sha256
                    ):
                        raise o.PublicationError("different native Lean evaluation")
                elif (
                    isinstance(obs, NativeObservation)
                    and obs.reason == "unverified_lean"
                ):
                    raise o.PublicationError("missing project Lean binding")
                elif isinstance(obs, SpecificationObservation):
                    if spec is None or (
                        spec.kind,
                        spec.definition,
                        spec.specification_sha256,
                        spec.plan,
                    ) != (
                        obs.kind,
                        obs.definition,
                        obs.specification_sha256,
                        obs.plan,
                    ):
                        raise o.PublicationError("different metric specification")
                elif spec is not None:
                    raise o.PublicationError("missing metric specification proof")
            ref = detail.ref
            if (
                row.producer.run_id,
                row.producer.attempt_id,
                row.producer.stage_id,
            ) != (
                first.producer.run_id,
                first.producer.attempt_id,
                first.producer.stage_id,
            ):
                raise o.PublicationError("mixed history scope")
            if records is not None:
                _metric_records.validate_recording(records, row, detail)
            refs.append(ref)
        if len(set(refs)) != len(refs):
            raise o.PublicationError("repeated metric occurrence")
        return tuple(refs)
    if any(stage_recording(row) is not None for row in stream):
        raise o.PublicationError("mixed independent and stage recordings")
    kind = "metric" if independent else "history"
    producer = first.producer
    name = recorded_id(first)
    scope = f"{kind}/{producer.run_id}/{producer.attempt_id}/{producer.stage_id}/{name}"
    declaration = o.Definition(
        purpose="metric",
        implementation=document_digest(metric)
        if metric
        else reuse_digest({"metric": name}),
        inputs=("context",),
        outputs=(name,),
    )
    register = records.publish if records else o.reference
    definition = register(declaration)
    calls = []
    for row in stream:
        if (
            row.producer.run_id,
            row.producer.attempt_id,
            row.producer.stage_id,
            recorded_id(row),
        ) != (
            first.producer.run_id,
            first.producer.attempt_id,
            first.producer.stage_id,
            recorded_id(first),
        ):
            raise o.PublicationError("mixed history scope")
        context = register(
            o.Data(
                format="viper/observation-context/1",
                content=row.producer.model_dump_json().encode(),
            )
        )
        calls.append(
            o.Application(definition=definition, arguments=(("context", context),))
        )
    request = o.Assignment(scope=scope, calls=tuple(calls))
    assignment = records.issue(request) if records else o.reference(request)
    rows = tuple(
        o.Result(producer=assignment.select(i), fields=row.fields)
        for i, row in enumerate(stream)
    )
    archive = records._archive if records else o.reference
    if independent:
        return (archive(rows[0]),)
    history = archive(o.History(scope=assignment.digest, observations=rows))
    return tuple(history.select(i) for i in range(len(rows)))


def metric_evidence_path(path: str) -> str:
    """Select the receipt beside its stream in the same attempt snapshot."""
    parent, marker, name = path.rpartition("/measurements/")
    if not marker or not name or "/" in name:
        raise o.PublicationError("invalid measurement path")
    return f"{parent}/metric_evidence/{name}"


def metric_evidence(records: o.Records, refs: tuple[o.ArtifactRef, ...]) -> bytes:
    """Serialize only the stage's ordered calls and their audits, dependencies first."""
    documents: dict[bytes, None] = {}

    def include(record: ProtocolModel) -> None:
        documents[o._encode(record)] = None

    def outcome(ref: o.ArtifactRef, subject: o.ArtifactRef | None = None) -> None:
        result = (
            records.read(ref, o.Result)
            if subject is None
            else records.read(ref, o.VerificationResult)
        )
        owner = o.ArtifactRef(digest=result.producer.digest)
        execution = records.read(owner, o.Execution)
        assignment = records.read(execution.assignment, o.Assignment)
        if (
            len(assignment.calls) != 1
            or result.producer != owner.select(0)
            or records.lookup("assignment", assignment.scope) != execution.assignment
            or records.lookup("execution", execution.assignment.digest) != owner
            or records.lookup("result", execution.assignment.digest) != ref
            or any(
                records.lookup("worker", worker) != owner for worker in execution.starts
            )
        ):
            raise o.PublicationError("invalid stage metric ownership")
        call = assignment.calls[0]
        include(records.read(call.definition, o.Definition))
        arguments = call.arguments
        if subject is not None:
            if not arguments or arguments[0] != ("subject", subject):
                raise o.PublicationError("metric audit belongs to another result")
            arguments = arguments[1:]
        for key, data in arguments:
            if data.selector:
                if (
                    subject is not None
                    or len(data.selector) != 1
                    or type(data.selector[0]) is not str
                    or not data.selector[0]
                ):
                    raise o.PublicationError("invalid computation dependency")
                # Validate the selector, then retain its whole issuing result.
                # Only the consuming plan interprets the exact scientific value.
                records.resolve(data)
                if o.ArtifactRef(digest=data.digest) not in included:
                    raise o.PublicationError("unresolved computation dependency")
                continue
            item = records.read(data, o.Data)
            if (
                subject is not None
                and key == "evidence"
                and item.format == "viper/metric-batch/2"
            ):
                # The batch directory links the exact fractions by content hash.
                source, count, blocks = json.loads(item.content)
                if source != subject.digest or count != 1 or len(blocks) != 1:
                    raise o.PublicationError("invalid stage batch evidence")
                block = records.read(o.ArtifactRef(digest=blocks[0]), o.Data)
                if block.format != "viper/metric-fields/1":
                    raise o.PublicationError("unexpected batch field block")
                include(block)
            include(item)
        include(assignment)
        include(execution)
        include(result)

    included = set()

    # Preserve argument order and emit each parent before the consuming call.
    # An iterative traversal also supports chains deeper than Python's stack.
    pending = [(ref, False) for ref in reversed(refs)]
    visiting = set()
    while pending:
        ref, ready = pending.pop()
        if ref in included:
            continue
        result = records.read(ref, o.Result)
        if not ready:
            if ref in visiting:
                raise o.PublicationError("cyclic computation dependency")
            visiting.add(ref)
            pending.append((ref, True))
            call = records.read(result.producer, o.Application)
            for _, arg in reversed(call.arguments):
                if arg.selector:
                    pending.append((o.ArtifactRef(digest=arg.digest), False))
            continue
        visiting.remove(ref)
        outcome(ref)
        included.add(ref)
        owner = o.ArtifactRef(digest=result.producer.digest)
        for check in records.checks(owner):
            outcome(check, owner)
        for check in records.checks(ref):
            outcome(check, ref)

    return b"\n".join(documents)


def metric_snapshot(
    db: sqlite3.Connection, raw: bytes, *, writable: bool = False
) -> o.Records:
    """Rebuild trusted bindings through the same publication checks as a live run."""
    records = o.Records(db, initialize=True)
    for document in raw.split(b"\n"):
        record = o._decode(document)
        if isinstance(record, o.Data | o.Definition):
            records.publish(record)
        elif isinstance(record, o.Assignment):
            records.issue(record)
        elif isinstance(record, o.Execution):
            records.start(record)
        elif isinstance(record, o.Result):
            records.complete(record)
        elif isinstance(record, o.VerificationResult):
            check = records.complete(record)
            call = records.read(record.producer, o.Application)
            # The primary verdict binds the original authorization. Later checks
            # are additional observations and never replace the primary receipt.
            (_, subject), _, (_, proof) = call.arguments
            receipt = records.read(proof, o.Data)
            if (
                not records.checks(subject)
                and receipt.format == "viper/array-evidence/1"
            ):
                records.attach("authorization", subject, receipt)
            records.link_check(subject, check)
        else:
            raise o.PublicationError("unexpected record in metric evidence")
    if not writable:
        db.execute("PRAGMA query_only = ON")
    return records


def display(row: RecordedMetric) -> dict[str, Any]:
    """Project one indexed result into user-facing units and coordinates."""
    entry = stage_recording(row)
    return {
        **row.producer.model_dump(mode="json", exclude={"evidence"}),
        "observation": recorded_observation(row),
        "metric_id": recorded_id(row),
        "value": {
            k: struct.unpack(">d", w.to_bytes(8, "big"))[0] for k, w in row.fields
        }
        if entry is not None and entry.named
        else recorded_value(row),
    }


def observations(
    measurements: tuple[RecordedMetric, ...],
    references: tuple[ResolvedFileRef, ...],
    metrics: tuple[MetricSpec, ...],
    records: o.Records | None = None,
    *,
    root: Path | None = None,
) -> Iterator[tuple[RecordedMetric, ResolvedFileRef, o.ArtifactRef]]:
    """Enumerate contiguous native files and preserve their original positions."""
    definitions = {metric.metric_id: metric for metric in metrics}
    pairs = zip(measurements, references, strict=True)
    for ref, rows in groupby(pairs, key=lambda row: row[1]):
        stream = tuple(row for row, _ in rows)
        spec = definitions.get(recorded_id(stream[0]))
        if records is not None and stage_recording(stream[0]):
            # The catalog is a derived index. Authenticate an occurrence in
            # the producing registry before copying its immutable value.
            with o.Records.transaction(storage.ArtifactStore(root).registry) as source:
                refs = citations(stream, spec, source)
                for citation in refs:
                    if records._register(source.read(citation, o.Result)) != citation:
                        raise o.PublicationError("different indexed result")
        else:
            refs = citations(stream, spec, records)
        for row, citation in zip(stream, refs, strict=True):
            yield row, ref, citation
