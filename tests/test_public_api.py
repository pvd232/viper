"""Check public operation resolution and installed type metadata."""

from importlib import resources
from pathlib import Path

import pytest
from pydantic import ValidationError

import viper
import viper.api as api
from viper import runtime
from viper.references import (
    GitFileRef,
    LocalStageResultSnapshotRef,
    ResolvedFileRef,
    RunFile,
    StoredFile,
)


def test_api_exports_and_registries_are_complete() -> None:
    """Resolve every exported name and every declared API operation."""
    for name in api.__all__:
        assert getattr(api, name) is not None
    assert tuple(api.REQUEST_REGISTRY) == api.OPERATIONS
    assert tuple(api.HANDLER_REGISTRY) == api.OPERATIONS
    assert {"APIModel", "EnvDoctorSuccess", "env_doctor"} <= set(api.__all__)


def test_installed_package_declares_inline_type_information() -> None:
    """Ship the PEP 561 marker beside VIPER's inline type annotations."""
    assert resources.files(viper).joinpath("py.typed").is_file()


def test_declared_operation_names_are_stable() -> None:
    """Each signature and result has an unambiguous schema name."""
    for operation in api.OPERATIONS:
        adapter = api.REQUEST_REGISTRY[operation]
        assert api.SCHEMA_REGISTRY[f"{operation}.request"] is adapter
        assert (
            api.get_schema(name=f"{operation}.request").json_schema
            == adapter.json_schema()
        )
        model = api.operation_success_model(operation)
        (name,) = [k for k, v in api.SCHEMA_REGISTRY.items() if v is model]
        assert name.isidentifier() and getattr(api, name) is model
    assert api.SCHEMA_REGISTRY["SearchRunsSuccess"] is api.SearchRunsSuccess
    assert api.SearchRunsSuccess.model_fields["result"].annotation != (
        api.SearchArtifactsSuccess.model_fields["result"].annotation
    )


def test_comparison_preserves_role_and_derives_equality() -> None:
    """Neither the operation nor the equality decision can be substituted."""
    pair = dict(left_run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV", right_run_id="1" * 26)
    same = api.CompareRunsSuccess.model_validate(
        dict(operation="compare_runs", result=dict(pair, changes=[]))
    ).result
    assert same.identical and "identical" not in same.model_dump()
    different = api.CompareRunsSuccess.model_validate(
        dict(
            operation="compare_runs",
            result=dict(pair, changes=[dict(path="model", kind="removed", left=1)]),
        )
    )
    assert not different.result.identical
    with pytest.raises(ValidationError):
        api.CompareRunsSuccess.model_validate(
            dict(
                operation="compare_runs", result=dict(pair, changes=[], identical=False)
            )
        )
    with pytest.raises(ValidationError):
        api.CompareRunsSuccess.model_validate(
            dict(result=dict(pair, changes=[]), operation="plan_diff")
        )


def test_state_and_readiness_have_one_source() -> None:
    """Reject independently supplied derived answers even when they agree."""
    journal = dict(
        path="journal", entry_count=0, event=None, recorded_at=None, details={}
    )
    initial = api.StatusSuccess.model_validate(
        dict(operation="status", result=dict(journal, state=None))
    ).result
    final = api.StatusSuccess.model_validate(
        dict(operation="status", result=dict(journal, state="terminal"))
    ).result
    assert initial.next_states == ("allocated",) and not initial.terminal
    assert final.terminal and final.next_states == ()
    for key in ("terminal", "next_states"):
        with pytest.raises(ValidationError):
            api.StatusSuccess.model_validate(
                dict(
                    operation="status",
                    result={**final.model_dump(), key: getattr(final, key)},
                )
            )
    ready = api.PreflightSuccess.model_validate(
        dict(operation="preflight", result=dict(run_id=None, checks=[]))
    ).result
    assert ready.ready and "ready" not in ready.model_dump()
    with pytest.raises(ValidationError):
        api.PreflightSuccess.model_validate(
            dict(operation="preflight", result={**ready.model_dump(), "ready": True})
        )


def test_environment_lock_evidence_remains_distinct() -> None:
    """Sharing a layout leaves requested and resolved locks discriminable."""
    for requested, resolved in (
        (runtime.LocalEnvSpec, runtime.ResolvedLocalEnv),
        (runtime.GCEEnvSpec, runtime.ResolvedGCEEnv),
    ):
        assert requested.model_fields["lockfile"].annotation is GitFileRef
        assert (
            resolved.model_fields["lockfile"].annotation is ResolvedFileRef[GitFileRef]
        )


def test_operation_boundary() -> None:
    """Expose only named data operands and preserve each validation obligation."""
    for name in (
        "PathRequest",
        "ExecutionRequest",
        "ComparisonSuccess",
        "VerificationRequest",
        "Search",
        "CatalogRefreshRequest",
        "_RunCompletion",
    ):
        assert not hasattr(api, name)
    for op in api.OPERATIONS:
        adapter = api.REQUEST_REGISTRY[op]
        fields = adapter.json_schema()["properties"]
        assert not {"fetcher", "left_fetcher", "right_fetcher"} & fields.keys()
        with pytest.raises(ValidationError):
            adapter.validate_python({"fetcher": "local"})
    with pytest.raises(ValidationError):
        api.REQUEST_REGISTRY["verify_run"].validate_python(
            {"path": "run.yaml", "trusted_source_repositories": []}
        )
    with pytest.raises(ValidationError):
        api.REQUEST_REGISTRY["verify_run"].validate_python(
            {
                "path": "run.yaml",
                "trusted_source_repositories": ["a"],
                "fetcher": "external",
            }
        )
    for op in ("run", "execute_stage", "retry", "execute_benchmark"):
        assert (
            api.REQUEST_REGISTRY[op].validate_python({"path": "a"})[
                "trusted_source_repositories"
            ]
            == frozenset()
        )


def test_derived_attempt_path(tmp_path: Path) -> None:
    """Retry cannot substitute the first attempt or supply a second path."""
    ref = RunFile.at(
        sha256="a" * 64,
        bytes=1,
        stored_at=StoredFile(
            snapshot=LocalStageResultSnapshotRef(workspace=tmp_path, commit="b" * 64),
            path="resolved.yaml",
        ),
    )
    fields = dict(
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
        resolved_run=Path("root/resolved.yaml"),
        journal=Path("log"),
        reference=ref,
    )
    result = api.RunSuccess.model_validate(dict(fields, operation="run", attempt_id=1))
    assert result.resolved_attempt == Path("root/attempts/1/resolved.yaml")
    with pytest.raises(ValidationError):
        api.RetrySuccess.model_validate(dict(fields, operation="retry", attempt_id=1))
    with pytest.raises(ValidationError):
        api.RunSuccess.model_validate(
            dict(fields, operation="run", attempt_id=1, resolved_attempt="other")
        )
