"""Render complete recorded artifact addresses without accessing their storage."""

import os
import re
import shutil
import sys
from pathlib import Path
from typing import NoReturn

import pytest

from tests.fixtures import catalog_artifact
from viper._cli_render import CliFormatter, render_artifact_status, render_execution
from viper._cloud import LocalSource
from viper._progress import Reporter, active, machine_output, reporting, transfer
from viper.api import StatusSuccess
from viper.artifacts import (
    ArtifactLocalCopy,
    ArtifactMemberStorage,
    ArtifactStorageStatus,
)
from viper.catalog import CatalogPage
from viper.references import (
    GcsStageResultSnapshotRef,
    GitFileRef,
    HuggingFaceStageResultSnapshotRef,
    LocalStageResultSnapshotRef,
    ResolvedFileRef,
    StoredFile,
)


@pytest.fixture
def observed_status(tmp_path: Path) -> ArtifactStorageStatus:
    """Keep the inspecting workspace distinct from the original snapshot owner."""
    artifact = catalog_artifact(tmp_path)
    return ArtifactStorageStatus(
        workspace=tmp_path / "inspecting",
        artifact=artifact,
        preference="keep",
        default_offload=True,
        members=(
            ArtifactMemberStorage(
                file=artifact.files[0],
                offload_allowed_by_policy=False,
                local=(
                    ArtifactLocalCopy(
                        location=LocalSource(
                            path="cache/payload.bin",
                            observed_stat=(1, 2, 3, 4),
                            custody="cache",
                        ),
                        state="unchanged",
                    ),
                ),
                remote=(),
            ),
        ),
    )


def _backings(status: ArtifactStorageStatus, *locations) -> ArtifactStorageStatus:
    """Attach immutable address records without contacting any provider."""
    member = status.members[0]
    references = tuple(
        ResolvedFileRef(
            sha256=member.file.file.sha256,
            bytes=member.file.file.bytes,
            stored_at=location,
        )
        for location in locations
    )
    return status.model_copy(
        update={"members": (member.model_copy(update={"remote": references}),)}
    )


def test_status_shows_absolute_local_and_shared_physical_gcs_location(
    observed_status: ArtifactStorageStatus, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use the observing workspace and each backing's own physical object path."""
    first = StoredFile(
        snapshot=GcsStageResultSnapshotRef(
            bucket="bucket",
            prefix="archive/viper",
            owner="owner",
            workspace="workspace",
            revision="a" * 64,
        ),
        path="copies/shared.bin",
    )
    second = first.model_copy(
        update={
            "snapshot": first.snapshot.model_copy(update={"revision": "b" * 64}),
            "path": "mirrors/same.bin",
        }
    )
    status = _backings(observed_status, first, second)

    def forbidden(*args: object, **kwargs: object) -> NoReturn:
        """Reject filesystem inspection while rendering recorded metadata."""
        raise AssertionError("renderer accessed the filesystem")

    for operation in ("open", "stat", "lstat", "resolve"):
        monkeypatch.setattr(Path, operation, forbidden)
    rendered = render_artifact_status(status, show_paths=True)
    assert f"Workspace: {status.workspace}" in rendered
    assert f"Local file (unchanged): {status.workspace}/cache/payload.bin" in rendered
    digest = status.members[0].file.file.sha256
    assert (
        rendered.count(f"gs://bucket/archive/viper/owner/workspace/blobs/{digest}") == 1
    )
    assert "Recorded remote: gs://bucket 1/1" in rendered
    compact = render_artifact_status(status)
    assert "gs://bucket 1/1" in compact
    assert "/copies/shared.bin" not in compact
    assert status.artifact.run_id in compact
    assert all(
        column in compact
        for column in (
            "ARTIFACT",
            "STAGE",
            "RUN",
            "SIZE",
            "PREFERENCE",
            "POLICY",
            "LOCAL",
            "REMOTE",
        )
    )


@pytest.mark.parametrize(
    "repo_type,prefix", [("model", ""), ("dataset", "datasets/"), ("space", "spaces/")]
)
def test_status_shows_pinned_huggingface_file_urls(
    observed_status, repo_type, prefix
) -> None:
    """Include the Hub category, commit, sealed files directory, and URL escaping."""
    reference = StoredFile(
        snapshot=HuggingFaceStageResultSnapshotRef(
            repository="owner/repository", repo_type=repo_type, commit="c" * 40
        ),
        path="data/my atlas.h5ad",
    )
    rendered = render_artifact_status(
        _backings(observed_status, reference), show_paths=True
    )
    assert (
        f"https://huggingface.co/{prefix}owner/repository/resolve/{'c' * 40}"
        "/files/data/my%20atlas.h5ad" in rendered
    )


def test_status_preserves_git_and_local_snapshot_coordinates(observed_status) -> None:
    """Keep logical snapshot addresses distinct from registered local file paths."""
    git = GitFileRef(
        repository="https://github.com/owner/repository.git",
        commit="d" * 40,
        path="data/payload.bin",
    )
    local = StoredFile(
        snapshot=LocalStageResultSnapshotRef(
            workspace=observed_status.workspace / "origin",
            store="store",
            commit="e" * 64,
        ),
        path="logical/member.bin",
    )
    rendered = render_artifact_status(
        _backings(observed_status, git, local), show_paths=True
    )
    assert (
        f"git: https://github.com/owner/repository.git@{'d' * 40}:data/payload.bin"
        in rendered
    )
    assert (
        f"local store: {local.snapshot.workspace}/store (snapshot {'e' * 64}; "
        "member logical/member.bin)" in rendered
    )


def test_status_page_preserves_all_run_ids_and_continuation(observed_status) -> None:
    """Render every selected artifact with its run identity and next-page cursor."""
    other_run = "01ARZ3NDEKTSV4RRFFQ69G5FAW"
    other = observed_status.model_copy(
        update={
            "artifact": observed_status.artifact.model_copy(
                update={"run_id": other_run}
            )
        }
    )
    page = CatalogPage[ArtifactStorageStatus](
        items=(observed_status, other), next_cursor="ArtifactQuery.fixture:20"
    )
    rendered = render_artifact_status(page)
    assert observed_status.artifact.run_id in rendered
    assert other_run in rendered
    assert rendered.count("Workspace default:") == 1
    assert rendered.startswith("\n") and rendered.endswith("Next page: --offset 20\n")
    assert (
        render_artifact_status(CatalogPage[ArtifactStorageStatus](items=()))
        == "No matching artifacts."
    )


@pytest.mark.parametrize(
    "filename", ["atlas.bin", "price$5-${WORKSPACE}-${RUN_DIR}-${RUN_ID}.bin"]
)
def test_status_preserves_literal_paths_and_dollar_signs(
    observed_status, filename
) -> None:
    """Show complete paths while preserving dollar signs as actual filename content."""
    run_id = observed_status.artifact.run_id
    run_dir = f"runs/{run_id}"
    member = observed_status.members[0]
    path = f"{run_dir}/artifacts/prepare/{filename}"
    local = member.local[0].model_copy(
        update={"location": member.local[0].location.model_copy(update={"path": path})}
    )
    status = observed_status.model_copy(
        update={
            "members": (
                member.model_copy(
                    update={
                        "file": member.file.model_copy(
                            update={
                                "file": member.file.file.model_copy(
                                    update={"path": path}
                                )
                            }
                        ),
                        "local": (local,),
                    }
                ),
            )
        }
    )
    remote = StoredFile(
        snapshot=GcsStageResultSnapshotRef(
            bucket="bucket",
            prefix="archive/viper",
            owner="owner",
            workspace="workspace",
            revision="a" * 64,
        ),
        path=path,
    )
    status = _backings(status, remote)
    rendered = render_artifact_status(status, show_paths=True)
    assert f"Run ID: {run_id}" in rendered
    assert f"Stage: {status.artifact.stage_id}" in rendered
    assert f"Artifact: {status.artifact.artifact_name}" in rendered
    assert f"Declared member: {path} " in rendered
    assert f"Local file (unchanged): {status.workspace / path}" in rendered
    digest = status.members[0].file.file.sha256
    assert f"gs://bucket/archive/viper/owner/workspace/blobs/{digest}" in rendered
    assert not any(
        line.startswith(("WORKSPACE =", "RUN_DIR =", "RUN_ID ="))
        for line in rendered.splitlines()
    )


@pytest.mark.parametrize(
    "preference,default,permission,state,policy,local",
    [
        ("inherit", False, False, "unchanged", "keep", "1/1"),
        ("inherit", True, True, "unchanged", "offload", "1/1"),
        ("keep", True, False, "unchanged", "keep", "1/1"),
        ("offload", False, True, "unchanged", "offload", "1/1"),
        ("offload", False, False, "unchanged", "offload", "1/1 shared"),
        ("inherit", True, False, "unchanged", "offload", "1/1 shared"),
        ("offload", False, False, "missing", "offload", "0/1"),
        ("offload", False, False, "changed", "offload", "0/1"),
        ("offload", False, False, "unreadable", "offload", "0/1"),
        ("offload", False, None, "unchanged", "offload", "1/1"),
        (None, True, None, "unchanged", "unknown", "1/1"),
        (None, True, None, None, "unknown", "0/1"),
    ],
)
def test_status_separates_artifact_policy_from_shared_local_retention(
    observed_status, preference, default, permission, state, policy, local
) -> None:
    """Keep artifact policy stable while identifying shared unchanged local bytes."""
    member = observed_status.members[0]
    status = observed_status.model_copy(
        update={
            "preference": preference,
            "default_offload": default,
            "members": (
                member.model_copy(
                    update={
                        "offload_allowed_by_policy": permission,
                        "local": ()
                        if state is None
                        else (member.local[0].model_copy(update={"state": state}),),
                    }
                ),
            ),
        }
    )
    row = next(
        line
        for line in render_artifact_status(status).splitlines()
        if line.startswith("atlas ")
    )
    assert re.split(r" {2,}", row)[6:8] == [policy, local]
    detailed = render_artifact_status(status, show_paths=True)
    assert f"Preference: {preference or 'unregistered'}; policy: {policy}" in detailed
    assert f"Local: {local}" in detailed.splitlines()
    assert (
        "Local file: unknown (unregistered)"
        if state is None
        else f"Local file ({state}): {status.workspace / member.local[0].location.path}"
    ) in detailed
    eligibility = (
        "unknown" if permission is None else "allowed" if permission else "blocked"
    )
    assert f"offload: {eligibility})" in detailed


def test_status_identifies_partial_shared_retention_in_a_mixed_bundle(
    observed_status,
) -> None:
    """Show shared local members while the artifact itself permits offload."""
    blocked = observed_status.members[0]
    allowed = blocked.model_copy(update={"offload_allowed_by_policy": True})
    missing = blocked.model_copy(
        update={
            "local": (blocked.local[0].model_copy(update={"state": "missing"}),),
        }
    )
    status = observed_status.model_copy(
        update={
            "preference": "inherit",
            "default_offload": True,
            "members": (blocked, allowed, missing),
        }
    )
    assert status.effective_policy == "mixed"
    row = next(
        line
        for line in render_artifact_status(status).splitlines()
        if line.startswith("atlas ")
    )
    assert re.split(r" {2,}", row)[6:8] == ["offload", "2/3 shared"]
    detailed = render_artifact_status(status, show_paths=True)
    assert "Preference: inherit; policy: offload" in detailed
    assert "Local: 2/3 shared" in detailed.splitlines()
    assert "offload: allowed)" in detailed
    assert "offload: blocked)" in detailed


def test_progress_renders_transitions_rate_and_quiet_heartbeat(
    monkeypatch, capsys
) -> None:
    """Throttle transfers, keep silent phases visible, and leave stdout clean."""
    # Keep the exact 10 s and 25 s boundaries independent of host uptime.
    monkeypatch.setattr("viper._progress.time.monotonic", lambda: 0.0)
    reporter = Reporter()
    reporter.stage("1/2  atlas", "Downloading")
    first = reporter.last
    reporter.update(transfer(1024, 4096, 1024))
    reporter.tick(first + 9)
    reporter.tick(first + 10)
    reporter.tick(first + 34)
    reporter.tick(first + 35)
    reporter.stage("2/2  train", "Running")
    captured = capsys.readouterr()
    assert not captured.out
    lines = captured.err.splitlines()
    assert len(lines) == 4 and lines[1].startswith("[00:10]")
    assert lines[2].startswith("[00:35]")
    assert "25.0%" in lines[1] and "ETA 00:03" in lines[1]
    assert "train" in lines[-1] and "ETA" not in lines[-1]
    assert "ETA" not in transfer(12, None, 0)


def test_progress_scope_resets_after_failure(monkeypatch, capsys) -> None:
    """A failed interactive run must leave no live reporter or structured output."""
    monkeypatch.setenv("VIPER_PROGRESS", "1")
    with machine_output(True), reporting("hidden") as silent:
        assert silent is None
    with pytest.raises(ValueError), reporting("loading") as progress:
        assert progress is not None and active() is progress
        raise ValueError("credential omitted")
    assert active() is None
    monkeypatch.setenv("VIPER_PROGRESS", "0")
    with reporting("quiet") as quiet:
        assert quiet is None
    output = capsys.readouterr()
    assert not output.out and "Failed" in output.err
    assert not any(s in output.err for s in ("credential", "hidden", "quiet"))


def test_human_receipt_contains_stage_and_observed_time(tmp_path: Path) -> None:
    """Identify the recorded transition without claiming current liveness."""
    status = StatusSuccess.model_validate(
        dict(
            operation="status",
            result=dict(
                path=tmp_path / "journal",
                entry_count=3,
                state="running_stage",
                event="stage execution started",
                recorded_at="2026-12-14T11:36:41Z",
                details={"stage_id": "load"},
            ),
        )
    )
    assert status.result.next_states == ("publishing_stage", "terminal")
    assert not status.result.terminal
    shown = render_execution(status)
    assert (
        "11:36:41 UTC" in shown
        and "load" in shown
        and "stage execution started" in shown
    )


def test_structured_cli_padding_and_section_spacing() -> None:
    """Adjacent sections and table edges receive exactly one blank line."""
    formatted = CliFormatter.blocks("Heading\n  value\n", "\nNext section")
    assert formatted == "\nHeading\n  value\n\nNext section\n"
    assert CliFormatter.page("RUN ID\nrun", None) == "\nRUN ID\nrun\n"


def test_cli_formatter_counts_full_width_not_just_header(monkeypatch):
    """Use the width of the widest body row even when the last header is short."""
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(shutil, "get_terminal_size", lambda: os.terminal_size((28, 20)))
    output = CliFormatter.table(("RUN", "VALUES"), [("id", ("a" * 24, "second"))])
    assert "─" not in output
    assert "a" * 24 in output and "second" in output
    assert max(map(len, output.splitlines())) <= 28
