"""Execute the public CPU quickstart shown in the repository README."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shlex
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

import viper.artifacts as artifact_access
from examples.cpu_quickstart import training as quickstart_training
from tests._documentation import ROOT, code_blocks, python_blocks
from tests.test_storage import InMemoryViperCloudProvider, install_in_memory_cloud
from viper import Artifact, api, artifact, execution
from viper import _subprocess as subprocess
from viper import metrics as public_metrics
from viper import runs as saved_runs
from viper._cloud import GcsRepository
from viper._offload import load_operation
from viper._source import RunFetcher
from viper._workers.objects import LiveOutputObjects
from viper.artifact_values import ArtifactPointer, StageArtifactRef
from viper.authoring import (
    InputBinding,
    freeze_stage_plan,
    input,
    plan,
)
from viper.benchmark import BenchmarkResult, _SavedInput
from viper.catalog import ArtifactQuery, catalog
from viper.cloud import PublicationTarget, ViperCloud
from viper.evidence import VerificationPolicy
from viper.execution._offload_worker import drain_once
from viper.execution.errors import BenchmarkExecutionError
from viper.execution.results import RunExecutionResult
from viper.inputs import StoredInputRef
from viper.journals import JournalSettings
from viper.metrics import (
    MeasurementSink,
    MetricHandle,
    RecordedMetric,
    _MetricInputs,
    recorded_value,
)
from viper.references import (
    GitFileRef,
    GitSource,
    LocalStageResultSnapshotRef,
    PointerFile,
    RunFile,
    StoredFile,
    is_local_file,
    snapshot_for,
)
from viper.repository import (
    RootError,
    read_local_git_source,
    read_source,
    require_source_history,
)
from viper.resume import load_resume_state
from viper.roles import DataRole
from viper.runs import RunAttempt, RunPlan, RunResult
from viper.serialization import (
    document_digest,
    load_stage_document,
    parse_yaml_bytes,
    serialize_document,
)
from viper.stages import ComputationApplication, StageContext
from viper.storage import (
    ArtifactStore,
    ViperCloudDestination,
    publication_status,
    workflow,
)
from viper.verification import verify_run_result

pytest_plugins = ("tests.test_http_retrieval",)


def _run(root: Path, *command: str) -> subprocess.CompletedProcess[str]:
    """Run one command in the temporary quickstart repository."""
    return subprocess.run(
        command,
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )


def _artifact(root: Path, run: Path, stage: str, name: str) -> Path:
    """Resolve a declared file while the test holds its native workflow."""
    return artifact_access.artifact_path(
        saved_runs.resolve(run, root=root),
        StageArtifactRef(stage_id=stage, artifact_name=name),
        root=root,
    )


def _successful_attempt(root: Path, run: Path) -> RunAttempt:
    """Read the selected successful attempt through its immutable reference."""
    store = ArtifactStore(root)
    reference = saved_runs.resolve(run, root=root)
    result = RunResult.model_validate(parse_yaml_bytes(store.read(reference)))
    for saved in result.attempts:
        attempt = RunAttempt.model_validate(parse_yaml_bytes(store.read(saved)))
        if attempt.attempt_id == result.successful_attempt_id:
            return attempt
    raise AssertionError("the run has no recorded successful attempt")


def _independent_stage(
    root: Path,
    parent: Path,
    stage_id: str,
    *,
    inputs: tuple[InputBinding, ...] = (),
) -> RunExecutionResult:
    """Execute one saved application without changing its parent plan or result."""
    parent_raw = parent.read_bytes()
    plan_path = parent.with_name("spec.yaml")
    plan_raw = plan_path.read_bytes()
    plan = RunPlan.model_validate(parse_yaml_bytes(plan_raw))
    stage_ref = next(item for item in plan.stages if item.stage_id == stage_id)
    stage_path = root / stage_ref.spec
    frozen = freeze_stage_plan(stage_path, inputs=inputs) if inputs else None
    result = execution.stage(stage_path if frozen is None else frozen.stage_path)
    if frozen is not None:
        assert result.record.spec == frozen.reference
    assert result.status == "succeeded"
    assert result.completed_stage_ids == (stage_id,)
    store = ArtifactStore(root)
    independent = RunPlan.model_validate(
        parse_yaml_bytes(store.read(result.record.spec))
    )
    assert independent.run_id != plan.run_id
    assert independent.experiment_id != plan.experiment_id
    assert independent.source == plan.source
    assert independent.env == plan.env
    assert independent.seed == plan.seed
    assert independent.execution_policy == plan.execution_policy
    assert independent.benchmark_id is None
    assert tuple(item.stage_id for item in independent.stages) == (stage_id,)
    assert parent.read_bytes() == parent_raw
    assert plan_path.read_bytes() == plan_raw
    spec = load_stage_document(
        parse_yaml_bytes((root / independent.stages[0].spec).read_bytes())
    )
    if inputs:
        assert isinstance(spec, ComputationApplication)
        for binding in inputs:
            draft = binding.source
            assert isinstance(draft, _SavedInput)
            selected = spec.inputs[binding.name]
            assert isinstance(selected, StoredInputRef)
            assert isinstance(selected.pointer, PointerFile)
            pointer = ArtifactPointer.model_validate(
                parse_yaml_bytes(store.read(selected.pointer))
            )
            assert pointer.run == draft.run
            assert pointer.artifact == draft.artifact
            assert pointer.benchmark_result == draft.benchmark_result
    return result


@pytest.mark.documentation(
    ("docs/tutorials/inspect-results.md", "python", (0,)),
    ("docs/tutorials/stages.md", "python", (0,)),
    ("docs/tutorials/knowledge-search.md", "python", (0,)),
    ("docs/how-to/variants-and-replicates.md", "python", (0, 1)),
    ("docs/how-to/retry-restore-compare.md", "python", (2, 3, 4)),
    ("docs/tutorials/inspect-results.md", "bash", (0,)),
    ("docs/tutorials/stages.md", "bash", (0,)),
    ("docs/tutorials/knowledge-search.md", "bash", (0,)),
    ("docs/how-to/catalog-knowledge-mcp.md", "bash", (0,)),
    ("docs/how-to/journals.md", "bash", (0,)),
    ("docs/how-to/retry-restore-compare.md", "bash", (1,)),
    ("docs/how-to/stages.md", "bash", (0, 1)),
    ("docs/how-to/variants-and-replicates.md", "bash", (0,)),
)
@pytest.mark.parametrize(
    "example",
    (
        "variants.py",
        "evaluation.py",
        "inspect_results.py",
        "stages.py",
        "download_training.py",
        "recovery.py",
        "reuse.py",
        "knowledge_search.py",
        "export_run.py",
        "journal_search.py",
        "jax_training.py",
    ),
)
def test_extended_examples_execute_complete_workflows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    example: str,
    local_http_server: tuple[str, int, list[tuple[str, str | None]]],
) -> None:
    """Execute documented Python workflows with their source and input dependencies."""
    root = tmp_path / "workspace"
    host, port, received = local_http_server
    shutil.copytree("examples", root / "examples")
    shutil.copy("pyproject.toml", root / "pyproject.toml")
    shutil.copy("uv.lock", root / "uv.lock")
    documents = {
        "variants.py": "docs/how-to/variants-and-replicates.md",
        "inspect_results.py": "docs/tutorials/inspect-results.md",
        "stages.py": "docs/tutorials/stages.md",
        "knowledge_search.py": "docs/tutorials/knowledge-search.md",
    }
    if example in documents:
        # Execute the code readers copy, including its imports and entry point.
        program = python_blocks(Path(documents[example]).read_text())[0]
        (root / "examples" / example).write_text(program + "\n")
    if example == "variants.py":
        script = root / "examples" / example
        explicit = python_blocks(
            (ROOT / "docs/how-to/variants-and-replicates.md").read_text()
        )[1]
        program = script.read_text() + '\nif __name__ == "__main__":\n'
        program += "\n".join("    " + line for line in explicit.splitlines())
        program += "\n    assert {draft.run_id for draft in drafts} == {\n"
        program += (
            '        "01ARZ3NDEKTSV4RRFFQ69G5FAV", "01ARZ3NDEKTSV4RRFFQ69G5FAW",\n'
        )
        program += (
            '        "01ARZ3NDEKTSV4RRFFQ69G5FAX", "01ARZ3NDEKTSV4RRFFQ69G5FAY",\n'
        )
        program += "    }\n"
        script.write_text(program)
    launchers = {
        "inspect_results.py": (
            ("docs/tutorials/inspect-results.md", 0),
            ("docs/how-to/catalog-knowledge-mcp.md", 0),
        ),
        "stages.py": (("docs/tutorials/stages.md", 0),),
        "knowledge_search.py": (("docs/tutorials/knowledge-search.md", 0),),
        "variants.py": (("docs/how-to/variants-and-replicates.md", 0),),
        "evaluation.py": (("docs/how-to/stages.md", 0),),
        "reuse.py": (("docs/how-to/stages.md", 1),),
        "journal_search.py": (("docs/how-to/journals.md", 0),),
        "export_run.py": (("docs/how-to/retry-restore-compare.md", 1),),
    }
    command = (sys.executable, "-m", f"examples.{Path(example).stem}")
    for document, block_index in launchers.get(example, ()):
        arguments = shlex.split(
            code_blocks((ROOT / document).read_text(), "bash")[block_index]
        )
        assert arguments[0] == "python"
        documented = (sys.executable, *arguments[1:])
        assert documented == command
        command = documented
    if example == "download_training.py":
        # Exercise the real HTTP client against a controlled server. Only the
        # endpoint changes; the declared dataset digest is retained.
        script = root / "examples" / example
        program = script.read_text()
        start = program.index("            url=(")
        end = program.index("            version=", start)
        program = (
            program[:start]
            + f'            url="http://{host}:{port}/tiny.csv",\n'
            + program[end:]
        )
        script.write_text(program)
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    _run(root, "git", "init", "--quiet")
    _run(root, "git", "config", "user.email", "viper@example.com")
    _run(root, "git", "config", "user.name", "VIPER Examples")
    _run(root, "git", "remote", "add", "origin", "https://github.com/example/viper")
    _run(root, "git", "add", ".")
    _run(root, "git", "commit", "--quiet", "-m", "example source")
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(Path.cwd() / "src")
    # Complete programs include isolated execution, verification, and replay.
    timeout_seconds: float = 600
    if example == "journal_search.py":
        timeout_seconds = 2 * JournalSettings().timeout_seconds + 120
    completed = subprocess.run(
        command,
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    # Repeat the workflows that depend on a newly executed measurement or
    # an intentional failure, with the first invocation's catalog retained.
    repeated = None
    if example in {"recovery.py", "knowledge_search.py"}:
        repeated = subprocess.run(
            (sys.executable, "-m", f"examples.{Path(example).stem}"),
            cwd=root,
            env=environment,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        assert repeated.returncode == 0, repeated.stdout + repeated.stderr
    # Exercise a local benchmarked producer consumed by a cloud-bound evaluation.
    targets = None
    provider = None
    independent = None
    proof_ref = None
    proof = None
    losses: list[RecordedMetric] = []
    if example == "evaluation.py":
        provider = InMemoryViperCloudProvider(root)
        cloud = install_in_memory_cloud(monkeypatch, root, provider)
        target = PublicationTarget(
            repository=GcsRepository(bucket=provider.bucket, prefix=provider.prefix),
            destination=ViperCloudDestination(owner="owner", workspace="models"),
        )
        targets = (target,)
        monkeypatch.setattr(
            ViperCloud, "for_target", classmethod(lambda cls, root, target: cloud)
        )
        monkeypatch.setattr(
            "viper._offload.start_publication_worker", lambda *args: None
        )
    with workflow(root, targets=targets) as publication:
        if example == "jax_training.py":
            assert "status: succeeded" in completed.stdout
            assert "next key match after checkpoint resume" in completed.stdout
            assert "fresh-process replay matches" in completed.stdout
        elif example == "reuse.py":
            assert "first: succeeded; reused stages: 0" in completed.stdout
            assert "default: succeeded; reused stages: 1" in completed.stdout
            assert "forced: succeeded; reused stages: 0" in completed.stdout
            assert "All three model files have identical bytes." in completed.stdout
        elif example == "knowledge_search.py":
            assert "observations: 1" in completed.stdout
            assert "similarity matches: 1" in completed.stdout
            assert repeated is not None
            assert "observations: 2" in repeated.stdout
            assert "similarity matches: 2" in repeated.stdout
            assert "The measured run remains indexed" in completed.stdout
            with closing(
                sqlite3.connect(root / ".viper/catalog.sqlite3")
            ) as connection:
                assert (
                    connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 2
                )
                assert (
                    connection.execute(
                        "SELECT COUNT(*) FROM stage_reuse_keys"
                    ).fetchone()[0]
                    > 0
                )
        elif example == "journal_search.py":
            assert "captured passages: 6" in completed.stdout
            assert (
                "encoder revision: 97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
                in completed.stdout
            )
        elif example == "export_run.py":
            assert "bundle:" in completed.stdout
            assert "manifest:" in completed.stdout
            assert len(list((root / "exports").glob("*/manifest.json"))) == 1
        elif example == "variants.py":
            assert completed.stdout.count(": succeeded ") == 4, completed.stdout
            weights = [
                json.loads(_artifact(root, path, "train", "model").read_text())[
                    "weight"
                ]
                for path in root.glob(
                    "experiments/training_rows/runs/*/*/resolved.yaml"
                )
            ]
            assert len(weights) == 4
            assert len(set(weights)) == 2
        elif example == "evaluation.py":
            assert "benchmark: passed " in completed.stdout
            predictions = list(
                root.glob(
                    "experiments/held_out_evaluation/runs/baseline/*/resolved.yaml"
                )
            )
            assert len(predictions) == 1
            pairs = json.loads(
                _artifact(root, predictions[0], "eval", "predictions").read_text()
            )
            assert [pair[1] for pair in pairs] == [8.0, 12.0]
            assert [pair[0] for pair in pairs] == pytest.approx([8.0, 12.0], abs=0.001)
            candidate = predictions[0]
            # Keep the producer's original citations before taking it offline.
            history = next(
                ref
                for ref in _successful_attempt(root, candidate).measurement_files
                if ref.stored_at.path.endswith("/train.training_mse.jsonl")
            )
            losses = [
                RecordedMetric.model_validate_json(line)
                for line in ArtifactStore(root).read(history).splitlines()
            ]
            model = artifact(candidate)
            proof_ref = model._input.benchmark_result
            assert proof_ref is not None
            independent = _independent_stage(
                root, candidate, "eval", inputs=(input("model", source=model),)
            )
            assert (
                json.loads(
                    _artifact(root, independent.path, "eval", "predictions").read_text()
                )
                == pairs
            )
            assert not independent.path.with_name("benchmark.result.yaml").exists()
            proof = BenchmarkResult.model_validate(
                parse_yaml_bytes(ArtifactStore(root).read(proof_ref))
            )
            jobs = load_operation(publication.operation_path).jobs
            for reference in (proof_ref, proof.confirmation):
                assert document_digest(snapshot_for(reference.stored_at)) in jobs
        elif example == "recovery.py":
            assert "successful attempt: 2" in completed.stdout
            assert "verified matching run: succeeded" in completed.stdout
            assert repeated is not None
            assert "successful attempt: 2" in repeated.stdout
            assert "verified matching run: succeeded" in repeated.stdout
            runs = root.glob("experiments/recovery*/runs/baseline/*/resolved.yaml")
            assert any(
                node.reuse_key_sha256 is not None
                for path in runs
                for node in api.lineage(run=path, root=root).nodes
                if node.kind == "stage"
            )
        elif example == "download_training.py":
            assert "result: succeeded" in completed.stdout
            assert ("/tiny.csv", None) in received
            models = list(
                root.glob("experiments/download_training/runs/baseline/*/resolved.yaml")
            )
            assert len(models) == 1
            assert json.loads(_artifact(root, models[0], "train", "model").read_text())[
                "weight"
            ] == pytest.approx(2, abs=1e-5)
            retrieved = _independent_stage(root, models[0], "download")
            assert (
                _artifact(root, retrieved.path, "download", "dataset").read_bytes()
                == (root / "examples/data/tiny.csv").read_bytes()
            )
            trained = _independent_stage(
                root,
                models[0],
                "train",
                inputs=(input("dataset", source=retrieved.output),),
            )
            assert json.loads(
                _artifact(root, trained.path, "train", "model").read_text()
            )["weight"] == pytest.approx(2, abs=1e-5)
        elif example == "stages.py":
            assert "result: succeeded" in completed.stdout
            runs = list(
                root.glob("experiments/stage_pipeline/runs/baseline/*/resolved.yaml")
            )
            assert len(runs) == 1
            assert json.loads(
                _artifact(root, runs[0], "embed", "features").read_text()
            ) == [
                [1.0, 1.0],
                [2.0, 4.0],
                [3.0, 9.0],
            ]
            assert (
                _artifact(root, runs[0], "report", "report").read_text() == "rows: 3\n"
            )
            assert (
                _artifact(root, runs[0], "prepare", "dataset")
            ).read_text() == "x,y\n1,2\n2,4\n3,6\n"
            assert json.loads(_artifact(root, runs[0], "train", "model").read_text())[
                "weight"
            ] == pytest.approx(2, abs=1e-5)
            report = _independent_stage(
                root,
                runs[0],
                "report",
                inputs=(
                    input(
                        "dataset", source=artifact(runs[0], "dataset", stage="prepare")
                    ),
                ),
            )
            assert (
                _artifact(root, report.path, "report", "report").read_text()
                == "rows: 3\n"
            )
        else:
            assert "verified measurements: 20" in completed.stdout
            assert "indexed runs: 2" in completed.stdout
            assert "successful runs: 2" in completed.stdout
            assert "model artifacts: 2" in completed.stdout
            assert "indexed measurements: 20" in completed.stdout
            assert "selected run measurements: 20" in completed.stdout
            assert "observations: 1" in completed.stdout
            runs = sorted(
                root.glob("experiments/cpu_quickstart/runs/baseline/*/resolved.yaml")
            )
            nodes = [
                node
                for path in runs
                for node in api.lineage(run=path, root=root).nodes
                if node.kind == "stage"
            ]
            assert len(nodes) == 2
            assert sum(node.reuse_key_sha256 is not None for node in nodes) == 1
            # Reuse preserves the first stage's 20 executed measurements.
            with closing(
                sqlite3.connect(root / ".viper/catalog.sqlite3")
            ) as connection:
                assert connection.execute("SELECT count(*) FROM runs").fetchone() == (
                    2,
                )
                assert connection.execute(
                    "SELECT count(*) FROM measurements"
                ).fetchone() == (20,)
                reuse_count = connection.execute(
                    "SELECT count(*) FROM stage_reuse_keys"
                ).fetchone()[0]
                assert reuse_count > 0
                assert connection.execute(
                    "SELECT count(*) FROM knowledge_records"
                ).fetchone() == (1,)
            restored = list((root / "restored").glob("*.json"))
            assert len(restored) == 1
            assert json.loads(restored[0].read_text())["weight"] == pytest.approx(
                2, abs=1e-5
            )

            # Each how-to block must run with only its displayed imports and paths.
            blocks = python_blocks(
                Path("docs/how-to/retry-restore-compare.md").read_text()
            )
            runs = sorted(
                root.glob("experiments/cpu_quickstart/runs/baseline/*/resolved.yaml")
            )
            assert len(runs) == 2
            store = ArtifactStore(root)
            reference = artifact_access.artifact_reference(
                saved_runs.resolve(runs[0], root=root),
                StageArtifactRef(stage_id="train", artifact_name="model"),
                root=root,
            )
            expected_model = store.read(reference)
            # The snippet exports to this declared path; it is not the managed source.
            model = root / reference.stored_at.path
            model.unlink(missing_ok=True)
            journal = store.resolve(_successful_attempt(root, runs[0]).journal)
            for index in (2, 3, 4):
                program = (
                    blocks[index]
                    .replace("<YOUR_RUN_ID>", runs[0].parent.name)
                    .replace("<FIRST_RUN_ID>", runs[0].parent.name)
                    .replace("<SECOND_RUN_ID>", runs[1].parent.name)
                    .replace("<JOURNAL_PATH>", str(journal))
                )
                observed = _run(root, sys.executable, "-c", program)
                if index == 2:
                    assert "restored" in observed.stdout
                    assert model.read_bytes() == expected_model

    if example == "evaluation.py":
        assert targets is not None and independent is not None and provider is not None
        assert proof_ref is not None and proof is not None
        drain_once(root)
        status = publication_status(publication.operation_path)
        assert status.status == "complete", status
        with pytest.raises(BenchmarkExecutionError, match="benchmark"):
            execution.benchmark(independent.path)
        fresh = tmp_path / "fresh"
        fresh.mkdir()
        shutil.copytree(root / ".git", fresh / ".git")
        (fresh / "viper.toml").write_text(
            '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
        )
        root.rename(tmp_path / "offline")
        cloud = install_in_memory_cloud(monkeypatch, fresh, provider)
        store = ArtifactStore(fresh, targets=targets, allow_foreign_local=False)
        relative = independent.reference.stored_at.path
        with RunFetcher(fresh, store, str(read_source(fresh).repository)) as fetcher:
            recovered = store.discover_terminal(relative, RunFile)
            assert recovered == independent.reference
            assert recovered is not None
            result = RunResult.model_validate(parse_yaml_bytes(store.read(recovered)))
            verified = verify_run_result(
                result,
                policy=VerificationPolicy(
                    trusted_source_repositories=frozenset(
                        {str(read_source(fresh).repository)}
                    )
                ),
                fetcher=fetcher,
            )
            assert tuple(verified.resolved_stages) == ("eval",)
            assert store.read(proof_ref) == serialize_document(proof)
        # The new registry must serve every original occurrence independently.
        monkeypatch.chdir(fresh)
        assert len(losses) == 20
        for epoch, row in enumerate(losses, start=1):
            entry = public_metrics.stage_recording(row)
            assert entry is not None and entry.position == epoch - 1
            loss = public_metrics.load(entry.ref)
            assert loss.ref == entry.ref
            assert loss.metric_id == "training_mse"
            assert loss.epoch == loss.step == epoch
            assert loss.bits == row.fields[0][1]


@pytest.mark.documentation(
    ("docs/how-to/cloud-storage.md", "python", (0, 1, 2, 3, 4, 5, 6)),
    ("docs/how-to/cloud-storage.md", "bash", (2, 3)),
    ("docs/how-to/catalog-knowledge-mcp.md", "python", (1,)),
)
def test_documented_cloud_workflow_trains_publishes_restores_and_offloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Execute the actual guide's independent programs with simulated cloud storage."""
    root = tmp_path.resolve()
    source_path = root / "examples/cpu_quickstart.py"
    source_path.parent.mkdir()
    shutil.copy(ROOT / "examples/cpu_quickstart.py", source_path)
    shutil.copytree(ROOT / "examples/data", root / "examples/data")
    shutil.copy(ROOT / "pyproject.toml", root / "pyproject.toml")
    shutil.copy(ROOT / "uv.lock", root / "uv.lock")
    (root / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "viper://researcher/model_runs"\noffload = true\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\nprefix = "viper"\n'
    )
    _run(root, "git", "init", "--quiet")
    _run(root, "git", "config", "user.email", "viper@example.com")
    _run(root, "git", "config", "user.name", "VIPER Test")
    _run(root, "git", "remote", "add", "origin", "https://github.com/example/viper")
    _run(root, "git", "add", ".")
    _run(root, "git", "commit", "--quiet", "-m", "cloud guide source")

    monkeypatch.chdir(root)
    monkeypatch.syspath_prepend(str(root))
    spec = importlib.util.spec_from_file_location(
        "examples.cpu_quickstart", source_path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)

    provider = InMemoryViperCloudProvider(root)
    cloud = install_in_memory_cloud(monkeypatch, root, provider)

    def reject_real_provider(_self: ViperCloud, _repository: object) -> None:
        """Fail locally when a new path omits the in-memory transport."""
        raise AssertionError("Cloud guide tests require an explicit in-memory provider")

    monkeypatch.setattr(ViperCloud, "_create_provider", reject_real_provider)
    monkeypatch.setattr(
        "viper.execution._promotion.ViperCloud",
        lambda selected, repository: ViperCloud(
            selected, repository, provider=provider
        ),
    )
    monkeypatch.setattr(
        ViperCloud, "for_target", classmethod(lambda cls, root, target: cloud)
    )
    monkeypatch.setattr(
        "viper._offload.start_publication_worker", lambda *args, **kwargs: None
    )

    guide = (ROOT / "docs/how-to/cloud-storage.md").read_text()
    programs = python_blocks(guide)
    launchers = code_blocks(guide, "bash")
    training_args = shlex.split(launchers[2])
    inference_args = shlex.split(launchers[3])
    assert training_args == ["python", "train_cloud.py"]
    assert inference_args == ["python", "infer_cloud.py"]
    (root / training_args[1]).write_text(programs[0])
    (root / inference_args[1]).write_text(programs[1])
    training: dict[str, Any] = {"__name__": "__main__"}
    exec(
        compile((root / training_args[1]).read_text(), training_args[1], "exec"),
        training,
    )
    result = training["result"]
    assert isinstance(result, RunExecutionResult)
    assert training["status"].status == "pending"
    drain_once(root)
    assert publication_status(training["status"].operation_path).status == "complete"
    assert result.path.is_file()

    rows = (
        catalog(root=root)
        .artifacts(
            ArtifactQuery(experiment_id="cpu_quickstart", artifact_names=("model",))
        )
        .items
    )
    assert len(rows) == 1
    model = rows[0].files[0].file
    store = ArtifactStore(root)

    def model_is_local() -> bool:
        return any(
            (root / location.path).is_file()
            for location in store.registry.locations(model)
        )

    assert not model_is_local()
    sync_program = python_blocks(
        (ROOT / "docs/how-to/catalog-knowledge-mcp.md").read_text()
    )[1]
    monkeypatch.setattr(
        "builtins.input", lambda prompt: "https://github.com/example/viper"
    )
    synchronized: dict[str, Any] = {}
    exec(compile(sync_program, "documented_cloud_sync", "exec"), synchronized)
    assert synchronized["sync"].rejected == 0
    assert (
        synchronized["index"]
        .artifacts(
            ArtifactQuery(experiment_id="cpu_quickstart", artifact_names=("model",))
        )
        .items
        == rows
    )
    for index, answer in ((1, str(result.path)), (2, "0")):
        monkeypatch.setattr("builtins.input", lambda prompt, answer=answer: answer)
        inference: dict[str, Any] = {}
        before = len(provider.fetch_to_path_calls)
        exec(compile(programs[index], inference_args[1], "exec"), inference)
        assert inference["predictions"] == pytest.approx([8.0, 10.0, 12.0], abs=1e-4)
        assert inference["stream"].closed
        assert any(
            ref.path == model.path for ref in provider.fetch_to_path_calls[before:]
        )
        assert model_is_local()
        drain_once(root)
        assert not model_is_local()
        assert result.path.is_file()

    # The guide's outer workflow publishes a separately retained prediction file.
    monkeypatch.setattr("builtins.input", lambda prompt: str(result.path))
    published_predictions: dict[str, Any] = {}
    exec(compile(programs[4], "publish_predictions.py", "exec"), published_predictions)
    assert published_predictions["status"].status == "pending"
    assert published_predictions["stream"].closed
    drain_once(root)
    operation = published_predictions["status"].operation_path
    assert publication_status(operation).status == "complete"
    read_predictions: dict[str, Any] = {}
    exec(compile(programs[5], "read_predictions.py", "exec"), read_predictions)
    assert json.loads(read_predictions["data"]) == pytest.approx([8, 10, 12], abs=1e-4)

    # Create a local original, then exercise the documented promotion operation.
    configuration = (root / "viper.toml").read_text()
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    try:
        local_result = execution.run(plan(experiment=module.study))
    finally:
        (root / "viper.toml").write_text(configuration)
    assert is_local_file(local_result.reference.stored_at)
    monkeypatch.setattr("builtins.input", lambda prompt: str(local_result.path))
    promotion: dict[str, Any] = {}
    exec(compile(programs[6], "promote_run.py", "exec"), promotion)
    assert isinstance(promotion["promoted"].stored_at, StoredFile)
    assert promotion["promoted"].stored_at.snapshot.kind == "gcs"
    assert promotion["stream"].closed
    promoted_model = artifact(promotion["promoted"])
    assert isinstance(promoted_model, Artifact)
    assert json.loads(promoted_model.read_text())["weight"] == pytest.approx(
        2, abs=1e-5
    )

    # Run the receiving-machine program with only the cloud settings.
    relative = result.path.relative_to(root).as_posix()
    config = (root / "viper.toml").read_text()
    fresh = root.parent / f"{root.name}-receiver"
    fresh.mkdir()
    (fresh / "viper.toml").write_text(config)
    monkeypatch.chdir(fresh)
    shutil.rmtree(root)
    monkeypatch.setattr(
        ViperCloud,
        "for_target",
        classmethod(
            lambda cls, root, target: ViperCloud(
                root, target.repository, provider=provider
            )
        ),
    )
    answers = iter((relative, "https://github.com/example/viper"))
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    received: dict[str, Any] = {}
    exec(compile(programs[3], "receive_cloud.py", "exec"), received)
    assert received["predictions"] == pytest.approx([8.0, 10.0, 12.0], abs=1e-4)
    assert received["stream"].closed
    assert not (fresh / relative).exists()
    assert not (fresh / ".git").exists()
    uploads = len(provider.upload_calls)
    drain_once(fresh)
    assert len(provider.upload_calls) == uploads


@pytest.mark.documentation(
    ("README.md", "python", (0, 1, 2)),
    ("docs/tutorials/getting-started.md", "python", (0, 1, 2, 3)),
    ("docs/tutorials/getting-started.md", "bash", (1,)),
)
@pytest.mark.parametrize("document", ("README.md", "docs/tutorials/getting-started.md"))
def test_cpu_quickstart_executes_and_verifies_one_run(
    tmp_path: Path, document: str
) -> None:
    """Execute the canonical quickstart and verify its saved outputs and rerun."""
    root = tmp_path / "quickstart"
    (root / "examples" / "data").mkdir(parents=True)
    (root / "examples/cpu_quickstart.py").write_text(
        "\n\n".join(python_blocks((ROOT / document).read_text())) + "\n"
    )
    shutil.copy("examples/data/tiny.csv", root / "examples/data/tiny.csv")
    shutil.copy("pyproject.toml", root / "pyproject.toml")
    shutil.copy("uv.lock", root / "uv.lock")
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n',
        encoding="utf-8",
    )

    _run(root, "git", "init", "--quiet")
    _run(root, "git", "config", "user.email", "viper@example.com")
    _run(root, "git", "config", "user.name", "VIPER Quickstart")
    _run(root, "git", "remote", "add", "origin", "https://github.com/example/viper")
    _run(root, "git", "add", ".")
    _run(root, "git", "commit", "--quiet", "-m", "quickstart source")

    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(Path.cwd() / "src")
    arguments = shlex.split(
        code_blocks((ROOT / "docs/tutorials/getting-started.md").read_text(), "bash")[1]
    )
    assert arguments == ["python", "examples/cpu_quickstart.py"]
    completed = subprocess.run(
        (sys.executable, *arguments[1:]),
        cwd=root,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "status: succeeded" in completed.stdout
    assert 'model: {"weight": 1.999' in completed.stdout
    result_line = next(
        line for line in completed.stdout.splitlines() if line.startswith("result: ")
    )
    result_path = root / result_line.removeprefix("result: ")
    assert result_path.is_file()
    model = artifact(result_path)
    assert isinstance(model, Artifact)
    assert not hasattr(model, "identity")
    weight = json.loads(model.read_text(encoding="utf-8"))["weight"]
    assert weight == pytest.approx(2, abs=1e-5)
    rows = (
        catalog(root=root)
        .artifacts(
            ArtifactQuery(experiment_id="cpu_quickstart", artifact_names=("model",))
        )
        .items
    )
    assert len(rows) == 1
    selected = artifact(rows[0], root=root)
    assert isinstance(selected, Artifact)
    assert not hasattr(selected, "identity")
    assert selected.read_text() == model.read_text()
    with workflow(root):
        attempt = _successful_attempt(root, result_path)
        measurement_file = next(
            reference
            for reference in attempt.measurement_files
            if reference.stored_at.path.endswith("/train.training_mse.jsonl")
        )
        measurements = [
            RecordedMetric.model_validate_json(line)
            for line in ArtifactStore(root).read(measurement_file).splitlines()
        ]
        assert [item.producer.epoch for item in measurements] == list(range(1, 21))
        assert [item.producer.step for item in measurements] == list(range(1, 21))
        # For x=(1,2,3), y=2x, each update scales the residual by 8/15.
        expected_losses = [(56 / 3) * (8 / 15) ** (2 * epoch) for epoch in range(1, 21)]
        assert [recorded_value(item) for item in measurements] == pytest.approx(
            expected_losses, rel=1e-8, abs=1e-14
        )
        checkpoint = load_resume_state(
            _artifact(root, result_path, "train", "resume_state")
        )
        assert checkpoint.optimizer_state["loss"] == recorded_value(measurements[-1])
        repeated = subprocess.run(
            (sys.executable, "examples/cpu_quickstart.py"),
            cwd=root,
            env=environment,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert repeated.returncode == 0, repeated.stdout + repeated.stderr
        assert "status: succeeded" in repeated.stdout
        first_model = next(
            line for line in completed.stdout.splitlines() if line.startswith("model: ")
        )
        assert first_model in repeated.stdout
        repeated_path = root / next(
            line.removeprefix("result: ")
            for line in repeated.stdout.splitlines()
            if line.startswith("result: ")
        )
        repeated_model = artifact(repeated_path)
        assert isinstance(repeated_model, Artifact)
        assert not hasattr(repeated_model, "identity")
        assert repeated_model.read_bytes() == model.read_bytes()


@pytest.mark.documentation(("docs/reference/configuration.md", "python", (0,)))
def test_documented_config_stage_writes_the_selected_rows(tmp_path: Path) -> None:
    """Run the printed stage with two configs and inspect its actual output."""
    namespace = {}
    exec(
        python_blocks(Path("docs/reference/configuration.md").read_text())[0], namespace
    )
    source = tmp_path / "source.csv"
    source.write_text("x,y\n1,2\n2,4\n3,6\n")
    destination = tmp_path / "limited.csv"
    for count in (1, 2):
        namespace["limit_rows"](
            StageContext(
                config=namespace["RowLimit"](rows=count),
                inputs=LiveOutputObjects({"dataset": source}),
                outputs={"dataset": destination},
                metrics={},
                numpy_generators={},
            )
        )
        assert (
            destination.read_text().splitlines() == ["x,y", "1,2", "2,4"][: count + 1]
        )
    with pytest.raises(ValueError):
        namespace["RowLimit"](rows=0)


@pytest.mark.documentation(("docs/how-to/inputs.md", "python", (2,)))
def test_documented_http_request_identifies_the_example_file() -> None:
    """Validate the printed request and loader against the committed CSV bytes."""
    namespace = {}
    exec(python_blocks(Path("docs/how-to/inputs.md").read_text())[2], namespace)
    request = namespace["fetch_data"].spec.inputs["dataset"]
    source = Path("examples/data/tiny.csv")
    assert (
        request.expected_body_sha256 == hashlib.sha256(source.read_bytes()).hexdigest()
    )
    assert request.expected_body_bytes == source.stat().st_size
    assert namespace["load_text"](
        LiveOutputObjects({"dataset": source})["dataset"]
    ) == source.read_text(encoding="utf-8")


@pytest.mark.documentation(("docs/how-to/retry-restore-compare.md", "python", (6,)))
def test_documented_checkpoint_round_trip(capsys: pytest.CaptureFixture[str]) -> None:
    """Execute the complete checkpoint example as printed in the recovery guide."""
    blocks = python_blocks(Path("docs/how-to/retry-restore-compare.md").read_text())
    exec(
        next(
            block for block in blocks if "Restored model and next batch match." in block
        ),
        {},
    )
    assert "Restored model and next batch match." in capsys.readouterr().out


@pytest.mark.documentation(
    ("docs/how-to/stages.md", "python", (3,)),
    ("docs/how-to/metrics-and-benchmarks.md", "python", (2,)),
)
def test_documented_evaluation_writes_predictions_and_computes_rmse(
    tmp_path: Path,
) -> None:
    """Execute the printed evaluation and recompute its metric from the output."""
    namespace = {}
    blocks = python_blocks(Path("docs/how-to/stages.md").read_text())
    exec(blocks[3], namespace)
    # Constructor inputs stand in for the earlier run; this check executes evaluation.
    reference = RunFile.at(
        sha256="a" * 64,
        bytes=1,
        stored_at=StoredFile(
            snapshot=LocalStageResultSnapshotRef(
                workspace=Path("/workspace"), commit="b" * 64
            ),
            path="runs/data/resolved.yaml",
        ),
    )
    saved_inputs = {}
    for name in ("test_data", "test_split"):
        binding = _SavedInput(
            run=reference,
            artifact=StageArtifactRef(stage_id="build", artifact_name=name),
            path=f"inputs/{name}.json",
            data_role=DataRole.BENCHMARK,
        )
        saved_inputs[name] = Artifact(
            binding, "01ARZ3NDEKTSV4RRFFQ69G5FAV", MappingProxyType({})
        )
    evaluation = namespace["evaluation_stage"](
        quickstart_training, saved_inputs["test_data"], saved_inputs["test_split"]
    )
    assert set(evaluation.spec.inputs) == {"model", "test", "holdout"}
    model = tmp_path / "model.json"
    data = tmp_path / "test.csv"
    split = tmp_path / "split.json"
    predictions = tmp_path / "predictions.json"
    model.write_text('{"weight": 2.0}')
    data.write_text("x,y\n1,3\n2,4\n3,7\n")
    split.write_text("[0, 2]")
    namespace["predict"](
        StageContext(
            config=namespace["EvalConfig"](),
            inputs=LiveOutputObjects({"model": model, "test": data, "holdout": split}),
            outputs={"predictions": predictions},
            metrics={},
            numpy_generators={},
        )
    )
    assert json.loads(predictions.read_text()) == [[2.0, 3.0], [6.0, 7.0]]
    outputs = LiveOutputObjects({"predictions": predictions})
    assert namespace["rmse"].implementation(outputs["predictions"]) == 1.0

    # The metric guide must consume the evaluation output without relying on
    # imports or objects from another snippet.
    metric_blocks = python_blocks(
        Path("docs/how-to/metrics-and-benchmarks.md").read_text()
    )
    metric_namespace = {}
    rmse_block = next(
        block for block in metric_blocks if "def root_mean_squared_error(" in block
    )
    exec(rmse_block, metric_namespace)
    assert metric_namespace["rmse"].implementation(outputs["predictions"]) == 1.0
    predictions.write_text("[]")
    with pytest.raises(ValueError, match="at least one prediction"):
        metric_namespace["rmse"].implementation(outputs["predictions"])


@pytest.mark.documentation(("docs/how-to/stages.md", "python", (1, 2, 4)))
@pytest.mark.parametrize(
    "block_index, declared", ((1, "prepared"), (2, "embedded"), (4, "report"))
)
def test_documented_stage_declarations_define_their_own_dependencies(
    tmp_path: Path, block_index: int, declared: str
) -> None:
    """Each stage snippet declares successfully without another snippet's variables."""
    block = python_blocks(Path("docs/how-to/stages.md").read_text())[block_index]
    namespace = {}
    exec(block, namespace)
    assert namespace[declared].spec.inputs
    source = tmp_path / "source.csv"
    source.write_text("x,y\n3,6\n1,2\n2,4\n")
    output = tmp_path / "result"
    cases = {
        1: ("sort_rows", "BuildConfig", "source", "dataset", "x,y\n1,2\n2,4\n3,6\n"),
        2: (
            "polynomial_features",
            "EmbedConfig",
            "dataset",
            "features",
            "[[3.0, 9.0], [1.0, 1.0], [2.0, 4.0]]",
        ),
        4: ("count_rows", "DiagnosticConfig", "dataset", "report", "rows: 3\n"),
    }
    function, config, input_name, output_name, expected = cases[block_index]
    namespace[function](
        StageContext(
            config=namespace[config](),
            inputs=LiveOutputObjects({input_name: source}),
            outputs={output_name: output},
            metrics={},
            numpy_generators={},
        )
    )
    assert output.read_text() == expected


_POLICY_VERIFY_PROGRAM = """
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

from viper._source import RunFetcher
from viper.references import resolve_snapshot_file_ref
from viper.runs import RunResult, RunPlan
from viper.serialization import parse_yaml_bytes
from viper.storage import ArtifactStore
from viper.verification import verify_run_result
from viper.evidence import VerificationPolicy

root = Path(sys.argv[1])
result = RunResult.model_validate(parse_yaml_bytes(Path(sys.argv[2]).read_bytes()))
store = ArtifactStore(root)
run = RunPlan.model_validate(parse_yaml_bytes(store.read(result.spec.stored_at)))
fetcher = RunFetcher(root, store, str(run.source.repository))
policy = VerificationPolicy(
    trusted_source_repositories=frozenset({str(run.source.repository)})
)
verified = verify_run_result(result, policy=policy, fetcher=fetcher)
stage = verified.resolved_stages["train"]
completion = stage.completion
if completion.kind == "reused":
    receipt = verified.reuse["train"]
    source_raw = fetcher(receipt.source_run.stored_at)
    source_result = RunResult.model_validate(parse_yaml_bytes(source_raw))
    original = verify_run_result(source_result, policy=policy, fetcher=fetcher)
    completion = original.resolved_stages["train"].completion
assert completion.kind == "executed"
reference = verified.attempts[-1].resolved_stages[0]
model = stage.artifacts["model"].file
model_path = store.resolve(resolve_snapshot_file_ref(reference.snapshot, model))
print(json.dumps({
    "run_id": run.run_id,
    "policy": run.execution_policy,
    "controls": completion.startup.observed_controls.model_dump(),
    "model_sha256": hashlib.sha256(model_path.read_bytes()).hexdigest(),
    "model_path": str(model_path),
}))
"""


@pytest.fixture
def policy_workspace(tmp_path: Path) -> Path:
    """Create a committed workspace containing both complete policy examples."""
    root = tmp_path / "policy"
    (root / "examples/data").mkdir(parents=True)
    for name in ("cpu_quickstart.py", "execution_policies.py"):
        shutil.copy(Path("examples") / name, root / "examples" / name)
    shutil.copy("examples/data/tiny.csv", root / "examples/data/tiny.csv")
    shutil.copy("pyproject.toml", root / "pyproject.toml")
    shutil.copy("uv.lock", root / "uv.lock")
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    _run(root, "git", "init", "--quiet")
    _run(root, "git", "config", "user.email", "viper@example.com")
    _run(root, "git", "config", "user.name", "VIPER Policy Test")
    _run(root, "git", "remote", "add", "origin", "https://github.com/example/viper")
    _run(root, "git", "add", ".")
    _run(root, "git", "commit", "--quiet", "-m", "policy source")
    return root


def test_standalone_download_infers_local_environment(
    policy_workspace: Path,
    local_http_server: tuple[str, int, list[tuple[str, str | None]]],
) -> None:
    """Execute the minimal public download driver with no source or env arguments."""
    root = policy_workspace
    host, port, _ = local_http_server
    body = b"verified response"
    (root / "loader.py").write_text("def load(path):\n    return path.read_bytes()\n")
    (root / "retrieve.py").write_text(
        "from loader import load\n"
        "from viper import execution\n"
        "from viper.authoring import download, plan\n"
        "from viper.http import HttpRequestSpec\n"
        "from viper.outputs import output\n"
        "from viper.roles import DataRole\n"
        "selected = download(\n"
        "    inputs={'dataset': HttpRequestSpec.model_validate({\n"
        f"        'url': 'http://{host}:{port}/body',\n"
        "        'version': 'test',\n"
        f"        'expected_body_sha256': '{hashlib.sha256(body).hexdigest()}',\n"
        f"        'expected_body_bytes': {len(body)},\n"
        "    })},\n"
        "    outputs={'dataset': output(\n"
        "        relative_path='data.bin', loader=load, data_role=DataRole.TRAIN)},\n"
        ")\n"
        "result = execution.run(plan(stage=selected))\n"
        "assert result.status == 'succeeded'\n"
        "print(result.path)\n"
    )
    _run(root, "git", "add", "uv.lock", "loader.py", "retrieve.py")
    _run(root, "git", "commit", "--quiet", "-m", "standalone download")
    completed = _run(root, sys.executable, "retrieve.py")
    path = Path(completed.stdout.strip().splitlines()[-1])
    frozen = RunPlan.model_validate(
        parse_yaml_bytes(path.with_name("spec.yaml").read_bytes())
    )
    assert frozen.source == read_source(root)
    assert frozen.env.kind == "local"
    assert frozen.env.compute == "cpu"
    assert frozen.env.lockfile.path == "uv.lock"
    assert frozen.env.lockfile.commit == frozen.source.commit
    with workflow(root):
        assert _artifact(root, path, "download", "dataset").read_bytes() == body


def test_read_source_identifies_commit_and_selected_remote(
    policy_workspace: Path,
) -> None:
    """Return HEAD and the requested remote through the public repository API."""
    source = read_source(policy_workspace)
    assert (
        source.commit
        == _run(policy_workspace, "git", "rev-parse", "HEAD").stdout.strip()
    )
    assert str(source.repository) == "https://github.com/example/viper"
    _run(
        policy_workspace,
        "git",
        "remote",
        "add",
        "mirror",
        "https://github.com/example/mirror",
    )
    mirror = read_source(policy_workspace, remote="mirror")
    assert mirror.commit == source.commit
    assert str(mirror.repository) == "https://github.com/example/mirror"


@pytest.mark.parametrize(
    "remote",
    (
        "git@github.com:example/viper.git",
        "ssh://git@github.com/example/viper.git",
        "ssh://git@github.com:22/example/viper",
        "https://github.com/example/viper.git",
    ),
)
def test_read_source_normalizes_hosted_remote(
    policy_workspace: Path, remote: str
) -> None:
    """Read and verify one Git history without rewriting its transport URL."""
    root = policy_workspace
    commit = read_source(root).commit
    _run(root, "git", "remote", "set-url", "origin", remote)
    config_bytes = (root / ".git/config").read_bytes()
    source = read_source(root)
    assert str(source.repository) == "https://github.com/example/viper"
    assert source.commit == commit

    saved = GitFileRef.model_validate(
        {
            "repository": "https://github.com/example/viper.git",
            "commit": commit,
            "path": "viper.toml",
        }
    )
    assert read_local_git_source(root, saved) == (root / "viper.toml").read_bytes()
    with RunFetcher(root, ArtifactStore(root), remote) as fetcher:
        assert (
            fetcher.read_executable_source(
                saved, VerificationPolicy(frozenset({remote}))
            )
            == (root / "viper.toml").read_bytes()
        )
    with pytest.raises(RootError, match="Git origin differs"):
        require_source_history(
            root,
            GitSource.model_validate(
                {"repository": "https://github.com/example/other", "commit": commit}
            ),
        )
    with pytest.raises(RootError, match="outside the checkout's source history"):
        require_source_history(root, source.model_copy(update={"commit": "f" * 40}))
    assert (root / ".git/config").read_bytes() == config_bytes


def test_read_source_rejects_missing_remote(policy_workspace: Path) -> None:
    """Report an unavailable source remote at the repository API boundary."""
    with pytest.raises(RootError, match="selected Git remote"):
        read_source(policy_workspace, remote="absent")


@pytest.mark.documentation(
    ("docs/reference/configuration.md", "bash", (0,)),
    ("docs/tutorials/getting-started.md", "bash", (2,)),
)
@pytest.mark.parametrize("mode", ["reproducible", "relaxed", "custom"])
def test_policy_example_verifies_after_exit(policy_workspace: Path, mode: str) -> None:
    """Verify each saved policy run and reject changed artifact bytes."""
    root = policy_workspace
    environment = {**os.environ, "PYTHONPATH": str(Path.cwd() / "src")}
    # A relaxed child must discard an inherited strict cuBLAS setting.
    environment["CUBLAS_WORKSPACE_CONFIG"] = ":4096:8"
    commands = []
    for document, block_index in (
        ("docs/reference/configuration.md", 0),
        ("docs/tutorials/getting-started.md", 2),
    ):
        lines = code_blocks((ROOT / document).read_text(), "bash")[
            block_index
        ].splitlines()
        selected = next(
            shlex.split(line) for line in lines if shlex.split(line)[-1] == mode
        )
        assert selected == ["python", "examples/execution_policies.py", mode]
        commands.append((sys.executable, *selected[1:]))
    assert commands[0] == commands[1]
    records = []
    result_paths: list[Path] = []
    for _ in range(2 if mode == "reproducible" else 1):
        completed = subprocess.run(
            commands[0],
            cwd=root,
            env=environment,
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
        result_line = next(
            line
            for line in completed.stdout.splitlines()
            if line.startswith("result: ")
        )
        result_path = root / result_line.removeprefix("result: ")
        result_paths.append(result_path)
        # The producer has exited; this independent interpreter reads its saved run.
        verification = subprocess.run(
            (sys.executable, "-c", _POLICY_VERIFY_PROGRAM, str(root), str(result_path)),
            cwd=root,
            env=environment,
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
        record = json.loads(verification.stdout)
        assert record["policy"] == mode
        assert record["controls"]["deterministic_algorithms"] == (
            mode == "reproducible"
        )
        assert record["controls"]["autocast_enabled"] is False
        records.append(record)
    if mode == "reproducible":
        assert records[0]["run_id"] != records[1]["run_id"]
        assert records[0]["model_sha256"] == records[1]["model_sha256"]
    if mode == "custom":
        assert records[-1]["controls"]["torch_intraop_threads"] == 2
    # Corrupt the managed payload returned by the resolver.
    Path(records[-1]["model_path"]).write_bytes(b"changed model\n")
    rejected = subprocess.run(
        (
            sys.executable,
            "-c",
            _POLICY_VERIFY_PROGRAM,
            str(root),
            str(result_paths[-1]),
        ),
        cwd=root,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert rejected.returncode != 0
    assert "VerificationError" in rejected.stderr


def test_read_source_discovers_from_nested_directory(
    policy_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Find the containing workspace without a caller-supplied root."""
    expected = read_source(policy_workspace)
    monkeypatch.chdir(policy_workspace / "examples")
    assert read_source() == expected


@pytest.mark.documentation(
    ("docs/how-to/metrics-and-benchmarks.md", "python", (0, 1, 6, 7)),
)
@pytest.mark.usefixtures("metric_workspace")
def test_documented_metrics_compute_and_persist_values(tmp_path: Path) -> None:
    """Run the printed metric implementations through their recording handles."""
    blocks = python_blocks(Path("docs/how-to/metrics-and-benchmarks.md").read_text())
    namespace = {}
    for block in blocks:
        if (
            "def training_mse(" in block
            or "class MeanAbsoluteError(" in block
            or "class DistanceConfig(" in block
        ):
            exec(compile(block, "<documented metric>", "exec"), namespace)
    config = namespace["MetricConfig"]()
    path = tmp_path / "measurements.jsonl"
    sink = MeasurementSink(
        path,
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
        attempt_id=1,
        stage_id="train",
        metric_id="training_mse",
    )
    mse = MetricHandle(namespace["training_mse"], sink, _MetricInputs(config=config))
    namespace["context"] = StageContext(
        config=config,
        inputs={},
        outputs={},
        metrics={namespace["training_mse"]: mse},
        numpy_generators={},
    )
    exec(compile(blocks[1], "documented_evaluate_call", "exec"), namespace)
    result = namespace["result"]
    assert result.ref == namespace["ref"]
    assert result.value == public_metrics.load(result.ref).value == 2.5
    saved = json.loads(path.read_text())
    assert saved["fields"] == [["value", 0x4004000000000000]]
    assert (saved["producer"]["epoch"], saved["producer"]["step"]) == (1, 1)
    for predictions, targets in [((), ()), ((1.0,), (1.0, 2.0))]:
        with pytest.raises(ValueError):
            mse.evaluate(predictions, targets)
    assert len(path.read_text().splitlines()) == 1

    mae_sink = MeasurementSink(
        tmp_path / "mae.jsonl",
        run_id=sink.run_id,
        attempt_id=1,
        stage_id="train",
        metric_id="mean_absolute_error",
    )
    mae = MetricHandle(
        namespace["MeanAbsoluteError"], mae_sink, _MetricInputs(config=config)
    )
    with pytest.raises(ValueError, match="at least one observation"):
        mae.evaluate()
    mae.update(1.0, 2.0)
    mae.update(3.0, 5.0)
    assert mae.evaluate(step=2).value == 1.5
    mae.update(5.0, 5.0)
    assert mae.evaluate(step=3).value == 1.0
    assert len(mae_sink.path.read_text().splitlines()) == 2

    for order, expected in [(1, 7.0), (2, 5.0)]:
        settings = namespace["DistanceConfig"](order=order)
        assert (
            namespace["vector_distance"]((0.0, 0.0), (3.0, 4.0), config=settings)
            == expected
        )
        with pytest.raises(ValueError):
            namespace["vector_distance"]((0.0,), (3.0, 4.0), config=settings)
    with pytest.raises(ValueError):
        namespace["DistanceConfig"](order=0)
