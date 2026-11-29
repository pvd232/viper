"""Acceptance tests for PAC-06 dispatch and migration failures."""

from __future__ import annotations

import inspect

import pytest
from pydantic import TypeAdapter, ValidationError

import viper.authoring as authoring
import viper.serialization as serialization
import viper.stages as stages

PAIR_BLOCK_ID = "P2-PAC-06"
REQUIREMENT_ID = "PAC-06"
SUPPORTED_KINDS = {"download", "build", "embed", "train", "eval", "diagnostic"}


def test_frozen_stage_union_contains_every_supported_kind() -> None:
    """Keep every stage discriminator in the public frozen union."""
    schema = TypeAdapter(stages.StageApplicationUnion).json_schema()
    assert set(schema["discriminator"]["mapping"]) == SUPPORTED_KINDS


def test_resolved_stage_union_contains_every_supported_kind() -> None:
    """Keep every stage discriminator in the resolved union."""
    schema = TypeAdapter(stages.StageResultUnion).json_schema()
    mapping = schema["discriminator"]["mapping"]
    assert set(mapping) == SUPPORTED_KINDS
    assert len({mapping[kind] for kind in SUPPORTED_KINDS - {"download"}}) == 1
    assert mapping["download"] != mapping["train"]


def test_stage_dispatch_has_explicit_unsupported_kind_error() -> None:
    """Reject unsupported kinds rather than silently authoring an eval."""
    source = inspect.getsource(authoring.stage)
    assert "unsupported stage kind" in source


def test_unknown_stage_discriminator_is_rejected_by_name() -> None:
    """Report the received discriminator instead of guessing its subtype."""
    with pytest.raises(ValidationError, match="unknown"):
        TypeAdapter(stages.StageApplicationUnion).validate_python(
            {"kind": "unknown", "schema_version": 2}
        )
    with pytest.raises(ValidationError, match="unknown"):
        TypeAdapter(stages.StageResultUnion).validate_python(
            {"kind": "unknown", "schema_version": 2}
        )


@pytest.mark.parametrize("retired", ["params", "parameter_model", "stage_params"])
def test_version_one_config_vocabulary_gets_migration_error(retired: str) -> None:
    """Reject affected version-1 documents with an actionable message."""
    with pytest.raises(
        serialization.MigrationRequiredError,
        match=rf"schema version 1.+{retired}.+config",
    ):
        serialization.load_stage_document(
            {"kind": "train", "schema_version": 1, retired: {}}
        )


def test_version_one_authoring_artifacts_get_migration_error() -> None:
    """Explain the output vocabulary when an old authoring document is loaded."""
    with pytest.raises(
        serialization.MigrationRequiredError,
        match=r"schema version 1.+artifacts.+outputs",
    ):
        serialization.load_stage_document(
            {"kind": "train", "schema_version": 1, "artifacts": {}}
        )
