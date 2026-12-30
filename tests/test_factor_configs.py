"""Verify the authoring and execution boundaries of the typed matrix example."""

import json
import sys
from pathlib import Path
from typing import assert_type

import pytest
from pydantic import ValidationError

from examples.typed_factors import BATCH, DESIGN, DIRECT, TEMPLATE, Job, Teacher, record
from viper import _subprocess as subprocess
from viper.authoring import ComputationDraft, Draft, Factor, _compile_variant, stage
from viper.outputs import output
from viper.roles import DataRole


def test_matrix_compiles_only_resolved_configs() -> None:
    """Check every matrix cell and the distinct configuration identities."""
    assert_type(TEMPLATE, Job[Draft])
    assert_type(TEMPLATE.teacher.use_direct_loss, bool | Factor[bool])
    assert TEMPLATE.factors() == (BATCH.declaration(), DIRECT.declaration())
    ready = Job.resolve(TEMPLATE, {"batch": "small", "direct": "off"})
    assert_type(ready, Job)
    assert_type(ready.teacher.batch_size, int)
    assert_type(ready.teacher.use_direct_loss, bool)
    assert ready.teacher == Teacher(batch_size=64, use_direct_loss=False)
    assert "Factor" not in json.dumps(Job.model_json_schema())
    digests = set()
    for name, arm in DESIGN.variants.items():
        spec = arm.stages["record"].spec
        assert isinstance(spec, ComputationDraft)
        assert type(spec.config) is Job
        assert spec.config.teacher.batch_size == BATCH.select(arm.levels)
        assert spec.config.teacher.use_direct_loss is DIRECT.select(arm.levels)
        compiled = _compile_variant(DESIGN.experiment_id, name, arm)
        digests.add(compiled.config_digests["record"])
    assert len(digests) == len(DESIGN.variants) == 4


def test_stage_rejects_draft_at_runtime() -> None:
    """Reject a symbolic config even when the caller skips static checks."""
    with pytest.raises(ValidationError, match="stage config"):
        stage(
            record,
            config=TEMPLATE,
            outputs={
                "settings": output(
                    relative_path="settings.json", data_role=DataRole.TRAIN
                )
            },
        )


def test_pyrefly_separates_draft_and_executable_configs(tmp_path: Path) -> None:
    """Verify each invalid expression without adding errors to the source tree."""
    source = tmp_path / "invalid.py"
    valid = """from examples.typed_factors import BATCH, DIRECT, TEMPLATE, Job, Teacher

def train(job: Job) -> bool:
    return job.teacher.use_direct_loss

train(Job.resolve(TEMPLATE, {"batch": "large", "direct": "on"}))
"""
    bad = "bad-argument-type"
    cases = {
        "Teacher(batch_size=DIRECT)": bad,
        "Teacher(use_direct_loss=BATCH)": bad,
        "Teacher(use_direct_loss=1)": bad,
        "Teacher(use_dirct_loss=DIRECT)": "unexpected-keyword",
        "train(TEMPLATE)": bad,
        "train(Job(teacher=Teacher(batch_size=BATCH)))": bad,
        "train(Job(teacher=Teacher(use_direct_loss=DIRECT)))": bad,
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
