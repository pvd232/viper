"""Publish and replay one occurrence using the existing scientific registry."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import struct
from contextlib import closing, contextmanager
from contextvars import ContextVar
from typing import Annotated, Literal, overload
from uuid import uuid4

from pydantic import AwareDatetime, Field, TypeAdapter

from . import _measurement, _rational_spec, _result
from . import ontology as o
from ._batch_publication import _checked, _complete, _start
from ._deferred import (
    _export,
    _portable_results,
    _portable_run,
    _registered,
    _source,
    _verification_storage,
    metrics,
    runs,
    verification,
)
from ._metric_batch import exact, selected_fields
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
from .evidence import VerificationError, VerifiedRunResult
from .ids import MetricId, RunId, StageId
from .repository import resolve_path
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


_upstream: ContextVar[dict | None] = ContextVar("stage_inputs", default=None)
_scope: ContextVar[tuple | None] = ContextVar("stage_scope", default=None)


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
def stage_results(root, *, scope=None, upstream=None):
    """Import only declared result closures before entering the file boundary."""
    sources = upstream or {}
    refs = tuple(
        dict.fromkeys(
            o.ArtifactRef(digest=digest)
            for _, streams in sources.values()
            for digests in streams.values()
            for digest in digests
        )
    )
    with closing(sqlite3.connect(":memory:")) as db:
        if refs:
            if scope is None:
                raise VerificationError("upstream results require a stage scope")
            with ArtifactStore(root).transaction() as records:
                snapshot = _measurement.metric_evidence(records, refs)
            imported = _measurement.metric_snapshot(db, snapshot, writable=True)
            for stage, streams in sources.values():
                for computation, digests in streams.items():
                    metric_id = metrics.metric_definition(computation).metric_id
                    for position, digest in enumerate(digests):
                        ref = o.ArtifactRef(digest=digest)
                        row = imported.read(ref, o.Result)
                        app = imported.read(row.producer, o.Application)
                        coords = _recording(imported, row, app, batch=True)
                        if coords is None or coords[:5] != (
                            *scope[:2],
                            stage,
                            metric_id,
                            position,
                        ):
                            raise VerificationError(
                                "different upstream result occurrence"
                            )
            db.commit()
        else:
            o.Records(db, initialize=True)
        token = _active.set(db)
        inputs = _upstream.set(sources)
        current = _scope.set((scope, frozenset(ref.digest for ref in refs)))
        try:
            yield
        finally:
            _scope.reset(current)
            _upstream.reset(inputs)
            _active.reset(token)
        if db.execute("SELECT 1 FROM records LIMIT 1").fetchone():
            with ArtifactStore(root).transaction(write=True) as records:
                records.retain(db)


def upstream_result(name, computation, position):
    """Resolve an exact occurrence by input name and frozen callable identity."""
    source = (_upstream.get() or {}).get(name)
    if source is None or computation not in source[1]:
        raise ValueError("input does not provide the requested computation")
    digests = source[1][computation]
    if position is None:
        if len(digests) != 1:
            raise ValueError("multiple results for this input, specify position")
        position = 0
    if type(position) is not int or not 0 <= position < len(digests):
        raise ValueError("invalid upstream result position")
    return load(o.ArtifactRef(digest=digests[position]))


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
    coords = metrics.recording_coordinates(stamp, metric_id, position, named)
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


def _verified_run(run_id: RunId) -> VerifiedRunResult:
    """Use the workspace's trusted source for both local and relocated evidence."""
    store = ArtifactStore()
    root = store.repository_root
    archive = root / ".viper" / "bundles" / run_id
    if archive.exists() or archive.is_symlink():
        manifest = resolve_path(
            root, f".viper/bundles/{run_id}/manifest.json", operation="read"
        )
        _, verified = _export.verify_bundle(manifest.parent, root=root)
        return verified
    reference = runs.resolve(run_id, root=root)
    policy, source = _source.run_source_policy(root, None)
    with _source.RunFetcher(
        root, store, next(iter(policy.trusted_source_repositories)), local_source=source
    ) as fetcher:
        return verification.VerificationSession(
            policy, _verification_storage.RecordResolver(fetcher)
        ).verify_run_reference(reference)


_sessions: ContextVar[dict | None] = ContextVar("verification_session", default=None)


@contextmanager
def verification_session():
    """Limit verified run and membership reuse to a single publication call."""
    token = _sessions.set({})
    try:
        yield
    finally:
        _sessions.reset(token)


def _membership(run_id):
    cache = _sessions.get()
    if cache is not None and run_id in cache:
        return cache[run_id]
    verified = _verified_run(run_id)
    index = {}
    for row in verified.measurements:
        entry = metrics.stage_recording(row)
        if entry is not None:
            if entry.ref.digest in index:
                raise VerificationError("duplicate measurement in sealed run")
            index[entry.ref.digest] = (row, entry)
    if cache is not None:
        cache[run_id] = verified, index
    return verified, index


def require_stage_membership(stored: o.Result) -> None:
    """Require this exact occurrence in a successful stage's sealed stream."""
    if stored.metric_id is None or _active.get() is not None:
        raise VerificationError("publication requires a verified stage measurement")
    with _records() as records:
        app = records.read(stored.producer, o.Application)
        coords, evidence = _specification_record(records, stored.ref, stored, app)
    run_id, attempt, stage = coords[:3]
    try:
        verified, index = _membership(run_id)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        raise VerificationError(
            "publication requires a verified stage measurement"
        ) from exc
    if (
        verified.plan.run.run_id == run_id
        and verified.result.status == "succeeded"
        and verified.result.successful_attempt_id == attempt
        and stage in verified.resolved_stages
        and stage not in verified.reuse
    ):
        pair = index.get(stored.ref.digest)
        if pair is not None:
            row, entry = pair
            if (
                entry.ref == stored.ref
                and entry.observation == evidence
                and row.fields == stored.fields
                and metrics.recording_coordinates(
                    row.producer, entry.metric_id, entry.position, entry.named
                )
                == coords
            ):
                return
    raise VerificationError("measurement is absent from the successful stage")


def _specification_record(records, ref, metric, app, *, expected=None):
    """Authenticate the occurrence and each direct argument in its frozen call."""
    coords, observation, _ = _certificate(records, ref, metric, app, expected=expected)
    return coords, observation


def selected_parent(records, ref, coords):
    """Resolve one certified parent without recursively traversing the graph.

    Each parent receives its own input validation in the sealed stage and
    topological replay. A cached payload never skips the edge's type or scope.
    """
    if len(ref.selector) != 1 or type(ref.selector[0]) is not str:
        raise ValueError("expected a single named result field")
    parent = o.ArtifactRef(digest=ref.digest)
    cache = _sessions.get()
    key = ("parent", records, parent.digest)
    if cache is not None and key in cache:
        previous, observation, app, payload = cache[key]
    else:
        row = records.read(parent, o.Result)
        app = records.read(row.producer, o.Application)
        previous, observation, payload = _certificate(
            records, parent, row, app, follow=False
        )
        if cache is not None:
            cache[key] = previous, observation, app, payload
    if previous[:2] != coords[:2]:
        raise ValueError("selected result belongs to a different run or attempt")
    if previous[2] != coords[2]:
        # A closure may contain grandparents. Only direct upstream streams
        # can supply new arguments. Replay checks each original consumer
        # independently against the frozen plan in verify_attempt_files.
        context = _scope.get()
        if context is not None:
            current, direct = context
            if (current is None or current == coords[:3]) and ref.digest not in direct:
                raise ValueError("selected result is not a declared stage input")
        return observation, app, payload
    # Position belongs to one declared computation's stream. The stage has
    # no shared counter across computations, even when steps happen to match.
    if previous[3] == coords[3] and previous[4] >= coords[4]:
        raise ValueError("selected result must precede the consumer in its stream")
    return observation, app, payload


def _certificate(records, ref, metric, app, *, expected=None, follow=True):
    """Validate the issued proof and recover authoritative scientific data."""
    payload = None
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
        or definition.purpose != "metric"
        or tuple(k for k, _ in app.arguments) != definition.inputs
        or tuple(k for k, _ in values) != definition.outputs
        or verdict.fields.reason != scope.format
        or checker.outputs != ("verdict",)
        or any(ref.selector for _, ref in call.arguments)
        or definition.nullable
    ):
        raise VerificationError("invalid stage verification scope")
    dependencies = ()
    if scope.format == "viper/registered-computation/1":
        try:
            spec, identity, payload = _registered.validate(
                definition, coords, scope, values
            )
            if follow:
                _, dependencies = _registered._inputs(records, spec, app, coords)
        except ValueError as exc:
            raise VerificationError(str(exc)) from exc
        kind = "registered"
        name, digest = spec.specification, spec.sha256
        input_format = None
    elif scope.format == "viper/boolean-rates/1" and len(body) == 7:
        kind = "boolean-rates"
        name, _, inputs, outputs, _, digest, identity = body
        if (
            inputs != list(definition.inputs[:-1])
            or outputs != list(definition.outputs)
            or not coords[-1]
        ):
            raise VerificationError("different Boolean rate signature")
        input_format = "viper/boolean-column/1"
    elif scope.format == _rational_spec._FORMAT and len(body) == 7:
        kind = "rational"
        name, digest, identity, packet, *_ = body
        request = json.loads(packet) if type(packet) is str else None
        if (
            type(request) is not dict
            or request.get("inputs") != list(definition.inputs[:-1])
            or definition.outputs != ("value",)
            or coords[-1]
        ):
            raise VerificationError("different rational signature")
        try:
            dependencies = _rational_spec.validate(
                records, app, coords, body, follow=follow
            )
        except (ValueError, TypeError, KeyError) as exc:
            raise VerificationError(
                "invalid rational inputs or required sources"
            ) from exc
        input_format = None
    else:
        raise VerificationError("unsupported stage specification scope")
    if (
        identity != definition.implementation
        or input_format is not None
        and any(
            arg.selector or records.read(arg, o.Data).format != input_format
            for _, arg in app.arguments[:-1]
        )
    ):
        raise VerificationError("different stage specification inputs")
    observation = SpecificationObservation(
        kind=kind,
        dependencies=dependencies,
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
    if follow:
        cache = _sessions.get()
        if cache is not None:
            cache[("parent", records, ref.digest)] = coords, observation, app, payload
    return coords, observation, payload


def publish_stage_batch(owner, values, checker, verify, reason, coordinates):
    """Use the standalone verifier and retain its exact receipt beside the stage."""
    if _active.get() is None:
        raise VerificationError("expected an active stage")
    rows, scope = _checked(values, verify)
    with _records(write=True) as records:
        _, (ref,) = _complete(records, owner, rows, checker, scope, reason)
        metric = records.read(ref, o.Result)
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
    if obs.reason == "unverified_lean":
        if len(metric.fields) != 1:
            raise VerificationError("expected one Lean result")
        value = struct.unpack(">d", metric.fields[0][1].to_bytes(8, "big"))[0]
        if (
            not value.is_integer()
            or abs(value) >= 2**53
            or metric.fields[0][1] == 1 << 63
            or hashlib.sha256(str(int(value)).encode()).hexdigest() != obs.sources[-1]
        ):
            raise VerificationError("recorded value differs from Lean output")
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
    ref, obs = detail.ref, detail.observation
    metric = records.read(ref, o.Result)
    app = records.read(metric.producer, o.Application)
    coords = metrics.recording_coordinates(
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
        metric = o.Result(producer=producer, fields=observed.words)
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
) -> o.Result: ...


def native(
    result: Result, *, stage=None, include_result: bool = False
) -> o.ArtifactRef | o.Result:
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
        metric = o.Result(producer=producer, fields=fields)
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


def _bind(metric, ref, *, exact=None, native=None, stage=None) -> o.Result:
    """Attach the issued reference and evidence without changing the stored result."""
    details: dict[str, object] = {}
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
    attributes = tuple(details.get(key) for key in _result.ISSUED_ATTRIBUTES)
    details["_payload"] = (metric.producer, metric.fields, ref, attributes, None)
    return metric.model_copy(update=details)


def load(ref: o.ArtifactRef) -> o.Result:
    if not isinstance(ref, o.ArtifactRef) or ref.selector:
        raise VerificationError("load expects a whole metric reference")
    with _records() as records:
        metric = records.read(ref, o.Result)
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
            context = _scope.get()
            if context is not None:
                current, direct = context
                if (
                    current is not None
                    and current != coords[:3]
                    and ref.digest not in direct
                ):
                    raise ValueError("result is not a declared stage input")
            issued = _bind(metric, ref, exact=obs.exact, stage=coords)
            if obs.kind == "registered":
                return _result.attach(issued, _registered.restore(records, ref))
            return issued
        if records.lookup("portable", ref.digest) is None:
            return checked_fields(records, ref) or _bind(metric, ref)

    return _bind(metric, ref, exact=tuple(_portable_run.evidence(ref).exact.items()))


def audit(ref: o.ArtifactRef) -> o.VerificationResult:
    """Re-execute the recorded expression on its immutable selected source words."""
    if not isinstance(ref, o.ArtifactRef) or ref.selector:
        raise VerificationError("audit expects a whole metric reference")
    with _records() as records:
        metric = records.read(ref, o.Result)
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
        return _portable_results.audit_metric(ref)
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
    metric = records.read(ref, o.Result)
    app = records.read(metric.producer, o.Application)
    return _check(records, ref, metric, app, proof)[1]


def checked_fields(records: o.Records, ref: o.ArtifactRef) -> o.Result | None:
    """Recover a checked occurrence, preserving its full numerical evidence."""
    fields = selected_fields(records, ref)
    if fields is None:
        return None
    return _bind(records.read(ref, o.Result), ref, exact=fields)
