"""Test whether the runner saves and publishes execution attempt records."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from tests.fixtures import metric_spec
from tests.test_storage import InMemoryViperCloudProvider, install_in_memory_cloud
from viper import config, metrics
from viper._metric_records import stage_results
from viper._source import RunFetcher
from viper._verification.attempt import _verify_measurement_stream
from viper.execution._publication import publish_attempt_files
from viper.journal import DurableJournal
from viper.metrics import MeasurementSink
from viper.references import is_gcs_file
from viper.storage import ArtifactStore, ViperCloudDestination


def test_attempt_publishes_evidence_to_selected_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Publish journal, metric, verification, and log bytes directly to cloud."""
    run_id = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
    run_root = f"experiments/example/runs/baseline/{run_id}"
    journal = DurableJournal(tmp_path / run_root / "attempts/1/journal.jsonl")
    journal.path.parent.mkdir(parents=True)
    journal.path.write_bytes(b'{"state":"terminal"}\n')
    measurement = tmp_path / run_root / "attempts/1/measurements/train.score.jsonl"
    verification = tmp_path / run_root / "attempts/1/metric_verification/score.json"
    verification.parent.mkdir(parents=True)
    MeasurementSink(
        measurement, run_id=run_id, attempt_id=1, stage_id="train", metric_id="score"
    ).append(1.0)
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
    assert all(is_gcs_file(item) for item in stored)
    assert (tmp_path / ".viper/store/registry.sqlite3").is_file()
    assert not (tmp_path / ".viper/store/objects").exists()


def _loss(predictions, targets):
    """Compute the mean squared error in the certified expression subset."""
    return ((predictions - targets) ** 2).mean()


def test_cloud_recovers_observation_and_certified_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Restore identical values with distinct origins and replay the certified one."""
    source, fresh = tmp_path / "source", tmp_path / "fresh"
    for root in (source, fresh):
        root.mkdir()
        (root / "viper.toml").touch()
    client = InMemoryViperCloudProvider(source)
    install_in_memory_cloud(monkeypatch, source, client)
    run_id = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
    run_root = f"experiments/example/runs/baseline/{run_id}"
    attempt = source / run_root / "attempts/1"
    journal = DurableJournal(attempt / "journal.jsonl")
    attempt.mkdir(parents=True)
    journal.path.write_bytes(b'{"state":"terminal"}\n')
    path = attempt / "measurements/train.loss.jsonl"
    with stage_results(source):
        sink = MeasurementSink(
            path, run_id=run_id, attempt_id=1, stage_id="train", metric_id="loss"
        )
        loss = metrics.MetricHandle(
            _loss, sink, metrics._MetricInputs(config.MetricConfig())
        )
        observed = loss.log(5.0, step=1)
        certified = loss.evaluate(
            np.array([1, 3], dtype=np.float32),
            np.zeros(2, dtype=np.float32),
            step=2,
            require_certified=True,
        )
    _, (stream,), _, _ = publish_attempt_files(
        source,
        ViperCloudDestination(owner="machina", workspace="weekend_models"),
        run_root,
        1,
        journal,
        {},
        [path],
        [],
    )
    source.rename(tmp_path / "offline")
    monkeypatch.chdir(fresh)
    install_in_memory_cloud(monkeypatch, fresh, client)
    store = ArtifactStore(fresh, allow_foreign_local=False)
    assert is_gcs_file(stream.stored_at)
    with RunFetcher(fresh, store, "") as fetcher:
        rows = tuple(
            metrics.RecordedMetric.model_validate_json(line)
            for line in fetcher.read(stream).splitlines()
        )
        _verify_measurement_stream(
            rows, metric_spec("loss", "training"), stream.stored_at, fetcher
        )
    first, second = metrics.load(observed.ref), metrics.load(certified.ref)
    assert first.bits == second.bits == certified.bits
    assert first.ref != second.ref and first.reason == "observed"
    assert second.status == "certified" and second.exact("value") == 5
    assert metrics.audit(second.ref).fields.decision == "passed"
