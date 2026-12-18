"""Execute workspace commands through one bounded worker interface."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

import viper._subprocess as subprocess


class WorkerError(RuntimeError):
    """Report a rejected, timed-out, or failed worker invocation."""


_Payload = TypeVar("_Payload")


class WorkerOutcome(BaseModel, Generic[_Payload]):
    """Return exactly one channel-specific success value or an error."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    value: _Payload | None = None
    error: str | None = None

    @model_validator(mode="after")
    def validate_outcome(self) -> WorkerOutcome[_Payload]:
        """Reject missing outcomes and contradictory replies before use."""
        if (self.value is None) == (self.error is None):
            raise ValueError("worker result requires one outcome")
        return self


class WorkerRequest(BaseModel):
    """Describe one command and its bounded local context."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    workspace_root: Path
    working_directory: Path
    context_path: Path
    command: tuple[str, ...] = Field(min_length=1)
    environment: dict[str, str] = Field(default_factory=dict)
    timeout_seconds: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_paths(self) -> WorkerRequest:
        """Keep the command's files beneath its workspace."""
        root = self.workspace_root.resolve()
        for path in (self.working_directory, self.context_path):
            if not path.resolve().is_relative_to(root):
                raise ValueError("worker path escapes the workspace root")
        return self


class WorkerResult(BaseModel):
    """Record the observable result of one worker process."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        ser_json_bytes="base64",
    )

    command: tuple[str, ...]
    started_at: datetime
    completed_at: datetime
    returncode: int
    stdout: bytes
    stderr: bytes


def worker_python_path(existing: str | None) -> str:
    """Prepend VIPER's package root, preserving an explicitly empty path."""
    package_root = str(Path(__file__).resolve().parents[1])
    return package_root if existing is None else f"{package_root}{os.pathsep}{existing}"


def execute_worker(request: WorkerRequest) -> WorkerResult:
    """Run one command after validating its workspace."""
    request.working_directory.mkdir(parents=True, exist_ok=True)
    if not request.context_path.is_file():
        raise WorkerError("worker context file is missing")
    environment = os.environ.copy()
    environment.update(request.environment)
    environment["VIPER_CONTEXT_PATH"] = str(request.context_path)
    started_at = datetime.now(UTC)
    try:
        process = subprocess.run(
            request.command,
            cwd=request.working_directory,
            env=environment,
            capture_output=True,
            timeout=request.timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise WorkerError("worker command exceeded its timeout") from exc
    completed_at = datetime.now(UTC)
    result = WorkerResult(
        command=request.command,
        started_at=started_at,
        completed_at=completed_at,
        returncode=process.returncode,
        stdout=process.stdout,
        stderr=process.stderr,
    )
    if result.returncode != 0:
        raise WorkerError(f"worker command exited with status {result.returncode}")
    return result


__all__ = [
    "WorkerOutcome",
    "WorkerError",
    "WorkerRequest",
    "WorkerResult",
    "execute_worker",
]
