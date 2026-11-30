"""End-to-end tests for complete VIPER provenance chains.

The fixtures publish run plans, stage results, artifacts, measurements, and
resolved runs to an in-memory document store. The tests then exercise the
public verifier against valid chains and deliberately broken relationships.
"""

from __future__ import annotations

import hashlib
import unittest
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any, cast
from unittest import mock

import pytest
import torch
import yaml
from pydantic import HttpUrl, TypeAdapter

from tests.fixtures import (
    builtin_http,
    config_type_ref,
    config_type_source,
    http_policy,
    http_request,
    metric_source,
    metric_spec,
    python_environment,
    resume_state,
    stage_implementation_ref,
    verification_policy,
)
from viper import config, verification
from viper import config as current_config
from viper._verification import storage as verification_storage
from viper._verification.attempt import verify_external_inputs
from viper._workers.stages import _planned_stage_context
from viper.artifact_values import (
    ArtifactPointer,
    ResolvedArtifact,
    ResolvedBundleArtifact,
    ResolvedBundleMember,
    ResolvedSingleFileArtifact,
    StageArtifactRef,
)
from viper.benchmark import (
    ArtifactComparisonReceipt,
    BenchmarkMetricResult,
    BenchmarkResult,
    BenchmarkSpec,
    MetricCriterion,
    MetricCriterionResult,
)
from viper.evidence import (
    VerificationError,
    VerificationPolicy,
    VerifiedRunResult,
    build_stage_reuse_key,
    verified_input_identity,
)
from viper.experiments import (
    ExperimentSpec,
    ReplicateSpec,
    VariantSpec,
    stage_config_sha256,
)
from viper.http import (
    ObservedHttpResponse,
    ResolvedHttpImplementation,
    ResolvedHttpRetrieval,
)
from viper.inputs import (
    DownloadSourceClosureReceipt,
    DownloadSourceEdge,
    DownloadSourceNode,
    ExternalInputRef,
    FutureInputRef,
    LocalSource,
    ResolvedExternalInputRef,
    ResolvedProducerInputRef,
    StoredInputRef,
    VerifiedDownloadSource,
)
from viper.keys import Eval as EvalKeys
from viper.keys import Train as TrainKeys
from viper.knowledge import (
    DeclaredPrimitiveAssignment,
    KnowledgeManifest,
    KnowledgeRecordEnvelope,
    OntologySpec,
    PrimitiveRef,
    PrimitiveSpec,
    RunKnowledgeTarget,
    knowledge,
)
from viper.metrics import (
    Measurement,
    MetricExecutionReceipt,
    MetricObjectiveSpec,
    MetricSpec,
    MetricVerificationReceipt,
    ResolvedMetricDependency,
    is_recomputed_metric,
)
from viper.outputs import OutputSpec
from viper.references import (
    ArtifactPointerRef,
    CallableRef,
    GcsFileRef,
    GcsStageResultSnapshotRef,
    GitFileRef,
    GitSource,
    HuggingFaceFileRef,
    HuggingFaceStageResultSnapshotRef,
    LocalFileRef,
    LocalStageResultSnapshotRef,
    ResolvedArtifactPointerRef,
    ResolvedBenchmarkResultRef,
    ResolvedBenchmarkSpecRef,
    ResolvedFileRef,
    ResolvedGitFileRef,
    ResolvedStageInvocationRef,
    RunPlanRef,
    RunResultRef,
    SnapshotFileRef,
    StageResultRef,
    StageResultSnapshotRef,
    StorageModel,
    storage_file,
)
from viper.resume import DataLoaderConfiguration
from viper.reuse import (
    ExecutedStageCompletion,
    ResolvedStageReuseRef,
    ReusedMetricEvidence,
    ReusedStageCompletion,
    ReusedStageFile,
    StageReuseKey,
    StageReuseReceipt,
)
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
    GCEHostContext,
    GeneratorInitializationReceipt,
    NativeLibraryContext,
    NativeThreadPoolContext,
    NumericalRuntimeContext,
    NumPyRandomnessSpec,
    ParallelismSpec,
    ProcessStartupReceipt,
    ReproducibilitySpec,
    RuntimeControlsReceipt,
    TorchDeterminismSpec,
    TorchPrecisionSpec,
    process_environment,
)
from viper.runtime import GCEEnvSpec as GCEEnvironmentSpec
from viper.runtime import ResolvedGCEEnv as ResolvedGCEEnvironment
from viper.serialization import (
    document_digest,
    parse_yaml_bytes,
    semantic_document_digest,
    serialize_document,
)
from viper.stages import (
    BuildApplication,
    ComputationApplicationUnion,
    ComputationResult,
    DownloadApplication,
    DownloadResult,
    StageApplication,
    StageContextBinding,
    StageFileAccessReceipt,
    StageInvocationReceipt,
    TrainApplication,
)
from viper.stages import EvalApplication as EvaluateSpec
from viper.storage import ArtifactStore
from viper.verification import (
    verify_benchmark_result,
    verify_promoted_artifact,
    verify_run_result,
    verify_stage_reuse,
)
from viper.workspace import (
    captured_input_path,
    captured_input_snapshot_path,
    stored_input_path,
)

SOURCE_REPOSITORY = HttpUrl("https://github.com/example/viper-project")
ARTIFACT_REPOSITORY = "example/viper-runs"
PRODUCER_SOURCE_COMMIT = "1" * 40
PRODUCER_PLAN_COMMIT = "2" * 40
PRODUCER_RESULT_COMMIT = "3" * 40
MAIN_SOURCE_COMMIT = "4" * 40
MAIN_PLAN_COMMIT = "5" * 40
MAIN_FILES_COMMIT = "6" * 40
YAML_ADAPTER = TypeAdapter(Any)
POLICY = verification_policy(SOURCE_REPOSITORY)
BUILD_SOURCE = b"def build_prior(context):\n    pass\n"
TRAIN_SOURCE = b"def fit(context):\n    pass\n"
EVALUATE_SOURCE = b"def predict(context):\n    pass\n"


def loader_path(name: str) -> str:
    """Return one exact user-repository artifact-loader path."""
    return f"project/loaders/{name}.py"


def loader_source(loader_id: str, *, bundle: bool = False) -> bytes:
    """Return the exact source bytes for one simulated artifact loader."""
    if loader_id == "resume_state":
        return (
            b"from viper.resume "
            b"import load_resume_state\n\n"
            b"def load(path):\n"
            b"    return load_resume_state(path)\n"
        )
    if bundle:
        return (
            b"def load(path):\n"
            b"    return tuple(p.read_bytes() for p in sorted(path.rglob('*')) "
            b"if p.is_file())\n"
        )
    return b"def load(path):\n    return path.read_bytes()\n"


def loader_ref(loader_id: str, *, bundle: bool = False) -> CallableRef:
    """Identify one simulated loader by its exact source bytes."""
    raw = loader_source(loader_id, bundle=bundle)
    return CallableRef(
        path=loader_path(loader_id),
        symbol="load",
        sha256=sha256(raw),
        bytes=len(raw),
    )


def yaml_bytes(value: Any) -> bytes:
    """Serialize one protocol record as deterministic YAML bytes."""
    data = YAML_ADAPTER.dump_python(value, mode="json")
    data_s = yaml.safe_dump(data, sort_keys=True)
    assert isinstance(data_s, str)
    return data_s.encode("utf-8")


def resume_state_bytes() -> bytes:
    """Serialize one valid training resume-state artifact."""
    stream = BytesIO()
    torch.save(
        resume_state().model_dump(mode="python"),
        stream,
    )
    return stream.getvalue()


def sha256(raw: bytes) -> str:
    """Return the SHA-256 identity of stored bytes."""
    return hashlib.sha256(raw).hexdigest()


class DocumentStore:
    """Store immutable test documents by their complete storage identity."""

    def __init__(self) -> None:
        """Initialize an empty in-memory document store."""
        self.documents: dict[tuple[str, str, str, str, str], bytes] = {}

    @staticmethod
    def key(location: StorageModel) -> tuple[str, str, str, str, str]:
        """Return the immutable storage identity used as the document key."""
        if isinstance(location, LocalFileRef):
            return (
                location.kind,
                str(location.store),
                location.commit,
                str(location.path),
                "",
            )
        if isinstance(location, GcsFileRef):
            return (
                location.kind,
                f"{location.owner}/{location.workspace}",
                location.revision,
                str(location.path),
                "",
            )
        repo_type = getattr(location, "repo_type", "")
        return (
            location.kind,
            str(location.repository),
            location.commit,
            str(location.path),
            repo_type,
        )

    def put(self, location: StorageModel, raw: bytes) -> None:
        """Store exact bytes at one immutable location."""
        self.documents[self.key(location)] = raw

    def fetch(self, location: StorageModel) -> bytes:
        """Retrieve exact bytes from one immutable location."""
        return self.documents[self.key(location)]

    def read_executable_source(
        self, location: GitFileRef, policy: VerificationPolicy
    ) -> bytes:
        """Model a trusted Git reader for synthetic fixture source files."""
        assert policy.permits_source(location.repository)
        return self.fetch(location)

    def list_snapshot_files(
        self,
        snapshot: HuggingFaceStageResultSnapshotRef | LocalStageResultSnapshotRef,
    ) -> tuple[str, ...]:
        """List every file stored in one simulated immutable snapshot."""
        if isinstance(snapshot, LocalStageResultSnapshotRef):
            prefix = (snapshot.kind, str(snapshot.store), snapshot.commit)
        else:
            prefix = (
                snapshot.kind,
                str(snapshot.repository),
                snapshot.commit,
            )
        return tuple(sorted(key[3] for key in self.documents if key[:3] == prefix))


def git_file(commit: str, path: str) -> GitFileRef:
    """Build one source file reference at a selected commit."""
    return GitFileRef(
        repository=SOURCE_REPOSITORY,
        commit=commit,
        path=path,
    )


def hf_file(commit: str, path: str) -> HuggingFaceFileRef:
    """Build one immutable Hugging Face file reference."""
    return HuggingFaceFileRef(
        repository=ARTIFACT_REPOSITORY,
        commit=commit,
        path=path,
        repo_type="dataset",
    )


def snapshot(commit: str) -> HuggingFaceStageResultSnapshotRef:
    """Build one immutable stage-result snapshot reference."""
    return HuggingFaceStageResultSnapshotRef(
        repository=ARTIFACT_REPOSITORY,
        commit=commit,
        repo_type="dataset",
    )


def environment(source_commit: str) -> GCEEnvironmentSpec:
    """Build the shared requested execution environment."""
    return GCEEnvironmentSpec(
        kind="gce",
        provisioning=GCEBootImageRef(
            project="viper-project",
            name="viper-image",
            id="123456789",
        ),
        machine_type="n2-standard-8",
        compute=CPUComputeSpec(kind="cpu"),
        lockfile=git_file(source_commit, "environment.yml"),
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
            generators={"training": "PCG64"}, capture_legacy_global=True
        ),
    )


def execution_context() -> ExecutionContext:
    """Build the runtime context observed by one stage."""
    return ExecutionContext(
        host=GCEHostContext(
            provider="gce",
            project_id="viper-project",
            provisioning=GCEBootImageRef(
                project="viper-project",
                name="viper-image",
                id="123456789",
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
            python_version="3.14.0",
            pytorch_version="2.8.0",
            numpy_version="2.3.0",
            blas=NativeLibraryContext(implementation="openblas", version="0.3.30"),
            lapack=NativeLibraryContext(implementation="openblas", version="0.3.30"),
            native_thread_pools=(
                NativeThreadPoolContext(
                    implementation="openblas",
                    version="0.3.30",
                    threads=1,
                ),
            ),
        ),
    )


def startup_receipt(run: RunPlan) -> ProcessStartupReceipt:
    """Build valid CPU startup evidence for one acceptance-stage execution."""
    settings = run.reproducibility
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
        for name in sorted(settings.numpy_randomness.generators)
    )
    if settings.numpy_randomness.capture_legacy_global:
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
        observed_controls=RuntimeControlsReceipt(
            backend="cpu",
            deterministic_algorithms=settings.determinism.deterministic_algorithms,
            deterministic_warn_only=settings.determinism.deterministic_warn_only,
            cudnn_deterministic=settings.determinism.cudnn_deterministic,
            cudnn_benchmark=settings.determinism.cudnn_benchmark,
            cudnn_allow_tf32=settings.precision.cudnn_allow_tf32,
            float32_matmul_precision=settings.precision.float32_matmul_precision,
            torch_intraop_threads=settings.parallelism.torch_intraop_threads,
            torch_interop_threads=settings.parallelism.torch_interop_threads,
            autocast_enabled=settings.precision.autocast_enabled,
            autocast_dtype=settings.precision.autocast_dtype,
        ),
        reproducibility=run.reproducibility,
        generators=tuple(generators),
    )


def publish_metric_verification(
    store: DocumentStore,
    *,
    run: RunPlan,
    attempt_id: int,
    stage_id: str,
    metric: MetricSpec,
    measurement_raw: bytes,
    stage_completed_at: datetime,
    dependency_files: tuple[ResolvedFileRef, ...],
    commit: str,
) -> ResolvedFileRef:
    """Publish one complete synthetic metric-verification receipt."""
    measurement = Measurement.model_validate_json(measurement_raw)
    assert metric.comparator is not None
    dependencies = tuple(
        ResolvedMetricDependency(
            dependency=dependency,
            files=dependency_files,
        )
        for dependency in metric.dependencies
    )
    production = MetricExecutionReceipt(
        run_id=run.run_id,
        attempt_id=attempt_id,
        metric_id=metric.metric_id,
        stage_id=stage_id,
        purpose="measurement",
        implementation=metric.implementation,
        config_type=metric.config_type,
        config=metric.config,
        dependencies=dependencies,
        startup=startup_receipt(run),
        execution_context=execution_context(),
        python_env=python_environment(),
        value=measurement.value,
        started_at=stage_completed_at + timedelta(seconds=10),
        completed_at=stage_completed_at + timedelta(seconds=20),
    )
    recomputation = production.model_copy(
        update={
            "purpose": "verification",
            "started_at": measurement.measured_at + timedelta(seconds=10),
            "completed_at": measurement.measured_at + timedelta(seconds=20),
        }
    )
    receipt = MetricVerificationReceipt(
        metric_id=metric.metric_id,
        stage_id=stage_id,
        measurement=measurement,
        production=production,
        recomputation=recomputation,
        comparator=metric.comparator,
        passed=True,
        completed_at=measurement.measured_at + timedelta(seconds=30),
    )
    path = (
        f"experiments/{run.experiment_id}/runs/{run.variant_id}/{run.run_id}/"
        f"attempts/{attempt_id}/metric_verification/"
        f"{stage_id}.{metric.metric_id}.yaml"
    )
    raw = yaml_bytes(receipt)
    location = hf_file(commit, path)
    store.put(location, raw)
    return ResolvedFileRef(
        sha256=sha256(raw),
        bytes=len(raw),
        stored_at=location,
    )


def publish_invocation(
    store: DocumentStore,
    *,
    run: RunPlan,
    stage_id: str,
    stage: ComputationApplicationUnion,
    input_paths: dict[str, str],
    started_at: datetime,
    completed_at: datetime,
    commit: str,
    attempt_id: int = 1,
) -> ResolvedStageInvocationRef:
    """Publish one successful stage-invocation receipt."""
    input_paths = {
        name: stored_input_path(
            run_id=run.run_id,
            attempt_id=attempt_id,
            stage_id=stage_id,
            input_name=name,
            declared_path=path,
        )
        if isinstance(stage.inputs[name], StoredInputRef)
        else path
        for name, path in input_paths.items()
    }
    binding = StageContextBinding(
        run_id=run.run_id,
        attempt_id=attempt_id,
        stage_id=stage_id,
        config_type=stage.config_type,
        config_digest=document_digest(stage.config),
        inputs=input_paths,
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
        file_access=(
            StageFileAccessReceipt(
                reads=tuple(sorted(set(binding.inputs.values()))),
                writes=tuple(sorted(set(binding.outputs.values()))),
            )
            if stage.file_access == "declared"
            else None
        ),
    )
    raw = yaml_bytes(receipt)
    root = f"experiments/{run.experiment_id}/runs/{run.variant_id}/{run.run_id}"
    location = hf_file(
        commit,
        f"{root}/attempts/{attempt_id}/invocations/{stage_id}.yaml",
    )
    store.put(location, raw)
    return ResolvedStageInvocationRef(
        sha256=sha256(raw),
        bytes=len(raw),
        stored_at=location,
    )


def add_source_file(
    store: DocumentStore,
    source_commit: str,
    path: str,
    raw: bytes,
) -> ResolvedGitFileRef:
    """Publish one source file into the in-memory store."""
    location = git_file(source_commit, path)
    store.put(location, raw)
    return ResolvedGitFileRef(
        sha256=sha256(raw),
        bytes=len(raw),
        stored_at=location,
    )


def publish_attempt_journal(
    store: DocumentStore,
    *,
    run_root_path: str,
    attempt_id: int,
    commit: str,
) -> AttemptJournalRef:
    """Publish one terminal attempt journal for a complete fixture chain."""
    raw = (
        b'{"sequence":1,"state":"allocated",'
        b'"recorded_at":"2026-08-20T19:00:00Z",'
        b'"event":"attempt allocated","details":{}}\n'
        b'{"sequence":2,"state":"terminal",'
        b'"recorded_at":"2026-08-20T19:01:00Z",'
        b'"event":"attempt terminal","details":{}}\n'
    )
    location = hf_file(
        commit,
        f"{run_root_path}/attempts/{attempt_id}/journal.jsonl",
    )
    store.put(location, raw)
    return AttemptJournalRef(
        sha256=sha256(raw),
        bytes=len(raw),
        stored_at=location,
    )


def publish_attempt(
    store: DocumentStore,
    *,
    run_root_path: str,
    attempt: RunAttempt,
    commit: str,
) -> ResolvedAttemptRef:
    """Publish one canonical attempt document and return its exact reference."""
    raw = yaml_bytes(attempt)
    location = hf_file(
        commit,
        f"{run_root_path}/attempts/{attempt.attempt_id}/resolved.yaml",
    )
    store.put(location, raw)
    return ResolvedAttemptRef(
        sha256=sha256(raw),
        bytes=len(raw),
        stored_at=location,
    )


def fetch_attempt(store: DocumentStore, reference: ResolvedAttemptRef) -> RunAttempt:
    """Load one attempt fixture through its immutable reference."""
    return RunAttempt.model_validate(yaml.safe_load(store.fetch(reference.stored_at)))


def replace_run_attempts(
    store: DocumentStore,
    resolved_run: RunResult,
    attempts: tuple[RunAttempt, ...],
) -> RunResult:
    """Publish replacement attempt fixtures and return their terminal run."""
    run_root_path = str(resolved_run.spec.stored_at.path).removesuffix("/spec.yaml")
    references = tuple(
        publish_attempt(
            store,
            run_root_path=run_root_path,
            attempt=attempt,
            commit="a" * 40,
        )
        for attempt in attempts
    )
    return resolved_run.model_copy(update={"attempts": references})


def replace_confirmation(
    store: DocumentStore,
    result: BenchmarkResult,
    confirmation: RunAttempt,
) -> BenchmarkResult:
    """Publish a replacement confirmation and return its benchmark result."""
    run_root_path = str(result.run.stored_at.path).removesuffix("/resolved.yaml")
    reference = publish_attempt(
        store,
        run_root_path=run_root_path,
        attempt=confirmation,
        commit="b" * 40,
    )
    return result.model_copy(update={"confirmation": reference})


def resolved_environment(
    store: DocumentStore,
    source_commit: str,
) -> ResolvedGCEEnvironment:
    """Bind the requested environment to resolved image and lockfile identities."""
    lock_raw = b"name: mantra\n"
    lockfile = add_source_file(store, source_commit, "environment.yml", lock_raw)
    return ResolvedGCEEnvironment(
        kind="gce",
        provisioning=GCEBootImageRef(
            project="viper-project",
            name="viper-image",
            id="123456789",
        ),
        machine_type="n2-standard-8",
        compute=CPUComputeSpec(kind="cpu"),
        lockfile=lockfile,
        python_env=python_environment(),
    )


def add_loader(
    store: DocumentStore,
    source_commit: str,
    loader_id: str,
    *,
    bundle: bool = False,
) -> None:
    """Publish one artifact-loader module into the simulated source commit."""
    raw = loader_source(loader_id, bundle=bundle)
    store.put(
        git_file(
            source_commit,
            loader_path(loader_id),
        ),
        raw,
    )


def add_plan_records(
    store: DocumentStore,
    *,
    run: RunPlan,
    stage_specs: list[tuple[str, StageApplication]],
    experiment: ExperimentSpec,
    variant: VariantSpec,
    plan_commit: str,
    benchmark: BenchmarkSpec | None = None,
    plan_in_gcs: bool = False,
) -> RunPlanRef:
    """Publish the experiment, variant, metrics, stage specs, and run plan."""
    source_commit = run.source.commit

    def location(path: str) -> StorageModel:
        if plan_in_gcs:
            return GcsFileRef(
                bucket="test-bucket",
                owner="owner",
                workspace="runs",
                revision="a" * 64,
                path=path,
            )
        return git_file(plan_commit, path)

    store.put(
        location(f"experiments/{run.experiment_id}/spec.yaml"),
        yaml_bytes(experiment),
    )
    store.put(
        location(
            f"experiments/{run.experiment_id}/variants/{run.variant_id}/spec.yaml"
        ),
        yaml_bytes(variant),
    )
    if benchmark is not None:
        store.put(
            location(f"benchmarks/{benchmark.benchmark_id}/spec.yaml"),
            yaml_bytes(benchmark),
        )

    for metric in experiment.metrics:
        store.put(
            git_file(source_commit, metric.implementation.path),
            metric_source(
                metric.metric_id,
                "evaluation" if is_recomputed_metric(metric) else "training",
            ),
        )

    for run_stage, (_, spec) in zip(run.stages, stage_specs, strict=True):
        store.put(location(str(run_stage.spec)), yaml_bytes(spec))

    run_path = (
        f"experiments/{run.experiment_id}/runs/{run.variant_id}/{run.run_id}/spec.yaml"
    )
    run_raw = yaml_bytes(run)
    run_location = location(run_path)
    store.put(run_location, run_raw)
    return RunPlanRef(
        sha256=sha256(run_raw),
        bytes=len(run_raw),
        stored_at=run_location,
    )


def make_run(
    *,
    experiment_id: str,
    run_id: str,
    source_commit: str,
    plan_commit: str,
    stage_specs: list[tuple[str, StageApplication]],
    estimator_stage_id: str,
) -> RunPlan:
    """Construct one frozen run plan from exact stage-spec bytes."""
    stage_refs: list[RunStageRef] = []
    for stage_id, spec in stage_specs:
        raw = yaml_bytes(spec)
        path = (
            f"experiments/{experiment_id}/runs/baseline/{run_id}/"
            f"stages/{stage_id}/spec.yaml"
        )
        stage_refs.append(
            RunStageRef(
                stage_id=stage_id,
                spec=path,
                sha256=sha256(raw),
                bytes=len(raw),
            )
        )

    return RunPlan(
        run_id=run_id,
        experiment_id=experiment_id,
        variant_id="baseline",
        replicate_id="replicate_01",
        seed=42,
        source=GitSource(
            repository=SOURCE_REPOSITORY,
            commit=source_commit,
        ),
        env=environment(source_commit),
        reproducibility=reproducibility(),
        execution_policy=ExecutionPolicyRef(mode="custom"),
        stages=tuple(stage_refs),
        estimator=StageArtifactRef(
            stage_id=estimator_stage_id,
            artifact_name=TrainKeys.MODEL,
        ),
    )


def add_single_artifact(
    store: DocumentStore,
    snapshot_commit: str,
    path: str,
    relative_path: str,
    raw: bytes,
) -> ResolvedSingleFileArtifact:
    """Publish one single-file artifact into a stage-result snapshot."""
    store.put(hf_file(snapshot_commit, path), raw)
    return ResolvedSingleFileArtifact(
        kind="file",
        relative_path=relative_path,
        file=SnapshotFileRef(path=path, sha256=sha256(raw), bytes=len(raw)),
    )


def add_bundle_artifact(
    store: DocumentStore,
    snapshot_commit: str,
    root: str,
    relative_path: str,
    members: dict[str, bytes],
) -> ResolvedBundleArtifact:
    """Publish one bundle artifact into a stage-result snapshot."""
    resolved_members = []
    for member_path in sorted(members):
        raw = members[member_path]
        path = f"{root}/{member_path}"
        store.put(hf_file(snapshot_commit, path), raw)
        resolved_members.append(
            ResolvedBundleMember(
                relative_path=member_path,
                file=SnapshotFileRef(path=path, sha256=sha256(raw), bytes=len(raw)),
            )
        )
    return ResolvedBundleArtifact(
        kind="bundle",
        relative_path=relative_path,
        members=tuple(resolved_members),
    )


def publish_resolved_stage(
    store: DocumentStore,
    *,
    run_root_path: str,
    stage_id: str,
    snapshot_commit: str,
    resolved_spec: object,
) -> StageResultRef:
    """Publish one resolved stage record into its result snapshot."""
    path = f"{run_root_path}/stages/{stage_id}/resolved.yaml"
    raw = yaml_bytes(resolved_spec)
    store.put(hf_file(snapshot_commit, path), raw)
    return StageResultRef(
        stage_id=stage_id,
        snapshot=snapshot(snapshot_commit),
        resolved_spec=SnapshotFileRef(path=path, sha256=sha256(raw), bytes=len(raw)),
    )


def resolved_pointer(
    store: DocumentStore,
    source_commit: str,
    path: str,
    pointer: ArtifactPointer,
) -> ResolvedArtifactPointerRef:
    """Build one resolved promoted-artifact pointer reference."""
    raw = yaml_bytes(pointer)
    location = ArtifactPointerRef(
        repository=SOURCE_REPOSITORY,
        commit=source_commit,
        path=path,
    )
    store.put(location, raw)
    return ResolvedArtifactPointerRef(
        sha256=sha256(raw),
        bytes=len(raw),
        stored_at=location,
    )


def publish_producer_run(
    store: DocumentStore,
    *,
    evaluation_role: DataRole = DataRole.TEST,
    download_rooted: bool = False,
    forged_closure: bool = False,
) -> tuple[RunResultRef, dict[str, Any]]:
    """Publish a complete upstream run for stored-input verification."""
    run_root = "experiments/source_data/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAA"
    training_dataset_raw = b"fixed training dataset bytes"
    evaluation_dataset_raw = b"fixed evaluation dataset bytes"
    split_raw = b'{"test":[0,1]}\n'
    download = DownloadApplication(
        inputs={
            "dataset": http_request(
                url="https://example.com/toy-v1.tar.gz",
                body=training_dataset_raw,
            ),
            "evaluation_dataset": http_request(
                url="https://example.com/toy-evaluation-v1.bin",
                body=evaluation_dataset_raw,
            ),
            "split": http_request(
                url="https://example.com/toy-split-v1.json",
                body=split_raw,
            ),
        },
        http=builtin_http(),
        policy=http_policy(),
        outputs={  # pyright: ignore[reportArgumentType]
            "dataset": OutputSpec(
                kind="file",
                path=f"{run_root}/artifacts/download/dataset/dataset.bin",
                relative_path="dataset.bin",
                loader=loader_ref("bytes_file"),
                data_role=DataRole.TRAIN,
            ),
            "evaluation_dataset": OutputSpec(
                kind="file",
                path=(
                    f"{run_root}/artifacts/download/evaluation_dataset/evaluation.bin"
                ),
                relative_path="evaluation.bin",
                loader=loader_ref("bytes_file"),
                data_role=evaluation_role,
            ),
            "split": OutputSpec(
                kind="file",
                path=f"{run_root}/artifacts/download/split/split.json",
                relative_path="split.json",
                loader=loader_ref("bytes_file"),
                data_role=evaluation_role,
            ),
        },
    )
    train = TrainApplication(
        metric_ids=("training_loss",),
        objective=MetricObjectiveSpec(
            metric_id="training_loss",
            direction="min",
        ),
        implementation=stage_implementation_ref(
            "training/fit.py",
            TRAIN_SOURCE,
            symbol="fit",
        ),
        config_type=config_type_ref("train"),
        inputs={
            "training_dataset": FutureInputRef(
                kind="future",
                producer_stage_id="download",
                name="dataset",
            )
        },
        input_roots="download" if download_rooted else "any",
        config=config.TrainConfig.model_validate(
            {"epochs": 1, "batch_size": 2, "learning_rate": 0.01}
        ),
        outputs={  # pyright: ignore[reportArgumentType]
            TrainKeys.MODEL: OutputSpec(
                kind="file",
                path=f"{run_root}/artifacts/train/model/parameters.bin",
                relative_path="parameters.bin",
                loader=loader_ref("bytes_file"),
                data_role=DataRole.TRAIN,
            ),
            TrainKeys.RESUME_STATE: OutputSpec(
                kind="file",
                path=f"{run_root}/artifacts/train/resume_state/resume_state.bin",
                relative_path="resume_state.bin",
                loader=loader_ref("resume_state"),
                data_role=DataRole.TRAIN,
            ),
        },
    )
    stage_specs: list[tuple[str, StageApplication]] = [
        ("download", download),
        ("train", train),
    ]
    run = make_run(
        experiment_id="source_data",
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAA",
        source_commit=PRODUCER_SOURCE_COMMIT,
        plan_commit=PRODUCER_PLAN_COMMIT,
        stage_specs=stage_specs,
        estimator_stage_id="train",
    )
    experiment = ExperimentSpec(
        experiment_id="source_data",
        factors=(),
        variant_ids=("baseline",),
        replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
        metrics=(metric_spec("training_loss", "training"),),
    )
    variant = VariantSpec(
        experiment_id="source_data",
        variant_id="baseline",
        levels={},
        config_digests={"train": stage_config_sha256("train", train.config)},
    )
    run_reference = add_plan_records(
        store,
        run=run,
        stage_specs=stage_specs,
        experiment=experiment,
        variant=variant,
        plan_commit=PRODUCER_PLAN_COMMIT,
    )

    add_loader(store, PRODUCER_SOURCE_COMMIT, "bytes_file")
    add_loader(store, PRODUCER_SOURCE_COMMIT, "resume_state")
    add_source_file(
        store,
        PRODUCER_SOURCE_COMMIT,
        config_type_ref("train").path,
        config_type_source("train"),
    )
    resolved_env = resolved_environment(store, PRODUCER_SOURCE_COMMIT)
    train_source = add_source_file(
        store,
        PRODUCER_SOURCE_COMMIT,
        str(train.implementation.path),
        TRAIN_SOURCE,
    )

    download_commit = "7" * 40
    resolved_download_artifacts = {
        "dataset": add_single_artifact(
            store,
            download_commit,
            str(download.outputs["dataset"].path),
            str(download.outputs["dataset"].relative_path),
            training_dataset_raw,
        ),
        "evaluation_dataset": add_single_artifact(
            store,
            download_commit,
            str(download.outputs["evaluation_dataset"].path),
            str(download.outputs["evaluation_dataset"].relative_path),
            evaluation_dataset_raw,
        ),
        "split": add_single_artifact(
            store,
            download_commit,
            str(download.outputs["split"].path),
            str(download.outputs["split"].relative_path),
            split_raw,
        ),
    }
    retrievals = {
        name: ResolvedHttpRetrieval(
            input_name=name,
            request=download.inputs[name],
            http=ResolvedHttpImplementation(spec=download.http),
            response=ObservedHttpResponse(
                response_url=download.inputs[name].url,
                status=200,
                response_headers={"content-length": str(artifact.file.bytes)},
            ),
            body=artifact.file,
            started_at=datetime(2026, 8, 20, 20, 2, tzinfo=UTC),
            completed_at=datetime(2026, 8, 20, 20, 5, tzinfo=UTC),
        )
        for name, artifact in resolved_download_artifacts.items()
    }
    resolved_download = DownloadResult(
        application=run.stages[0].resolve(run_reference.stored_at),
        env=resolved_env,
        execution_context=execution_context(),
        retrievals=retrievals,
        artifacts=cast(dict[str, ResolvedArtifact], resolved_download_artifacts),
        completed_at=datetime(2026, 8, 20, 20, 10, tzinfo=UTC),
    )
    download_stage = publish_resolved_stage(
        store,
        run_root_path=run_root,
        stage_id="download",
        snapshot_commit=download_commit,
        resolved_spec=resolved_download,
    )

    download_source_closure = None
    if download_rooted:
        train_input_node = (
            "run:01ARZ3NDEKTSV4RRFFQ69G5FAA/attempt:1/"
            "stage:train/receipt:current/input:training_dataset"
        )
        download_output_node = (
            "run:01ARZ3NDEKTSV4RRFFQ69G5FAA/attempt:1/stage:download/"
            f"receipt:{download_stage.resolved_spec.sha256}/output:dataset"
        )
        root = VerifiedDownloadSource(
            run_id="01ARZ3NDEKTSV4RRFFQ69G5FAA",
            attempt_id=1,
            stage_id="download",
            stage_receipt=download_stage,
            input_name="dataset",
            request=download.inputs["dataset"],
            body=retrievals["dataset"].body,
        )
        if forged_closure:
            root = root.model_copy(update={"attempt_id": 2})
        download_source_closure = DownloadSourceClosureReceipt(
            roots={"training_dataset": (root,)},
            nodes=(
                DownloadSourceNode(node_id=download_output_node, kind="stage_output"),
                DownloadSourceNode(node_id=train_input_node, kind="stage_input"),
            ),
            edges=(
                DownloadSourceEdge(
                    source=train_input_node,
                    target=download_output_node,
                    relation="future",
                ),
            ),
        )

    train_commit = "8" * 40
    train_invocation = publish_invocation(
        store,
        run=run,
        stage_id="train",
        stage=train,
        input_paths={
            "training_dataset": str(download.outputs["dataset"].path),
        },
        started_at=datetime(2026, 8, 20, 20, 11, tzinfo=UTC),
        completed_at=datetime(2026, 8, 20, 20, 29, tzinfo=UTC),
        commit=PRODUCER_RESULT_COMMIT,
    )
    resolved_train = ComputationResult(
        kind="train",
        application=run.stages[1].resolve(run_reference.stored_at),
        completion=ExecutedStageCompletion(
            source=train_source,
            env=resolved_env,
            execution_context=execution_context(),
            startup=startup_receipt(run),
            invocation=train_invocation,
            command=("python", "-m", "viper._workers.stages"),
        ),
        inputs={
            "training_dataset": ResolvedProducerInputRef(
                producer=download_stage, name="dataset"
            ),
        },
        download_source_closure=download_source_closure,
        artifacts={
            TrainKeys.MODEL: add_single_artifact(
                store,
                train_commit,
                str(train.outputs[TrainKeys.MODEL].path),
                str(train.outputs[TrainKeys.MODEL].relative_path),
                b"producer model",
            ),
            TrainKeys.RESUME_STATE: add_single_artifact(
                store,
                train_commit,
                str(train.outputs[TrainKeys.RESUME_STATE].path),
                str(train.outputs[TrainKeys.RESUME_STATE].relative_path),
                resume_state_bytes(),
            ),
        },
        completed_at=datetime(2026, 8, 20, 20, 30, tzinfo=UTC),
    )
    train_stage = publish_resolved_stage(
        store,
        run_root_path=run_root,
        stage_id="train",
        snapshot_commit=train_commit,
        resolved_spec=resolved_train,
    )
    attempt = RunAttempt(
        attempt_id=1,
        purpose="run",
        status="succeeded",
        started_at=datetime(2026, 8, 20, 20, tzinfo=UTC),
        completed_at=datetime(2026, 8, 20, 20, 35, tzinfo=UTC),
        resolved_stages=(download_stage, train_stage),
        invocations=(train_invocation,),
        journal=publish_attempt_journal(
            store,
            run_root_path=run_root,
            attempt_id=1,
            commit=PRODUCER_RESULT_COMMIT,
        ),
        measurement_files=(),
        log_files=(),
        failure=None,
    )
    resolved_run = RunResult(
        spec=run_reference,
        status="succeeded",
        attempts=(
            publish_attempt(
                store,
                run_root_path=run_root,
                attempt=attempt,
                commit=PRODUCER_RESULT_COMMIT,
            ),
        ),
        successful_attempt_id=1,
        completed_at=datetime(2026, 8, 20, 20, 36, tzinfo=UTC),
    )
    resolved_run_raw = yaml_bytes(resolved_run)
    resolved_run_location = hf_file(
        PRODUCER_RESULT_COMMIT,
        f"{run_root}/resolved.yaml",
    )
    store.put(resolved_run_location, resolved_run_raw)
    reference = RunResultRef(
        sha256=sha256(resolved_run_raw),
        bytes=len(resolved_run_raw),
        stored_at=resolved_run_location,
    )
    return reference, {
        "dataset": training_dataset_raw,
        "dataset_ref": download_stage,
        "run": resolved_run,
    }


def build_complete_fixture(
    *,
    benchmark_enabled: bool = False,
    benchmark_threshold: float = 0.9,
    unrestricted_stage: str | None = None,
    producer_evaluation_role: DataRole | None = None,
    plan_in_gcs: bool = False,
    external_training: bytes | None = None,
) -> tuple[
    RunResult,
    DocumentStore,
    HuggingFaceFileRef,
]:
    """Publish one complete valid provenance chain and return its roots."""
    store = DocumentStore()
    evaluation_role = DataRole.BENCHMARK if benchmark_enabled else DataRole.TEST
    producer_run_ref, producer_records = publish_producer_run(
        store,
        evaluation_role=producer_evaluation_role or evaluation_role,
    )

    training_dataset_pointer = ArtifactPointer(
        run=producer_run_ref,
        artifact=StageArtifactRef(stage_id="download", artifact_name="dataset"),
    )
    evaluation_dataset_pointer = ArtifactPointer(
        run=producer_run_ref,
        artifact=StageArtifactRef(
            stage_id="download",
            artifact_name="evaluation_dataset",
        ),
    )
    split_pointer = ArtifactPointer(
        run=producer_run_ref,
        artifact=StageArtifactRef(stage_id="download", artifact_name="split"),
    )
    training_dataset_pointer_path = (
        f".viper/pointers/{producer_run_ref.sha256}/download/dataset.pointer.yaml"
    )
    evaluation_dataset_pointer_path = (
        f".viper/pointers/{producer_run_ref.sha256}/download/"
        "evaluation_dataset.pointer.yaml"
    )
    split_pointer_path = (
        f".viper/pointers/{producer_run_ref.sha256}/download/split.pointer.yaml"
    )
    resolved_training_dataset_pointer = resolved_pointer(
        store,
        MAIN_SOURCE_COMMIT,
        training_dataset_pointer_path,
        training_dataset_pointer,
    )
    resolved_evaluation_dataset_pointer = resolved_pointer(
        store,
        MAIN_SOURCE_COMMIT,
        evaluation_dataset_pointer_path,
        evaluation_dataset_pointer,
    )
    resolved_split_pointer = resolved_pointer(
        store,
        MAIN_SOURCE_COMMIT,
        split_pointer_path,
        split_pointer,
    )

    run_id = "01ARZ3NDEKTSV4RRFFQ69G5FAB"
    run_root = f"experiments/model_eval/runs/baseline/{run_id}"
    external_source = LocalSource(path="inputs/raw/benchmark-training.bin")
    build = BuildApplication(
        file_access="declared"
        if benchmark_enabled and unrestricted_stage != "build"
        else "unrestricted",
        implementation=stage_implementation_ref(
            "features/build_prior.py",
            BUILD_SOURCE,
            symbol="build_prior",
        ),
        config_type=config_type_ref("build"),
        inputs={
            "dataset": ExternalInputRef(
                source=external_source, data_role=DataRole.TRAIN
            )
            if external_training is not None
            else StoredInputRef(
                kind="stored",
                pointer=resolved_training_dataset_pointer,
                path="inputs/datasets/toy/current.bin",
                data_role=DataRole.TRAIN,
            )
        },
        config=config.BuildConfig(),
        outputs={  # pyright: ignore[reportArgumentType]
            "prior": OutputSpec(
                kind="bundle",
                path=f"{run_root}/artifacts/build/prior/toy",
                relative_path="toy",
                loader=loader_ref("prior_bundle", bundle=True),
                data_role=DataRole.TRAIN,
            )
        },
    )
    train = TrainApplication(
        file_access="declared"
        if benchmark_enabled and unrestricted_stage != "train"
        else "unrestricted",
        metric_ids=("training_loss",),
        objective=MetricObjectiveSpec(
            metric_id="training_loss",
            direction="min",
        ),
        implementation=stage_implementation_ref(
            "training/fit.py",
            TRAIN_SOURCE,
            symbol="fit",
        ),
        config_type=config_type_ref("train"),
        inputs={
            "prior": FutureInputRef(
                kind="future",
                producer_stage_id="build",
                name="prior",
            )
        },
        config=config.TrainConfig.model_validate(
            {"epochs": 2, "batch_size": 2, "learning_rate": 0.01}
        ),
        outputs={  # pyright: ignore[reportArgumentType]
            TrainKeys.MODEL: OutputSpec(
                kind="file",
                path=f"{run_root}/artifacts/train/model/parameters.bin",
                relative_path="parameters.bin",
                loader=loader_ref("bytes_file"),
                data_role=DataRole.TRAIN,
            ),
            TrainKeys.RESUME_STATE: OutputSpec(
                kind="file",
                path=f"{run_root}/artifacts/train/resume_state/resume_state.bin",
                relative_path="resume_state.bin",
                loader=loader_ref("resume_state"),
                data_role=DataRole.TRAIN,
            ),
        },
    )
    evaluate = EvaluateSpec(
        file_access="declared"
        if benchmark_enabled and unrestricted_stage != "evaluate"
        else "unrestricted",
        implementation=stage_implementation_ref(
            "evaluation/predict.py",
            EVALUATE_SOURCE,
            symbol="predict",
        ),
        config_type=current_config.type_ref(current_config.EvalConfig),
        eval_id="toy_predictions",
        metric_ids=("pearson_correlation",),
        objective=MetricObjectiveSpec(
            metric_id="pearson_correlation",
            direction="max",
        ),
        split_inputs=("test_split",),
        inputs={
            "model": FutureInputRef(
                kind="future",
                producer_stage_id="train",
                name=TrainKeys.MODEL,
            ),
            "test": StoredInputRef(
                kind="stored",
                pointer=resolved_evaluation_dataset_pointer,
                path="inputs/datasets/toy/evaluation.bin",
                data_role=evaluation_role,
            ),
            "test_split": StoredInputRef(
                kind="stored",
                pointer=resolved_split_pointer,
                path="inputs/benchmarks/toy/test_split.json",
                data_role=evaluation_role,
            ),
        },
        config=current_config.EvalConfig(),
        outputs={  # pyright: ignore[reportArgumentType]
            "predictions": OutputSpec(
                kind="file",
                path=(f"{run_root}/artifacts/evaluate/predictions/predictions.json"),
                relative_path="predictions.json",
                loader=loader_ref("json_file"),
                data_role=evaluation_role,
            )
        },
    )
    stage_specs: list[tuple[str, StageApplication]] = [
        ("build", build),
        ("train", train),
        ("evaluate", evaluate),
    ]
    run = make_run(
        experiment_id="model_eval",
        run_id=run_id,
        source_commit=MAIN_SOURCE_COMMIT,
        plan_commit=MAIN_PLAN_COMMIT,
        stage_specs=stage_specs,
        estimator_stage_id="train",
    )
    benchmark = None
    if benchmark_enabled:
        benchmark = BenchmarkSpec(
            benchmark_id="toy_strict",
            eval_id="toy_predictions",
            test=resolved_evaluation_dataset_pointer,
            splits={"test_split": resolved_split_pointer},
            metric_ids=("pearson_correlation",),
            criteria=(
                MetricCriterion(
                    metric_id="pearson_correlation",
                    comparison="ge",
                    threshold=benchmark_threshold,
                ),
            ),
        )
        run = run.model_copy(update={"benchmark_id": benchmark.benchmark_id})
    experiment = ExperimentSpec(
        experiment_id="model_eval",
        factors=(),
        variant_ids=("baseline",),
        replicates=(ReplicateSpec(replicate_id="replicate_01", seed=42),),
        metrics=(
            metric_spec("training_loss", "training"),
            metric_spec(
                "pearson_correlation",
                "evaluation",
                data_role=evaluation_role,
            ),
        ),
    )
    variant = VariantSpec(
        experiment_id="model_eval",
        variant_id="baseline",
        levels={},
        config_digests={
            "build": stage_config_sha256("build", build.config),
            "train": stage_config_sha256("train", train.config),
            "evaluate": stage_config_sha256("eval", evaluate.config),
        },
    )
    run_reference = add_plan_records(
        store,
        run=run,
        stage_specs=stage_specs,
        experiment=experiment,
        variant=variant,
        plan_commit=MAIN_PLAN_COMMIT,
        benchmark=benchmark,
        plan_in_gcs=plan_in_gcs,
    )

    add_loader(store, MAIN_SOURCE_COMMIT, "prior_bundle", bundle=True)
    add_loader(store, MAIN_SOURCE_COMMIT, "bytes_file")
    add_loader(store, MAIN_SOURCE_COMMIT, "resume_state")
    add_loader(store, MAIN_SOURCE_COMMIT, "json_file")
    for parameter_kind in ("build", "train", "evaluate"):
        add_source_file(
            store,
            MAIN_SOURCE_COMMIT,
            config_type_ref(parameter_kind).path,
            config_type_source(parameter_kind),
        )
    resolved_env = resolved_environment(store, MAIN_SOURCE_COMMIT)
    build_source = add_source_file(
        store,
        MAIN_SOURCE_COMMIT,
        str(build.implementation.path),
        BUILD_SOURCE,
    )
    train_source = add_source_file(
        store,
        MAIN_SOURCE_COMMIT,
        str(train.implementation.path),
        TRAIN_SOURCE,
    )
    evaluate_source = add_source_file(
        store,
        MAIN_SOURCE_COMMIT,
        str(evaluate.implementation.path),
        EVALUATE_SOURCE,
    )

    build_commit = "9" * 40
    prior_members = {
        "adjacency.bin": b"adjacency",
        "metadata.json": b'{"genes":2}\n',
    }
    prior_artifact = add_bundle_artifact(
        store,
        build_commit,
        str(build.outputs["prior"].path),
        str(build.outputs["prior"].relative_path),
        prior_members,
    )
    build_binding: ResolvedProducerInputRef | ResolvedExternalInputRef = (
        ResolvedProducerInputRef(
            producer=producer_records["dataset_ref"],
            name="dataset",
            pointer=resolved_training_dataset_pointer,
        )
    )
    if external_training is not None:
        captured = captured_input_snapshot_path(
            stage_id="build", input_name="dataset", source_path=external_source.path
        )
        store.put(hf_file(build_commit, captured), external_training)
        build_binding = ResolvedExternalInputRef(
            source=external_source,
            data_role=DataRole.TRAIN,
            file=SnapshotFileRef(
                path=captured,
                sha256=sha256(external_training),
                bytes=len(external_training),
            ),
        )
    build_invocation = publish_invocation(
        store,
        run=run,
        stage_id="build",
        stage=build,
        input_paths={
            "dataset": captured_input_path(
                run_id=run.run_id,
                attempt_id=1,
                stage_id="build",
                input_name="dataset",
                source_path=external_source.path,
            )
            if external_training is not None
            else "inputs/datasets/toy/current.bin"
        },
        started_at=datetime(2026, 8, 20, 21, 1, tzinfo=UTC),
        completed_at=datetime(2026, 8, 20, 21, 9, tzinfo=UTC),
        commit=MAIN_FILES_COMMIT,
    )
    resolved_build = ComputationResult(
        kind="build",
        application=run.stages[0].resolve(run_reference.stored_at),
        completion=ExecutedStageCompletion(
            source=build_source,
            env=resolved_env,
            execution_context=execution_context(),
            startup=startup_receipt(run),
            invocation=build_invocation,
            command=("python", "-m", "viper._workers.stages"),
        ),
        inputs={"dataset": build_binding},
        artifacts={"prior": prior_artifact},
        completed_at=datetime(2026, 8, 20, 21, 10, tzinfo=UTC),
    )
    build_stage = publish_resolved_stage(
        store,
        run_root_path=run_root,
        stage_id="build",
        snapshot_commit=build_commit,
        resolved_spec=resolved_build,
    )

    train_commit = "a" * 40
    train_invocation = publish_invocation(
        store,
        run=run,
        stage_id="train",
        stage=train,
        input_paths={"prior": str(build.outputs["prior"].path)},
        started_at=datetime(2026, 8, 20, 21, 11, tzinfo=UTC),
        completed_at=datetime(2026, 8, 20, 21, 29, tzinfo=UTC),
        commit=MAIN_FILES_COMMIT,
    )
    resolved_train = ComputationResult(
        kind="train",
        application=run.stages[1].resolve(run_reference.stored_at),
        completion=ExecutedStageCompletion(
            source=train_source,
            env=resolved_env,
            execution_context=execution_context(),
            startup=startup_receipt(run),
            invocation=train_invocation,
            command=("python", "-m", "viper._workers.stages"),
        ),
        inputs={"prior": ResolvedProducerInputRef(producer=build_stage, name="prior")},
        artifacts={
            TrainKeys.MODEL: add_single_artifact(
                store,
                train_commit,
                str(train.outputs[TrainKeys.MODEL].path),
                str(train.outputs[TrainKeys.MODEL].relative_path),
                b"final model parameters",
            ),
            TrainKeys.RESUME_STATE: add_single_artifact(
                store,
                train_commit,
                str(train.outputs[TrainKeys.RESUME_STATE].path),
                str(train.outputs[TrainKeys.RESUME_STATE].relative_path),
                resume_state_bytes(),
            ),
        },
        completed_at=datetime(2026, 8, 20, 21, 30, tzinfo=UTC),
    )
    train_stage = publish_resolved_stage(
        store,
        run_root_path=run_root,
        stage_id="train",
        snapshot_commit=train_commit,
        resolved_spec=resolved_train,
    )

    evaluate_commit = "b" * 40
    evaluate_invocation = publish_invocation(
        store,
        run=run,
        stage_id="evaluate",
        stage=evaluate,
        input_paths={
            "model": str(train.outputs[TrainKeys.MODEL].path),
            "test": "inputs/datasets/toy/evaluation.bin",
            "test_split": "inputs/benchmarks/toy/test_split.json",
        },
        started_at=datetime(2026, 8, 20, 21, 31, tzinfo=UTC),
        completed_at=datetime(2026, 8, 20, 21, 39, tzinfo=UTC),
        commit=MAIN_FILES_COMMIT,
    )
    resolved_evaluate = ComputationResult(
        kind="eval",
        application=run.stages[2].resolve(run_reference.stored_at),
        completion=ExecutedStageCompletion(
            source=evaluate_source,
            env=resolved_env,
            execution_context=execution_context(),
            startup=startup_receipt(run),
            invocation=evaluate_invocation,
            command=("python", "-m", "viper._workers.stages"),
        ),
        inputs={
            "model": ResolvedProducerInputRef(
                producer=train_stage, name=TrainKeys.MODEL
            ),
            "test": ResolvedProducerInputRef(
                producer=producer_records["dataset_ref"],
                name="evaluation_dataset",
                pointer=resolved_evaluation_dataset_pointer,
            ),
            "test_split": ResolvedProducerInputRef(
                producer=producer_records["dataset_ref"],
                name="split",
                pointer=resolved_split_pointer,
            ),
        },
        artifacts={
            "predictions": add_single_artifact(
                store,
                evaluate_commit,
                str(evaluate.outputs["predictions"].path),
                str(evaluate.outputs["predictions"].relative_path),
                b"fixed predictions",
            )
        },
        completed_at=datetime(2026, 8, 20, 21, 40, tzinfo=UTC),
    )
    evaluate_stage = publish_resolved_stage(
        store,
        run_root_path=run_root,
        stage_id="evaluate",
        snapshot_commit=evaluate_commit,
        resolved_spec=resolved_evaluate,
    )

    measurement_raw = (
        b'{"run_id":"01ARZ3NDEKTSV4RRFFQ69G5FAB",'
        b'"attempt_id":1,"stage_id":"evaluate",'
        b'"metric_id":"pearson_correlation","value":0.91,'
        b'"measured_at":"2026-08-20T21:41:00Z"}\n'
    )
    measurement_location = hf_file(
        MAIN_FILES_COMMIT,
        f"{run_root}/attempts/1/measurements/evaluate.pearson_correlation.jsonl",
    )
    store.put(measurement_location, measurement_raw)
    measurement_reference = ResolvedFileRef(
        sha256=sha256(measurement_raw),
        bytes=len(measurement_raw),
        stored_at=measurement_location,
    )
    predictions = resolved_evaluate.artifacts["predictions"]
    assert isinstance(predictions, ResolvedSingleFileArtifact)
    metric_verification_reference = publish_metric_verification(
        store,
        run=run,
        attempt_id=1,
        stage_id="evaluate",
        metric=experiment.metrics[1],
        measurement_raw=measurement_raw,
        stage_completed_at=resolved_evaluate.completed_at,
        dependency_files=(
            ResolvedFileRef(
                sha256=predictions.file.sha256,
                bytes=predictions.file.bytes,
                stored_at=hf_file(evaluate_commit, str(predictions.file.path)),
            ),
        ),
        commit=MAIN_FILES_COMMIT,
    )
    attempt = RunAttempt(
        attempt_id=1,
        purpose="run",
        status="succeeded",
        started_at=datetime(2026, 8, 20, 21, tzinfo=UTC),
        completed_at=datetime(2026, 8, 20, 21, 45, tzinfo=UTC),
        resolved_stages=(build_stage, train_stage, evaluate_stage),
        invocations=(build_invocation, train_invocation, evaluate_invocation),
        journal=publish_attempt_journal(
            store,
            run_root_path=run_root,
            attempt_id=1,
            commit=MAIN_FILES_COMMIT,
        ),
        measurement_files=(measurement_reference,),
        metric_verification_files=(metric_verification_reference,),
        log_files=(),
        failure=None,
    )
    resolved_run = RunResult(
        spec=run_reference,
        status="succeeded",
        attempts=(
            publish_attempt(
                store,
                run_root_path=run_root,
                attempt=attempt,
                commit=MAIN_FILES_COMMIT,
            ),
        ),
        successful_attempt_id=1,
        completed_at=datetime(2026, 8, 20, 21, 46, tzinfo=UTC),
    )
    tamper_location = hf_file(
        build_commit,
        f"{build.outputs['prior'].path}/adjacency.bin",
    )
    return resolved_run, store, tamper_location


def copy_snapshot_files(
    store: DocumentStore,
    source_commit: str,
    target_commit: str,
) -> None:
    """Copy all files between immutable stage-result snapshots."""
    for key, raw in tuple(store.documents.items()):
        kind, repository, commit, path, repo_type = key
        if (
            kind == "huggingface"
            and repository == ARTIFACT_REPOSITORY
            and commit == source_commit
            and repo_type == "dataset"
        ):
            store.put(hf_file(target_commit, path), raw)


def snapshot_revision(snapshot: StageResultSnapshotRef) -> str:
    """Return the revision field used by a snapshot's storage backend."""
    if isinstance(snapshot, GcsStageResultSnapshotRef):
        return snapshot.revision
    return snapshot.commit


def build_benchmark_fixture(
    *,
    threshold: float = 0.9,
    external_training: bytes | None = None,
    confirmation_training: bytes | None = None,
    unrestricted_stage: str | None = None,
) -> tuple[
    BenchmarkResult,
    RunResult,
    DocumentStore,
]:
    """Publish a strict benchmark and its independent confirmation run."""
    resolved_run, store, _ = build_complete_fixture(
        benchmark_enabled=True,
        benchmark_threshold=threshold,
        unrestricted_stage=unrestricted_stage,
        external_training=external_training,
    )
    selected_attempt = fetch_attempt(store, resolved_run.attempts[-1])
    run_root = str(resolved_run.spec.stored_at.path).removesuffix("/spec.yaml")
    run = RunPlan.model_validate(
        yaml.safe_load(store.fetch(resolved_run.spec.stored_at))
    )

    build_spec, train_spec, evaluate_spec = (
        TypeAdapter(ComputationApplicationUnion).validate_python(
            yaml.safe_load(
                store.fetch(item.resolve(resolved_run.spec.stored_at).stored_at)
            )
        )
        for item in run.stages
    )
    original_build, original_train, original_evaluate = selected_attempt.resolved_stages
    build_commit = "c" * 40
    train_commit = "d" * 40
    evaluate_commit = "e" * 40

    copy_snapshot_files(store, snapshot_revision(original_build.snapshot), build_commit)
    resolved_build = ComputationResult.model_validate(
        yaml.safe_load(
            store.fetch(
                hf_file(
                    snapshot_revision(original_build.snapshot),
                    str(original_build.resolved_spec.path),
                )
            )
        )
    )
    assert resolved_build.kind == "build"
    binding = resolved_build.inputs["dataset"]
    if isinstance(binding, ResolvedExternalInputRef):
        if confirmation_training is not None:
            store.put(hf_file(build_commit, binding.file.path), confirmation_training)
            binding = binding.model_copy(
                update={
                    "file": binding.file.model_copy(
                        update={
                            "sha256": sha256(confirmation_training),
                            "bytes": len(confirmation_training),
                        }
                    )
                }
            )
            resolved_build = resolved_build.model_copy(
                update={"inputs": {"dataset": binding}}
            )
        input_path = captured_input_path(
            run_id=run.run_id,
            attempt_id=2,
            stage_id="build",
            input_name="dataset",
            source_path=binding.source.path,
        )
    else:
        input_path = "inputs/datasets/toy/current.bin"
    build_invocation = publish_invocation(
        store,
        run=run,
        stage_id="build",
        stage=build_spec,
        input_paths={"dataset": input_path},
        started_at=datetime(2026, 8, 20, 21, 1, tzinfo=UTC),
        completed_at=datetime(2026, 8, 20, 21, 9, tzinfo=UTC),
        commit="f" * 40,
        attempt_id=2,
    )
    assert resolved_build.completion.kind == "executed"
    resolved_build = resolved_build.model_copy(
        update={
            "completion": resolved_build.completion.model_copy(
                update={"invocation": build_invocation}
            )
        }
    )
    confirmation_build = publish_resolved_stage(
        store,
        run_root_path=run_root,
        stage_id="build",
        snapshot_commit=build_commit,
        resolved_spec=resolved_build,
    )

    copy_snapshot_files(store, snapshot_revision(original_train.snapshot), train_commit)
    resolved_train = ComputationResult.model_validate(
        yaml.safe_load(
            store.fetch(
                hf_file(
                    snapshot_revision(original_train.snapshot),
                    str(original_train.resolved_spec.path),
                )
            )
        )
    )
    assert resolved_train.kind == "train"
    candidate_configs = resolved_train.artifacts[TrainKeys.MODEL]
    resolved_train = resolved_train.model_copy(
        update={
            "inputs": {
                "prior": ResolvedProducerInputRef(
                    producer=confirmation_build, name="prior"
                )
            }
        }
    )
    train_invocation = publish_invocation(
        store,
        run=run,
        stage_id="train",
        stage=train_spec,
        input_paths={"prior": str(build_spec.outputs["prior"].path)},
        started_at=datetime(2026, 8, 20, 21, 11, tzinfo=UTC),
        completed_at=datetime(2026, 8, 20, 21, 29, tzinfo=UTC),
        commit="f" * 40,
        attempt_id=2,
    )
    assert resolved_train.completion.kind == "executed"
    resolved_train = resolved_train.model_copy(
        update={
            "completion": resolved_train.completion.model_copy(
                update={"invocation": train_invocation}
            )
        }
    )
    confirmation_train = publish_resolved_stage(
        store,
        run_root_path=run_root,
        stage_id="train",
        snapshot_commit=train_commit,
        resolved_spec=resolved_train,
    )

    copy_snapshot_files(
        store, snapshot_revision(original_evaluate.snapshot), evaluate_commit
    )
    resolved_evaluate = ComputationResult.model_validate(
        yaml.safe_load(
            store.fetch(
                hf_file(
                    snapshot_revision(original_evaluate.snapshot),
                    str(original_evaluate.resolved_spec.path),
                )
            )
        )
    )
    assert resolved_evaluate.kind == "eval"
    candidate_predictions = resolved_evaluate.artifacts[EvalKeys.PREDICTIONS]
    resolved_evaluate = resolved_evaluate.model_copy(
        update={
            "inputs": {
                **resolved_evaluate.inputs,
                "model": ResolvedProducerInputRef(
                    producer=confirmation_train, name=TrainKeys.MODEL
                ),
            }
        }
    )
    evaluate_invocation = publish_invocation(
        store,
        run=run,
        stage_id="evaluate",
        stage=evaluate_spec,
        input_paths={
            "model": str(train_spec.outputs[TrainKeys.MODEL].path),
            "test": "inputs/datasets/toy/evaluation.bin",
            "test_split": "inputs/benchmarks/toy/test_split.json",
        },
        started_at=datetime(2026, 8, 20, 21, 31, tzinfo=UTC),
        completed_at=datetime(2026, 8, 20, 21, 39, tzinfo=UTC),
        commit="f" * 40,
        attempt_id=2,
    )
    assert resolved_evaluate.completion.kind == "executed"
    resolved_evaluate = resolved_evaluate.model_copy(
        update={
            "completion": resolved_evaluate.completion.model_copy(
                update={"invocation": evaluate_invocation}
            )
        }
    )
    confirmation_evaluate = publish_resolved_stage(
        store,
        run_root_path=run_root,
        stage_id="evaluate",
        snapshot_commit=evaluate_commit,
        resolved_spec=resolved_evaluate,
    )

    measurement_raw = (
        b'{"run_id":"01ARZ3NDEKTSV4RRFFQ69G5FAB",'
        b'"attempt_id":2,"stage_id":"evaluate",'
        b'"metric_id":"pearson_correlation","value":0.91,'
        b'"measured_at":"2026-08-20T21:41:00Z"}\n'
    )
    measurement_location = hf_file(
        "f" * 40,
        f"{run_root}/attempts/2/measurements/evaluate.pearson_correlation.jsonl",
    )
    store.put(measurement_location, measurement_raw)
    experiment = ExperimentSpec.model_validate(
        yaml.safe_load(
            store.fetch(
                git_file(
                    MAIN_PLAN_COMMIT,
                    "experiments/model_eval/spec.yaml",
                )
            )
        )
    )
    predictions = resolved_evaluate.artifacts["predictions"]
    assert isinstance(predictions, ResolvedSingleFileArtifact)
    metric_verification_reference = publish_metric_verification(
        store,
        run=run,
        attempt_id=2,
        stage_id="evaluate",
        metric=experiment.metrics[1],
        measurement_raw=measurement_raw,
        stage_completed_at=resolved_evaluate.completed_at,
        dependency_files=(
            ResolvedFileRef(
                sha256=predictions.file.sha256,
                bytes=predictions.file.bytes,
                stored_at=hf_file(evaluate_commit, str(predictions.file.path)),
            ),
        ),
        commit="f" * 40,
    )
    confirmation = RunAttempt(
        attempt_id=2,
        purpose="benchmark_confirmation",
        status="succeeded",
        started_at=datetime(2026, 8, 20, 21, tzinfo=UTC),
        completed_at=datetime(2026, 8, 20, 21, 45, tzinfo=UTC),
        resolved_stages=(
            confirmation_build,
            confirmation_train,
            confirmation_evaluate,
        ),
        invocations=(build_invocation, train_invocation, evaluate_invocation),
        journal=publish_attempt_journal(
            store,
            run_root_path=run_root,
            attempt_id=2,
            commit="f" * 40,
        ),
        measurement_files=(
            ResolvedFileRef(
                sha256=sha256(measurement_raw),
                bytes=len(measurement_raw),
                stored_at=measurement_location,
            ),
        ),
        metric_verification_files=(metric_verification_reference,),
        log_files=(),
        failure=None,
    )

    resolved_run_raw = serialize_document(resolved_run)
    resolved_run_location = hf_file("0" * 40, f"{run_root}/resolved.yaml")
    store.put(resolved_run_location, resolved_run_raw)
    run_reference = RunResultRef(
        sha256=sha256(resolved_run_raw),
        bytes=len(resolved_run_raw),
        stored_at=resolved_run_location,
    )

    benchmark_path = "benchmarks/toy_strict/spec.yaml"
    benchmark_location = git_file(MAIN_PLAN_COMMIT, benchmark_path)
    benchmark_raw = store.fetch(benchmark_location)
    benchmark_reference = ResolvedBenchmarkSpecRef(
        sha256=sha256(benchmark_raw),
        bytes=len(benchmark_raw),
        stored_at=benchmark_location,
    )
    result = BenchmarkResult(
        benchmark=benchmark_reference,
        run=run_reference,
        confirmation=publish_attempt(
            store,
            run_root_path=run_root,
            attempt=confirmation,
            commit="f" * 40,
        ),
        artifacts=(
            ArtifactComparisonReceipt(
                artifact=run.estimator,
                candidate_stage=original_train,
                confirmation_stage=confirmation_train,
                candidate_digest=document_digest(candidate_configs),
                confirmation_digest=document_digest(
                    resolved_train.artifacts[TrainKeys.MODEL]
                ),
                passed=True,
            ),
            ArtifactComparisonReceipt(
                artifact=StageArtifactRef(
                    stage_id="evaluate",
                    artifact_name=EvalKeys.PREDICTIONS,
                ),
                candidate_stage=original_evaluate,
                confirmation_stage=confirmation_evaluate,
                candidate_digest=document_digest(candidate_predictions),
                confirmation_digest=document_digest(
                    resolved_evaluate.artifacts[EvalKeys.PREDICTIONS]
                ),
                passed=True,
            ),
        ),
        metrics=(
            BenchmarkMetricResult(
                metric_id="pearson_correlation",
                candidate_verification=selected_attempt.metric_verification_files[0],
                confirmation_verification=metric_verification_reference,
                candidate_value=0.91,
                confirmation_value=0.91,
                matched=True,
                criterion=MetricCriterionResult(
                    criterion=MetricCriterion(
                        metric_id="pearson_correlation",
                        comparison="ge",
                        threshold=threshold,
                    ),
                    candidate_passed=0.91 >= threshold,
                    confirmation_passed=0.91 >= threshold,
                    passed=0.91 >= threshold,
                ),
            ),
        ),
        status="passed" if 0.91 >= threshold else "failed",
        completed_at=datetime(2026, 8, 20, 21, 50, tzinfo=UTC),
    )
    return result, resolved_run, store


def test_download_verification_binds_receipt_to_artifact() -> None:
    """Verify one runner-owned response and artifact through the public boundary."""
    store = DocumentStore()
    _, records = publish_producer_run(store)

    verified = verify_run_result(
        records["run"],
        policy=POLICY,
        fetcher=store.fetch,
    )
    download = verified.resolved_stages["download"]

    assert isinstance(download, DownloadResult)
    artifact = download.artifacts["dataset"]
    assert isinstance(artifact, ResolvedSingleFileArtifact)
    assert download.retrievals["dataset"].body == artifact.file


def test_download_source_closure_follows_future_input_to_download_receipt() -> None:
    """Accept a same-run Future input through its immutable Download receipt."""
    store = DocumentStore()
    _, records = publish_producer_run(store)
    verified = verify_run_result(
        records["run"],
        policy=POLICY,
        fetcher=store.fetch,
    )
    attempt = verified.attempts[0]
    train = verified.resolved_stages["train"]
    assert isinstance(train, ComputationResult)
    assert train.kind == "train"
    receipt = verification.verify_download_source_closure(
        "train",
        cast(TrainApplication, verified.plan.stages["train"]),
        run=verified.plan.run,
        attempt_id=attempt.attempt_id,
        resolved_inputs=train.inputs,
        stage_specs=verified.plan.stages,
        completed_stages={stage.stage_id: stage for stage in attempt.resolved_stages},
        completed_results=verified.resolved_stages,
        policy=POLICY,
        fetcher=store.fetch,
    )

    assert tuple(receipt.roots) == ("training_dataset",)
    root = receipt.roots["training_dataset"][0]
    assert root.stage_id == "download"
    assert root.input_name == "dataset"
    assert root.body.sha256 == sha256(records["dataset"])


def test_terminal_verification_rebuilds_download_source_closure() -> None:
    """Accept the retained receipt only when an independent graph walk matches it."""
    store = DocumentStore()
    _, records = publish_producer_run(store, download_rooted=True)

    verified = verify_run_result(
        records["run"],
        policy=POLICY,
        fetcher=store.fetch,
    )

    train = verified.resolved_stages["train"]
    assert isinstance(train, ComputationResult)
    assert train.kind == "train"
    assert train.download_source_closure is not None


def test_terminal_verification_rejects_forged_download_source_closure() -> None:
    """Reject a retained root identity that the resolved graph cannot reproduce."""
    store = DocumentStore()
    _, records = publish_producer_run(
        store,
        download_rooted=True,
        forged_closure=True,
    )

    with pytest.raises(VerificationError, match="closure receipt differs"):
        verify_run_result(
            records["run"],
            policy=POLICY,
            fetcher=store.fetch,
        )


def test_download_roots_keep_distinct_stage_receipts_with_shared_ids() -> None:
    """Do not collapse distinct producer receipts that reuse semantic IDs."""
    store = DocumentStore()
    _, records = publish_producer_run(store)
    verified = verify_run_result(records["run"], policy=POLICY, fetcher=store.fetch)
    download = verified.resolved_stages["download"]
    assert isinstance(download, DownloadResult)
    stage = verified.attempts[0].resolved_stages[0]
    alternate = stage.model_copy(
        update={
            "resolved_spec": stage.resolved_spec.model_copy(update={"sha256": "f" * 64})
        }
    )
    retrieval = download.retrievals["dataset"]
    roots = tuple(
        sorted(
            (
                VerifiedDownloadSource(
                    run_id=verified.plan.run.run_id,
                    attempt_id=1,
                    stage_id="download",
                    stage_receipt=receipt,
                    input_name="dataset",
                    request=retrieval.request,
                    body=retrieval.body,
                )
                for receipt in (stage, alternate)
            ),
            key=lambda root: root.stage_receipt.resolved_spec.sha256,
        )
    )
    node_ids = tuple(
        f"receipt:{root.stage_receipt.resolved_spec.sha256}" for root in roots
    )
    receipt = DownloadSourceClosureReceipt(
        roots={"dataset": roots},
        nodes=tuple(
            DownloadSourceNode(node_id=node_id, kind="stage_output")
            for node_id in node_ids
        ),
        edges=(
            DownloadSourceEdge(
                source=node_ids[0],
                target=node_ids[1],
                relation="selects",
            ),
        ),
    )

    assert len(receipt.roots["dataset"]) == 2


def test_download_source_closure_rejects_external_input() -> None:
    """Reject a local input even when its bytes were captured immutably."""
    stage = TrainApplication.model_construct(
        inputs={
            "training_dataset": ExternalInputRef(
                source=LocalSource(path="inputs/raw/dataset.bin"),
                data_role=DataRole.TRAIN,
            )
        }
    )
    resolved = ResolvedExternalInputRef(
        source=LocalSource(path="inputs/raw/dataset.bin"),
        file=SnapshotFileRef(path="inputs/raw/dataset.bin", sha256="a" * 64, bytes=1),
        data_role=DataRole.TRAIN,
    )

    with pytest.raises(VerificationError, match="external local file"):
        verification.verify_download_source_closure(
            "train",
            stage,
            run=RunPlan.model_construct(run_id="01ARZ3NDEKTSV4RRFFQ69G5FAA"),
            attempt_id=1,
            resolved_inputs={"training_dataset": resolved},
            stage_specs={},
            completed_stages={},
            completed_results={},
            policy=POLICY,
        )


def test_download_source_closure_follows_stored_input_to_producer_download() -> None:
    """Follow stored provenance without rereading an intermediate payload."""
    store = DocumentStore()
    producer_run, records = publish_producer_run(store, download_rooted=True)
    unrelated_attempt = ResolvedAttemptRef(
        sha256="0" * 64,
        bytes=999,
        stored_at=hf_file(
            PRODUCER_RESULT_COMMIT,
            (
                "experiments/source_data/runs/baseline/"
                "01ARZ3NDEKTSV4RRFFQ69G5FAA/attempts/2/resolved.yaml"
            ),
        ),
    )
    producer_result = records["run"].model_copy(
        update={"attempts": (unrelated_attempt, *records["run"].attempts)}
    )
    producer_raw = yaml_bytes(producer_result)
    store.put(producer_run.stored_at, producer_raw)
    producer_run = producer_run.model_copy(
        update={"sha256": sha256(producer_raw), "bytes": len(producer_raw)}
    )
    pointer = ArtifactPointer(
        run=producer_run,
        artifact=StageArtifactRef(
            stage_id="train",
            artifact_name=TrainKeys.MODEL,
        ),
    )
    resolved = resolved_pointer(
        store,
        MAIN_SOURCE_COMMIT,
        (f".viper/pointers/{producer_run.sha256}/train/{TrainKeys.MODEL}.pointer.yaml"),
        pointer,
    )
    stage = BuildApplication.model_construct(
        inputs={
            "prior": StoredInputRef(
                pointer=resolved,
                path="inputs/prior.bin",
                data_role=DataRole.TRAIN,
            )
        }
    )
    fetched_paths: list[str] = []

    def observe_fetch(location: StorageModel) -> bytes:
        fetched_paths.append(str(location.path))
        return store.fetch(location)

    observe_fetch.list_snapshot_files = store.list_snapshot_files  # type: ignore[attr-defined]

    receipt = verification.verify_download_source_closure(
        "consumer",
        stage,
        run=RunPlan.model_construct(run_id="01ARZ3NDEKTSV4RRFFQ69G5FAF"),
        attempt_id=1,
        resolved_inputs={
            "prior": ResolvedProducerInputRef(
                producer=fetch_attempt(
                    store, records["run"].attempts[0]
                ).resolved_stages[-1],
                name=TrainKeys.MODEL,
                pointer=resolved,
            )
        },
        stage_specs={},
        completed_stages={},
        completed_results={},
        policy=POLICY,
        fetcher=observe_fetch,
    )

    root = receipt.roots["prior"][0]
    assert root.stage_id == "download"
    assert root.input_name == "dataset"
    assert fetched_paths
    assert all(path.endswith(".yaml") for path in fetched_paths)
    assert not any("/artifacts/" in path for path in fetched_paths)
    assert not any("/attempts/2/" in path for path in fetched_paths)


def test_download_source_closure_follows_failed_run_completed_stage() -> None:
    """Follow reuse through a completed stage in a failed source run."""
    store = DocumentStore()
    source_run_ref, records = publish_producer_run(store)
    verified_source = verify_run_result(
        records["run"],
        policy=POLICY,
        fetcher=store.fetch,
    )
    source_attempt = verified_source.attempts[0]
    failed_at = source_attempt.completed_at + timedelta(minutes=1)
    failed_attempt = source_attempt.model_copy(
        update={
            "status": "failed",
            "completed_at": failed_at,
            "failure": AttemptFailure(
                code="verification_failed",
                stage_id=None,
                message="terminal verification failed after stage completion",
                occurred_at=failed_at,
            ),
        }
    )
    failed_attempt_reference = publish_attempt(
        store,
        run_root_path=(
            str(source_run_ref.stored_at.path).removesuffix("/resolved.yaml")
        ),
        attempt=failed_attempt,
        commit="6" * 40,
    )
    failed_run = records["run"].model_copy(
        update={
            "status": "failed",
            "attempts": (failed_attempt_reference,),
            "successful_attempt_id": None,
            "completed_at": failed_at + timedelta(minutes=1),
        }
    )
    failed_run_raw = yaml_bytes(failed_run)
    failed_run_location = hf_file(
        "5" * 40,
        str(source_run_ref.stored_at.path),
    )
    store.put(failed_run_location, failed_run_raw)
    failed_run_reference = RunResultRef(
        sha256=sha256(failed_run_raw),
        bytes=len(failed_run_raw),
        stored_at=failed_run_location,
    )
    source_stage = next(
        stage for stage in source_attempt.resolved_stages if stage.stage_id == "train"
    )
    source_train = verified_source.resolved_stages["train"]
    source_model = source_train.artifacts[TrainKeys.MODEL]
    source_state = source_train.artifacts[TrainKeys.RESUME_STATE]
    assert isinstance(source_model, ResolvedSingleFileArtifact)
    assert isinstance(source_state, ResolvedSingleFileArtifact)
    reuse_receipt = StageReuseReceipt(
        stage_id="train",
        key=StageReuseKey(
            stage_id="train",
            stage_sha256="1" * 64,
            inputs=(),
            seed=42,
            env_sha256="4" * 64,
            reproducibility_sha256="5" * 64,
            metric_sha256s=(),
        ),
        source_run=failed_run_reference,
        source_attempt=failed_attempt_reference,
        source_stage=source_stage,
        files=(
            ReusedStageFile(
                artifact_name=TrainKeys.MODEL,
                source=source_model.file,
                target=source_model.file,
            ),
            ReusedStageFile(
                artifact_name=TrainKeys.RESUME_STATE,
                source=source_state.file,
                target=source_state.file,
            ),
        ),
        metrics=(),
        completed_at=datetime(2026, 8, 20, 20, 40, tzinfo=UTC),
    )
    reuse_raw = yaml_bytes(reuse_receipt)
    reuse_location = hf_file(
        PRODUCER_RESULT_COMMIT,
        "experiments/reuse/runs/baseline/reuse/stages/train/reuse.yaml",
    )
    store.put(reuse_location, reuse_raw)
    reuse_reference = ResolvedStageReuseRef(
        sha256=sha256(reuse_raw),
        bytes=len(reuse_raw),
        stored_at=reuse_location,
    )
    current_run = verified_source.plan.run.model_copy(
        update={"run_id": "01ARZ3NDEKTSV4RRFFQ69G5FAC"}
    )
    producer_spec = BuildApplication.model_construct(
        inputs={},
        outputs=verified_source.plan.stages["train"].outputs,
    )
    assert isinstance(source_train, ComputationResult)
    assert isinstance(source_train.completion, ExecutedStageCompletion)
    producer_result = ComputationResult.model_construct(
        kind="build",
        completion=ReusedStageCompletion(
            receipt=reuse_reference, lockfile=source_train.completion.env.lockfile
        ),
        inputs={},
        artifacts=source_train.artifacts,
    )
    producer_reference = StageResultRef(
        stage_id="train",
        snapshot=source_stage.snapshot,
        resolved_spec=source_stage.resolved_spec,
    )
    consumer_spec = BuildApplication.model_construct(
        inputs={
            "model": FutureInputRef(
                producer_stage_id="train",
                name=TrainKeys.MODEL,
            )
        }
    )
    receipt = verification.verify_download_source_closure(
        "consumer",
        consumer_spec,
        run=current_run,
        attempt_id=1,
        resolved_inputs={
            "model": ResolvedProducerInputRef(
                producer=producer_reference, name=TrainKeys.MODEL
            )
        },
        stage_specs={"train": producer_spec},
        completed_stages={"train": producer_reference},
        completed_results={"train": producer_result},
        policy=POLICY,
        fetcher=store.fetch,
    )

    assert receipt.roots["model"][0].stage_id == "download"
    assert any(edge.relation == "reuse" for edge in receipt.edges)


def test_download_source_closure_rejects_future_cycle() -> None:
    """Reject a same-run dependency cycle without reading artifact payloads."""
    store = DocumentStore()
    _, records = publish_producer_run(store)
    verified = verify_run_result(
        records["run"],
        policy=POLICY,
        fetcher=store.fetch,
    )
    template_run = verified.plan.run
    template_attempt = verified.attempts[0]
    template_stage_ref = next(
        stage for stage in template_attempt.resolved_stages if stage.stage_id == "train"
    )
    template_result = verified.resolved_stages["train"]
    assert isinstance(template_result, ComputationResult)
    assert template_result.kind == "train"
    template_artifact = template_result.artifacts[TrainKeys.MODEL]
    template_output = verified.plan.stages["train"].outputs[TrainKeys.MODEL]
    stage_a_ref = template_stage_ref.model_copy(update={"stage_id": "stage_a"})
    stage_b_ref = template_stage_ref.model_copy(update={"stage_id": "stage_b"})
    stage_a = BuildApplication.model_construct(
        inputs={
            "source": FutureInputRef(
                producer_stage_id="stage_b",
                name="out",
            )
        },
        outputs={"out": template_output},
    )
    stage_b = BuildApplication.model_construct(
        inputs={
            "source": FutureInputRef(
                producer_stage_id="stage_a",
                name="out",
            )
        },
        outputs={"out": template_output},
    )
    result_a = ComputationResult.model_construct(
        kind="build",
        completion=template_result.completion,
        inputs={"source": ResolvedProducerInputRef(producer=stage_b_ref, name="out")},
        artifacts={"out": template_artifact},
    )
    result_b = ComputationResult.model_construct(
        kind="build",
        completion=template_result.completion,
        inputs={"source": ResolvedProducerInputRef(producer=stage_a_ref, name="out")},
        artifacts={"out": template_artifact},
    )
    consumer = BuildApplication.model_construct(
        inputs={
            "source": FutureInputRef(
                producer_stage_id="stage_a",
                name="out",
            )
        },
    )

    with pytest.raises(VerificationError, match="contains a cycle"):
        verification.verify_download_source_closure(
            "consumer",
            consumer,
            run=template_run,
            attempt_id=1,
            resolved_inputs={
                "source": ResolvedProducerInputRef(producer=stage_a_ref, name="out")
            },
            stage_specs={"stage_a": stage_a, "stage_b": stage_b},
            completed_stages={"stage_a": stage_a_ref, "stage_b": stage_b_ref},
            completed_results={"stage_a": result_a, "stage_b": result_b},
            policy=POLICY,
            fetcher=lambda _location: pytest.fail("closure fetched a payload"),
        )


def test_download_source_closure_visits_shared_ancestry_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bound a repeated diamond graph by its nodes while retaining all edges."""
    store = DocumentStore()
    _, records = publish_producer_run(store)
    verified = verify_run_result(records["run"], policy=POLICY, fetcher=store.fetch)
    references = {
        stage.stage_id: stage for stage in verified.attempts[0].resolved_stages
    }
    specs = dict(verified.plan.stages)
    results = dict(verified.resolved_stages)
    template = results["train"]
    assert isinstance(template, ComputationResult)
    assert template.kind == "train"
    previous = "download"
    output_name = "dataset"
    depth = 20
    for level in range(depth):
        stage_id = f"join_{level}"
        stage_ref = references["train"].model_copy(update={"stage_id": stage_id})
        spec = BuildApplication.model_construct(
            inputs={
                name: FutureInputRef(producer_stage_id=previous, name=output_name)
                for name in ("left", "right")
            },
            outputs={"out": specs["train"].outputs[TrainKeys.MODEL]},
        )
        result = ComputationResult.model_construct(
            kind="build",
            completion=template.completion,
            inputs={
                name: ResolvedProducerInputRef(
                    producer=references[previous], name=output_name
                )
                for name in ("left", "right")
            },
            artifacts={"out": template.artifacts[TrainKeys.MODEL]},
        )
        references[stage_id], specs[stage_id], results[stage_id] = (
            stage_ref,
            spec,
            result,
        )
        previous, output_name = stage_id, "out"
    consumer = BuildApplication.model_construct(
        inputs={"source": FutureInputRef(producer_stage_id=previous, name="out")}
    )
    visited = 0
    node_type = verification.DownloadSourceNode

    def bounded_node(**fields: object) -> DownloadSourceNode:
        nonlocal visited
        visited += 1
        if visited > 9 * depth:
            pytest.fail("Shared ancestry was traversed repeatedly")
        return node_type.model_validate(fields)

    monkeypatch.setattr(verification, "DownloadSourceNode", bounded_node)
    receipt = verification.verify_download_source_closure(
        "consumer",
        consumer,
        run=verified.plan.run,
        attempt_id=1,
        resolved_inputs={
            "source": ResolvedProducerInputRef(
                producer=references[previous], name=output_name
            )
        },
        stage_specs=specs,
        completed_stages=references,
        completed_results=results,
        policy=POLICY,
        fetcher=lambda _location: pytest.fail("closure fetched a payload"),
    )
    assert len(receipt.roots["source"]) == 1
    assert receipt.roots["source"][0].stage_id == "download"
    assert sum(edge.relation == "produced_from" for edge in receipt.edges) == 2 * depth
    assert sum(edge.relation == "future" for edge in receipt.edges) == 2 * depth + 1


def test_download_source_closure_rejects_cross_run_stored_cycle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject a selected cross-run receipt cycle without fetching payloads."""
    store = DocumentStore()
    _, records = publish_producer_run(store)
    verified = verify_run_result(records["run"], policy=POLICY, fetcher=store.fetch)
    template_run = verified.plan.run
    template_train = verified.resolved_stages["train"]
    assert isinstance(template_train, ComputationResult)
    assert template_train.kind == "train"
    template_stage = next(
        stage
        for stage in verified.attempts[0].resolved_stages
        if stage.stage_id == "train"
    )

    run_ids = {
        "a": "01ARZ3NDEKTSV4RRFFQ69G5FAD",
        "b": "01ARZ3NDEKTSV4RRFFQ69G5FAE",
    }
    run_refs = {
        suffix: RunResultRef(
            sha256=("a" if suffix == "a" else "b") * 64,
            bytes=1,
            stored_at=hf_file(
                PRODUCER_RESULT_COMMIT,
                (f"experiments/cycle_{suffix}/runs/baseline/{run_id}/resolved.yaml"),
            ),
        )
        for suffix, run_id in run_ids.items()
    }
    pointers = {
        suffix: resolved_pointer(
            store,
            MAIN_SOURCE_COMMIT,
            f".viper/pointers/{run_refs[suffix].sha256}/build/out.pointer.yaml",
            ArtifactPointer(
                run=run_refs[suffix],
                artifact=StageArtifactRef(stage_id="build", artifact_name="out"),
            ),
        )
        for suffix in ("a", "b")
    }

    runs: dict[str, RunPlan] = {}
    results: dict[str, RunResult] = {}
    attempts: dict[str, RunAttempt] = {}
    stage_specs: dict[str, BuildApplication] = {}
    stage_results: dict[str, ComputationResult] = {}
    # Synthetic references permit a cycle without finding a digest fixed point.
    stage_refs = {
        suffix: StageResultRef(
            stage_id="build",
            snapshot=template_stage.snapshot.model_copy(
                update={"commit": ("c" if suffix == "a" else "d") * 40}
            ),
            resolved_spec=SnapshotFileRef(
                path=f"experiments/cycle_{suffix}/runs/baseline/{run_ids[suffix]}/stages/build/resolved.yaml",
                sha256=("e" if suffix == "a" else "f") * 64,
                bytes=1,
            ),
        )
        for suffix in ("a", "b")
    }
    stage_raw: dict[str, bytes] = {}
    resolved_raw: dict[str, bytes] = {}
    for suffix, next_suffix in (("a", "b"), ("b", "a")):
        run_root_path = f"experiments/cycle_{suffix}/runs/baseline/{run_ids[suffix]}"
        output = (
            verified.plan.stages["train"]
            .outputs[TrainKeys.MODEL]
            .model_copy(
                update={
                    "path": f"{run_root_path}/artifacts/build/out/model.pt",
                    "relative_path": "model.pt",
                }
            )
        )
        template_artifact = template_train.artifacts[TrainKeys.MODEL]
        assert isinstance(template_artifact, ResolvedSingleFileArtifact)
        artifact = template_artifact.model_copy(
            update={
                "relative_path": "model.pt",
                "file": template_artifact.file.model_copy(update={"path": output.path}),
            }
        )
        stage_spec = BuildApplication(
            implementation=cast(
                TrainApplication, verified.plan.stages["train"]
            ).implementation,
            config_type=config_type_ref("build"),
            inputs={
                "source": StoredInputRef(
                    pointer=pointers[next_suffix],
                    path=f"inputs/cycle_{suffix}.bin",
                    data_role=DataRole.TRAIN,
                )
            },
            config=config.BuildConfig(),
            outputs={"out": output},  # pyright: ignore[reportArgumentType]
        )
        stage_spec_raw = yaml_bytes(stage_spec)
        planned_stage = RunStageRef(
            stage_id="build",
            spec=f"{run_root_path}/stages/build/spec.yaml",
            sha256=sha256(stage_spec_raw),
            bytes=len(stage_spec_raw),
        )
        selected_run = template_run.model_copy(
            update={
                "run_id": run_ids[suffix],
                "experiment_id": f"cycle_{suffix}",
                "stages": (planned_stage,),
                "estimator": StageArtifactRef(stage_id="build", artifact_name="out"),
            }
        )
        stage_result = ComputationResult.model_construct(
            kind="build",
            application=planned_stage.resolve(
                hf_file(PRODUCER_RESULT_COMMIT, f"{run_root_path}/spec.yaml")
            ),
            completion=template_train.completion,
            inputs={
                "source": ResolvedProducerInputRef(
                    producer=stage_refs[next_suffix],
                    name="out",
                    pointer=pointers[next_suffix],
                )
            },
            artifacts={"out": artifact},
            completed_at=template_train.completed_at,
        )
        stage_result_raw = yaml_bytes(stage_result)
        stage_reference = stage_refs[suffix]
        attempt_reference = ResolvedAttemptRef(
            sha256=("e" if suffix == "a" else "f") * 64,
            bytes=1,
            stored_at=hf_file(
                PRODUCER_RESULT_COMMIT,
                f"{run_root_path}/attempts/1/resolved.yaml",
            ),
        )
        run_spec_reference = RunPlanRef(
            sha256="1" * 64,
            bytes=1,
            stored_at=hf_file(
                PRODUCER_RESULT_COMMIT,
                f"{run_root_path}/spec.yaml",
            ),
        )
        runs[suffix] = selected_run
        stage_specs[suffix] = stage_spec
        stage_results[suffix] = stage_result
        stage_refs[suffix] = stage_reference
        stage_raw[suffix] = stage_spec_raw
        resolved_raw[suffix] = stage_result_raw
        attempts[suffix] = RunAttempt.model_construct(
            attempt_id=1,
            status="succeeded",
            resolved_stages=(stage_reference,),
        )
        results[suffix] = RunResult.model_construct(
            spec=run_spec_reference,
            status="succeeded",
            attempts=(attempt_reference,),
            successful_attempt_id=1,
            completed_at=records["run"].completed_at,
        )

    original_read = verification_storage.read_resolved_file

    def read_selected(reference, *, fetcher=None):
        if isinstance(reference, RunResultRef):
            suffix = "a" if reference == run_refs["a"] else "b"
            return yaml_bytes(results[suffix])
        if isinstance(reference, ResolvedArtifactPointerRef):
            return original_read(reference, fetcher=fetcher)
        path = str(reference.stored_at.path)
        suffix = "a" if "/cycle_a/" in path else "b"
        if path.endswith("/stages/build/spec.yaml"):
            return stage_raw[suffix]
        raise AssertionError(f"unexpected receipt read: {path}")

    monkeypatch.setattr(verification_storage, "read_resolved_file", read_selected)
    monkeypatch.setattr(
        verification,
        "verify_run_spec",
        lambda result, **_kwargs: (
            runs["a"] if "/cycle_a/" in str(result.spec.stored_at.path) else runs["b"]
        ),
    )
    monkeypatch.setattr(
        verification,
        "read_attempt_reference",
        lambda reference, _run, **_kwargs: (
            attempts["a"]
            if "/cycle_a/" in str(reference.stored_at.path)
            else attempts["b"]
        ),
    )
    monkeypatch.setattr(
        verification_storage,
        "read_snapshot_file",
        lambda snapshot, _file, **_kwargs: (
            resolved_raw["a"]
            if snapshot == stage_refs["a"].snapshot
            else resolved_raw["b"]
        ),
    )
    consumer = BuildApplication.model_construct(
        inputs={
            "source": StoredInputRef(
                pointer=pointers["a"],
                path="inputs/cycle.bin",
                data_role=DataRole.TRAIN,
            )
        }
    )
    fetched_paths: list[str] = []

    def observe_fetch(location: StorageModel) -> bytes:
        fetched_paths.append(str(location.path))
        return store.fetch(location)

    with pytest.raises(VerificationError, match="contains a cycle"):
        verification.verify_download_source_closure(
            "consumer",
            consumer,
            run=template_run,
            attempt_id=1,
            resolved_inputs={
                "source": ResolvedProducerInputRef(
                    producer=stage_refs["a"], name="out", pointer=pointers["a"]
                )
            },
            stage_specs={},
            completed_stages={},
            completed_results={},
            policy=POLICY,
            fetcher=observe_fetch,
        )

    assert not any("/artifacts/" in path for path in fetched_paths)


def test_external_input_identity_survives_execution() -> None:
    """Accept captured bytes when plan, receipt path, and snapshot agree."""
    run_id = "01ARZ3NDEKTSV4RRFFQ69G5FAB"
    attempt_id = 1
    stage_id = "train"
    source = LocalSource(path="inputs/raw/original.bin")
    declared = ExternalInputRef(source=source, data_role=DataRole.TRAIN)
    captured_path = captured_input_snapshot_path(
        stage_id=stage_id,
        input_name="dataset",
        source_path=source.path,
    )
    raw = b"dataset"
    captured = SnapshotFileRef(
        path=captured_path,
        sha256=sha256(raw),
        bytes=len(raw),
    )
    resolved = ComputationResult.model_construct(
        kind="train",
        inputs={
            "dataset": ResolvedExternalInputRef(
                source=source,
                file=captured,
                data_role=DataRole.TRAIN,
            )
        },
    )
    store = DocumentStore()
    snapshot_commit = "7" * 40
    store.put(hf_file(snapshot_commit, captured_path), raw)

    verified = verify_external_inputs(
        RunAttempt.model_construct(attempt_id=attempt_id),
        RunPlan.model_construct(run_id=run_id),
        stage_id,
        resolved,
        TrainApplication.model_construct(inputs={"dataset": declared}),
        snapshot(snapshot_commit),
        fetcher=store.fetch,
    )
    assert verified["dataset"].path == captured_input_path(
        run_id=run_id,
        attempt_id=attempt_id,
        stage_id=stage_id,
        input_name="dataset",
        source_path=source.path,
    )
    resolved_input = resolved.inputs["dataset"]
    assert isinstance(resolved_input, ResolvedExternalInputRef)
    assert resolved_input.source == source
    assert verified["dataset"].files[0].content == raw
    assert store.fetch(hf_file(snapshot_commit, captured_path)) == raw


def test_external_input_identity_rejects_tampering() -> None:
    """Reject snapshot bytes that differ from the captured input identity."""
    run_id = "01ARZ3NDEKTSV4RRFFQ69G5FAB"
    attempt_id = 1
    stage_id = "train"
    source = LocalSource(path="inputs/raw/dataset.bin")
    declared = ExternalInputRef(source=source, data_role=DataRole.TRAIN)
    captured_path = captured_input_snapshot_path(
        stage_id=stage_id,
        input_name="dataset",
        source_path=source.path,
    )
    captured = SnapshotFileRef(
        path=captured_path,
        sha256=sha256(b"dataset"),
        bytes=len(b"dataset"),
    )
    resolved = ComputationResult.model_construct(
        kind="train",
        inputs={
            "dataset": ResolvedExternalInputRef(
                source=source,
                file=captured,
                data_role=DataRole.TRAIN,
            )
        },
    )
    store = DocumentStore()
    snapshot_commit = "7" * 40
    store.put(hf_file(snapshot_commit, captured_path), b"tampered")

    with pytest.raises(VerificationError, match="input.local.identity"):
        verify_external_inputs(
            RunAttempt.model_construct(attempt_id=attempt_id),
            RunPlan.model_construct(run_id=run_id),
            stage_id,
            resolved,
            TrainApplication.model_construct(inputs={"dataset": declared}),
            snapshot(snapshot_commit),
            fetcher=store.fetch,
        )


def test_worker_startup_derives_attempt_owned_external_input_path(
    tmp_path: Path,
) -> None:
    """Derive the worker binding path from plan-owned local input identity."""
    run_id = "01ARZ3NDEKTSV4RRFFQ69G5FAB"
    run_root = f"experiments/external_input/runs/baseline/{run_id}"
    stage = TrainApplication(
        metric_ids=("training_loss",),
        objective=MetricObjectiveSpec(
            metric_id="training_loss",
            direction="min",
        ),
        implementation=stage_implementation_ref(
            "training/fit.py",
            TRAIN_SOURCE,
            symbol="fit",
        ),
        config_type=config_type_ref("train"),
        inputs={
            "dataset": ExternalInputRef(
                source=LocalSource(path="inputs/raw/dataset.bin"),
                data_role=DataRole.TRAIN,
            )
        },
        config=config.TrainConfig.model_validate(
            {"epochs": 1, "batch_size": 2, "learning_rate": 0.01}
        ),
        outputs={  # pyright: ignore[reportArgumentType]
            TrainKeys.MODEL: OutputSpec(
                path=f"{run_root}/artifacts/train/model/parameters.bin",
                relative_path="parameters.bin",
                loader=loader_ref("bytes_file"),
                data_role=DataRole.TRAIN,
            ),
            TrainKeys.RESUME_STATE: OutputSpec(
                path=f"{run_root}/artifacts/train/resume_state/resume_state.bin",
                relative_path="resume_state.bin",
                loader=loader_ref("resume_state"),
                data_role=DataRole.TRAIN,
            ),
        },
    )
    run = make_run(
        experiment_id="external_input",
        run_id=run_id,
        source_commit=MAIN_SOURCE_COMMIT,
        plan_commit=MAIN_PLAN_COMMIT,
        stage_specs=[("train", stage)],
        estimator_stage_id="train",
    )
    stage_path = tmp_path / run.stages[0].spec
    stage_path.parent.mkdir(parents=True)
    stage_path.write_bytes(yaml_bytes(stage))

    planned, binding = _planned_stage_context(
        tmp_path,
        run,
        "train",
        attempt_id=3,
    )

    assert planned == stage
    assert binding.inputs == {
        "dataset": captured_input_path(
            run_id=run_id,
            attempt_id=3,
            stage_id="train",
            input_name="dataset",
            source_path="inputs/raw/dataset.bin",
        )
    }

    stored_stage = stage.model_copy(
        update={
            "inputs": {
                "reference_predictions": StoredInputRef(
                    pointer=ArtifactPointerRef(
                        repository=SOURCE_REPOSITORY,
                        commit=MAIN_SOURCE_COMMIT,
                        path=(
                            ".viper/pointers/"
                            f"{'a' * 64}/predict/raw_gene_predictions.pointer.yaml"
                        ),
                    ),
                    path="inputs/parity/historical_predictions.npz",
                    data_role=DataRole.TRAIN,
                )
            }
        }
    )
    stored_run = make_run(
        experiment_id="stored_input",
        run_id=run_id,
        source_commit=MAIN_SOURCE_COMMIT,
        plan_commit=MAIN_PLAN_COMMIT,
        stage_specs=[("train", stored_stage)],
        estimator_stage_id="train",
    )
    stored_stage_path = tmp_path / stored_run.stages[0].spec
    stored_stage_path.parent.mkdir(parents=True)
    stored_stage_path.write_bytes(yaml_bytes(stored_stage))

    planned, binding = _planned_stage_context(
        tmp_path,
        stored_run,
        "train",
        attempt_id=3,
    )

    assert planned == stored_stage
    assert binding.inputs == {
        "reference_predictions": stored_input_path(
            run_id=run_id,
            attempt_id=3,
            stage_id="train",
            input_name="reference_predictions",
            declared_path="inputs/parity/historical_predictions.npz",
        )
    }


class CompleteProvenanceAcceptanceTests(unittest.TestCase):
    """Verify complete run and benchmark chains through the public verifier."""

    def test_complete_dummy_run_passes_full_verification(self) -> None:
        """Verify that complete dummy run passes full verification."""
        resolved_run, store, _ = build_complete_fixture()

        verified = verify_run_result(
            resolved_run,
            policy=POLICY,
            fetcher=store.fetch,
        )

        self.assertEqual(set(verified.resolved_stages), {"build", "train", "evaluate"})
        self.assertEqual(len(verified.measurements), 1)
        self.assertEqual(verified.measurements[0].value, 0.91)

    def test_stored_inputs_verify_one_shared_producer_run_once(self) -> None:
        """Reuse one verified producer run across pointers in the same stage."""
        resolved_run, store, _ = build_complete_fixture()
        verified = verify_run_result(
            resolved_run,
            policy=POLICY,
            fetcher=store.fetch,
        )
        resolved_build = verified.resolved_stages["build"]
        self.assertIsInstance(resolved_build, ComputationResult)
        assert isinstance(resolved_build, ComputationResult)
        assert resolved_build.kind == "build"
        build_spec = cast(BuildApplication, verified.plan.stages["build"])
        dataset_spec = build_spec.inputs["dataset"]
        dataset_input = resolved_build.inputs["dataset"]
        repeated_spec = build_spec.model_copy(
            update={"inputs": {**build_spec.inputs, "repeat": dataset_spec}}
        )
        repeated_build = resolved_build.model_copy(
            update={
                "inputs": {**resolved_build.inputs, "repeat": dataset_input},
            }
        )

        with mock.patch.object(
            verification,
            "_verify_pointer_producer_structure",
            wraps=verification._verify_pointer_producer_structure,
        ) as observed:
            verification.verify_stored_inputs(
                {"build": repeated_build},
                {"build": repeated_spec},
                policy=POLICY,
                fetcher=store.fetch,
            )

        self.assertEqual(observed.call_count, 1)

    def test_bundle_rejects_an_unrecorded_published_member(self) -> None:
        """Reject a snapshot file omitted from the resolved bundle member list."""
        resolved_run, store, _ = build_complete_fixture()
        build_stage = fetch_attempt(store, resolved_run.attempts[0]).resolved_stages[0]
        extra_path = (
            "experiments/model_eval/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAB/"
            "artifacts/build/prior/toy/unrecorded.bin"
        )
        store.put(
            hf_file(snapshot_revision(build_stage.snapshot), extra_path), b"extra"
        )

        with self.assertRaisesRegex(VerificationError, "artifact.bundle"):
            verify_run_result(resolved_run, policy=POLICY, fetcher=store.fetch)

    def test_bundle_rejects_a_missing_recorded_member(self) -> None:
        """Reject a resolved bundle member absent from its immutable snapshot."""
        resolved_run, store, _ = build_complete_fixture()
        build_stage = fetch_attempt(store, resolved_run.attempts[0]).resolved_stages[0]
        missing_path = (
            "experiments/model_eval/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAB/"
            "artifacts/build/prior/toy/metadata.json"
        )
        del store.documents[
            DocumentStore.key(
                hf_file(snapshot_revision(build_stage.snapshot), missing_path)
            )
        ]

        with self.assertRaisesRegex(
            VerificationError,
            "artifact.bundle: published members differ",
        ):
            verify_run_result(resolved_run, policy=POLICY, fetcher=store.fetch)

    def test_stored_input_role_must_match_the_selected_artifact(self) -> None:
        """Reject a stored input whose declared role differs from its source."""
        resolved_run, store, _ = build_complete_fixture(
            producer_evaluation_role=DataRole.VALIDATION
        )

        with self.assertRaisesRegex(VerificationError, "does not match stored input"):
            verify_run_result(
                resolved_run,
                policy=POLICY,
                fetcher=store.fetch,
            )

    def test_complete_verifier_rejects_tampered_referenced_file(self) -> None:
        """Verify that complete verifier rejects tampered referenced file."""
        resolved_run, store, tamper_location = build_complete_fixture()
        store.put(tamper_location, b"Adjacency")

        with self.assertRaisesRegex(VerificationError, "SHA-256 mismatch"):
            verify_run_result(resolved_run, policy=POLICY, fetcher=store.fetch)

    def test_measurement_cannot_follow_its_attempt(self) -> None:
        """Reject a recomputed measurement written after attempt completion."""
        resolved_run, store, _ = build_complete_fixture()
        attempt = fetch_attempt(store, resolved_run.attempts[0])
        measurement_raw = (
            b'{"run_id":"01ARZ3NDEKTSV4RRFFQ69G5FAB",'
            b'"attempt_id":1,"stage_id":"evaluate",'
            b'"metric_id":"pearson_correlation","value":0.91,'
            b'"measured_at":"2026-08-20T21:46:00Z"}\n'
        )
        reference = attempt.measurement_files[0].model_copy(
            update={
                "sha256": sha256(measurement_raw),
                "bytes": len(measurement_raw),
            }
        )
        store.put(reference.stored_at, measurement_raw)
        invalid_attempt = attempt.model_copy(update={"measurement_files": (reference,)})
        invalid_run = replace_run_attempts(store, resolved_run, (invalid_attempt,))

        with self.assertRaisesRegex(VerificationError, "containing attempt"):
            verify_run_result(invalid_run, policy=POLICY, fetcher=store.fetch)

    def test_run_rejects_stage_snapshot_reused_by_a_retry(self) -> None:
        """Verify that run rejects stage snapshot reused by a retry."""
        resolved_run, store, _ = build_complete_fixture()
        successful_attempt = fetch_attempt(store, resolved_run.attempts[0]).model_copy(
            update={"attempt_id": 2}
        )
        failed_attempt = RunAttempt(
            attempt_id=1,
            purpose="run",
            status="failed",
            started_at=datetime(2026, 8, 20, 19, tzinfo=UTC),
            completed_at=datetime(2026, 8, 20, 20, tzinfo=UTC),
            resolved_stages=(successful_attempt.resolved_stages[0],),
            invocations=(successful_attempt.invocations[0],),
            journal=successful_attempt.journal,
            measurement_files=(),
            log_files=(),
            failure=AttemptFailure(
                code="execution_failed",
                stage_id="train",
                message="retry required",
                occurred_at=datetime(2026, 8, 20, 19, 30, tzinfo=UTC),
            ),
        )
        retried_run = replace_run_attempts(
            store,
            resolved_run.model_copy(update={"successful_attempt_id": 2}),
            (failed_attempt, successful_attempt),
        )

        with self.assertRaisesRegex(VerificationError, "stage-result snapshots"):
            verify_run_result(retried_run, policy=POLICY, fetcher=store.fetch)

    def test_run_rejects_attempt_file_snapshot_reused_by_a_retry(self) -> None:
        """Verify that run rejects attempt file snapshot reused by a retry."""
        resolved_run, store, _ = build_complete_fixture()
        successful_attempt = fetch_attempt(store, resolved_run.attempts[0]).model_copy(
            update={"attempt_id": 2}
        )
        failed_attempt = RunAttempt(
            attempt_id=1,
            purpose="run",
            status="failed",
            started_at=datetime(2026, 8, 20, 19, tzinfo=UTC),
            completed_at=datetime(2026, 8, 20, 20, tzinfo=UTC),
            resolved_stages=(),
            invocations=(),
            journal=successful_attempt.journal,
            measurement_files=successful_attempt.measurement_files,
            log_files=(),
            failure=AttemptFailure(
                code="execution_failed",
                stage_id="train",
                message="retry required",
                occurred_at=datetime(2026, 8, 20, 19, 30, tzinfo=UTC),
            ),
        )
        retried_run = replace_run_attempts(
            store,
            resolved_run.model_copy(update={"successful_attempt_id": 2}),
            (failed_attempt, successful_attempt),
        )

        with self.assertRaisesRegex(
            VerificationError,
            "measurement and log snapshots",
        ):
            verify_run_result(retried_run, policy=POLICY, fetcher=store.fetch)

    def test_run_separates_stage_results_from_attempt_files(self) -> None:
        """Verify that run separates stage results from attempt files."""
        resolved_run, store, _ = build_complete_fixture()
        attempt = fetch_attempt(store, resolved_run.attempts[0])
        measurement = attempt.measurement_files[0]
        reused_snapshot_measurement = measurement.model_copy(
            update={
                "stored_at": measurement.stored_at.model_copy(
                    update={
                        "commit": snapshot_revision(attempt.resolved_stages[0].snapshot)
                    }
                )
            }
        )
        invalid_attempt = attempt.model_copy(
            update={"measurement_files": (reused_snapshot_measurement,)}
        )
        invalid_run = replace_run_attempts(store, resolved_run, (invalid_attempt,))

        with self.assertRaisesRegex(
            VerificationError,
            "stage-result and attempt-file snapshots",
        ):
            verify_run_result(invalid_run, policy=POLICY, fetcher=store.fetch)

    def test_strict_benchmark_passes_two_execution_verification(self) -> None:
        """Verify that strict benchmark passes two execution verification."""
        result, _, store = build_benchmark_fixture()

        verified = verify_benchmark_result(
            result,
            policy=POLICY,
            fetcher=store.fetch,
        )

        self.assertEqual(verified.result.status, "passed")
        self.assertEqual(verified.confirmation_measurements[0].value, 0.91)

    def test_strict_benchmark_records_a_threshold_failure(self) -> None:
        """Accept a failed result when both recomputed values miss the threshold."""
        result, _, store = build_benchmark_fixture(threshold=0.95)

        verified = verify_benchmark_result(
            result,
            policy=POLICY,
            fetcher=store.fetch,
        )

        self.assertEqual(verified.result.status, "failed")
        criterion = verified.result.metrics[0].criterion
        self.assertIsNotNone(criterion)
        assert criterion is not None
        self.assertFalse(criterion.passed)

    def test_strict_benchmark_rejects_an_artifact_receipt_mismatch(self) -> None:
        """Reject a comparison receipt whose digest differs from the artifact."""
        result, _, store = build_benchmark_fixture()
        changed_receipt = result.artifacts[0].model_copy(
            update={
                "confirmation_digest": "0" * 64,
                "passed": False,
            }
        )
        changed_result = result.model_copy(
            update={
                "artifacts": (changed_receipt, result.artifacts[1]),
                "status": "failed",
            }
        )

        with self.assertRaisesRegex(VerificationError, "artifact comparison receipt"):
            verify_benchmark_result(
                changed_result,
                policy=POLICY,
                fetcher=store.fetch,
            )

    def test_strict_benchmark_rejects_a_prediction_receipt_mismatch(self) -> None:
        """Reject a changed prediction digest in the comparison receipt."""
        result, _, store = build_benchmark_fixture()
        changed_receipt = result.artifacts[1].model_copy(
            update={
                "confirmation_digest": "0" * 64,
                "passed": False,
            }
        )
        changed_result = result.model_copy(
            update={
                "artifacts": (result.artifacts[0], changed_receipt),
                "status": "failed",
            }
        )

        with self.assertRaisesRegex(VerificationError, "artifact comparison receipt"):
            verify_benchmark_result(
                changed_result,
                policy=POLICY,
                fetcher=store.fetch,
            )

    def test_strict_benchmark_rejects_a_plan_mismatch(self) -> None:
        """Reject a benchmark specification selected from another plan revision."""
        result, _, store = build_benchmark_fixture()
        changed_location = result.benchmark.stored_at.model_copy(
            update={"commit": "9" * 40}
        )
        store.put(changed_location, store.fetch(result.benchmark.stored_at))
        changed_result = result.model_copy(
            update={
                "benchmark": result.benchmark.model_copy(
                    update={"stored_at": changed_location}
                )
            }
        )

        with self.assertRaisesRegex(VerificationError, "immutable run plan"):
            verify_benchmark_result(
                changed_result,
                policy=POLICY,
                fetcher=store.fetch,
            )

    def test_strict_benchmark_rejects_a_metric_receipt_mismatch(self) -> None:
        """Reject a criterion receipt that references the wrong execution."""
        result, _, store = build_benchmark_fixture()
        changed_metric = result.metrics[0].model_copy(
            update={
                "candidate_verification": result.metrics[0].confirmation_verification
            }
        )
        changed_result = result.model_copy(update={"metrics": (changed_metric,)})

        with self.assertRaisesRegex(VerificationError, "metric result differs"):
            verify_benchmark_result(
                changed_result,
                policy=POLICY,
                fetcher=store.fetch,
            )

    def test_strict_benchmark_rejects_reused_stage_snapshots(self) -> None:
        """Verify that strict benchmark rejects reused stage snapshots."""
        result, resolved_run, store = build_benchmark_fixture()
        confirmation = fetch_attempt(store, result.confirmation)
        selected_attempt = fetch_attempt(store, resolved_run.attempts[-1])
        reused_confirmation = confirmation.model_copy(
            update={"resolved_stages": selected_attempt.resolved_stages}
        )
        reused_result = replace_confirmation(store, result, reused_confirmation)

        with self.assertRaisesRegex(VerificationError, "new stage-result snapshots"):
            verify_benchmark_result(
                reused_result,
                policy=POLICY,
                fetcher=store.fetch,
            )

    def test_strict_benchmark_rejects_reused_confirmation_computation(self) -> None:
        """A distinct snapshot cannot turn a reused computation into execution."""
        result, _, store = build_benchmark_fixture()
        confirmation = fetch_attempt(store, result.confirmation)
        build = confirmation.resolved_stages[0]
        location = hf_file(
            snapshot_revision(build.snapshot), str(build.resolved_spec.path)
        )
        resolved_build = ComputationResult.model_validate(
            yaml.safe_load(store.fetch(location))
        )
        assert isinstance(resolved_build.completion, ExecutedStageCompletion)
        replacement = resolved_build.model_copy(
            update={
                "completion": ReusedStageCompletion(
                    receipt=ResolvedStageReuseRef(
                        sha256="a" * 64,
                        bytes=1,
                        stored_at=hf_file("a" * 40, "reuse.yaml"),
                    ),
                    lockfile=resolved_build.completion.env.lockfile,
                )
            }
        )
        changed = publish_resolved_stage(
            store,
            run_root_path=str(result.run.stored_at.path).removesuffix("/resolved.yaml"),
            stage_id="build",
            snapshot_commit=snapshot_revision(build.snapshot),
            resolved_spec=replacement,
        )
        confirmation = confirmation.model_copy(
            update={
                "resolved_stages": (changed, *confirmation.resolved_stages[1:]),
                "invocations": confirmation.invocations[1:],
            }
        )
        with self.assertRaisesRegex(
            VerificationError, "execute every computation independently"
        ):
            verify_benchmark_result(
                replace_confirmation(store, result, confirmation),
                policy=POLICY,
                fetcher=store.fetch,
            )

    def test_strict_benchmark_rejects_corrupt_confirmation_journal(self) -> None:
        """An independently executed confirmation still needs terminal evidence."""
        result, _, store = build_benchmark_fixture()
        confirmation = fetch_attempt(store, result.confirmation)
        store.put(confirmation.journal.stored_at, b"corrupted")
        with self.assertRaisesRegex(VerificationError, "attempt journal is invalid"):
            verify_benchmark_result(result, policy=POLICY, fetcher=store.fetch)

    def test_benchmarked_estimator_accepts_exact_terminal_copy(self) -> None:
        """The certificate follows the immutable run, not its storage address."""
        result, _, store = build_benchmark_fixture()
        copied_location = hf_file("2" * 40, str(result.run.stored_at.path))
        store.put(copied_location, store.fetch(result.run.stored_at))
        copied_run = result.run.model_copy(update={"stored_at": copied_location})
        raw = yaml_bytes(result)
        benchmark_location = hf_file(
            "3" * 40,
            str(result.run.stored_at.path).replace(
                "/resolved.yaml", "/benchmark.result.yaml"
            ),
        )
        store.put(benchmark_location, raw)
        pointer = ArtifactPointer(
            run=copied_run,
            artifact=StageArtifactRef(stage_id="train", artifact_name=TrainKeys.MODEL),
            benchmark_result=ResolvedBenchmarkResultRef(
                sha256=sha256(raw),
                bytes=len(raw),
                stored_at=benchmark_location,
            ),
        )
        verify_promoted_artifact(pointer, policy=POLICY, fetcher=store.fetch)
        store.put(copied_location, b"not the certified record")
        with self.assertRaises(VerificationError):
            verify_promoted_artifact(pointer, policy=POLICY, fetcher=store.fetch)

    def test_strict_benchmark_rejects_reused_attempt_file_snapshot(self) -> None:
        """Verify that strict benchmark rejects reused attempt file snapshot."""
        result, resolved_run, store = build_benchmark_fixture()
        confirmation = fetch_attempt(store, result.confirmation)
        selected_attempt = fetch_attempt(store, resolved_run.attempts[-1])
        reused_confirmation = confirmation.model_copy(
            update={"measurement_files": selected_attempt.measurement_files}
        )

        with self.assertRaisesRegex(
            VerificationError,
            "new measurement and log snapshot",
        ):
            verify_benchmark_result(
                replace_confirmation(store, result, reused_confirmation),
                policy=POLICY,
                fetcher=store.fetch,
            )

    def test_confirmation_separates_stage_results_from_attempt_files(self) -> None:
        """Verify that confirmation separates stage results from attempt files."""
        result, _, store = build_benchmark_fixture()
        confirmation = fetch_attempt(store, result.confirmation)
        measurement = confirmation.measurement_files[0]
        reused_snapshot_measurement = measurement.model_copy(
            update={
                "stored_at": measurement.stored_at.model_copy(
                    update={
                        "commit": snapshot_revision(
                            confirmation.resolved_stages[0].snapshot
                        )
                    }
                )
            }
        )
        invalid_confirmation = confirmation.model_copy(
            update={"measurement_files": (reused_snapshot_measurement,)}
        )

        with self.assertRaisesRegex(
            VerificationError,
            "stage-result and attempt-file snapshots",
        ):
            verify_benchmark_result(
                replace_confirmation(store, result, invalid_confirmation),
                policy=POLICY,
                fetcher=store.fetch,
            )

    def test_strict_benchmark_verifies_confirmation_input_lineage(self) -> None:
        """Verify that strict benchmark verifies confirmation input lineage."""
        result, resolved_run, store = build_benchmark_fixture()
        confirmation = fetch_attempt(store, result.confirmation)
        confirmation_build, confirmation_train, confirmation_evaluate = (
            confirmation.resolved_stages
        )
        original_build = fetch_attempt(
            store,
            resolved_run.attempts[-1],
        ).resolved_stages[0]

        resolved_train = ComputationResult.model_validate(
            yaml.safe_load(
                store.fetch(
                    hf_file(
                        snapshot_revision(confirmation_train.snapshot),
                        str(confirmation_train.resolved_spec.path),
                    )
                )
            )
        ).model_copy(
            update={
                "inputs": {
                    "prior": ResolvedProducerInputRef(
                        producer=original_build, name="prior"
                    )
                }
            }
        )
        tampered_train = publish_resolved_stage(
            store,
            run_root_path=str(result.run.stored_at.path).removesuffix("/resolved.yaml"),
            stage_id="train",
            snapshot_commit=snapshot_revision(confirmation_train.snapshot),
            resolved_spec=resolved_train,
        )

        resolved_evaluate = ComputationResult.model_validate(
            yaml.safe_load(
                store.fetch(
                    hf_file(
                        snapshot_revision(confirmation_evaluate.snapshot),
                        str(confirmation_evaluate.resolved_spec.path),
                    )
                )
            )
        )
        assert resolved_evaluate.kind == "eval"
        resolved_evaluate = resolved_evaluate.model_copy(
            update={
                "inputs": {
                    **resolved_evaluate.inputs,
                    "model": ResolvedProducerInputRef(
                        producer=tampered_train, name=TrainKeys.MODEL
                    ),
                }
            }
        )
        updated_evaluate = publish_resolved_stage(
            store,
            run_root_path=str(result.run.stored_at.path).removesuffix("/resolved.yaml"),
            stage_id="evaluate",
            snapshot_commit=snapshot_revision(confirmation_evaluate.snapshot),
            resolved_spec=resolved_evaluate,
        )
        confirmation = confirmation.model_copy(
            update={
                "resolved_stages": (
                    confirmation_build,
                    tampered_train,
                    updated_evaluate,
                )
            }
        )

        with self.assertRaisesRegex(
            VerificationError,
            "does not identify the completed producer stage",
        ):
            verify_benchmark_result(
                replace_confirmation(store, result, confirmation),
                policy=POLICY,
                fetcher=store.fetch,
            )

    def test_strict_benchmark_verifies_confirmation_stored_inputs(self) -> None:
        """Verify that strict benchmark verifies confirmation stored inputs."""
        result, _, store = build_benchmark_fixture()
        confirmation = fetch_attempt(store, result.confirmation)
        confirmation_build, confirmation_train, confirmation_evaluate = (
            confirmation.resolved_stages
        )
        resolved_evaluate = ComputationResult.model_validate(
            yaml.safe_load(
                store.fetch(
                    hf_file(
                        snapshot_revision(confirmation_evaluate.snapshot),
                        str(confirmation_evaluate.resolved_spec.path),
                    )
                )
            )
        )
        assert resolved_evaluate.kind == "eval"
        evaluation_dataset = resolved_evaluate.inputs["test"]
        self.assertEqual(evaluation_dataset.kind, "producer")
        assert isinstance(evaluation_dataset, ResolvedProducerInputRef)
        assert evaluation_dataset.pointer is not None
        tampered_dataset = evaluation_dataset.model_copy(
            update={
                "pointer": evaluation_dataset.pointer.model_copy(
                    update={"sha256": "0" * 64}
                )
            }
        )
        tampered_evaluate_spec = resolved_evaluate.model_copy(
            update={
                "inputs": {
                    **resolved_evaluate.inputs,
                    "test": tampered_dataset,
                }
            }
        )
        tampered_evaluate = publish_resolved_stage(
            store,
            run_root_path=str(result.run.stored_at.path).removesuffix("/resolved.yaml"),
            stage_id="evaluate",
            snapshot_commit=snapshot_revision(confirmation_evaluate.snapshot),
            resolved_spec=tampered_evaluate_spec,
        )
        confirmation = confirmation.model_copy(
            update={
                "resolved_stages": (
                    confirmation_build,
                    confirmation_train,
                    tampered_evaluate,
                )
            }
        )

        with self.assertRaisesRegex(VerificationError, "pointer identity differs"):
            verify_benchmark_result(
                replace_confirmation(store, result, confirmation),
                policy=POLICY,
                fetcher=store.fetch,
            )

    def test_promoted_artifact_verifies_producer_input_lineage(self) -> None:
        """Verify that promoted artifact verifies producer input lineage."""
        store = DocumentStore()
        run_reference, records = publish_producer_run(store)
        resolved_run = records["run"]
        attempt = fetch_attempt(store, resolved_run.attempts[0])
        download_stage, train_stage = attempt.resolved_stages
        resolved_train = ComputationResult.model_validate(
            yaml.safe_load(
                store.fetch(
                    hf_file(
                        snapshot_revision(train_stage.snapshot),
                        str(train_stage.resolved_spec.path),
                    )
                )
            )
        ).model_copy(
            update={
                "inputs": {
                    "training_dataset": ResolvedProducerInputRef(
                        producer=train_stage, name="dataset"
                    )
                }
            }
        )
        tampered_train = publish_resolved_stage(
            store,
            run_root_path=str(run_reference.stored_at.path).removesuffix(
                "/resolved.yaml"
            ),
            stage_id="train",
            snapshot_commit=snapshot_revision(train_stage.snapshot),
            resolved_spec=resolved_train,
        )
        tampered_attempt = attempt.model_copy(
            update={"resolved_stages": (download_stage, tampered_train)}
        )
        tampered_run = replace_run_attempts(
            store,
            resolved_run,
            (tampered_attempt,),
        )
        tampered_raw = yaml_bytes(tampered_run)
        store.put(run_reference.stored_at, tampered_raw)
        pointer = ArtifactPointer(
            run=run_reference.model_copy(
                update={"sha256": sha256(tampered_raw), "bytes": len(tampered_raw)}
            ),
            artifact=StageArtifactRef(stage_id="train", artifact_name=TrainKeys.MODEL),
        )

        with self.assertRaisesRegex(
            VerificationError,
            "does not identify the completed producer stage",
        ):
            verify_promoted_artifact(pointer, policy=POLICY, fetcher=store.fetch)

    def test_benchmarked_estimator_requires_benchmark_result(self) -> None:
        """Verify that benchmarked estimator requires benchmark result."""
        result, _, store = build_benchmark_fixture()
        pointer = ArtifactPointer(
            run=result.run,
            artifact=StageArtifactRef(stage_id="train", artifact_name=TrainKeys.MODEL),
        )

        with self.assertRaisesRegex(VerificationError, "requires a benchmark result"):
            verify_promoted_artifact(pointer, policy=POLICY, fetcher=store.fetch)

    def test_benchmark_result_follows_selected_run_completion(self) -> None:
        """Verify that benchmark result follows selected run completion."""
        result, resolved_run, store = build_benchmark_fixture()
        premature = result.model_copy(
            update={
                "completed_at": resolved_run.completed_at.replace(
                    minute=45,
                    second=30,
                )
            }
        )

        with self.assertRaisesRegex(VerificationError, "selected run completion"):
            verify_benchmark_result(
                premature,
                policy=POLICY,
                fetcher=store.fetch,
            )


if __name__ == "__main__":
    unittest.main()


def test_stage_reuse_rejects_each_severed_relationship() -> None:
    """Reject source, key, file, and metric evidence changed after reuse."""
    source_result, store, _ = build_complete_fixture()
    source = verify_run_result(source_result, policy=POLICY, fetcher=store.fetch)
    target_result = _policy_reused_evaluation(store, source_result, source)
    target = verify_run_result(target_result, policy=POLICY, fetcher=store.fetch)
    receipt = target.reuse["evaluate"]
    key = receipt.key
    source_reference = receipt.source_run
    measurement_reference = receipt.metrics[0].measurement
    source_inputs = tuple(
        verified_input_identity(name, value)
        for name, value in sorted(source.inputs["evaluate"].items())
    )
    target_inputs = tuple(
        verified_input_identity(name, value)
        for name, value in sorted(target.inputs["evaluate"].items())
    )
    arguments = {
        "source_reference": source_reference,
        "source": source,
        "source_inputs": source_inputs,
        "target_plan": target.plan,
        "target_stage": target.attempts[0].resolved_stages[-1],
        "target_result": target.resolved_stages["evaluate"],
        "target_inputs": target_inputs,
    }

    assert verify_stage_reuse(receipt, **arguments) == receipt

    severed_source = receipt.model_copy(
        update={"source_run": source_reference.model_copy(update={"sha256": "f" * 64})}
    )
    with pytest.raises(VerificationError, match="source run"):
        verify_stage_reuse(severed_source, **arguments)

    severed_key = receipt.model_copy(
        update={"key": key.model_copy(update={"seed": key.seed + 1})}
    )
    with pytest.raises(VerificationError, match="key differs"):
        verify_stage_reuse(severed_key, **arguments)

    severed_file = receipt.files[0].model_copy(
        update={
            "source": receipt.files[0].source.model_copy(
                update={"path": "experiments/other/artifacts/evals/other.json"}
            )
        }
    )
    with pytest.raises(VerificationError, match="file remapping"):
        verify_stage_reuse(
            receipt.model_copy(update={"files": (severed_file,)}),
            **arguments,
        )

    severed_measurement = measurement_reference.model_copy(update={"sha256": "9" * 64})
    severed_metric = receipt.metrics[0].model_copy(
        update={"measurement": severed_measurement}
    )
    with pytest.raises(VerificationError, match="measurement differs"):
        verify_stage_reuse(
            receipt.model_copy(update={"metrics": (severed_metric,)}),
            **arguments,
        )


@pytest.mark.parametrize("direction", ["candidate-stage", "candidate-attempt"])
def test_benchmark_rejects_cross_category_snapshot_reuse(direction: str) -> None:
    """Candidate stage/attempt snapshots cannot serve the opposite confirmation role."""
    result, resolved_run, store = build_benchmark_fixture()
    confirmation = fetch_attempt(store, result.confirmation)
    candidate = fetch_attempt(store, resolved_run.attempts[-1])
    if direction == "candidate-stage":
        measurement = confirmation.measurement_files[0]
        changed = measurement.model_copy(
            update={
                "stored_at": measurement.stored_at.model_copy(
                    update={
                        "commit": snapshot_revision(
                            candidate.resolved_stages[0].snapshot
                        ),
                    }
                ),
            }
        )
        confirmation = confirmation.model_copy(update={"measurement_files": (changed,)})
    else:
        stage = confirmation.resolved_stages[0]
        location = candidate.measurement_files[0].stored_at
        assert isinstance(location, HuggingFaceFileRef)
        changed_stage = stage.model_copy(
            update={
                "snapshot": stage.snapshot.model_copy(
                    update={"commit": location.commit}
                ),
            }
        )
        confirmation = confirmation.model_copy(
            update={
                "resolved_stages": (changed_stage, *confirmation.resolved_stages[1:]),
            }
        )
    with pytest.raises(VerificationError, match="cross-category snapshots"):
        verify_benchmark_result(
            replace_confirmation(store, result, confirmation),
            policy=POLICY,
            fetcher=store.fetch,
        )


def test_knowledge_records_preserve_immutable_evidence(tmp_path: Path) -> None:
    """Publish records and an immutable manifest chain before advancing the head."""
    (tmp_path / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    store = knowledge(root=tmp_path)
    created = datetime(2026, 1, 1, tzinfo=UTC)
    ontology = OntologySpec(
        ontology_id="viper-core",
        version="1",
        primitives=(
            PrimitiveSpec(
                primitive_id="gated-recurrence",
                dimension="model-family",
                label="Gated recurrence",
                definition="A recurrent state transition with learned gates.",
            ),
        ),
        created_at=created,
    )
    first = store.publish_ontology(ontology)
    run = RunResultRef(
        sha256="a" * 64,
        bytes=10,
        stored_at=LocalFileRef(
            workspace=Path("/workspace"),
            commit="b" * 64,
            path="runs/final.yaml",
        ),
    )
    assignment = DeclaredPrimitiveAssignment(
        target=RunKnowledgeTarget(run=run),
        primitive=PrimitiveRef(
            ontology_id=ontology.ontology_id,
            ontology_version=ontology.version,
            primitive_id=ontology.primitives[0].primitive_id,
        ),
        assigned_by="researcher",
        assigned_at=datetime(2026, 1, 2, tzinfo=UTC),
    )
    second = store.publish_assignment(assignment)

    local = ArtifactStore(tmp_path)
    first_record = KnowledgeRecordEnvelope.model_validate(
        parse_yaml_bytes(local.fetch(first.record.stored_at))
    )
    second_manifest = KnowledgeManifest.model_validate(
        parse_yaml_bytes(local.fetch(second.manifest.stored_at))
    )
    assert first_record.record_kind == "ontology"
    assert first_record.value == ontology
    assert second_manifest.record == second.record
    assert second_manifest.previous == first.manifest
    stored_head = ResolvedFileRef.model_validate_json(store.head.read_bytes())
    assert stored_head == second.manifest

    with pytest.raises(ValueError, match="kind differs"):
        KnowledgeRecordEnvelope(record_kind="impact", value=ontology)


def _policy_stage_reading_changed(store: DocumentStore, result: RunResult) -> RunResult:
    """Change the saved evaluation reading and rebuild its containing references."""
    attempt = fetch_attempt(store, result.attempts[-1])
    stage = attempt.resolved_stages[-1]
    assert stage.stage_id == "evaluate"
    location = hf_file(snapshot_revision(stage.snapshot), str(stage.resolved_spec.path))
    resolved = ComputationResult.model_validate(yaml.safe_load(store.fetch(location)))
    assert resolved.kind == "eval"
    assert isinstance(resolved.completion, ExecutedStageCompletion)
    startup = resolved.completion.startup
    deterministic = startup.observed_controls.deterministic_algorithms
    changed_controls = startup.observed_controls.model_copy(
        update={"deterministic_algorithms": not deterministic}
    )
    changed_startup = startup.model_copy(update={"observed_controls": changed_controls})
    completion = resolved.completion.model_copy(update={"startup": changed_startup})
    changed = resolved.model_copy(update={"completion": completion})
    assert completion.startup.reproducibility == startup.reproducibility
    # Rebuild enclosing digests so verification reaches the changed reading.
    changed_stage = publish_resolved_stage(
        store,
        run_root_path=str(result.spec.stored_at.path).removesuffix("/spec.yaml"),
        stage_id="evaluate",
        snapshot_commit=snapshot_revision(stage.snapshot),
        resolved_spec=changed,
    )
    changed_attempt = attempt.model_copy(
        update={"resolved_stages": (*attempt.resolved_stages[:-1], changed_stage)}
    )
    return replace_run_attempts(store, result, (changed_attempt,))


def test_policy_rejects_saved_stage_reading() -> None:
    """Reject an altered stage reading with valid settings and hashes."""
    result, store, _ = build_complete_fixture()
    verify_run_result(result, policy=POLICY, fetcher=store.fetch)
    changed = _policy_stage_reading_changed(store, result)
    with pytest.raises(
        VerificationError, match="startup.controls: deterministic_algorithms"
    ):
        verify_run_result(changed, policy=POLICY, fetcher=store.fetch)


@pytest.mark.parametrize("execution", ["production", "recomputation"])
def test_policy_rejects_saved_metric_reading(execution: str) -> None:
    """Reject changed controls in either saved metric invocation."""
    result, store, _ = build_complete_fixture()
    verify_run_result(result, policy=POLICY, fetcher=store.fetch)
    attempt = fetch_attempt(store, result.attempts[-1])
    reference = attempt.metric_verification_files[0]
    receipt = MetricVerificationReceipt.model_validate(
        yaml.safe_load(store.fetch(reference.stored_at))
    )
    invocation = (
        receipt.production if execution == "production" else receipt.recomputation
    )
    controls = invocation.startup.observed_controls
    changed_controls = controls.model_copy(
        update={"deterministic_algorithms": not controls.deterministic_algorithms}
    )
    changed_startup = invocation.startup.model_copy(
        update={"observed_controls": changed_controls}
    )
    changed = invocation.model_copy(update={"startup": changed_startup})
    assert changed.startup.reproducibility == invocation.startup.reproducibility
    raw = yaml_bytes(receipt.model_copy(update={execution: changed}))
    store.put(reference.stored_at, raw)
    # The receipt and attempt hashes remain valid after changing the reading.
    changed_reference = reference.model_copy(
        update={"sha256": sha256(raw), "bytes": len(raw)}
    )
    changed_attempt = attempt.model_copy(
        update={"metric_verification_files": (changed_reference,)}
    )
    changed_result = replace_run_attempts(store, result, (changed_attempt,))
    with pytest.raises(
        VerificationError, match="startup.controls: deterministic_algorithms"
    ):
        verify_run_result(changed_result, policy=POLICY, fetcher=store.fetch)


def _policy_reused_evaluation(
    store: DocumentStore,
    source: RunResult,
    verified: VerifiedRunResult,
    *,
    source_commit: str = "d" * 40,
    target_commit: str = "e" * 40,
    attempt_commit: str = "f" * 40,
) -> RunResult:
    """Reuse one saved evaluation, retaining references to its producing run."""
    source_attempt = fetch_attempt(store, source.attempts[-1])
    source_stage = source_attempt.resolved_stages[-1]
    source_location = hf_file(
        snapshot_revision(source_stage.snapshot), str(source_stage.resolved_spec.path)
    )
    source_result = ComputationResult.model_validate(
        yaml.safe_load(store.fetch(source_location))
    )
    assert source_result.kind == "eval"
    run = verified.plan.run
    run_root = str(source.spec.stored_at.path).removesuffix("/spec.yaml")
    source_raw = yaml_bytes(source)
    source_run_location = hf_file(source_commit, f"{run_root}/resolved.yaml")
    store.put(source_run_location, source_raw)
    source_run = RunResultRef(
        stored_at=source_run_location, sha256=sha256(source_raw), bytes=len(source_raw)
    )
    inputs = tuple(
        verified_input_identity(name, value)
        for name, value in sorted(verified.inputs["evaluate"].items())
    )
    source_completion = source_result.completion
    assert isinstance(source_completion, ExecutedStageCompletion)
    artifact = source_result.artifacts["predictions"]
    assert isinstance(artifact, ResolvedSingleFileArtifact)
    reuse = StageReuseReceipt(
        stage_id="evaluate",
        key=build_stage_reuse_key(
            stage_id="evaluate",
            stage=cast(EvaluateSpec, verified.plan.stages["evaluate"]),
            inputs=inputs,
            seed=run.seed,
            env=verified.plan.stages["evaluate"].env or run.env,
            reproducibility=run.reproducibility,
            metrics={
                metric.metric_id: metric for metric in verified.plan.experiment.metrics
            },
            lockfile=source_completion.env.lockfile,
        ),
        source_run=source_run,
        source_attempt=source.attempts[-1],
        source_stage=source_stage,
        files=(
            ReusedStageFile(
                artifact_name="predictions", source=artifact.file, target=artifact.file
            ),
        ),
        metrics=(
            ReusedMetricEvidence(
                metric_id="pearson_correlation",
                measurement=source_attempt.measurement_files[0],
                verification=source_attempt.metric_verification_files[0],
            ),
        ),
        completed_at=source_result.completed_at,
    )
    raw = yaml_bytes(reuse)
    location = hf_file(target_commit, f"{run_root}/stages/evaluate/reuse.yaml")
    store.put(location, raw)
    target = source_result.model_copy(
        update={
            "completion": ReusedStageCompletion(
                receipt=ResolvedStageReuseRef(
                    stored_at=location, sha256=sha256(raw), bytes=len(raw)
                ),
                lockfile=source_completion.env.lockfile,
            )
        }
    )
    # Preserve the original snapshot: the target refers back to its source.
    copy_snapshot_files(store, snapshot_revision(source_stage.snapshot), target_commit)
    target_stage = publish_resolved_stage(
        store,
        run_root_path=run_root,
        stage_id="evaluate",
        snapshot_commit=target_commit,
        resolved_spec=target,
    )
    target_attempt = source_attempt.model_copy(
        update={
            "resolved_stages": (*source_attempt.resolved_stages[:-1], target_stage),
            "invocations": source_attempt.invocations[:-1],
            "metric_verification_files": (),
        }
    )
    target_reference = publish_attempt(
        store, run_root_path=run_root, attempt=target_attempt, commit=attempt_commit
    )
    return source.model_copy(update={"attempts": (target_reference,)})


def test_policy_rejects_reused_producer_reading() -> None:
    """Follow reuse to its producer and reject the producer's changed controls."""
    result, store, _ = build_complete_fixture()
    verified = verify_run_result(result, policy=POLICY, fetcher=store.fetch)
    target = _policy_reused_evaluation(store, result, verified)
    verify_run_result(target, policy=POLICY, fetcher=store.fetch)

    # A separate store preserves the accepted case and its immutable references.
    result, store, _ = build_complete_fixture()
    verified = verify_run_result(result, policy=POLICY, fetcher=store.fetch)
    changed_source = _policy_stage_reading_changed(store, result)
    changed_target = _policy_reused_evaluation(store, changed_source, verified)
    with pytest.raises(
        VerificationError, match="startup.controls: deterministic_algorithms"
    ):
        verify_run_result(changed_target, policy=POLICY, fetcher=store.fetch)


@pytest.mark.parametrize("stage_id", ("build", "train", "evaluate"))
def test_benchmark_rejects_unrestricted_computation(stage_id: str) -> None:
    """Reject certification even when unrestricted computation results agree."""
    result, _, store = build_benchmark_fixture(unrestricted_stage=stage_id)
    with pytest.raises(
        VerificationError, match=f"benchmark stage '{stage_id}' requires"
    ):
        verify_benchmark_result(result, policy=POLICY, fetcher=store.fetch)


def test_benchmark_verification_shares_immutable_proofs() -> None:
    """Reuse the candidate proof and shared producers, not its execution occurrence."""
    result, candidate, store = build_benchmark_fixture()
    raw = yaml_bytes(result)
    location = hf_file(
        "3" * 40,
        str(result.run.stored_at.path).replace(
            "/resolved.yaml", "/benchmark.result.yaml"
        ),
    )
    store.put(location, raw)
    reference = ResolvedBenchmarkResultRef(
        sha256=sha256(raw), bytes=len(raw), stored_at=location
    )
    pointer = ArtifactPointer(
        run=result.run,
        artifact=StageArtifactRef(stage_id="train", artifact_name=TrainKeys.MODEL),
        benchmark_result=reference,
    )
    with (
        mock.patch.object(
            verification, "_verify_run_result", wraps=verification._verify_run_result
        ) as full,
        mock.patch.object(
            verification,
            "_verify_pointer_producer_structure",
            wraps=verification._verify_pointer_producer_structure,
        ) as structural,
    ):
        verify_promoted_artifact(pointer, policy=POLICY, fetcher=store.fetch)
        assert sum(call.args[0] == candidate for call in full.call_args_list) == 1
        roots = [call.args[0] for call in structural.call_args_list]
        assert roots and len(roots) == len(set(roots))
    session = verification.VerificationSession(
        POLICY, verification_storage.RecordResolver(store.fetch)
    )
    first = session.verify_benchmark_reference(reference)
    assert session.verify_benchmark_reference(reference) is first
    assert first.confirmation.attempt_id != candidate.successful_attempt_id
    assert first.result.status == "passed"
    assert first.confirmation_measurements[0].value == 0.91
    # A separate audit must not inherit the completed proof.
    store.put(location, b"corrupt benchmark")
    with pytest.raises(VerificationError, match="byte-count|SHA-256"):
        verify_promoted_artifact(pointer, policy=POLICY, fetcher=store.fetch)


def test_benchmark_accepts_reused_evaluation_without_new_measurement() -> None:
    """Bind a reused candidate score to its source receipt and fresh confirmation."""
    result, source, store = build_benchmark_fixture()
    original = verify_run_result(source, policy=POLICY, fetcher=store.fetch)
    target = _policy_reused_evaluation(
        store,
        source,
        original,
        source_commit="7" * 40,
        target_commit="8" * 40,
        attempt_commit="9" * 40,
    )
    target_attempt = fetch_attempt(store, target.attempts[0]).model_copy(
        update={"measurement_files": ()}
    )
    target_reference = publish_attempt(
        store,
        run_root_path=str(target.spec.stored_at.path).removesuffix("/spec.yaml"),
        attempt=target_attempt,
        commit="0" * 40,
    )
    target = target.model_copy(update={"attempts": (target_reference,)})
    verified = verify_run_result(target, policy=POLICY, fetcher=store.fetch)
    selected = verified.attempts[0]
    assert not selected.measurement_files
    assert not selected.metric_verification_files
    assert "evaluate" in verified.reuse
    raw = yaml_bytes(target)
    store.put(result.run.stored_at, raw)
    target_reference = result.run.model_copy(
        update={"sha256": sha256(raw), "bytes": len(raw)}
    )
    selected_refs = {stage.stage_id: stage for stage in selected.resolved_stages}
    updated = result.model_copy(
        update={
            "run": target_reference,
            "artifacts": tuple(
                receipt.model_copy(
                    update={"candidate_stage": selected_refs[receipt.artifact.stage_id]}
                )
                for receipt in result.artifacts
            ),
        }
    )
    benchmark = verify_benchmark_result(updated, policy=POLICY, fetcher=store.fetch)
    assert benchmark.result.metrics[0].matched
    executed = original.resolved_stages["evaluate"]
    reused = verified.resolved_stages["evaluate"]
    confirmed = benchmark.confirmation_stages["evaluate"]
    assert isinstance(executed, ComputationResult)
    assert isinstance(reused, ComputationResult)
    assert isinstance(confirmed, ComputationResult)
    assert executed.artifacts == reused.artifacts == confirmed.artifacts
    assert executed.application == reused.application == confirmed.application
    assert isinstance(executed.completion, ExecutedStageCompletion)
    assert isinstance(reused.completion, ReusedStageCompletion)
    assert isinstance(confirmed.completion, ExecutedStageCompletion)
    assert executed.completion.invocation != confirmed.completion.invocation
    source_ref = original.attempts[0].resolved_stages[-1]
    reused_ref = selected_refs["evaluate"]
    confirmation_ref = benchmark.confirmation.resolved_stages[-1]
    assert (
        len({source_ref.snapshot, reused_ref.snapshot, confirmation_ref.snapshot}) == 3
    )
    assert verified.reuse["evaluate"].source_stage == source_ref
    assert reused_ref.resolved_spec.sha256 != source_ref.resolved_spec.sha256


def test_computation_result_rejects_mismatched_kind() -> None:
    """Reject a result discriminator that conflicts with its concrete spec."""
    run, store, _ = build_complete_fixture()
    attempt = fetch_attempt(store, run.attempts[0])
    stage = attempt.resolved_stages[-1]
    raw = store.fetch(
        hf_file(snapshot_revision(stage.snapshot), stage.resolved_spec.path)
    )
    payload = yaml.safe_load(raw)
    result = ComputationResult.model_validate(payload)
    assert result.kind == "eval"
    changed = ComputationResult.model_validate({**payload, "kind": "build"})
    application = result.application
    stage_spec = TypeAdapter(ComputationApplicationUnion).validate_python(
        yaml.safe_load(store.fetch(application.stored_at))
    )
    with pytest.raises(VerificationError, match="resolved stage kind differs"):
        verification.verify_stage_application(changed, stage_spec, application)


@pytest.mark.parametrize("change", ("digest", "size", "location", "stage"))
def test_computation_result_rejects_wrong_application(change: str) -> None:
    """Require the original frozen application, not a substituted reference."""
    run, store, _ = build_complete_fixture()
    attempt = fetch_attempt(store, run.attempts[0])
    original = attempt.resolved_stages[-1]
    raw = store.fetch(
        hf_file(snapshot_revision(original.snapshot), original.resolved_spec.path)
    )
    result = ComputationResult.model_validate(yaml.safe_load(raw))
    assert "spec" not in result.model_dump()
    assert result.schema_version == 4
    reference = result.application
    if change == "digest":
        forged = reference.model_copy(update={"sha256": "0" * 64})
    elif change == "size":
        forged = reference.model_copy(update={"bytes": reference.bytes + 1})
    elif change == "location":
        location = reference.stored_at.model_copy(update={"commit": "9" * 40})
        store.put(location, store.fetch(reference.stored_at))
        forged = reference.model_copy(update={"stored_at": location})
    else:
        train = attempt.resolved_stages[-2]
        train_result = ComputationResult.model_validate(
            yaml.safe_load(
                store.fetch(
                    hf_file(snapshot_revision(train.snapshot), train.resolved_spec.path)
                )
            )
        )
        forged = train_result.application
    changed = ComputationResult.model_validate(
        {
            **result.model_dump(mode="json"),
            "application": forged.model_dump(mode="json"),
        }
    )
    changed_stage = publish_resolved_stage(
        store,
        run_root_path=str(run.spec.stored_at.path).removesuffix("/spec.yaml"),
        stage_id=original.stage_id,
        snapshot_commit=snapshot_revision(original.snapshot),
        resolved_spec=changed,
    )
    tampered = replace_run_attempts(
        store,
        run,
        (
            attempt.model_copy(
                update={
                    "resolved_stages": (*attempt.resolved_stages[:-1], changed_stage)
                }
            ),
        ),
    )
    with pytest.raises(VerificationError, match="application differs from its plan"):
        verify_run_result(tampered, policy=POLICY, fetcher=store.fetch)


def test_download_source_closure_decodes_shared_producer_records_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Decode each immutable stage once across two branches of one producer."""
    store = DocumentStore()
    producer, records = publish_producer_run(store, download_rooted=True)
    producer_attempt = fetch_attempt(store, records["run"].attempts[0])
    inputs: dict[str, StoredInputRef] = {}
    resolved_inputs: dict[str, ResolvedProducerInputRef] = {}
    for name, stage_id, artifact_name in (
        ("prior", "train", TrainKeys.MODEL),
        ("raw", "download", "dataset"),
    ):
        pointer = resolved_pointer(
            store,
            MAIN_SOURCE_COMMIT,
            f".viper/pointers/{producer.sha256}/{stage_id}/{artifact_name}.pointer.yaml",
            ArtifactPointer(
                run=producer,
                artifact=StageArtifactRef(
                    stage_id=stage_id, artifact_name=artifact_name
                ),
            ),
        )
        inputs[name] = StoredInputRef(
            pointer=pointer, path=f"inputs/{name}.bin", data_role=DataRole.TRAIN
        )
        resolved_inputs[name] = ResolvedProducerInputRef(
            producer=next(
                stage
                for stage in producer_attempt.resolved_stages
                if stage.stage_id == stage_id
            ),
            name=artifact_name,
            pointer=pointer,
        )
    decoded: dict[bytes, int] = {}
    parse = verification_storage.parse_yaml_bytes

    def observe_parse(raw: bytes) -> Any:
        decoded[raw] = decoded.get(raw, 0) + 1
        return parse(raw)

    monkeypatch.setattr(verification_storage, "parse_yaml_bytes", observe_parse)
    receipt = verification.verify_download_source_closure(
        "consumer",
        BuildApplication.model_construct(inputs=inputs),
        run=RunPlan.model_construct(run_id="01ARZ3NDEKTSV4RRFFQ69G5FAF"),
        attempt_id=1,
        resolved_inputs=resolved_inputs,
        stage_specs={},
        completed_stages={},
        completed_results={},
        policy=POLICY,
        fetcher=store.fetch,
    )
    assert set(receipt.roots) == {"prior", "raw"}
    assert all(roots[0].stage_id == "download" for roots in receipt.roots.values())
    assert decoded
    assert max(decoded.values()) == 1


@pytest.mark.parametrize("preverify", (False, True))
def test_download_source_records_are_shared_across_one_audit(
    monkeypatch: pytest.MonkeyPatch,
    preverify: bool,
) -> None:
    """Share record decoding across proof scopes and both consumers' ancestry."""
    store = DocumentStore()
    producer, records = publish_producer_run(store, download_rooted=True)
    producer_run = RunPlan.model_validate(
        yaml.safe_load(store.fetch(records["run"].spec.stored_at))
    )
    producer_attempt = fetch_attempt(store, records["run"].attempts[0])
    inputs: dict[str, StoredInputRef] = {}
    resolved_inputs: dict[str, ResolvedProducerInputRef] = {}
    for name, stage_id, artifact_name in (
        ("prior", "train", TrainKeys.MODEL),
        ("raw", "download", "dataset"),
    ):
        pointer = resolved_pointer(
            store,
            MAIN_SOURCE_COMMIT,
            f".viper/pointers/{producer.sha256}/{stage_id}/{artifact_name}.pointer.yaml",
            ArtifactPointer(
                run=producer,
                artifact=StageArtifactRef(
                    stage_id=stage_id, artifact_name=artifact_name
                ),
            ),
        )
        inputs[name] = StoredInputRef(
            pointer=pointer, path=f"inputs/{name}.bin", data_role=DataRole.TRAIN
        )
        resolved_inputs[name] = ResolvedProducerInputRef(
            producer=next(
                stage
                for stage in producer_attempt.resolved_stages
                if stage.stage_id == stage_id
            ),
            name=artifact_name,
            pointer=pointer,
        )
    decoded: dict[bytes, int] = {}
    parse = verification_storage.parse_yaml_bytes

    def observe_parse(raw: bytes) -> Any:
        decoded[raw] = decoded.get(raw, 0) + 1
        return parse(raw)

    monkeypatch.setattr(verification_storage, "parse_yaml_bytes", observe_parse)
    cache = verification_storage.RecordResolver(store.fetch)
    if preverify:
        pointer = ArtifactPointer(
            run=producer,
            artifact=StageArtifactRef(stage_id="train", artifact_name=TrainKeys.MODEL),
        )
        structural = verification.VerificationSession(POLICY, cache).verify_producer(
            pointer.run
        )
        assert set(structural.resolved_stages) == {"download", "train"}
    for consumer in ("consumer_a", "consumer_b"):
        receipt = verification._verify_download_source_closure(
            consumer,
            BuildApplication.model_construct(inputs=inputs),
            run=RunPlan.model_construct(run_id="01ARZ3NDEKTSV4RRFFQ69G5FAF"),
            attempt_id=1,
            resolved_inputs=resolved_inputs,
            stage_specs={},
            completed_stages={},
            completed_results={},
            policy=POLICY,
            fetcher=store.fetch,
            records=cache,
        )
    assert set(receipt.roots) == {"prior", "raw"}
    assert all(roots[0].stage_id == "download" for roots in receipt.roots.values())
    assert decoded
    for stage in producer_run.stages:
        raw = store.fetch(storage_file(records["run"].spec.stored_at, stage.spec))
        assert decoded[raw] == 1
    for stage in producer_attempt.resolved_stages:
        raw = store.fetch(
            hf_file(snapshot_revision(stage.snapshot), stage.resolved_spec.path)
        )
        assert decoded[raw] == 1


def test_mixed_storage_verification_requires_reachable_attempt(tmp_path: Path) -> None:
    """Reject missing evidence, not the combination of local and cloud addresses."""
    run, store, _ = build_complete_fixture(plan_in_gcs=True)
    assert isinstance(run.spec.stored_at, GcsFileRef)
    assert len(run.attempts) == 1
    original = run.attempts[0]
    local = original.model_copy(
        update={
            "stored_at": LocalFileRef(
                workspace=tmp_path,
                commit="b" * 64,
                path=original.stored_at.path,
            )
        }
    )
    mixed = run.model_copy(update={"attempts": (local,)})

    def fetch(location: StorageModel) -> bytes:
        """Require the exact attempt to be reachable through its binding."""
        if location == local.stored_at and store.key(location) not in store.documents:
            raise VerificationError("attempt evidence unavailable")
        return store.fetch(location)

    with pytest.raises(
        VerificationError, match="attempt document is invalid"
    ) as raised:
        verify_run_result(mixed, policy=POLICY, fetcher=fetch)
    assert "attempt evidence unavailable" in str(raised.value.__cause__)

    store.put(local.stored_at, store.fetch(original.stored_at))
    assert verify_run_result(mixed, policy=POLICY, fetcher=store.fetch).result == mixed


@pytest.mark.parametrize("input_name", ("model", "test"))
@pytest.mark.parametrize("change", ("digest", "snapshot", "output", "pointer"))
def test_resolved_producer_binding_rejects_substitution(
    input_name: str, change: str
) -> None:
    """Reject substituted occurrences, outputs and pointer evidence in both forms."""
    run, store, _ = build_complete_fixture()
    attempt = fetch_attempt(store, run.attempts[0])
    original = attempt.resolved_stages[-1]
    raw = store.fetch(
        hf_file(snapshot_revision(original.snapshot), original.resolved_spec.path)
    )
    result = ComputationResult.model_validate(yaml.safe_load(raw))
    binding = result.inputs[input_name]
    assert isinstance(binding, ResolvedProducerInputRef)
    if change == "digest":
        changed_binding = binding.model_copy(
            update={
                "producer": binding.producer.model_copy(
                    update={
                        "resolved_spec": binding.producer.resolved_spec.model_copy(
                            update={"sha256": "0" * 64}
                        )
                    }
                )
            }
        )
        message = "does not identify the completed producer stage"
    elif change == "snapshot":
        changed_binding = binding.model_copy(
            update={
                "producer": binding.producer.model_copy(
                    update={
                        "snapshot": binding.producer.snapshot.model_copy(
                            update={"commit": "0" * 40}
                        )
                    }
                )
            }
        )
        message = "does not identify the completed producer stage"
    elif change == "output":
        changed_binding = binding.model_copy(update={"name": "different_output"})
        message = "selects a different producer output"
    elif input_name == "model":
        other = result.inputs["test"]
        assert isinstance(other, ResolvedProducerInputRef)
        assert other.pointer is not None
        changed_binding = binding.model_copy(update={"pointer": other.pointer})
        message = "cannot retain a stored pointer"
    else:
        assert binding.pointer is not None
        changed_binding = binding.model_copy(update={"pointer": None})
        message = "pointer location must match"
    changed = result.model_copy(
        update={"inputs": {**result.inputs, input_name: changed_binding}}
    )
    replacement = publish_resolved_stage(
        store,
        run_root_path=str(run.spec.stored_at.path).removesuffix("/spec.yaml"),
        stage_id=original.stage_id,
        snapshot_commit=snapshot_revision(original.snapshot),
        resolved_spec=changed,
    )
    tampered = replace_run_attempts(
        store,
        run,
        (
            attempt.model_copy(
                update={"resolved_stages": (*attempt.resolved_stages[:-1], replacement)}
            ),
        ),
    )
    with pytest.raises(VerificationError, match=message):
        verify_run_result(tampered, policy=POLICY, fetcher=store.fetch)


def test_resolved_producer_binding_preserves_both_selection_forms() -> None:
    """Both verified inputs retain the producing result and exact output."""
    run, store, _ = build_complete_fixture()
    verified = verify_run_result(run, policy=POLICY, fetcher=store.fetch)
    result = verified.resolved_stages["evaluate"]
    assert isinstance(result, ComputationResult)
    model, dataset = result.inputs["model"], result.inputs["test"]
    assert isinstance(model, ResolvedProducerInputRef)
    assert isinstance(dataset, ResolvedProducerInputRef)
    assert model.pointer is None
    assert model.name == TrainKeys.MODEL
    assert model.producer == verified.attempts[0].resolved_stages[1]
    assert dataset.pointer is not None
    pointer = ArtifactPointer.model_validate(
        yaml.safe_load(store.fetch(dataset.pointer.stored_at))
    )
    producer = RunResult.model_validate(
        yaml.safe_load(store.fetch(pointer.run.stored_at))
    )
    producer_attempt = fetch_attempt(store, producer.attempts[0])
    assert dataset.producer == producer_attempt.resolved_stages[0]
    assert dataset.name == pointer.artifact.artifact_name
    assert all(binding.kind == "producer" for binding in (model, dataset))
    assert ComputationResult.model_validate(result.model_dump()) == result


@pytest.mark.parametrize("change", (None, "digest", "output"))
def test_bounded_producer_verifies_nested_stored_binding(change: str | None) -> None:
    """Verify upstream selection metadata without reading any artifact bodies."""
    run, store, unrelated_payload = build_complete_fixture()
    attempt = fetch_attempt(store, run.attempts[0])
    stage = attempt.resolved_stages[-1]
    raw = store.fetch(
        hf_file(snapshot_revision(stage.snapshot), stage.resolved_spec.path)
    )
    result = ComputationResult.model_validate(yaml.safe_load(raw))
    binding = result.inputs["test"]
    assert isinstance(binding, ResolvedProducerInputRef)
    run_root_path = str(run.spec.stored_at.path).removesuffix("/spec.yaml")
    if change is not None:
        if change == "digest":
            binding = binding.model_copy(
                update={
                    "producer": binding.producer.model_copy(
                        update={
                            "resolved_spec": binding.producer.resolved_spec.model_copy(
                                update={"sha256": "0" * 64}
                            )
                        }
                    )
                }
            )
        else:
            binding = binding.model_copy(update={"name": "different_output"})
        stage = publish_resolved_stage(
            store,
            run_root_path=run_root_path,
            stage_id=stage.stage_id,
            snapshot_commit=snapshot_revision(stage.snapshot),
            resolved_spec=result.model_copy(
                update={"inputs": {**result.inputs, "test": binding}}
            ),
        )
        run = replace_run_attempts(
            store,
            run,
            (
                attempt.model_copy(
                    update={"resolved_stages": (*attempt.resolved_stages[:-1], stage)}
                ),
            ),
        )
    run_raw = yaml_bytes(run)
    run_location = hf_file("e" * 40, f"{run_root_path}/resolved.yaml")
    store.put(run_location, run_raw)
    pointer = ArtifactPointer(
        run=RunResultRef(
            stored_at=run_location, sha256=sha256(run_raw), bytes=len(run_raw)
        ),
        artifact=StageArtifactRef(stage_id="evaluate", artifact_name="predictions"),
    )
    reads: dict[tuple[str, str, str, str, str], int] = {}

    def fetch(location: StorageModel) -> bytes:
        key = store.key(location)
        reads[key] = reads.get(key, 0) + 1
        assert location != unrelated_payload
        return store.fetch(location)

    with mock.patch.object(
        verification,
        "verify_snapshot_artifact",
        side_effect=AssertionError("unexpected artifact verification"),
    ):
        if change is None:
            verified = verification.verify_pointer_producer(
                pointer, policy=POLICY, fetcher=fetch
            )
            assert verified.resolved_stages["evaluate"] == result
            assert binding.pointer is not None
            upstream = ArtifactPointer.model_validate(
                yaml.safe_load(store.fetch(binding.pointer.stored_at))
            )
            assert reads[store.key(upstream.run.stored_at)] == 1
        else:
            with pytest.raises(
                VerificationError,
                match=(
                    "does not identify the completed producer stage|"
                    "selects a different producer output"
                ),
            ):
                verification.verify_pointer_producer(
                    pointer, policy=POLICY, fetcher=fetch
                )
