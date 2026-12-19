"""Inspect and compare frozen VIPER plan records."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ._measurement import display, observations
from ._metric_call import SpecificationObservation
from ._ontology import ArtifactRef
from ._schema import SHA256
from .artifact_values import StageArtifactRef
from .evidence import VerifiedRunResult
from .ids import MetricId, RunId
from .inputs import ExternalInputRef, StoredInputRef
from .journal import ATTEMPT_STATE_TRANSITIONS, AttemptState, DurableJournal
from .metrics import recorded_id, stage_recording
from .references import CallableRef
from .repository import PathError, resolve_execution_path, resolve_path
from .reuse import stage_reuse_key_sha256
from .runs import RunPlan
from .serialization import parse_yaml_bytes
from .stages import ComputationApplication
from .workspace import WorkspaceError, checked_stage_document


class InspectionError(RuntimeError):
    """Report an unreadable or internally inconsistent frozen plan."""


class Change(BaseModel):
    """Describe one added, removed, or changed value between two plans."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str
    kind: Literal["added", "removed", "changed"]
    left: Any = None
    right: Any = None


class Comparison(BaseModel):
    """Return the complete ordered difference between two plans or verified runs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    left_run_id: RunId
    right_run_id: RunId
    changes: tuple[Change, ...]

    @property
    def identical(self) -> bool:
        """Equality follows from the complete ordered comparison."""
        return not self.changes


class AttemptJournalStatus(BaseModel):
    """Summarize the latest durable state of one local run attempt."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    path: Path
    entry_count: int
    state: AttemptState | None
    event: str | None
    recorded_at: datetime | None
    details: dict[str, Any]

    @property
    def next_states(self) -> tuple[AttemptState, ...]:
        """Read the transition table for the recorded state."""
        if self.state is None:
            return ("allocated",)
        return ATTEMPT_STATE_TRANSITIONS[self.state]

    @property
    def terminal(self) -> bool:
        """A terminal state closes this attempt."""
        return self.state == "terminal"


class LineageNode(BaseModel):
    """Identify a run dependency or output, including an exact metric occurrence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    node_id: str
    kind: Literal[
        "stage",
        "input",
        "artifact",
        "metric_result",
        "promoted_selection",
        "source_run",
    ]
    data_role: str | None = None
    path: str | None = None
    reuse_key_sha256: SHA256 | None = None
    metric_id: MetricId | None = None
    citation: ArtifactRef | None = None
    implementation: CallableRef | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class LineageEdge(BaseModel):
    """Describe one directed production, selection, or consumption relation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: str
    target: str
    relation: Literal["produces", "selects", "consumes", "reuses"]
    field: str | None = None
    argument: str | None = None


class RunLineage(BaseModel):
    """Return the verified upstream lineage graph of one successful run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: RunId
    nodes: tuple[LineageNode, ...]
    edges: tuple[LineageEdge, ...]


_MISSING = object()


def _load_plan(
    repository_root: Path, run_spec_path: Path
) -> tuple[RunPlan, dict[str, Any]]:
    """Load a RunPlan and the exact stage applications it identifies."""
    run_raw = run_spec_path.read_bytes()
    run = RunPlan.model_validate(parse_yaml_bytes(run_raw))
    stages: dict[str, Any] = {}
    for reference in run.stages:
        try:
            stage_path = resolve_path(repository_root, reference.spec, operation="read")
            stage = checked_stage_document(reference, stage_path.read_bytes())
        except (PathError, WorkspaceError) as exc:
            raise InspectionError(f"stage {reference.stage_id!r}: {exc}") from exc
        stages[str(reference.stage_id)] = stage.model_dump(mode="json")
    document = {
        "run": run.model_dump(mode="json"),
        "stage_specs": stages,
    }
    return run, document


def _flatten(value: Any, path: str = "") -> dict[str, Any]:
    """Map each JSON leaf to one stable dotted path."""
    if isinstance(value, dict):
        if not value:
            return {path: {}}
        flattened: dict[str, Any] = {}
        for key in sorted(value):
            child = f"{path}.{key}" if path else str(key)
            flattened.update(_flatten(value[key], child))
        return flattened
    if isinstance(value, list):
        if not value:
            return {path: []}
        flattened = {}
        for index, item in enumerate(value):
            flattened.update(_flatten(item, f"{path}[{index}]"))
        return flattened
    return {path: value}


def _compare_leaves(
    left_document: dict[str, Any],
    right_document: dict[str, Any],
) -> tuple[Change, ...]:
    """Compare the flattened documents in stable path order."""
    left = _flatten(left_document)
    right = _flatten(right_document)
    changes: list[Change] = []
    for path in sorted(left.keys() | right.keys()):
        left_value = left.get(path, _MISSING)
        right_value = right.get(path, _MISSING)
        if left_value is _MISSING:
            changes.append(Change(path=path, kind="added", right=right_value))
        elif right_value is _MISSING:
            changes.append(Change(path=path, kind="removed", left=left_value))
        elif left_value != right_value:
            changes.append(
                Change(path=path, kind="changed", left=left_value, right=right_value)
            )
    return tuple(changes)


def plan_diff(
    left_run_spec: Path,
    right_run_spec: Path,
    *,
    left_root: Path | None = None,
    right_root: Path | None = None,
) -> Comparison:
    """Compare two complete frozen plans and return every changed JSON leaf."""
    if left_root is None:
        left_root, left_run_spec = resolve_execution_path(left_run_spec)
    if right_root is None:
        right_root, right_run_spec = resolve_execution_path(right_run_spec)
    left_run, left_document = _load_plan(left_root, left_root / left_run_spec)
    right_run, right_document = _load_plan(right_root, right_root / right_run_spec)
    changes = _compare_leaves(left_document, right_document)
    return Comparison(
        left_run_id=left_run.run_id,
        right_run_id=right_run.run_id,
        changes=changes,
    )


def attempt_status(journal_path: Path) -> AttemptJournalStatus:
    """Read one attempt journal and report its latest durable transition."""
    if not journal_path.is_file():
        raise FileNotFoundError(journal_path)
    entries = DurableJournal(journal_path).read()
    if not entries:
        return AttemptJournalStatus(
            path=journal_path,
            entry_count=0,
            state=None,
            event=None,
            recorded_at=None,
            details={},
        )
    latest = entries[-1]
    return AttemptJournalStatus(
        path=journal_path,
        entry_count=len(entries),
        state=latest.state,
        event=latest.event,
        recorded_at=latest.recorded_at,
        details=latest.details,
    )


def _verified_run_document(verified: VerifiedRunResult) -> dict[str, Any]:
    """Convert one verified terminal run into a stable comparison document."""
    plan = verified.plan
    rows = [display(measurement) for measurement in verified.measurements]
    if verified.measurement_references:
        refs = observations(
            verified.measurements,
            verified.measurement_references,
            plan.experiment.metrics,
        )
        for row, (_, _, ref) in zip(rows, refs, strict=True):
            row["citation"] = ref.model_dump(mode="json")
    measurements = sorted(
        rows,
        key=lambda measurement: (
            measurement["attempt_id"],
            measurement["stage_id"],
            measurement["metric_id"],
            -1 if measurement["epoch"] is None else measurement["epoch"],
            -1 if measurement["step"] is None else measurement["step"],
            measurement["measured_at"],
        ),
    )
    return {
        "terminal_run": verified.result.model_dump(mode="json"),
        "run_spec": plan.run.model_dump(mode="json"),
        "experiment_spec": plan.experiment.model_dump(mode="json"),
        "variant_spec": plan.variant.model_dump(mode="json"),
        "benchmark_spec": (
            None if plan.benchmark is None else plan.benchmark.model_dump(mode="json")
        ),
        "stage_specs": {
            str(stage_id): plan.stages[stage_id].model_dump(mode="json")
            for stage_id in sorted(plan.stages, key=str)
        },
        "resolved_stages": {
            str(stage_id): verified.resolved_stages[stage_id].model_dump(mode="json")
            for stage_id in sorted(verified.resolved_stages, key=str)
        },
        "measurements": measurements,
        "stage_reuse": {
            str(stage_id): receipt.model_dump(mode="json")
            for stage_id, receipt in sorted(verified.reuse.items())
        },
    }


def compare_runs(
    left: VerifiedRunResult,
    right: VerifiedRunResult,
) -> Comparison:
    """Compare every connected value in two verified terminal runs."""
    changes = _compare_leaves(
        _verified_run_document(left),
        _verified_run_document(right),
    )
    return Comparison(
        left_run_id=left.plan.run.run_id,
        right_run_id=right.plan.run.run_id,
        changes=changes,
    )


def lineage(verified: VerifiedRunResult) -> RunLineage:
    """Build a stable graph. Match metric results by their complete citation."""
    planned_stage_ids = {stage.stage_id for stage in verified.plan.run.stages}
    if set(verified.reuse) - planned_stage_ids:
        raise InspectionError("reuse receipt selects an absent stage")
    nodes: dict[str, LineageNode] = {}
    edges: list[LineageEdge] = []
    for stage_reference in verified.plan.run.stages:
        stage_id = str(stage_reference.stage_id)
        stage = verified.plan.stages[stage_reference.stage_id]
        stage_node = f"stage:{stage_id}"
        receipt = verified.reuse.get(stage_reference.stage_id)
        key_digest = None
        if receipt is not None:
            key_digest = stage_reuse_key_sha256(receipt.key)
        nodes[stage_node] = LineageNode(
            node_id=stage_node,
            kind="stage",
            path=stage_reference.spec,
            reuse_key_sha256=key_digest,
            implementation=(
                CallableRef(
                    path=stage.implementation.path,
                    symbol=stage.implementation.symbol,
                    sha256=stage.implementation.sha256,
                    bytes=stage.implementation.bytes,
                )
                if isinstance(stage, ComputationApplication)
                else None
            ),
        )
        if receipt is not None:
            source_node = f"source-run:{receipt.source_run.sha256}"
            nodes[source_node] = LineageNode(
                node_id=source_node,
                kind="source_run",
                path=str(receipt.source_run.stored_at.path),
            )
            edges.append(
                LineageEdge(
                    source=source_node,
                    target=stage_node,
                    relation="reuses",
                )
            )

        if isinstance(stage, ComputationApplication):
            for input_name, input_ref in sorted(stage.inputs.items()):
                input_node = f"input:{stage_id}:{input_name}"
                if isinstance(input_ref, StageArtifactRef):
                    producer_stage = verified.plan.stages[input_ref.stage_id]
                    producer_artifact = producer_stage.outputs[input_ref.artifact_name]
                    data_role = producer_artifact.data_role
                    input_path = producer_artifact.path
                elif isinstance(input_ref, ExternalInputRef):
                    data_role = input_ref.data_role
                    input_path = input_ref.source
                else:
                    data_role = input_ref.data_role
                    input_path = input_ref.path
                nodes[input_node] = LineageNode(
                    node_id=input_node,
                    kind="input",
                    data_role=data_role,
                    path=input_path,
                )
                edges.append(
                    LineageEdge(
                        source=input_node,
                        target=stage_node,
                        relation="consumes",
                    )
                )
                if isinstance(input_ref, StageArtifactRef):
                    source = f"artifact:{input_ref.stage_id}:{input_ref.artifact_name}"
                elif isinstance(input_ref, StoredInputRef):
                    source = f"promoted:{stage_id}:{input_name}"
                    nodes[source] = LineageNode(
                        node_id=source,
                        kind="promoted_selection",
                        data_role=input_ref.data_role,
                        path=input_ref.pointer.stored_at.path,
                    )
                else:
                    continue
                edges.append(
                    LineageEdge(
                        source=source,
                        target=input_node,
                        relation="selects",
                    )
                )

        for artifact_name, artifact in sorted(stage.outputs.items()):
            artifact_node = f"artifact:{stage_id}:{artifact_name}"
            nodes[artifact_node] = LineageNode(
                node_id=artifact_node,
                kind="artifact",
                data_role=artifact.data_role,
                path=artifact.path,
            )
            edges.append(
                LineageEdge(
                    source=stage_node,
                    target=artifact_node,
                    relation="produces",
                )
            )

    # Reuse receipts identify source files. Only authenticated rows can supply
    # the exact digest and selector of an individual result.
    if len(verified.measurements) != len(verified.measurement_references):
        raise InspectionError("each measurement needs its verified source file")
    for row, reference, citation in observations(
        verified.measurements,
        verified.measurement_references,
        verified.plan.experiment.metrics,
    ):
        producer = row.producer
        if producer.stage_id not in planned_stage_ids:
            raise InspectionError("measurement selects an absent stage")
        metric_id = recorded_id(row)
        reuse = verified.attempt_reuse.get(producer.attempt_id, {})
        if producer.attempt_id == verified.result.successful_attempt_id:
            reuse = verified.reuse
        receipt = reuse.get(producer.stage_id)
        if receipt is not None:
            if not any(
                item.metric_id == metric_id and item.measurement == reference
                for item in receipt.metrics
            ):
                raise InspectionError("measurement differs from its reuse receipt")
        elif producer.run_id != verified.plan.run.run_id:
            raise InspectionError("measurement belongs to a different run")
        selector = json.dumps(citation.selector, separators=(",", ":"))
        result_node = f"metric-result:{citation.digest}:{selector}"
        if result_node in nodes:
            raise InspectionError("duplicate metric result citation")
        nodes[result_node] = LineageNode(
            node_id=result_node,
            kind="metric_result",
            metric_id=metric_id,
            citation=citation,
            path=str(reference.stored_at.path),
        )
        edges.append(
            LineageEdge(
                source=f"stage:{producer.stage_id}",
                target=result_node,
                relation="reuses" if receipt is not None else "produces",
            )
        )

        detail = stage_recording(row)
        if detail and isinstance(detail.observation, SpecificationObservation):
            for argument, digest, field in detail.observation.dependencies:
                edges.append(
                    LineageEdge(
                        source=f"metric-result:{digest}:[]",
                        target=result_node,
                        relation="consumes",
                        field=field,
                        argument=argument,
                    )
                )
    if any(e.field is not None and e.source not in nodes for e in edges):
        raise InspectionError("selected field belongs to an absent computation")
    return RunLineage(
        run_id=verified.plan.run.run_id,
        nodes=tuple(nodes[node_id] for node_id in sorted(nodes)),
        edges=tuple(sorted(edges, key=lambda edge: (edge.source, edge.target))),
    )


__all__ = [
    "AttemptJournalStatus",
    "InspectionError",
    "LineageEdge",
    "LineageNode",
    "Change",
    "Comparison",
    "RunLineage",
    "attempt_status",
    "compare_runs",
    "lineage",
    "plan_diff",
]
