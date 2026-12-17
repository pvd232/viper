"""Check public operation resolution and installed type metadata."""

from importlib import resources

import pytest
from pydantic import ValidationError

import viper
import viper.api as api
from viper import runtime
from viper.references import GitFileRef, ResolvedGitFileRef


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
    """Every specialized model has one public identifier."""
    for operation in api.OPERATIONS:
        for model in (
            api.REQUEST_REGISTRY[operation],
            api.operation_success_model(operation),
        ):
            (name,) = [k for k, v in api.SCHEMA_REGISTRY.items() if v is model]
            assert name.isidentifier() and getattr(api, name) is model
    assert api.SCHEMA_REGISTRY["SearchRunsSuccess"] is api.SearchRunsSuccess
    assert api.SearchRunsSuccess.model_fields["result"].annotation != (
        api.SearchArtifactsSuccess.model_fields["result"].annotation
    )


def test_comparison_preserves_role_and_derives_equality() -> None:
    """Neither the operation nor the equality decision can be substituted."""
    pair = dict(operation="compare_runs", left_run_id="0" * 26, right_run_id="1" * 26)
    same = api.CompareRunsSuccess.model_validate(dict(pair, changes=[]))
    assert same.identical and "identical" not in same.model_dump()
    different = api.CompareRunsSuccess.model_validate(
        dict(pair, changes=[dict(path="model", kind="removed", left=1)])
    )
    assert not different.identical
    with pytest.raises(ValidationError):
        api.CompareRunsSuccess.model_validate(dict(pair, changes=[], identical=False))
    with pytest.raises(ValidationError):
        api.CompareRunsSuccess.model_validate(
            dict(pair, changes=[], operation="diff_plans")
        )


def test_state_and_readiness_have_one_source() -> None:
    """Reject independently supplied derived answers even when they agree."""
    journal = dict(
        path="journal", entry_count=0, event=None, recorded_at=None, details={}
    )
    initial = api.StatusSuccess.model_validate(dict(journal, state=None))
    final = api.StatusSuccess.model_validate(dict(journal, state="terminal"))
    assert initial.next_states == ("allocated",) and not initial.terminal
    assert final.terminal and final.next_states == ()
    for key in ("terminal", "next_states"):
        with pytest.raises(ValidationError):
            api.StatusSuccess.model_validate(
                {**final.model_dump(), key: getattr(final, key)}
            )
    ready = api.PreflightSuccess.model_validate(dict(run_id=None, checks=[]))
    assert ready.ready and "ready" not in ready.model_dump()
    with pytest.raises(ValidationError):
        api.PreflightSuccess.model_validate({**ready.model_dump(), "ready": True})


def test_environment_lock_evidence_remains_distinct() -> None:
    """Sharing a layout leaves requested and resolved locks discriminable."""
    for requested, resolved in (
        (runtime.LocalEnvSpec, runtime.ResolvedLocalEnv),
        (runtime.GCEEnvSpec, runtime.ResolvedGCEEnv),
    ):
        assert requested.model_fields["lockfile"].annotation is GitFileRef
        assert resolved.model_fields["lockfile"].annotation is ResolvedGitFileRef
