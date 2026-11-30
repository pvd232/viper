"""Inspect a complete run plan on its selected execution host."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

import viper._subprocess as subprocess

from ._config.validation import (
    ConfigValidationError,
    config_type_path,
    validate_stage_config,
    verify_config_type_bytes,
)
from ._source import RunFetcher
from ._verification.plan import (
    future_output,
    verify_benchmark_spec,
    verify_experiment_and_variant,
    verify_run_plan_relationships,
)
from ._verification.storage import RecordResolver
from ._verified_cache import verify_resolved_file_bytes
from .artifact_values import ArtifactPointer
from .evidence import StorageFetcher, VerificationError
from .http import (
    HttpRetrievalError,
    WorkspaceHttpImplementationSpec,
    resolve_http,
    validate_request_policy,
)
from .ids import InputName, StageId
from .inputs import FutureInputRef, StoredInputRef, pointer_location
from .metrics import MetricError, validate_metric_definition
from .references import (
    FileIdentity,
    ResolvedArtifactPointerRef,
    RunPlanRef,
)
from .repository import read_source, require_source_history
from .runs import RunPlan
from .runtime import (
    GCEEnvSpec,
    GCEHostContext,
    observe_gce_execution,
    observe_python_env,
    select_cuda_device,
)
from .serialization import parse_yaml_bytes
from .stages import (
    ComputationApplication,
    DownloadApplication,
    StageApplication,
    StageDefinitionError,
    validate_stage_definition,
    verify_stage_implementation_bytes,
)
from .storage import ArtifactStore
from .verification import (
    VerificationSession,
    verify_artifact_in_run,
    verify_stored_input_selections,
)
from .workspace import (
    WorkspaceError,
    checked_plan_reference,
    checked_stage_document,
    workspace_policy,
)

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
    """Report one stable plan check and its exact target."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: PreflightCheckCode
    status: PreflightStatus
    target: str
    message: str


class PreflightReport(BaseModel):
    """Collect every applicable check for one local run plan."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str | None
    checks: tuple[PreflightCheck, ...]

    @property
    def ready(self) -> bool:
        """Return whether every blocking check passed."""
        return all(check.status != "failure" for check in self.checks)


def _check(
    code: PreflightCheckCode,
    target: str,
    passed: bool,
    failure_message: str,
) -> PreflightCheck:
    """Construct one pass or failure result from a boolean condition."""
    return PreflightCheck(
        code=code,
        status="pass" if passed else "failure",
        target=target,
        message="check passed" if passed else failure_message,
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
    """Validate plan bytes, host requirements, and same-run dependencies."""
    root = repository_root.resolve()
    checks: list[PreflightCheck] = []
    try:
        run_raw = run_spec_path.read_bytes()
        run = RunPlan.model_validate(parse_yaml_bytes(run_raw))
    except Exception:
        return PreflightReport(
            run_id=None,
            checks=(
                PreflightCheck(
                    code="plan.document",
                    status="failure",
                    target=run_spec_path.as_posix(),
                    message="run specification failed validation",
                ),
            ),
        )
    checks.append(_check("plan.document", run_spec_path.as_posix(), True, ""))

    try:
        origin = read_source(root)
        source_repository_matches = origin.repository == run.source.repository
    except (OSError, ValueError):
        origin = None
        source_repository_matches = False
    fetch = fetcher
    if origin is not None and fetch is None:
        fetch = RunFetcher(root, ArtifactStore(root), str(origin.repository))
    plan_is_frozen = False
    if origin is not None and fetch is not None and source_repository_matches:
        try:
            require_source_history(root, run.source)
            plan = checked_plan_reference(
                root, run_spec_path, run, run_raw, origin, plan=plan, fetcher=fetch
            )
            plan_is_frozen = True
        except (OSError, RuntimeError, ValueError):
            pass
    checks.append(
        _check(
            "plan.git_identity",
            run_spec_path.as_posix(),
            plan_is_frozen,
            "run specification bytes differ from the immutable plan or its commit "
            "is outside the checkout's source history",
        )
    )
    checks.append(
        _check(
            "source.repository",
            str(run.source.repository),
            source_repository_matches,
            "local Git origin differs from RunPlan.source.repository",
        )
    )

    active_python_env = observe_python_env()

    documents: dict[StageId, StageApplication] = {}
    for reference in run.stages:
        try:
            raw = (root / reference.spec).read_bytes()
            stage = checked_stage_document(reference, raw)
            if plan_is_frozen and plan is not None and fetch is not None:
                if fetch(reference.resolve(plan.stored_at).stored_at) != raw:
                    raise WorkspaceError("stage bytes differ from the frozen plan")
        except (OSError, WorkspaceError, VerificationError):
            checks.append(
                _check(
                    "stage.identity",
                    reference.stage_id,
                    False,
                    "stage specification bytes differ from RunStageRef",
                )
            )
            continue
        except Exception:
            checks.append(_check("stage.identity", reference.stage_id, True, ""))
            checks.append(
                _check(
                    "stage.document",
                    reference.stage_id,
                    False,
                    "stage specification failed validation",
                )
            )
            continue
        checks.append(_check("stage.identity", reference.stage_id, True, ""))
        checks.append(_check("stage.document", reference.stage_id, True, ""))
        documents[reference.stage_id] = stage

    executable_ready = plan_is_frozen and len(documents) == len(run.stages)
    policy = (
        workspace_policy(origin, trusted_source_repositories)
        if origin is not None
        else None
    )
    session = (
        VerificationSession(policy, RecordResolver(fetch))
        if executable_ready and policy is not None and fetch is not None
        else None
    )
    loaded: dict[StageId, StageApplication] = {}
    for reference in run.stages:
        stage = documents.get(reference.stage_id)
        if stage is None:
            continue
        target = root / reference.spec
        if isinstance(stage, ComputationApplication):
            implementation_path = root / stage.implementation.path
            try:
                implementation_raw = implementation_path.read_bytes()
                verify_stage_implementation_bytes(
                    stage.implementation,
                    implementation_raw,
                )
                implementation_exists = (
                    implementation_path.is_file()
                    and implementation_raw
                    == _git_bytes(root, run.source.commit, stage.implementation.path)
                )
            except (OSError, subprocess.CalledProcessError, StageDefinitionError):
                implementation_exists = False
            checks.append(
                _check(
                    "stage.implementation",
                    reference.stage_id,
                    implementation_exists,
                    "stage implementation differs from the frozen source commit",
                )
            )
            callable_valid = False
            if implementation_exists and executable_ready:
                try:
                    validate_stage_definition(root, stage)
                    callable_valid = True
                except (OSError, StageDefinitionError):
                    pass
            checks.append(
                _check(
                    "stage.callable",
                    reference.stage_id,
                    callable_valid,
                    "stage callable decorator differs from the frozen stage contract",
                )
            )
        effective_environment = stage.env or run.env
        checks.append(
            _check(
                "env.python",
                reference.stage_id,
                active_python_env == effective_environment.python_env,
                "installed Python env differs from the frozen plan",
            )
        )
        if isinstance(effective_environment, GCEEnvSpec):
            try:
                observed_gce = observe_gce_execution(effective_environment.compute)
                observed_host = observed_gce.host
                gce_matches = (
                    isinstance(observed_host, GCEHostContext)
                    and observed_host.provisioning == effective_environment.provisioning
                    and observed_host.machine_type == effective_environment.machine_type
                )
            except (OSError, RuntimeError):
                gce_matches = False
            checks.append(
                _check(
                    "env.gce",
                    reference.stage_id,
                    gce_matches,
                    "active GCE host differs from the frozen env",
                )
            )
        checks.append(
            _check(
                "startup.distributed",
                reference.stage_id,
                not (
                    effective_environment.compute.kind == "cuda"
                    and effective_environment.compute.count > 1
                ),
                "VIPER 0.1 supports one CUDA device per stage",
            )
        )
        compute_available = True
        if (
            effective_environment.compute.kind == "cuda"
            and effective_environment.compute.count == 1
        ):
            try:
                select_cuda_device(effective_environment.compute.model)
            except RuntimeError:
                compute_available = False
        checks.append(
            _check(
                "startup.compute",
                reference.stage_id,
                compute_available,
                "requested CUDA device model is unavailable on this host",
            )
        )
        loaders_exist = True
        for artifact in stage.outputs.values():
            loader = artifact.loader
            loader_path = root / loader.path
            try:
                loader_raw = loader_path.read_bytes()
                if (
                    not loader_path.is_file()
                    or len(loader_raw) != loader.bytes
                    or hashlib.sha256(loader_raw).hexdigest() != loader.sha256
                    or loader_raw != _git_bytes(root, run.source.commit, loader.path)
                ):
                    loaders_exist = False
            except (OSError, subprocess.CalledProcessError):
                loaders_exist = False
        checks.append(
            _check(
                "artifact.loader",
                reference.stage_id,
                loaders_exist,
                "one or more artifact loaders are absent from the source tree",
            )
        )

        if isinstance(stage, ComputationApplication):
            config_identity_valid = False
            config_validation_valid = False
            config_reference = stage.config_type
            model_path = config_type_path(root, config_reference)
            try:
                local_raw = model_path.read_bytes()
                verify_config_type_bytes(config_reference, local_raw)
                config_identity_valid = config_reference.owner == "viper" or (
                    local_raw
                    == _git_bytes(
                        root,
                        run.source.commit,
                        config_reference.path,
                    )
                )
            except (
                OSError,
                subprocess.CalledProcessError,
                ConfigValidationError,
            ):
                config_identity_valid = False
            if config_identity_valid and executable_ready:
                try:
                    validate_stage_config(
                        root,
                        target,
                        stage_identity=FileIdentity(
                            sha256=reference.sha256, bytes=reference.bytes
                        ),
                    )
                    config_validation_valid = True
                except (ConfigValidationError, OSError):
                    config_validation_valid = False
            checks.append(
                _check(
                    "config_type.identity",
                    reference.stage_id,
                    config_identity_valid,
                    "config type differs from its frozen source identity",
                )
            )
            checks.append(
                _check(
                    "config_type.validation",
                    reference.stage_id,
                    config_validation_valid,
                    "stage config failed its workspace config type",
                )
            )

        if isinstance(stage, DownloadApplication):
            request_policy_valid = True
            credentials_available = True
            for request in stage.inputs.values():
                try:
                    validate_request_policy(request, stage.policy)
                except HttpRetrievalError:
                    request_policy_valid = False
                if request.credentials is not None and not os.environ.get(
                    request.credentials.variable
                ):
                    credentials_available = False
            checks.append(
                _check(
                    "http.request",
                    reference.stage_id,
                    request_policy_valid,
                    "one or more frozen HTTP requests violate stage policy",
                )
            )
            checks.append(
                _check(
                    "http.credentials",
                    reference.stage_id,
                    credentials_available,
                    "one or more required HTTP credentials are unavailable",
                )
            )
            implementation_valid = executable_ready
            try:
                if isinstance(stage.http, WorkspaceHttpImplementationSpec):
                    implementation_valid = (
                        implementation_valid
                        and (root / stage.http.implementation.path).read_bytes()
                        == _git_bytes(
                            root,
                            run.source.commit,
                            stage.http.implementation.path,
                        )
                        and (root / stage.http.config_type.path).read_bytes()
                        == _git_bytes(
                            root,
                            run.source.commit,
                            stage.http.config_type.path,
                        )
                    )
                if implementation_valid:
                    resolve_http(root, stage.http)
            except (
                HttpRetrievalError,
                OSError,
                subprocess.CalledProcessError,
            ):
                implementation_valid = False
            checks.append(
                _check(
                    "http.implementation",
                    reference.stage_id,
                    implementation_valid,
                    "selected HTTP implementation failed source or executable checks",
                )
            )

        valid_future_inputs = True
        if isinstance(stage, ComputationApplication):
            for input_ref in stage.inputs.values():
                if not isinstance(input_ref, FutureInputRef):
                    continue
                if future_output(input_ref, loaded) is None:
                    valid_future_inputs = False
        checks.append(
            _check(
                "input.future",
                reference.stage_id,
                valid_future_inputs,
                "future input lacks an earlier declared producer artifact",
            )
        )
        stored_error = ""
        if isinstance(stage, ComputationApplication):
            pointers: dict[InputName, ArtifactPointer] = {}
            for name, input_ref in stage.inputs.items():
                if not isinstance(input_ref, StoredInputRef):
                    continue
                try:
                    if session is None or fetch is None or policy is None:
                        raise VerificationError("immutable plan admission failed")
                    pointer_raw = fetch(pointer_location(input_ref.pointer))
                    if isinstance(input_ref.pointer, ResolvedArtifactPointerRef):
                        pointer_raw = verify_resolved_file_bytes(
                            input_ref.pointer, pointer_raw
                        )
                    pointer = ArtifactPointer.model_validate(
                        parse_yaml_bytes(pointer_raw)
                    )
                    producer = session.verify_producer(pointer.run)
                    repository = producer.plan.run.source.repository
                    if not policy.permits_source(repository):
                        raise VerificationError(
                            f"artifact loader requires explicit trust for {repository}"
                        )
                    verify_artifact_in_run(
                        pointer,
                        verified_run=producer,
                        policy=policy,
                        expected_data_role=input_ref.data_role,
                        materialization_path=None,
                        fetcher=fetch,
                        session=session,
                    )
                    pointers[name] = pointer
                except (OSError, RuntimeError, ValueError) as error:
                    stored_error = f"stored input {name!r}: {error}"
                    break
            if not stored_error:
                try:
                    verify_stored_input_selections(reference.stage_id, stage, pointers)
                except VerificationError as error:
                    stored_error = str(error)
        checks.append(
            _check("input.stored", reference.stage_id, not stored_error, stored_error)
        )
        loaded[reference.stage_id] = stage

    experiment = None
    variant = None
    benchmark = None
    try:
        if not executable_ready or fetch is None:
            raise VerificationError("immutable plan admission failed")
        experiment, variant = verify_experiment_and_variant(
            run,
            plan=plan,
            fetcher=fetch,
        )
        benchmark = verify_benchmark_spec(run, plan=plan, fetcher=fetch)
        plan_records_valid = True
    except (VerificationError, OSError, subprocess.CalledProcessError):
        plan_records_valid = False
    checks.append(
        _check(
            "plan.records",
            str(run.run_id),
            plan_records_valid,
            "experiment, variant, or benchmark records failed verification",
        )
    )

    relationships_valid = False
    if (
        plan_records_valid
        and experiment is not None
        and variant is not None
        and len(loaded) == len(run.stages)
    ):
        try:
            verify_run_plan_relationships(
                run,
                experiment,
                variant,
                benchmark,
                loaded,
            )
            relationships_valid = True
        except VerificationError:
            pass
    checks.append(
        _check(
            "plan.relationships",
            str(run.run_id),
            relationships_valid,
            "run, experiment, variant, benchmark, and stage relationships conflict",
        )
    )

    implementations_valid = executable_ready and experiment is not None
    if implementations_valid and experiment is not None:
        selected_metric_ids = {
            metric_id for stage in loaded.values() for metric_id in stage.metric_ids
        }
        metrics = {metric.metric_id: metric for metric in experiment.metrics}
        for metric_id in selected_metric_ids:
            metric = metrics.get(metric_id)
            if metric is None:
                implementations_valid = False
                continue
            implementation = metric.implementation
            implementation_path = root / implementation.path
            try:
                if not implementation_path.is_file():
                    implementations_valid = False
                    continue
                validate_metric_definition(
                    root,
                    metric,
                    committed_source=_git_bytes(
                        root, run.source.commit, implementation.path
                    ),
                )
            except (OSError, subprocess.CalledProcessError, MetricError):
                implementations_valid = False
    checks.append(
        _check(
            "metric.implementation",
            str(run.run_id),
            implementations_valid,
            "one or more selected metric implementations differ from frozen source",
        )
    )

    return PreflightReport(run_id=run.run_id, checks=tuple(checks))
