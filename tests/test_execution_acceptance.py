"""Test whether the runner saves and publishes execution attempt records."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_storage import InMemoryViperCloudProvider, install_in_memory_cloud
from viper.execution._publication import publish_attempt_files
from viper.journal import DurableJournal
from viper.references import GcsFileRef
from viper.storage import ViperCloudDestination


def test_attempt_publishes_evidence_to_selected_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Publish journal, metric, verification, and log bytes directly to cloud."""
    run_root = "experiments/example/runs/run"
    journal = DurableJournal(tmp_path / run_root / "attempts/1/journal.jsonl")
    journal.path.parent.mkdir(parents=True)
    journal.path.write_bytes(b'{"state":"terminal"}\n')
    measurement = tmp_path / run_root / "attempts/1/measurements/score.json"
    verification = tmp_path / run_root / "attempts/1/metric_verification/score.json"
    measurement.parent.mkdir(parents=True)
    verification.parent.mkdir(parents=True)
    measurement.write_bytes(b'{"value":1}\n')
    verification.write_bytes(b'{"verified":true}\n')
    client = InMemoryViperCloudProvider(tmp_path)
    install_in_memory_cloud(monkeypatch, tmp_path, client)

    journal_ref, measurements, verifications, logs = publish_attempt_files(
        tmp_path,
        ViperCloudDestination(owner="machina", workspace="weekend_models"),
        run_root,
        1,
        journal,
        {f"{run_root}/attempts/1/logs/stage.log": b"complete\n"},
        [measurement],
        [verification],
    )

    stored = (
        journal_ref.stored_at,
        measurements[0].stored_at,
        verifications[0].stored_at,
        logs[0].stored_at,
    )
    assert all(isinstance(item, GcsFileRef) for item in stored)
    assert (tmp_path / ".viper/store/registry.sqlite3").is_file()
    assert not (tmp_path / ".viper/store/objects").exists()
