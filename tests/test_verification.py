"""Focused tests for cross-record, file-identity, and lineage verification."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest
import torch
import yaml
from pydantic import HttpUrl, TypeAdapter

from tests.fixtures import (
    DEFAULT_ARTIFACT_LOADER_SOURCE,
    SyntheticSourceReader,
    artifact_loader_ref,
    config_type_ref,
    config_type_source,
    http_policy,
    http_request,
    metric_spec,
    python_environment,
    resume_state,
    stage_implementation_ref,
    verification_policy,
)
from viper import _subprocess as subprocess
from viper import config
from viper._schema import NonEmptyStr
from viper._source import RunFetcher
from viper._verification.attempt import (
    verify_attempt_files,
    verify_download_retrieval,
)
from viper._verification.plan import (
    verify_config_type_references,
    verify_run_plan_relationships,
    verify_run_spec,
    verify_stage_objectives,
    verify_stage_plan,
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
    ReplicateSpec,
    VariantSpec,
    stage_config_sha256,
)
from viper.ids import InputName
from viper.inputs import (
    FutureInputRef,
    InputRef,
    ResolvedProducerInputRef,
    StoredInputRef,
)
from viper.keys import Train as TrainKeys
from viper.metrics import MetricDependency, MetricObjectiveSpec, MetricSpec
from viper.outputs import OutputSpec
from viper.randomness import JaxKeyState
from viper.references import (
    ArtifactPointerRef,
    CallableRef,
    GitFileRef,
    GitSource,
    HuggingFaceFileRef,
    HuggingFaceStageResultSnapshotRef,
    ResolvedArtifactPointerRef,
    ResolvedFileRef,
    ResolvedGitFileRef,
    ResolvedStageInvocationRef,
    RunPlanRef,
    RunResultRef,
    SnapshotFileRef,
    StageResultRef,
)
from viper.resume import DataLoaderConfiguration
from viper.reuse import ExecutedStageCompletion
from viper.roles import DataRole
from viper.runs import (
    AttemptFailure,
    AttemptJournalRef,
    ResolvedAttemptRef,
    RunAttempt,
    RunPlan,
    RunResult,
    RunStageRef,
)
from viper.runtime import (
    CPUBackendContext,
    CPUComputeSpec,
    CPUContext,
    ExecutionContext,
    ExecutionPolicyRef,
    GCEBootImageRef,
    GCEEnvSpec,
    GCEHostContext,
    GeneratorInitializationReceipt,
    NativeLibraryContext,
    NativeThreadPoolContext,
    NumericalRuntimeContext,
    NumPyRandomnessSpec,
    ParallelismSpec,
    ProcessStartupReceipt,
    ReproducibilitySpec,
    ResolvedGCEEnv,
    RuntimeControlsReceipt,
    TorchDeterminismSpec,
    TorchPrecisionSpec,
    process_environment,
)
from viper.serialization import document_digest, semantic_document_digest
from viper.stages import (
    BuildApplication,
    ComputationResult,
    DiagnosticApplication,
    EvalApplication,
    StageContextBinding,
    StageInvocationReceipt,
    TrainApplication,
)
from viper.storage import ArtifactStore
from viper.verification import (
    VerificationSession,
    _verify_pointer_producer_structure,
    verify_attempt_future_inputs,
    verify_pointer_producer,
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


def attempt_journal(attempt_id: int) -> AttemptJournalRef:
    """Build one exact synthetic journal reference for an attempt fixture."""
    return AttemptJournalRef(
        sha256=sha256(ATTEMPT_JOURNAL_RAW),
        bytes=len(ATTEMPT_JOURNAL_RAW),
        stored_at=git_file(f"{RUN_ROOT}/attempts/{attempt_id}/journal.jsonl"),
    )


def attempt_reference(attempt: RunAttempt) -> tuple[ResolvedAttemptRef, bytes]:
    """Serialize one attempt and return its immutable fixture reference."""
    raw = yaml_bytes(attempt)
    return (
        ResolvedAttemptRef(
            sha256=sha256(raw),
            bytes=len(raw),
            stored_at=HuggingFaceFileRef(
                repository=HF_REPOSITORY,
                commit=SNAPSHOT_COMMIT,
                path=f"{RUN_ROOT}/attempts/{attempt.attempt_id}/resolved.yaml",
                repo_type="dataset",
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


def artifact_pointer(path: str) -> ArtifactPointerRef:
    """Build one canonical promoted-artifact pointer reference."""
    output_name = Path(path).parent.name
    return ArtifactPointerRef(
        repository=REPOSITORY,
        commit=GIT_COMMIT,
        path=f".viper/pointers/{SHA_A}/download/{output_name}.pointer.yaml",
    )


def environment() -> GCEEnvSpec:
    """Build the shared requested GCE environment."""
    return GCEEnvSpec(
        kind="gce",
        provisioning=GCEBootImageRef(
            project="viper-project",
            name="viper-image",
            id="123456",
        ),
        machine_type="n2-standard-8",
        compute=CPUComputeSpec(kind="cpu"),
        lockfile=git_file("uv.lock"),
        python_env=python_environment(),
    )


def reproducibility() -> ReproducibilitySpec:
    """Build the run-wide reproducibility controls."""
    return ReproducibilitySpec(
        determinism=TorchDeterminismSpec(
            deterministic_algorithms=True,
            deterministic_warn_only=False,
            cudnn_deterministic=True,
            cudnn_benchmark=False,
            cublas_workspace_config=":4096:8",
        ),
        precision=TorchPrecisionSpec(
            float32_matmul_precision="highest",
            cudnn_allow_tf32=False,
            autocast_enabled=False,
            autocast_dtype=None,
        ),
        parallelism=ParallelismSpec(
            process_count=1,
            torch_intraop_threads=1,
            torch_interop_threads=1,
            dataloader=DataLoaderConfiguration(
                workers=0,
                prefetch_factor=None,
                persistent_workers=False,
                in_order=True,
            ),
        ),
        numpy_randomness=NumPyRandomnessSpec(
            generators={"training": "PCG64"},
            capture_legacy_global=True,
        ),
    )


def execution_context(seed: int = 42) -> ExecutionContext:
    """Build the runtime context observed by one stage."""
    return ExecutionContext(
        host=GCEHostContext(
            provider="gce",
            project_id="viper-project",
            provisioning=GCEBootImageRef(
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
        backend=CPUBackendContext(kind="cpu", device="cpu"),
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


def resolved_git(raw: bytes, path: str) -> ResolvedGitFileRef:
    """Bind exact bytes to their immutable Git location."""
    return ResolvedGitFileRef(
        sha256=sha256(raw),
        bytes=len(raw),
        stored_at=git_file(path),
    )


def resolved_pointer(path: str) -> ResolvedArtifactPointerRef:
    """Build one resolved artifact-pointer reference."""
    raw = b"pointer"
    return ResolvedArtifactPointerRef(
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
    estimator_artifact: str = TrainKeys.MODEL,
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
        elif isinstance(spec, BuildApplication):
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
        execution_policy=ExecutionPolicyRef(mode="custom"),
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
        inputs["prior"] = FutureInputRef(
            kind="future",
            producer_stage_id="build",
            name="prior",
        )
    else:
        inputs["training_dataset"] = StoredInputRef(
            kind="stored",
            pointer=artifact_pointer("inputs/datasets/replogle/current.pointer.yaml"),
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
            TrainKeys.MODEL: OutputSpec(
                kind="file",
                path=(f"{RUN_ROOT}/artifacts/train/model/parameters.safetensors"),
                relative_path="parameters.safetensors",
                loader=loader_ref("parameters"),
                data_role=DataRole.TRAIN,
            ),
            TrainKeys.RESUME_STATE: OutputSpec(
                kind="file",
                path=f"{RUN_ROOT}/artifacts/train/resume_state/resume_state.pt",
                relative_path="resume_state.pt",
                loader=loader_ref("resume_state"),
                data_role=DataRole.TRAIN,
            ),
        },
    )


def build_spec() -> BuildApplication:
    """Build a valid prior-construction request."""
    return BuildApplication(
        implementation=stage_implementation_ref(
            "domain/prior_builder.py",
            b"def build_prior(context):\n    pass\n",
            symbol="build_prior",
        ),
        config_type=config_type_ref("build"),
        inputs={
            "depmap": StoredInputRef(
                kind="stored",
                pointer=artifact_pointer("inputs/priors/depmap/current.pointer.yaml"),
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
        provisioning=GCEBootImageRef(
            project="viper-project",
            name="viper-image",
            id="123456",
        ),
        machine_type="n2-standard-8",
        compute=CPUComputeSpec(kind="cpu"),
        lockfile=resolved_git(lock_raw, "uv.lock"),
        python_env=python_environment(),
    )


def startup_receipt(run: RunPlan) -> ProcessStartupReceipt:
    """Build the minimum valid CPU startup evidence for one test run."""
    generators = [
        GeneratorInitializationReceipt(
            family="python",
            seed=run.seed,
            state_sha256="1" * 64,
        ),
        GeneratorInitializationReceipt(
            family="torch_cpu",
            seed=run.seed,
            state_sha256="2" * 64,
        ),
    ]
    generators.extend(
        GeneratorInitializationReceipt(
            family="numpy_generator",
            seed=run.seed,
            name=name,
            state_sha256="3" * 64,
        )
        for name in sorted(run.reproducibility.numpy_randomness.generators)
    )
    if run.reproducibility.numpy_randomness.capture_legacy_global:
        generators.append(
            GeneratorInitializationReceipt(
                family="numpy_legacy",
                seed=run.seed,
                state_sha256="4" * 64,
            )
        )
    return ProcessStartupReceipt(
        env=process_environment(
            run.seed,
            run.reproducibility,
            CPUComputeSpec(),
        ),
        reproducibility=run.reproducibility,
        generators=tuple(generators),
        observed_controls=RuntimeControlsReceipt(
            backend="cpu",
            deterministic_algorithms=run.reproducibility.determinism.deterministic_algorithms,
            deterministic_warn_only=run.reproducibility.determinism.deterministic_warn_only,
            cudnn_deterministic=run.reproducibility.determinism.cudnn_deterministic,
            cudnn_benchmark=run.reproducibility.determinism.cudnn_benchmark,
            cudnn_allow_tf32=run.reproducibility.precision.cudnn_allow_tf32,
            float32_matmul_precision=run.reproducibility.precision.float32_matmul_precision,
            torch_interop_threads=run.reproducibility.parallelism.torch_interop_threads,
            torch_intraop_threads=run.reproducibility.parallelism.torch_intraop_threads,
            autocast_enabled=run.reproducibility.precision.autocast_enabled,
            autocast_dtype=run.reproducibility.precision.autocast_dtype,
        ),
    )


def invocation_evidence(
    run: RunPlan,
    stage_id: str,
    stage: TrainApplication | BuildApplication,
    *,
    inputs: dict[str, str],
    started_at: datetime,
    completed_at: datetime,
) -> tuple[ResolvedStageInvocationRef, bytes]:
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
    reference = ResolvedStageInvocationRef(
        sha256=sha256(raw),
        bytes=len(raw),
        stored_at=HuggingFaceFileRef(
            repository=HF_REPOSITORY,
            commit=SNAPSHOT_COMMIT,
            repo_type="dataset",
            path=path,
        ),
    )
    return reference, raw


class FileVerificationTests(unittest.TestCase):
    """Verify byte identity, artifact loading, and resume records."""

    def test_artifact_loader_uses_the_consumer_materialization_path(self) -> None:
        """Verify that artifact loader uses the consumer materialization path."""
        loader_raw = (
            b"def load(path):\n"
            b"    assert path.as_posix().endswith("
            b"'/inputs/models/strand/selected.bin')\n"
            b"    return path.read_bytes()\n"
        )
        base = train_spec()
        outputs = dict(base.outputs)
        outputs[TrainKeys.MODEL] = outputs[TrainKeys.MODEL].model_copy(
            update={"loader": loader_ref("parameters", loader_raw)}
        )
        spec = base.model_copy(
            update={
                "metric_ids": ("training_loss",),
                "outputs": type(base.outputs).model_validate(outputs),
            }
        )
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[TrainKeys.MODEL]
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
        consumer_path = "inputs/models/strand/selected.bin"

        validation = load_verified_artifact(
            run,
            declaration,
            TrainKeys.MODEL,
            verified,
            policy=POLICY,
            materialization_path=consumer_path,
            fetcher=SyntheticSourceReader(lambda _: loader_raw),
        )

        self.assertEqual(validation.guarantee, "artifact.loadability")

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
                TrainKeys.MODEL,
                verified,
                policy=POLICY,
                materialization_path=consumer_path,
                fetcher=lambda _: loader_raw,
            )

    def test_artifact_loader_requires_explicit_source_trust(self) -> None:
        """Reject loader execution when the source repository is not trusted."""
        spec = train_spec()
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[TrainKeys.MODEL]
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
                TrainKeys.MODEL,
                verified,
                policy=VerificationPolicy(trusted_source_repositories=frozenset()),
                fetcher=lambda _: b"def load(path): return path.read_bytes()\n",
            )

    def test_artifact_loader_rejects_same_length_source_tampering(self) -> None:
        """Reject loader bytes whose SHA-256 differs at the same byte count."""
        spec = train_spec()
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[TrainKeys.MODEL]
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
                TrainKeys.MODEL,
                verified,
                policy=POLICY,
                fetcher=SyntheticSourceReader(lambda _: bytes(tampered)),
            )

    def test_artifact_loader_failure_rejects_loadability(self) -> None:
        """Reject a verified representation that its frozen loader cannot load."""
        loader_raw = b"def load(path):\n    raise ValueError('broken')\n"
        base = train_spec()
        outputs = dict(base.outputs)
        outputs[TrainKeys.MODEL] = outputs[TrainKeys.MODEL].model_copy(
            update={"loader": loader_ref("parameters", loader_raw)}
        )
        spec = base.model_copy(
            update={"outputs": type(base.outputs).model_validate(outputs)}
        )
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[TrainKeys.MODEL]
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
                TrainKeys.MODEL,
                verified,
                policy=POLICY,
                fetcher=SyntheticSourceReader(lambda _: loader_raw),
            )

    def test_resume_state_requires_the_reserved_value_schema(self) -> None:
        """Reject a loadable resume_state value outside the reserved schema."""
        loader_raw = b"def load(path):\n    return {}\n"
        base = train_spec()
        outputs = dict(base.outputs)
        outputs[TrainKeys.RESUME_STATE] = outputs[TrainKeys.RESUME_STATE].model_copy(
            update={"loader": loader_ref("resume_state", loader_raw)}
        )
        spec = base.model_copy(
            update={"outputs": type(base.outputs).model_validate(outputs)}
        )
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[TrainKeys.RESUME_STATE]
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
                TrainKeys.RESUME_STATE,
                verified,
                policy=POLICY,
                fetcher=SyntheticSourceReader(lambda _: loader_raw),
            )

    def test_resume_state_loader_accepts_numpy_sampling_counters(self) -> None:
        """Load a frozen weights-only callable over NumPy-backed resume bytes."""
        loader_raw = (
            b"import torch\n"
            b"def load(path):\n"
            b"    return torch.load(path, map_location='cpu', weights_only=True)\n"
        )
        base = train_spec()
        outputs = dict(base.outputs)
        outputs[TrainKeys.RESUME_STATE] = outputs[TrainKeys.RESUME_STATE].model_copy(
            update={"loader": loader_ref("resume_state", loader_raw)}
        )
        spec = base.model_copy(
            update={"outputs": type(base.outputs).model_validate(outputs)}
        )
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[TrainKeys.RESUME_STATE]
        saved = resume_state()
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
            TrainKeys.RESUME_STATE,
            verified,
            policy=POLICY,
            fetcher=SyntheticSourceReader(lambda _: loader_raw),
        )
        self.assertEqual(validation.guarantee, "artifact.semantic.resume_state")

    def test_resume_state_must_match_run_dataloader(self) -> None:
        """Verify that resume state must match run dataloader."""
        spec = train_spec()
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[TrainKeys.RESUME_STATE]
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
                TrainKeys.RESUME_STATE,
                verified,
                policy=POLICY,
                fetcher=SyntheticSourceReader(lambda _: loader_raw),
            )

    def test_resume_state_must_match_run_randomness_controls(self) -> None:
        """Match the saved generator and key identities to the run."""
        spec = train_spec()
        run, _ = run_spec([("train", spec)])
        declaration = spec.outputs[TrainKeys.RESUME_STATE]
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
        numpy_state = rng.numpy
        mismatches = (
            (
                "artifact.semantic.resume_state: NumPy generator names differ",
                run,
                rng.model_copy(
                    update={"numpy": numpy_state.model_copy(update={"generators": {}})}
                ),
            ),
            (
                "artifact.semantic.resume_state: legacy NumPy state differs",
                run,
                rng.model_copy(
                    update={
                        "numpy": numpy_state.model_copy(update={"legacy_global": None})
                    }
                ),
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
                declaration = spec.outputs[TrainKeys.RESUME_STATE].model_copy(
                    update={"loader": loader_ref("resume_state", loader_raw)}
                )

                with self.assertRaisesRegex(VerificationError, message):
                    load_verified_artifact(
                        selected_run,
                        declaration,
                        TrainKeys.RESUME_STATE,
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
        seen: list[HuggingFaceFileRef] = []

        def fetcher(location: object) -> bytes:
            """Return fixture bytes for one storage location."""
            self.assertIsInstance(location, HuggingFaceFileRef)
            assert isinstance(location, HuggingFaceFileRef)
            seen.append(location)
            return raw

        content = read_snapshot_file(
            snapshot(),
            SnapshotFileRef.model_validate(reference),
            fetcher=fetcher,
        )

        self.assertEqual(content, raw)
        self.assertEqual(seen[0].commit, SNAPSHOT_COMMIT)


class RunAndStageVerificationTests(unittest.TestCase):
    """Verify resolved run, stage, attempt, measurement, and log relationships."""

    def test_resolved_run_spec_is_loaded_from_its_reference(self) -> None:
        """Verify that resolved run spec is loaded from its reference."""
        spec = train_spec()
        run, _ = run_spec([("train", spec)])
        raw = yaml_bytes(run)
        run_reference = RunPlanRef(
            sha256=sha256(raw),
            bytes=len(raw),
            stored_at=git_file(f"{RUN_ROOT}/spec.yaml"),
        )
        record = RunResult.model_construct(spec=run_reference)

        self.assertEqual(
            verify_run_spec(record, fetcher=lambda _: raw),
            run,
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
            verify_run_spec(duplicate_record, fetcher=lambda _: duplicate_raw)

    def test_resolved_run_spec_uses_the_source_repository(self) -> None:
        """Verify that resolved run spec uses the source repository."""
        spec = train_spec()
        run, _ = run_spec([("train", spec)])
        raw = yaml_bytes(run)
        location = git_file(f"{RUN_ROOT}/spec.yaml").model_copy(
            update={"repository": "https://github.com/example/other"}
        )
        record = RunResult.model_construct(
            spec=RunPlanRef(
                sha256=sha256(raw),
                bytes=len(raw),
                stored_at=location,
            )
        )

        with self.assertRaisesRegex(VerificationError, "one Git repository"):
            verify_run_spec(record, fetcher=lambda _: raw)

    def test_stage_plan_loads_named_future_artifact(self) -> None:
        """Verify that stage plan loads named future artifact."""
        build = build_spec()
        train = train_spec(future_prior=True)
        run, documents = run_spec([("build", build), ("train", train)])
        run_reference = RunPlanRef(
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
        run_reference = RunPlanRef(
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
                "kind": "future",
                "producer_stage_id": "train",
                "name": TrainKeys.MODEL,
            },
            "second_model": {
                "kind": "future",
                "producer_stage_id": "train_02",
                "name": TrainKeys.MODEL,
            },
        }
        consumer = BuildApplication.model_validate(consumer_payload)
        run, documents = run_spec(
            [("train", first), ("train_02", second), ("build", consumer)]
        )
        run_reference = RunPlanRef(
            sha256="f" * 64,
            bytes=1,
            stored_at=git_file(f"{RUN_ROOT}/spec.yaml"),
        )

        with self.assertRaisesRegex(VerificationError, "future input paths"):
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
        outputs[TrainKeys.MODEL] = outputs[TrainKeys.MODEL].model_copy(
            update={"loader": loader_ref("parameters", loader_raw)}
        )
        outputs[TrainKeys.RESUME_STATE] = outputs[TrainKeys.RESUME_STATE].model_copy(
            update={"loader": loader_ref("resume_state", loader_raw)}
        )
        spec = spec.model_copy(
            update={"outputs": type(spec.outputs).model_validate(outputs)}
        )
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
                TrainKeys.MODEL: ResolvedSingleFileArtifact(
                    kind="file",
                    relative_path=spec.outputs[TrainKeys.MODEL].relative_path,
                    file=SnapshotFileRef(
                        path=str(spec.outputs[TrainKeys.MODEL].path),
                        sha256=sha256(model_raw),
                        bytes=len(model_raw),
                    ),
                ),
                TrainKeys.RESUME_STATE: ResolvedSingleFileArtifact(
                    kind="file",
                    relative_path=spec.outputs[TrainKeys.RESUME_STATE].relative_path,
                    file=SnapshotFileRef(
                        path=str(spec.outputs[TrainKeys.RESUME_STATE].path),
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
            str(spec.outputs[TrainKeys.MODEL].path): model_raw,
            str(spec.outputs[TrainKeys.RESUME_STATE].path): resume_raw,
            "project/loaders/parameters.py": loader_raw,
            "project/loaders/resume_state.py": loader_raw,
            attempt_ref.stored_at.path: attempt_raw,
        }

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
        """Verify that attempt measurements and logs are verified."""
        spec = train_spec().model_copy(update={"metric_ids": ("training_loss",)})
        run, _ = run_spec([("train", spec)])
        measured_at = datetime(2026, 8, 21, 12, 30, tzinfo=UTC)
        measurement_raw = (
            '{"run_id":"01ARZ3NDEKTSV4RRFFQ69G5FAV",'
            '"attempt_id":1,"stage_id":"train",'
            '"metric_id":"training_loss","value":0.1,'
            f'"measured_at":"{measured_at.isoformat()}"}}\n'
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
                    stored_at=HuggingFaceFileRef(
                        repository=HF_REPOSITORY,
                        commit=SNAPSHOT_COMMIT,
                        path=(
                            f"{RUN_ROOT}/attempts/1/measurements/"
                            "train.training_loss.jsonl"
                        ),
                        repo_type="dataset",
                    ),
                ),
            ),
            log_files=(
                ResolvedFileRef(
                    sha256=sha256(log_raw),
                    bytes=len(log_raw),
                    stored_at=HuggingFaceFileRef(
                        repository=HF_REPOSITORY,
                        commit=SNAPSHOT_COMMIT,
                        path=f"{RUN_ROOT}/attempts/1/logs/train.stdout.log",
                        repo_type="dataset",
                    ),
                ),
            ),
            failure=None,
        )
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(metric_spec("training_loss", "training"),),
        )
        documents = {
            f"{RUN_ROOT}/attempts/1/measurements/"
            "train.training_loss.jsonl": measurement_raw,
            f"{RUN_ROOT}/attempts/1/logs/train.stdout.log": log_raw,
        }

        measurements = verify_attempt_files(
            attempt,
            run,
            experiment,
            {"train": spec},
            resolved_stages={},
            fetcher=lambda location: documents[location.path],
        )

        self.assertEqual(len(measurements), 1)
        self.assertEqual(measurements[0].value, 0.1)

        split_snapshot = attempt.model_copy(
            update={
                "log_files": (
                    attempt.log_files[0].model_copy(
                        update={
                            "stored_at": attempt.log_files[0].stored_at.model_copy(
                                update={"commit": "d" * 40}
                            )
                        }
                    ),
                )
            }
        )
        with self.assertRaisesRegex(VerificationError, "one immutable snapshot"):
            verify_attempt_files(
                split_snapshot,
                run,
                experiment,
                {"train": spec},
                resolved_stages={},
                fetcher=lambda location: documents[location.path],
            )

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
                    stored_at=HuggingFaceFileRef(
                        repository=HF_REPOSITORY,
                        commit=SNAPSHOT_COMMIT,
                        path=f"{RUN_ROOT}/attempts/1/logs/train.stderr.log",
                        repo_type="dataset",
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
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(metric_spec("training_loss", "training"),),
        )

        measurements = verify_attempt_files(
            attempt,
            run,
            experiment,
            {"train": spec},
            resolved_stages={},
            fetcher=lambda _: log_raw,
        )

        self.assertEqual(measurements, ())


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
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(),
        )
        variant = VariantSpec(
            experiment_id="e001_strand",
            variant_id="baseline",
            levels={},
            config_digests={"build": stage_config_sha256("build", build.config)},
        )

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
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(),
        )
        variant = VariantSpec(
            experiment_id="e001_strand",
            variant_id="baseline",
            levels={},
            config_digests={"build": stage_config_sha256("build", build.config)},
        )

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
        build_with_model = build.model_copy(
            update={"outputs": type(build.outputs).model_validate({"model": model})}
        )
        run, _ = run_spec(
            [("build", build_with_model)],
            estimator_stage="build",
        )
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(),
        )
        variant = VariantSpec(
            experiment_id="e001_strand",
            variant_id="baseline",
            levels={},
            config_digests={"build": stage_config_sha256("build", build.config)},
        )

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
        build = build.model_copy(
            update={"outputs": type(build.outputs).model_validate({"model": model})}
        )
        run, _ = run_spec([("build", build)], estimator_stage="build")
        run = run.model_copy(
            update={
                "benchmark_id": "benchmark",
            }
        )
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(),
        )
        variant = VariantSpec(
            experiment_id="e001_strand",
            variant_id="baseline",
            levels={},
            config_digests={"build": stage_config_sha256("build", build.config)},
        )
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
        diagnostic = DiagnosticApplication(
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
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(),
        )
        variant = VariantSpec(
            experiment_id="e001_strand",
            variant_id="baseline",
            levels={},
            config_digests={
                "diagnose": stage_config_sha256("diagnostic", diagnostic.config)
            },
        )

        verify_run_plan_relationships(
            run, experiment, variant, None, {"diagnose": diagnostic}
        )

    def test_training_accepts_validation_inputs_and_preserves_the_role(self) -> None:
        """Allow validation-guided training when every output stays validation."""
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
                        pointer=artifact_pointer(
                            "inputs/datasets/replogle_validation/current.pointer.yaml"
                        ),
                        path=("inputs/datasets/replogle_validation/dataset.h5ad"),
                        data_role=DataRole.VALIDATION,
                    ),
                },
                "outputs": type(train.outputs).model_validate(
                    {
                        name: output.model_copy(
                            update={"data_role": DataRole.VALIDATION}
                        )
                        for name, output in train.outputs.items()
                    }
                ),
            }
        )
        run, _ = run_spec([("train", train)])
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(metric_spec("training_loss", "training"),),
        )
        variant = VariantSpec(
            experiment_id="e001_strand",
            variant_id="baseline",
            levels={},
            config_digests={"train": stage_config_sha256("train", train.config)},
        )

        verify_run_plan_relationships(
            run,
            experiment,
            variant,
            None,
            {"train": train},
        )

        # The output container identifies checkpoint roles, not data provenance.
        # Keeping model/resume_state names must not permit a validation downgrade.
        for name in ("model", "resume_state"):
            with self.subTest(output=name):
                outputs = type(train.outputs).model_validate(
                    {
                        output_name: declared.model_copy(
                            update={"data_role": DataRole.TRAIN}
                        )
                        if output_name == name
                        else declared
                        for output_name, declared in train.outputs.items()
                    }
                )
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
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(),
        )
        variant = VariantSpec(
            experiment_id="e001_strand",
            variant_id="baseline",
            levels={},
            config_digests={"train": stage_config_sha256("train", train.config)},
        )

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
                "outputs": type(build.outputs).model_validate(
                    {"prior": prior.model_copy(update={"data_role": DataRole.TEST})}
                )
            }
        )
        train = train_spec(future_prior=True)
        run, _ = run_spec([("build", build), ("train", train)])
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(),
        )
        variant = VariantSpec(
            experiment_id="e001_strand",
            variant_id="baseline",
            levels={},
            config_digests={
                "build": stage_config_sha256("build", build.config),
                "train": stage_config_sha256("train", train.config),
            },
        )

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
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(),
        )
        variant = VariantSpec(
            experiment_id="e001_strand",
            variant_id="baseline",
            levels={},
            config_digests={
                "build": stage_config_sha256("build", build.config),
                "train": stage_config_sha256("train", train.config),
            },
        )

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
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(metric_spec("training_loss", "training"),),
        )
        variant = VariantSpec(
            experiment_id="e001_strand",
            variant_id="baseline",
            levels={},
            config_digests={"train": stage_config_sha256("train", train.config)},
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
                message = (
                    "config does not match"
                    if set(changed) == {"train"}
                    else "config digests must match"
                )
                with self.assertRaisesRegex(VerificationError, message):
                    verify_run_plan_relationships(
                        run, experiment, mismatched_variant, None, {"train": train}
                    )

    def test_environment_lockfiles_belong_to_the_source_snapshot(self) -> None:
        """Bind environment lockfiles to the implementation source snapshot."""
        train = train_spec()
        run, _ = run_spec([("train", train)])
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(metric_spec("pearson_correlation", "evaluation"),),
        )
        variant = VariantSpec(
            experiment_id="e001_strand",
            variant_id="baseline",
            levels={},
            config_digests={"train": stage_config_sha256("train", train.config)},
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
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(metric_spec("training_loss", "training"),),
        )
        variant = VariantSpec(
            experiment_id="e001_strand",
            variant_id="baseline",
            levels={},
            config_digests={"train": stage_config_sha256("train", train.config)},
        )
        input_ref = train.inputs["training_dataset"]
        if not isinstance(input_ref, StoredInputRef):
            self.fail("training_dataset must be a stored input")
        earlier_input = input_ref.model_copy(
            update={
                "pointer": input_ref.pointer.model_copy(update={"commit": "d" * 40})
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
                "model": FutureInputRef(
                    kind="future",
                    producer_stage_id="train",
                    name=TrainKeys.MODEL,
                ),
                "test": StoredInputRef(
                    kind="stored",
                    pointer=artifact_pointer(
                        "inputs/datasets/replogle_test/current.pointer.yaml"
                    ),
                    path="inputs/datasets/replogle_test/dataset.h5ad",
                    data_role=DataRole.BENCHMARK,
                ),
                "perturbation_split": StoredInputRef(
                    kind="stored",
                    pointer=artifact_pointer(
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
        experiment = ExperimentSpec(
            experiment_id="e001_strand",
            factors=(),
            variant_ids=("baseline",),
            replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
            metrics=(
                metric_spec("training_loss", "training"),
                metric_spec(
                    "pearson_correlation",
                    "evaluation",
                    data_role=DataRole.BENCHMARK,
                ),
            ),
        )
        variant = VariantSpec(
            experiment_id="e001_strand",
            variant_id="baseline",
            levels={},
            config_digests={
                "train": stage_config_sha256("train", train.config),
                "evaluate": stage_config_sha256("eval", evaluation.config),
            },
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
            pointer=artifact_pointer("inputs/models/model.pointer.yaml"),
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
        wrong_evaluation_payload["inputs"]["model"]["producer_stage_id"] = "other_train"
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
                TrainKeys.MODEL: {
                    "kind": "stored",
                    "data_role": "train",
                    "pointer": artifact_pointer(
                        "inputs/models/toy/parameters.pointer.yaml"
                    ),
                    "path": "inputs/models/toy/parameters.bin",
                },
                TrainKeys.RESUME_STATE: {
                    "kind": "stored",
                    "data_role": "train",
                    "pointer": artifact_pointer(
                        "inputs/models/toy/resume_state.pointer.yaml"
                    ),
                    "path": "inputs/models/toy/resume_state.bin",
                },
            }
        )
        spec = TrainApplication.model_validate(payload)

        run_reference = RunResultRef(
            sha256="3" * 64,
            bytes=100,
            stored_at=HuggingFaceFileRef(
                repository=HF_REPOSITORY,
                commit="4" * 40,
                path=f"{RUN_ROOT}/resolved.yaml",
                repo_type="dataset",
            ),
        )
        model_pointer = ArtifactPointer(
            run=run_reference,
            artifact=StageArtifactRef(stage_id="train", artifact_name=TrainKeys.MODEL),
        )
        state_pointer = ArtifactPointer(
            run=run_reference,
            artifact=StageArtifactRef(
                stage_id="train",
                artifact_name=TrainKeys.RESUME_STATE,
            ),
        )

        verify_stored_input_selections(
            "train_resume",
            spec,
            {
                TrainKeys.MODEL: model_pointer,
                TrainKeys.RESUME_STATE: state_pointer,
            },
        )

        other_run = run_reference.model_copy(
            update={
                "stored_at": run_reference.stored_at.model_copy(
                    update={"commit": "5" * 40}
                )
            }
        )
        with self.assertRaisesRegex(VerificationError, "one resolved run"):
            verify_stored_input_selections(
                "train_resume",
                spec,
                {
                    TrainKeys.MODEL: model_pointer,
                    TrainKeys.RESUME_STATE: state_pointer.model_copy(
                        update={"run": other_run}
                    ),
                },
            )


class FutureInputVerificationTests(unittest.TestCase):
    """Verify same-run artifact selections from completed producer stages."""

    def test_future_input_selects_named_artifact_from_recorded_producer(self) -> None:
        """Verify that future input selects named artifact from recorded producer."""
        build = build_spec()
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
            inputs={"depmap": "inputs/priors/depmap/prior.parquet"},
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
            inputs={
                "depmap": ResolvedProducerInputRef(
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
                        "inputs/priors/depmap/current.pointer.yaml"
                    ),
                )
            },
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
                TrainKeys.MODEL: ResolvedSingleFileArtifact(
                    kind="file",
                    relative_path=train.outputs[TrainKeys.MODEL].relative_path,
                    file=SnapshotFileRef(
                        path=str(train.outputs[TrainKeys.MODEL].path),
                        sha256="1" * 64,
                        bytes=1,
                    ),
                ),
                TrainKeys.RESUME_STATE: ResolvedSingleFileArtifact(
                    kind="file",
                    relative_path=train.outputs[TrainKeys.RESUME_STATE].relative_path,
                    file=SnapshotFileRef(
                        path=str(train.outputs[TrainKeys.RESUME_STATE].path),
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
        failed_verified = verify_attempt_future_inputs(
            failed_attempt,
            run,
            {"build": resolved_build, "train": resolved_train},
            {"build": build, "train": train},
            fetcher=lambda location: {str(build.outputs["prior"].path): prior_raw}[
                location.path
            ],
        )
        self.assertEqual(
            failed_verified["train"]["prior"].files[0].content,
            prior_raw,
        )


if __name__ == "__main__":
    unittest.main()


def test_stage_objectives_preserve_identity_and_direction() -> None:
    """Accept matching objective modes and reject a mismatched training metric."""
    stage = TrainApplication.model_construct(
        metric_ids=("training_loss",),
        objective=MetricObjectiveSpec(
            metric_id="training_loss",
            direction="min",
        ),
    )
    recorded = MetricSpec.model_construct(
        metric_id="training_loss",
        mode="stateless",
        dependencies=(),
    )
    experiment = ExperimentSpec.model_construct(
        metrics=(recorded,),
    )

    verify_stage_objectives({"train": stage}, experiment)
    assert stage.objective is not None
    assert stage.objective.direction == "min"

    recomputed = MetricSpec.model_construct(
        metric_id="training_loss",
        mode="stateless",
        dependencies=(
            MetricDependency(
                source="artifact",
                name="model",
                data_role=DataRole.TRAIN,
            ),
        ),
    )
    invalid = ExperimentSpec.model_construct(
        metrics=(recomputed,),
    )
    with pytest.raises(
        VerificationError, match="training objectives require stage-recorded"
    ):
        verify_stage_objectives({"train": stage}, invalid)


def test_pointer_producer_reuses_structural_proof_without_payloads(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Do not recursively reverify one immutable producer in the same execution."""
    run_reference = RunResultRef.model_construct(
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
        run=RunResultRef.model_construct(
            sha256=hashlib.sha256(resolved_raw).hexdigest(),
            bytes=len(resolved_raw),
            stored_at=git_file(f"{RUN_ROOT}/resolved.yaml"),
        )
    )
    resolved_run = SimpleNamespace(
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


def test_selected_download_retrieval_rejects_unaccepted_status() -> None:
    """Keep selected download artifacts bound to their frozen HTTP policy."""
    request = http_request()
    retrieval = SimpleNamespace(
        request=request,
        response=SimpleNamespace(response_url=request.url, status=404),
    )
    resolved: Any = SimpleNamespace(
        retrievals={"dataset": retrieval},
    )
    attempt: Any = SimpleNamespace()
    run: Any = SimpleNamespace()
    snapshot: Any = SimpleNamespace()

    with pytest.raises(VerificationError, match="unaccepted status"):
        verify_download_retrieval(
            attempt,
            run,
            resolved,
            cast(Any, SimpleNamespace(policy=http_policy())),
            snapshot,
            "dataset",
            fetcher=None,
        )


def test_pointer_producer_rejects_active_run_cycle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject a producer graph cycle before caching an incomplete proof."""
    pointer = ArtifactPointer.model_construct(
        run=RunResultRef.model_construct(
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
