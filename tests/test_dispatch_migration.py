"""Check the supported application and result discriminators."""

from __future__ import annotations

import pytest
from pydantic import TypeAdapter, ValidationError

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
