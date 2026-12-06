"""Inspect a complete run plan on its selected execution host."""

from __future__ import annotations

import os
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

import viper._subprocess as subprocess

from ._config.validation import config_type_path, instantiate_config
from ._framework import jax_module, torch_runtime
from ._source import RunFetcher
from ._verification.storage import RecordResolver
from ._verified_cache import verify_resolved_file_bytes
from .artifact_loaders import verify_artifact_loader_bytes
from .artifact_values import ArtifactPointer
from .evidence import StorageFetcher, VerificationError
from .http import WorkspaceHttpImplementationSpec, resolve_http, validate_request_policy
from .ids import InputName, StageId
from .inputs import StoredInputRef, pointer_location
from .metrics import validate_metric_definition
from .references import ResolvedArtifactPointerRef, RunPlanRef
from .repository import read_source, require_source_history
from .runs import RunPlan
from .runtime import (
    GCEEnvSpec,
    GCEHostContext,
    JaxReproducibilitySpec,
    ReproducibilitySpec,
    observe_gce_execution,
    observe_python_env,
    select_cuda_device,
)
from .serialization import parse_yaml_bytes
from .stages import (
    ComputationApplication,
    DownloadApplication,
    StageApplicationUnion,
    validate_stage_definition,
    verify_stage_dependency_bytes,
    verify_stage_implementation_bytes,
)
from .storage import ArtifactStore
from .verification import (
    VerificationSession,
    verify_producer_artifact,
    verify_stored_input_selections,
)
from .workspace import checked_plan_reference, checked_stage_document, workspace_policy

PreflightStatus = Literal["pass", "warning", "failure"]
PreflightCheckCode = Literal[
    "artifact.loader",
    "env.gce",
    "env.python",
    "http.credentials",
    "http.request",
    "http.implementation",
    "input.future",
    "input.stored",
    "metric.implementation",
    "config_type.identity",
    "config_type.validation",
    "plan.document",
    "plan.git_identity",
    "plan.records",
    "plan.relationships",
    "source.repository",
    "stage.callable",
    "stage.document",
    "stage.identity",
    "stage.implementation",
    "startup.compute",
    "startup.distributed",
]


class PreflightCheck(BaseModel):
    """Report one plan or host check and its exact target."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: PreflightCheckCode
    status: PreflightStatus
    target: str
    message: str


class PreflightReport(BaseModel):
    """Report whether a run plan is valid and its host is ready to execute it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str | None
    checks: tuple[PreflightCheck, ...]

    @property
    def ready(self) -> bool:
        """Return whether every blocking check passed."""
        return all(check.status != "failure" for check in self.checks)


@contextmanager
def _check(
    checks: list[PreflightCheck], code: PreflightCheckCode, target: str
) -> Generator[None]:
    """Record a check's actionable failure while allowing independent checks to run."""
    try:
        yield
    except (
        OSError,
        RuntimeError,
        ValueError,
        yaml.YAMLError,
        subprocess.CalledProcessError,
    ) as error:
        checks.append(
            PreflightCheck(
                code=code, status="failure", target=target, message=str(error)
            )
        )
    else:
        checks.append(
            PreflightCheck(
                code=code, status="pass", target=target, message="check passed"
            )
        )


def _git_bytes(repository_root: Path, commit: str, path: str) -> bytes:
    """Read one exact file from the selected local Git commit."""
    return subprocess.run(
        ("git", "-C", str(repository_root), "show", f"{commit}:{path}"),
        check=True,
        capture_output=True,
    ).stdout


def preflight_plan(
    repository_root: Path,
    run_spec_path: Path,
    *,
    plan: RunPlanRef | None = None,
    fetcher: StorageFetcher | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> PreflightReport:
    """Verify the frozen graph, then probe its host and approved workspace code."""
    root = repository_root.resolve()
    checks: list[PreflightCheck] = []
    run = None
    run_raw = b""
    with _check(checks, "plan.document", run_spec_path.as_posix()):
        run_raw = run_spec_path.read_bytes()
        run = RunPlan.model_validate(parse_yaml_bytes(run_raw))
    if run is None:
        return PreflightReport(run_id=None, checks=tuple(checks))

    documents: dict[StageId, StageApplicationUnion] = {}
    for reference in run.stages:
        with _check(checks, "stage.document", reference.stage_id):
            documents[reference.stage_id] = checked_stage_document(
                reference, (root / reference.spec).read_bytes()
            )

    session = None
    verified = None
    with _check(checks, "plan.git_identity", run_spec_path.as_posix()):
        origin = read_source(root)
        require_source_history(root, run.source)
        if fetcher is None:
            fetcher = RunFetcher(root, ArtifactStore(root), str(origin.repository))
        plan = checked_plan_reference(
            root, run_spec_path, run, run_raw, origin, plan=plan, fetcher=fetcher
        )
        session = VerificationSession(
            workspace_policy(origin, trusted_source_repositories),
            RecordResolver(fetcher),
        )
    if session is not None and plan is not None:
        with _check(checks, "plan.records", run.run_id):
            for stage in documents.values():
                if isinstance(stage, ComputationApplication):
                    verify_stage_implementation_bytes(
                        stage.implementation,
                        (root / stage.implementation.path).read_bytes(),
                    )
                    for dependency in stage.implementation.dependencies:
                        verify_stage_dependency_bytes(root, dependency)
            verified = session.verify_plan(plan)

    active_python_env = observe_python_env()
    for stage_id, stage in documents.items():
        environment = stage.env or run.env
        with _check(checks, "env.python", stage_id):
            if active_python_env != environment.python_env:
                raise ValueError("installed Python env differs from the frozen plan")
        if isinstance(environment, GCEEnvSpec):
            with _check(checks, "env.gce", stage_id):
                host = observe_gce_execution(
                    environment.compute, run.reproducibility
                ).host
                if (
                    not isinstance(host, GCEHostContext)
                    or host.provisioning != environment.provisioning
                    or host.machine_type != environment.machine_type
                ):
                    raise ValueError("active GCE host differs from the frozen env")
        with _check(checks, "startup.distributed", stage_id):
            if environment.compute.kind == "cuda" and environment.compute.count > 1:
                raise ValueError("VIPER supports one CUDA device per stage")
        with _check(checks, "startup.compute", stage_id):
            if isinstance(run.reproducibility, JaxReproducibilitySpec):
                jax_module()
            elif isinstance(run.reproducibility, ReproducibilitySpec):
                torch_runtime()
            if environment.compute.kind == "cuda" and environment.compute.count == 1:
                select_cuda_device(environment.compute.model, run.reproducibility)

        if verified is None or session is None or fetcher is None:
            continue
        with _check(checks, "artifact.loader", stage_id):
            for artifact in stage.outputs.values():
                loader = artifact.loader
                raw = (root / loader.path).read_bytes()
                verify_artifact_loader_bytes(loader, raw)
                if raw != _git_bytes(root, run.source.commit, loader.path):
                    raise ValueError(
                        f"artifact loader {loader.path!r} differs from Git"
                    )

        if isinstance(stage, ComputationApplication):
            config_ready = False
            with _check(checks, "config_type.validation", stage_id):
                instantiate_config(
                    config_type_path(root, stage.config_type),
                    stage.config_type,
                    stage.config,
                    type(stage.config),
                    import_root=root,
                )
                config_ready = True
            if config_ready:
                with _check(checks, "stage.callable", stage_id):
                    validate_stage_definition(root, stage)
            with _check(checks, "input.stored", stage_id):
                pointers: dict[InputName, ArtifactPointer] = {}
                for name, input_ref in stage.inputs.items():
                    if not isinstance(input_ref, StoredInputRef):
                        continue
                    raw = fetcher(pointer_location(input_ref.pointer))
                    if isinstance(input_ref.pointer, ResolvedArtifactPointerRef):
                        raw = verify_resolved_file_bytes(input_ref.pointer, raw)
                    pointer = ArtifactPointer.model_validate(parse_yaml_bytes(raw))
                    producer = session.verify_producer(pointer.run)
                    repository = producer.plan.run.source.repository
                    if not session.policy.permits_source(repository):
                        raise VerificationError(
                            f"artifact loader requires explicit trust for {repository}"
                        )
                    verify_producer_artifact(
                        pointer,
                        verified_run=producer,
                        policy=session.policy,
                        expected_data_role=input_ref.data_role,
                        materialization_path=None,
                        fetcher=fetcher,
                        session=session,
                    )
                    pointers[name] = pointer
                verify_stored_input_selections(stage_id, stage, pointers)

        if isinstance(stage, DownloadApplication):
            with _check(checks, "http.request", stage_id):
                for request in stage.inputs.values():
                    validate_request_policy(request, stage.policy)
            with _check(checks, "http.credentials", stage_id):
                for request in stage.inputs.values():
                    if request.credentials is not None and not os.environ.get(
                        request.credentials.variable
                    ):
                        raise ValueError(
                            f"HTTP credential {request.credentials.variable!r} "
                            "is unavailable"
                        )
            with _check(checks, "http.implementation", stage_id):
                if isinstance(stage.http, WorkspaceHttpImplementationSpec):
                    for dependency in (
                        stage.http.implementation,
                        stage.http.config_type,
                    ):
                        if (root / dependency.path).read_bytes() != _git_bytes(
                            root, run.source.commit, dependency.path
                        ):
                            raise ValueError(
                                f"HTTP source {dependency.path!r} differs from Git"
                            )
                resolve_http(root, stage.http)

    if verified is not None:
        with _check(checks, "metric.implementation", run.run_id):
            selected = {
                metric_id
                for stage in documents.values()
                for metric_id in stage.metric_ids
            }
            for metric in verified.experiment.metrics:
                if metric.metric_id in selected:
                    validate_metric_definition(root, metric)
    return PreflightReport(run_id=run.run_id, checks=tuple(checks))
