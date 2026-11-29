"""Acceptance tests for the PAC-04 terminal diagnostic stage."""

from __future__ import annotations

from pathlib import Path
from typing import Generic, TypeVar, get_args

import pytest
from pydantic import TypeAdapter, ValidationError

import viper.authoring as authoring
import viper.config as config
import viper.metrics as metrics
import viper.outputs as outputs
import viper.stages as stages
from viper.roles import DataRole

PAIR_BLOCK_ID = "P2-PAC-04"
REQUIREMENT_ID = "PAC-04"
OutputT = TypeVar("OutputT")


def test_diagnostic_has_one_public_identifier() -> None:
    """Use diagnostic consistently for the config, decorator, and kind."""
    assert hasattr(config, "DiagnosticConfig")
    assert hasattr(stages, "diagnostic")
    assert not hasattr(config, "DiagnoseConfig")
    assert not hasattr(stages, "diagnose")


def test_diagnostic_decorator_binds_the_diagnostic_kind() -> None:
    """Attach diagnostic identity to one workspace callable."""

    class DiagnosticConfig(config.DiagnosticConfig):
        top_k: int

    @stages.diagnostic(config=DiagnosticConfig)
    def inspect_model(context: object) -> None:
        del context

    definition = stages.stage_definition(inspect_model)
    assert definition.kind == "diagnostic"
    assert definition.config_type is DiagnosticConfig


def test_diagnostic_spec_is_in_frozen_and_resolved_unions() -> None:
    """Deserialize diagnostic documents through both stage unions."""
    spec_mapping = TypeAdapter(stages.StageApplicationUnion).json_schema()[
        "discriminator"
    ]["mapping"]
    resolved_mapping = TypeAdapter(stages.StageResultUnion).json_schema()[
        "discriminator"
    ]["mapping"]
    assert "DiagnosticApplication" in spec_mapping["diagnostic"]
    assert "ComputationResult" in resolved_mapping["diagnostic"]


def test_diagnostic_spec_has_no_optimization_objective() -> None:
    """Keep diagnostics descriptive rather than optimizing."""
    assert "objective" not in stages.DiagnosticApplication.model_fields


def test_diagnostic_output_cannot_be_an_estimator() -> None:
    """Reject a terminal diagnostic output selected as the run estimator."""

    class DiagnosticOutputs(outputs.StageOutputs[OutputT], Generic[OutputT]):
        report: OutputT

    class DiagnosticConfig(config.DiagnosticConfig):
        pass

    @stages.diagnostic(config=DiagnosticConfig)
    def inspect_model(context: object) -> None:
        del context

    def load_bytes(path: Path) -> bytes:
        return path.read_bytes()

    diagnostic_stage = authoring.stage(
        inspect_model,
        config=DiagnosticConfig(),
        outputs=DiagnosticOutputs[outputs.OutputDraft](
            report=outputs.output(
                path="report.json", loader=load_bytes, data_role=DataRole.TEST
            )
        ),
    )

    with pytest.raises(ValueError, match=r"diagnostic.+terminal.+estimators"):
        authoring.variant(
            "invalid",
            stages={"diagnose": diagnostic_stage},
            estimator=diagnostic_stage.outputs["report"],
        )


def test_diagnostic_output_cannot_feed_a_later_stage() -> None:
    """Reject downstream computation from a terminal diagnostic output."""

    class DiagnosticOutputs(outputs.StageOutputs[OutputT], Generic[OutputT]):
        report: OutputT

    class BuildOutputs(outputs.StageOutputs[OutputT], Generic[OutputT]):
        result: OutputT

    class DiagnosticConfig(config.DiagnosticConfig):
        pass

    class BuildConfig(config.BuildConfig):
        pass

    @stages.diagnostic(config=DiagnosticConfig)
    def inspect_model(context: object) -> None:
        del context

    @stages.build(config=BuildConfig)
    def consume_report(context: object) -> None:
        del context

    def load_bytes(path: Path) -> bytes:
        return path.read_bytes()

    diagnostic_stage = authoring.stage(
        inspect_model,
        config=DiagnosticConfig(),
        inputs={
            "model": authoring.input(
                "model", path="model.json", data_role=DataRole.TRAIN
            )
        },
        outputs=DiagnosticOutputs[outputs.OutputDraft](
            report=outputs.output(
                path="report.json", loader=load_bytes, data_role=DataRole.TEST
            )
        ),
    )

    report = diagnostic_stage.outputs["report"]
    for selected in (
        {"report": report},
        (report,),
        (authoring.input("summary", source=report),),
    ):
        with pytest.raises(ValueError, match=r"diagnostic.+report.+terminal"):
            authoring.stage(
                consume_report,
                config=BuildConfig(),
                inputs=selected,
                outputs=BuildOutputs[outputs.OutputDraft](
                    result=outputs.output(
                        path="result.json", loader=load_bytes, data_role=DataRole.TEST
                    )
                ),
            )


def test_diagnostic_accepts_descriptive_metrics() -> None:
    """Permit measurements that describe a diagnostic result."""
    assert "diagnostic" in get_args(metrics.MetricKind)


def test_diagnostic_dispatch_is_not_an_eval_fallback() -> None:
    """Preserve diagnostic identity within the shared computation result."""
    schema = stages.ComputationResult.model_json_schema()
    assert "application" in schema["properties"]
    assert "spec" not in schema["properties"]
    assert "diagnostic" in schema["properties"]["kind"]["enum"]
    assert "eval" in schema["properties"]["kind"]["enum"]


def test_diagnostic_rejects_an_objective_field() -> None:
    """Reject persisted diagnostic documents that request optimization."""
    payload = {"kind": "diagnostic", "schema_version": 1, "objective": {}}
    with pytest.raises(ValidationError, match="objective"):
        stages.DiagnosticApplication.model_validate(payload)
