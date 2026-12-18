"""Project a verified native stream once, before any consumer filters its rows."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import groupby
from typing import Any

from . import ontology as o
from .metrics import (
    MetricSpec,
    RecordedMetric,
    is_recomputed_metric,
    recorded_observation,
    recorded_value,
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
    if metric is not None and metric.metric_id != first.fields[0][0]:
        raise o.PublicationError("different metric definition")
    kind = "metric" if independent else "history"
    producer = first.producer
    name = first.fields[0][0]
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
            row.fields[0][0],
        ) != (
            first.producer.run_id,
            first.producer.attempt_id,
            first.producer.stage_id,
            first.fields[0][0],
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
        o.MetricResult(producer=assignment.select(i), fields=row.fields)
        for i, row in enumerate(stream)
    )
    archive = records._archive if records else o.reference
    if independent:
        return (archive(rows[0]),)
    history = archive(o.History(scope=assignment.digest, observations=rows))
    return tuple(history.select(i) for i in range(len(rows)))


def display(row: RecordedMetric) -> dict[str, Any]:
    """Project one indexed result into user-facing units and coordinates."""
    return {
        **row.producer.model_dump(mode="json", exclude={"evidence"}),
        "observation": recorded_observation(row),
        "metric_id": row.fields[0][0],
        "value": recorded_value(row),
    }


def observations(
    measurements: tuple[RecordedMetric, ...],
    references: tuple[ResolvedFileRef, ...],
    metrics: tuple[MetricSpec, ...],
    records: o.Records | None = None,
) -> Iterator[tuple[RecordedMetric, ResolvedFileRef, o.ArtifactRef]]:
    """Enumerate contiguous native files and preserve their original positions."""
    definitions = {metric.metric_id: metric for metric in metrics}
    pairs = zip(measurements, references, strict=True)
    for ref, rows in groupby(pairs, key=lambda row: row[1]):
        stream = tuple(row for row, _ in rows)
        refs = citations(stream, definitions.get(stream[0].fields[0][0]), records)
        for row, citation in zip(stream, refs, strict=True):
            yield row, ref, citation
