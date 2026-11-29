"""Validate workspace config in a dedicated worker process."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .._config.validation import (
    ConfigValidationContext,
    config_type_path,
    validate_config,
)
from ..references import byte_identity_mismatch
from ..serialization import load_stage_document, parse_yaml_bytes
from ..stages import ComputationApplication


def main() -> int:
    """Validate frozen stage config and write its effective JSON mapping."""
    context_path = os.environ.get("VIPER_CONTEXT_PATH")
    if context_path is None:
        raise ValueError("VIPER_CONTEXT_PATH is required")
    context = ConfigValidationContext.model_validate_json(
        Path(context_path).read_text(encoding="utf-8")
    )
    raw = context.stage_spec_path.read_bytes()
    if byte_identity_mismatch(
        raw, context.stage_identity.bytes, context.stage_identity.sha256
    ):
        raise ValueError("config worker stage differs from its frozen identity")
    stage = load_stage_document(parse_yaml_bytes(raw))
    if not isinstance(stage, ComputationApplication):
        raise ValueError("config validation requires a parameterized stage")
    reference = stage.config_type
    validated = validate_config(
        config_type_path(Path.cwd(), reference),
        reference,
        stage.config,
        type(stage.config),
    )
    context.result_path.write_text(
        json.dumps(validated, sort_keys=True, separators=(",", ":")),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
