"""Register immutable owners and resolve their ordered selections.

The workspace registry is the trust boundary. A successful lookup authenticates
the stored record. Numerical verification requires independent evidence.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any, TypeVar, cast
from uuid import uuid4

from pydantic import BaseModel

from ._deferred import _registered, _result
from ._ontology import (
    Application,
    ArtifactRef,
    Assignment,
    Data,
    Definition,
    Execution,
    History,
    Purpose,
    ReferenceResult,
    Result,
    Verdict,
    VerificationResult,
    _Result,
)
from ._projections import OUTPUT_KIND, PRODUCTS, PROJECTIONS, RECORDS, WIRE_SHAPES
from ._schema import ProtocolModel
from ._storage_registry import StorageRegistry

__all__ = [
    "Application",
    "ArtifactRef",
    "Assignment",
    "Data",
    "Definition",
    "Execution",
    "History",
    "PublicationError",
    "Records",
    "ReferenceResult",
    "Result",
    "Verdict",
    "VerificationResult",
    "reference",
    "project",
    "recover",
]

# Tags are independent of Python module names and the physical store.
_TAGS: dict[str, type[ProtocolModel]] = {
    "definition": Definition,
    "application": Application,
    "assignment": Assignment,
    "execution": Execution,
    "data": Data,
    "metric": Result,
    "references": ReferenceResult,
    "verification": VerificationResult,
    "history": History,
}
_KINDS = {model: tag for tag, model in _TAGS.items()}
_A = TypeVar("_A")


class PublicationError(RuntimeError):
    """An owner, producer, payload or selector failed authentication."""


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _encode(value: ProtocolModel) -> bytes:
    if isinstance(value, Result) and value.producer is None:
        raise PublicationError("a direct calculation has no issued producer")
    tag = _KINDS.get(type(value))
    if tag is None:
        raise PublicationError("unknown record type")
    return json.dumps(
        ["viper", 1, tag, value.model_dump(mode="json", warnings="error")],
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def _decode(raw: bytes) -> ProtocolModel:
    try:
        magic, version, tag, obj = json.loads(raw)
        if (magic, version) != ("viper", 1):
            raise PublicationError("unknown protocol version")
        record = _TAGS[tag].model_validate_json(json.dumps(obj), strict=True)
        if _encode(record) != raw:
            raise PublicationError("noncanonical record")
        return record
    except (KeyError, TypeError, ValueError) as exc:
        raise PublicationError("malformed record") from exc


def reference(value: ProtocolModel) -> ArtifactRef:
    """Compute a candidate address. Only registry lookup proves publication."""
    return ArtifactRef(digest=_digest(_encode(value)))


def _check(ok: bool, reason: str) -> None:
    if not ok:
        raise PublicationError(reason)


def _unique(names: tuple[str, ...]) -> bool:
    return len(set(names)) == len(names)


def _layout(model: type) -> tuple[str, tuple[tuple[str, str], ...]]:
    """Expand inherited declarations in the same order as a Python model."""
    parts: dict[str, str] = {}
    concept = None
    for base in reversed(model.__mro__):
        name = f"{base.__module__}.{base.__name__}".split("[", 1)[0]
        if name in PROJECTIONS:
            concept, fields = PROJECTIONS[name]
            parts.update((key, part) for part, key in fields)
    if concept is None:
        raise PublicationError("unmapped declaration")
    if issubclass(model, BaseModel):
        # Pydantic resolves generic parameters and inherited order. Exclude
        # private trust state such as a verified run ID from reconstruction.
        if set(model.model_fields) != {k for k in parts if not k.startswith("_")}:
            raise PublicationError("different runtime model fields")
        return concept, tuple((parts[key], key) for key in model.model_fields)
    return concept, tuple((part, key) for key, part in parts.items())


# In-memory products are ordered named values. Their consumer supplies
# the adapter at recovery. Only behavioral host objects keep a class guard.
Projection = tuple[object, str, tuple[tuple[str, str, Any], ...]]


def _shape(model: type, concept: str) -> object:
    """Retain concrete generic parameters when a validator depends on them."""
    origin = model.__name__.partition("[")[0]
    if model.__module__ == ArtifactRef.__module__:
        if WIRE_SHAPES.get(origin) != concept:
            raise PublicationError("unregistered wire shape")
        if model in _KINDS:
            return _KINDS[model]
    elif f"{model.__module__}.{origin}" not in PRODUCTS:
        return model

    # Ordinary products have no nominal index. A shared Search or Result
    # still needs the type of query or field interpretation it carries.
    metadata = getattr(model, "__pydantic_generic_metadata__", None)
    return metadata["args"] if metadata else ()


def project(value: object) -> Projection:
    """Group the original values by semantic role, preserving all ordered names.

    This operation stays in memory. Storage endpoints, credentials and host
    objects retain their existing serialization and access policies.
    """
    concept, fields = _layout(type(value))
    return (
        _shape(type(value), concept),
        concept,
        tuple((role, key, getattr(value, key)) for role, key in fields),
    )


def recover(model: type[_A], projection: Projection) -> _A:
    """Reconstruct a protocol value through its own validators and declared order."""
    definition, concept, entries = projection
    _check(_shape(model, concept) == definition, "different projection signature")
    _check(
        (concept, tuple((role, key) for role, key, _ in entries)) == _layout(model),
        "incompatible projection",
    )
    payload = {key: value for _, key, value in entries}
    if issubclass(model, BaseModel):
        return cast(_A, model.model_validate(payload, by_name=True))
    if dataclasses.is_dataclass(model) and not isinstance(definition, type):
        # Trusted, in-memory planner rows only. This is never a wire decoder.
        return cast(_A, model(**payload))
    raise PublicationError("expected a checked product")


class Records:
    """Read or publish related records in one workspace transaction.

    Use store.read_record(ref, expected) or store.publish(record) for a single
    operation. Use store.transaction(write=True) to commit dependent records
    together or roll them all back on failure.
    """

    def __init__(self, connection: sqlite3.Connection, *, initialize: bool = False):
        """Retain only this transaction's authenticated owners."""
        if initialize:
            for statement in RECORDS:
                connection.execute(statement)
        self._db = connection
        self._cache: dict[str, ProtocolModel] = {}

    @classmethod
    @contextmanager
    def transaction(
        cls, registry: StorageRegistry, *, write: bool = False
    ) -> Generator[Records]:
        """Keep authenticated owners local to one atomic registry transaction."""
        with registry._transaction(write=write) as connection:
            yield cls(connection, initialize=write)

    def retain(self, pending: sqlite3.Connection) -> None:
        """Publish a completed stage after checking for collisions."""
        source = Records(pending)
        keys: dict[str, list[tuple[str, str, int]]] = {}
        for relation, owner, position, digest in pending.execute(
            "SELECT relation,owner,position,digest FROM bindings"
        ):
            keys.setdefault(digest, []).append((relation, owner, position))
        for (digest,) in pending.execute("SELECT digest FROM records"):
            self._register(source._owner(digest), *keys.get(digest, ()))

    def restore_document(self, digest: str, raw: bytes) -> None:
        """Merge an authenticated wire record without inventing a new address."""
        _check(_digest(raw) == digest, "restored record digest differs")
        _decode(raw)
        current = self._db.execute(
            "SELECT document FROM records WHERE digest=?", (digest,)
        ).fetchone()
        if current is None:
            self._db.execute("INSERT INTO records VALUES (?,?)", (digest, raw))
        else:
            _check(current[0] == raw, "restored record collides with local record")

    def restore_binding(
        self, relation: str, owner: str, position: int, digest: str
    ) -> None:
        """Preserve original binding coordinates, rejecting any conflicting history."""
        self._owner(digest)
        self._cache.clear()
        current = self._db.execute(
            "SELECT digest FROM bindings WHERE relation=? AND owner=? AND position=?",
            (relation, owner, position),
        ).fetchone()
        _check(
            current is None or current[0] == digest, f"conflicting {relation} binding"
        )
        self._db.execute(
            "INSERT OR IGNORE INTO bindings VALUES (?,?,?,?)",
            (relation, owner, position, digest),
        )

    def validate_restored(
        self, digests: set[str], bindings: set[tuple[str, str, int, str]]
    ) -> None:
        """Authenticate restored dependency closures and exact binding coordinates."""

        def require(relation: str, owner: str, position: int, ref: ArtifactRef) -> None:
            _check(
                self.lookup(relation, owner, position) == ref,
                "missing restored binding",
            )

        def result_position(value: _Result) -> tuple[str, int]:
            archived = isinstance(self._owner(value.producer.digest), Assignment)
            return self._validate(value, archived=archived)

        for digest in sorted(digests):
            self._cache.clear()
            record = self._owner(digest)
            ref = ArtifactRef(digest=digest)
            if isinstance(record, (Data, Definition, Application)):
                self.publish(record)
            elif isinstance(record, Assignment):
                _check(bool(record.calls), "empty restored assignment")
                for call in record.calls:
                    self._validate_call(call)
                require("assignment", record.scope, 0, ref)
            elif isinstance(record, Execution):
                request = self.read(record.assignment, Assignment)
                require("assignment", request.scope, 0, record.assignment)
                _check(
                    bool(record.starts) and _unique(record.starts),
                    "invalid restored starts",
                )
                require("execution", record.assignment.digest, 0, ref)
                for token in record.starts:
                    require("worker", token, 0, ref)
            elif isinstance(record, _Result):
                owner, position = result_position(record)
                require("result", owner, position, ref)
            elif isinstance(record, History):
                request = self.read(ArtifactRef(digest=record.scope), Assignment)
                _check(
                    len(request.calls) == len(record.observations),
                    "partial restored history",
                )
                require("history", record.scope, 0, ref)
                for position, observation in enumerate(record.observations):
                    target = (
                        observation
                        if isinstance(observation, ArtifactRef)
                        else ref.select(position)
                    )
                    require("result", record.scope, position, target)
                    row = (
                        self.read(observation, Result)
                        if isinstance(observation, ArtifactRef)
                        else observation
                    )
                    _check(
                        result_position(row) == (record.scope, position),
                        "invalid restored history position",
                    )
        for relation, owner, position, digest in sorted(bindings):
            self._cache.clear()
            ref = ArtifactRef(digest=digest)
            record = self._owner(digest)
            if relation == "assignment":
                valid = (
                    isinstance(record, Assignment)
                    and owner == record.scope
                    and position == 0
                )
            elif relation == "execution":
                valid = (
                    isinstance(record, Execution)
                    and owner == record.assignment.digest
                    and position == 0
                )
            elif relation == "worker":
                valid = (
                    isinstance(record, Execution)
                    and owner in record.starts
                    and position == 0
                )
            elif relation == "history":
                valid = (
                    isinstance(record, History)
                    and owner == record.scope
                    and position == 0
                )
            elif relation == "result":
                if isinstance(record, History):
                    valid = (
                        owner == record.scope
                        and position < len(record.observations)
                        and isinstance(record.observations[position], Result)
                    )
                else:
                    valid = isinstance(record, _Result) and result_position(record) == (
                        owner,
                        position,
                    )
            elif relation == "check":
                self._owner(owner)
                if isinstance(record, VerificationResult):
                    app = self.read(record.producer, Application)
                    valid = bool(app.arguments) and app.arguments[0] == (
                        "subject",
                        ArtifactRef(digest=owner),
                    )
                    checks = self.checks(ArtifactRef(digest=owner))
                    valid = (
                        valid
                        and position < len(checks)
                        and checks[position] == ref
                        and len(set(checks)) == len(checks)
                    )
                else:
                    valid = False
            else:
                self._owner(owner)
                valid = (
                    relation in ("authorization", "portable", "diagnostic")
                    and isinstance(record, Data)
                    and position == 0
                )
            _check(valid, f"invalid restored {relation} binding")

    def lookup(
        self, relation: str, owner: str, position: int = 0
    ) -> ArtifactRef | None:
        """Recover an issuance, start, history or final result after interruption."""
        row = self._db.execute(
            "SELECT digest FROM bindings WHERE relation=? AND owner=? AND position=?",
            (relation, owner, position),
        ).fetchone()
        if row is None:
            return None
        ref = ArtifactRef(digest=row[0])
        if relation == "result" and isinstance(self._owner(ref.digest), History):
            return ref.select(position)
        return ref

    def _register(
        self, record: ProtocolModel, *keys: tuple[str, str, int]
    ) -> ArtifactRef:
        raw = _encode(record)
        ref = ArtifactRef(digest=_digest(raw))
        decoded = _decode(raw)
        _check(decoded == record, "record changed during encoding")
        for relation, owner, position in keys:
            bound = self.lookup(relation, owner, position)
            selected = relation == "result" and isinstance(record, History)
            expected = ref.select(position) if selected else ref
            _check(
                bound is None or bound == expected, f"conflicting {relation} binding"
            )
        current = self._db.execute(
            "SELECT document FROM records WHERE digest=?", (ref.digest,)
        ).fetchone()
        if current is None:
            self._db.execute("INSERT INTO records VALUES (?,?)", (ref.digest, raw))
        else:
            _check(current[0] == raw, "digest collision")
        self._db.executemany(
            "INSERT OR IGNORE INTO bindings VALUES (?,?,?,?)",
            [(*key, ref.digest) for key in keys],
        )
        self._cache[ref.digest] = decoded
        return ref

    def attach(self, relation: str, subject: ArtifactRef, data: Data) -> ArtifactRef:
        """Register evidence without letting storage locations enter the subject."""
        _check(
            relation in ("authorization", "portable", "diagnostic"),
            "unexpected binding",
        )
        _check(not subject.selector, "expected a whole subject")
        self.resolve(subject)
        return self._register(data, (relation, subject.digest, 0))

    def link_check(self, subject: ArtifactRef, check: ArtifactRef) -> None:
        """Preserve each audit of this exact subject, including repeated verdicts."""
        verification = self.read(check, VerificationResult)
        app = self.read(verification.producer, Application)
        _check(
            not subject.selector
            and bool(app.arguments)
            and app.arguments[0] == ("subject", subject),
            "different subject",
        )
        checks = self.checks(subject)
        if check not in checks:
            self._db.execute(
                "INSERT INTO bindings VALUES ('check',?,?,?)",
                (subject.digest, len(checks), check.digest),
            )

    def checks(self, subject: ArtifactRef) -> tuple[ArtifactRef, ...]:
        """Read check references in publication order."""
        _check(not subject.selector, "expected whole subject")
        return tuple(
            ArtifactRef(digest=row[0])
            for row in self._db.execute(
                "SELECT digest FROM bindings WHERE relation='check' "
                "AND owner=? ORDER BY position",
                (subject.digest,),
            )
        )

    def _owner(self, digest: str) -> ProtocolModel:
        if digest not in self._cache:
            row = self._db.execute(
                "SELECT document FROM records WHERE digest=?", (digest,)
            ).fetchone()
            if row is None or _digest(row[0]) != digest:
                raise PublicationError("unknown or changed owner")
            self._cache[digest] = _decode(row[0])
        return self._cache[digest]

    def resolve(self, ref: ArtifactRef) -> Any:
        """Select a value without implicitly following an embedded reference."""
        value: Any = self._owner(ref.digest)
        for step in ref.selector:
            if isinstance(step, int):
                if isinstance(value, Execution):
                    value = self.read(value.assignment, Assignment)
                if isinstance(value, Assignment):
                    rows = value.calls
                elif isinstance(value, History):
                    rows = value.observations
                else:
                    raise PublicationError("expected a sequence owner")
                if not 0 <= step < len(rows):
                    raise PublicationError("position outside source")
                value = rows[step]
            elif isinstance(value, (Application, Result, ReferenceResult)):
                fields = (
                    value.arguments if isinstance(value, Application) else value.fields
                )
                try:
                    value = dict(fields)[step]
                except KeyError as exc:
                    if isinstance(value, Result) and len(ref.selector) == 1:
                        restored = _registered.restore(
                            self, ArtifactRef(digest=ref.digest)
                        )
                        if restored is not None:
                            try:
                                return _result.select(restored, step, ref)
                            except KeyError:
                                pass
                    raise PublicationError("undeclared field") from exc
            else:
                raise PublicationError("unexpected selector for this source")
        return value

    def read(
        self,
        ref: ArtifactRef,
        expected: type[_A],
        *,
        producer: ArtifactRef | None = None,
    ) -> _A:
        """Read the expected record type and check the producing call when supplied."""
        value = self.resolve(ref)
        if not isinstance(value, expected):
            raise PublicationError("unexpected selected type")
        if producer is not None and (
            not isinstance(value, _Result) or value.producer != producer
        ):
            raise PublicationError("substituted producer")
        return value

    def _validate_call(self, call: Application) -> None:
        definition = self.read(call.definition, Definition)
        _check(
            tuple(k for k, _ in call.arguments) == definition.inputs,
            "argument order or membership",
        )
        for _, ref in call.arguments:
            self.resolve(ref)

    def publish(self, record: Data | Definition | Application) -> ArtifactRef:
        """Register data, a definition or a bound call without issuing execution."""
        if isinstance(record, Definition):
            _check(
                bool(record.outputs)
                and _unique(record.inputs)
                and _unique(record.outputs)
                and _unique(record.nullable)
                and set(record.nullable) <= set(record.outputs)
                and (not record.nullable or record.purpose == "metric"),
                "invalid signature",
            )
            if record.purpose == "verification":
                _check(
                    record.inputs == ("subject", "scope", "evidence")
                    and record.outputs == ("verdict",),
                    "invalid verifier signature",
                )
        elif isinstance(record, Application):
            self._validate_call(record)
        elif not isinstance(record, Data):
            raise PublicationError("use the owning publication operation")
        return self._register(record)

    def begin_call(
        self,
        purpose: Purpose,
        implementation: str,
        args: tuple[tuple[str, ArtifactRef], ...],
        fields: tuple[str, ...],
        owner: str | None = None,
        starts: tuple[str, ...] | None = None,
    ) -> ArtifactRef:
        """Issue a single application and retain its distinct execution position."""
        definition = self.publish(
            Definition(
                purpose=purpose,
                implementation=implementation,
                inputs=tuple(k for k, _ in args),
                outputs=fields,
            )
        )
        app = Application(definition=definition, arguments=args)
        scope = uuid4().hex if owner is None else owner
        assignment = self.issue(Assignment(scope=scope, calls=(app,)))
        processes = (uuid4().hex,) if starts is None else starts
        return self.start(Execution(assignment=assignment, starts=processes)).select(0)

    def issue(self, request: Assignment) -> ArtifactRef:
        """Authorize a fixed sequence and reject attempts to rebind its scope."""
        _check(bool(request.calls), "empty assignment")
        for call in request.calls:
            self._validate_call(call)
        return self._register(request, ("assignment", request.scope, 0))

    def start(self, execution: Execution) -> ArtifactRef:
        """Record globally distinct worker identities for one issued request."""
        request = self.read(execution.assignment, Assignment)
        _check(
            self.lookup("assignment", request.scope) == execution.assignment,
            "unissued request",
        )
        _check(bool(execution.starts) and _unique(execution.starts), "start identity")
        return self._register(
            execution,
            ("execution", execution.assignment.digest, 0),
            *(("worker", token, 0) for token in execution.starts),
        )

    def _validate(self, result: _Result, *, archived: bool = False) -> tuple[str, int]:
        ref = result.producer
        _check(
            isinstance(ref, ArtifactRef)
            and len(ref.selector) == 1
            and type(ref.selector[0]) is int,
            "expected an execution position",
        )
        owner = ArtifactRef(digest=ref.digest)
        if archived:
            # A verified historical producer names its original application.
            # Only native executions can claim worker-start evidence.
            issued = self.read(owner, Assignment)
            _check(self.lookup("assignment", issued.scope) == owner, "unbound archive")
            assignment = owner
        else:
            assignment = self.read(owner, Execution).assignment
            _check(
                self.lookup("execution", assignment.digest) == owner,
                "unregistered execution",
            )
        call = self.read(ref, Application)
        definition = self.read(call.definition, Definition)
        # The checked purpose determines the only admissible output family.
        # A stage, diagnostic and report all return ordered references.
        expected = OUTPUT_KIND[definition.purpose]
        _check(
            _KINDS.get(type(result)) == expected,
            "result does not match the issued definition",
        )
        if expected == "verification":
            return assignment.digest, int(ref.selector[0])
        _check(
            tuple(k for k, _ in result.fields) == definition.outputs,
            "output order or membership",
        )
        if expected == "metric":
            for name, bits in result.fields:
                _check(
                    (name in definition.nullable)
                    if bits is None
                    else (bits >> 52) & 2047 != 2047,
                    "invalid binary64",
                )
        else:
            for _, target in result.fields:
                self.resolve(target)
        return assignment.digest, int(ref.selector[0])

    def complete(self, result: _Result) -> ArtifactRef:
        """Publish exactly one immutable outcome per issued position."""
        owner, i = self._validate(result)
        return self._register(result, ("result", owner, i))

    def seal(self, history: History) -> ArtifactRef:
        """Preserve positions without publishing a separate owner for each row."""
        return self._seal(history, archived=False)

    def _archive(self, record: History | ReferenceResult | Result) -> ArtifactRef:
        """Import only terminal records admitted by the native run verifier."""
        if isinstance(record, History):
            return self._seal(record, archived=True)
        owner, i = self._validate(record, archived=True)
        return self._register(record, ("result", owner, i))

    def _seal(self, history: History, *, archived: bool) -> ArtifactRef:
        request = self.read(ArtifactRef(digest=history.scope), Assignment)
        _check(len(request.calls) == len(history.observations), "partial history")
        pending: list[tuple[str, str, int]] = []
        for i, entry in enumerate(history.observations):
            key = ("result", history.scope, i)
            if isinstance(entry, ArtifactRef):
                # Only a previously published whole metric can own its position.
                _check(
                    not entry.selector and self.lookup(*key) == entry,
                    "unbound observation",
                )
                row = self.read(entry, Result)
            else:
                row = entry
                pending.append(key)
            _check(
                self._validate(row, archived=archived) == (history.scope, i),
                "history position or scope changed",
            )
        return self._register(history, ("history", history.scope, 0), *pending)
