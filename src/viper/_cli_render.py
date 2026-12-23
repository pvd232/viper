"""Format execution receipts and artifact observations without performing I/O."""

import shutil
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import quote

from ._cloud import gcs_file_key
from ._progress import size as _size
from .api import (
    FinalizeRunSuccess,
    PublicationStatus,
    Response,
    RetrySuccess,
    RunCompletion,
    StatusSuccess,
)
from .artifacts import ArtifactStorageStatus
from .catalog import (
    CatalogArtifact,
    CatalogBenchmark,
    CatalogMeasurement,
    CatalogPage,
    CatalogResult,
    CatalogRun,
)
from .references import (
    GitFileRef,
    ResolvedFileRef,
    RunFile,
    is_gcs_file,
    is_huggingface_file,
    is_local_file,
)
from .runtime import PythonEnvironmentDiagnosis
from .serialization import document_digest


def _text(value: str) -> str:
    """Keep embedded control characters visible within one output line."""
    return "".join(char if char.isprintable() else ascii(char)[1:-1] for char in value)


class CliFormatter:
    """Compose human CLI sections with consistent whitespace and alignment."""

    @staticmethod
    def blocks(*sections: str, padded: bool = True) -> str:
        """Separate nonempty blocks and pad structured output at both edges."""
        content = "\n\n".join(
            section.strip("\n") for section in sections if section.strip("\n")
        )
        return f"\n{content}\n" if padded and content else content

    @staticmethod
    def fields(title: str, *fields: tuple[str, object]) -> str:
        """Display a receipt section with one aligned field per line."""
        width = max(len(label) for label, _ in fields)
        return "\n".join(
            [
                title,
                *(
                    f"  {label:<{width}}  {_text(str(value))}"
                    for label, value in fields
                ),
            ]
        )

    @staticmethod
    def table(
        headers: tuple[str, ...], rows: Sequence[tuple[str | tuple[str, ...], ...]]
    ) -> str:
        """Align cells and preserve deliberately multiline result values."""
        cells = [
            tuple(
                tuple(
                    _text(line)
                    for line in (value if isinstance(value, tuple) else (value,))
                )
                for value in row
            )
            for row in (headers, *rows)
        ]
        widths = [
            max(len(line) for cell in column for line in cell)
            for column in zip(*cells, strict=True)
        ]

        def lines_for(row: tuple[tuple[str, ...], ...]) -> list[str]:
            return [
                "  ".join(
                    (cell[index] if index < len(cell) else "").ljust(width)
                    for cell, width in zip(row, widths, strict=True)
                ).rstrip()
                for index in range(max(map(len, row)))
            ]

        lines = lines_for(cells[0])
        if sys.stdout.isatty():
            available = shutil.get_terminal_size().columns
            if sum(widths) + 2 * (len(widths) - 1) > available and rows:
                label_width = max(map(len, headers))
                return "\n\n".join(
                    "\n".join(
                        (
                            label + "\n" + "\n".join(f"  {line}" for line in cell)
                            if max(map(len, cell)) > available - label_width - 2
                            else f"{label:<{label_width}}  {cell[0]}"
                            + "".join(
                                f"\n{' ' * (label_width + 2)}{line}"
                                for line in cell[1:]
                            )
                        )
                        for label, cell in zip(headers, row, strict=True)
                    )
                    for row in cells[1:]
                )
            lines.append("  ".join("─" * width for width in widths))
        for index, row in enumerate(cells[1:]):
            if index and (max(map(len, row)) > 1 or max(map(len, cells[index])) > 1):
                lines.append("")
            lines.extend(lines_for(row))
        return "\n".join(lines)

    @classmethod
    def page(
        cls,
        body: str,
        cursor: str | None,
        command: str | None = None,
        *,
        sections: tuple[str, ...] = (),
        padded: bool = True,
    ) -> str:
        """Keep the continuation after all content and apply page spacing."""
        footer = ""
        if command is not None:
            footer = f"Next page: {command}"
        elif cursor is not None:
            offset = cursor.rpartition(":")[2]
            footer = (
                f"Next page: --offset {offset}"
                if offset.isascii() and offset.isdecimal()
                else "More results available; see JSON for the continuation."
            )
        return cls.blocks(body, *sections, footer, padded=padded)


def _experiment_path(run: RunFile) -> str:
    """Display the recorded workspace-relative experiment directory."""
    path = PurePosixPath(run.stored_at.path)
    parts = path.parts
    if parts and parts[0] == "experiments" and "runs" in parts:
        return PurePosixPath(*parts[: parts.index("runs")]).as_posix()
    return path.parent.as_posix()


def _remote_location(reference: ResolvedFileRef) -> str:
    """Format cloud object addresses and immutable Git or local-store coordinates."""
    location = reference.stored_at
    if is_gcs_file(location):
        key = gcs_file_key(
            location.snapshot.prefix,
            location.snapshot.owner,
            location.snapshot.workspace,
            reference.sha256,
        )
        return f"gs://{location.snapshot.bucket}/{key}"
    if is_huggingface_file(location):
        repository_type = {"model": "", "dataset": "datasets/", "space": "spaces/"}[
            location.snapshot.repo_type
        ]
        return (
            f"https://huggingface.co/{repository_type}{quote(location.snapshot.repository)}"
            f"/resolve/{location.snapshot.commit}/files/{quote(location.path)}"
        )
    if isinstance(location, GitFileRef):
        return f"git: {location.repository}@{location.commit}:{location.path}"
    assert is_local_file(location)
    return (
        f"local store: {location.snapshot.workspace / location.snapshot.store} "
        f"(snapshot {location.snapshot.commit}; member {location.path})"
    )


def render_artifacts(
    page: CatalogPage[CatalogArtifact],
    completed_at: Mapping[str, datetime],
    *,
    next_page: str | None = None,
) -> str:
    """Render one artifact page while preserving full run identifiers and cursor."""
    rows = []
    for item in page.items:
        completed = completed_at.get(document_digest(item.run))
        rows.append(
            (
                item.artifact_name,
                item.stage_id,
                str(item.run_id),
                _experiment_path(item.run),
                _size(sum(member.file.bytes for member in item.files)),
                completed.astimezone(UTC)
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z")
                if completed is not None
                else "unknown",
            )
        )
    output = (
        CliFormatter.table(
            ("ARTIFACT", "STAGE", "RUN", "EXPERIMENT PATH", "SIZE", "COMPLETED (UTC)"),
            rows,
        )
        if rows
        else "No matching artifacts."
    )
    return CliFormatter.page(output, page.next_cursor, next_page, padded=bool(rows))


def _remote_summary(status: ArtifactStorageStatus) -> str:
    """Count covered members once per recorded storage destination."""
    destinations: dict[str, set[int]] = {}
    for index, member in enumerate(status.members):
        for reference in member.remote:
            location = reference.stored_at
            if is_gcs_file(location):
                label = f"gs://{location.snapshot.bucket}"
            elif is_huggingface_file(location):
                label = (
                    f"hf:{location.snapshot.repo_type}/{location.snapshot.repository}"
                )
            elif isinstance(location, GitFileRef):
                label = f"git:{location.repository}"
            else:
                label = "local snapshot"
            destinations.setdefault(label, set()).add(index)
    count = len(status.members)
    return (
        "; ".join(
            f"{label} {len(members)}/{count}"
            for label, members in sorted(destinations.items())
        )
        or f"0/{count}"
    )


def _local_summary(status: ArtifactStorageStatus) -> str:
    """Count local members and identify retention required by another artifact."""
    local = [
        member
        for member in status.members
        if any(copy.state == "unchanged" for copy in member.local)
    ]
    shared = status.retention_policy == "offload" and any(
        member.offload_allowed_by_policy is False for member in local
    )
    return f"{len(local)}/{len(status.members)}" + (" shared" if shared else "")


def _status_paths(statuses: Sequence[ArtifactStorageStatus]) -> list[str]:
    """Show declared member coordinates and observed physical locations."""
    lines = []
    for status in statuses:
        artifact = status.artifact
        lines.extend(
            (
                f"Run ID: {artifact.run_id}",
                f"Stage: {artifact.stage_id}",
                f"Artifact: {artifact.artifact_name}",
                f"Preference: {status.preference or 'unregistered'}; "
                f"policy: {status.retention_policy}",
                f"Local: {_local_summary(status)}",
                f"Recorded remote: {_remote_summary(status)}",
            )
        )
        for member in status.members:
            permission = {True: "allowed", False: "blocked", None: "unknown"}[
                member.offload_allowed_by_policy
            ]
            lines.append(
                f"Declared member: {member.file.file.path} "
                f"({_size(member.file.file.bytes)}; offload: {permission})"
            )
            lines.extend(
                f"  Local file ({copy.state}): {status.workspace / copy.location.path}"
                for copy in member.local
            )
            if not member.local:
                lines.append("  Local file: unknown (unregistered)")
            lines.extend(
                f"  Recorded remote: {location}"
                for location in sorted(
                    {_remote_location(reference) for reference in member.remote}
                )
            )
            if not member.remote:
                lines.append("  Recorded remote: none recorded")
        lines.append("")
    return lines


def render_artifact_status(
    status: ArtifactStorageStatus | CatalogPage[ArtifactStorageStatus],
    *,
    show_paths: bool = False,
    next_page: str | None = None,
) -> str:
    """Render compact storage coverage or literal recorded locations."""
    statuses = status.items if isinstance(status, CatalogPage) else (status,)
    cursor = status.next_cursor if isinstance(status, CatalogPage) else None
    if not statuses:
        return CliFormatter.page(
            "No matching artifacts.", cursor, next_page, padded=False
        )
    workspace = statuses[0].workspace
    default = "offload" if statuses[0].default_offload else "keep"
    lines = [
        f"Workspace: {_text(str(workspace))}",
        f"Workspace default: {default}",
        "",
    ]
    if show_paths:
        lines.extend(_text(line) for line in _status_paths(statuses))
    else:
        rows = [
            (
                item.artifact.artifact_name,
                item.artifact.stage_id,
                str(item.artifact.run_id),
                _experiment_path(item.artifact.run),
                _size(sum(member.file.file.bytes for member in item.members)),
                item.preference or "unregistered",
                item.retention_policy,
                _local_summary(item),
                _remote_summary(item),
            )
            for item in statuses
        ]
        lines.extend(
            (
                CliFormatter.table(
                    (
                        "ARTIFACT",
                        "STAGE",
                        "RUN",
                        "EXPERIMENT PATH",
                        "SIZE",
                        "PREFERENCE",
                        "POLICY",
                        "LOCAL",
                        "REMOTE (RECORDED)",
                    ),
                    rows,
                ),
                "",
            )
        )
    return CliFormatter.page("\n".join(lines).rstrip(), cursor, next_page)


ExecutionReceipt = (
    RunCompletion[Literal["run"]]
    | RunCompletion[Literal["execute_stage"]]
    | RetrySuccess
    | FinalizeRunSuccess
    | StatusSuccess
    | Response[Literal["publication_status"], PublicationStatus]
    | Response[Literal["retry_publication"], PublicationStatus]
)


def render_execution(result: ExecutionReceipt) -> str:
    """Keep run and transfer state distinct in human-readable receipts."""
    if isinstance(result, StatusSuccess):
        observed = result.result
        when = (
            observed.recorded_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
            if observed.recorded_at
            else "No events"
        )
        stage = observed.details.get("stage_id")
        rows = [("Attempt", observed.event or "Waiting for first event")]
        if stage:
            rows.append(("Stage", str(stage)))
        rows.extend([("Recorded", when), ("Journal", str(observed.path))])
    elif isinstance(result, Response):
        status = result.result
        rows = [
            ("Publication", status.status),
            ("Snapshots", f"{status.completed}/{status.total} complete"),
            ("Operation", str(status.operation_path)),
        ]
        if status.error:
            rows.append(("Error", status.error))
    else:
        rows = [
            ("Run", str(result.run_id)),
            ("Status", "verified"),
            ("Attempt", str(result.attempt_id)),
            ("Result", str(result.resolved_run)),
            ("Journal", str(result.journal)),
        ]
        if result.publication_path:
            rows.append(("Publication", str(result.publication_path)))
    return CliFormatter.blocks(CliFormatter.table(("VIPER", "STATUS"), rows))


def render_environment(diagnosis: PythonEnvironmentDiagnosis) -> str:
    """Display environment health and exact conflicts instead of distribution JSON."""
    lines = [
        f"Python environment: {'healthy' if diagnosis.healthy else 'unhealthy'}",
        f"Interpreter: {diagnosis.interpreter}",
        f"Version: {diagnosis.python_version}",
        f"Installed distributions: {len(diagnosis.distributions)}",
    ]
    if diagnosis.violations:
        lines.append("Violations: " + ", ".join(diagnosis.violations))
    for name, installations in sorted(diagnosis.conflicts.items()):
        lines.append(f"  {name}:")
        lines.extend(f"    {item.version} at {item.root}" for item in installations)
    return "\n".join(lines)


def metric_lines(metric: CatalogMeasurement) -> tuple[str, ...]:
    """Keep named measurements readable without discarding their field identities."""
    name = f"{metric.stage_id}.{metric.metric_id}"
    if isinstance(metric.value, dict):
        width = max(map(len, metric.value), default=0)
        return (
            name,
            *(
                f"  {field:<{width}}  {value:.7g}"
                for field, value in metric.value.items()
            ),
        )
    return (f"{name}={metric.value}",)


def render_catalog_page(
    page: CatalogPage[CatalogRun]
    | CatalogPage[CatalogResult]
    | CatalogPage[CatalogMeasurement]
    | CatalogPage[CatalogBenchmark],
    *,
    next_page: str | None = None,
    sections: tuple[str, ...] = (),
    artifact_values: Mapping[str, tuple[str, ...]] | None = None,
) -> str:
    """Give each scientific catalog a compact table with full immutable identifiers."""
    if not page.items:
        return CliFormatter.page(
            "No matching results.", page.next_cursor, next_page, padded=False
        )
    first = page.items[0]
    if isinstance(first, CatalogRun):
        headers = (
            "RUN ID",
            "EXPERIMENT",
            "EXPERIMENT PATH",
            "VARIANT",
            "REPLICATE",
            "STATUS",
            "COMPLETED",
        )
        rows = [
            (
                str(item.run_id),
                item.experiment_id,
                _experiment_path(item.run),
                item.variant_id,
                item.replicate_id,
                item.status,
                item.completed_at.strftime("%Y-%m-%d %H:%M"),
            )
            for item in page.items
            if isinstance(item, CatalogRun)
        ]
    elif isinstance(first, CatalogResult):
        results = tuple(item for item in page.items if isinstance(item, CatalogResult))
        values = artifact_values or {}
        counts = any(item.measurement_count for item in results)
        metrics = any(item.latest_measurements for item in results)
        artifacts = any(values.get(document_digest(item.run.run)) for item in results)
        benchmarks = any(item.benchmarks for item in results)
        headers = (
            "RUN ID",
            "EXPERIMENT",
            "STATUS",
            "OUTPUTS",
            *(("MEASUREMENTS",) if counts else ()),
            *(("METRICS",) if metrics else ()),
            *(("ARTIFACT VALUES",) if artifacts else ()),
            *(("BENCHMARK",) if benchmarks else ()),
        )
        rows = [
            (
                str(item.run.run_id),
                item.run.experiment_id,
                item.run.status,
                tuple(
                    f"{artifact.stage_id}.{artifact.artifact_name}"
                    for artifact in item.outputs
                )
                or "-",
                *((str(item.measurement_count),) if counts else ()),
                *(
                    (
                        tuple(
                            line
                            for metric in item.latest_measurements
                            for line in metric_lines(metric)
                        )
                        or "-",
                    )
                    if metrics
                    else ()
                ),
                *(
                    (values.get(document_digest(item.run.run)) or "-",)
                    if artifacts
                    else ()
                ),
                *(
                    (
                        tuple(
                            f"{benchmark.benchmark_id}: {benchmark.status}"
                            for benchmark in item.benchmarks
                        )
                        or "-",
                    )
                    if benchmarks
                    else ()
                ),
            )
            for item in results
        ]
    elif isinstance(first, CatalogMeasurement):
        headers = (
            "RUN ID",
            "EXPERIMENT PATH",
            "STAGE",
            "METRIC",
            "VALUE",
            "EPOCH",
            "STEP",
        )
        rows = [
            (
                str(item.run_id),
                _experiment_path(item.run),
                item.stage_id,
                item.metric_id,
                str(item.value),
                str(item.epoch) if item.epoch is not None else "-",
                str(item.step) if item.step is not None else "-",
            )
            for item in page.items
            if isinstance(item, CatalogMeasurement)
        ]
    else:
        headers = (
            "BENCHMARK",
            "EXPERIMENT PATH",
            "STATUS",
            "METRIC",
            "CANDIDATE",
            "CONFIRMATION",
            "MATCH",
        )
        rows = [
            (
                item.benchmark_id,
                _experiment_path(item.run),
                item.status,
                metric.metric_id,
                str(metric.candidate_value),
                str(metric.confirmation_value),
                "yes" if metric.matched else "no",
            )
            for item in page.items
            if isinstance(item, CatalogBenchmark)
            for metric in item.metrics
        ]
    return CliFormatter.page(
        CliFormatter.table(headers, rows),
        page.next_cursor,
        next_page,
        sections=sections,
    )
