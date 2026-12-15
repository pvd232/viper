"""Execute the shorter documentation examples in complete isolated workflows."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
from pathlib import Path
from textwrap import dedent, indent
from typing import Any

import pytest

from tests._documentation import ROOT, code_blocks, python_blocks
from viper import _subprocess as subprocess
from viper._workers.objects import LiveOutputObjects
from viper.config import BuildConfig
from viper.stages import StageContext

pytest_plugins = ("tests.test_http_retrieval",)


def run_documented_script(
    tmp_path: Path,
    name: str,
    declarations: str,
    actions: str,
    *,
    files: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Commit the displayed callables and execute them from a genuine workspace."""
    root = tmp_path / name
    shutil.copytree(
        ROOT / "examples",
        root / "examples",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    for filename in ("pyproject.toml", "uv.lock"):
        shutil.copy(ROOT / filename, root / filename)
    (root / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    for filename, content in (files or {}).items():
        path = root / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    script = root / "examples" / f"documented_{name}.py"
    script.write_text(
        declarations
        + '\n\nif __name__ == "__main__":\n'
        + indent(actions, "    ")
        + "\n"
    )
    for arguments in (
        ("init", "--quiet"),
        ("config", "user.name", "VIPER Documentation"),
        ("config", "user.email", "viper@example.com"),
        ("remote", "add", "origin", "https://github.com/example/workspace"),
        ("add", "."),
        ("commit", "--quiet", "-m", "Documented workflow"),
    ):
        subprocess.run(
            ("git", *arguments), cwd=root, check=True, capture_output=True, text=True
        )
    completed = subprocess.run(
        (sys.executable, "-m", f"examples.documented_{name}"),
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
        timeout=900,
    )
    (root / "stdout.log").write_text(completed.stdout)
    (root / "stderr.log").write_text(completed.stderr)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return completed


@pytest.mark.documentation(("docs/how-to/stages.md", "python", (0,)))
def test_documented_stage_context_reads_the_declared_file(tmp_path: Path) -> None:
    """Read exact input bytes through the displayed managed-file context."""
    source = tmp_path / "dataset.csv"
    source.write_bytes(b"x,y\n1,2\n")
    context = StageContext(
        config=BuildConfig(),
        inputs=LiveOutputObjects({"dataset": source}),
        outputs={},
        metrics={},
        numpy_generators={},
    )
    namespace: dict[str, Any] = {"context": context}
    program = python_blocks((ROOT / "docs/how-to/stages.md").read_text())[0]
    exec(compile(program, "documented_input_file", "exec"), namespace)
    assert namespace["dataset"] == source.read_bytes()
    assert namespace["stream"].closed


@pytest.mark.documentation(("docs/how-to/inputs.md", "python", (0, 1, 2, 3)))
def test_documented_inputs_train_from_local_and_verified_http_bytes(
    tmp_path: Path,
    local_http_server: tuple[str, int, list[tuple[str, str | None]]],
) -> None:
    """Execute both input declarations through real stage workers and HTTP retrieval."""
    host, port, received = local_http_server
    blocks = python_blocks((ROOT / "docs/how-to/inputs.md").read_text())
    remote = blocks[2]
    start = remote.index("            url=(")
    end = remote.index("            version=", start)
    remote = (
        remote[:start]
        + f'            url=HttpUrl("http://{host}:{port}/tiny.csv"),\n'
        + remote[end:]
    )
    declarations = "\n\n".join(
        (
            "import json\nfrom examples.cpu_quickstart import fit, "
            "load_json, load_state, mse",
            "from viper import execution\nfrom viper.artifacts import artifact",
            "from viper.authoring import experiment, plan, replicate, variant",
            blocks[0],
            blocks[1],
            "local_training = training",
            remote,
            blocks[3],
        )
    )
    actions = dedent(r"""
        weights = []
        for name, stages, selected in (
            ("documented_local", (local_training,), local_training),
            ("documented_http", (fetch_data, training), training),
        ):
            study = experiment(
                experiment_id=name,
                variants=(
                    variant(
                        "baseline",
                        stages=stages,
                        estimator=selected.outputs["model"],
                    ),
                ),
                replicates=(replicate(seed=7),),
            )
            result = execution.run(plan(experiment=study))
            assert result.status == "succeeded"
            with artifact(result.reference).open() as stream:
                weights.append(json.load(stream)["weight"])
        assert all(abs(weight - 2) < 1e-5 for weight in weights)
        assert weights[0] == weights[1]
        with artifact(
            result.reference, "download", "dataset"
        ).open() as stream:
            assert stream.read() == b"x,y\n1,2\n2,4\n3,6\n"
        print("Documented local and HTTP inputs produced the same model.")
    """).strip()
    completed = run_documented_script(tmp_path, "inputs", declarations, actions)
    assert "produced the same model" in completed.stdout
    assert ("/tiny.csv", None) in received


@pytest.mark.documentation(
    ("docs/how-to/inputs.md", "python", (4,)),
    ("docs/how-to/execution.md", "python", (0, 3, 4, 5)),
    ("docs/how-to/metrics-and-benchmarks.md", "python", (3, 4, 5)),
    ("docs/how-to/retry-restore-compare.md", "python", (0, 4, 6)),
    ("docs/how-to/catalog-knowledge-mcp.md", "python", (0, 2, 4)),
)
def test_documented_execution_benchmark_recovery_and_catalog(tmp_path: Path) -> None:
    """Use actual saved runs as the context for the linked execution examples."""
    inputs = python_blocks((ROOT / "docs/how-to/inputs.md").read_text())
    execution = python_blocks((ROOT / "docs/how-to/execution.md").read_text())
    metrics = python_blocks(
        (ROOT / "docs/how-to/metrics-and-benchmarks.md").read_text()
    )
    recovery = python_blocks(
        (ROOT / "docs/how-to/retry-restore-compare.md").read_text()
    )
    catalog = python_blocks((ROOT / "docs/how-to/catalog-knowledge-mcp.md").read_text())
    declarations = dedent(r"""
        import json
        from unittest.mock import patch

        from examples.cpu_quickstart import (
            fit,
            mse,
            study as quickstart,
            training,
        )
        from examples.evaluation import data_study, evaluation_stage, rmse
        from viper import execution
        from viper.artifacts import artifact
        from viper.authoring import (
            experiment,
            input,
            plan,
            replicate,
            stage,
            variant,
        )
        from viper.config import TrainConfig
        from viper.execution.errors import RunError
        from viper.metrics import min
        from viper.repository import resolve_root
        from viper.roles import DataRole
        from viper.stages import StageContext
    """).strip()
    actions = "\n\n".join(
        (
            "root = resolve_root()\ndata_run = "
            "execution.run(plan(experiment=data_study))",
            inputs[4],
            dedent(r"""
                training = stage(
                    fit,
                    stage_id="train",
                    file_access="declared",
                    inputs={
                        "dataset": run_artifact(data_run.path, "prepare", "dataset")
                    },
                    outputs=training.spec.outputs,
                    metrics=(mse,),
                    objective=min(mse),
                )
                evaluation = evaluation_stage(training, test_data, test_split)
                study = experiment(
                    experiment_id="documented_evaluation",
                    variants=(
                        variant(
                            "baseline",
                            stages=(training, evaluation),
                            estimator=training.outputs["model"],
                        ),
                    ),
                    replicates=(replicate(seed=7),),
                )
            """).strip(),
            metrics[3],
            "draft = plan(experiment=study, benchmark=criteria)",
            execution[0],
            'assert resolved_run.status == "succeeded"',
            execution[3],
            "assert resolved_run.record.successful_attempt_id == 1\n"
            "assert resolved_run.journal_path.is_file()",
            metrics[4],
            'assert confirmation.status == "passed"',
            execution[5],
            'assert confirmation.status == "passed"',
            metrics[5],
            'assert len(page.items) == 1\nassert page.items[0].status == "passed"',
            recovery[4],
            "assert tuple(item.output_name for item in "
            'checkpoint_inputs) == ("model", "resume_state")',
            dedent(r"""
                context = StageContext(
                    config=TrainConfig(),
                    inputs={
                        "resume_state": artifact(
                            resolved_run.reference, "train", "resume_state"
                        )
                    },
                    outputs={},
                    metrics={},
                    numpy_generators={},
                )
            """).strip(),
            recovery[6],
            'assert stream.closed\nassert "loss" in resume_state.optimizer_state',
            "drafts = tuple(plan(experiment=quickstart) for _ in range(2))",
            execution[4],
            "assert len(batch.runs) == 2\nassert all(entry.result is"
            " not None for entry in batch.runs)",
            dedent(r"""
                runs = (resolved_run, *(entry.result for entry in batch.runs))
                left = runs[0]
                with artifact(left.reference).open() as stream:
                    weight = json.load(stream)["weight"]
                scope = {
                    "root": root,
                    "runs": runs,
                    "left": left,
                    "weight": weight,
                    "trusted": frozenset({str(draft.source.repository)}),
                }
            """).strip(),
            f"exec({catalog[0]!r}, scope)",
            "assert scope['refresh'].result.accepted == 3",
            f"exec({catalog[2]!r}, scope)",
            "assert scope['query'].cursor is not None",
            "assert scope['page'].next_cursor is None",
            f"exec({catalog[4]!r}, scope)",
            "assert len(scope['observations'].items) == 1",
            dedent(r"""
                failed_training = stage(
                    fit,
                    stage_id="train",
                    inputs=(
                        input(
                            "dataset",
                            path="examples/data/tiny.csv",
                            data_role=DataRole.TRAIN,
                        ),
                    ),
                    outputs=training.spec.outputs,
                    metrics=(mse,),
                    objective=min(mse),
                    reuse="never",
                )
                retry_study = experiment(
                    experiment_id="cpu_quickstart",
                    variants=(
                        variant(
                            "baseline",
                            stages=(failed_training,),
                            estimator=failed_training.outputs["model"],
                        ),
                    ),
                    replicates=(replicate(seed=7),),
                )
                failed_draft = plan(experiment=retry_study)
                try:
                    execution.run(failed_draft, timeout_seconds=0.001)
                except RunError:
                    pass
                else:
                    raise AssertionError(
                        "Expected the deliberately expired worker deadline"
                    )
            """).strip(),
            f"retry_program = {recovery[0]!r}",
            "retry_program = retry_program.replace('<YOUR_RUN_ID>', "
            "failed_draft.run_id)",
            "retry_scope = {}\nexec(retry_program, retry_scope)",
            "assert retry_scope['retried'].status == 'succeeded'\n"
            "assert "
            "retry_scope['retried'].record.successful_attempt_id =="
            " 2",
            'print("Documented execution, benchmark, recovery, and catalog passed.")',
        )
    )
    completed = run_documented_script(tmp_path, "execution", declarations, actions)
    assert "recovery, and catalog passed" in completed.stdout


@pytest.mark.documentation(
    ("docs/how-to/execution.md", "python", (1, 2)),
    ("docs/how-to/execution.md", "bash", (0,)),
    ("docs/how-to/execution.md", "json", (0,)),
)
def test_documented_independent_stage_python_cli_and_mcp(tmp_path: Path) -> None:
    """Freeze each displayed input form against a genuine completed producer."""
    markdown = (ROOT / "docs/how-to/execution.md").read_text()
    blocks = python_blocks(markdown)
    commands = tuple(
        shlex.split(line)
        for line in code_blocks(markdown, "bash")[0].splitlines()
        if line.strip()
    )
    request = json.loads(code_blocks(markdown, "json")[0])
    declarations = dedent(r"""
        import json
        import sys
        from pathlib import Path

        from examples.workflow_functions import load_text
        from viper import _subprocess as subprocess, execution
        from viper.artifacts import artifact
        from viper.authoring import (
            experiment,
            freeze_run_plan,
            input,
            plan,
            replicate,
            stage,
            variant,
        )
        from viper.config import BuildConfig, EmbedConfig
        from viper.mcp import call_tool
        from viper.outputs import output
        from viper.repository import resolve_root
        from viper.roles import DataRole
        from viper.stages import StageContext, build, embed


        @build(config=BuildConfig)
        def prepare_features(context: StageContext[BuildConfig]) -> None:
            context.outputs["features"].write_text(
                load_text(context.inputs["source"])
            )


        @embed(config=EmbedConfig)
        def embed_features(context: StageContext[EmbedConfig]) -> None:
            values = [
                float(row.split(",")[0])
                for row in load_text(
                    context.inputs["features"]
                ).splitlines()[1:]
            ]
            context.outputs["embedding"].write_text(
                json.dumps([[x, x * x] for x in values])
            )


        producer = stage(
            prepare_features,
            stage_id="prepare",
            inputs=(
                input(
                    "source",
                    path="examples/data/tiny.csv",
                    data_role=DataRole.TRAIN,
                ),
            ),
            outputs={
                "features": output(
                    relative_path="features.csv",
                    loader=load_text,
                    data_role=DataRole.TRAIN,
                )
            },
        )
        consumer = stage(
            embed_features,
            stage_id="embed",
            inputs=(producer.outputs["features"],),
            outputs={
                "embedding": output(
                    relative_path="embedding.json",
                    loader=load_text,
                    data_role=DataRole.TRAIN,
                )
            },
        )
        study = experiment(
            experiment_id="documented_independent",
            variants=(
                variant(
                    "baseline",
                    stages=(producer, consumer),
                    estimator=consumer.outputs["embedding"],
                ),
            ),
            replicates=(replicate(seed=7),),
        )
    """).strip()
    actions = "\n\n".join(
        (
            dedent(r"""
                root = resolve_root()
                parent = freeze_run_plan(plan(experiment=study))
                stage_spec_path = root / parent.run.stages[0].spec
                embed_spec_path = root / parent.run.stages[1].spec
                parent_path = root / parent.reference.stored_at.path
                original_parent = parent_path.read_bytes()
            """).strip(),
            blocks[1],
            'assert result.status == "succeeded"\nprepared = result',
            blocks[2],
            "expected = [[1.0, 1.0], [2.0, 4.0], [3.0, 9.0]]\nassert"
            " json.loads(artifact(result.reference).read_text()) =="
            " expected",
            f"commands = {commands!r}",
            dedent(r"""
                replacements = {
                    "EMBED_SPEC": str(embed_spec_path),
                    "PREPARED_RESULT": str(prepared.path),
                }
                freeze_args = [
                    replacements.get(value, value) for value in commands[0]
                ]
                assert freeze_args[0] == "viper"
                frozen_cli = subprocess.run(
                    (sys.executable, "-m", "viper.cli", *freeze_args[1:]),
                    check=True,
                    capture_output=True,
                    text=True,
                )
                response = json.loads(frozen_cli.stdout)
                replacements["FROZEN_STAGE_SPEC"] = response["stage_spec"]
                run_args = [replacements.get(value, value) for value in commands[1]]
                assert run_args[0] == "viper"
                subprocess.run(
                    (sys.executable, "-m", "viper.cli", *run_args[1:]), check=True
                )
                cli_result = Path(response["run_spec"]).with_name("resolved.yaml")
                assert json.loads(artifact(cli_result).read_text()) == expected
            """).strip(),
            f"request = {request!r}",
            "request['stage_spec'] = str(embed_spec_path)",
            "request['inputs'][0]['run_path'] = str(prepared.path)",
            dedent(r"""
                frozen_mcp = call_tool(
                    root, "execute", "freeze_stage_plan", request
                )
                assert not frozen_mcp.is_error, frozen_mcp.structured_content
                saved = frozen_mcp.structured_content
                assert saved is not None
                mcp_result = execution.stage(Path(saved["stage_spec"]))
                assert (
                    json.loads(artifact(mcp_result.reference).read_text())
                    == expected
                )
                assert parent_path.read_bytes() == original_parent
                print(
                    "Documented independent stages passed through Python, CLI, and MCP."
                )
            """).strip(),
        )
    )
    completed = run_documented_script(tmp_path, "independent", declarations, actions)
    assert "Python, CLI, and MCP" in completed.stdout


@pytest.mark.documentation(
    ("docs/how-to/journals.md", "python", (0, 1)),
    ("docs/how-to/journals.md", "bash", (2,)),
    ("docs/how-to/journals.md", "json", (0,)),
)
def test_documented_journal_publication_and_similarity(tmp_path: Path) -> None:
    """Publish the supplied scientific journal and query its actual learned vectors."""
    markdown = (ROOT / "docs/how-to/journals.md").read_text()
    blocks = python_blocks(markdown)
    command = shlex.split(code_blocks(markdown, "bash")[2].replace("\\\n", " "))
    request = json.loads(code_blocks(markdown, "json")[0])
    declarations = dedent(r"""
        import json
        import sys
        from examples.cpu_quickstart import study
        from viper import _subprocess as subprocess, execution
        from viper.authoring import plan
        from viper.mcp import call_tool
    """).strip()
    actions = "\n\n".join(
        (
            "resolved = execution.run(plan(experiment=study))",
            blocks[0],
            "assert result.result.source is not None\nassert "
            "result.result.assertions\nassert result.result.vectors",
            blocks[1],
            "assert matches.items\nassert "
            "all(match.source.record.value.source is not None for "
            "match in matches.items)",
            f"command = {command!r}",
            "arguments = [value.replace('<YOUR_RUN_ID>', resolved.run_id) "
            "for value in command]",
            dedent(r"""
                assert arguments[0] == "viper"
                completed = subprocess.run(
                    (sys.executable, "-m", "viper.cli", *arguments[1:]),
                    check=True,
                    capture_output=True,
                    text=True,
                )
                cli_result = json.loads(completed.stdout)
                assert cli_result["result"][
                    "source"
                ] == result.result.source.model_dump(mode="json")
            """).strip(),
            f"request = {request!r}",
            dedent(r"""
                request["resolved_run"] = str(resolved.path)
                response = call_tool(
                    root, "execute", "publish_run_journal", request
                )
                assert not response.is_error, response.structured_content
                assert (
                    response.structured_content["result"]["source"]
                    == cli_result["result"]["source"]
                )
                print(
                    "Documented journal source, publication, and similarity passed."
                )
            """).strip(),
        )
    )
    completed = run_documented_script(
        tmp_path,
        "journals",
        declarations,
        actions,
        files={
            "experiments/cpu_quickstart/JOURNAL.md": code_blocks(markdown, "markdown")[
                0
            ]
        },
    )
    assert "publication, and similarity passed" in completed.stdout
