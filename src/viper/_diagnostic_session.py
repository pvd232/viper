"""Keep two private diagnostic workers for one explicitly scoped plan."""

from __future__ import annotations

import hashlib
import os
import struct
import sys
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from contextlib import suppress
from contextvars import ContextVar
from pathlib import Path
from threading import current_thread

from . import _subprocess as subprocess
from ._diagnostic import (
    DiagnosticRecord,
    Execution,
    Job,
    authorizations_json,
    executions_json,
)
from .evidence import VerificationError

_TIMEOUT = 300
current: ContextVar[Session | None] = ContextVar("diagnostic_workers", default=None)


def _request(child: subprocess.Popen[bytes], message: bytes) -> tuple[Execution, ...]:
    """Exchange one JSON line. The parent checks the fresh execution tokens."""
    assert child.stdin and child.stdout
    child.stdin.write(message + b"\n")
    child.stdin.flush()
    reply = child.stdout.readline()
    if not reply.endswith(b"\n") or child.poll() is not None:
        raise VerificationError("diagnostic worker interrupted")
    return executions_json.validate_json(reply)


def outcome_digest(record: DiagnosticRecord) -> str:
    """Encode each finite binary64 word exactly. Reserve infinity for undefined."""
    return hashlib.sha256(
        b"".join(
            struct.pack(
                ">d",
                row.outcome.value if row.outcome.value is not None else float("inf"),
            )
            for row in record.measurement.observations
        )
    ).hexdigest()


class Session:
    """Retain a single successful numerical decision within this context."""

    def __init__(self, reuse_workers: bool) -> None:
        self.workers = Workers() if reuse_workers else None
        self.accepted: tuple[object, ...] | None = None
        self.signature_inputs: tuple[bytes, bytes, bytes] | None = None


class Workers:
    """Bind this pair to one caller, fixed inputs and unique authorizations."""

    def __init__(self) -> None:
        self._owner = os.getpid(), current_thread()
        self._children: list[subprocess.Popen[bytes]] = []
        self._scope: tuple[object, ...] | None = None
        self._used: set[str] = set()
        self.anchor: tuple[str, str] | None = None
        self._closed = False

    def reserve(self, job: Job, store: Path) -> None:
        """Require Batch.permit across the concatenated history."""
        if self._closed or self._owner != (os.getpid(), current_thread()):
            raise VerificationError("closed or foreign diagnostic session")
        scope = (
            job.root,
            job.path,
            job.binary,
            job.checked_file,
            job.authorization.plan,
            store.resolve(),
        )
        if self._scope is not None and self._scope != scope:
            raise VerificationError(
                "diagnostic session requires one fixed plan and store"
            )
        ids = {
            key
            for a in (job.authorization, *job.following)
            for key in (a.origin.file, a.measurement, a.verification)
        }
        if self._used.intersection(ids):
            raise VerificationError("duplicate diagnostic session authorization")
        self._scope = scope
        self._used.update(ids)

    def run(self, job: Job) -> tuple[tuple[Execution, ...], tuple[Execution, ...]]:
        """Each process retains one bank and always runs its original purpose."""
        with ThreadPoolExecutor(max_workers=2) as pool:
            try:
                if self._children:
                    left_data = right_data = authorizations_json.dump_json(
                        (job.authorization, *job.following)
                    )
                else:
                    left_data = job.model_dump_json().encode()
                    right_data = (
                        job.model_copy(update={"purpose": "verification"})
                        .model_dump_json()
                        .encode()
                    )
                while len(self._children) < 2:
                    self._children.append(
                        subprocess.Popen(
                            [
                                sys.executable,
                                "-m",
                                "viper._workers.diagnostic",
                                "--serve",
                            ],
                            stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL,
                        )
                    )
                a, b = self._children
                left = pool.submit(_request, a, left_data)
                right = pool.submit(_request, b, right_data)
                done, pending = wait(
                    (left, right), timeout=_TIMEOUT, return_when=FIRST_EXCEPTION
                )
                for future in done:
                    future.result()
                if pending:
                    raise TimeoutError("diagnostic worker timeout")
                return left.result(), right.result()
            except BaseException as exc:
                self._closed = True
                for child in self._children:
                    child.kill()
                if isinstance(exc, (ValueError, OSError)):
                    raise VerificationError(
                        "invalid or interrupted diagnostic worker reply"
                    ) from exc
                raise

    def check(self, records: tuple[DiagnosticRecord, ...]) -> None:
        """Batch.anchored_iff catches synchronized drift even for single requests."""
        for record in records:
            if record.plan.policy == "bitwise":
                digest = outcome_digest(record)
                if self.anchor is None:
                    self.anchor = record.measurement.execution, digest
                if self.anchor[1] != digest:
                    raise VerificationError("bitwise diagnostic drift between sweeps")

    def close(self) -> None:
        """Send EOF to both workers and reap them on every exit path."""
        failed = self._closed or sys.exc_info()[0] is not None
        self._closed = True
        children, self._children = self._children, []
        try:
            if not failed:
                for child in children:
                    if child.stdin:
                        child.stdin.close()
                for child in children:
                    if child.wait(timeout=5) or (child.stdout and child.stdout.read(1)):
                        raise VerificationError("unclean diagnostic worker exit")
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                with suppress(BrokenPipeError), child:
                    pass
