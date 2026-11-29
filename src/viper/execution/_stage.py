"""Invoke one frozen stage command and identify every produced artifact file."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

import viper._subprocess as subprocess

from .._cloud import source_file
from .._config.validation import (
    ConfigValidationError,
    validate_stage_config,
)
from .._schema import ArtifactName, RelPath
from ..artifacts import (
    ResolvedArtifact,
    ResolvedBundleArtifact,
    ResolvedBundleMember,
    ResolvedSingleFileArtifact,
    artifact_members,
)
from ..cloud import PublicationTarget
from ..outputs import OutputSpec
from ..references import (
    FileIdentity,
    ResolvedFileRef,
    SnapshotFileRef,
    byte_identity_mismatch,
)
from ..repository import PathError, resolve_path
from ..reuse import ReuseInputIdentity
from ..runs import (
    RunPlan,
    RunStageRef,
)
from ..runtime import (
    ExecutionContext,
    ProcessStartupReceipt,
    PythonEnvSpec,
    child_process_environment,
)
from ..serialization import parse_yaml_bytes, semantic_document_digest
from ..stages import (
    ComputationApplication,
    StageContextBinding,
    StageImplementationRef,
    StageInvocationReceipt,
)
from ..workspace import WorkspaceError, planned_stage_context


class StageExecutionError(RuntimeError):
    """Report a failed stage command or missing declared outputs."""

    def __init__(
        self,
        message: str,
        *,
        invocation: StageInvocationReceipt | None = None,
        stdout: bytes = b"",
        stderr: bytes = b"",
    ) -> None:
        """Preserve failed-invocation evidence when the child produced it."""
        super().__init__(message)
        self.invocation = invocation
        self.stdout = stdout
        self.stderr = stderr


class StageProcessInterrupted(RuntimeError):
    """Carry one coordinator interruption and the stopped child's evidence."""

    def __init__(self, outcome: Literal["cancelled", "preempted"]) -> None:
        """Identify the requested terminal outcome before child cleanup."""
        super().__init__(f"stage process was {outcome}")
        self.outcome: Literal["cancelled", "preempted"] = outcome
        self.invocation: StageInvocationReceipt | None = None
        self.stdout = b""
        self.stderr = b""


class StageWorkerContext(BaseModel):
    """Supply one versioned logical invocation to the controlled child."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    repository_root: Path
    run_spec_path: Path
    stage_spec_path: Path
    binding: StageContextBinding
    implementation: StageImplementationRef
    plan_identity: FileIdentity
    experiment_identity: FileIdentity
    result_path: Path
    physical_inputs: dict[str, RelPath] = Field(default_factory=dict)
    input_identities: tuple[ReuseInputIdentity, ...] = ()
    producer_inputs: dict[str, tuple[ResolvedFileRef, ...]] = Field(
        default_factory=dict
    )
    targets: tuple[PublicationTarget, ...] = ()
    reader_store: RelPath = ".viper/store"
    physical_outputs: dict[str, RelPath] | None = Field(
        default=None,
        description="Attempt-owned paths to the files the stage writes.",
    )


class StageWorkerResult(BaseModel):
    """Return the evidence produced by one controlled stage child."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_context: ExecutionContext | None
    python_env: PythonEnvSpec | None
    startup: ProcessStartupReceipt | None
    invocation: StageInvocationReceipt
    error: str | None = None


@dataclass(frozen=True)
class StageProcessResult:
    """Record one local stage invocation and its exact output file identities."""

    command: tuple[str, ...]
    artifacts: dict[ArtifactName, ResolvedArtifact]
    publication_sources: dict[RelPath, Path]
    execution_context: ExecutionContext
    python_env: PythonEnvSpec
    startup: ProcessStartupReceipt
    invocation: StageInvocationReceipt
    stdout: bytes
    stderr: bytes
    output_paths: dict[ArtifactName, Path]


def _stop_process_group(
    process: subprocess.Popen[bytes],
) -> tuple[bytes, bytes]:
    """Terminate one stage process group and collect its remaining output."""
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    try:
        return process.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        return process.communicate()


def _workspace_path(repository_root: Path, relative_path: str) -> Path:
    """Resolve a protocol path confined to the workspace."""
    root = repository_root.resolve()
    path = root / relative_path
    if not path.resolve().is_relative_to(root):
        raise StageExecutionError("stage path escapes the repository root")
    return path


def _snapshot_file(
    repository_root: Path,
    relative_path: str,
    *,
    source_path: Path,
) -> SnapshotFileRef:
    """Hash one regular output file while retaining its logical path."""
    path = source_path
    if path.is_symlink() or not path.is_file():
        raise StageExecutionError(f"declared artifact file is missing: {relative_path}")
    return source_file(repository_root, relative_path, path)


def _resolve_artifact(
    repository_root: Path,
    declaration: OutputSpec,
    *,
    output_path: Path,
) -> ResolvedArtifact:
    """Convert one materialized artifact into exact file records."""
    if declaration.kind == "file":
        return ResolvedSingleFileArtifact(
            relative_path=declaration.relative_path,
            file=_snapshot_file(
                repository_root,
                declaration.path,
                source_path=output_path,
            ),
        )

    root = output_path
    if root.is_symlink() or not root.is_dir():
        raise StageExecutionError(
            f"declared artifact bundle is missing: {declaration.path}"
        )

    members: list[ResolvedBundleMember] = []
    for path in sorted(
        root.rglob("*"),
        key=lambda candidate: candidate.relative_to(root).as_posix(),
    ):
        if path.is_symlink():
            raise StageExecutionError("artifact bundles must not contain symlinks")
        if not path.is_file():
            continue
        relative_member = path.relative_to(root).as_posix()
        members.append(
            ResolvedBundleMember(
                relative_path=relative_member,
                file=_snapshot_file(
                    repository_root,
                    f"{declaration.path}/{relative_member}",
                    source_path=path,
                ),
            )
        )

    try:
        return ResolvedBundleArtifact(
            relative_path=declaration.relative_path,
            members=tuple(members),
        )
    except ValueError as exc:
        raise StageExecutionError(
            "artifact bundle does not satisfy its declared file contract"
        ) from exc


def _resolved_output_paths(
    repository_root: Path,
    outputs: dict[ArtifactName, OutputSpec],
    *,
    output_root: Path,
) -> dict[ArtifactName, Path]:
    """Reject symlinks and detach immutable inodes before a worker writes outputs."""
    resolved: dict[ArtifactName, Path] = {}
    for name, declaration in outputs.items():
        relative_path = (
            (output_root / name / declaration.relative_path)
            .relative_to(repository_root)
            .as_posix()
        )
        try:
            physical_path = resolve_path(
                repository_root, relative_path, operation="write"
            )
        except PathError as error:
            raise StageExecutionError(str(error)) from error
        files = (
            tuple(physical_path.rglob("*"))
            if physical_path.is_dir()
            else (physical_path,)
        )
        if any(path.is_symlink() for path in files):
            raise StageExecutionError("stage output path contains a symlink")
        for path in files:
            if not path.is_file():
                continue
            metadata = path.stat()
            if metadata.st_nlink == 1 and metadata.st_mode & 0o200:
                continue
            # Materialized inputs may share an inode with the immutable store.
            # Replace the working copy, never chmod or overwrite the stored inode.
            descriptor, temporary_name = tempfile.mkstemp(
                dir=path.parent, prefix=".output."
            )
            temporary = Path(temporary_name)
            os.close(descriptor)
            try:
                shutil.copyfile(path, temporary)
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
        resolved[name] = physical_path
    return resolved


def _artifact_publication_sources(
    artifact: ResolvedArtifact,
    physical_root: Path,
) -> dict[RelPath, Path]:
    """Map logical snapshot paths to the physical files produced by the stage."""
    return {
        file.path: physical_root if name is None else physical_root / name
        for name, file in artifact_members(artifact).items()
    }


def execute_stage_process(
    repository_root: Path,
    run: RunPlan,
    stage_reference: RunStageRef,
    stage_spec: ComputationApplication,
    *,
    plan_identity: FileIdentity,
    experiment_identity: FileIdentity,
    attempt_id: int = 1,
    input_paths: dict[str, Path] | None = None,
    timeout_seconds: float | None = None,
    input_identities: tuple[ReuseInputIdentity, ...] = (),
    producer_inputs: dict[str, tuple[ResolvedFileRef, ...]] | None = None,
    targets: tuple[PublicationTarget, ...] = (),
    reader_store: RelPath = ".viper/store",
) -> StageProcessResult:
    """Invoke one frozen callable and hash every declared output file."""
    root = repository_root.resolve()
    spec_path = _workspace_path(root, stage_reference.spec)
    run_spec_path = (
        f"experiments/{run.experiment_id}/runs/{run.variant_id}/{run.run_id}/spec.yaml"
    )
    plan_raw = (root / run_spec_path).read_bytes()
    experiment_raw = (root / f"experiments/{run.experiment_id}/spec.yaml").read_bytes()
    if (
        byte_identity_mismatch(plan_raw, plan_identity.bytes, plan_identity.sha256)
        or RunPlan.model_validate(parse_yaml_bytes(plan_raw)) != run
        or byte_identity_mismatch(
            experiment_raw, experiment_identity.bytes, experiment_identity.sha256
        )
    ):
        raise StageExecutionError("workspace plan or experiment bytes differ")
    try:
        planned_stage, binding = planned_stage_context(
            root, run, stage_reference.stage_id, attempt_id
        )
    except (WorkspaceError, OSError, ValueError) as exc:
        raise StageExecutionError(str(exc)) from exc
    if stage_reference not in run.stages or stage_spec != planned_stage:
        raise StageExecutionError("selected stage differs from the frozen plan")

    implementation_path = _workspace_path(root, stage_spec.implementation.path)
    if not implementation_path.is_file():
        raise StageExecutionError(
            f"stage implementation is missing: {stage_spec.implementation.path}"
        )
    implementation_raw = implementation_path.read_bytes()
    if len(implementation_raw) != stage_spec.implementation.bytes:
        raise StageExecutionError("stage implementation byte count differs")
    if hashlib.sha256(implementation_raw).hexdigest() != (
        stage_spec.implementation.sha256
    ):
        raise StageExecutionError("stage implementation SHA-256 differs")

    try:
        validate_stage_config(
            root,
            spec_path,
            stage_identity=FileIdentity(
                sha256=stage_reference.sha256, bytes=stage_reference.bytes
            ),
            timeout_seconds=timeout_seconds,
        )
    except ConfigValidationError as exc:
        raise StageExecutionError("stage config validation failed") from exc

    supplied_inputs = {} if input_paths is None else input_paths
    physical_inputs: dict[str, str] = {}
    for name, path in supplied_inputs.items():
        resolved_path = path.resolve()
        if not resolved_path.is_relative_to(root):
            raise StageExecutionError("stage input path escapes the repository root")
        physical_inputs[name] = resolved_path.relative_to(root).as_posix()
    lazy_inputs = {
        name: references
        for name, references in (producer_inputs or {}).items()
        if name not in supplied_inputs
    }
    input_names = set(supplied_inputs) | set(lazy_inputs)
    if input_names != {item.input_name for item in input_identities}:
        raise StageExecutionError("stage input identities do not match supplied inputs")
    if set(binding.inputs) != input_names:
        raise StageExecutionError("stage input paths do not match stage inputs")
    attempt_root = (
        root / ".viper/workspaces" / str(run.run_id) / f"attempt-{attempt_id}"
    )
    physical_output_paths = _resolved_output_paths(
        root,
        dict(stage_spec.outputs.items()),
        output_root=attempt_root / "stages" / stage_reference.stage_id,
    )
    command = ("python", "-m", "viper._workers.stages")
    env = child_process_environment(
        run.seed, run.reproducibility, (stage_spec.env or run.env).compute
    )
    runtime_root = root / ".viper" / "runtime"
    runtime_root.mkdir(parents=True, exist_ok=True)
    runtime_temp_path = attempt_root / "runtime" / stage_reference.stage_id
    if runtime_temp_path.exists():
        shutil.rmtree(runtime_temp_path)
    runtime_temp_path.mkdir(parents=True)
    context_path = runtime_root / (
        f"{run.run_id}.{attempt_id}.{stage_reference.stage_id}.context.json"
    )
    result_path = runtime_root / (
        f"{run.run_id}.{attempt_id}.{stage_reference.stage_id}.result.json"
    )
    result_path.unlink(missing_ok=True)
    context_path.write_text(
        StageWorkerContext(
            repository_root=root,
            run_spec_path=root / run_spec_path,
            stage_spec_path=spec_path,
            binding=binding,
            implementation=stage_spec.implementation,
            plan_identity=plan_identity,
            experiment_identity=experiment_identity,
            result_path=result_path,
            input_identities=input_identities,
            producer_inputs=lazy_inputs,
            targets=targets,
            reader_store=reader_store,
            physical_outputs={
                name: path.relative_to(root).as_posix()
                for name, path in physical_output_paths.items()
            },
            physical_inputs=physical_inputs,
        ).model_dump_json(),
        encoding="utf-8",
    )
    env["VIPER_CONTEXT_PATH"] = str(context_path)
    env["TMPDIR"] = str(runtime_temp_path)
    started_at = datetime.now(UTC)

    def interrupted_receipt(
        outcome: Literal["failed", "cancelled", "preempted"],
        completed_at: datetime,
    ) -> StageInvocationReceipt:
        """Record coordinator evidence when the child receipt is unavailable."""
        return StageInvocationReceipt(
            implementation=stage_spec.implementation,
            context=binding,
            context_digest=semantic_document_digest(binding),
            started_at=started_at,
            completed_at=completed_at,
            outcome=outcome,
        )

    process = subprocess.Popen(
        (sys.executable, *command[1:]),
        cwd=root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout_seconds)
    except StageProcessInterrupted as exc:
        stdout, stderr = _stop_process_group(process)
        exc.invocation = interrupted_receipt(exc.outcome, datetime.now(UTC))
        exc.stdout = stdout
        exc.stderr = stderr
        raise
    except subprocess.TimeoutExpired as exc:
        stdout, stderr = _stop_process_group(process)
        completed_at = datetime.now(UTC)
        raise StageExecutionError(
            "stage command exceeded its timeout",
            invocation=interrupted_receipt("failed", completed_at),
            stdout=stdout,
            stderr=stderr,
        ) from exc
    completed_at = datetime.now(UTC)
    if not result_path.is_file():
        raise StageExecutionError(
            f"stage command exited with status {process.returncode} without "
            "writing invocation evidence",
            invocation=interrupted_receipt("failed", completed_at),
            stdout=stdout,
            stderr=stderr,
        )
    try:
        worker_result = StageWorkerResult.model_validate_json(
            result_path.read_text(encoding="utf-8")
        )
    except (json.JSONDecodeError, ValueError) as exc:
        raise StageExecutionError("stage worker wrote an invalid result") from exc
    if process.returncode != 0 or worker_result.error is not None:
        message = worker_result.error or stderr.decode(errors="replace").strip()
        raise StageExecutionError(
            f"stage command exited with status {process.returncode}: {message}",
            invocation=worker_result.invocation,
            stdout=stdout,
            stderr=stderr,
        )
    if (
        worker_result.execution_context is None
        or worker_result.python_env is None
        or worker_result.startup is None
    ):
        raise StageExecutionError("successful stage omitted runtime evidence")

    artifacts = {}
    publication_sources = {}
    for name, declaration in stage_spec.outputs.items():
        artifact = _resolve_artifact(
            root,
            declaration,
            output_path=physical_output_paths[name],
        )
        artifacts[name] = artifact
        publication_sources.update(
            _artifact_publication_sources(artifact, physical_output_paths[name])
        )
    return StageProcessResult(
        output_paths=physical_output_paths,
        command=command,
        artifacts=artifacts,
        publication_sources=publication_sources,
        execution_context=worker_result.execution_context,
        python_env=worker_result.python_env,
        startup=worker_result.startup,
        invocation=worker_result.invocation,
        stdout=stdout,
        stderr=stderr,
    )
