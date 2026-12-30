"""Tests for complete local-plan preflight and same-run input paths."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import Field

import viper.preflight as preflight
from tests.test_authoring import _compiled_plan
from viper import config
from viper.authoring import freeze_run_plan
from viper.preflight import preflight_plan


def test_preflight_keeps_host_checks_after_plan_admission_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report a source admission cause and independently check the selected host."""
    monkeypatch.setattr(
        preflight,
        "observe_gce_execution",
        lambda compute, reproducibility: SimpleNamespace(host=None),
    )
    _, draft = _compiled_plan(tmp_path)
    frozen = freeze_run_plan(draft, root=tmp_path)
    observed = frozen.run.env.python_env.model_copy(update={"python_version": "0.0.1"})
    monkeypatch.setattr(preflight, "observe_python_env", lambda: observed)

    def unreadable_source(root: Path) -> None:
        """Represent a checkout whose repository identity cannot be read."""
        raise ValueError("checkout origin is unavailable")

    monkeypatch.setattr(preflight, "read_source", unreadable_source)
    report = preflight_plan(
        tmp_path / frozen.reference.stored_at.path, root=tmp_path, plan=frozen.reference
    )

    failures = {
        check.code: check.message
        for check in report.checks
        if check.status == "failure"
    }
    assert failures == {
        "plan.git_identity": "checkout origin is unavailable",
        "env.python": "installed Python env differs from the frozen plan",
        "env.gce": "active GCE host differs from the frozen env",
    }
    assert not report.ready
    assert all(check.code != "stage.callable" for check in report.checks)


@pytest.mark.parametrize("valid", (True, False))
def test_preflight_reports_in_process_config_validation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    valid: bool,
) -> None:
    """Validate admitted frozen values and report constraints without a config child."""
    monkeypatch.setattr(
        preflight,
        "observe_gce_execution",
        lambda compute, reproducibility: SimpleNamespace(host=None),
    )
    _, draft = _compiled_plan(tmp_path)
    frozen = freeze_run_plan(draft, root=tmp_path)
    instantiate = preflight.instantiate_config
    calls = []
    caller = Path.cwd()

    class Constrained(config.TrainConfig):
        """Supply a genuine Pydantic constraint failure for the reporting boundary."""

        count: int = Field(gt=0)

    def validate(
        path: Path, reference: Any, values: Any, base: Any, **kwargs: Any
    ) -> Any:
        """Observe workspace imports and leave valid instantiation to its owner."""
        assert kwargs["import_root"] == tmp_path
        assert Path.cwd() == caller
        calls.append(values)
        if not valid:
            invalid: dict[str, object] = {"count": 0}
            Constrained.model_validate(invalid)
        return instantiate(path, reference, values, base, **kwargs)

    monkeypatch.setattr(preflight, "instantiate_config", validate)
    report = preflight_plan(
        tmp_path / frozen.reference.stored_at.path, root=tmp_path, plan=frozen.reference
    )
    check = next(
        item for item in report.checks if item.code == "config_type.validation"
    )

    assert len(calls) == 1
    assert check.status == ("pass" if valid else "failure")
    assert Path.cwd() == caller
    assert not (tmp_path / ".viper/config-validation").exists()
