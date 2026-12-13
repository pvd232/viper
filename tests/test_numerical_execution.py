"""Validate mandatory numerical enforcement in fresh scientific workers."""

from __future__ import annotations

from pathlib import Path
from textwrap import indent

import pytest

from tests.fixtures import python_environment
from tests.git_repository import REPOSITORY, run_git
from viper._modules import load_module
from viper._torch_settings import observe_settings
from viper.authoring import freeze_run_plan, plan, stage
from viper.execution._attempt import execute_attempt
from viper.execution.errors import RunError
from viper.outputs import output
from viper.references import GitFileRef, GitSource
from viper.roles import DataRole
from viper.runtime import (
    LocalEnvSpec,
    NumPyReproducibilitySpec,
    resolve_execution_policy,
)


@pytest.mark.parametrize(
    ("framework", "module_work", "body", "failure"),
    (
        pytest.param(
            "numpy",
            "",
            "value = float(np.arange(4).sum())",
            None,
            id="mere-torch-import",
        ),
        pytest.param(
            "numpy",
            "",
            "value = torch.ones(4).sum().item()",
            "execution.framework: torch numerical work",
            id="undeclared-torch-in-function",
        ),
        pytest.param(
            "numpy",
            "imported = torch.ones(4)\n",
            "value = 6.0",
            "execution.framework: torch numerical work",
            id="undeclared-torch-during-import",
        ),
        pytest.param(
            "numpy",
            "",
            "def deferred():\n"
            "    value = torch.ones(4).sum().item()\n"
            "    context.outputs['result'].write_text(repr(value))\n"
            "atexit.register(deferred)\n"
            "value = 6.0",
            "execution.runtime:",
            id="deferred-scientific-exit-work",
        ),
        pytest.param(
            "torch",
            "",
            "original = torch.get_default_dtype()\n"
            "try:\n"
            "    try:\n"
            "        torch.set_default_dtype(torch.float64)\n"
            "        torch.ones(4)\n"
            "    except RuntimeError:\n"
            "        pass\n"
            "finally:\n"
            "    torch.set_default_dtype(original)\n"
            "value = 6.0",
            "execution.runtime: controls changed",
            id="caught-change-and-restore",
        ),
        pytest.param(
            "torch",
            "",
            "first = torch.rand(4)\n"
            "second = torch.rand(4)\n"
            "assert not torch.equal(first, second)\n"
            "value = (first @ second).item()",
            None,
            id="ordinary-seeded-torch",
        ),
        pytest.param(
            "modern",
            "",
            "value = (torch.eye(4) @ torch.ones(4)).sum().item()",
            None,
            id="declared-modern-precision",
        ),
    ),
)
def test_fresh_worker_requires_controls_for_actual_work(
    tmp_path: Path,
    framework: str,
    module_work: str,
    body: str,
    failure: str | None,
) -> None:
    """Accept imports and declared work while rejecting concealed worker changes."""
    if framework == "modern":
        if observe_settings("cpu")["fp32_precision"] == "unavailable":
            pytest.skip("modern fp32_precision API required")
    root = tmp_path / "workspace"
    root.mkdir()
    run_git(root, "init", "--quiet")
    run_git(root, "config", "user.email", "viper@example.com")
    run_git(root, "config", "user.name", "VIPER Test")
    run_git(root, "remote", "add", "origin", REPOSITORY)
    (root / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    (root / "environment.yml").write_text("name: numerical-worker-test\n")
    (root / "producer.py").write_text(
        "import atexit\n"
        "import numpy as np\n"
        "import torch\n"
        "from viper.config import BuildConfig\n"
        "from viper.stages import build\n"
        f"{module_work}"
        "@build(config=BuildConfig)\n"
        "def produce(context):\n"
        f"{indent(body, '    ')}\n"
        "    context.outputs['result'].write_text(repr(value))\n"
        "def load(path):\n"
        "    return path.read_text()\n",
        encoding="utf-8",
    )
    run_git(root, "add", ".")
    run_git(root, "commit", "--quiet", "-m", "numerical worker source")
    commit = run_git(root, "rev-parse", "HEAD")
    source = GitSource(repository=REPOSITORY, commit=commit)
    environment = LocalEnvSpec(
        lockfile=GitFileRef(
            repository=REPOSITORY, commit=commit, path="environment.yml"
        ),
        python_env=python_environment(),
    )
    _, torch_settings = resolve_execution_policy()
    if framework == "modern":
        torch_settings = torch_settings.model_copy(
            update={
                "precision": torch_settings.precision.model_copy(
                    update={
                        "overrides": {
                            "cuda_matmul_fp32_precision": "tf32",
                            "cudnn_conv_fp32_precision": "ieee",
                            "default_dtype": "float64",
                        }
                    }
                )
            }
        )
    settings = NumPyReproducibilitySpec() if framework == "numpy" else torch_settings
    with load_module(root / "producer.py", root=root) as (module, _):
        frozen = freeze_run_plan(
            plan(
                stage=stage(
                    module.produce,
                    outputs={
                        "result": output(
                            path="result.txt",
                            loader=module.load,
                            data_role=DataRole.TRAIN,
                        )
                    },
                ),
                output="result",
                source=source,
                env=environment,
                reproducibility=settings,
            ),
            root=root,
        )
    if failure is None:
        completed = execute_attempt(root, frozen.files[-1], plan=frozen.reference)
        assert completed.latest_attempt.status == "succeeded"
        assert len(completed.latest_attempt.resolved_stages) == 1
    else:
        with pytest.raises(RunError) as rejected:
            execute_attempt(root, frozen.files[-1], plan=frozen.reference)
        result = rejected.value.result
        assert result is not None
        assert result.latest_attempt.failure is not None
        assert failure in result.latest_attempt.failure.message
        assert result.latest_attempt.resolved_stages == ()
