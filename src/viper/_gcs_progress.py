"""Describe and report GCS transfer progress without loading its SDK."""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Literal

from pydantic import Field

from ._schema import SHA256, ProtocolModel, RelPath
from .ids import HumanId

GcsProgressPhase = Literal[
    "manifest_cache_hit",
    "manifest_load_start",
    "manifest_load_done",
    "upload_start",
    "upload_done",
    "upload_reuse",
    "seal_start",
    "seal_done",
    "fetch_start",
    "fetch_done",
    "stream_fetch_start",
    "stream_fetch_sliced_start",
    "stream_fetch_sliced_done",
    "stream_fetch_python_start",
    "stream_fetch_python_done",
    "stream_fetch_done",
    "verify_start",
    "verify_done",
]


class GcsProgressEvent(ProtocolModel):
    """Describe one GCS operation boundary for publication and restore diagnostics."""

    phase: GcsProgressPhase = Field(description="GCS operation phase.")
    bucket: str = Field(description="GCS bucket used by the operation.")
    key: str = Field(description="GCS object key used by the operation.")
    owner: HumanId | None = Field(default=None, description="Logical Viper owner.")
    workspace: HumanId | None = Field(
        default=None,
        description="Logical Viper workspace.",
    )
    revision: SHA256 | None = Field(
        default=None,
        description="Content-derived Viper revision when known.",
    )
    path: RelPath | None = Field(
        default=None,
        description="Repository-relative artifact path when known.",
    )
    bytes: int | None = Field(default=None, description="Expected object byte count.")
    file_count: int | None = Field(
        default=None,
        description="Number of manifest members when the operation handles a seal.",
    )


GcsProgressSink = Callable[[GcsProgressEvent], None]


def format_gcs_progress_event(event: GcsProgressEvent) -> str:
    """Render one GCS progress event as a compact stderr line."""
    details = [
        f"phase={event.phase}",
        f"bucket={event.bucket}",
        f"key={event.key}",
    ]
    if event.path is not None:
        details.append(f"path={event.path}")
    if event.bytes is not None:
        details.append(f"bytes={event.bytes}")
    if event.file_count is not None:
        details.append(f"files={event.file_count}")
    return "viper gcs " + " ".join(details)


def stderr_gcs_progress(event: GcsProgressEvent) -> None:
    """Write GCS progress events exclusively to stderr."""
    print(format_gcs_progress_event(event), file=sys.stderr, flush=True)
