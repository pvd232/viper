"""Plan, execute and reload typed diagnostics against an authenticated source.

A trusted caller supplies the original producer, inventory and checker pin.
Keep the returned reference in the owning run, separate from its result file.
"""

from __future__ import annotations

import secrets
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path
from typing import Any, Literal

from . import _subprocess as subprocess
from ._cloud import canonical_json_bytes
from ._diagnostic import (
    Authorization,
    BoundMeasurement,
    DiagnosticPlan,
    DiagnosticRecord,
    DiagnosticRef,
    Execution,
    FieldValue,
    Invocation,
    Job,
    Origin,
    Policy,
    Runtime,
    ZeroNorm,
    digest,
)
from ._entity_probe import Probe
from ._entity_resolution import EntitySource
from ._file_identity import verification_scope
from ._metric_signature import MetricSignature
from ._verification.diagnostic import verify_record
from ._verification.plan import verify_metric_signature
from .authoring import _compile_metric, _freeze_output, _new_run_id
from .evidence import VerificationError
from .metrics import MetricDraft
from .outputs import OutputDraft
from .references import FileIdentity
from .repository import resolve_path

__all__ = [
    "BoundMeasurement",
    "DiagnosticPlan",
    "DiagnosticRecord",
    "DiagnosticRef",
    "EntitySource",
    "Invocation",
    "Origin",
    "Policy",
    "ZeroNorm",
    "execute",
    "new_origin",
    "plan",
    "reload",
    "session",
    "source",
]


@contextmanager
def session() -> Iterator[None]:
    """Share unchanged file digests across execute and reload in this scope."""
    with verification_scope({}):
        yield


def new_origin(stage: str) -> Origin:
    """Allocate a fresh owner for a standalone diagnostic run."""
    run = _new_run_id()
    return Origin(
        run=run,
        attempt=1,
        stage=stage,
        file=f"{run}/attempts/1/{stage}/observations.json",
    )


def source(
    root: Path,
    *,
    run_root: str,
    run: str,
    attempt: int,
    stage: str,
    output: str,
    declaration: OutputDraft,
    identity: FileIdentity,
) -> EntitySource:
    """Attach an approved interpretation to an independently recovered artifact."""
    if run_root.split("/")[-1] != run:
        raise ValueError("run and producer path differ")
    return EntitySource(
        run=run,
        attempt=attempt,
        stage=stage,
        output=output,
        identity=identity,
        declaration=_freeze_output(root, run_root, stage, output, declaration),
    )


def plan(
    root: Path,
    *,
    producer: EntitySource,
    inventory: FileIdentity,
    metric: MetricDraft[Any],
    calls: tuple[Invocation, ...],
    checker: FileIdentity,
    policy: Policy = "bitwise",
    domain: Literal["finite", "zero_norm"] = "finite",
) -> DiagnosticPlan:
    """Use ordinary authoring to pin types, code and the ordered metric signature."""
    return DiagnosticPlan(
        source=producer,
        inventory=inventory,
        metric=_compile_metric(root.resolve(), metric),
        checker=checker,
        runtime=Runtime.current(),
        policy=policy,
        domain=domain,
        calls=calls,
    )


def _dispatch(job: Job) -> Execution:
    """Use a fresh interpreter and private pipes for each authorized purpose."""
    result = subprocess.run(
        [sys.executable, "-m", "viper._workers.diagnostic"],
        input=canonical_json_bytes(job),
        capture_output=True,
        timeout=300,
        check=False,
    )
    if result.returncode:
        detail = result.stderr.decode(errors="replace").strip().splitlines()
        raise VerificationError(
            "diagnostic worker failed: " + (detail[-1] if detail else "no result")
        )
    try:
        return Execution.model_validate_json(result.stdout)
    except ValueError as exc:
        raise VerificationError("invalid invocation evidence or outcome") from exc


def _check_inputs(root: Path, plan: DiagnosticPlan, binary: Path) -> Probe:
    """Verify the pinned implementation, input type and checker before use."""
    if plan.runtime.viper != version("viper-provenance"):
        raise VerificationError("diagnostic requires its original VIPER version")
    signature = plan.metric.signature
    if not isinstance(signature, MetricSignature):
        raise VerificationError("invalid diagnostic signature")
    ref = plan.metric.implementation
    raw = resolve_path(root, ref.path, operation="read").read_bytes()
    if FileIdentity.from_bytes(raw) != FileIdentity(sha256=ref.sha256, bytes=ref.bytes):
        raise VerificationError("diagnostic binding changed implementation")
    type_bytes = resolve_path(
        root, signature.value_type.path, operation="read"
    ).read_bytes()
    verify_metric_signature(plan.metric, raw, type_bytes)
    entity = plan.source.declaration.entity
    if entity is None:
        raise VerificationError("missing diagnostic binding")
    for dep in entity.dependencies:
        data = resolve_path(root, dep.path, operation="read").read_bytes()
        if FileIdentity.from_bytes(data) != FileIdentity(
            sha256=dep.sha256, bytes=dep.bytes
        ):
            raise VerificationError("diagnostic binding dependency changed")
    return Probe(binary, plan.checker)


def execute(
    plan: DiagnosticPlan,
    *,
    root: Path,
    artifact: Path,
    binary: Path,
    origin: Origin,
    store: Path,
) -> DiagnosticRef:
    """Authorize two children, validate the complete record and publish exactly once."""
    device = _check_inputs(root, plan, binary)
    raw = artifact.read_bytes()
    if (
        FileIdentity.from_bytes(raw) != plan.source.identity
        or Runtime.current() != plan.runtime
    ):
        raise VerificationError("diagnostic binding or runtime changed")
    auth = Authorization(
        origin=origin,
        plan=digest(plan),
        measurement=secrets.token_hex(16),
        verification=secrets.token_hex(16),
    )
    # Reserve before either child can enter. A crash leaves an indeterminate
    # attempt. Recovery always allocates a fresh origin and execution IDs.
    path = store / origin.file
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.with_name("authorization.json").open("xb") as stream:
            stream.write(canonical_json_bytes(auth))
    except FileExistsError as exc:
        raise VerificationError(
            "duplicate invocation or indeterminate attempt"
        ) from exc
    if path.exists():
        raise VerificationError("duplicate invocation file")
    job = Job(
        root=root.resolve(),
        path=artifact.resolve(),
        binary=binary.resolve(),
        checked_file=device.checked_file,
        authorization=auth,
        plan=plan,
        purpose="measurement",
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(_dispatch, job)
        b = pool.submit(_dispatch, job.model_copy(update={"purpose": "verification"}))
        left, right = a.result(), b.result()
    record = DiagnosticRecord(
        plan=plan,
        measurement=left,
        verification=right,
        fields=tuple(
            FieldValue(
                field=r.field,
                ordinal=r.ordinal,
                execution=left.execution,
                outcome=r.outcome,
            )
            for r in left.observations
        ),
    )
    verify_record(plan, auth, raw, record, device)
    data = canonical_json_bytes(record)
    with path.open("xb") as stream:
        stream.write(data)
    return DiagnosticRef(authorization=auth, identity=FileIdentity.from_bytes(data))


def reload(
    plan: DiagnosticPlan,
    reference: DiagnosticRef,
    *,
    root: Path,
    artifact: Path,
    binary: Path,
    store: Path,
) -> DiagnosticRecord:
    """Reload the original execution without rescoring."""
    auth = reference.authorization
    path = store / auth.origin.file
    if path.with_name("authorization.json").read_bytes() != canonical_json_bytes(auth):
        raise VerificationError("diagnostic binding lost its invocation authorization")
    data = path.read_bytes()
    if FileIdentity.from_bytes(data) != reference.identity:
        raise VerificationError("diagnostic binding file changed")
    try:
        record = DiagnosticRecord.model_validate_json(data)
    except ValueError as exc:
        raise VerificationError("invalid invocation evidence or outcome") from exc
    probe = _check_inputs(root, plan, binary)
    verify_record(plan, auth, artifact.read_bytes(), record, probe)
    return record
