"""Publish and replay one occurrence using the existing scientific registry."""

from __future__ import annotations

import json
import sqlite3
import struct
from contextlib import closing, contextmanager
from contextvars import ContextVar
from typing import Annotated, Literal, overload
from uuid import uuid4

from pydantic import AwareDatetime, Field, TypeAdapter

from . import ontology as o
from ._batch_publication import _checked, _complete, _start
from ._metric_batch import exact
from ._metric_call import (
    BoundPlan,
    NativeObservation,
    PortableObservation,
    Result,
    SpecificationObservation,
)
from ._metric_numpy import (
    _Call,
    _checker_pin,
    execute_call,
    replay_call,
    validate_traces,
)
from ._ontology import Position, Recording
from .evidence import VerificationError
from .ids import MetricId, RunId, StageId
from .storage import ArtifactStore

_REQUEST = "viper/array-request/1"
_RECEIPT = "viper/array-evidence/1"
_NATIVE = "viper/native-observation/1"
_RECORDING = "viper/metric-recording/1"
_COORDINATES = TypeAdapter(
    tuple[
        RunId,
        Annotated[int, Field(gt=0)],
        StageId,
        MetricId,
        Position,
        Position | None,
        Position | None,
        AwareDatetime,
        bool,
    ]
)


_active: ContextVar[sqlite3.Connection | None] = ContextVar(
    "metric_workspace", default=None
)


def require_workspace() -> None:
    """Resolve the destination before a native function can cause side effects."""
    if _active.get() is None:
        ArtifactStore()


@contextmanager
def _records(*, write=False):
    connection = _active.get()
    if connection is not None:
        with connection:
            yield o.Records(connection)
    else:
        with ArtifactStore().transaction(write=write) as records:
            yield records


@contextmanager
def stage_results(root):
    """Keep staged writes in memory until declared access closes successfully."""
    with closing(sqlite3.connect(":memory:")) as db:
        o.Records(db, initialize=True)
        token = _active.set(db)
        try:
            yield
        finally:
            _active.reset(token)
        if db.execute("SELECT 1 FROM records LIMIT 1").fetchone():
            with ArtifactStore(root).transaction(write=True) as records:
                records.retain(db)


def _coordinates(records, stage):
    if stage is None:
        return ()
    data = o.Data(
        format=_RECORDING,
        content=json.dumps(stage, separators=(",", ":")).encode(),
    )
    return (("recording", records.publish(data)),)


def _recording(records, metric, app, *, expected=None, batch=False):
    """Decode the same immutable recording for result loading and run verification."""
    from .metrics import recording_coordinates  # noqa: PLC0415

    if not batch and len(app.arguments) == 1 and expected is None:
        return None
    if (
        (len(app.arguments) < 2 if batch else len(app.arguments) != 2)
        or app.arguments[-1][0] != "recording"
        or app.arguments[-1][1].selector
    ):
        raise VerificationError("expected a whole stage recording")
    data = records.read(app.arguments[-1][1], o.Data)
    if data.format != _RECORDING:
        raise VerificationError("unknown stage recording")
    try:
        run, attempt, stage, metric_id, position, epoch, step, measured_at, named = (
            _COORDINATES.validate_json(data.content, strict=True)
        )
        stamp = Recording(
            run_id=run,
            attempt_id=attempt,
            stage_id=stage,
            epoch=epoch,
            step=step,
            measured_at=measured_at,
        )
    except ValueError as exc:
        raise VerificationError("invalid stage recording") from exc
    coords = recording_coordinates(stamp, metric_id, position, named)
    if (
        (expected is not None and coords != expected)
        or json.dumps(coords, separators=(",", ":")).encode() != data.content
        or (not named and tuple(k for k, _ in metric.fields) != ("value",))
    ):
        raise VerificationError("different stage or recorded fields")
    return coords


def issue_stage_batch(definition, mapping, coordinates):
    """Commit the proof inputs and coordinates in the stage's active registry."""
    if _active.get() is None:
        raise VerificationError("expected an active stage")
    if tuple(mapping) != definition.inputs or "recording" in mapping:
        raise VerificationError("invalid stage specification inputs")
    stage_definition = definition.model_copy(
        update={"inputs": (*definition.inputs, "recording")}
    )
    with _records(write=True) as records:
        row = {**mapping, **dict(_coordinates(records, coordinates))}
        return _start(records, stage_definition, (row,), 1)


def _issued_call(
    records: o.Records, ref: o.ArtifactRef, producer: o.ArtifactRef
) -> o.Application:
    """Check the complete registered origin of a single measurement or verdict."""
    owner = o.ArtifactRef(digest=producer.digest)
    execution = records.read(owner, o.Execution)
    assignment = records.read(execution.assignment, o.Assignment)
    if (
        producer != owner.select(0)
        or len(assignment.calls) != 1
        or len(execution.starts) != 1
        or records.lookup("assignment", assignment.scope) != execution.assignment
        or records.lookup("execution", execution.assignment.digest) != owner
        or records.lookup("result", execution.assignment.digest, 0) != ref
        or records.lookup("worker", execution.starts[0]) != owner
    ):
        raise VerificationError("different measurement or verification occurrence")
    return assignment.calls[0]


def _specification_record(records, ref, metric, app, *, expected=None):
    """Authenticate a single-call batch, its verifier and original stage identity."""
    coords = _recording(records, metric, app, expected=expected, batch=True)
    if coords is None:
        raise VerificationError("missing stage recording")
    owner = o.ArtifactRef(digest=metric.producer.digest)
    checks = records.checks(owner)
    if (
        len(checks) != 1
        or _issued_call(records, ref, metric.producer) != app
        or records.lookup("authorization", ref.digest) is not None
        or any(
            records.read(c, o.VerificationResult).fields.decision == "failed"
            for c in records.checks(ref)
        )
    ):
        raise VerificationError("different stage specification occurrence")
    (values,) = exact(records, owner, checks[0])
    verdict = records.read(checks[0], o.VerificationResult)
    call = _issued_call(records, checks[0], verdict.producer)
    checker = records.read(call.definition, o.Definition)
    scope = records.read(call.arguments[1][1], o.Data)
    definition = records.read(app.definition, o.Definition)
    body = json.loads(scope.content)
    if (
        type(body) is not list
        or verdict.fields.reason != scope.format
        or checker.outputs != ("verdict",)
        or any(ref.selector for _, ref in call.arguments)
        or definition.nullable
    ):
        raise VerificationError("invalid stage verification scope")
    if scope.format == "viper/boolean-rates/1" and len(body) == 7:
        kind = "boolean-rates"
        name, _, inputs, outputs, _, digest, identity = body
        if (
            inputs != list(definition.inputs[:-1])
            or outputs != list(definition.outputs)
            or not coords[-1]
        ):
            raise VerificationError("different Boolean rate signature")
        input_format = "viper/boolean-column/1"
    elif scope.format == "viper/rational-specification/1" and len(body) == 5:
        kind = "rational"
        name, digest, identity, packet, _ = body
        request = json.loads(packet) if type(packet) is str else None
        if (
            type(request) is not dict
            or request.get("inputs") != list(definition.inputs[:-1])
            or definition.outputs != ("value",)
            or coords[-1]
        ):
            raise VerificationError("different rational signature")
        input_format = "viper/rational-input/1"
    else:
        raise VerificationError("unsupported stage specification scope")
    if identity != definition.implementation or any(
        arg.selector or records.read(arg, o.Data).format != input_format
        for _, arg in app.arguments[:-1]
    ):
        raise VerificationError("different stage specification inputs")
    observation = SpecificationObservation(
        kind=kind,
        definition=name,
        specification_sha256=digest,
        checker_sha256=checker.implementation,
        owner=owner.digest,
        plan=identity,
        receipt=checks[0].digest,
        fields=definition.outputs,
        exact=values,
        words=metric.fields,
    )
    return coords, observation


def publish_stage_batch(owner, values, checker, verify, reason, coordinates):
    """Use the standalone verifier and retain its exact receipt beside the stage."""
    if _active.get() is None:
        raise VerificationError("expected an active stage")
    rows, scope = _checked(values, verify)
    with _records(write=True) as records:
        _, (ref,) = _complete(records, owner, rows, checker, scope, reason)
        metric = records.read(ref, o.MetricResult)
        app = records.read(metric.producer, o.Application)
        coords, obs = _specification_record(
            records, ref, metric, app, expected=coordinates
        )
        measured = _bind(metric, ref, exact=obs.exact, stage=coords)
        fields = tuple((key, float(q)) for key, q in obs.exact)
        return measured, Result(fields, obs, named=coords[-1])


def _native_observation(records, ref, metric, app):
    """Resolve one native producer and check its immutable observation and bindings."""
    if tuple(k for k, _ in app.arguments) not in (
        ("observation",),
        ("observation", "recording"),
    ):
        raise VerificationError("unexpected native arguments")
    saved = records.read(app.arguments[0][1], o.Data)
    if saved.format != _NATIVE:
        raise VerificationError("unexpected native observation")
    obs = NativeObservation.model_validate_json(saved.content)
    owner = o.ArtifactRef(digest=metric.producer.digest)
    execution = records.read(owner, o.Execution)
    assignment = records.read(execution.assignment, o.Assignment)
    if (
        assignment.scope != obs.owner
        or assignment.calls != (app,)
        or metric.producer != owner.select(0)
        or len(execution.starts) != 1
        or records.lookup("assignment", obs.owner) != execution.assignment
        or records.lookup("execution", execution.assignment.digest) != owner
        or records.lookup("worker", execution.starts[0]) != owner
        or records.lookup("result", execution.assignment.digest) != ref
        or records.read(app.definition, o.Definition).implementation != obs.plan
        or records.lookup("authorization", ref.digest) is not None
        or records.checks(ref)
        or obs.fields != tuple(k for k, _ in metric.fields)
    ):
        raise VerificationError("different native metric occurrence")
    return obs


def validate_recording(records, row, detail):
    """Require the same registered owner, occurrence, coordinates and field order."""
    from .metrics import recording_coordinates  # noqa: PLC0415

    ref, obs = detail.ref, detail.observation
    metric = records.read(ref, o.MetricResult)
    app = records.read(metric.producer, o.Application)
    coords = recording_coordinates(
        row.producer, detail.metric_id, detail.position, detail.named
    )
    if metric.fields != row.fields:
        raise o.PublicationError("different stage or recorded fields")
    try:
        if isinstance(obs, SpecificationObservation):
            _, actual = _specification_record(
                records, ref, metric, app, expected=coords
            )
            if actual != obs:
                raise o.PublicationError("different stage specification receipt")
            return
        _recording(records, metric, app, expected=coords)
        if isinstance(obs, PortableObservation):
            if expression(records, ref) != obs:
                raise o.PublicationError("different verified metric occurrence")
        elif _native_observation(records, ref, metric, app) != obs:
            raise o.PublicationError("different native metric occurrence")
    except VerificationError as exc:
        raise o.PublicationError(str(exc)) from exc


def _verdict(
    records,
    subject,
    evidence,
    observation,
    decision: Literal["passed", "failed", "inconclusive"] = "passed",
    reason="exact-expression-v2",
):
    scope = records.publish(
        o.Data(format="viper/exact-expression/2", content=observation.plan.encode())
    )
    producer = records.begin_call(
        "verification",
        observation.checker_sha256,
        (("subject", subject), ("scope", scope), ("evidence", evidence)),
        ("verdict",),
        uuid4().hex,
        (uuid4().hex,),
    )
    check = o.VerificationResult(
        producer=producer, fields=o.Verdict(decision=decision, reason=reason)
    )
    records.link_check(subject, records.complete(check))
    return check.model_copy(
        update={"_subject": subject, "_payload": (check.producer, check.fields)}
    )


def publish(plan: BoundPlan, owner: str, *, include_result: bool = False, stage=None):
    """Issue before dispatch. Commit outcome and verdict together after verification."""
    if plan.expression is None:
        raise VerificationError("missing certified expression")
    starts = (uuid4().hex, uuid4().hex)
    call = replay_call(plan.expression, plan.digest, plan.sources, owner).model_copy(
        update={"starts": starts}
    )
    with _records(write=True) as records:
        request = records.publish(
            o.Data(format=_REQUEST, content=call.model_dump_json().encode())
        )
        producer = records.begin_call(
            "metric",
            call.source_sha256,
            (("request", request), *_coordinates(records, stage)),
            plan.fields,
            owner,
            starts,
        )
    result = execute_call(call)
    observed = result.evidence
    if not isinstance(observed, PortableObservation) or observed.executions != starts:
        raise VerificationError("unexpected metric worker identities")
    with _records(write=True) as records:
        metric = o.MetricResult(producer=producer, fields=observed.words)
        ref = records.complete(metric)
        proof = records.attach(
            "authorization",
            ref,
            o.Data(format=_RECEIPT, content=observed.model_dump_json().encode()),
        )
        _verdict(records, ref, proof, observed)
        if include_result:
            return _bind(metric, ref, exact=observed.exact, stage=stage), result
        return ref


@overload
def native(
    result: Result, *, stage=None, include_result: Literal[False] = False
) -> o.ArtifactRef: ...


@overload
def native(
    result: Result, *, stage=None, include_result: Literal[True]
) -> o.MetricResult: ...


def native(
    result: Result, *, stage=None, include_result: bool = False
) -> o.ArtifactRef | o.MetricResult:
    """Record a native observation without issuing a numerical certificate."""
    obs = result.evidence
    if not isinstance(obs, NativeObservation):
        raise VerificationError("expected native observation")
    fields = tuple(
        (name, int.from_bytes(struct.pack(">d", x), "big")) for name, x in result.fields
    )
    with _records(write=True) as records:
        receipt = records.publish(
            o.Data(format=_NATIVE, content=obs.model_dump_json().encode())
        )
        producer = records.begin_call(
            "metric",
            obs.plan,
            (("observation", receipt), *_coordinates(records, stage)),
            obs.fields,
            obs.owner,
            (uuid4().hex,),
        )
        metric = o.MetricResult(producer=producer, fields=fields)
        ref = records.complete(metric)
        return _bind(metric, ref, native=obs, stage=stage) if include_result else ref


def _check(records, ref, metric, app, proof):
    data = records.read(proof, o.Data)
    if data.format != _RECEIPT or tuple(k for k, _ in app.arguments) not in (
        ("request",),
        ("request", "recording"),
    ):
        raise VerificationError("unknown metric evidence")
    original = records.read(app.arguments[0][1], o.Data)
    if original.format != _REQUEST:
        raise VerificationError("unknown metric request")
    call = _Call.model_validate_json(original.content)
    obs = PortableObservation.model_validate_json(data.content)
    execution = records.read(o.ArtifactRef(digest=metric.producer.digest), o.Execution)
    if (
        obs.words != metric.fields
        or obs.owner != call.owner
        or obs.plan != call.plan
        or obs.source_sha256 != call.source_sha256
        or obs.sources != call.sources
        or obs.checker_sha256 != call.request.checker.sha256
        or obs.framework != call.framework
        or obs.frontend_version != call.frontend_version
        or obs.numpy_version != call.numpy_version
        or obs.fields != tuple(k for k, _ in call.request.fields)
        or obs.executions != call.starts
        or execution.starts != call.starts
        or records.lookup("assignment", call.owner) != execution.assignment
        or records.read(app.definition, o.Definition).implementation
        != call.source_sha256
        or records.lookup("result", execution.assignment.digest, 0) != ref
    ):
        raise VerificationError("changed metric, producer or request")
    validate_traces(call, obs)
    checks = records.checks(ref)
    if not checks:
        raise VerificationError("missing verification")
    check = records.read(checks[0], o.VerificationResult)
    checked = records.read(check.producer, o.Application)
    if (
        check.fields.decision != "passed"
        or checked.arguments
        != (
            ("subject", ref),
            (
                "scope",
                o.reference(
                    o.Data(format="viper/exact-expression/2", content=obs.plan.encode())
                ),
            ),
            ("evidence", proof),
        )
        or records.read(checked.definition, o.Definition).implementation
        != obs.checker_sha256
    ):
        raise VerificationError("invalid verification subject")
    if any(
        records.read(c, o.VerificationResult).fields.decision == "failed"
        for c in checks[1:]
    ):
        raise VerificationError("contradictory metric replay")
    return call, obs


def _bind(metric, ref, *, exact=None, native=None, stage=None) -> o.MetricResult:
    """Attach the issued reference and evidence without changing the stored result."""
    details: dict[str, object] = {"_payload": (metric.producer, metric.fields, ref)}
    if stage is not None:
        _, _, _, metric_id, _, epoch, step, _, _ = stage
        details.update(_metric_id=metric_id, _epoch=epoch, _step=step)
    if native is not None:
        details.update(
            _status="native",
            _reason=native.reason,
            _line=native.line,
            _operation=native.operation,
        )
    elif exact is not None:
        if (
            tuple(
                (
                    k,
                    None
                    if x is None
                    else int.from_bytes(struct.pack(">d", float(x)), "big"),
                )
                for k, x in exact
            )
            != metric.fields
        ):
            raise VerificationError("exact values disagree with recorded fields")
        details.update(_exact=tuple(exact), _status="certified")
    return metric.model_copy(update=details)


def load(ref: o.ArtifactRef) -> o.MetricResult:
    if not isinstance(ref, o.ArtifactRef) or ref.selector:
        raise VerificationError("load expects a whole metric reference")
    with _records() as records:
        metric = records.read(ref, o.MetricResult)
        app = records.read(metric.producer, o.Application)
        proof = records.lookup("authorization", ref.digest)
        if proof is not None:
            _, obs = _check(records, ref, metric, app, proof)
            return _bind(
                metric, ref, exact=obs.exact, stage=_recording(records, metric, app)
            )
        if tuple(k for k, _ in app.arguments) in (
            ("observation",),
            ("observation", "recording"),
        ):
            native_obs = _native_observation(records, ref, metric, app)
            return _bind(
                metric, ref, native=native_obs, stage=_recording(records, metric, app)
            )
        if len(app.arguments) >= 2 and app.arguments[-1][0] == "recording":
            coords, obs = _specification_record(records, ref, metric, app)
            return _bind(metric, ref, exact=obs.exact, stage=coords)
        if records.lookup("portable", ref.digest) is None:
            return checked_fields(records, ref) or _bind(metric, ref)
    from ._portable_run import evidence  # noqa: PLC0415

    return _bind(metric, ref, exact=tuple(evidence(ref).exact.items()))


def audit(ref: o.ArtifactRef) -> o.VerificationResult:
    """Re-execute the recorded expression on its immutable selected source words."""
    if not isinstance(ref, o.ArtifactRef) or ref.selector:
        raise VerificationError("audit expects a whole metric reference")
    with _records() as records:
        metric = records.read(ref, o.MetricResult)
        proof = records.lookup("authorization", ref.digest)
        if proof is not None:
            checked_request = _check(
                records,
                ref,
                metric,
                records.read(metric.producer, o.Application),
                proof,
            )
        else:
            if records.lookup("portable", ref.digest) is None:
                raise VerificationError("this result has no replayable expression")
            checked_request = None
    if checked_request is None:
        from ._portable_results import audit_metric  # noqa: PLC0415

        return audit_metric(ref)
    call, obs = checked_request
    replay = call.model_copy(
        update={"owner": uuid4().hex, "starts": (uuid4().hex, uuid4().hex)}
    )
    try:
        if _checker_pin() != call.request.checker:
            raise VerificationError("original checker unavailable")
        checked = execute_call(replay).evidence
        if not isinstance(checked, PortableObservation):
            raise VerificationError("unexpected native replay")
    except (VerificationError, OSError) as exc:
        # Keep the failed attempt distinct from the numerical certificate.
        with _records(write=True) as records:
            trace = records.publish(
                o.Data(
                    format="viper/audit-attempt/1",
                    content=replay.model_dump_json().encode(),
                )
            )
            _verdict(
                records, ref, trace, obs, "inconclusive", str(exc) or type(exc).__name__
            )
        raise
    same = checked.exact == obs.exact and checked.words == obs.words
    with _records(write=True) as records:
        fresh = records.publish(
            o.Data(format=_RECEIPT, content=checked.model_dump_json().encode())
        )
        if not same:
            return _verdict(
                records, ref, fresh, checked, "failed", "metric replay differs"
            )
        return _verdict(records, ref, fresh, checked)


def read_references(ref, purpose):
    """Validate the producing purpose before interpreting named references."""
    if not isinstance(ref, o.ArtifactRef) or ref.selector:
        raise VerificationError("expected a whole published reference")
    with _records() as records:
        result = records.read(ref, o.ReferenceResult)
        app = records.read(result.producer, o.Application)
        definition = records.read(app.definition, o.Definition)
        if definition.purpose != purpose or definition.outputs != tuple(
            k for k, _ in result.fields
        ):
            raise VerificationError(f"expected a {purpose} result")
        for _, member in result.fields:
            records.resolve(member)
        return result


def expression(records, ref):
    """Read a callable measurement inside the caller’s existing registry snapshot."""
    proof = records.lookup("authorization", ref.digest)
    if proof is None:
        return None
    metric = records.read(ref, o.MetricResult)
    app = records.read(metric.producer, o.Application)
    return _check(records, ref, metric, app, proof)[1]


def checked_fields(records: o.Records, ref: o.ArtifactRef) -> o.MetricResult | None:
    """Recover a checked occurrence, preserving its full numerical evidence."""
    from ._metric_batch import selected_fields  # noqa: PLC0415

    fields = selected_fields(records, ref)
    if fields is None:
        return None
    return _bind(records.read(ref, o.MetricResult), ref, exact=fields)
