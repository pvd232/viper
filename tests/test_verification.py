"""Focused tests for cross-record, file-identity, and lineage verification."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from collections.abc import Mapping
from contextlib import closing, nullcontext
from datetime import UTC, datetime
from fractions import Fraction
from io import BytesIO
from itertools import permutations, product
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import torch
import yaml
from pydantic import HttpUrl, TypeAdapter, ValidationError

from tests.fixtures import (
    DEFAULT_ARTIFACT_LOADER_SOURCE,
    SyntheticSourceReader,
    artifact_loader_ref,
    config_type_ref,
    config_type_source,
    http_policy,
    http_request,
    metric_source,
    metric_spec,
    python_environment,
    reproducibility,
    resume_state,
    stage_implementation_ref,
    startup_receipt,
    verification_policy,
)
from tests.git_repository import run_git
from viper import (
    _methods,
    _metric_records,
    _rational_spec,
    _registered,
    config,
    keys,
    metrics,
    publication,
)
from viper import _subprocess as subprocess
from viper import ontology as o
from viper._batch_publication import _complete, _start
from viper._measurement import metric_evidence
from viper._metric_call import SpecificationObservation
from viper._ontology import Recording
from viper._schema import NonEmptyStr
from viper._source import RunFetcher
from viper._verification.attempt import (
    _verify_measurement_stream,
    _verify_stage_dependencies,
    require_stage_measurements,
    verify_attempt_files,
)
from viper._verification.plan import (
    verify_config_type_references,
    verify_run_plan_relationships,
    verify_run_spec,
    verify_stage_plan,
    verify_workspace_sources,
)
from viper._verification.storage import (
    RecordResolver,
    fetch_git_file_bytes,
    load_verified_artifact,
    read_resolved_file,
    read_snapshot_file,
)
from viper.artifact_values import (
    ArtifactPointer,
    ResolvedSingleFileArtifact,
    StageArtifactRef,
)
from viper.benchmark import (
    BenchmarkSpec,
    MetricCriterion,
)
from viper.evidence import (
    VerificationError,
    VerificationPolicy,
    VerifiedArtifact,
    VerifiedProducerRun,
    VerifiedSnapshotFile,
)
from viper.experiments import (
    ExperimentSpec,
    VariantSpec,
    stage_config_sha256,
)
from viper.ids import InputName
from viper.inputs import (
    InputRef,
    ResolvedProducerInputRef,
    StoredInputRef,
)
from viper.metrics import MetricObjectiveSpec, MetricSpec
from viper.outputs import OutputSpec
from viper.randomness import JaxKeyState
from viper.references import (
    CallableRef,
    GitFileRef,
    GitSource,
    HuggingFaceStageResultSnapshotRef,
    InvocationFile,
    PlanFile,
    PointerFile,
    ResolvedFileRef,
    RunFile,
    SnapshotFileRef,
    StageResultRef,
    StoredFile,
    is_huggingface_file,
)
from viper.repository import RootError, read_local_git_source, read_source
from viper.reuse import ExecutedStageCompletion, ReusedStageCompletion
from viper.roles import DataRole
from viper.runs import (
    AttemptFailure,
    AttemptFile,
    JournalFile,
    RunAttempt,
    RunPlan,
    RunResult,
    RunStageRef,
)
from viper.runtime import (
    CPUContext,
    ExecutionContext,
    GCEEnvSpec,
    GCEHostContext,
    GCEProvisioningRef,
    NativeLibraryContext,
    NativeThreadPoolContext,
    NumericalRuntimeContext,
    ReproducibilitySpec,
    ResolvedGCEEnv,
)
from viper.serialization import document_digest, semantic_document_digest
from viper.stages import (
    ComputationApplicationUnion,
    ComputationResult,
    DownloadApplication,
    DownloadResult,
    EvalApplication,
    StageApplicationUnion,
    StageContextBinding,
    StageInvocationReceipt,
    TrainApplication,
    _BuildOrDiagnosticApplication,
)
from viper.storage import ArtifactStore
from viper.verification import (
    VerificationSession,
    _ProofWalk,
    _verify_pointer_producer_structure,
    _verify_producer_inputs,
    verify_pointer_producer,
    verify_producer_artifact,
    verify_stored_input_selections,
)
from viper.workspace import stored_input_path

GIT_COMMIT = "a" * 40
PLAN_COMMIT = "b" * 40
SNAPSHOT_COMMIT = "c" * 40
SHA_A = "a" * 64
REPOSITORY = HttpUrl("https://github.com/example/viper-project")
HF_REPOSITORY: NonEmptyStr = "example/viper-runs"
RUN_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
RUN_ROOT = f"experiments/e001_strand/runs/baseline/{RUN_ID}"
YAML_ADAPTER = TypeAdapter(Any)
INSTRUCTION_SET: NonEmptyStr = "avx2"
POLICY = verification_policy(REPOSITORY)
ATTEMPT_JOURNAL_RAW = (
    b'{"sequence":1,"state":"allocated",'
    b'"recorded_at":"2026-08-21T12:00:00Z",'
    b'"event":"attempt allocated","details":{}}\n'
    b'{"sequence":2,"state":"terminal",'
    b'"recorded_at":"2026-08-21T12:59:00Z",'
    b'"event":"attempt terminal","details":{}}\n'
)


def attempt_journal(attempt_id: int) -> JournalFile:
    """Build one exact synthetic journal reference for an attempt fixture."""
    return JournalFile.at(
        sha256=sha256(ATTEMPT_JOURNAL_RAW),
        bytes=len(ATTEMPT_JOURNAL_RAW),
        stored_at=git_file(f"{RUN_ROOT}/attempts/{attempt_id}/journal.jsonl"),
    )


def attempt_reference(attempt: RunAttempt) -> tuple[AttemptFile, bytes]:
    """Serialize one attempt and return its immutable fixture reference."""
    raw = yaml_bytes(attempt)
    return (
        AttemptFile.at(
            sha256=sha256(raw),
            bytes=len(raw),
            stored_at=StoredFile(
                snapshot=HuggingFaceStageResultSnapshotRef(
                    repository=HF_REPOSITORY,
                    commit=SNAPSHOT_COMMIT,
                    repo_type="dataset",
                ),
                path=f"{RUN_ROOT}/attempts/{attempt.attempt_id}/resolved.yaml",
            ),
        ),
        raw,
    )


def loader_path(name: str) -> str:
    """Return one exact user-repository artifact-loader path."""
    return f"project/loaders/{name}.py"


def loader_ref(
    name: str,
    raw: bytes = DEFAULT_ARTIFACT_LOADER_SOURCE,
) -> CallableRef:
    """Return one exact user-repository artifact-loader reference."""
    return artifact_loader_ref(loader_path(name), raw)


def yaml_bytes(value: Any) -> bytes:
    """Serialize one value as YAML bytes."""
    data = YAML_ADAPTER.dump_python(value, mode="json")
    data_s = yaml.safe_dump(data, sort_keys=True)
    assert isinstance(data_s, str)
    return data_s.encode("utf-8")


def sha256(raw: bytes) -> str:
    """Return the SHA-256 digest of exact bytes."""
    return hashlib.sha256(raw).hexdigest()


def git_file(path: str, *, commit: str = GIT_COMMIT) -> GitFileRef:
    """Build one immutable Git file reference."""
    return GitFileRef(
        repository=REPOSITORY,
        commit=commit,
        path=path,
    )


def artifact_pointer(path: str) -> GitFileRef:
    """Build one canonical promoted-artifact pointer reference."""
    output_name = Path(path).parent.name
    return GitFileRef(
        repository=REPOSITORY,
        commit=GIT_COMMIT,
        path=f".viper/pointers/{SHA_A}/download/{output_name}.pointer.yaml",
    )


def environment() -> GCEEnvSpec:
    """Build the shared requested GCE environment."""
    return GCEEnvSpec(
        kind="gce",
        provisioning=GCEProvisioningRef(
            kind="boot_image",
            project="viper-project",
            name="viper-image",
            id="123456",
        ),
        machine_type="n2-standard-8",
        compute="cpu",
        lockfile=git_file("uv.lock"),
        python_env=python_environment(),
    )


def execution_context(seed: int = 42) -> ExecutionContext:
    """Build the runtime context observed by one stage."""
    return ExecutionContext(
        host=GCEHostContext(
            provider="gce",
            project_id="viper-project",
            provisioning=GCEProvisioningRef(
                kind="boot_image",
                project="viper-project",
                name="viper-image",
                id="123456",
            ),
            machine_type="n2-standard-8",
            zone="us-central1-a",
            guest_os_name="debian",
            guest_os_version="12",
            kernel_release="6.1",
        ),
        cpu=CPUContext(
            architecture="x86_64",
            model="Intel Cascade Lake",
            instruction_features=("avx2",),
        ),
        backend="cpu",
        numerical_runtime=NumericalRuntimeContext(
            python_version="3.12.4",
            pytorch_version="2.7.1",
            numpy_version="2.2.6",
            blas=NativeLibraryContext(implementation="openblas", version="0.3.29"),
            lapack=NativeLibraryContext(implementation="openblas", version="0.3.29"),
            native_thread_pools=(
                NativeThreadPoolContext(
                    implementation="openblas",
                    version="0.3.29",
                    threads=1,
                ),
            ),
        ),
    )


def resolved_git(raw: bytes, path: str) -> ResolvedFileRef[GitFileRef]:
    """Bind exact bytes to their immutable Git location."""
    return ResolvedFileRef[GitFileRef](
        sha256=sha256(raw),
        bytes=len(raw),
        stored_at=git_file(path),
    )


def resolved_pointer(path: str) -> PointerFile:
    """Build one resolved artifact-pointer reference."""
    raw = b"pointer"
    return PointerFile.at(
        sha256=sha256(raw),
        bytes=len(raw),
        stored_at=artifact_pointer(path),
    )


def snapshot(*, commit: str = SNAPSHOT_COMMIT) -> HuggingFaceStageResultSnapshotRef:
    """Build one immutable stage-result snapshot reference."""
    return HuggingFaceStageResultSnapshotRef(
        repository=HF_REPOSITORY,
        commit=commit,
        repo_type="dataset",
    )


def run_spec(
    stage_specs: list[tuple[str, object]],
    *,
    estimator_stage: str = "train",
    estimator_artifact: str = keys.MODEL,
) -> tuple[RunPlan, dict[str, bytes]]:
    """Build a run plan and the stage-spec files it identifies."""
    documents: dict[str, bytes] = {}
    stage_refs = []

    for stage_id, spec in stage_specs:
        path = f"{RUN_ROOT}/stages/{stage_id}/spec.yaml"
        raw = yaml_bytes(spec)
        documents[path] = raw
        stage_refs.append(
            RunStageRef(
                stage_id=stage_id,
                spec=path,
                sha256=sha256(raw),
                bytes=len(raw),
            )
        )
        if isinstance(spec, TrainApplication):
            documents[str(spec.implementation.path)] = b"def fit(context):\n    pass\n"
        elif isinstance(spec, _BuildOrDiagnosticApplication) and spec.kind == "build":
            documents[str(spec.implementation.path)] = (
                b"def build_prior(context):\n    pass\n"
            )

    run = RunPlan(
        run_id=RUN_ID,
        experiment_id="e001_strand",
        variant_id="baseline",
        replicate_id="replicate_01",
        seed=42,
        source=GitSource(repository=REPOSITORY, commit=GIT_COMMIT),
        env=environment(),
        reproducibility=reproducibility(),
        execution_policy="custom",
        stages=tuple(stage_refs),
        estimator=StageArtifactRef(
            stage_id=estimator_stage,
            artifact_name=estimator_artifact,
        ),
    )
    return run, documents


def train_spec(*, future_prior: bool = False) -> TrainApplication:
    """Build a valid training-stage request."""
    inputs: dict[InputName, InputRef] = {}
    if future_prior:
        inputs["prior"] = StageArtifactRef(
            stage_id="build",
            artifact_name="prior",
        )
    else:
        inputs["training_dataset"] = StoredInputRef(
            kind="stored",
            pointer=resolved_pointer("inputs/datasets/replogle/current.pointer.yaml"),
            path="inputs/datasets/replogle/dataset.h5ad",
            data_role=DataRole.TRAIN,
        )

    return TrainApplication(
        metric_ids=("training_loss",),
        objective=MetricObjectiveSpec(
            metric_id="training_loss",
            direction="min",
        ),
        implementation=stage_implementation_ref(
            "project/training/fit.py",
            b"def fit(context):\n    pass\n",
            symbol="fit",
        ),
        config_type=config_type_ref("train"),
        inputs=inputs,
        config=config.TrainConfig.model_validate(
            {"epochs": 10, "batch_size": 64, "learning_rate": 0.001}
        ),
        outputs={  # pyright: ignore[reportArgumentType]
            keys.MODEL: OutputSpec(
                kind="file",
                path=(f"{RUN_ROOT}/artifacts/train/model/parameters.safetensors"),
                relative_path="parameters.safetensors",
                loader=loader_ref("parameters"),
                data_role=DataRole.TRAIN,
            ),
            keys.RESUME_STATE: OutputSpec(
                kind="file",
                path=f"{RUN_ROOT}/artifacts/train/resume_state/resume_state.pt",
                relative_path="resume_state.pt",
                loader=loader_ref("resume_state"),
                data_role=DataRole.TRAIN,
            ),
        },
    )


def build_spec() -> _BuildOrDiagnosticApplication:
    """Build a valid prior-construction request."""
    return _BuildOrDiagnosticApplication(
        kind="build",
        implementation=stage_implementation_ref(
            "domain/prior_builder.py",
            b"def build_prior(context):\n    pass\n",
            symbol="build_prior",
        ),
        config_type=config_type_ref("build"),
        inputs={
            "depmap": StoredInputRef(
                kind="stored",
                pointer=resolved_pointer("inputs/priors/depmap/current.pointer.yaml"),
                path="inputs/priors/depmap/prior.parquet",
                data_role=DataRole.TRAIN,
            )
        },
        config=config.BuildConfig(),
        outputs={  # pyright: ignore[reportArgumentType]
            "prior": OutputSpec(
                kind="file",
                path=f"{RUN_ROOT}/artifacts/build/prior/prior.pt",
                relative_path="prior.pt",
                loader=loader_ref("prior"),
                data_role=DataRole.TRAIN,
            )
        },
    )


def resolved_environment(lock_raw: bytes) -> ResolvedGCEEnv:
    """Bind the requested environment to its immutable machine image and lockfile."""
    return ResolvedGCEEnv(
        kind="gce",
        provisioning=GCEProvisioningRef(
            kind="boot_image",
            project="viper-project",
            name="viper-image",
            id="123456",
        ),
        machine_type="n2-standard-8",
        compute="cpu",
        lockfile=resolved_git(lock_raw, "uv.lock"),
        python_env=python_environment(),
    )


def invocation_evidence(
    run: RunPlan,
    stage_id: str,
    stage: TrainApplication | _BuildOrDiagnosticApplication,
    *,
    inputs: dict[str, str],
    started_at: datetime,
    completed_at: datetime,
) -> tuple[InvocationFile, bytes]:
    """Build one invocation receipt and its immutable reference."""
    inputs = {
        name: stored_input_path(
            run_id=run.run_id,
            attempt_id=1,
            stage_id=stage_id,
            input_name=name,
            declared_path=path,
        )
        if isinstance(stage.inputs[name], StoredInputRef)
        else path
        for name, path in inputs.items()
    }
    binding = StageContextBinding(
        run_id=run.run_id,
        attempt_id=1,
        stage_id=stage_id,
        config_type=stage.config_type,
        config_digest=document_digest(stage.config),
        inputs=inputs,
        outputs={name: output.path for name, output in stage.outputs.items()},
        metric_ids=stage.metric_ids,
        numpy_generator_names=tuple(
            sorted(run.reproducibility.numpy_randomness.generators)
        ),
    )
    receipt = StageInvocationReceipt(
        implementation=stage.implementation,
        context=binding,
        context_digest=semantic_document_digest(binding),
        started_at=started_at,
        completed_at=completed_at,
        outcome="succeeded",
    )
    raw = yaml_bytes(receipt)
    path = f"{RUN_ROOT}/attempts/1/invocations/{stage_id}.yaml"
    reference = InvocationFile.at(
        sha256=sha256(raw),
        bytes=len(raw),
        stored_at=StoredFile(
            snapshot=HuggingFaceStageResultSnapshotRef(
                repository=HF_REPOSITORY, commit=SNAPSHOT_COMMIT, repo_type="dataset"
            ),
            path=path,
        ),
    )
    return reference, raw


class FileVerificationTests(unittest.TestCase):
    """Verify byte identity, artifact loading, and resume records."""

    def test_artifact_loader_receives_read_only_file(self) -> None:
        """Verify that artifact loaders receive immutable file values."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        content = b"model parameters"
        store = ArtifactStore(root)
        reference = store.resolved_files({"original.bin": content})[0]
        reader = RunFetcher(root, store, "")
        self.addCleanup(reader.close)
        with unittest.mock.patch(
            "hashlib.file_digest", wraps=hashlib.file_digest
        ) as hashes:
            original = reader.path(reference)
        self.assertEqual(hashes.call_count, 1)
        status = original.stat()
        loader_raw = (
            b"import os\n"
            b"def load(path):\n"
            b"    assert not hasattr(path, '__fspath__')\n"
            b"    with path.open() as stream:\n"
            b"        assert not stream.writable()\n"
            b"        status = os.fstat(stream.fileno())\n"
            + f"        assert status.st_dev == {status.st_dev}\n".encode()
            + f"        assert status.st_ino == {status.st_ino}\n".encode()
            + b"        try:\n"
            + b"            stream.write(b'x')\n"
            + b"        except OSError:\n"
            + b"            pass\n"
            + b"        else:\n"
            + b"            raise AssertionError('writable artifact')\n"
            + b"    return path.read_bytes()\n"
        )
        base = train_spec()
        outputs = dict(base.outputs)
        outputs[keys.MODEL] = outputs[keys.MODEL].model_copy(
            update={"loader": loader_ref("parameters", loader_raw)}
        )
        spec = base.model_copy(
            update={
                "metric_ids": ("training_loss",),
                "outputs": outputs,
            }
        )
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[keys.MODEL]
        resolved = ResolvedSingleFileArtifact(
            relative_path=declaration.relative_path,
            file=SnapshotFileRef(
                path=str(declaration.path),
                sha256=sha256(content),
                bytes=len(content),
            ),
        )
        verified = VerifiedArtifact(
            artifact=resolved,
            data_role=declaration.data_role,
            files=(
                VerifiedSnapshotFile(
                    reference=resolved.file,
                    local_path=original,
                ),
            ),
        )

        with (
            unittest.mock.patch.object(
                reader, "read_executable_source", return_value=loader_raw
            ),
            unittest.mock.patch(
                "hashlib.file_digest", wraps=hashlib.file_digest
            ) as hashes,
        ):
            validation = load_verified_artifact(
                run,
                declaration,
                keys.MODEL,
                verified,
                policy=POLICY,
                fetcher=reader,
            )
        self.assertEqual(hashes.call_count, 0)

        self.assertEqual(validation, "artifact.loadability")
        self.assertEqual(original.read_bytes(), content)

        with (
            unittest.mock.patch(
                "viper._verification.storage.fetch_git_file_bytes",
                side_effect=VerificationError("Git unavailable"),
            ),
            self.assertRaisesRegex(VerificationError, "Git unavailable"),
        ):
            load_verified_artifact(
                run,
                declaration,
                keys.MODEL,
                verified,
                policy=POLICY,
                fetcher=lambda _: loader_raw,
            )

    def test_plain_file_checks_content_without_a_worker(self) -> None:
        """Check both in-memory and local files, including same-length changes."""
        spec = train_spec()
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[keys.MODEL].model_copy(update={"loader": None})
        content = b"abcd"
        saved = SnapshotFileRef(
            path=str(declaration.path), sha256=sha256(content), bytes=len(content)
        )
        resolved = ResolvedSingleFileArtifact(
            relative_path=declaration.relative_path, file=saved
        )

        def check(file: VerifiedSnapshotFile) -> None:
            verified = VerifiedArtifact(
                artifact=resolved, data_role=declaration.data_role, files=(file,)
            )
            result = load_verified_artifact(
                run, declaration, keys.MODEL, verified, policy=POLICY
            )
            self.assertEqual(result, "artifact.loadability")

        with (
            tempfile.TemporaryDirectory() as directory,
            unittest.mock.patch(
                "viper._verification.storage.execute_artifact_loader"
            ) as worker,
        ):
            path = Path(directory) / "renamed.bin"
            path.write_bytes(content)
            check(VerifiedSnapshotFile(reference=saved, content=content))
            check(VerifiedSnapshotFile(reference=saved, local_path=path))
            path.write_bytes(b"abce")
            with self.assertRaises(VerificationError):
                check(VerifiedSnapshotFile(reference=saved, local_path=path))
            with self.assertRaises(VerificationError):
                check(VerifiedSnapshotFile(reference=saved, content=b"abce"))
            worker.assert_not_called()

    def test_artifact_loader_requires_explicit_source_trust(self) -> None:
        """Reject loader execution when the source repository is not trusted."""
        spec = train_spec()
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[keys.MODEL]
        content = b"model parameters"
        resolved = ResolvedSingleFileArtifact(
            relative_path=declaration.relative_path,
            file=SnapshotFileRef(
                path=str(declaration.path),
                sha256=sha256(content),
                bytes=len(content),
            ),
        )
        verified = VerifiedArtifact(
            artifact=resolved,
            data_role=declaration.data_role,
            files=(
                VerifiedSnapshotFile(
                    reference=resolved.file,
                    content=content,
                ),
            ),
        )

        with self.assertRaisesRegex(VerificationError, "explicitly trusted"):
            load_verified_artifact(
                run,
                declaration,
                keys.MODEL,
                verified,
                policy=VerificationPolicy(trusted_source_repositories=frozenset()),
                fetcher=lambda _: b"def load(path): return path.read_bytes()\n",
            )

    def test_artifact_loader_rejects_same_length_source_tampering(self) -> None:
        """Reject loader bytes whose SHA-256 differs at the same byte count."""
        spec = train_spec()
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[keys.MODEL]
        content = b"model parameters"
        resolved = ResolvedSingleFileArtifact(
            relative_path=declaration.relative_path,
            file=SnapshotFileRef(
                path=str(declaration.path),
                sha256=sha256(content),
                bytes=len(content),
            ),
        )
        verified = VerifiedArtifact(
            artifact=resolved,
            data_role=declaration.data_role,
            files=(VerifiedSnapshotFile(reference=resolved.file, content=content),),
        )
        tampered = bytearray(DEFAULT_ARTIFACT_LOADER_SOURCE)
        tampered[-2] = ord(" ")

        with self.assertRaisesRegex(VerificationError, "loader SHA-256 differs"):
            load_verified_artifact(
                run,
                declaration,
                keys.MODEL,
                verified,
                policy=POLICY,
                fetcher=SyntheticSourceReader(lambda _: bytes(tampered)),
            )

    def test_artifact_loader_failure_rejects_loadability(self) -> None:
        """Reject a verified representation that its frozen loader cannot load."""
        loader_raw = b"def load(path):\n    raise ValueError('broken')\n"
        base = train_spec()
        outputs = dict(base.outputs)
        outputs[keys.MODEL] = outputs[keys.MODEL].model_copy(
            update={"loader": loader_ref("parameters", loader_raw)}
        )
        spec = base.model_copy(update={"outputs": outputs})
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[keys.MODEL]
        content = b"model parameters"
        resolved = ResolvedSingleFileArtifact(
            relative_path=declaration.relative_path,
            file=SnapshotFileRef(
                path=str(declaration.path),
                sha256=sha256(content),
                bytes=len(content),
            ),
        )
        verified = VerifiedArtifact(
            artifact=resolved,
            data_role=declaration.data_role,
            files=(VerifiedSnapshotFile(reference=resolved.file, content=content),),
        )

        with self.assertRaisesRegex(VerificationError, "artifact.loadability"):
            load_verified_artifact(
                run,
                declaration,
                keys.MODEL,
                verified,
                policy=POLICY,
                fetcher=SyntheticSourceReader(lambda _: loader_raw),
            )

    def test_resume_state_requires_the_reserved_value_schema(self) -> None:
        """Reject a loadable resume_state value outside the reserved schema."""
        loader_raw = b"def load(path):\n    return {}\n"
        base = train_spec()
        outputs = dict(base.outputs)
        outputs[keys.RESUME_STATE] = outputs[keys.RESUME_STATE].model_copy(
            update={"loader": loader_ref("resume_state", loader_raw)}
        )
        spec = base.model_copy(update={"outputs": outputs})
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[keys.RESUME_STATE]
        content = b"resume state"
        resolved = ResolvedSingleFileArtifact(
            relative_path=declaration.relative_path,
            file=SnapshotFileRef(
                path=str(declaration.path),
                sha256=sha256(content),
                bytes=len(content),
            ),
        )
        verified = VerifiedArtifact(
            artifact=resolved,
            data_role=declaration.data_role,
            files=(VerifiedSnapshotFile(reference=resolved.file, content=content),),
        )

        with self.assertRaisesRegex(
            VerificationError,
            "artifact.semantic.resume_state: loaded value is invalid",
        ):
            load_verified_artifact(
                run,
                declaration,
                keys.RESUME_STATE,
                verified,
                policy=POLICY,
                fetcher=SyntheticSourceReader(lambda _: loader_raw),
            )

    def test_resume_state_loader_accepts_numpy_sampling_counters(self) -> None:
        """Load a frozen weights-only callable over NumPy-backed resume bytes."""
        loader_raw = (
            b"import torch\n"
            b"def load(path):\n"
            b"    with path.open() as stream:\n"
            b"        return torch.load(stream, map_location='cpu', "
            b"weights_only=True)\n"
        )
        base = train_spec()
        outputs = dict(base.outputs)
        outputs[keys.RESUME_STATE] = outputs[keys.RESUME_STATE].model_copy(
            update={"loader": loader_ref("resume_state", loader_raw)}
        )
        spec = base.model_copy(update={"outputs": outputs})
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[keys.RESUME_STATE]
        saved = resume_state()
        assert saved.dataloader is not None
        saved.dataloader.state_dict["pool_seen"] = np.array([1, 0], dtype=np.int32)
        buffer = BytesIO()
        torch.save(saved.model_dump(mode="python"), buffer)
        content = buffer.getvalue()
        resolved = ResolvedSingleFileArtifact(
            relative_path=declaration.relative_path,
            file=SnapshotFileRef(
                path=str(declaration.path),
                sha256=sha256(content),
                bytes=len(content),
            ),
        )
        verified = VerifiedArtifact(
            artifact=resolved,
            data_role=declaration.data_role,
            files=(VerifiedSnapshotFile(reference=resolved.file, content=content),),
        )
        validation = load_verified_artifact(
            run,
            declaration,
            keys.RESUME_STATE,
            verified,
            policy=POLICY,
            fetcher=SyntheticSourceReader(lambda _: loader_raw),
        )
        self.assertEqual(validation, "artifact.semantic.resume_state")

    def test_resume_state_must_match_run_dataloader(self) -> None:
        """Verify that resume state must match run dataloader."""
        spec = train_spec()
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[keys.RESUME_STATE]
        content = b"resume state"

        resolved = ResolvedSingleFileArtifact(
            relative_path=declaration.relative_path,
            file=SnapshotFileRef(
                path=str(declaration.path),
                sha256=sha256(content),
                bytes=len(content),
            ),
        )
        verified = VerifiedArtifact(
            artifact=resolved,
            data_role=declaration.data_role,
            files=(
                VerifiedSnapshotFile(
                    reference=resolved.file,
                    content=content,
                ),
            ),
        )

        resume_value = resume_state(
            workers=2,
            prefetch_factor=2,
        ).model_dump(mode="python")
        loader_raw = (f"def load(path):\n    return {resume_value!r}\n").encode()
        declaration = declaration.model_copy(
            update={"loader": loader_ref("resume_state", loader_raw)}
        )

        with self.assertRaisesRegex(
            VerificationError,
            "artifact.semantic.resume_state: DataLoader configuration differs",
        ):
            load_verified_artifact(
                run,
                declaration,
                keys.RESUME_STATE,
                verified,
                policy=POLICY,
                fetcher=SyntheticSourceReader(lambda _: loader_raw),
            )

    def test_resume_state_must_match_run_randomness_controls(self) -> None:
        """Match the saved generator and key identities to the run."""
        spec = train_spec()
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[keys.RESUME_STATE]
        content = b"resume state"
        resolved = ResolvedSingleFileArtifact(
            relative_path=declaration.relative_path,
            file=SnapshotFileRef(
                path=str(declaration.path),
                sha256=sha256(content),
                bytes=len(content),
            ),
        )
        verified = VerifiedArtifact(
            artifact=resolved,
            data_role=declaration.data_role,
            files=(
                VerifiedSnapshotFile(
                    reference=resolved.file,
                    content=content,
                ),
            ),
        )
        baseline = resume_state()
        rng = baseline.main_process_rng
        mismatches = (
            (
                "artifact.semantic.resume_state: NumPy generator names differ",
                run,
                rng.model_copy(update={"numpy_generators": {}}),
            ),
            (
                "artifact.semantic.resume_state: legacy NumPy state differs",
                run,
                rng.model_copy(update={"numpy_legacy": None}),
            ),
            (
                "artifact.semantic.resume_state: JAX keys differ",
                run,
                rng.model_copy(
                    update={
                        "jax_keys": {
                            "training": JaxKeyState(
                                implementation="threefry2x32", words=(0, 7)
                            )
                        }
                    }
                ),
            ),
            (
                "artifact.semantic.resume_state: JAX keys differ",
                run.model_copy(
                    update={
                        "reproducibility": run.reproducibility.model_copy(
                            update={"jax_keys": {"training": "threefry2x32"}}
                        )
                    }
                ),
                rng,
            ),
            (
                "artifact.semantic.resume_state: JAX keys differ",
                run.model_copy(
                    update={
                        "reproducibility": run.reproducibility.model_copy(
                            update={"jax_keys": {"training": "threefry2x32"}}
                        )
                    }
                ),
                rng.model_copy(
                    update={
                        "jax_keys": {
                            "training": JaxKeyState(
                                implementation="rbg", words=(0, 7, 0, 7)
                            )
                        }
                    }
                ),
            ),
        )

        for message, selected_run, mismatched_rng in mismatches:
            with self.subTest(message=message):
                mismatched = baseline.model_copy(
                    update={"main_process_rng": mismatched_rng}
                )
                value = mismatched.model_dump(mode="python")
                loader_raw = (f"def load(path):\n    return {value!r}\n").encode()
                declaration = spec.outputs[keys.RESUME_STATE].model_copy(
                    update={"loader": loader_ref("resume_state", loader_raw)}
                )

                with self.assertRaisesRegex(VerificationError, message):
                    load_verified_artifact(
                        selected_run,
                        declaration,
                        keys.RESUME_STATE,
                        verified,
                        policy=POLICY,
                        fetcher=SyntheticSourceReader(lambda _: loader_raw),
                    )

    def test_git_retrieval_supports_sha256_repositories(self) -> None:
        """Verify that git retrieval supports sha256 repositories."""
        with tempfile.TemporaryDirectory() as directory:
            repository = Path(directory) / "source"
            subprocess.run(
                ("git", "init", "--quiet", "--object-format=sha256", repository),
                check=True,
            )
            subprocess.run(
                ("git", "-C", repository, "config", "user.name", "Test Author"),
                check=True,
            )
            subprocess.run(
                (
                    "git",
                    "-C",
                    repository,
                    "config",
                    "user.email",
                    "test@example.com",
                ),
                check=True,
            )
            expected = b"sha256 repository file\n"
            (repository / "record.txt").write_bytes(expected)
            subprocess.run(
                ("git", "-C", repository, "add", "record.txt"),
                check=True,
            )
            subprocess.run(
                ("git", "-C", repository, "commit", "--quiet", "-m", "record"),
                check=True,
            )
            commit = subprocess.run(
                ("git", "-C", repository, "rev-parse", "HEAD"),
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            location = GitFileRef.model_construct(
                kind="git",
                repository=repository.as_uri(),
                commit=commit,
                path="record.txt",
            )

            checkout = Path(directory) / "cached-checkout"
            self.assertEqual(
                fetch_git_file_bytes(location, checkout=checkout), expected
            )
            subprocess.run(
                ("git", "-C", checkout, "remote", "remove", "origin"),
                check=True,
            )
            (checkout / ".git/FETCH_HEAD").unlink()
            self.assertEqual(
                fetch_git_file_bytes(location, checkout=checkout), expected
            )
            ssh = "git@github.com:example/viper-project.git"
            subprocess.run(
                ("git", "-C", checkout, "remote", "set-url", "origin", ssh),
                check=True,
            )
            hosted = git_file("record.txt", commit=commit)
            config_bytes = (checkout / ".git/config").read_bytes()
            self.assertEqual(fetch_git_file_bytes(hosted, checkout=checkout), expected)
            self.assertEqual((checkout / ".git/config").read_bytes(), config_bytes)
            with self.assertRaisesRegex(
                VerificationError, "checkout repository differs"
            ):
                fetch_git_file_bytes(
                    hosted.model_copy(
                        update={
                            "repository": HttpUrl("https://github.com/example/other")
                        }
                    ),
                    checkout=checkout,
                )

    def test_resolved_file_requires_matching_bytes(self) -> None:
        """Verify that resolved file requires matching bytes."""
        raw = b"exact bytes"
        reference = ResolvedFileRef(
            sha256=sha256(raw),
            bytes=len(raw),
            stored_at=git_file("records/value.bin"),
        )

        self.assertEqual(read_resolved_file(reference, fetcher=lambda _: raw), raw)

        with self.assertRaisesRegex(VerificationError, "byte-count mismatch"):
            read_resolved_file(
                reference.model_copy(update={"bytes": len(raw) + 1}),
                fetcher=lambda _: raw,
            )

    def test_snapshot_file_uses_snapshot_commit_and_exact_identity(self) -> None:
        """Verify that snapshot file uses snapshot commit and exact identity."""
        raw = b"snapshot bytes"
        reference = {
            "path": "artifacts/train/parameters.safetensors",
            "sha256": sha256(raw),
            "bytes": len(raw),
        }
        seen: list[StoredFile[HuggingFaceStageResultSnapshotRef]] = []

        def fetcher(location: object) -> bytes:
            """Return fixture bytes for one storage location."""
            assert is_huggingface_file(location)
            seen.append(location)
            return raw

        content = read_snapshot_file(
            snapshot(),
            SnapshotFileRef.model_validate(reference),
            fetcher=fetcher,
        )

        self.assertEqual(content, raw)
        self.assertEqual(seen[0].snapshot.commit, SNAPSHOT_COMMIT)


class RunAndStageVerificationTests(unittest.TestCase):
    """Verify resolved run, stage, attempt, measurement, and log relationships."""

    def test_resolved_run_spec_is_loaded_from_its_reference(self) -> None:
        """Verify that resolved run spec is loaded from its reference."""
        spec = train_spec()
        run, _ = run_spec([("train", spec)])
        raw = yaml_bytes(run)
        run_reference = PlanFile.at(
            sha256=sha256(raw),
            bytes=len(raw),
            stored_at=git_file(f"{RUN_ROOT}/spec.yaml"),
        )
        record = RunResult.model_construct(spec=run_reference)

        self.assertEqual(
            verify_run_spec(record.spec, fetcher=lambda _: raw),
            run,
        )

        with self.assertRaisesRegex(VerificationError, "SHA-256 mismatch"):
            verify_run_spec(
                run_reference.model_copy(update={"sha256": "f" * 64}),
                fetcher=lambda _: raw,
            )

        duplicate_raw = raw + b"seed: 43\n"
        duplicate_record = record.model_copy(
            update={
                "spec": run_reference.model_copy(
                    update={
                        "sha256": sha256(duplicate_raw),
                        "bytes": len(duplicate_raw),
                    }
                )
            }
        )
        with self.assertRaisesRegex(VerificationError, "not a valid RunPlan"):
            verify_run_spec(duplicate_record.spec, fetcher=lambda _: duplicate_raw)

    def test_resolved_run_spec_uses_the_source_repository(self) -> None:
        """Verify that resolved run spec uses the source repository."""
        spec = train_spec()
        run, _ = run_spec([("train", spec)])
        raw = yaml_bytes(run)
        location = git_file(f"{RUN_ROOT}/spec.yaml")
        equivalent = location.model_copy(
            update={"repository": HttpUrl(str(location.repository) + ".git")}
        )
        self.assertEqual(
            verify_run_spec(
                PlanFile.at(sha256=sha256(raw), bytes=len(raw), stored_at=equivalent),
                fetcher=lambda _: raw,
            ),
            run,
        )
        location = location.model_copy(
            update={"repository": "https://github.com/example/other"}
        )
        record = RunResult.model_construct(
            spec=PlanFile.at(
                sha256=sha256(raw),
                bytes=len(raw),
                stored_at=location,
            )
        )

        with self.assertRaisesRegex(VerificationError, "one Git repository"):
            verify_run_spec(record.spec, fetcher=lambda _: raw)

    def test_stage_plan_loads_named_future_artifact(self) -> None:
        """Verify that stage plan loads named future artifact."""
        build = build_spec()
        train = train_spec(future_prior=True)
        run, documents = run_spec([("build", build), ("train", train)])
        run_reference = PlanFile.at(
            sha256="f" * 64,
            bytes=1,
            stored_at=git_file(f"{RUN_ROOT}/spec.yaml"),
        )

        loaded = verify_stage_plan(
            run,
            run_reference,
            fetcher=lambda location: documents[location.path],
        )

        self.assertEqual(set(loaded), {"build", "train"})
        self.assertIn("prior", loaded["build"].outputs)

        outside_ref = run.stages[0].model_copy(
            update={"spec": "stages/build/spec.yaml"}
        )
        outside_run = run.model_copy(update={"stages": (outside_ref, *run.stages[1:])})
        with self.assertRaisesRegex(VerificationError, "canonical run path"):
            verify_stage_plan(
                outside_run,
                run_reference,
                fetcher=lambda location: documents[location.path],
            )

    def test_distinct_stage_snapshots_may_reuse_artifact_paths(self) -> None:
        """Verify that distinct stage snapshots may reuse artifact paths."""
        first = train_spec()
        second = train_spec()
        run, documents = run_spec([("train", first), ("train_02", second)])
        run_reference = PlanFile.at(
            sha256="f" * 64,
            bytes=1,
            stored_at=git_file(f"{RUN_ROOT}/spec.yaml"),
        )

        loaded = verify_stage_plan(
            run,
            run_reference,
            fetcher=lambda location: documents[location.path],
        )

        self.assertEqual(set(loaded), {"train", "train_02"})

    def test_consumer_rejects_colliding_same_run_input_paths(self) -> None:
        """Verify that consumer rejects colliding same run input paths."""
        first = train_spec()
        second = train_spec()
        consumer_payload = build_spec().model_dump(mode="python")
        consumer_payload["inputs"] = {
            "first_model": {
                "stage_id": "train",
                "artifact_name": keys.MODEL,
            },
            "second_model": {
                "stage_id": "train_02",
                "artifact_name": keys.MODEL,
            },
        }
        consumer = _BuildOrDiagnosticApplication.model_validate(consumer_payload)
        run, documents = run_spec(
            [("train", first), ("train_02", second), ("build", consumer)]
        )
        run_reference = PlanFile.at(
            sha256="f" * 64,
            bytes=1,
            stored_at=git_file(f"{RUN_ROOT}/spec.yaml"),
        )

        with self.assertRaisesRegex(VerificationError, "paths collide"):
            verify_stage_plan(
                run,
                run_reference,
                fetcher=lambda location: documents[location.path],
            )

    def test_resolved_stage_checks_run_controls_and_snapshot_files(self) -> None:
        """Verify that resolved stage checks run controls and snapshot files."""
        spec = train_spec()
        run, _ = run_spec([("train", spec)])
        source_raw = b"def fit(context):\n    pass\n"
        lock_raw = b"lockfile"
        model_raw = b"model parameters"
        resume_raw = b"optimizer rng sampler"

        resume_value = resume_state().model_dump(mode="python")
        loader_raw = (
            "def load(path):\n"
            "    if path.name == 'resume_state.pt':\n"
            f"        return {resume_value!r}\n"
            "    return path.read_bytes()\n"
        ).encode()
        outputs = dict(spec.outputs)
        outputs[keys.MODEL] = outputs[keys.MODEL].model_copy(
            update={"loader": loader_ref("parameters", loader_raw)}
        )
        outputs[keys.RESUME_STATE] = outputs[keys.RESUME_STATE].model_copy(
            update={"loader": loader_ref("resume_state", loader_raw)}
        )
        spec = spec.model_copy(update={"outputs": outputs})
        run, _ = run_spec([("train", spec)])

        invocation, invocation_raw = invocation_evidence(
            run,
            "train",
            spec,
            inputs={"training_dataset": "inputs/datasets/replogle/dataset.h5ad"},
            started_at=datetime(2026, 8, 21, 12, 5, tzinfo=UTC),
            completed_at=datetime(2026, 8, 21, 12, 25, tzinfo=UTC),
        )
        resolved = ComputationResult(
            kind="train",
            application=run.stages[0].resolve(git_file(f"{RUN_ROOT}/spec.yaml")),
            completion=ExecutedStageCompletion(
                source=resolved_git(source_raw, str(spec.implementation.path)),
                env=resolved_environment(lock_raw),
                execution_context=execution_context(),
                startup=startup_receipt(run),
                invocation=invocation,
                command=("python", "-m", "viper._workers.stages"),
            ),
            inputs={
                "training_dataset": ResolvedProducerInputRef(
                    producer=StageResultRef(
                        stage_id="download",
                        snapshot=snapshot(),
                        resolved_spec=SnapshotFileRef(
                            path="stages/download/resolved.yaml",
                            sha256="f" * 64,
                            bytes=1,
                        ),
                    ),
                    name="dataset",
                    pointer=resolved_pointer(
                        "inputs/datasets/replogle/current.pointer.yaml"
                    ),
                )
            },
            artifacts={
                keys.MODEL: ResolvedSingleFileArtifact(
                    kind="file",
                    relative_path=spec.outputs[keys.MODEL].relative_path,
                    file=SnapshotFileRef(
                        path=str(spec.outputs[keys.MODEL].path),
                        sha256=sha256(model_raw),
                        bytes=len(model_raw),
                    ),
                ),
                keys.RESUME_STATE: ResolvedSingleFileArtifact(
                    kind="file",
                    relative_path=spec.outputs[keys.RESUME_STATE].relative_path,
                    file=SnapshotFileRef(
                        path=str(spec.outputs[keys.RESUME_STATE].path),
                        sha256=sha256(resume_raw),
                        bytes=len(resume_raw),
                    ),
                ),
            },
            completed_at=datetime(2026, 8, 21, 12, 30, tzinfo=UTC),
        )
        resolved_raw = yaml_bytes(resolved)
        stage = StageResultRef(
            stage_id="train",
            snapshot=snapshot(),
            resolved_spec=SnapshotFileRef(
                path=f"{RUN_ROOT}/stages/train/resolved.yaml",
                sha256=sha256(resolved_raw),
                bytes=len(resolved_raw),
            ),
        )
        attempt = RunAttempt(
            attempt_id=1,
            purpose="run",
            status="succeeded",
            started_at=datetime(2026, 8, 21, 12, tzinfo=UTC),
            completed_at=datetime(2026, 8, 21, 13, tzinfo=UTC),
            resolved_stages=(stage,),
            invocations=(invocation,),
            journal=attempt_journal(1),
            measurement_files=(),
            log_files=(),
            failure=None,
        )
        attempt_ref, attempt_raw = attempt_reference(attempt)
        documents = {
            f"{RUN_ROOT}/stages/train/resolved.yaml": resolved_raw,
            str(spec.implementation.path): source_raw,
            invocation.stored_at.path: invocation_raw,
            "uv.lock": lock_raw,
            str(spec.outputs[keys.MODEL].path): model_raw,
            str(spec.outputs[keys.RESUME_STATE].path): resume_raw,
            "project/loaders/parameters.py": loader_raw,
            "project/loaders/resume_state.py": loader_raw,
            attempt_ref.stored_at.path: attempt_raw,
        }

        assert isinstance(run.reproducibility, ReproducibilitySpec)
        changed_precision = run.reproducibility.precision.model_copy(
            update={"float32_matmul_precision": "high"}
        )
        changed_controls = run.reproducibility.model_copy(
            update={"precision": changed_precision}
        )
        completion = resolved.completion
        assert isinstance(completion, ExecutedStageCompletion)
        changed_resolved = resolved.model_copy(
            update={
                "completion": completion.model_copy(
                    update={
                        "startup": completion.startup.model_copy(
                            update={"reproducibility": changed_controls}
                        )
                    }
                )
            }
        )
        changed_resolved_raw = yaml_bytes(changed_resolved)
        changed_stage = stage.model_copy(
            update={
                "resolved_spec": stage.resolved_spec.model_copy(
                    update={
                        "sha256": sha256(changed_resolved_raw),
                        "bytes": len(changed_resolved_raw),
                    }
                )
            }
        )
        changed_attempt = attempt.model_copy(
            update={"resolved_stages": (changed_stage,)}
        )
        changed_attempt_ref, changed_attempt_raw = attempt_reference(changed_attempt)
        changed_documents = dict(documents)
        changed_documents[f"{RUN_ROOT}/stages/train/resolved.yaml"] = (
            changed_resolved_raw
        )
        changed_documents[changed_attempt_ref.stored_at.path] = changed_attempt_raw

    def test_attempt_measurements_and_logs_are_verified(self) -> None:
        """Verify exact measurement and log bytes across independent snapshots."""
        spec = train_spec().model_copy(update={"metric_ids": ("training_loss",)})
        run, _ = run_spec([("train", spec)])
        measured_at = datetime(2026, 8, 21, 12, 30, tzinfo=UTC)
        measurement_raw = (
            '{"producer":{"run_id":"01ARZ3NDEKTSV4RRFFQ69G5FAV",'
            '"attempt_id":1,"stage_id":"train",'
            f'"measured_at":"{measured_at.isoformat()}"}},"fields":'
            '[["training_loss",4591870180066957722]]}\n'
        ).encode()
        log_raw = b"training complete\n"
        stage = StageResultRef(
            stage_id="train",
            snapshot=snapshot(),
            resolved_spec=SnapshotFileRef(
                path=f"{RUN_ROOT}/stages/train/resolved.yaml",
                sha256="e" * 64,
                bytes=10,
            ),
        )
        attempt = RunAttempt(
            attempt_id=1,
            purpose="run",
            status="succeeded",
            started_at=datetime(2026, 8, 21, 12, tzinfo=UTC),
            completed_at=datetime(2026, 8, 21, 13, tzinfo=UTC),
            resolved_stages=(stage,),
            invocations=(),
            journal=attempt_journal(1),
            measurement_files=(
                ResolvedFileRef(
                    sha256=sha256(measurement_raw),
                    bytes=len(measurement_raw),
                    stored_at=StoredFile(
                        snapshot=HuggingFaceStageResultSnapshotRef(
                            repository=HF_REPOSITORY,
                            commit=SNAPSHOT_COMMIT,
                            repo_type="dataset",
                        ),
                        path=f"{RUN_ROOT}/attempts/1/measurements/"
                        "train.training_loss.jsonl",
                    ),
                ),
            ),
            log_files=(
                ResolvedFileRef(
                    sha256=sha256(log_raw),
                    bytes=len(log_raw),
                    stored_at=StoredFile(
                        snapshot=HuggingFaceStageResultSnapshotRef(
                            repository=HF_REPOSITORY,
                            commit=SNAPSHOT_COMMIT,
                            repo_type="dataset",
                        ),
                        path=f"{RUN_ROOT}/attempts/1/logs/train.stdout.log",
                    ),
                ),
            ),
            failure=None,
        )
        documents = {
            f"{RUN_ROOT}/attempts/1/measurements/"
            "train.training_loss.jsonl": measurement_raw,
            f"{RUN_ROOT}/attempts/1/logs/train.stdout.log": log_raw,
        }

        measurements = verify_attempt_files(
            attempt,
            run,
            {"train": spec},
            metric_specs=(metric_spec("training_loss", "evaluation"),),
            resolved_stages={},
            fetcher=lambda location: documents[location.path],
        )

        self.assertEqual(len(measurements), 1)
        self.assertEqual(
            measurements[0].fields, (("training_loss", 4591870180066957722),)
        )
        direct = metric_spec("training_loss", "training")
        missing = attempt.model_copy(update={"measurement_files": ()})
        for status in ("succeeded", "failed"):
            with self.assertRaisesRegex(VerificationError, "at least one measurement"):
                verify_attempt_files(
                    missing.model_copy(update={"status": status}),
                    run,
                    {"train": spec},
                    metric_specs=(direct,),
                    resolved_stages={},
                    fetcher=lambda location: documents[location.path],
                )
        reused = ComputationResult.model_construct(
            completion=ReusedStageCompletion.model_construct()
        )
        self.assertEqual(
            verify_attempt_files(
                missing,
                run,
                {"train": spec},
                metric_specs=(direct,),
                resolved_stages={"train": reused},
                fetcher=lambda location: documents[location.path],
            ),
            (),
        )
        with self.assertRaisesRegex(VerificationError, "reused stage"):
            verify_attempt_files(
                attempt,
                run,
                {"train": spec},
                metric_specs=(direct,),
                resolved_stages={"train": reused},
                fetcher=lambda location: documents[location.path],
            )
        with self.assertRaisesRegex(VerificationError, "missing stage metric receipt"):
            verify_attempt_files(
                attempt,
                run,
                {"train": spec},
                metric_specs=(metric_spec("training_loss", "training"),),
                resolved_stages={},
                fetcher=lambda location: documents[location.path],
            )

        assert is_huggingface_file(attempt.log_files[0].stored_at)
        split_snapshot = attempt.model_copy(
            update={
                "log_files": (
                    attempt.log_files[0].model_copy(
                        update={
                            "stored_at": attempt.log_files[0].stored_at.model_copy(
                                update={
                                    "snapshot": attempt.log_files[
                                        0
                                    ].stored_at.snapshot.model_copy(
                                        update={"commit": "d" * 40}
                                    )
                                }
                            )
                        }
                    ),
                )
            }
        )
        self.assertEqual(
            verify_attempt_files(
                split_snapshot,
                run,
                {"train": spec},
                metric_specs=(metric_spec("training_loss", "evaluation"),),
                resolved_stages={},
                fetcher=lambda location: documents[location.path],
            ),
            measurements,
        )

    def test_direct_eval_measurements_are_singular(self) -> None:
        """Check each declaration independently at stage exit and attempt replay."""
        stage = EvalApplication.model_construct(metric_ids=("loss", "score"))
        for count in (0, 2):
            with self.assertRaisesRegex(VerificationError, "exactly one.*score"):
                require_stage_measurements(
                    "evaluate", stage, {"loss": 1, "score": count}
                )
        require_stage_measurements("evaluate", stage, {"loss": 1, "score": 1})
        require_stage_measurements("train", train_spec(), {"training_loss": 2})

    def test_failed_attempt_may_retain_log_for_interrupted_stage(self) -> None:
        """Verify that failed attempt may retain log for interrupted stage."""
        spec = train_spec().model_copy(update={"metric_ids": ("training_loss",)})
        run, _ = run_spec([("train", spec)])
        log_raw = b"training failed\n"
        attempt = RunAttempt(
            attempt_id=1,
            purpose="run",
            status="failed",
            started_at=datetime(2026, 8, 21, 12, tzinfo=UTC),
            completed_at=datetime(2026, 8, 21, 13, tzinfo=UTC),
            resolved_stages=(),
            invocations=(),
            journal=attempt_journal(1),
            measurement_files=(),
            log_files=(
                ResolvedFileRef(
                    sha256=sha256(log_raw),
                    bytes=len(log_raw),
                    stored_at=StoredFile(
                        snapshot=HuggingFaceStageResultSnapshotRef(
                            repository=HF_REPOSITORY,
                            commit=SNAPSHOT_COMMIT,
                            repo_type="dataset",
                        ),
                        path=f"{RUN_ROOT}/attempts/1/logs/train.stderr.log",
                    ),
                ),
            ),
            failure=AttemptFailure(
                code="execution_failed",
                stage_id="train",
                message="training process exited with status 1",
                occurred_at=datetime(2026, 8, 21, 12, 30, tzinfo=UTC),
            ),
        )

        measurements = verify_attempt_files(
            attempt,
            run,
            {"train": spec},
            metric_specs=(),
            resolved_stages={},
            fetcher=lambda _: log_raw,
        )

        self.assertEqual(measurements, ())


def _dependency_row(
    name: str,
    *inputs: tuple[str, str, str],
    run_id: str = RUN_ID,
    attempt_id: int = 1,
    stage_id: str = "select",
    metric_id: str | None = None,
    position: int = 0,
) -> metrics.RecordedMetric:
    """Build a typed stream entry for the graph check after receipt verification."""
    digest = sha256(name.encode())
    fields = ("retention", "exclusion") if name == "rates" else ("value",)
    observation = SpecificationObservation(
        kind="boolean-rates" if name == "rates" else "rational",
        dependencies=tuple(
            (arg, sha256(parent.encode()), field) for arg, parent, field in inputs
        ),
        definition=name,
        specification_sha256=digest,
        checker_sha256=digest,
        owner=digest,
        plan=digest,
        receipt=digest,
        fields=fields,
        exact=tuple((key, Fraction(1, 2)) for key in fields),
        words=tuple((key, 0x3FE0000000000000) for key in fields),
    )
    entry = metrics._StageRecording(
        metric_id=metric_id or name,
        ref=o.ArtifactRef(digest=digest),
        observation=observation,
        position=position,
        named=len(fields) > 1,
    )
    return metrics.RecordedMetric(
        producer=Recording(
            run_id=run_id,
            attempt_id=attempt_id,
            stage_id=stage_id,
            measured_at=datetime(2026, 12, 18, tzinfo=UTC),
            step=1,
            evidence=entry.model_dump_json(),
        ),
        fields=observation.words,
    )


def _interleaved_rows(*, cycle: bool) -> list[metrics.RecordedMetric]:
    """Two streams whose selected-field edges alone are always acyclic."""
    from_b = ("source", "b1", "value")
    from_a = ("source", "a1" if cycle else "a0", "value")
    early, late = ((from_b,), ()) if cycle else ((), (from_b,))
    a0 = _dependency_row("a0", *early, metric_id="a")
    a1 = _dependency_row("a1", *late, metric_id="a", position=1)
    b0 = _dependency_row("b0", from_a, metric_id="b")
    b1 = _dependency_row("b1", metric_id="b", position=1)
    return [b0, b1, a0, a1]


def test_field_dependency_correspondence() -> None:
    """FP-T17 compares live Lean and Python decisions on the same focused cases."""

    def accepts(check, *args) -> bool:
        try:
            check(*args)
        except (ValueError, VerificationError):
            return False
        return True

    # Two distinct, equal occurrences with stored exact fractions. This fixture
    # starts at the certificate boundary, independently of scientific replay.
    plan = sha256(b"rates")
    fields = ("retention", "exclusion")
    inputs = ("controls", "passed")
    definition = o.Definition(
        purpose="metric",
        implementation=plan,
        inputs=(*inputs, "recording"),
        outputs=fields,
    )
    scope = o.Data(
        format="viper/boolean-rates/1",
        content=json.dumps(
            ["rates", "", inputs, fields, "", sha256(b"spec"), plan]
        ).encode(),
    )
    coords = (
        RUN_ID,
        1,
        "select_cells",
        "rates",
        0,
        None,
        1,
        "2026-12-18T00:00:00+00:00",
        True,
    )
    with closing(sqlite3.connect(":memory:")) as db:
        records = o.Records(db, initialize=True)

        def issue(position: int) -> o.ArtifactRef:
            stamp = (*coords[:4], position, *coords[5:])
            row = {
                key: o.Data(format="viper/boolean-column/1", content=bits)
                for key, bits in zip(inputs, (b"111", b"110"), strict=True)
            }
            owner = _start(
                records,
                definition,
                ({**row, **dict(_metric_records._coordinates(records, stamp))},),
                1,
            )
            exact = (("retention", Fraction(2, 3)), ("exclusion", Fraction(1, 3)))
            _, (ref,) = _complete(
                records, owner, (exact,), sha256(b"checker"), scope, scope.format
            )
            return ref

        first, second = issue(0), issue(1)
        keep, drop = first.select("retention"), first.select("exclusion")
        literal = o.Data(format=_rational_spec._INPUT, content=b"2/3")

        def resolve(
            left=keep,
            right=drop,
            source=plan,
            field="retention",
            attempt=1,
            group=fields,
        ):
            rules = (("retention", source, field), ("exclusion", plan, "exclusion"))
            return _rational_spec.resolve_inputs(
                records,
                (("retention", left), ("exclusion", right)),
                (RUN_ID, attempt, "select_cells", "ratio", 0, *coords[5:]),
                (rules, group),
            )

        values, edges = resolve()
        host = {
            "third": values[1] == Fraction(1, 3),
            "rounded": values[1] == Fraction.from_float(1 / 3),
            "required_literal": accepts(resolve, literal),
            "wrong_selector": accepts(resolve, keep, drop, plan, "exclusion"),
            "wrong_plan": accepts(resolve, keep, drop, sha256(b"other")),
            "wrong_attempt": accepts(resolve, keep, drop, plan, "retention", 2),
            "mixed": accepts(resolve, keep, second.select("exclusion")),
            "shared": edges == tuple((name, first.digest, name) for name in fields),
            "wrong_group_order": accepts(
                resolve, keep, drop, plan, "retention", 1, fields[::-1]
            ),
        }
        # Read the same issued occurrence again with the verification cache
        # warm. Every consumer must independently meet the stream constraint.
        with _metric_records.verification_session():
            for label, parent, stream, index in (
                ("same_stream_prior", first, "rates", 1),
                ("same_stream_forward", second, "rates", 0),
                ("same_stream_equal", first, "rates", 0),
                ("parallel_streams", second, "ratio", 0),
            ):
                host[label] = accepts(
                    _metric_records.selected_parent,
                    records,
                    parent.select("retention"),
                    (*coords[:3], stream, index, *coords[5:]),
                )
    rates = _dependency_row("rates")
    ratio = _dependency_row("ratio", *((n, "rates", n) for n in fields))
    back = _dependency_row("rates", ("value", "ratio", "value"))
    child = _dependency_row(
        "ratio", *((n, "rates", n) for n in fields), stage_id="report"
    )
    direct = frozenset({("select", "report")})
    host["cross_direct"] = accepts(_verify_stage_dependencies, [rates, child], direct)
    host["cross_undeclared"] = accepts(_verify_stage_dependencies, [rates, child])
    host["cross_reverse"] = accepts(
        _verify_stage_dependencies, [rates, child], frozenset({("report", "select")})
    )
    host["cross_attempt"] = accepts(
        _verify_stage_dependencies,
        [_dependency_row("rates", attempt_id=2), child],
        direct,
    )
    host["order"] = accepts(_verify_stage_dependencies, [rates, ratio])
    host["missing"] = accepts(_verify_stage_dependencies, [ratio])
    host["cycle"] = accepts(_verify_stage_dependencies, [back, ratio])
    host["interleaved_cycle"] = accepts(
        _verify_stage_dependencies, _interleaved_rows(cycle=True)
    )
    host["interleaved_valid"] = accepts(
        _verify_stage_dependencies, _interleaved_rows(cycle=False)
    )
    for spec in _methods.registry.values():
        for name in spec.inputs:
            for key in ("assignments", "centers", "iterations", "converged", "inertia"):
                host[f"{spec.name}.{name}.{key}"] = accepts(
                    _registered._selected_field, spec, name, first.select(key)
                )

    run = subprocess.run(
        [
            sys.executable,
            "tools/verify_lean.py",
            "Methods.CheckResult",
            "Methods.CheckDependency",
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    (cases,) = (
        json.loads(line.split("VIPER_FIELD_CASES ", 1)[1])
        for line in (run.stdout + run.stderr).splitlines()
        if "VIPER_FIELD_CASES " in line
    )
    assert len(cases) == len(host)
    assert dict(cases) == host


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("shared", [True, False])
def test_publication_requires_trust_on_each_project_edge(
    monkeypatch: pytest.MonkeyPatch, reverse: bool, shared: bool
) -> None:
    """A sibling's trusted parent cannot authorize a result or definition reuse."""
    # Isolate the walk from receipts and Lean. Both branches select the same
    # project definition, but only the first branch declares it.
    entries: dict[str, Any] = {}
    plans: dict[str, Any] = {}
    calls: dict[str, o.Application] = {}
    scope = o.Data(format="project", content=b"")
    recording = o.reference(scope)

    def node(name: str, position: int, *args: o.Result) -> o.Result:
        inputs = tuple(f"x{i}" for i in range(len(args)))
        definition = o.Definition(
            purpose="metric",
            implementation=sha256(name.encode()),
            inputs=inputs,
            outputs=("value",),
        )
        stored = definition.model_copy(update={"inputs": (*inputs, "recording")})
        entries[o.reference(stored).digest] = stored
        call = o.Application(
            definition=o.reference(stored),
            arguments=tuple(
                (key, o.reference(arg).select("value"))
                for key, arg in zip(inputs, args, strict=True)
            )
            + (("recording", recording),),
        )
        result = o.Result(
            producer=o.reference(call).select(position), fields=(("value", 0),)
        )
        ref = o.reference(result)
        calls[ref.digest] = call
        entries[ref.digest] = result
        plans[name] = SimpleNamespace(
            _definition=lambda: definition,
            parents={},
            __viper_metric__=SimpleNamespace(specification=name),
        )
        return result

    source = node("source", 0)
    declared = node("declared", 0, source)
    other = node("other", 0, source if shared else node("source", 1))
    branches = (declared, other) if reverse else (other, declared)
    root = node("root", 0, *branches)
    root = _metric_records._bind(
        root,
        o.reference(root),
        exact=(("value", Fraction(0)),),
        stage=(RUN_ID, 1, "select", "root", 0, None, None, None, False),
    )
    plans["declared"].parents = {sha256(b"source"): plans["source"]}
    plans["root"].parents = {
        sha256(k.encode()): plans[k] for k in ("declared", "other")
    }
    registry = SimpleNamespace(read=lambda ref, _: entries[ref.digest])
    monkeypatch.setattr(_metric_records, "_records", lambda: nullcontext(registry))
    monkeypatch.setattr(
        _metric_records, "_issued_call", lambda _, ref, __: calls[ref.digest]
    )
    monkeypatch.setattr(publication, "_origin", lambda *_: (scope, "", ""))
    monkeypatch.setattr(metrics, "_compile_specification", lambda fn: fn)
    with pytest.raises(VerificationError, match="missing trusted parent"):
        publication._claim(plans["root"], root)


def test_stage_dependencies_accept_shared_parents_in_any_stream_order() -> None:
    """A diamond and two distinct selections from one occurrence are both valid."""
    rates = _dependency_row("rates")
    ratio = _dependency_row(
        "ratio", ("a", "rates", "retention"), ("b", "rates", "exclusion")
    )
    delta = _dependency_row("delta", ("a", "rates", "retention"))
    combined = _dependency_row(
        "combined", ("a", "ratio", "value"), ("b", "delta", "value")
    )
    _verify_stage_dependencies([combined, delta, ratio, rates])


def test_stage_dependencies_respect_order_within_one_stream() -> None:
    """Compare authenticated positions only inside a single computation stream."""
    first = _dependency_row("first", metric_id="fit")
    parent = _dependency_row("previous", metric_id="fit", position=1)
    edge = ("input", "previous", "value")
    with pytest.raises(VerificationError, match="cyclic stage"):
        _verify_stage_dependencies(
            [_dependency_row("next", edge, metric_id="fit"), parent]
        )
    with pytest.raises(VerificationError, match="repeated stage stream position"):
        _verify_stage_dependencies(
            [first, parent, _dependency_row("next", edge, metric_id="fit", position=1)]
        )
    with pytest.raises(VerificationError, match="missing stage stream predecessor"):
        _verify_stage_dependencies([parent])
    _verify_stage_dependencies(
        [_dependency_row("next", edge, metric_id="fit", position=2), parent, first]
    )
    _verify_stage_dependencies([_dependency_row("score", edge), parent, first])


def test_stage_dependencies_require_a_feasible_stream_interleaving() -> None:
    """Independent stream positions can close a cycle across scientific edges."""
    # A0 → B0 → B1 → A1 satisfies the sealed order of both streams.
    _verify_stage_dependencies(_interleaved_rows(cycle=False))
    # A0 → A1 → B0 → B1 → A0 has no valid interleaving.
    with pytest.raises(VerificationError, match="cyclic stage"):
        _verify_stage_dependencies(_interleaved_rows(cycle=True))


def test_stage_dependencies_match_all_two_stream_orders() -> None:
    """Compare the verifier with an exhaustive search of the six possible schedules."""
    events = ("a0", "a1", "b0", "b1")
    schedules = [
        order
        for order in permutations(events)
        if order.index("a0") < order.index("a1")
        and order.index("b0") < order.index("b1")
    ]
    # Each event may cite one of the two rows from the other stream or neither.
    choices = [(None, "b0", "b1")] * 2 + [(None, "a0", "a1")] * 2
    for sources in product(*choices):
        edges = tuple(zip(events, sources, strict=True))
        feasible = any(
            all(
                parent is None or order.index(parent) < order.index(child)
                for child, parent in edges
            )
            for order in schedules
        )
        rows = [
            _dependency_row(
                child,
                *(() if parent is None else (("x", parent, "value"),)),
                metric_id=child[0],
                position=int(child[1]),
            )
            for child, parent in edges
        ]
        for storage_order in permutations(rows):
            if feasible:
                _verify_stage_dependencies(list(storage_order))
            else:
                with pytest.raises(VerificationError, match="cyclic stage"):
                    _verify_stage_dependencies(list(storage_order))


def test_stage_dependencies_reject_detached_and_ambiguous_edges() -> None:
    """An equal scalar or a citation from a foreign attempt cannot stand in."""
    parent = _dependency_row("parent")
    child = _dependency_row("child", ("input", "parent", "value"))
    for rows in (
        [child],
        [child, _dependency_row("other")],
        [child, _dependency_row("parent", run_id="0" * 26)],
        [child, _dependency_row("parent", attempt_id=2)],
        [child, _dependency_row("parent", stage_id="other")],
    ):
        with pytest.raises(VerificationError, match="missing or detached"):
            _verify_stage_dependencies(rows)
    with pytest.raises(VerificationError, match="repeated stage result"):
        _verify_stage_dependencies([child, parent, parent])
    ambiguous = _dependency_row(
        "ratio", ("a", "rates", "retention"), ("a", "rates", "exclusion")
    )
    with pytest.raises(VerificationError, match="repeated stage dependency argument"):
        _verify_stage_dependencies([ambiguous, _dependency_row("rates")])


def test_stage_dependencies_require_declared_direct_predecessors() -> None:
    """A direct edge never authorizes a sibling, grandparent or different attempt."""
    links = frozenset({("fit", "score"), ("score", "report")})
    first = _dependency_row("fit", stage_id="fit", metric_id="same")
    second = _dependency_row(
        "score", ("labels", "fit", "assignments"), stage_id="score", metric_id="same"
    )
    last = _dependency_row("report", ("score", "score", "value"), stage_id="report")
    _verify_stage_dependencies([last, second, first], links)
    for rows in (
        [second],
        [second, _dependency_row("fit", stage_id="sibling")],
        [second, _dependency_row("fit", stage_id="fit", attempt_id=2)],
        [second, _dependency_row("fit", stage_id="fit", run_id="0" * 26)],
        [
            first,
            second,
            _dependency_row("report", ("x", "fit", "value"), stage_id="report"),
        ],
        [first, _dependency_row("earlier", ("x", "fit", "value"), stage_id="before")],
    ):
        with pytest.raises(VerificationError, match="missing or detached"):
            _verify_stage_dependencies(rows, links)


def test_stage_dependencies_reject_cycles() -> None:
    """Reject self and transitive cycles even when all references resolve."""
    for size in (1, 3, 1100):
        rows = [
            _dependency_row(f"m{i}", ("input", f"m{(i + 1) % size}", "value"))
            for i in range(size)
        ]
        with pytest.raises(VerificationError, match="cyclic stage"):
            _verify_stage_dependencies(rows)


def test_stage_receipts_require_the_original_occurrences(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recover distinct equal readings only from the ordered, sealed evidence."""
    workspace = tmp_path / "producing"
    workspace.mkdir()
    (workspace / "viper.toml").touch()
    path = workspace / "observations.jsonl"
    sink = metrics.MeasurementSink(
        path, run_id=RUN_ID, attempt_id=1, stage_id="train", metric_id="loss"
    )
    with monkeypatch.context() as local:
        local.chdir(workspace)
        handle = metrics.MetricHandle(
            _float_value, sink, metrics._MetricInputs(config.MetricConfig())
        )
        first = handle.evaluate(2.0).ref
        second = handle.evaluate(2.0).ref
    rows = tuple(
        metrics.RecordedMetric.model_validate_json(line)
        for line in path.read_bytes().splitlines()
    )
    spec = metric_spec("loss", "training")
    store = ArtifactStore(workspace)
    stream_path = "attempts/1/measurements/train.loss.jsonl"
    evidence_path = "attempts/1/metric_evidence/train.loss.jsonl"

    def publish(raw: bytes | None) -> StoredFile:
        files = {stream_path: path.read_bytes()}
        if raw is not None:
            files[evidence_path] = raw
        location = store.write(files)[stream_path].stored_at
        assert isinstance(location, StoredFile)
        return location

    with store.transaction() as records:
        evidence = metric_evidence(records, (first, second))
        reverse = metric_evidence(records, (second, first))
    location = publish(evidence)
    with RunFetcher(workspace, store, "") as fetcher:
        _verify_measurement_stream(rows, spec, location, fetcher)
        wrong = metrics.RecordedMetric.model_validate_json(
            rows[0].model_dump_json().replace(first.digest, second.digest)
        )
        stripped = metrics.RecordedMetric(
            producer=rows[1].producer.model_copy(update={"evidence": None}),
            fields=(("loss", rows[1].fields[0][1]),),
        )
        for invalid in (
            rows[::-1],
            (rows[0], rows[0]),
            (wrong,),
            rows[1:],
            (rows[0], stripped),
        ):
            with pytest.raises(VerificationError, match="stage metric occurrence"):
                _verify_measurement_stream(invalid, spec, location, fetcher)
        with pytest.raises(VerificationError, match="independent metric"):
            _verify_measurement_stream(
                rows[:1], metric_spec("loss", "evaluation"), location, fetcher
            )
    # Reissue the identical payload under a different producer. Each copied
    # result is valid by itself and still must match its invocation receipt.
    detail = metrics.stage_recording(rows[0])
    assert detail is not None
    obs = detail.observation
    with o.Records.transaction(ArtifactStore(workspace).registry) as source:
        original = source.read(first, o.Result)
        app = source.read(original.producer, o.Application)
        arguments = tuple(
            (key, source.read(data, o.Data)) for key, data in app.arguments
        )
    for scope, implementation, workers in (
        ("substitute", obs.plan, ("worker",)),
        (obs.owner, "f" * 64, ("worker",)),
        (obs.owner, obs.plan, ("worker", "second")),
    ):
        with closing(sqlite3.connect(":memory:")) as db:
            registry = o.Records(db, initialize=True)
            issued = registry.begin_call(
                "metric",
                implementation,
                tuple((key, registry.publish(data)) for key, data in arguments),
                obs.fields,
                scope,
                workers,
            )
            fake = registry.complete(o.Result(producer=issued, fields=original.fields))
            row = metrics.RecordedMetric.model_validate_json(
                rows[0].model_dump_json().replace(first.digest, fake.digest)
            )
            with pytest.raises(o.PublicationError, match="different native"):
                _metric_records.validate_recording(
                    registry, row, metrics.stage_recording(row)
                )

    restored_root = tmp_path / "restored"
    restored_root.mkdir()
    restored = ArtifactStore(restored_root)
    with RunFetcher(restored_root, restored, "") as other:
        _verify_measurement_stream(rows, spec, location, other)
        with restored.transaction() as records:
            assert metric_evidence(records, (first, second)) == evidence

        # Sealing unchanged readings in another snapshot cannot authorize missing,
        # extra, malformed or reordered evidence, even with a warm registry.
        empty_root = tmp_path / "empty"
        empty_root.mkdir()
        empty = ArtifactStore(empty_root)
        with empty.transaction(write=True):
            pass
        with RunFetcher(empty_root, empty, "") as cold:
            for invalid_evidence in (
                None,
                evidence + b"\n" + evidence.splitlines()[0],
                evidence[:-1] + b"!",
                reverse,
            ):
                changed = publish(invalid_evidence)
                for reader in (other, cold):
                    with pytest.raises(VerificationError):
                        _verify_measurement_stream(rows, spec, changed, reader)
                with empty.transaction() as records:
                    for ref in (first, second):
                        with pytest.raises(o.PublicationError):
                            records.read(ref, o.Result)


def _float_value(value: float) -> float:
    """Return a native reading for the recorded stream fixture."""
    return float(value)


def experiment_and_variant(
    stages: Mapping[str, ComputationApplicationUnion],
    *,
    metrics: tuple[MetricSpec, ...] = (),
) -> tuple[ExperimentSpec, VariantSpec]:
    """Build the common experiment metadata for the supplied stage configurations."""
    return (
        ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(("replicate_01", 42),),
            metrics=metrics,
        ),
        VariantSpec(
            experiment_id="e001_strand",
            variant_id="baseline",
            levels={},
            config_digests={
                stage_id: stage_config_sha256(stage.kind, stage.config)
                for stage_id, stage in stages.items()
            },
        ),
    )


@pytest.mark.parametrize(
    "case",
    ("valid", "wrong_origin", "outside_history", "conflicting_identity", "empty"),
)
def test_workspace_source_gate_shares_authenticated_history(
    tmp_path: Path, case: str
) -> None:
    """Check shared history once while retaining every declared file identity."""
    run_git(tmp_path, "init", "--quiet")
    run_git(tmp_path, "config", "user.email", "viper@example.com")
    run_git(tmp_path, "config", "user.name", "VIPER Test")
    run_git(tmp_path, "remote", "add", "origin", str(REPOSITORY))
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    metrics = tuple(metric_spec(f"source_{index}", "training") for index in range(3))
    for metric in metrics:
        path = tmp_path / metric.implementation.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(metric_source(metric.metric_id, "training"))
    run_git(tmp_path, "add", ".")
    run_git(tmp_path, "commit", "--quiet", "-m", "pinned source")
    source = read_source(tmp_path)
    if case == "wrong_origin":
        run_git(tmp_path, "remote", "set-url", "origin", "https://example.com/other")
    elif case == "outside_history":
        commit = run_git(
            tmp_path, "commit-tree", f"{source.commit}^{{tree}}", "-m", "orphan"
        )
        source = source.model_copy(update={"commit": commit})
    elif case == "conflicting_identity":
        conflict = metrics[0].model_copy(
            update={
                "metric_id": "conflict",
                "implementation": metrics[0].implementation.model_copy(
                    update={"sha256": "f" * 64}
                ),
            }
        )
        metrics += (conflict,)
    elif case == "empty":
        metrics = ()
    run, _ = run_spec([("train", train_spec())])
    run = run.model_copy(update={"source": source})
    experiment, _ = experiment_and_variant({}, metrics=metrics)
    with unittest.mock.patch.object(subprocess, "run", wraps=subprocess.run) as calls:
        if case == "valid":
            verify_workspace_sources(tmp_path, run, {}, experiment)
            commands = [tuple(call.args[0][3:]) for call in calls.call_args_list]
            assert len(commands) == 6
            assert commands.count(("rev-parse", "--show-toplevel")) == 1
            assert commands.count(("rev-parse", "HEAD")) == 1
            assert commands.count(("remote", "get-url", "origin")) == 1
            assert sum(command[0] == "show" for command in commands) == 3
        elif case == "empty":
            verify_workspace_sources(tmp_path / "absent", run, {}, experiment)
            calls.assert_not_called()
        else:
            with pytest.raises(VerificationError, match="source dependency"):
                verify_workspace_sources(tmp_path, run, {}, experiment)
    if case in ("wrong_origin", "outside_history"):
        reference = GitFileRef(
            repository=source.repository,
            commit=source.commit,
            path=metrics[0].implementation.path,
        )
        with pytest.raises(RootError, match="origin differs|outside .* source history"):
            read_local_git_source(tmp_path, reference)


class RunPlanRelationshipTests(unittest.TestCase):
    """Verify relationships among experiments, variants, stages, and benchmarks."""

    def test_source_only_build_has_no_input_role_to_propagate(self) -> None:
        """Accept declared output roles when a build consumes no artifacts."""
        build = build_spec().model_copy(update={"inputs": {}})
        run, _ = run_spec(
            [("build", build)],
            estimator_stage="build",
            estimator_artifact="prior",
        )
        experiment, variant = experiment_and_variant({"build": build})

        verify_run_plan_relationships(
            run,
            experiment,
            variant,
            None,
            {"build": build},
        )

    def test_unbenchmarked_run_requires_the_selected_terminal_artifact(self) -> None:
        """Resolve a non-model result to one output on its selected producer."""
        build = build_spec()
        run, _ = run_spec(
            [("build", build)],
            estimator_stage="build",
            estimator_artifact="prior",
        )
        experiment, variant = experiment_and_variant({"build": build})

        verify_run_plan_relationships(
            run,
            experiment,
            variant,
            None,
            {"build": build},
        )

        missing, _ = run_spec(
            [("build", build)],
            estimator_stage="build",
            estimator_artifact="receipt",
        )
        with self.assertRaisesRegex(VerificationError, "declared stage artifact"):
            verify_run_plan_relationships(
                missing,
                experiment,
                variant,
                None,
                {"build": build},
            )

    def test_unbenchmarked_build_may_supply_the_model(self) -> None:
        """Select an existing model artifact without claiming model training."""
        build = build_spec()
        model = build.outputs["prior"].model_copy(
            update={
                "path": f"{RUN_ROOT}/artifacts/build/model/model.pt",
                "relative_path": "model.pt",
            }
        )
        build_with_model = build.model_copy(update={"outputs": {"model": model}})
        run, _ = run_spec(
            [("build", build_with_model)],
            estimator_stage="build",
        )
        experiment, variant = experiment_and_variant({"build": build})

        verify_run_plan_relationships(
            run,
            experiment,
            variant,
            None,
            {"build": build_with_model},
        )

        with self.assertRaisesRegex(VerificationError, "declared stage artifact"):
            verify_run_plan_relationships(
                run,
                experiment,
                variant,
                None,
                {"build": build},
            )

    def test_benchmark_estimator_requires_training(self) -> None:
        """Keep benchmark model selection attached to a training stage."""
        build = build_spec()
        model = build.outputs["prior"].model_copy(
            update={
                "path": f"{RUN_ROOT}/artifacts/build/model/model.pt",
                "relative_path": "model.pt",
            }
        )
        build = build.model_copy(update={"outputs": {"model": model}})
        run, _ = run_spec([("build", build)], estimator_stage="build")
        run = run.model_copy(
            update={
                "benchmark_id": "benchmark",
            }
        )
        experiment, variant = experiment_and_variant({"build": build})
        benchmark = BenchmarkSpec(
            benchmark_id="benchmark",
            eval_id="evaluation",
            test=resolved_pointer("inputs/benchmark/current.pointer.yaml"),
            splits={"split": resolved_pointer("inputs/benchmark/split.pointer.yaml")},
            metric_ids=("score",),
            criteria=(
                MetricCriterion(
                    metric_id="score",
                    comparison="ge",
                    threshold=0.0,
                ),
            ),
        )

        with self.assertRaisesRegex(VerificationError, "training stage"):
            verify_run_plan_relationships(
                run,
                experiment,
                variant,
                benchmark,
                {"build": build},
            )

    def test_plan_accepts_terminal_diagnostic_output(self) -> None:
        """Allow diagnostics as an ordinary run's terminal result."""
        build = build_spec()
        diagnostic = _BuildOrDiagnosticApplication(
            kind="diagnostic",
            implementation=build.implementation,
            config_type=config_type_ref("diagnostic"),
            inputs=build.inputs,
            config=config.DiagnosticConfig(),
            outputs=build.outputs,
        )
        run, _ = run_spec(
            [("diagnose", diagnostic)],
            estimator_stage="diagnose",
            estimator_artifact="prior",
        )
        experiment, variant = experiment_and_variant({"diagnose": diagnostic})

        verify_run_plan_relationships(
            run, experiment, variant, None, {"diagnose": diagnostic}
        )

    def test_training_accepts_tune_inputs_and_preserves_the_role(self) -> None:
        """Allow tuning-guided training when every output stays tune."""
        train = train_spec()
        training_dataset = train.inputs["training_dataset"]
        if not isinstance(training_dataset, StoredInputRef):
            self.fail("training_dataset must be a stored input")
        train = train.model_copy(
            update={
                "inputs": {
                    "training_dataset": training_dataset,
                    "validation_dataset": StoredInputRef(
                        kind="stored",
                        pointer=resolved_pointer(
                            "inputs/datasets/replogle_validation/current.pointer.yaml"
                        ),
                        path=("inputs/datasets/replogle_validation/dataset.h5ad"),
                        data_role=DataRole.TUNE,
                    ),
                },
                "outputs": {
                    name: output.model_copy(update={"data_role": DataRole.TUNE})
                    for name, output in train.outputs.items()
                },
            }
        )
        run, _ = run_spec([("train", train)])
        experiment, variant = experiment_and_variant(
            {"train": train}, metrics=(metric_spec("training_loss", "training"),)
        )

        verify_run_plan_relationships(
            run,
            experiment,
            variant,
            None,
            {"train": train},
        )

        # The output mapping identifies checkpoint roles, not data provenance.
        # Keeping model/resume_state names must not permit a tune downgrade.
        for name in ("model", "resume_state"):
            with self.subTest(output=name):
                outputs = {
                    output_name: declared.model_copy(
                        update={"data_role": DataRole.TRAIN}
                    )
                    if output_name == name
                    else declared
                    for output_name, declared in train.outputs.items()
                }
                downgraded = train.model_copy(update={"outputs": outputs})
                changed_run, _ = run_spec([("train", downgraded)])
                with self.assertRaisesRegex(VerificationError, "less restricted"):
                    verify_run_plan_relationships(
                        changed_run, experiment, variant, None, {"train": downgraded}
                    )

    def test_training_rejects_evaluation_inputs(self) -> None:
        """Reject evaluation data supplied to a training stage."""
        train = train_spec()
        training_dataset = train.inputs["training_dataset"]
        if not isinstance(training_dataset, StoredInputRef):
            self.fail("training_dataset must be a stored input")
        train = train.model_copy(
            update={
                "inputs": {
                    "training_dataset": training_dataset.model_copy(
                        update={"data_role": DataRole.TEST}
                    )
                }
            }
        )
        run, _ = run_spec([("train", train)])
        experiment, variant = experiment_and_variant({"train": train})

        with self.assertRaisesRegex(VerificationError, "cannot consume evaluation"):
            verify_run_plan_relationships(
                run,
                experiment,
                variant,
                None,
                {"train": train},
            )

    def test_training_inherits_a_future_artifact_data_role(self) -> None:
        """Reject a restricted future artifact supplied to a training stage."""
        build = build_spec()
        prior = build.outputs["prior"]
        build = build.model_copy(
            update={
                "outputs": {
                    "prior": prior.model_copy(update={"data_role": DataRole.TEST})
                }
            }
        )
        train = train_spec(future_prior=True)
        run, _ = run_spec([("build", build), ("train", train)])
        experiment, variant = experiment_and_variant({"build": build, "train": train})

        with self.assertRaisesRegex(VerificationError, "cannot consume evaluation"):
            verify_run_plan_relationships(
                run,
                experiment,
                variant,
                None,
                {"build": build, "train": train},
            )

    def test_artifact_role_cannot_downgrade_an_input_role(self) -> None:
        """Reject an output whose role is weaker than one of its inputs."""
        build = build_spec()
        depmap = build.inputs["depmap"]
        if not isinstance(depmap, StoredInputRef):
            self.fail("depmap must be a stored input")
        build = build.model_copy(
            update={
                "inputs": {
                    "depmap": depmap.model_copy(update={"data_role": DataRole.TEST})
                }
            }
        )
        train = train_spec(future_prior=True)
        run, _ = run_spec([("build", build), ("train", train)])
        experiment, variant = experiment_and_variant({"build": build, "train": train})

        with self.assertRaisesRegex(VerificationError, "less restricted"):
            verify_run_plan_relationships(
                run,
                experiment,
                variant,
                None,
                {"build": build, "train": train},
            )

    def test_variant_configs_match_the_loaded_training_stage(self) -> None:
        """Verify that variant parameters match the loaded training stage."""
        train = train_spec()
        run, _ = run_spec([("train", train)])
        experiment, variant = experiment_and_variant(
            {"train": train}, metrics=(metric_spec("training_loss", "training"),)
        )

        verify_run_plan_relationships(
            run,
            experiment,
            variant,
            None,
            {"train": train},
        )

        wrong_configs = (
            {
                "train": stage_config_sha256(
                    "train", train.config.model_copy(update={"epochs": 11})
                )
            },
            {"train": stage_config_sha256("embed", train.config)},
            {},
            {**variant.config_digests, "extra": variant.config_digests["train"]},
        )
        for changed in wrong_configs:
            with self.subTest(changed=changed):
                mismatched_variant = variant.model_copy(
                    update={"config_digests": changed}
                )
                message = "config digests must match"
                with self.assertRaisesRegex(VerificationError, message):
                    verify_run_plan_relationships(
                        run, experiment, mismatched_variant, None, {"train": train}
                    )

    def test_environment_lockfiles_belong_to_the_source_snapshot(self) -> None:
        """Bind environment lockfiles to the implementation source snapshot."""
        train = train_spec()
        run, _ = run_spec([("train", train)])
        experiment, variant = experiment_and_variant(
            {"train": train},
            metrics=(metric_spec("training_loss", "training"),),
        )

        equivalent = run.env.lockfile.model_copy(
            update={"repository": HttpUrl(str(run.source.repository) + ".git")}
        )
        verify_run_plan_relationships(
            run.model_copy(
                update={"env": run.env.model_copy(update={"lockfile": equivalent})}
            ),
            experiment,
            variant,
            None,
            {"train": train},
        )
        wrong_lockfile = run.model_copy(
            update={
                "env": run.env.model_copy(
                    update={
                        "lockfile": run.env.lockfile.model_copy(
                            update={"commit": "d" * 40}
                        )
                    }
                )
            }
        )
        with self.assertRaisesRegex(VerificationError, "source snapshot"):
            verify_run_plan_relationships(
                wrong_lockfile,
                experiment,
                variant,
                None,
                {"train": train},
            )

    def test_stored_pointer_may_precede_the_source_snapshot(self) -> None:
        """Select a promoted pointer from its own earlier immutable commit."""
        train = train_spec()
        run, _ = run_spec([("train", train)])
        experiment, variant = experiment_and_variant(
            {"train": train}, metrics=(metric_spec("training_loss", "training"),)
        )
        input_ref = train.inputs["training_dataset"]
        if not isinstance(input_ref, StoredInputRef):
            self.fail("training_dataset must be a stored input")
        earlier_input = input_ref.model_copy(
            update={
                "pointer": input_ref.pointer.model_copy(
                    update={
                        "stored_at": input_ref.pointer.stored_at.model_copy(
                            update={"commit": "d" * 40}
                        )
                    }
                )
            }
        )
        selected_train = train.model_copy(
            update={"inputs": {"training_dataset": earlier_input}}
        )

        verify_run_plan_relationships(
            run,
            experiment,
            variant,
            None,
            {"train": selected_train},
        )

    def test_benchmark_matches_evaluation_inputs_splits_and_metrics(self) -> None:
        """Verify that benchmark matches evaluation inputs splits and metrics."""
        train = train_spec().model_copy(update={"file_access": "declared"})
        evaluation = EvalApplication(
            file_access="declared",
            implementation=stage_implementation_ref(
                "analysis/predict.py",
                b"def predict(context):\n    pass\n",
                symbol="predict",
            ),
            config_type=config_type_ref("evaluate"),
            eval_id="replogle_predictions",
            metric_ids=("pearson_correlation",),
            objective=MetricObjectiveSpec(
                metric_id="pearson_correlation",
                direction="max",
            ),
            split_inputs=("perturbation_split",),
            inputs={
                "model": StageArtifactRef(
                    stage_id="train",
                    artifact_name=keys.MODEL,
                ),
                "test": StoredInputRef(
                    kind="stored",
                    pointer=resolved_pointer(
                        "inputs/datasets/replogle_test/current.pointer.yaml"
                    ),
                    path="inputs/datasets/replogle_test/dataset.h5ad",
                    data_role=DataRole.BENCHMARK,
                ),
                "perturbation_split": StoredInputRef(
                    kind="stored",
                    pointer=resolved_pointer(
                        "inputs/benchmarks/replogle/test_split.pointer.yaml"
                    ),
                    path="inputs/benchmarks/replogle/test_split.json",
                    data_role=DataRole.BENCHMARK,
                ),
            },
            config=config.EvalConfig(),
            outputs={  # pyright: ignore[reportArgumentType]
                "predictions": OutputSpec(
                    kind="file",
                    path=(
                        f"{RUN_ROOT}/artifacts/evaluate/predictions/predictions.json"
                    ),
                    relative_path="predictions.json",
                    loader=loader_ref("json_file"),
                    data_role=DataRole.BENCHMARK,
                )
            },
        )

        run, _ = run_spec([("train", train), ("evaluate", evaluation)])
        run = run.model_copy(update={"benchmark_id": "replogle_strict"})
        experiment, variant = experiment_and_variant(
            {"train": train, "evaluate": evaluation},
            metrics=(
                metric_spec("training_loss", "training"),
                metric_spec(
                    "pearson_correlation", "evaluation", data_role=DataRole.BENCHMARK
                ),
            ),
        )
        benchmark = BenchmarkSpec(
            benchmark_id="replogle_strict",
            eval_id="replogle_predictions",
            test=resolved_pointer("inputs/datasets/replogle_test/current.pointer.yaml"),
            splits={
                "perturbation_split": resolved_pointer(
                    "inputs/benchmarks/replogle/test_split.pointer.yaml"
                )
            },
            metric_ids=("pearson_correlation",),
            criteria=(
                MetricCriterion(
                    metric_id="pearson_correlation",
                    comparison="ge",
                    threshold=0.8,
                ),
            ),
        )

        verify_run_plan_relationships(
            run,
            experiment,
            variant,
            benchmark,
            {"train": train, "evaluate": evaluation},
        )

        selected_metric = experiment.metrics[1]
        missing_dependency = selected_metric.dependencies[0].model_copy(
            update={"name": "missing_predictions"}
        )
        invalid_experiment = experiment.model_copy(
            update={
                "metrics": (
                    experiment.metrics[0],
                    selected_metric.model_copy(
                        update={"dependencies": (missing_dependency,)}
                    ),
                )
            }
        )
        with self.assertRaisesRegex(VerificationError, "selects absent artifact"):
            verify_run_plan_relationships(
                run,
                invalid_experiment,
                variant,
                benchmark,
                {"train": train, "evaluate": evaluation},
            )

        wrong_role = selected_metric.dependencies[0].model_copy(
            update={"data_role": DataRole.TRAIN}
        )
        invalid_experiment = experiment.model_copy(
            update={
                "metrics": (
                    experiment.metrics[0],
                    selected_metric.model_copy(update={"dependencies": (wrong_role,)}),
                )
            }
        )
        with self.assertRaisesRegex(VerificationError, "data role differs"):
            verify_run_plan_relationships(
                run,
                invalid_experiment,
                variant,
                benchmark,
                {"train": train, "evaluate": evaluation},
            )

        with self.assertRaisesRegex(VerificationError, "must use 'test'"):
            verify_run_plan_relationships(
                run.model_copy(update={"benchmark_id": None}),
                experiment,
                variant,
                None,
                {"train": train, "evaluate": evaluation},
            )
        standalone_payload = evaluation.model_dump(mode="python")
        standalone_payload["inputs"]["model"] = StoredInputRef(
            pointer=resolved_pointer("inputs/models/model.pointer.yaml"),
            path="inputs/models/model.json",
            data_role=DataRole.TRAIN,
        ).model_dump(mode="python")
        standalone = EvalApplication.model_validate(standalone_payload)
        independent, _ = run_spec(
            [("evaluate", standalone)],
            estimator_stage="evaluate",
            estimator_artifact="predictions",
        )
        independent_variant = variant.model_copy(
            update={"config_digests": {"evaluate": variant.config_digests["evaluate"]}}
        )
        verify_run_plan_relationships(
            independent,
            experiment,
            independent_variant,
            None,
            {"evaluate": standalone},
        )

        ordinary_payload = evaluation.model_dump(mode="python")
        ordinary_payload["inputs"]["test"]["data_role"] = "test"
        ordinary_payload["inputs"]["perturbation_split"]["data_role"] = "test"
        ordinary_payload["outputs"]["predictions"]["data_role"] = "test"
        ordinary_evaluation = EvalApplication.model_validate(ordinary_payload)
        with self.assertRaisesRegex(VerificationError, "must use 'benchmark'"):
            verify_run_plan_relationships(
                run,
                experiment,
                variant,
                benchmark,
                {"train": train, "evaluate": ordinary_evaluation},
            )

        wrong_benchmark = benchmark.model_copy(update={"eval_id": "other_evaluation"})
        with self.assertRaisesRegex(VerificationError, "eval ID"):
            verify_run_plan_relationships(
                run,
                experiment,
                variant,
                wrong_benchmark,
                {"train": train, "evaluate": evaluation},
            )

        other_train = train_spec().model_copy(update={"file_access": "declared"})
        wrong_evaluation_payload = evaluation.model_dump(mode="python")
        wrong_evaluation_payload["inputs"]["model"]["stage_id"] = "other_train"
        wrong_evaluation = EvalApplication.model_validate(wrong_evaluation_payload)
        wrong_run, _ = run_spec(
            [
                ("train", train),
                ("other_train", other_train),
                ("evaluate", wrong_evaluation),
            ]
        )
        wrong_run = wrong_run.model_copy(update={"benchmark_id": "replogle_strict"})
        wrong_variant_payload = variant.model_dump(mode="python")
        wrong_variant_payload["config_digests"]["other_train"] = stage_config_sha256(
            "train", other_train.config
        )
        wrong_variant = VariantSpec.model_validate(wrong_variant_payload)
        with self.assertRaisesRegex(VerificationError, "run estimator"):
            verify_run_plan_relationships(
                wrong_run,
                experiment,
                wrong_variant,
                benchmark,
                {
                    "train": train,
                    "other_train": other_train,
                    "evaluate": wrong_evaluation,
                },
            )


class ConfigTypeReferenceTests(unittest.TestCase):
    """Verify project parameter classes against the run source snapshot."""

    def test_config_type_matches_frozen_source(self) -> None:
        """Accept the exact class file selected by an internal stage."""
        stage = train_spec()
        run, _ = run_spec([("train", stage)])

        verify_config_type_references(
            run,
            {"train": stage},
            fetcher=lambda _: config_type_source("train"),
        )

    def test_config_type_rejects_changed_source_bytes(self) -> None:
        """Reject source bytes that differ from the frozen class identity."""
        stage = train_spec()
        run, _ = run_spec([("train", stage)])

        with self.assertRaisesRegex(VerificationError, "source verification"):
            verify_config_type_references(
                run,
                {"train": stage},
                fetcher=lambda _: b'class Changed:\n    """Changed bytes."""\n',
            )


class StoredInputSelectionTests(unittest.TestCase):
    """Verify promoted checkpoint selections and their producer lineage."""

    def test_stored_checkpoint_pair_selects_one_run_and_stage(self) -> None:
        """Verify that stored checkpoint pair selects one run and stage."""
        payload = train_spec().model_dump(mode="python")
        payload["inputs"].update(
            {
                keys.MODEL: {
                    "kind": "stored",
                    "data_role": "train",
                    "pointer": resolved_pointer(
                        "inputs/models/toy/parameters.pointer.yaml"
                    ),
                    "path": "inputs/models/toy/parameters.bin",
                },
                keys.RESUME_STATE: {
                    "kind": "stored",
                    "data_role": "train",
                    "pointer": resolved_pointer(
                        "inputs/models/toy/resume_state.pointer.yaml"
                    ),
                    "path": "inputs/models/toy/resume_state.bin",
                },
            }
        )
        spec = TrainApplication.model_validate(payload)

        run_reference = RunFile.at(
            sha256="3" * 64,
            bytes=100,
            stored_at=StoredFile(
                snapshot=HuggingFaceStageResultSnapshotRef(
                    repository=HF_REPOSITORY, commit="4" * 40, repo_type="dataset"
                ),
                path=f"{RUN_ROOT}/resolved.yaml",
            ),
        )
        model_pointer = ArtifactPointer(
            run=run_reference,
            artifact=StageArtifactRef(stage_id="train", artifact_name=keys.MODEL),
        )
        state_pointer = ArtifactPointer(
            run=run_reference,
            artifact=StageArtifactRef(
                stage_id="train",
                artifact_name=keys.RESUME_STATE,
            ),
        )

        verify_stored_input_selections(
            "train_resume",
            spec,
            {
                keys.MODEL: model_pointer,
                keys.RESUME_STATE: state_pointer,
            },
        )

        # The producer verifier authenticates each address before this join.
        assert is_huggingface_file(run_reference.stored_at)
        moved = run_reference.model_copy(
            update={
                "stored_at": StoredFile(
                    snapshot=run_reference.stored_at.snapshot.model_copy(
                        update={"commit": "5" * 40}
                    ),
                    path=run_reference.stored_at.path,
                )
            }
        )
        relocated = state_pointer.model_copy(update={"run": moved})
        self.assertNotEqual(moved.stored_at, run_reference.stored_at)
        self.assertEqual(relocated.occurrence(), state_pointer.occurrence())
        self.assertNotEqual(relocated.occurrence(), model_pointer.occurrence())

        def check_state(candidate: ArtifactPointer) -> None:
            verify_stored_input_selections(
                "train_resume",
                spec,
                {
                    keys.MODEL: model_pointer,
                    keys.RESUME_STATE: candidate,
                },
            )

        check_state(relocated)
        with self.assertRaisesRegex(VerificationError, "select resume_state"):
            check_state(model_pointer)
        with self.assertRaisesRegex(VerificationError, "one producer stage"):
            check_state(
                relocated.model_copy(
                    update={
                        "artifact": relocated.artifact.model_copy(
                            update={"stage_id": "different"}
                        )
                    }
                )
            )
        with self.assertRaisesRegex(VerificationError, "one resolved run"):
            check_state(
                relocated.model_copy(
                    update={"run": moved.model_copy(update={"bytes": 101})}
                )
            )
        other_run = moved.model_copy(update={"sha256": "6" * 64})
        with self.assertRaisesRegex(VerificationError, "one resolved run"):
            verify_stored_input_selections(
                "train_resume",
                spec,
                {
                    keys.MODEL: model_pointer,
                    keys.RESUME_STATE: state_pointer.model_copy(
                        update={"run": other_run}
                    ),
                },
            )


class FutureInputVerificationTests(unittest.TestCase):
    """Verify same-run artifact selections from completed producer stages."""

    def test_future_input_selects_named_artifact_from_recorded_producer(self) -> None:
        """Verify that future input selects named artifact from recorded producer."""
        build = build_spec().model_copy(update={"inputs": {}})
        train = train_spec(future_prior=True)
        run, _ = run_spec([("build", build), ("train", train)])
        lock_raw = b"lockfile"
        prior_raw = b"prior tensor"
        build_source_raw = b"def build_prior(context):\n    pass\n"
        train_source_raw = b"def fit(context):\n    pass\n"

        producer_stage = StageResultRef(
            stage_id="build",
            snapshot=snapshot(),
            resolved_spec=SnapshotFileRef(
                path=f"{RUN_ROOT}/stages/build/resolved.yaml",
                sha256="e" * 64,
                bytes=100,
            ),
        )
        consumer_stage = StageResultRef(
            stage_id="train",
            snapshot=snapshot(commit="d" * 40),
            resolved_spec=SnapshotFileRef(
                path=f"{RUN_ROOT}/stages/train/resolved.yaml",
                sha256="f" * 64,
                bytes=100,
            ),
        )

        build_invocation, build_invocation_raw = invocation_evidence(
            run,
            "build",
            build,
            inputs={},
            started_at=datetime(2026, 8, 21, 12, 5, tzinfo=UTC),
            completed_at=datetime(2026, 8, 21, 12, 15, tzinfo=UTC),
        )
        train_invocation, train_invocation_raw = invocation_evidence(
            run,
            "train",
            train,
            inputs={"prior": str(build.outputs["prior"].path)},
            started_at=datetime(2026, 8, 21, 12, 25, tzinfo=UTC),
            completed_at=datetime(2026, 8, 21, 12, 35, tzinfo=UTC),
        )
        resolved_build = ComputationResult(
            kind="build",
            application=run.stages[0].resolve(git_file(f"{RUN_ROOT}/spec.yaml")),
            completion=ExecutedStageCompletion(
                source=resolved_git(
                    build_source_raw,
                    str(build.implementation.path),
                ),
                env=resolved_environment(lock_raw),
                execution_context=execution_context(),
                startup=startup_receipt(run),
                invocation=build_invocation,
                command=("python", "-m", "viper._workers.stages"),
            ),
            inputs={},
            artifacts={
                "prior": ResolvedSingleFileArtifact(
                    kind="file",
                    relative_path=build.outputs["prior"].relative_path,
                    file=SnapshotFileRef(
                        path=str(build.outputs["prior"].path),
                        sha256=sha256(prior_raw),
                        bytes=len(prior_raw),
                    ),
                )
            },
            completed_at=datetime(2026, 8, 21, 12, 20, tzinfo=UTC),
        )
        resolved_train = ComputationResult(
            kind="train",
            application=run.stages[1].resolve(git_file(f"{RUN_ROOT}/spec.yaml")),
            completion=ExecutedStageCompletion(
                source=resolved_git(
                    train_source_raw,
                    str(train.implementation.path),
                ),
                env=resolved_environment(lock_raw),
                execution_context=execution_context(),
                startup=startup_receipt(run),
                invocation=train_invocation,
                command=("python", "-m", "viper._workers.stages"),
            ),
            inputs={
                "prior": ResolvedProducerInputRef(
                    producer=producer_stage, name="prior"
                ),
            },
            artifacts={
                keys.MODEL: ResolvedSingleFileArtifact(
                    kind="file",
                    relative_path=train.outputs[keys.MODEL].relative_path,
                    file=SnapshotFileRef(
                        path=str(train.outputs[keys.MODEL].path),
                        sha256="1" * 64,
                        bytes=1,
                    ),
                ),
                keys.RESUME_STATE: ResolvedSingleFileArtifact(
                    kind="file",
                    relative_path=train.outputs[keys.RESUME_STATE].relative_path,
                    file=SnapshotFileRef(
                        path=str(train.outputs[keys.RESUME_STATE].path),
                        sha256="2" * 64,
                        bytes=1,
                    ),
                ),
            },
            completed_at=datetime(2026, 8, 21, 12, 40, tzinfo=UTC),
        )
        attempt = RunAttempt(
            attempt_id=1,
            purpose="run",
            status="succeeded",
            started_at=datetime(2026, 8, 21, 12, tzinfo=UTC),
            completed_at=datetime(2026, 8, 21, 13, tzinfo=UTC),
            resolved_stages=(producer_stage, consumer_stage),
            invocations=(build_invocation, train_invocation),
            journal=attempt_journal(1),
            measurement_files=(),
            log_files=(),
            failure=None,
        )

        failed_attempt = attempt.model_copy(
            update={
                "status": "failed",
                "failure": AttemptFailure(
                    code="execution_failed",
                    stage_id=None,
                    message="later stage failed",
                    occurred_at=datetime(2026, 8, 21, 12, 59, tzinfo=UTC),
                ),
            }
        )
        failed_verified = _verify_producer_inputs(
            {"build": resolved_build, "train": resolved_train},
            {"build": build, "train": train},
            attempt=failed_attempt,
            session=VerificationSession(
                POLICY,
                RecordResolver(
                    lambda location: {str(build.outputs["prior"].path): prior_raw}[
                        location.path
                    ]
                ),
            ),
        )
        self.assertEqual(
            failed_verified["train"]["prior"].files[0].content,
            prior_raw,
        )


if __name__ == "__main__":
    unittest.main()


def test_pointer_producer_reuses_structural_proof_without_payloads(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Do not recursively reverify one immutable producer in the same execution."""
    run_reference = RunFile.model_construct(
        kind="resolved_run",
        sha256="d" * 64,
        bytes=1,
        stored_at=git_file(f"{RUN_ROOT}/resolved.yaml"),
    )
    pointer = ArtifactPointer.model_construct(run=run_reference)
    placeholder: Any = object()
    calls = 0

    def verify_once(*args: object, **kwargs: object) -> VerifiedProducerRun:
        """Return one expensive producer proof and count its executions."""
        nonlocal calls
        del args, kwargs
        calls += 1
        return VerifiedProducerRun(
            result=placeholder,
            plan=placeholder,
            attempts=(),
            resolved_stages={},
        )

    monkeypatch.setattr(
        "viper.verification._verify_pointer_producer_structure",
        verify_once,
    )
    fetcher = RunFetcher(
        tmp_path,
        ArtifactStore(tmp_path),
        str(REPOSITORY),
    )

    first = verify_pointer_producer(pointer, policy=POLICY, fetcher=fetcher)
    second = verify_pointer_producer(pointer, policy=POLICY, fetcher=fetcher)
    restrictive = verify_pointer_producer(
        pointer,
        policy=VerificationPolicy(trusted_source_repositories=frozenset()),
        fetcher=fetcher,
    )

    assert first is second
    assert restrictive is not first
    assert calls == 2
    assert first.result is placeholder
    assert first.resolved_stages == {}
    assert not hasattr(first, "inputs")


def test_pointer_producer_structure_skips_unselected_payloads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify producer structure while leaving artifact bytes to the selector."""
    resolved_raw = b"resolved run"
    pointer = ArtifactPointer.model_construct(
        run=RunFile.model_construct(
            kind="resolved_run",
            sha256=hashlib.sha256(resolved_raw).hexdigest(),
            bytes=len(resolved_raw),
            stored_at=git_file(f"{RUN_ROOT}/resolved.yaml"),
        )
    )
    resolved_run = SimpleNamespace(
        spec=object(),
        status="succeeded",
        successful_attempt_id=1,
    )
    stage_reference = SimpleNamespace(stage_id="build")
    run = SimpleNamespace(
        estimator=SimpleNamespace(stage_id="build", artifact_name="dataset"),
        stages=(stage_reference,),
    )
    plan = SimpleNamespace(run=run, reference=object(), stages={"build": object()})
    attempt = SimpleNamespace(
        attempt_id=1, status="succeeded", resolved_stages=(stage_reference,)
    )
    stage = SimpleNamespace(artifacts={"dataset": object()})
    received_payload_modes: list[bool] = []

    monkeypatch.setattr(
        "viper.verification.RunResult.model_validate",
        lambda raw: resolved_run,
    )
    monkeypatch.setattr(
        "viper.verification.verify_run_plan",
        lambda *args, **kwargs: plan,
    )
    monkeypatch.setattr(
        "viper.verification.verify_run_attempt_references",
        lambda *args, **kwargs: (attempt,),
    )
    monkeypatch.setattr(
        "viper.verification.verify_attempt_journal",
        lambda *args, **kwargs: None,
    )

    def verify_stages(*args: object, **kwargs: object) -> dict[str, object]:
        del args
        received_payload_modes.append(bool(kwargs["verify_payloads"]))
        return {"build": stage}

    monkeypatch.setattr("viper.verification.verify_attempt_stages", verify_stages)

    producer = _verify_pointer_producer_structure(
        pointer.run,
        session=VerificationSession(
            POLICY, RecordResolver(lambda location: resolved_raw)
        ),
    )

    assert producer.resolved_stages == {"build": stage}
    assert received_payload_modes == [False]


def test_selected_download_retrieval_rejects_unaccepted_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject invalid HTTP policy before requesting selected artifact bytes."""
    request = http_request()
    retrieval = SimpleNamespace(
        request=request,
        response=SimpleNamespace(response_url=request.url, status=404),
    )
    stage = DownloadApplication.model_construct(policy=http_policy())
    resolved = DownloadResult.model_construct(retrievals={"dataset": retrieval})
    pointer = ArtifactPointer.model_construct(
        artifact=StageArtifactRef(stage_id="download", artifact_name="dataset")
    )
    producer: Any = SimpleNamespace(plan=SimpleNamespace(stages={"download": stage}))
    monkeypatch.setattr(
        "viper.verification.select_artifact_in_run",
        lambda *args, **kwargs: (None, None, resolved, None, None),
    )

    def reject_fetch(*args: object, **kwargs: object) -> None:
        """Expose any artifact request made before the policy refusal."""
        raise AssertionError("invalid HTTP policy triggered an artifact read")

    monkeypatch.setattr("viper.verification.verify_snapshot_artifact", reject_fetch)
    with pytest.raises(VerificationError, match="unaccepted status"):
        verify_producer_artifact(
            pointer,
            verified_run=producer,
            policy=POLICY,
            expected_data_role=None,
            fetcher=None,
        )


def test_pointer_producer_rejects_active_run_cycle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject a producer graph cycle before caching an incomplete proof."""
    pointer = ArtifactPointer.model_construct(
        run=RunFile.model_construct(
            kind="resolved_run",
            sha256="d" * 64,
            bytes=1,
            stored_at=git_file(f"{RUN_ROOT}/resolved.yaml"),
        )
    )

    def visit_self(*args, **kwargs):
        """Simulate a stored metadata back-edge without a hash collision."""
        return kwargs["session"].verify_producer(pointer.run)

    monkeypatch.setattr(
        "viper.verification._verify_pointer_producer_structure", visit_self
    )
    with pytest.raises(
        VerificationError, match="cycle in stored producer relationships"
    ):
        verify_pointer_producer(pointer, policy=POLICY, fetcher=None)


@pytest.mark.parametrize("kind", ["build", "diagnostic"])
def test_stage_tag_selects_config_before_decoding(kind: str) -> None:
    """Equal JSON shapes admit just the config type selected by the stage."""
    fields = build_spec().model_dump(mode="json")
    fields.update(kind=kind, config_type=config_type_ref(kind).model_dump(mode="json"))
    expected, wrong = (
        (config.BuildConfig, config.DiagnosticConfig)
        if kind == "build"
        else (config.DiagnosticConfig, config.BuildConfig)
    )
    application = TypeAdapter(StageApplicationUnion)
    selected = application.validate_python(fields)
    assert isinstance(selected, _BuildOrDiagnosticApplication)
    assert type(selected.config) is expected
    assert application.validate_json(selected.model_dump_json()) == selected
    with pytest.raises(ValidationError, match="config"):
        application.validate_python({**fields, "config": wrong()})
    del fields["kind"]
    with pytest.raises(ValidationError, match="kind"):
        application.validate_python(fields)


def test_proof_failure_retries_and_active_owner_beats_cache() -> None:
    """An active owner cannot reenter via a previously verified alias."""
    walk = _ProofWalk[str, int]("cycle")
    assert walk.walk("saved", lambda: 1, cycle_key="owner") == 1
    with pytest.raises(VerificationError, match="cycle"):
        walk.walk(
            "new",
            lambda: walk.walk("saved", lambda: 2, cycle_key="owner"),
            cycle_key="owner",
        )
    assert walk.walk("new", lambda: 3, cycle_key="owner") == 3
    assert walk.walk("new", lambda: 4, cycle_key="owner") == 3
    assert walk.walk("saved", lambda: 5, cycle_key="owner") == 1
    assert _ProofWalk[str, int]("cycle").walk("saved", lambda: 6) == 6
