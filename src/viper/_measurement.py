"""Project a verified native stream once, before any consumer filters its rows."""

from __future__ import annotations

from collections.abc import Iterator
from itertools import groupby

from . import ontology as o
from .metrics import Measurement, MetricSpec, is_recomputed_metric
from .references import ResolvedFileRef
from .reuse import reuse_digest
from .serialization import document_digest


def citations(
    stream: tuple[Measurement, ...],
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
    if metric is not None and metric.metric_id != first.metric_id:
        raise o.PublicationError("different metric definition")
    kind = "metric" if independent else "history"
    scope = (
        f"{kind}/{first.run_id}/{first.attempt_id}/{first.stage_id}/{first.metric_id}"
    )
    declaration = o.Definition(
        purpose="metric",
        implementation=document_digest(metric)
        if metric
        else reuse_digest({"metric": first.metric_id}),
        inputs=("context",),
        outputs=(first.metric_id,),
    )
    register = records.publish if records else o.reference
    definition = register(declaration)
    calls = []
    for row in stream:
        if (row.run_id, row.attempt_id, row.stage_id, row.metric_id) != (
            first.run_id,
            first.attempt_id,
            first.stage_id,
            first.metric_id,
        ):
            raise o.PublicationError("mixed history scope")
        context = register(
            o.Data(
                format="viper/observation-context/1",
                content=row.model_dump_json(exclude={"value"}).encode(),
            )
        )
        calls.append(
            o.Application(definition=definition, arguments=(("context", context),))
        )
    request = o.Assignment(scope=scope, calls=tuple(calls))
    assignment = records.issue(request) if records else o.reference(request)
    rows = tuple(row.result(assignment.select(i)) for i, row in enumerate(stream))
    archive = records._archive if records else o.reference
    if independent:
        return (archive(rows[0]),)
    history = archive(o.History(scope=assignment.digest, observations=rows))
    return tuple(history.select(i) for i in range(len(rows)))


def observations(
    measurements: tuple[Measurement, ...],
    references: tuple[ResolvedFileRef, ...],
    metrics: tuple[MetricSpec, ...],
    records: o.Records | None = None,
) -> Iterator[tuple[Measurement, ResolvedFileRef, int, o.ArtifactRef]]:
    """Enumerate contiguous native files and preserve their original positions."""
    definitions = {metric.metric_id: metric for metric in metrics}
    pairs = zip(measurements, references, strict=True)
    for ref, rows in groupby(pairs, key=lambda row: row[1]):
        stream = tuple(row for row, _ in rows)
        refs = citations(stream, definitions.get(stream[0].metric_id), records)
        for ordinal, (row, citation) in enumerate(zip(stream, refs, strict=True)):
            yield row, ref, ordinal, citation
