"""Unit tests for local Pydantic model and YAML-loading contracts."""

from __future__ import annotations

import hashlib
import json
import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TypedDict

import pytest
import yaml
from pydantic import BaseModel, ValidationError, model_serializer

from tests.fixtures import (
    artifact_loader_ref,
    config_type_ref,
    metric_signature,
    metric_spec,
    stage_implementation_ref,
)
from viper import artifact_loaders, config, keys
from viper.artifact_values import ResolvedBundleArtifact, StageArtifactRef
from viper.evidence import VerificationPolicy, build_stage_reuse_key
from viper.experiments import VariantSpec, stage_config_sha256
from viper.inputs import (
    ExternalInputRef,
    ResolvedExternalInputRef,
    StoredInputRef,
)
from viper.knowledge import (
    DiagnosticVectorView,
    KnowledgeVector,
)
from viper.metrics import FloatComparator, MetricDependency, MetricSpec
from viper.references import (
    CallableRef,
    GitFileRef,
    GitSource,
    LocalStageResultSnapshotRef,
    PlanFile,
    PointerFile,
    ResolvedFileRef,
    RunFile,
    SnapshotFileRef,
    StoredFile,
    _FileIdentity,
)
from viper.references import Document as ReferenceDocument
from viper.reuse import (
    ReusedStageFile,
    ReuseFileIdentity,
    ReuseInputIdentity,
    StageReuseKey,
    bound_computation_sha256,
    stage_reuse_key_sha256,
)
from viper.roles import DataRole
from viper.runs import (
    RunAttempt,
    RunPlan,
)
from viper.runtime import CUDABackendContext, ReproducibilitySpec
from viper.runtime import GCEEnvSpec as GCEEnvironmentSpec
from viper.serialization import (
    document_digest,
    load_stage_spec,
    parse_yaml_bytes,
    semantic_document_digest,
    serialize_document,
)
from viper.stages import (
    ComputationApplication,
    StageContextBinding,
    StageImplementationRef,
    TrainApplication,
)
from viper.stages import EvalApplication as EvaluateSpec

SHA_A = "a" * 64
SHA_B = "b" * 64
GIT_COMMIT = "a" * 40


def test_callable_identity_and_canonical_snapshot_order() -> None:
    """Keep callable bytes stable and use the shared snapshot order for dependencies."""
    raw = b"def load(path): return path.read_bytes()"
    identity = _FileIdentity._from_bytes(raw)
    assert identity.bytes == len(raw)
    assert identity.sha256 == hashlib.sha256(raw).hexdigest()
    assert _FileIdentity._from_bytes(b"").bytes == 0
    expected = {
        "path": "project/loaders/bytes_file.py",
        "symbol": "load",
        "sha256": identity.sha256,
        "bytes": identity.bytes,
    }
    ref = CallableRef.model_validate(expected)
    assert list(ref.model_dump()) == list(expected)
    assert serialize_document(ref) == yaml.safe_dump(
        expected, allow_unicode=True, sort_keys=False
    ).encode("utf-8")
    stage = StageImplementationRef(
        **expected,
        dependencies=(
            SnapshotFileRef(path="project/helper.py", sha256=SHA_B, bytes=1),
        ),
    )
    assert isinstance(stage, CallableRef)
    assert list(stage.model_dump()) == [*expected, "dependencies"]
    assert serialize_document(stage) == yaml.safe_dump(
        {
            **expected,
            "dependencies": [
                {"sha256": SHA_B, "bytes": 1, "path": "project/helper.py"}
            ],
        },
        allow_unicode=True,
        sort_keys=False,
    ).encode("utf-8")


@pytest.mark.parametrize(
    "invalid",
    [
        {"path": "../load.py"},
        {"path": "load.txt"},
        {"symbol": "not-a-symbol"},
        {"sha256": "invalid"},
        {"bytes": 0},
    ],
)
def test_callable_identity_rejects_invalid_source_identity(
    invalid: dict[str, str | int],
) -> None:
    """Reject invalid source identities without loader-specific defaults."""
    payload = {"path": "load.py", "symbol": "load", "sha256": SHA_A, "bytes": 1}
    with pytest.raises(ValidationError):
        CallableRef.model_validate({**payload, **invalid})
    payload.pop("symbol")
    with pytest.raises(ValidationError):
        CallableRef.model_validate(payload)


def test_file_reference_types_share_exact_byte_identity() -> None:
    """Keep file identity validation consistent across stored-file contexts."""
    resolved = ResolvedFileRef(
        sha256=SHA_A,
        bytes=7,
        stored_at=StoredFile(
            snapshot=LocalStageResultSnapshotRef(
                workspace=Path("/tmp/workspace"), commit=SHA_A
            ),
            path="objects/value.bin",
        ),
    )
    snapshot = SnapshotFileRef(path="value.bin", sha256=SHA_A, bytes=7)
    reuse = ReuseFileIdentity(relative_path="value.bin", sha256=SHA_A, bytes=7)

    assert isinstance(resolved, _FileIdentity)
    assert isinstance(snapshot, _FileIdentity)
    assert isinstance(reuse, _FileIdentity)
    assert resolved.model_dump() == {
        "sha256": SHA_A,
        "bytes": 7,
        "stored_at": resolved.stored_at.model_dump(),
    }
    assert snapshot.model_dump() == {
        "sha256": SHA_A,
        "bytes": 7,
        "path": "value.bin",
    }
    assert reuse.model_dump() == {
        "sha256": SHA_A,
        "bytes": 7,
        "relative_path": "value.bin",
    }

    pointer = GitFileRef(
        repository="https://github.com/example/viper-project",
        commit=GIT_COMMIT,
        path=f".viper/pointers/{SHA_A}/download/data.pointer.yaml",
    )
    for model in (ResolvedFileRef[GitFileRef], PointerFile):
        reference = model.model_validate(dict(stored_at=pointer, sha256=SHA_B, bytes=7))
        assert type(reference.stored_at) is GitFileRef
        assert reference == model.model_validate_json(reference.model_dump_json())


REPOSITORY = "https://github.com/example/viper-project"
RUN_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
RUN_ROOT = f"experiments/e001_strand/runs/baseline/{RUN_ID}"


def test_local_file_reference_requires_workspace() -> None:
    """Reject a local reference that cannot locate its producer workspace."""
    payload = {
        "workspace": "/workspace",
        "commit": SHA_B,
        "path": "runs/final.yaml",
    }
    payload.pop("workspace")

    with pytest.raises(ValidationError):
        StoredFile.model_validate(payload)


def test_knowledge_vectors_preserve_view_identity() -> None:
    """Round-trip one fixed-width vector."""
    created = datetime(2026, 1, 1, tzinfo=UTC)
    view = DiagnosticVectorView(
        view_id="diagnostic-v1",
        version="1",
        metric_ids=("loss",),
        dimensions=1,
    )
    source = ResolvedFileRef(
        sha256=SHA_A,
        bytes=10,
        stored_at=StoredFile(
            snapshot=LocalStageResultSnapshotRef(
                workspace=Path("/workspace"), commit=SHA_B
            ),
            path="knowledge/signature.yaml",
        ),
    )
    vector = KnowledgeVector(
        view=view,
        source=source,
        values=(0.5,),
        created_at=created,
    )
    assert KnowledgeVector.model_validate_json(vector.model_dump_json()) == vector

    with pytest.raises(ValueError, match="width differs"):
        KnowledgeVector(
            view=view,
            source=source,
            values=(0.5, 0.6),
            created_at=created,
        )


def git_file(path: str) -> dict:
    """Build one immutable Git file reference payload."""
    return {
        "kind": "git",
        "repository": REPOSITORY,
        "commit": GIT_COMMIT,
        "path": path,
    }


def environment(*, compute: dict | None = None) -> dict:
    """Build the shared GCE environment payload."""
    return {
        "kind": "gce",
        "provisioning": {
            "kind": "boot_image",
            "project": "viper-project",
            "name": "viper-image",
            "id": "123456789",
        },
        "machine_type": "n2-standard-8",
        "compute": compute or "cpu",
        "lockfile": git_file("uv.lock"),
        "python_env": {
            "python_version": "3.13.0",
            "distributions": [["viper-provenance", "0.1.0"]],
        },
    }


def reproducibility() -> dict:
    """Build the run-wide numerical reproducibility payload."""
    return {
        "determinism": {
            "deterministic_algorithms": True,
            "deterministic_warn_only": False,
            "cudnn_deterministic": True,
            "cudnn_benchmark": False,
            "cublas_workspace_config": ":4096:8",
        },
        "precision": {
            "float32_matmul_precision": "highest",
            "cudnn_allow_tf32": False,
            "autocast_dtype": None,
        },
        "parallelism": {
            "process_count": 1,
            "torch_intraop_threads": 1,
            "torch_interop_threads": 1,
            "dataloader": {
                "workers": 0,
                "prefetch_factor": None,
                "persistent_workers": False,
                "in_order": True,
            },
        },
        "numpy_randomness": {
            "generators": {
                "training": "PCG64",
            },
            "capture_legacy_global": True,
        },
    }


def artifact(
    path: str,
    relative_path: str,
    loader: str,
    data_role: DataRole = DataRole.TRAIN,
) -> dict:
    """Build one declared single-file artifact payload."""
    return {
        "kind": "file",
        "path": path,
        "relative_path": relative_path,
        "loader": artifact_loader_ref(f"project/loaders/{loader}.py").model_dump(
            mode="json"
        ),
        "data_role": data_role.value,
    }


def stored_input(
    path: str,
    pointer_path: str,
    data_role: DataRole = DataRole.TRAIN,
) -> dict:
    """Build one promoted-input materialization payload."""
    output_name = Path(pointer_path).parent.name
    return {
        "kind": "stored",
        "pointer": {
            "kind": "artifact_pointer",
            "sha256": SHA_B,
            "bytes": 7,
            "stored_at": git_file(
                f".viper/pointers/{SHA_A}/download/{output_name}.pointer.yaml"
            ),
        },
        "path": path,
        "data_role": data_role.value,
    }


def train_payload() -> dict:
    """Build a valid training-stage request payload."""
    return {
        "kind": "train",
        "metric_ids": ["training_loss"],
        "objective": {"metric_id": "training_loss", "direction": "min"},
        "implementation": stage_implementation_ref(
            "project/training/fit.py", symbol="fit"
        ).model_dump(mode="json"),
        "config_type": config_type_ref("train").model_dump(mode="json"),
        "inputs": {
            "training_dataset": stored_input(
                "inputs/datasets/replogle/dataset.h5ad",
                "inputs/datasets/replogle/current.pointer.yaml",
            ),
        },
        "config": {
            "epochs": 10,
            "batch_size": 64,
            "learning_rate": 0.001,
        },
        "outputs": {
            keys.MODEL: artifact(
                f"{RUN_ROOT}/artifacts/train/model/parameters.safetensors",
                "parameters.safetensors",
                "parameters",
            ),
            keys.RESUME_STATE: artifact(
                f"{RUN_ROOT}/artifacts/train/resume_state/resume_state.pt",
                "resume_state.pt",
                "resume_state",
            ),
        },
    }


def run_payload() -> dict:
    """Build a valid frozen run-plan payload."""
    return {
        "run_id": RUN_ID,
        "experiment_id": "e001_strand",
        "variant_id": "baseline",
        "replicate_id": "replicate_01",
        "seed": 42,
        "source": {
            "kind": "git",
            "repository": REPOSITORY,
            "commit": GIT_COMMIT,
        },
        "env": environment(),
        "reproducibility": reproducibility(),
        "execution_policy": "custom",
        "stages": [
            {
                "stage_id": "train",
                "spec": f"{RUN_ROOT}/stages/train/spec.yaml",
                "sha256": SHA_A,
                "bytes": 100,
            }
        ],
        "estimator": {
            "stage_id": "train",
            "artifact_name": keys.MODEL,
        },
    }


class RunPlanTests(unittest.TestCase):
    """Verify run-level identity, seed, stage, and attempt invariants."""

    def test_run_plan_owns_shared_environment_and_reproducibility(self) -> None:
        """Verify that run plan owns shared environment and reproducibility."""
        run = RunPlan.model_validate(run_payload())

        self.assertEqual(run.seed, 42)
        self.assertIsInstance(run.env, GCEEnvironmentSpec)
        assert isinstance(run.env, GCEEnvironmentSpec)
        self.assertEqual(run.env.machine_type, "n2-standard-8")
        self.assertEqual(run.estimator.artifact_name, keys.MODEL)

    def test_unbenchmarked_run_may_select_a_declared_terminal_artifact(self) -> None:
        """Allow plan verification to resolve an unbenchmarked result."""
        payload = run_payload()
        payload["estimator"]["artifact_name"] = "receipt"

        run = RunPlan.model_validate(payload)

        self.assertEqual(run.estimator.artifact_name, "receipt")

    def test_benchmarked_run_must_select_the_model_artifact(self) -> None:
        """Keep benchmark evaluation attached to the selected model."""
        payload = run_payload()
        payload["benchmark_id"] = "holdout"
        payload["estimator"]["artifact_name"] = "receipt"

        with self.assertRaisesRegex(ValidationError, "benchmarked run.*model"):
            RunPlan.model_validate(payload)

    def test_stage_spec_reference_uses_canonical_run_path(self) -> None:
        """Verify that stage spec reference uses canonical run path."""
        payload = run_payload()
        payload["stages"][0]["spec"] = "stages/train/spec.yaml"

        with self.assertRaisesRegex(ValidationError, "canonical run path"):
            RunPlan.model_validate(payload)

    def test_global_seed_uses_the_shared_generator_range(self) -> None:
        """Verify that global seed uses the shared generator range."""
        maximum = run_payload()
        maximum["seed"] = 2**32 - 1
        self.assertEqual(RunPlan.model_validate(maximum).seed, 2**32 - 1)

        for invalid_seed in (-1, 2**32):
            with self.subTest(seed=invalid_seed):
                payload = run_payload()
                payload["seed"] = invalid_seed
                with self.assertRaises(ValidationError):
                    RunPlan.model_validate(payload)

    def test_successful_attempt_requires_a_completed_stage(self) -> None:
        """Verify that successful attempt requires a completed stage."""
        with self.assertRaisesRegex(ValidationError, "completed stage"):
            RunAttempt.model_validate(
                {
                    "attempt_id": 1,
                    "purpose": "run",
                    "status": "succeeded",
                    "started_at": "2026-08-20T20:00:00Z",
                    "completed_at": "2026-08-20T20:01:00Z",
                    "resolved_stages": [],
                    "invocations": [],
                    "journal": {
                        "sha256": SHA_A,
                        "bytes": 1,
                        "stored_at": git_file(f"{RUN_ROOT}/attempts/1/journal.jsonl"),
                    },
                    "measurement_files": [],
                    "log_files": [],
                    "failure": None,
                }
            )

    def test_attempt_file_storage_locations_are_unique(self) -> None:
        """Verify that attempt file storage locations are unique."""
        location = {
            "snapshot": {
                "kind": "huggingface",
                "repository": "example/viper-runs",
                "commit": GIT_COMMIT,
                "repo_type": "dataset",
            },
            "path": f"{RUN_ROOT}/logs/1.train.stdout.log",
        }
        payload = {
            "attempt_id": 1,
            "purpose": "run",
            "status": "failed",
            "started_at": "2026-08-20T20:00:00Z",
            "completed_at": "2026-08-20T20:01:00Z",
            "resolved_stages": [],
            "invocations": [],
            "journal": {
                "sha256": SHA_A,
                "bytes": 1,
                "stored_at": git_file(f"{RUN_ROOT}/attempts/1/journal.jsonl"),
            },
            "measurement_files": [],
            "log_files": [
                {"sha256": SHA_A, "bytes": 1, "stored_at": location},
                {"sha256": SHA_B, "bytes": 1, "stored_at": location},
            ],
            "failure": {
                "code": "execution_failed",
                "stage_id": "train",
                "message": "stage failed",
                "occurred_at": "2026-08-20T20:00:30Z",
            },
        }

        with self.assertRaisesRegex(ValidationError, "storage locations"):
            RunAttempt.model_validate(payload)
        payload["log_files"] = []
        payload["status"] = "cancelled"
        with self.assertRaisesRegex(ValidationError, "failure code differs"):
            RunAttempt.model_validate(payload)


class ConfigContractTests(unittest.TestCase):
    """Verify extensible stage and metric config records."""

    def test_evaluation_configs_reject_shared_evaluation_fields(self) -> None:
        """Keep metrics and split identities on EvaluateSpec."""
        with self.assertRaisesRegex(ValidationError, "belong directly"):
            config.EvalConfig.model_validate(
                {
                    "schema_version": 2,
                    "metric_ids": ["pearson_correlation"],
                }
            )

    def test_metric_implementation_accepts_user_repository_path(self) -> None:
        """Bind a metric to any exact Python file in the user repository."""
        source = b"def compute(predictions):\n    return 0.0\n"
        metric = MetricSpec(
            signature=metric_signature("predictions"),
            config_type=config.type_ref(config.MetricConfig),
            metric_id="pearson_correlation",
            implementation=CallableRef(
                path="analysis/quality/correlation.py",
                symbol="compute",
                sha256=hashlib.sha256(source).hexdigest(),
                bytes=len(source),
            ),
            config=config.MetricConfig.model_validate({"dim": 1}),
            mode="stateless",
            dependencies=(
                MetricDependency(
                    source="artifact",
                    name="predictions",
                    data_role=DataRole.TEST,
                ),
            ),
            comparator=FloatComparator(mode="exact", tolerance=0),
        )

        self.assertEqual(metric.config.model_dump()["dim"], 1)

    def test_metric_implementation_requires_python_file(self) -> None:
        """Reject a metric path that does not identify a Python file."""
        with self.assertRaisesRegex(ValidationError, "Python file"):
            MetricSpec(
                signature=metric_signature("predictions"),
                config_type=config.type_ref(config.MetricConfig),
                metric_id="pearson_correlation",
                implementation=CallableRef(
                    path="analysis/quality/correlation.yaml",
                    symbol="compute",
                    sha256="a" * 64,
                    bytes=1,
                ),
                config=config.MetricConfig(),
                mode="stateless",
                dependencies=(
                    MetricDependency(
                        source="artifact",
                        name="predictions",
                        data_role=DataRole.TEST,
                    ),
                ),
                comparator=FloatComparator(mode="exact", tolerance=0),
            )


class RuntimeInvariantTests(unittest.TestCase):
    """Verify observed runtime records reject ambiguous device state."""

    def test_cuda_device_ordinals_are_unique(self) -> None:
        """Verify that cuda device ordinals are unique."""
        device = {
            "ordinal": 0,
            "model": "NVIDIA L4",
            "compute_capability_major": 8,
            "compute_capability_minor": 9,
            "memory_bytes": 24_000_000_000,
        }
        with self.assertRaisesRegex(ValidationError, "ordinals"):
            CUDABackendContext.model_validate(
                {
                    "gpu_devices": [device, device],
                    "nvidia_driver_version": "580.65",
                    "pytorch_cuda_version": "12.8",
                    "cudnn_version": "9.10",
                }
            )


class TrainingCheckpointTests(unittest.TestCase):
    """Verify canonical checkpoint artifacts, inputs, and paths."""

    def test_download_input_roots_require_an_input_in_protocol(self) -> None:
        """Reject a frozen closure policy with no input branch to prove."""
        payload = train_payload()
        payload["inputs"] = {}
        payload["input_roots"] = "download"

        with self.assertRaisesRegex(ValidationError, "require at least one input"):
            TrainApplication.model_validate(payload)

    def test_repository_paths_reject_control_characters(self) -> None:
        """Verify that repository paths reject control characters."""
        payload = train_payload()
        payload["implementation"]["path"] = "project/training/fit.py\nother"

        with self.assertRaisesRegex(ValidationError, "control character"):
            TrainApplication.model_validate(payload)

    def test_stage_source_path_is_repository_agnostic(self) -> None:
        """Accept any repository-relative Python entrypoint selected by the author."""
        payload = train_payload()
        payload["implementation"]["path"] = "unconventional/layout/run_training.py"

        spec = TrainApplication.model_validate(payload)

        self.assertEqual(
            spec.implementation.path, "unconventional/layout/run_training.py"
        )

    def test_protocol_managed_paths_use_protocol_roots(self) -> None:
        """Keep inputs and outputs under their protocol-managed roots."""
        invalid_script = train_payload()
        invalid_script["implementation"]["path"] = "project/training/spec.yaml"
        with self.assertRaisesRegex(ValidationError, "Python file"):
            TrainApplication.model_validate(invalid_script)

        alternate_input = train_payload()
        alternate_input["inputs"]["training_dataset"]["path"] = "data/train.h5ad"
        with self.assertRaisesRegex(ValidationError, "beneath inputs"):
            TrainApplication.model_validate(alternate_input)

        invalid_pointer = train_payload()
        invalid_pointer["inputs"]["training_dataset"]["pointer"]["stored_at"][
            "path"
        ] = "inputs/datasets/replogle.pointer.yaml"
        with self.assertRaisesRegex(ValidationError, "output pointer path"):
            TrainApplication.model_validate(invalid_pointer)

        invalid_output = train_payload()
        invalid_output["outputs"][keys.MODEL]["path"] = (
            "artifacts/parameters.safetensors"
        )
        with self.assertRaisesRegex(ValidationError, "stage and output identity"):
            TrainApplication.model_validate(invalid_output)

        wrong_stage_identity = train_payload()
        wrong_stage_identity["outputs"][keys.MODEL]["path"] = (
            f"{RUN_ROOT}/artifacts/priors/strand/parameters.safetensors"
        )
        with self.assertRaisesRegex(ValidationError, "stage and output identity"):
            TrainApplication.model_validate(wrong_stage_identity)

    def test_stored_input_path_cannot_overlap_its_pointer_file(self) -> None:
        """Verify that stored input path cannot overlap its pointer file."""
        for path in (
            "inputs/datasets/replogle",
            "inputs/datasets/replogle/current.pointer.yaml/materialized",
            "inputs/datasets/replogle/other.pointer.yaml",
        ):
            with self.subTest(path=path):
                payload = train_payload()
                payload["inputs"]["training_dataset"]["path"] = path

                if path.endswith(".pointer.yaml"):
                    with self.assertRaisesRegex(ValidationError, "pointer-file path"):
                        TrainApplication.model_validate(payload)
                else:
                    TrainApplication.model_validate(payload)

    def test_artifact_identity_is_independent_of_script_directory(self) -> None:
        """Allow protocol artifact identity to differ from source-code layout."""
        payload = train_payload()
        payload["outputs"][keys.MODEL]["path"] = (
            f"{RUN_ROOT}/artifacts/train/model/alternate.safetensors"
        )
        payload["outputs"][keys.MODEL]["relative_path"] = "alternate.safetensors"

        spec = TrainApplication.model_validate(payload)

        self.assertTrue(
            spec.outputs[keys.MODEL].path.endswith("/alternate.safetensors")
        )

    def test_reserved_artifact_names_are_stage_specific(self) -> None:
        """Verify that reserved artifact names are stage specific."""
        payload = train_payload()
        payload["outputs"][keys.PREDICTIONS] = artifact(
            f"{RUN_ROOT}/artifacts/train/predictions/predictions.json",
            "predictions.json",
            "json_file",
        )

        spec = TrainApplication.model_validate(payload)
        self.assertIn(keys.PREDICTIONS, spec.outputs)

    def test_train_requires_both_terminal_checkpoint_artifacts(self) -> None:
        """Verify that train requires both terminal checkpoint artifacts."""
        payload = train_payload()
        del payload["outputs"][keys.RESUME_STATE]

        with self.assertRaisesRegex(ValidationError, "state"):
            TrainApplication.model_validate(payload)

    def test_checkpoint_inputs_select_one_producer_and_both_artifacts(self) -> None:
        """Verify that checkpoint inputs select one producer and both artifacts."""
        payload = train_payload()
        payload["inputs"].update(
            {
                "model": {
                    "stage_id": "train_01",
                    "artifact_name": keys.MODEL,
                },
                "resume_state": {
                    "stage_id": "train_01",
                    "artifact_name": keys.RESUME_STATE,
                },
            }
        )

        spec = TrainApplication.model_validate(payload)
        checkpoint = spec.inputs["model"]
        assert isinstance(checkpoint, StageArtifactRef)
        self.assertEqual(
            checkpoint.stage_id,
            "train_01",
        )

    def test_checkpoint_inputs_must_occur_together(self) -> None:
        """Verify that checkpoint inputs must occur together."""
        payload = train_payload()
        payload["inputs"]["model"] = {
            "stage_id": "train_01",
            "artifact_name": keys.MODEL,
        }

        with self.assertRaisesRegex(ValidationError, "declared together"):
            TrainApplication.model_validate(payload)

    def test_checkpoint_inputs_must_select_one_producer(self) -> None:
        """Verify that checkpoint inputs must select one producer."""
        payload = train_payload()
        payload["inputs"].update(
            {
                "model": {
                    "stage_id": "train_01",
                    "artifact_name": keys.MODEL,
                },
                "resume_state": {
                    "stage_id": "train_02",
                    "artifact_name": keys.RESUME_STATE,
                },
            }
        )

        with self.assertRaisesRegex(ValidationError, "one producer stage"):
            TrainApplication.model_validate(payload)

    def test_stored_checkpoint_inputs_use_model_paths(self) -> None:
        """Verify that stored checkpoint inputs use model paths."""
        payload = train_payload()
        payload["inputs"].update(
            {
                "model": stored_input(
                    "inputs/priors/strand/parameters.safetensors",
                    "inputs/priors/strand/parameters.pointer.yaml",
                ),
                "resume_state": stored_input(
                    "inputs/priors/strand/resume_state.pt",
                    "inputs/priors/strand/resume_state.pointer.yaml",
                ),
            }
        )

        TrainApplication.model_validate(payload)


class EvaluationTests(unittest.TestCase):
    """Verify evaluation identity, inputs, metrics, and prediction outputs."""

    def test_evaluation_requires_fixed_inputs_metrics_and_predictions(self) -> None:
        """Verify that evaluation requires fixed inputs metrics and predictions."""
        spec = EvaluateSpec.model_validate(
            {
                "kind": "eval",
                "implementation": stage_implementation_ref(
                    "project/evaluation/predict.py", symbol="predict"
                ).model_dump(mode="json"),
                "config_type": config_type_ref("evaluate").model_dump(mode="json"),
                "eval_id": "strand_predictions",
                "metric_ids": ["pearson_correlation"],
                "objective": {
                    "metric_id": "pearson_correlation",
                    "direction": "max",
                },
                "split_inputs": ["perturbation_split"],
                "inputs": {
                    "model": {
                        "stage_id": "train",
                        "artifact_name": keys.MODEL,
                    },
                    "test": stored_input(
                        "inputs/datasets/replogle_test/dataset.h5ad",
                        "inputs/datasets/replogle_test/current.pointer.yaml",
                        DataRole.TEST,
                    ),
                    "perturbation_split": stored_input(
                        "inputs/benchmarks/replogle/perturbations.json",
                        "inputs/benchmarks/replogle/perturbations.pointer.yaml",
                        DataRole.TEST,
                    ),
                },
                "config": {},
                "outputs": {
                    keys.PREDICTIONS: artifact(
                        f"{RUN_ROOT}/artifacts/eval/predictions/predictions.json",
                        "predictions.json",
                        "json_file",
                        DataRole.TEST,
                    )
                },
            }
        )

        self.assertIn(keys.PREDICTIONS, spec.outputs)
        duplicate = spec.model_dump(mode="json")
        duplicate["metric_ids"] = ["pearson_correlation", "pearson_correlation"]
        with self.assertRaisesRegex(ValidationError, "stage metric IDs must be unique"):
            EvaluateSpec.model_validate(duplicate)

    def test_predictions_may_use_a_project_defined_bundle_format(self) -> None:
        """Accept a prediction bundle with an exact project-owned loader path."""
        payload = {
            "kind": "eval",
            "implementation": stage_implementation_ref(
                "evaluation/predict.py", symbol="predict"
            ).model_dump(mode="json"),
            "config_type": config_type_ref("evaluate").model_dump(mode="json"),
            "eval_id": "structured_predictions",
            "metric_ids": ["accuracy"],
            "objective": {"metric_id": "accuracy", "direction": "max"},
            "split_inputs": ["test_split"],
            "inputs": {
                "model": {
                    "stage_id": "train",
                    "artifact_name": keys.MODEL,
                },
                "test": stored_input(
                    "inputs/datasets/test/data.bin",
                    "inputs/datasets/test/current.pointer.yaml",
                    DataRole.TEST,
                ),
                "test_split": stored_input(
                    "inputs/benchmarks/test/split.json",
                    "inputs/benchmarks/test/current.pointer.yaml",
                    DataRole.TEST,
                ),
            },
            "config": {},
            "outputs": {
                keys.PREDICTIONS: {
                    "kind": "bundle",
                    "path": (f"{RUN_ROOT}/artifacts/eval/predictions/bundle"),
                    "relative_path": "bundle",
                    "loader": artifact_loader_ref(
                        "custom_code/load_prediction_bundle.py"
                    ).model_dump(mode="json"),
                    "data_role": "test",
                }
            },
        }

        spec = EvaluateSpec.model_validate(payload)

        self.assertEqual(spec.outputs[keys.PREDICTIONS].kind, "bundle")

    def test_evaluation_inputs_use_role_specific_paths(self) -> None:
        """Verify that evaluation inputs use role specific paths."""
        payload = {
            "kind": "eval",
            "implementation": stage_implementation_ref(
                "project/evaluation/predict.py", symbol="predict"
            ).model_dump(mode="json"),
            "config_type": config_type_ref("evaluate").model_dump(mode="json"),
            "eval_id": "strand_predictions",
            "metric_ids": ["pearson_correlation"],
            "objective": {
                "metric_id": "pearson_correlation",
                "direction": "max",
            },
            "split_inputs": ["split"],
            "inputs": {
                "model": stored_input(
                    "inputs/priors/strand/parameters.safetensors",
                    "inputs/priors/strand/current.pointer.yaml",
                ),
                "test": stored_input(
                    "inputs/datasets/replogle_test/dataset.h5ad",
                    "inputs/datasets/replogle_test/current.pointer.yaml",
                    DataRole.TEST,
                ),
                "split": stored_input(
                    "inputs/benchmarks/replogle/split.json",
                    "inputs/benchmarks/replogle/split.pointer.yaml",
                    DataRole.TEST,
                ),
            },
            "config": {},
            "outputs": {
                keys.PREDICTIONS: artifact(
                    f"{RUN_ROOT}/artifacts/eval/predictions/predictions.json",
                    "predictions.json",
                    "json_file",
                    DataRole.TEST,
                )
            },
        }

        EvaluateSpec.model_validate(payload)

        payload["inputs"]["model"] = stored_input(
            "inputs/models/strand/parameters.safetensors",
            "inputs/models/strand/current.pointer.yaml",
        )
        payload["inputs"]["test"] = stored_input(
            "inputs/priors/replogle_test/dataset.h5ad",
            "inputs/priors/replogle_test/current.pointer.yaml",
            DataRole.TEST,
        )
        EvaluateSpec.model_validate(payload)

        payload["inputs"]["test"] = stored_input(
            "inputs/datasets/replogle_test/dataset.h5ad",
            "inputs/datasets/replogle_test/current.pointer.yaml",
            DataRole.TEST,
        )
        payload["inputs"]["split"] = stored_input(
            "inputs/datasets/replogle/split.json",
            "inputs/datasets/replogle/split.pointer.yaml",
            DataRole.TEST,
        )
        EvaluateSpec.model_validate(payload)

        payload["inputs"]["split"] = stored_input(
            "inputs/benchmarks/replogle/split.json",
            "inputs/benchmarks/replogle/split.pointer.yaml",
            DataRole.TEST,
        )
        payload["inputs"]["model"] = ExternalInputRef(
            source="inputs/raw/parameters.safetensors",
            data_role=DataRole.TRAIN,
        ).model_dump(mode="json")
        EvaluateSpec.model_validate(payload)

        payload["inputs"]["model"]["data_role"] = "test"
        with self.assertRaisesRegex(
            ValidationError,
            "external evaluation model data_role",
        ):
            EvaluateSpec.model_validate(payload)

    def test_evaluation_rejects_training_checkpoint_outputs(self) -> None:
        """Verify that evaluation rejects training checkpoint outputs."""
        payload = {
            "kind": "eval",
            "implementation": stage_implementation_ref(
                "project/evaluation/predict.py", symbol="predict"
            ).model_dump(mode="json"),
            "config_type": config_type_ref("evaluate").model_dump(mode="json"),
            "eval_id": "strand_predictions",
            "metric_ids": ["pearson_correlation"],
            "objective": {
                "metric_id": "pearson_correlation",
                "direction": "max",
            },
            "split_inputs": ["split"],
            "inputs": {
                "model": stored_input(
                    "inputs/models/strand/parameters.safetensors",
                    "inputs/models/strand/current.pointer.yaml",
                ),
                "test": stored_input(
                    "inputs/datasets/replogle_test/dataset.h5ad",
                    "inputs/datasets/replogle_test/current.pointer.yaml",
                    DataRole.TEST,
                ),
                "split": stored_input(
                    "inputs/benchmarks/replogle/split.json",
                    "inputs/benchmarks/replogle/split.pointer.yaml",
                    DataRole.TEST,
                ),
            },
            "config": {},
            "outputs": {
                keys.PREDICTIONS: artifact(
                    f"{RUN_ROOT}/artifacts/eval/predictions/predictions.json",
                    "predictions.json",
                    "json_file",
                    DataRole.TEST,
                ),
                keys.MODEL: artifact(
                    f"{RUN_ROOT}/artifacts/eval/model/parameters.safetensors",
                    "parameters.safetensors",
                    "parameters",
                    DataRole.TEST,
                ),
            },
        }

        spec = EvaluateSpec.model_validate(payload)
        self.assertIn(keys.MODEL, spec.outputs)


class ArtifactAndVariantTests(unittest.TestCase):
    """Verify artifact partition and variant-parameter invariants."""

    def test_bundle_requires_at_least_two_members(self) -> None:
        """Verify that bundle requires at least two members."""
        with self.assertRaises(ValidationError):
            ResolvedBundleArtifact.model_validate(
                {
                    "kind": "bundle",
                    "relative_path": "model",
                    "members": [
                        {
                            "relative_path": "config.json",
                            "file": {
                                "path": "artifacts/model/config.json",
                                "sha256": SHA_A,
                                "bytes": 10,
                            },
                        }
                    ],
                }
            )

    def test_bundle_member_paths_cannot_overlap(self) -> None:
        """Verify that bundle member paths cannot overlap."""
        with self.assertRaisesRegex(ValidationError, "must not overlap"):
            ResolvedBundleArtifact.model_validate(
                {
                    "kind": "bundle",
                    "relative_path": "model",
                    "members": [
                        {
                            "relative_path": "model",
                            "file": {
                                "path": "artifacts/model",
                                "sha256": SHA_A,
                                "bytes": 10,
                            },
                        },
                        {
                            "relative_path": "model/weights.bin",
                            "file": {
                                "path": "artifacts/model/weights.bin",
                                "sha256": SHA_B,
                                "bytes": 20,
                            },
                        },
                    ],
                }
            )

    def test_variant_stage_ids_are_unique(self) -> None:
        """Reject duplicate stage keys before a mapping can discard a binding."""
        raw = (
            b"experiment_id: e001_strand\nvariant_id: baseline\nlevels: {}\n"
            b"config_digests:\n  train: " + SHA_A.encode() + b"\n"
            b"  train: " + SHA_B.encode() + b"\n"
        )
        with self.assertRaisesRegex(ValueError, "duplicate YAML key"):
            parse_yaml_bytes(raw)

    def test_variant_allows_no_workspace_stage_configs(self) -> None:
        """Represent variants whose stages are entirely runner-owned."""
        variant = VariantSpec.model_validate(
            {
                "experiment_id": "e001_strand",
                "variant_id": "source_download",
                "levels": {},
                "config_digests": {},
            }
        )
        self.assertEqual(variant.config_digests, {})

    def test_variant_config_digest_binds_kind_and_nested_values(self) -> None:
        """Hash all config fields, independently of key order, including the kind."""
        left = config.TrainConfig.model_validate(
            {"epochs": 2, "nested": {"a": 1, "b": 2}}
        )
        right = config.TrainConfig.model_validate(
            {"nested": {"b": 2, "a": 1}, "epochs": 2}
        )
        digest = stage_config_sha256("train", left)
        self.assertEqual(digest, stage_config_sha256("train", right))
        self.assertNotEqual(digest, stage_config_sha256("build", right))
        self.assertNotEqual(
            digest, stage_config_sha256("train", right.model_copy(update={"epochs": 3}))
        )

    def test_variant_config_digest_uses_frozen_base_config(self) -> None:
        """Normalize custom serializers that omit base config defaults."""

        class Training(config.TrainConfig):
            epochs: int

            @model_serializer
            def serialize(self) -> dict[str, int]:
                """Serialize only the user-defined field."""
                return {"epochs": self.epochs}

        authored = Training(epochs=2)
        frozen = config.TrainConfig.model_validate(authored.model_dump(mode="json"))
        self.assertEqual(
            stage_config_sha256("train", authored),
            stage_config_sha256("train", frozen),
        )


class YAMLLoadingTests(unittest.TestCase):
    """Verify canonical examples and YAML parsing boundaries."""

    def test_safe_parser_rejects_object_construction(self) -> None:
        """Reject executable YAML tags with the native and Python parser backends."""
        with self.assertRaises(yaml.constructor.ConstructorError):
            parse_yaml_bytes(b"!!python/object/apply:builtins.eval ['1 + 1']\n")

    def test_safe_parser_rejects_duplicate_nested_and_merged_keys(self) -> None:
        """Preserve duplicate rejection after expanding YAML merge aliases."""
        for raw in (
            b"nested: {value: 1, value: 2}\n",
            b"base: &base {value: 1}\nnested: {<<: *base, value: 2}\n",
        ):
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(ValueError, "duplicate YAML key"):
                    parse_yaml_bytes(raw)

    def test_download_stage_fixture_loads(self) -> None:
        """Load the canonical download-stage parser fixture."""
        stage_path = (
            Path(__file__).parents[1] / "tests" / "data" / "download_stage.yaml"
        )

        stage = load_stage_spec(stage_path)

        self.assertEqual(stage.kind, "download")

    def test_stage_spec_loads_through_the_v4_union(self) -> None:
        """Verify that stage spec loads through the v4 union."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "train.spec.yaml"
            dumped = yaml.safe_dump(train_payload())
            assert isinstance(dumped, str)
            path.write_text(dumped, encoding="utf-8")

            loaded = load_stage_spec(path)

        self.assertIsInstance(loaded, TrainApplication)

    def test_duplicate_yaml_keys_are_rejected(self) -> None:
        """Verify that duplicate yaml keys are rejected."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "duplicate.yaml"
            path.write_text("kind: train\nkind: evaluate\n", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "duplicate YAML key"):
                load_stage_spec(path)

    def test_unhashable_yaml_keys_are_rejected_as_validation_errors(self) -> None:
        """Verify that unhashable yaml keys are rejected as validation errors."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "unhashable.yaml"
            path.write_text("? [kind, train]\n: invalid\n", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "mapping keys must be scalar"):
                load_stage_spec(path)


def test_external_inputs_are_local_only() -> None:
    """Keep external roots local and same-run selection artifact-named."""
    declared = ExternalInputRef(
        source="inputs/raw/dataset.bin",
        data_role=DataRole.TRAIN,
    )
    resolved = ResolvedExternalInputRef(
        source=declared.source,
        file=SnapshotFileRef(
            path=(f".viper/workspaces/{RUN_ID}/attempt-1/inputs/train/dataset.bin"),
            sha256=SHA_A,
            bytes=7,
        ),
        data_role=declared.data_role,
    )
    future = StageArtifactRef(stage_id="download", artifact_name="dataset")

    assert "path" not in ExternalInputRef.model_fields
    assert resolved.source == declared.source
    assert resolved.file.path.endswith("/inputs/train/dataset.bin")
    assert future.artifact_name == "dataset"
    assert "producer_artifact" not in StageArtifactRef.model_fields

    with pytest.raises(ValidationError, match="source"):
        ExternalInputRef.model_validate(
            {
                "kind": "external",
                "source": {"kind": "http", "url": "https://example.com/data"},
                "data_role": "train",
            }
        )


if __name__ == "__main__":
    unittest.main()


def test_stored_input_rejects_retired_shared_materialization() -> None:
    """A stored input cannot materialize into an unisolated declared path."""
    raw = stored_input("inputs/dataset.bin", "inputs/data/current.pointer.yaml")
    with pytest.raises(ValidationError, match="materialization"):
        StoredInputRef.model_validate({**raw, "materialization": "declared_path"})
    assert StoredInputRef.model_validate(raw).materialization == "attempt_workspace"


def test_stage_reuse_models_form_valid_completion_union() -> None:
    """Bind reuse permission, canonical inputs, and remapped file identity."""
    args = _bound_key_arguments()
    key = build_stage_reuse_key(**args)
    assert len(stage_reuse_key_sha256(key)) == 64
    assert key.inputs == args["inputs"]

    source_file = SnapshotFileRef(path="old/model.bin", sha256=SHA_A, bytes=7)
    target = SnapshotFileRef(path="new/model.bin", sha256=SHA_A, bytes=7)
    assert (
        ReusedStageFile(
            artifact_name="model",
            source=source_file,
            target=target,
        ).target
        == target
    )
    with pytest.raises(ValidationError, match="digests must match"):
        ReusedStageFile(
            artifact_name="model",
            source=source_file,
            target=target.model_copy(update={"sha256": SHA_B}),
        )


def test_stage_reuse_default_and_explicit_opt_out_roundtrip() -> None:
    """Default omitted reuse to verified and preserve a recorded recompute policy."""
    payload = train_payload()
    selected = TrainApplication.model_validate(payload)
    assert selected.reuse == "verified"
    reuse_schema = ComputationApplication.model_json_schema()["properties"]["reuse"]
    assert reuse_schema["default"] == "verified"
    assert reuse_schema["description"]

    payload["reuse"] = "never"
    recomputed = TrainApplication.model_validate(payload)
    assert recomputed.reuse == "never"
    assert (
        TrainApplication.model_validate_json(recomputed.model_dump_json()) == recomputed
    )


def test_artifact_loader_wraps_malformed_worker_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retain the loader's invalid-result error for malformed worker bytes."""
    result = tmp_path / "result.json"
    context = artifact_loaders.ArtifactLoaderWorkerContext(
        workspace_root=tmp_path,
        loader=artifact_loader_ref("project/loaders/parameters.py"),
        loader_path=tmp_path / "loader.py",
        artifact_name="model",
        members=(),
        run=RunPlan.model_validate(run_payload()),
        result_path=result,
    )

    def malformed_result(request) -> None:
        """Simulate a worker that returns a malformed JSON document."""
        result.write_text("{", encoding="utf-8")

    monkeypatch.setattr(artifact_loaders, "execute_worker", malformed_result)
    with pytest.raises(
        artifact_loaders.ArtifactLoaderError, match="wrote an invalid result"
    ):
        artifact_loaders.execute_artifact_loader(tmp_path, context)


def test_canonical_document_digest_keeps_unicode_and_null_policies() -> None:
    """Hash sorted UTF-8 JSON, retaining nulls inside plain mappings."""

    class Inner(BaseModel):
        label: str
        absent: str | None = None

    class Document(BaseModel):
        absent: str | None = None
        inner: Inner
        mapping: dict[str, str | None]

    document = Document(inner=Inner(label="é"), mapping={"z": None, "a": "雪"})
    complete = (
        '{"absent":null,"inner":{"absent":null,"label":"é"},'
        '"mapping":{"a":"雪","z":null}}'
    )
    semantic = '{"inner":{"label":"é"},"mapping":{"a":"雪","z":null}}'
    for candidate in (
        document,
        Document(inner=document.inner, mapping={"a": "雪", "z": None}),
    ):
        assert (
            document_digest(candidate)
            == hashlib.sha256(complete.encode("utf-8")).hexdigest()
        )
        assert (
            semantic_document_digest(candidate)
            == hashlib.sha256(semantic.encode("utf-8")).hexdigest()
        )


def test_stage_context_digest_ignores_absent_schema_extensions() -> None:
    """Keep old invocation digests valid when optional fields are added."""
    binding = StageContextBinding(
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
        attempt_id=1,
        stage_id="train",
        config_type=config_type_ref("train"),
        config_digest=SHA_A,
        inputs={"training_dataset": "inputs/dataset.bin"},
        outputs={"model": "artifacts/model.bin"},
        metric_ids=(),
        numpy_generator_names=(),
    )
    legacy = binding.model_dump(mode="json")
    assert "jax_key_names" not in legacy
    config_reference = legacy["config_type"]
    assert isinstance(config_reference, dict)
    config_reference.pop("definition_sha256", None)
    config_reference.pop("schema_sha256", None)
    raw = json.dumps(legacy, separators=(",", ":"), sort_keys=True).encode("utf-8")

    assert semantic_document_digest(binding) == hashlib.sha256(raw).hexdigest()
    with pytest.raises(ValidationError, match="schema_version"):
        StageContextBinding.model_validate(
            {**binding.model_dump(mode="json"), "schema_version": 2}
        )


class _BoundKeyArguments(TypedDict):
    """Type the mutable arguments used in bound-key metamorphic tests."""

    stage_id: str
    stage: TrainApplication
    inputs: tuple[ReuseInputIdentity, ...]
    seed: int
    env: GCEEnvironmentSpec
    reproducibility: ReproducibilitySpec
    metrics: dict[str, MetricSpec]
    lockfile: ResolvedFileRef[GitFileRef] | None


def _bound_key_arguments() -> _BoundKeyArguments:
    """Build one complete synthetic scientific binding."""
    stage = TrainApplication.model_validate(train_payload())
    metric = metric_spec("training_loss", "training")
    env = GCEEnvironmentSpec.model_validate(environment())
    return {
        "stage_id": "train",
        "stage": stage,
        "inputs": (
            ReuseInputIdentity(
                input_name="training_dataset",
                data_role=DataRole.TRAIN,
                files=(ReuseFileIdentity(sha256=SHA_A, bytes=7),),
            ),
        ),
        "seed": 42,
        "env": env,
        "reproducibility": ReproducibilitySpec.model_validate(reproducibility()),
        "metrics": {metric.metric_id: metric},
        "lockfile": ResolvedFileRef[GitFileRef](
            sha256=SHA_A, bytes=7, stored_at=env.lockfile
        ),
    }


def test_reuse_key_excludes_retired_startup_protocol() -> None:
    """Reject keys that could have omitted native BLAS controls."""
    key = build_stage_reuse_key(**_bound_key_arguments())
    assert key.schema_version == 6
    with pytest.raises(ValidationError):
        type(key).model_validate(dict(key.model_dump(), schema_version=5))
    with pytest.raises(ValidationError):
        type(key).model_validate(dict(key.model_dump(), policy_version=1))


def test_bound_computation_identity_ignores_execution_identifiers() -> None:
    """Keep physical and producer addresses outside the scientific digest."""
    args = _bound_key_arguments()
    original = build_stage_reuse_key(**args)
    stage = args["stage"].model_dump(mode="json")
    moved_pointer = args.copy()
    stored = stage["inputs"]["training_dataset"]
    stored["pointer"]["stored_at"]["commit"] = "b" * 40
    stored["path"] = "inputs/renamed/elsewhere.bin"
    moved_pointer["stage"] = TrainApplication.model_validate(stage)
    assert build_stage_reuse_key(**moved_pointer) == original
    for output in stage["outputs"].values():
        output["path"] = output["path"].replace(
            RUN_ROOT + "/artifacts/train/",
            RUN_ROOT.replace(RUN_ID, "other_run") + "/artifacts/renamed/",
        )
    stage["reuse"] = "never"
    stage["inputs"]["training_dataset"] = {
        "stage_id": "other_producer",
        "artifact_name": "dataset",
    }
    stage["input_roots"] = "download"
    lockfile = args["lockfile"]
    assert lockfile is not None
    moved_lockfile = lockfile.stored_at.model_copy(
        update={"commit": "b" * 40, "path": "other/environment.yml"}
    )
    moved_env = args["env"].model_copy(update={"lockfile": moved_lockfile})
    stage["env"] = moved_env.model_dump(mode="json")
    moved_args = args.copy()
    moved_args["stage_id"] = "renamed"
    moved_args["stage"] = TrainApplication.model_validate(stage)
    moved_args["env"] = moved_env
    moved_args["lockfile"] = lockfile.model_copy(update={"stored_at": moved_lockfile})
    moved = build_stage_reuse_key(**moved_args)
    assert moved.schema_version == 6
    assert bound_computation_sha256(moved) == bound_computation_sha256(original)
    # Catalog reuse remains scoped to the stage name for receipt ownership.
    assert stage_reuse_key_sha256(moved) != stage_reuse_key_sha256(original)
    assert StageReuseKey.model_validate_json(original.model_dump_json()) == original
    for version in (1, 2, 3, 4):
        with pytest.raises(ValidationError, match="schema_version"):
            StageReuseKey.model_validate(
                {**original.model_dump(mode="json"), "schema_version": version}
            )


@pytest.mark.parametrize(
    "field",
    [
        "input",
        "structure",
        "role",
        "config",
        "file_access",
        "implementation",
        "dependency",
        "output",
        "seed",
        "environment",
        "lockfile",
        "controls",
        "jax_keys",
        "metric",
    ],
)
def test_bound_computation_identity_rejects_changed_argument(field: str) -> None:
    """Make every declared scientific argument influence the digest."""
    args = _bound_key_arguments()
    original = bound_computation_sha256(build_stage_reuse_key(**args))
    stage = args["stage"].model_dump(mode="json")
    if field in ("input", "structure"):
        selected = args["inputs"][0]
        changes = (
            {"sha256": SHA_B} if field == "input" else {"relative_path": "other.h5ad"}
        )
        args["inputs"] = (
            selected.model_copy(
                update={"files": (selected.files[0].model_copy(update=changes),)}
            ),
        )
    elif field == "role":
        args["inputs"] = (
            args["inputs"][0].model_copy(update={"data_role": DataRole.TUNE}),
        )
    elif field == "config":
        stage["config"]["epochs"] += 1
    elif field == "file_access":
        stage["file_access"] = "declared"
    elif field == "implementation":
        stage["implementation"]["sha256"] = SHA_B
    elif field == "dependency":
        stage["implementation"]["dependencies"] = [
            {"sha256": SHA_B, "bytes": 1, "path": "project/helper.py"}
        ]
    elif field == "output":
        output = stage["outputs"]["model"]
        output["path"] = output["path"].replace(output["relative_path"], "other.bin")
        output["relative_path"] = "other.bin"
    elif field == "seed":
        args["seed"] += 1
    elif field == "environment":
        args["env"] = args["env"].model_copy(update={"machine_type": "n2-standard-16"})
    elif field == "lockfile":
        lockfile = args["lockfile"]
        assert lockfile is not None
        args["lockfile"] = lockfile.model_copy(update={"sha256": SHA_B})
    elif field == "controls":
        controls = args["reproducibility"].model_dump(mode="json")
        controls["parallelism"]["torch_intraop_threads"] += 1
        args["reproducibility"] = ReproducibilitySpec.model_validate(controls)
    elif field == "jax_keys":
        args["reproducibility"] = args["reproducibility"].model_copy(
            update={"jax_keys": {"training": "threefry2x32"}}
        )
    elif field == "metric":
        metric = args["metrics"]["training_loss"]
        args["metrics"] = {
            "training_loss": metric.model_copy(
                update={
                    "implementation": metric.implementation.model_copy(
                        update={"sha256": SHA_B}
                    )
                }
            )
        }
    args["stage"] = TrainApplication.model_validate(stage)
    assert bound_computation_sha256(build_stage_reuse_key(**args)) != original


def test_bound_computation_requires_complete_inputs_and_lockfile() -> None:
    """Do not bind incomplete or unverified arguments."""
    args = _bound_key_arguments()
    incomplete = args.copy()
    incomplete["inputs"] = ()
    with pytest.raises(ValueError, match="every declared input once"):
        build_stage_reuse_key(**incomplete)
    with pytest.raises(ValidationError, match="bundle identity requires named members"):
        ReuseInputIdentity(
            input_name="training_dataset",
            data_role=DataRole.TRAIN,
            files=(
                args["inputs"][0].files[0],
                ReuseFileIdentity(relative_path="other.bin", sha256=SHA_B, bytes=7),
            ),
        )
    args["lockfile"] = None
    with pytest.raises(ValueError, match="verified lockfile identity"):
        build_stage_reuse_key(**args)


@pytest.mark.parametrize("field,changed", (("sha256", SHA_B), ("bytes", 19)))
def test_bound_computation_includes_workspace_config_file(
    field: str, changed: str | int
) -> None:
    """Keep config file bytes in the key even with identical class and schema."""
    args = _bound_key_arguments()
    stage = args["stage"].model_dump(mode="json")
    stage["config_type"].update(
        definition_sha256=SHA_A, schema_sha256=SHA_A, owner="workspace"
    )
    args["stage"] = TrainApplication.model_validate(stage)
    original = build_stage_reuse_key(**args)
    stage["config_type"][field] = changed
    args["stage"] = TrainApplication.model_validate(stage)
    assert build_stage_reuse_key(**args) != original


@pytest.mark.parametrize(
    "paths,match",
    [
        (("a", "a"), "unique"),
        (("b", "a"), "canonical path order"),
        (("a", "a/b"), "overlap"),
    ],
)
def test_reuse_identity_rejects_noncanonical_members(
    paths: tuple[str, ...], match: str
) -> None:
    """Apply the same canonical path rules to named reuse members as bundles."""
    with pytest.raises(ValidationError, match=match):
        ReuseInputIdentity(
            input_name="data",
            data_role=DataRole.TRAIN,
            files=tuple(
                ReuseFileIdentity(relative_path=path, sha256=SHA_A, bytes=1)
                for path in paths
            ),
        )


def test_named_single_member_differs_from_unnamed_blob() -> None:
    """Distinguish a single named tree member from an unnamed file value."""
    member = ReuseFileIdentity(relative_path="one.bin", sha256=SHA_A, bytes=1)
    named = ReuseInputIdentity(
        input_name="data", data_role=DataRole.TRAIN, files=(member,)
    )
    unnamed = named.model_copy(
        update={"files": (member.model_copy(update={"relative_path": None}),)}
    )
    assert named != unnamed


@pytest.mark.parametrize(
    ("remote", "canonical"),
    (
        ("git@github.com:owner/repo.git", "https://github.com/owner/repo"),
        ("ssh://git@github.com/owner/repo.git", "https://github.com/owner/repo"),
        ("ssh://git@GITHUB.COM:22/owner/repo.git", "https://github.com/owner/repo"),
        (
            "git@gitlab.com:group/subgroup/repo.git",
            "https://gitlab.com/group/subgroup/repo",
        ),
        ("ssh://git@bitbucket.org/team/repo.git", "https://bitbucket.org/team/repo"),
    ),
)
def test_git_source_accepts_supported_ssh_identities(
    remote: str, canonical: str
) -> None:
    """Freeze an HTTPS source identity and match both supported remote spellings."""
    source = GitSource.model_validate({"repository": remote, "commit": "a" * 40})
    assert str(source.repository) == canonical
    policy = VerificationPolicy(frozenset({remote}))
    assert policy.permits_source(source.repository)
    assert policy.permits_source(canonical + ".git")
    assert not policy.permits_source(canonical + "-other")
    assert not policy.permits_source(canonical.replace("https://", "http://"))
    assert not policy.permits_source(canonical.replace("/repo", "/Repo"))
    assert not policy.permits_source(canonical.replace("https://", "https://other."))


@pytest.mark.parametrize(
    "remote",
    (
        "git@unknown.example:owner/repo.git",
        "ssh://git@github.com:2222/owner/repo.git",
        "ssh://other@github.com/owner/repo.git",
        "ssh://git@github.com/owner/../repo.git",
        "git@github.com:/owner/repo.git",
        "git@github.com:owner/repo.git?other",
        "git@github.com:owner/repo.git#other",
        "ssh://git:secret@github.com/owner/repo.git",
        "ssh://git@github.com/owner/re\tpo.git",
        "git@github.com:owner/repo.git.git",
        "file:///owner/repo.git",
    ),
)
def test_git_source_rejects_ambiguous_ssh_identities(remote: str) -> None:
    """Keep unsupported transports distinct rather than infer authority."""
    with pytest.raises(ValidationError):
        GitSource.model_validate({"repository": remote, "commit": "a" * 40})
    assert not VerificationPolicy(
        frozenset({"https://github.com/owner/repo"})
    ).permits_source(remote)


def test_existing_git_reference_keeps_serialized_repository_identity() -> None:
    """Preserve previously frozen HTTPS coordinates, including their suffix."""
    payload = {
        "kind": "git",
        "repository": "https://github.com/owner/repo.git",
        "commit": "a" * 40,
        "path": "record.txt",
    }
    reference = GitFileRef.model_validate(payload)
    assert reference.model_dump(mode="json") == payload
    assert VerificationPolicy(
        frozenset({"git@github.com:owner/repo.git"})
    ).permits_source(reference.repository)


def test_document_role_is_part_of_the_slot() -> None:
    """Even byte-identical files in different roles must remain distinguishable."""
    raw = dict(
        stored_at=GitFileRef(
            repository=REPOSITORY, commit=GIT_COMMIT, path="plan.yaml"
        ),
        sha256=SHA_B,
        bytes=7,
    )
    plan = PlanFile.model_validate(raw)
    assert PlanFile.from_file(ResolvedFileRef.model_validate(raw)) == plan
    with pytest.raises(ValidationError):
        RunFile.from_file(plan)
    assert ReferenceDocument.model_validate(plan.model_dump()).kind == "run_spec"
    with pytest.raises(ValueError):
        RunFile.model_validate(plan.model_dump())
    with pytest.raises(ValueError):
        ReferenceDocument.model_validate(raw)


@pytest.mark.parametrize("path,size", [("src/helper.txt", 1), ("src/helper.py", 0)])
def test_snapshot_member_needs_nonempty_python_source(path: str, size: int) -> None:
    """A valid snapshot member may still fail callable admission."""
    item = SnapshotFileRef(path=path, sha256=SHA_B, bytes=size)
    with pytest.raises(ValidationError, match="Python"):
        StageImplementationRef(
            path="src/build.py",
            symbol="build",
            sha256=SHA_A,
            bytes=1,
            dependencies=(item,),
        )
