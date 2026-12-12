"""Format artifact observations for people without performing I/O."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

from .artifacts import ArtifactStorageStatus
from .catalog import ArtifactPage
from .serialization import document_digest


def _table(headers: tuple[str, ...], rows: Sequence[tuple[str, ...]]) -> str:
    """Align complete values while keeping control characters inside their cells."""
    cells = [
        tuple(
            "".join(char if char.isprintable() else ascii(char)[1:-1] for char in value)
            for value in row
        )
        for row in (headers, *rows)
    ]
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
    if page.next_cursor is not None:
        output += (
            f"\n\nMore results: repeat these filters with --cursor {page.next_cursor}"
        )
    return output


def render_artifact_status(status: ArtifactStorageStatus) -> str:
    """Show policy separately from local presence and recorded remote coverage."""
    artifact = status.artifact
    count = len(status.members)
    local = sum(
        any(copy.state == "unchanged" for copy in member.local)
        for member in status.members
    )
    remote = sum(bool(member.remote) for member in status.members)
    lines = [
        f"Artifact: {artifact.stage_id}.{artifact.artifact_name}",
        f"Run: {artifact.run_id}",
        f"Preference: {status.preference or 'unregistered'}",
        f"Workspace default: {'offload' if status.default_offload else 'keep'}",
        f"Effective policy: {status.effective_policy}",
        f"Local: {local}/{count} members unchanged by stat",
        f"Recorded remote backing: {remote}/{count} members",
        "",
    ]
    rows = [
        (
            member.file.file.path,
            _size(member.file.file.bytes),
            "unknown"
            if member.offload_allowed_by_policy is None
            else "offload"
            if member.offload_allowed_by_policy
            else "keep",
            "; ".join(f"{copy.state}: {copy.location.path}" for copy in member.local)
            or "unregistered",
            ", ".join(sorted({reference.stored_at.kind for reference in member.remote}))
            or "none recorded",
        )
        for member in status.members
    ]
    lines.append(
        _table(("MEMBER", "SIZE", "POLICY", "LOCAL COPIES", "REMOTE BACKING"), rows)
    )
    lines.append(
        "\nLocal state uses file metadata; remote backing reflects saved verification."
    )
    return "\n".join(lines)
