"""Tests for artifact-loader identities and typed validation outcomes."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from tests.fixtures import (
    DEFAULT_ARTIFACT_LOADER_SOURCE,
    artifact_loader_ref,
)
from viper._modules import verify_artifact_loader_bytes
from viper.artifact_loaders import (
    ArtifactGuarantee,
    ArtifactLoaderError,
)
from viper.worker import WorkerOutcome


def test_artifact_loader_reference_accepts_its_exact_source() -> None:
    """Accept source bytes matching the frozen loader identity."""
    reference = artifact_loader_ref("project/loaders/bytes_file.py")

    verify_artifact_loader_bytes(reference, DEFAULT_ARTIFACT_LOADER_SOURCE)


def test_artifact_loader_reference_rejects_same_length_tampering() -> None:
    """Reject changed loader bytes even when the byte count is unchanged."""
    reference = artifact_loader_ref("project/loaders/bytes_file.py")
    tampered = bytearray(DEFAULT_ARTIFACT_LOADER_SOURCE)
    tampered[-2] = ord(" ")

    with pytest.raises(ArtifactLoaderError, match="loader SHA-256 differs"):
        verify_artifact_loader_bytes(reference, bytes(tampered))


def test_artifact_worker_result_requires_one_outcome() -> None:
    """Reject worker results that contain neither success nor failure."""
    with pytest.raises(ValidationError, match="requires one outcome"):
        WorkerOutcome[ArtifactGuarantee]()


def test_artifact_validation_names_the_established_guarantee() -> None:
    """Represent generic loadability and reserved semantic validation distinctly."""
    for guarantee in ("artifact.loadability", "artifact.semantic.resume_state"):
        reply = WorkerOutcome[ArtifactGuarantee].model_validate({"value": guarantee})
        assert reply.value == guarantee
    with pytest.raises(ValidationError, match="requires one outcome"):
        WorkerOutcome[ArtifactGuarantee](value="artifact.loadability", error="aborted")
    with pytest.raises(ValidationError):
        WorkerOutcome[ArtifactGuarantee].model_validate({"value": "unknown"})


def test_metric_reply_is_exclusive() -> None:
    """Reject missing metric receipts and prevent the artifact channel crossing over."""
    for payload in ({}, {"value": "artifact.loadability"}, {"error": "e", "value": 0}):
        with pytest.raises(ValidationError):
            WorkerOutcome[int].model_validate(payload)
    assert WorkerOutcome[int](value=0).value == 0
