"""Check typed factor assignments and concrete stage configs."""

import json
import sys
from pathlib import Path
from typing import assert_type

import pytest
from pydantic import ValidationError

from examples.typed_factors import (
    CONFIG,
    DESIGN,
    DIRECT,
    JobConfig,
    Sampling,
    TeacherUpdates,
    write_settings,
)
from viper import _subprocess as subprocess
from viper.authoring import (
    ComputationDraft,
    Draft,
    Factor,
    _compile_variant,
    factor,
    stage,
)
from viper.outputs import output
from viper.roles import DataRole


def test_typed_constructor() -> None:
    """Make a loss setting a plain bool again at the training boundary."""
    assert_type(DIRECT, Factor[bool])
    assert_type(CONFIG, JobConfig[Draft])
    assert_type(CONFIG.teacher.use_direct_loss, bool | Factor[bool])
    plain = TeacherUpdates(use_direct_loss=False)
    assert_type(plain, TeacherUpdates)
    assert_type(plain.use_direct_loss, bool)
    assert type(plain) is TeacherUpdates
    assert not plain.use_direct_loss
    with pytest.raises(TypeError, match="resolve factors"):
        bool(CONFIG.teacher.use_direct_loss)
    resolved = JobConfig.resolve(CONFIG, {"direct": "on", "retrieval": "off"})
    assert_type(resolved, JobConfig)
    assert_type(resolved.teacher.use_direct_loss, bool)
    assert type(resolved) is JobConfig
    assert type(resolved.teacher) is TeacherUpdates
    assert resolved.teacher == TeacherUpdates(use_retrieval_loss=False)
    assert JobConfig.model_validate_json(resolved.model_dump_json()) == resolved
    assert "Factor" not in json.dumps(JobConfig.model_json_schema())


def test_one_phase_for_mixed_fields() -> None:
    """Infer one draft type and preserve each concrete field through nesting."""
    batches = factor("batch", levels={"small": 64, "large": 128})
    rates = factor("rate", levels={"low": 0.001, "high": 0.002})
    sampling: Factor[Sampling] = factor(
        "sampling", levels={"full": "all", "subset": "farthest"}
    )
    teacher = TeacherUpdates(
        use_direct_loss=DIRECT,
        batch_size=batches,
        learning_rate=rates,
        sampling=sampling,
    )
    assert_type(teacher, TeacherUpdates[Draft])
    assert_type(teacher.batch_size, int | Factor[int])
    assert_type(teacher.learning_rate, float | Factor[float])
    assert_type(teacher.sampling, Sampling | Factor[Sampling])
    draft = JobConfig(teacher=teacher)
    assert_type(draft, JobConfig[Draft])
    assert len(draft.factors()) == 4
    values = {"direct": "off", "batch": "small", "rate": "high", "sampling": "full"}
    ready = JobConfig.resolve(draft, values)
    assert_type(ready.teacher.use_direct_loss, bool)
    assert_type(ready.teacher.batch_size, int)
    assert_type(ready.teacher.learning_rate, float)
    assert_type(ready.teacher.sampling, Sampling)
    assert ready.teacher == TeacherUpdates(
        use_direct_loss=False, batch_size=64, learning_rate=0.002, sampling="all"
    )
    assert JobConfig.model_validate_json(ready.model_dump_json()) == ready


def test_reject_invalid_level_before_selection() -> None:
    """Check even unselected levels against the declared numeric constraints."""
    rates = factor("rate", levels={"low": 0.001, "invalid": -0.002})
    with pytest.raises(ValidationError, match="greater than 0"):
        TeacherUpdates(learning_rate=rates)
    with pytest.raises(ValidationError, match="literal_error"):
        TeacherUpdates[Draft].model_validate(
            {"sampling": factor("sampling", levels={"a": "all", "b": "invalid"})}
        )


def test_concrete_matrix() -> None:
    """Compile a separate identity per cell without including draft objects."""
    assert len(DESIGN.variants) == 4
    assert len(DESIGN.replicates) == 3
    digests = set()
    for name, arm in DESIGN.variants.items():
        spec = arm.stages["record"].spec
        assert isinstance(spec, ComputationDraft)
        assert type(spec.config) is JobConfig
        assert spec.config.teacher.use_direct_loss is (arm.levels["direct"] == "on")
        assert spec.config.teacher.use_retrieval_loss is (
            arm.levels["retrieval"] == "on"
        )
        frozen = _compile_variant(DESIGN.experiment_id, name, arm)
        digests.add(frozen.config_digests["record"])
    assert len(digests) == 4


def test_shared_factor() -> None:
    """Resolve every occurrence and reject conflicting definitions of one ID."""
    shared = TeacherUpdates(use_direct_loss=DIRECT, use_retrieval_loss=DIRECT)
    assert len(shared.factors()) == 1
    arm = TeacherUpdates.resolve(shared, {"direct": "off"})
    assert arm.use_direct_loss is arm.use_retrieval_loss is False
    reversed_factor = factor("direct", levels={"on": False, "off": True})
    conflict = TeacherUpdates(
        use_direct_loss=DIRECT, use_retrieval_loss=reversed_factor
    )
    with pytest.raises(ValueError, match="conflicting definitions"):
        conflict.factors()
    with pytest.raises(ValueError, match="conflicting definitions"):
        TeacherUpdates.resolve(conflict, {"direct": "off"})


def test_unresolved_or_invalid_values_fail() -> None:
    """Require a complete assignment and keep drafts out of executable stages."""
    with pytest.raises(ValueError, match="missing factor"):
        JobConfig.resolve(CONFIG, {"direct": "on"})
    with pytest.raises(ValueError, match="unknown level"):
        JobConfig.resolve(CONFIG, {"direct": "on", "retrieval": "unknown"})
    with pytest.raises(ValidationError, match="stage config"):
        stage(
            write_settings,
            config=CONFIG,
            outputs={
                "settings": output(relative_path="cfg.json", data_role=DataRole.TRAIN)
            },
        )
    width = factor("width", levels={"small": 1, "large": 2})
    with pytest.raises(ValidationError):
        TeacherUpdates.model_validate({"use_direct_loss": width})


def test_pyrefly_rejects_invalid_calls(tmp_path: Path) -> None:
    """Keep the failing expressions outside the project's passing source tree."""
    source = tmp_path / "invalid.py"
    valid = """from examples.typed_factors import CONFIG, DIRECT, JobConfig
from examples.typed_factors import TeacherUpdates
from viper.authoring import factor

def train(config: JobConfig) -> bool:
    return config.teacher.use_direct_loss

WIDTH = factor("width", levels={"small": 64, "large": 256})
RATES = factor("rate", levels={"low": 0.01, "high": 0.1})
INVALID = factor("sampling", levels={"ok": "all", "bad": "random"})
"""
    bad_type = "bad-argument-type"
    cases = {
        "TeacherUpdates(use_direct_loss=WIDTH)": bad_type,
        "TeacherUpdates(sampling=INVALID)": bad_type,
        "TeacherUpdates(batch_size=RATES)": bad_type,
        "TeacherUpdates(learning_rate=DIRECT)": bad_type,
        "train(JobConfig(teacher=TeacherUpdates(batch_size=WIDTH)))": bad_type,
        "TeacherUpdates(use_dirct_loss=DIRECT)": "unexpected-keyword",
        "train(CONFIG)": bad_type,
        "train(JobConfig(teacher=TeacherUpdates(use_direct_loss=DIRECT)))": bad_type,
        "TeacherUpdates(use_direct_loss=1)": bad_type,
    }
    source.write_text(valid + "\n".join(cases) + "\n", encoding="utf-8")
    result = subprocess.run(
        [
            "pyrefly",
            "check",
            "--config",
            "pyproject.toml",
            "--python-interpreter-path",
            sys.executable,
            "--output-format",
            "json",
            str(source),
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1 and result.stdout, result.stderr
    errors = json.loads(result.stdout)["errors"]
    lines = source.read_text(encoding="utf-8").splitlines()
    assert len(errors) == len(cases)
    assert {lines[e["line"] - 1]: e["name"] for e in errors} == cases
