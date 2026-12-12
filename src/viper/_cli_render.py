"""Format artifact observations for people without performing I/O."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import PurePosixPath
from urllib.parse import quote

from ._cloud import gcs_file_key
from .artifacts import ArtifactStorageStatus
from .catalog import ArtifactPage, CatalogPage
from .references import GcsFileRef, GitFileRef, HuggingFaceFileRef, ResolvedFileRef
from .serialization import document_digest


def _text(value: str) -> str:
    """Keep embedded control characters visible within one output line."""
    return "".join(char if char.isprintable() else ascii(char)[1:-1] for char in value)


def _page(output: str, cursor: str | None) -> str:
    """Append the shared continuation instruction to a human-readable page."""
    if cursor is not None:
        output += (
            f"\n\nMore results: repeat these filters with --cursor {_text(cursor)}"
        )
    return output


def _run_path(path: str, run_dir: str | None) -> str:
    """Factor an exact run-directory prefix while preserving every path component."""
    if run_dir is not None and path.startswith(f"{run_dir}/"):
        return "${RUN_DIR}/" + path[len(run_dir) + 1 :]
    return path


def _remote_location(reference: ResolvedFileRef, run_dir: str | None = None) -> str:
    """Format cloud object addresses and immutable Git or local-store coordinates."""
    location = reference.stored_at
    if isinstance(location, GcsFileRef):
        key = gcs_file_key(
            location.prefix,
            location.owner,
            location.workspace,
            location.revision,
            _run_path(location.path, run_dir),
        )
        return f"gs://{location.bucket}/{key}"
    if isinstance(location, HuggingFaceFileRef):
        repository_type = {"model": "", "dataset": "datasets/", "space": "spaces/"}[
            location.repo_type
        ]
        return (
            f"https://huggingface.co/{repository_type}{quote(location.repository)}"
            f"/resolve/{location.commit}/files/"
            f"{_run_path(quote(location.path), run_dir)}"
        )
    if isinstance(location, GitFileRef):
        return (
            f"git: {location.repository}@{location.commit}:"
            f"{_run_path(location.path, run_dir)}"
        )
    return (
        f"local store: {location.workspace / location.store} "
        f"(snapshot {location.commit}; member {_run_path(location.path, run_dir)})"
    )


def _table(headers: tuple[str, ...], rows: Sequence[tuple[str, ...]]) -> str:
    """Align complete values while keeping control characters inside their cells."""
    cells = [tuple(_text(value) for value in row) for row in (headers, *rows)]
    widths = [max(map(len, column)) for column in zip(*cells, strict=True)]
    return "\n".join(
        "  ".join(
            value.ljust(width) for value, width in zip(row, widths, strict=True)
        ).rstrip()
        for row in cells
    )


def _size(value: int) -> str:
    """Express byte counts with binary units."""
    if value < 1024:
        return f"{value} B"
    scaled = float(value)
    for unit in ("KiB", "MiB", "GiB", "TiB", "PiB"):
        scaled /= 1024
        if scaled < 1024 or unit == "PiB":
            return f"{scaled:.1f} {unit}"
    raise AssertionError("unreachable size unit")


def render_artifacts(page: ArtifactPage, completed_at: Mapping[str, datetime]) -> str:
    """Render one artifact page while preserving full run identifiers and cursor."""
    rows = []
    for item in page.items:
        completed = completed_at.get(document_digest(item.run))
        rows.append(
            (
                item.artifact_name,
                item.stage_id,
                str(item.run_id),
                _size(sum(member.file.bytes for member in item.files)),
                completed.astimezone(UTC)
                .isoformat(timespec="seconds")
                .replace("+00:00", "Z")
                if completed is not None
                else "unknown",
            )
        )
    output = (
        _table(("ARTIFACT", "STAGE", "RUN", "SIZE", "COMPLETED (UTC)"), rows)
        if rows
        else "No matching artifacts."
    )
    return _page(output, page.next_cursor)


def _remote_summary(status: ArtifactStorageStatus) -> str:
    """Count covered members once per recorded storage destination."""
    destinations: dict[str, set[int]] = {}
    for index, member in enumerate(status.members):
        for reference in member.remote:
            location = reference.stored_at
            if isinstance(location, GcsFileRef):
                label = f"gs://{location.bucket}"
            elif isinstance(location, HuggingFaceFileRef):
                label = f"hf:{location.repo_type}/{location.repository}"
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
    """Count members with at least one unchanged registered local copy."""
    count = sum(
        any(copy.state == "unchanged" for copy in member.local)
        for member in status.members
    )
    return f"{count}/{len(status.members)}"


def _status_paths(statuses: Sequence[ArtifactStorageStatus]) -> list[str]:
    """Group detailed locations by run with reversible workspace/run aliases."""
    runs: dict[tuple[str, str], list[ArtifactStorageStatus]] = {}
    for status in statuses:
        artifact = status.artifact
        run_dir = str(PurePosixPath(artifact.run.stored_at.path).parent)
        runs.setdefault((artifact.run_id, run_dir), []).append(status)
    lines = []
    for (run_id, run_dir), artifacts in runs.items():
        run_path = "/".join(
            "${RUN_ID}" if part == run_id else part
            for part in PurePosixPath(run_dir).parts
        )
        lines.extend((f"RUN_ID = {run_id}", f"RUN_DIR = {run_path}"))
        for status in artifacts:
            artifact = status.artifact
            lines.extend(
                (
                    "",
                    f"Artifact: {artifact.stage_id}.{artifact.artifact_name}",
                    f"Preference: {status.preference or 'unregistered'}; "
                    f"policy: {status.effective_policy}",
                    f"Local: {_local_summary(status)} members unchanged by stat",
                    f"Recorded remote: {_remote_summary(status)}",
                )
            )
            for member in status.members:
                policy = (
                    "unknown"
                    if member.offload_allowed_by_policy is None
                    else "offload"
                    if member.offload_allowed_by_policy
                    else "keep"
                )
                lines.append(
                    f"Member: {_run_path(member.file.file.path, run_dir)} "
                    f"({_size(member.file.file.bytes)}; policy: {policy})"
                )
                lines.extend(
                    f"  Local {copy.state}: "
                    f"${{WORKSPACE}}/{_run_path(copy.location.path, run_dir)}"
                    for copy in member.local
                )
                if not member.local:
                    lines.append("  Local: unregistered")
                lines.extend(
                    f"  Recorded remote: {location}"
                    for location in sorted(
                        {
                            _remote_location(reference, run_dir)
                            for reference in member.remote
                        }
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
) -> str:
    """Render compact storage coverage or full addresses with exact path aliases."""
    statuses = status.items if isinstance(status, CatalogPage) else (status,)
    cursor = status.next_cursor if isinstance(status, CatalogPage) else None
    if not statuses:
        return _page("No matching artifacts.", cursor)
    workspace = statuses[0].workspace
    default = "offload" if statuses[0].default_offload else "keep"
    lines = [
        f"WORKSPACE = {_text(str(workspace))}"
        if show_paths
        else f"Workspace: {_text(str(workspace))}",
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
                _size(sum(member.file.file.bytes for member in item.members)),
                item.preference or "unregistered",
                item.effective_policy,
                _local_summary(item),
                _remote_summary(item),
            )
            for item in statuses
        ]
        lines.extend(
            (
                _table(
                    (
                        "ARTIFACT",
                        "STAGE",
                        "RUN",
                        "SIZE",
                        "PREFERENCE",
                        "POLICY",
                        "LOCAL",
                        "REMOTE",
                    ),
                    rows,
                ),
                "",
            )
        )
    lines.append(
        "Local: unchanged/total members by stat. "
        "Remote: recorded backing/total members; saved verification."
    )
    return _page("\n".join(lines), cursor)
