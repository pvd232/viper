"""Bind portable result artifacts to native verification and dependency traversal."""

import json
from pathlib import Path

import pytest

from tests import _compiler as portable
from tests import test_portable_plan as examples
from tests.test_verification_acceptance import build_complete_fixture, fetch_attempt
from viper import _portable_run, diagnostics
from viper._graph import RunGraphReader
from viper._source import RunFetcher
from viper._verification import metrics
from viper._verification.storage import RecordResolver
from viper.artifact_values import ResolvedSingleFileArtifact
from viper.evidence import VerificationError
from viper.references import ResolvedFileRef
from viper.runs import RunPlan
from viper.serialization import load_stage_result_document, parse_yaml_bytes
from viper.storage import ArtifactStore

checker = examples.checker


def test_attempt_binds_result(tmp_path: Path, checker: Path, monkeypatch):
    """Use an existing run fixture to require both the attempt and stage output."""
    resolved, documents, _ = build_complete_fixture()
    run = RunPlan.model_validate(
        parse_yaml_bytes(documents.fetch(resolved.spec.stored_at))
    )
    attempt = fetch_attempt(documents, resolved.attempts[0])
    stage_ref = attempt.resolved_stages[-1]
    stage = stage_ref.stage_id
    owner = diagnostics.Origin(
        run=run.run_id,
        attempt=attempt.attempt_id,
        stage=stage,
        file=f"{run.run_id}/attempts/{attempt.attempt_id}/{stage}/observations.json",
    )
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").write_text('[storage]\ndestination = "local"\n')
    source = tmp_path / "inputs.npz"
    plan = examples._example(checker, source)
    result_id = _portable_run.execute(
        plan, artifact=source, checker=checker, origin=owner, run=run
    )
    with pytest.raises(VerificationError, match="producing attempt"):
        _portable_run.for_attempt(owner, attempt, run)

    bound = attempt.model_copy(
        update={
            "metric_verification_files": (*attempt.metric_verification_files, result_id)
        }
    )
    assert _portable_run.for_attempt(owner, bound, run) == result_id
    assert _portable_run._match_output(run, bound, stage, result_id) == result_id
    substituted = result_id.model_copy(update={"sha256": "0" * 64})
    with pytest.raises(VerificationError, match="stage result differs"):
        _portable_run._match_output(run, bound, stage, substituted)

    # A stage file alone cannot establish that its attempt succeeded.
    with pytest.raises(VerificationError, match="producing run pointer"):
        portable.cite(result_id)
    result = portable.MetricEvidence.model_validate_json(
        ArtifactStore().read(result_id)
    )
    assert result.path == result_id.stored_at.path
    assert result.authorization.origin.run == run.run_id
    assert tuple(result.fields)[1] == "distance"

    original = RecordResolver(documents.fetch).resolve(
        stage_ref, load_stage_result_document, "missing stage"
    )
    records = RecordResolver(None)
    with pytest.raises(VerificationError, match="stage output"):
        metrics._portable_evidence(result_id, bound, records, run, {stage: original})

    artifact = ResolvedSingleFileArtifact(
        relative_path=result_id.stored_at.path, file=result_id.snapshot_member()
    )
    declared = original.model_copy(
        update={"artifacts": {**original.artifacts, "metric_result": artifact}}
    )
    assert metrics._portable_evidence(result_id, bound, records, run, {stage: declared})
    wrong = bound.model_copy(update={"attempt_id": attempt.attempt_id + 1})
    with pytest.raises(VerificationError, match="different attempt"):
        metrics._portable_evidence(result_id, wrong, records, run, {stage: declared})

    # Native graph traversal must find both immutable dependencies without
    # having to know private artifact paths or a portable-only catalog.
    reader = RunGraphReader(
        fetcher=RunFetcher(tmp_path, ArtifactStore(), str(run.source.repository))
    )
    reader.discover_reference(result_id, _portable_run.decode_result)
    assert isinstance(result.source, ResolvedFileRef)
    for dependency in (result.source, result.checker):
        assert reader.source_files[dependency.stored_at] == (
            dependency.bytes,
            dependency.sha256,
        )


def test_failed_numerical_check_writes_nothing(
    tmp_path: Path, checker: Path, monkeypatch
):
    """Require verified answers before storing even the audit dependencies."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").write_text('[storage]\ndestination = "local"\n')
    path = tmp_path / "input.npz"
    plan = examples._example(checker, path)
    launch = diagnostics._worker_bytes

    def corrupt(job, *options):
        """Change both worker responses by one binary64 step."""
        result = json.loads(launch(job, *options))
        result["result"][0][1] += 1
        return json.dumps(result).encode()

    def reject_write(*args, **kwargs):
        """Observe any premature artifact publication."""
        raise AssertionError("published before numerical verification")

    monkeypatch.setattr(diagnostics, "_worker_bytes", corrupt)
    monkeypatch.setattr(ArtifactStore, "write", reject_write)
    with pytest.raises(VerificationError, match="result verification failed"):
        _portable_run.execute(plan, artifact=path, checker=checker)
