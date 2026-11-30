"""Create bounded local workspaces for VIPER run attempts."""

from __future__ import annotations

import fcntl
import hashlib
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import cast

from ._schema import ArtifactName, RelPath
from ._storage_registry import StorageRegistry
from ._verification.paths import (
    benchmark_spec_path,
    experiment_spec_path,
    run_root,
    variant_spec_path,
)
from .evidence import StorageFetcher, VerificationPolicy
from .ids import InputName, RunId, StageId
from .inputs import ExternalInputRef, FutureInputRef
from .outputs import OutputSpec
from .references import (
    GitFileRef,
    GitSource,
    RunPlanRef,
    SnapshotFileRef,
    byte_identity_mismatch,
    resolve_snapshot_file_ref,
)
from .repository import resolve_path
from .runs import RunPlan, RunStageRef
from .serialization import document_digest, load_stage_document, parse_yaml_bytes
from .stages import (
    ComputationApplication,
    ComputationApplicationUnion,
    StageApplication,
    StageApplicationUnion,
    StageContextBinding,
)


class WorkspaceError(RuntimeError):
    """Report an unsafe path or conflicting attempt workspace."""


@dataclass(frozen=True)
class RunWorkspaceLock:
    """Hold advisory ownership while one coordinator allocates and runs attempts."""

    path: Path
    _descriptor: int | None = None

    @classmethod
    def for_run(cls, workspace_root: Path, run_id: RunId) -> RunWorkspaceLock:
        """Select the persistent lock file for one run identity."""
        return cls(workspace_root.resolve() / str(run_id) / ".active.lock")

    def acquire(self) -> None:
        """Acquire the run lock immediately or report an active owner."""
        if self._descriptor is not None:
            raise WorkspaceError("run workspace already has an active owner")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor: int | None = None
        try:
            descriptor = os.open(
                self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
            )
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, OSError) as exc:
            if descriptor is not None:
                os.close(descriptor)
            raise WorkspaceError("run workspace already has an active owner") from exc
        try:
            os.ftruncate(descriptor, 0)
            os.write(descriptor, f"{os.getpid()}\n".encode())
            os.fsync(descriptor)
        except BaseException:
            os.close(descriptor)
            raise
        object.__setattr__(self, "_descriptor", descriptor)

    @property
    def held(self) -> bool:
        """Return whether this lock instance holds its descriptor."""
        return self._descriptor is not None

    def __enter__(self) -> RunWorkspaceLock:
        """Acquire ownership for the caller's complete operation."""
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Release ownership after the caller's complete operation."""
        self.release()

    def release(self) -> None:
        """Release this coordinator's run lock."""
        descriptor = self._descriptor
        if descriptor is None:
            return
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)
        object.__setattr__(self, "_descriptor", None)


@dataclass(frozen=True)
class AttemptWorkspace:
    """Identify every writable directory owned by one local run attempt."""

    root: Path
    control: Path
    source: Path
    inputs: Path
    stages: Path
    measurements: Path
    logs: Path
    terminal: Path
    lock: Path
    _lock_descriptor: int | None = None

    @classmethod
    def create(
        cls,
        workspace_root: Path,
        run_id: RunId,
        attempt_id: int,
    ) -> AttemptWorkspace:
        """Create the canonical directory set for one attempt."""
        if attempt_id < 1:
            raise WorkspaceError("attempt_id must be positive")
        root = workspace_root.resolve() / str(run_id) / f"attempt-{attempt_id}"
        root.mkdir(parents=True, exist_ok=False)
        workspace = cls(
            root=root,
            control=root / "control",
            source=root / "source",
            inputs=root / "inputs",
            stages=root / "stages",
            measurements=root / "measurements",
            logs=root / "logs",
            terminal=root / "resolved.yaml",
            lock=root.parent / ".active.lock",
        )
        for directory in (
            workspace.control,
            workspace.source,
            workspace.inputs,
            workspace.stages,
            workspace.measurements,
            workspace.logs,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        return workspace

    def resolve(self, relative_path: str) -> Path:
        """Resolve one relative path beneath this attempt root."""
        if Path(relative_path).is_absolute():
            raise WorkspaceError("workspace path must be relative")
        candidate = (self.root / relative_path).resolve()
        if not candidate.is_relative_to(self.root):
            raise WorkspaceError("workspace path escapes the attempt root")
        return candidate

    def acquire(self) -> None:
        """Acquire operating-system-managed ownership of the run workspace."""
        lock = RunWorkspaceLock(self.lock, self._lock_descriptor)
        lock.acquire()
        object.__setattr__(self, "_lock_descriptor", lock._descriptor)

    def release(self) -> None:
        """Release the advisory run-workspace lock held by the process."""
        lock = RunWorkspaceLock(self.lock, self._lock_descriptor)
        lock.release()
        object.__setattr__(self, "_lock_descriptor", lock._descriptor)


def attempt_directories(root: Path, *, prefix: str = "attempt-") -> dict[int, Path]:
    """Enumerate canonical positive attempt directories and reject symlinks."""
    attempts: dict[int, Path] = {}
    if root.is_symlink():
        raise WorkspaceError("attempt inventory root is a symlink")
    if root.is_dir():
        for path in root.iterdir():
            suffix = path.name.removeprefix(prefix)
            if (
                path.name.startswith(prefix)
                and suffix.isascii()
                and suffix.isdecimal()
                and int(suffix) > 0
                and str(int(suffix)) == suffix
            ):
                if path.is_symlink():
                    raise WorkspaceError(f"attempt directory is a symlink: {path}")
                if path.is_dir():
                    attempts[int(suffix)] = path
    return attempts


def next_attempt_id(workspace_root: Path, run_id: RunId) -> int:
    """Return one greater than every durable local attempt directory."""
    return max(attempt_directories(workspace_root / run_id), default=0) + 1


def workspace_policy(
    source: GitSource, trusted_source_repositories: frozenset[str]
) -> VerificationPolicy:
    """Authorize the actual workspace origin and explicitly approved dependencies."""
    return VerificationPolicy(
        trusted_source_repositories=frozenset({str(source.repository)})
        | trusted_source_repositories
    )


def _registered_plan(
    root: Path, run: RunPlan, member: SnapshotFileRef
) -> RunPlanRef | None:
    """Recover a complete original frozen plan from its registered inventory."""
    required = {
        member.path,
        experiment_spec_path(run.experiment_id),
        variant_spec_path(run.experiment_id, run.variant_id),
        *(stage.spec for stage in run.stages),
    }
    if run.benchmark_id is not None:
        required.add(benchmark_spec_path(run.benchmark_id))
    stages = {
        SnapshotFileRef(path=stage.spec, sha256=stage.sha256, bytes=stage.bytes)
        for stage in run.stages
    }
    matches = []
    for inventory in StorageRegistry(root).local_inventories(member):
        if required <= {file.path for file in inventory.source_files} and stages <= set(
            inventory.source_files
        ):
            matches.append(resolve_snapshot_file_ref(inventory.source, member))
    if len(matches) > 1:
        raise WorkspaceError("multiple frozen plan inventories match this path")
    return RunPlanRef.model_validate(matches[0].model_dump()) if matches else None


def checked_plan_reference(
    root: Path,
    path: Path,
    run: RunPlan,
    raw: bytes,
    source: GitSource,
    *,
    plan: RunPlanRef | None,
    fetcher: StorageFetcher,
) -> RunPlanRef:
    """Pin the canonical workspace plan and check its exact immutable bytes."""
    if source.repository != run.source.repository:
        raise WorkspaceError("Git origin differs from RunPlan.source.repository")
    expected = f"{run_root(run)}/spec.yaml"
    if path.resolve() != root / expected:
        raise WorkspaceError("run path differs from the canonical plan path")
    if plan is None:
        member = SnapshotFileRef(
            path=expected, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw)
        )
        plan = _registered_plan(root, run, member)
        if plan is None:
            plan = RunPlanRef(
                sha256=member.sha256,
                bytes=member.bytes,
                stored_at=GitFileRef(
                    repository=source.repository, commit=source.commit, path=expected
                ),
            )
    if plan.stored_at.path != expected or (
        isinstance(plan.stored_at, GitFileRef)
        and plan.stored_at.repository != source.repository
    ):
        raise WorkspaceError("immutable plan reference differs from workspace identity")
    if byte_identity_mismatch(raw, plan.bytes, plan.sha256) is not None:
        raise WorkspaceError("RunPlan bytes differ from the immutable plan reference")
    if fetcher(plan.stored_at) != raw:
        raise WorkspaceError("RunPlan bytes differ from the immutable plan")
    return plan


def checked_stage_document(reference: RunStageRef, raw: bytes) -> StageApplicationUnion:
    """Decode a stage only after its byte identity matches its frozen reference."""
    if mismatch := byte_identity_mismatch(raw, reference.bytes, reference.sha256):
        raise WorkspaceError(f"stage spec {mismatch[0]} differs from RunStageRef")
    return load_stage_document(parse_yaml_bytes(raw))


def checked_plan_stages(
    root: Path, run: RunPlan, plan: RunPlanRef, *, fetcher: StorageFetcher
) -> dict[StageId, StageApplicationUnion]:
    """Check each local stage against the selected immutable plan snapshot."""
    stages: dict[StageId, StageApplicationUnion] = {}
    for reference in run.stages:
        raw = (root / reference.spec).read_bytes()
        stage = checked_stage_document(reference, raw)
        if fetcher(reference.resolve(plan.stored_at).stored_at) != raw:
            raise WorkspaceError(f"stage {reference.stage_id} differs from frozen plan")
        stages[reference.stage_id] = stage
    return stages


def planned_stage_context(
    root: Path, run: RunPlan, stage_id: StageId, attempt_id: int
) -> tuple[ComputationApplicationUnion, StageContextBinding]:
    """Check a local stage prefix and derive the selected invocation binding."""
    loaded: dict[StageId, StageApplication] = {}
    for reference in run.stages:
        stage = checked_stage_document(
            reference, resolve_path(root, reference.spec, operation="read").read_bytes()
        )
        if reference.stage_id == stage_id:
            if not isinstance(stage, ComputationApplication):
                raise WorkspaceError("selected stage is not parameterized")
            return stage, stage_context_binding(
                run, attempt_id, stage_id, stage, loaded
            )
        loaded[reference.stage_id] = stage
    raise WorkspaceError("context stage ID is absent from RunPlan")


def attempt_output_paths(
    run_id: RunId,
    attempt_id: int,
    stage_id: StageId,
    outputs: Mapping[ArtifactName, OutputSpec],
) -> dict[ArtifactName, RelPath]:
    """Derive physical output paths from the attempt and frozen declarations."""
    root = f".viper/workspaces/{run_id}/attempt-{attempt_id}/stages/{stage_id}"
    return {
        name: f"{root}/{name}/{output.relative_path}"
        for name, output in outputs.items()
    }


def captured_input_path(
    *,
    run_id: RunId,
    attempt_id: int,
    stage_id: StageId,
    input_name: InputName,
    source_path: RelPath,
) -> RelPath:
    """Return the canonical attempt-owned path for one local input."""
    suffix = Path(source_path).suffix
    return (
        f".viper/workspaces/{run_id}/attempt-{attempt_id}/"
        f"inputs/{stage_id}/{input_name}{suffix}"
    )


def captured_input_snapshot_path(
    *,
    stage_id: StageId,
    input_name: InputName,
    source_path: RelPath,
) -> RelPath:
    """Return the durable stage-snapshot path for one captured local input."""
    suffix = Path(source_path).suffix
    return f"inputs/{stage_id}/{input_name}{suffix}"


def stored_input_path(
    *,
    run_id: RunId,
    attempt_id: int,
    stage_id: StageId,
    input_name: InputName,
    declared_path: RelPath,
) -> RelPath:
    """Resolve the local path promised by one stored-input declaration."""
    relative_path = Path(declared_path).relative_to("inputs")
    return (
        f".viper/workspaces/{run_id}/attempt-{attempt_id}/"
        f"inputs/{stage_id}/{input_name}/{relative_path.as_posix()}"
    )


def stage_context_binding(
    run: RunPlan,
    attempt_id: int,
    stage_id: StageId,
    stage: ComputationApplication,
    predecessors: Mapping[StageId, StageApplication],
) -> StageContextBinding:
    """Derive independently loaded plan declarations into the logical invocation."""
    paths: dict[InputName, RelPath] = {}
    for name, reference in stage.inputs.items():
        if isinstance(reference, FutureInputRef):
            paths[name] = (
                predecessors[reference.producer_stage_id].outputs[reference.name].path
            )
        elif isinstance(reference, ExternalInputRef):
            paths[name] = captured_input_path(
                run_id=run.run_id,
                attempt_id=attempt_id,
                stage_id=stage_id,
                input_name=name,
                source_path=reference.source.path,
            )
        else:
            paths[name] = stored_input_path(
                run_id=run.run_id,
                attempt_id=attempt_id,
                stage_id=stage_id,
                input_name=name,
                declared_path=reference.path,
            )
    return StageContextBinding(
        run_id=run.run_id,
        attempt_id=attempt_id,
        stage_id=stage_id,
        config_type=stage.config_type,
        config_digest=document_digest(cast(ComputationApplicationUnion, stage).config),
        inputs=paths,
        outputs={name: value.path for name, value in stage.outputs.items()},
        metric_ids=stage.metric_ids,
        numpy_generator_names=tuple(
            sorted(run.reproducibility.numpy_randomness.generators)
        ),
        jax_key_names=tuple(sorted(run.reproducibility.jax_keys)),
    )
