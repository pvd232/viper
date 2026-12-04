"""Validate verified artifact representations through workspace-owned loaders."""

from __future__ import annotations

import importlib.util
import os
import sys
from contextlib import nullcontext
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, model_validator

from . import keys
from ._schema import ArtifactName
from .references import CallableRef, mismatch
from .resume import ResumeState, resume_state_load_context
from .runs import RunPlan
from .runtime import JaxReproducibilitySpec, ReproducibilitySpec
from .worker import ExecutionPolicy, WorkerRequest, execute_worker, worker_python_path


class ArtifactLoaderError(RuntimeError):
    """Raised when an artifact loader cannot be verified, run, or validate its file."""


class ArtifactLoaderWorkerContext(BaseModel):
    """Supply one verified artifact representation to its selected loader."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    workspace_root: Path
    loader: CallableRef
    loader_path: Path
    artifact_name: ArtifactName
    artifact_path: Path
    run: RunPlan
    result_path: Path

    @model_validator(mode="after")
    def validate_paths(self) -> ArtifactLoaderWorkerContext:
        """Keep every worker path beneath its disposable workspace."""
        root = self.workspace_root.resolve()
        for path in (self.loader_path, self.artifact_path, self.result_path):
            if not path.resolve().is_relative_to(root):
                raise ValueError("artifact loader path escapes its workspace")
        return self


class ArtifactValidationResult(BaseModel):
    """Name the strongest guarantee established for one loaded artifact."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    guarantee: Literal["artifact.loadability", "artifact.semantic.resume_state"]


class ArtifactLoaderWorkerResult(BaseModel):
    """Return either one artifact guarantee or one worker failure message."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    validation: ArtifactValidationResult | None = None
    error: str | None = None

    @model_validator(mode="after")
    def validate_outcome(self) -> ArtifactLoaderWorkerResult:
        """Require exactly one successful validation or failure message."""
        if (self.validation is None) == (self.error is None):
            raise ValueError("artifact loader result requires one outcome")
        return self


def verify_artifact_loader_bytes(reference: CallableRef, raw: bytes) -> None:
    """Compare loader bytes with their frozen byte count and SHA-256."""
    if difference := mismatch(raw, reference.bytes, reference.sha256):
        raise ArtifactLoaderError(f"artifact.loader: loader {difference[0]} differs")


def _load_artifact_value(context: ArtifactLoaderWorkerContext) -> object:
    """Load one exact top-level callable and invoke it on the artifact path."""
    raw = context.loader_path.read_bytes()
    verify_artifact_loader_bytes(context.loader, raw)
    module_name = f"_viper_artifact_loader_{context.loader.sha256}"
    module_spec = importlib.util.spec_from_file_location(
        module_name,
        context.loader_path,
    )
    if module_spec is None or module_spec.loader is None:
        raise ArtifactLoaderError("artifact.loader: loader module could not be loaded")
    module = importlib.util.module_from_spec(module_spec)
    sys.modules[module_name] = module
    try:
        module_spec.loader.exec_module(module)
    except Exception as exc:
        raise ArtifactLoaderError("artifact.loader: loader import failed") from exc
    load = getattr(module, context.loader.symbol, None)
    if not callable(load):
        raise ArtifactLoaderError(
            f"artifact.loader: symbol {context.loader.symbol!r} is not callable"
        )
    try:
        return load(context.artifact_path)
    except Exception as exc:
        raise ArtifactLoaderError(
            "artifact.loadability: loader invocation failed"
        ) from exc


def _validate_resume_state(
    value: object, settings: ReproducibilitySpec | JaxReproducibilitySpec
) -> None:
    """Validate one loaded resume state against its run-wide controls."""
    try:
        resume_state = ResumeState.model_validate(value)
    except ValueError as exc:
        raise ArtifactLoaderError(
            "artifact.semantic.resume_state: loaded value is invalid"
        ) from exc

    if isinstance(settings, ReproducibilitySpec):
        if (
            resume_state.dataloader is None
            or resume_state.dataloader.configuration != settings.parallelism.dataloader
        ):
            raise ArtifactLoaderError(
                "artifact.semantic.resume_state: DataLoader configuration differs"
            )
    elif (
        resume_state.data_state is None
        or resume_state.main_process_rng.torch_cpu is not None
    ):
        raise ArtifactLoaderError(
            "artifact.semantic.resume_state: JAX requires application data state "
            "and no Torch RNG"
        )

    expected_numpy = settings.numpy_randomness
    saved_numpy = resume_state.main_process_rng.numpy
    if set(saved_numpy.generators) != set(expected_numpy.generators):
        raise ArtifactLoaderError(
            "artifact.semantic.resume_state: NumPy generator names differ"
        )
    if (saved_numpy.legacy_global is not None) != expected_numpy.capture_legacy_global:
        raise ArtifactLoaderError(
            "artifact.semantic.resume_state: legacy NumPy state differs"
        )
    if {
        name: key.implementation
        for name, key in resume_state.main_process_rng.jax_keys.items()
    } != settings.jax_keys:
        raise ArtifactLoaderError("artifact.semantic.resume_state: JAX keys differ")


def validate_artifact_context(
    context: ArtifactLoaderWorkerContext,
) -> ArtifactValidationResult:
    """Invoke one loader and apply the reserved validator when applicable."""
    if context.artifact_name == keys.Train.RESUME_STATE:
        settings = context.run.reproducibility
        if not isinstance(settings, (ReproducibilitySpec, JaxReproducibilitySpec)):
            raise ArtifactLoaderError(
                "NumPy training requires a separate exact-resume contract"
            )
        with (
            resume_state_load_context()
            if isinstance(settings, ReproducibilitySpec)
            else nullcontext()
        ):
            value = _load_artifact_value(context)
        _validate_resume_state(value, settings)
        return ArtifactValidationResult(guarantee="artifact.semantic.resume_state")
    _load_artifact_value(context)
    return ArtifactValidationResult(guarantee="artifact.loadability")


def execute_artifact_loader(
    workspace_root: Path,
    context: ArtifactLoaderWorkerContext,
    *,
    timeout_seconds: float | None = None,
) -> ArtifactValidationResult:
    """Invoke one artifact loader in a dedicated trusted-local worker."""
    root = workspace_root.resolve()
    python_path = worker_python_path(os.environ.get("PYTHONPATH"))
    context.result_path.unlink(missing_ok=True)
    context.result_path.parent.mkdir(parents=True, exist_ok=True)
    context_path = context.result_path.with_name("context.json")
    context_path.write_text(context.model_dump_json(), encoding="utf-8")
    try:
        execute_worker(
            WorkerRequest(
                workspace_root=root,
                working_directory=root,
                context_path=context_path,
                command=(sys.executable, "-m", "viper._workers.artifacts"),
                environment={"PYTHONPATH": python_path},
                policy=ExecutionPolicy(timeout_seconds=timeout_seconds),
            )
        )
    except Exception as exc:
        raise ArtifactLoaderError("artifact loader worker failed") from exc
    if not context.result_path.is_file():
        raise ArtifactLoaderError("artifact loader worker wrote no result")
    try:
        result = ArtifactLoaderWorkerResult.model_validate_json(
            context.result_path.read_text(encoding="utf-8")
        )
    except (OSError, ValueError) as exc:
        raise ArtifactLoaderError(
            "artifact loader worker wrote an invalid result"
        ) from exc
    if result.error is not None:
        raise ArtifactLoaderError(result.error)
    return cast(ArtifactValidationResult, result.validation)


def materialized_loader_context(
    root: Path,
    loader: CallableRef,
    artifact_name: ArtifactName,
    artifact_path: Path,
    run: RunPlan,
) -> ArtifactLoaderWorkerContext:
    """Construct the bounded worker context used by verifier materialization."""
    return ArtifactLoaderWorkerContext(
        workspace_root=root,
        loader=loader,
        loader_path=root / loader.path,
        artifact_name=artifact_name,
        artifact_path=artifact_path,
        run=run,
        result_path=root / ".viper" / "artifact-loader-result.json",
    )
