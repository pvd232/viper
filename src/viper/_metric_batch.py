"""Bind checked exact results to their issued batch, order and application."""

from __future__ import annotations

import hashlib
import json
import struct
from collections.abc import Iterable, Iterator
from fractions import Fraction

from . import ontology as o
from .evidence import VerificationError

_FORMAT = "viper/metric-batch/2"
_CHUNK = "viper/metric-fields/1"
_SIZE = 64
_Values = tuple[tuple[str, Fraction], ...]


def _words(fields: _Values) -> tuple[tuple[str, int], ...]:
    return tuple(
        (name, int.from_bytes(struct.pack(">d", float(q)), "big")) for name, q in fields
    )


def _content(value: object) -> bytes:
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode()


def _issued(records: o.Records, source: o.ArtifactRef) -> o.Execution:
    execution = records.read(source, o.Execution)
    if records.lookup("execution", execution.assignment.digest) != source:
        raise VerificationError("unregistered metric execution")
    return execution


def evidence(
    records: o.Records,
    execution: o.ArtifactRef,
    rows: Iterable[tuple[o.ArtifactRef, _Values]],
) -> o.ArtifactRef:
    """Index named exact fields in bounded groups under the registered execution."""
    owner = _issued(records, execution)
    calls = records.read(owner.assignment, o.Assignment).calls
    directory = []
    group = []
    for i, (call, (ref, fields)) in enumerate(zip(calls, rows, strict=True)):
        result = records.read(ref, o.Result, producer=execution.select(i))
        if (
            ref.selector
            or records.lookup("result", owner.assignment.digest, i) != ref
            or records.read(call.definition, o.Definition).outputs
            != tuple(k for k, _ in fields)
            or any(type(q) is not Fraction for _, q in fields)
            or result.fields != _words(fields)
        ):
            raise VerificationError("invalid exact batch occurrence")
        group.append([ref.digest, [[k, str(q)] for k, q in fields]])
        if len(group) == _SIZE or i + 1 == len(calls):
            block = records.publish(o.Data(format=_CHUNK, content=_content(group)))
            directory.append(block.digest)
            group = []
    return records.publish(
        o.Data(
            format=_FORMAT, content=_content([execution.digest, len(calls), directory])
        )
    )


def _verified(
    records: o.Records, source: o.ArtifactRef, proof: o.ArtifactRef
) -> o.Data | None:
    check = records.read(proof, o.VerificationResult)
    app = records.read(check.producer, o.Application)
    if check.fields.decision != "passed" or proof not in records.checks(source):
        return None
    if (
        tuple(k for k, _ in app.arguments) != ("subject", "scope", "evidence")
        or app.arguments[0][1] != source
        or records.read(app.definition, o.Definition).purpose != "verification"
    ):
        raise VerificationError("wrong verification subject")
    records.resolve(app.arguments[1][1])
    data = records.resolve(app.arguments[2][1])
    return data if isinstance(data, o.Data) and data.format == _FORMAT else None


def _fields(
    records: o.Records,
    source: o.ArtifactRef,
    data: o.Data,
    selected: int | None = None,
) -> Iterator[_Values]:
    execution = _issued(records, source)
    calls = records.read(execution.assignment, o.Assignment).calls
    owner, count, blocks = json.loads(data.content)
    if (
        owner != source.digest
        or type(count) is not int
        or count != len(calls)
        or type(blocks) is not list
        or len(blocks) != (count + _SIZE - 1) // _SIZE
        or selected is not None
        and not 0 <= selected < count
    ):
        raise VerificationError("invalid verified batch index")
    block_ids = range(len(blocks)) if selected is None else (selected // _SIZE,)
    for block_id in block_ids:
        block = records.read(o.ArtifactRef(digest=blocks[block_id]), o.Data)
        entries = json.loads(block.content)
        start = block_id * _SIZE
        if (
            block.format != _CHUNK
            or type(entries) is not list
            or len(entries) != min(count - start, _SIZE)
        ):
            raise VerificationError("incomplete verified field block")
        positions = (
            range(start, start + len(entries)) if selected is None else (selected,)
        )
        for i in positions:
            address, raw = entries[i - start]
            ref = o.ArtifactRef(digest=address)
            result = records.read(ref, o.Result, producer=source.select(i))
            fields = tuple((k, Fraction(q)) for k, q in raw)
            if (
                records.lookup("result", execution.assignment.digest, i) != ref
                or [[k, str(q)] for k, q in fields] != raw
                or result.fields != _words(fields)
            ):
                raise VerificationError("different exact batch result")
            yield fields


def exact(
    records: o.Records, execution: o.ArtifactRef, proof: o.ArtifactRef
) -> tuple[_Values, ...]:
    """Read the exact batch only after authenticating its scoped verdict."""
    data = _verified(records, execution, proof)
    if data is None:
        raise VerificationError("missing batch verification")
    return tuple(_fields(records, execution, data))


def selected_fields(records: o.Records, ref: o.ArtifactRef) -> _Values | None:
    """Read just the checked field block that owns the requested occurrence."""
    result = records.read(ref, o.Result)
    if ref.selector or len(result.producer.selector) != 1:
        return None
    index = result.producer.selector[0]
    if type(index) is not int:
        return None
    owner = o.ArtifactRef(digest=result.producer.digest)
    found = None
    for proof in records.checks(owner):
        data = _verified(records, owner, proof)
        if data is None:
            continue
        execution = _issued(records, owner)
        if records.lookup("result", execution.assignment.digest, index) != ref:
            raise VerificationError("unbound metric result")
        (fields,) = _fields(records, owner, data, index)
        if found is not None and fields != found:
            raise VerificationError("conflicting batch verification")
        found = fields
    return found


def _statistics(values: list[Fraction]) -> _Values:
    """Recheck a grouped result on demand using the original unrounded inputs."""
    n = len(values)
    if not n:
        raise VerificationError("empty metric batch group")
    count = sum(q < 0 for q in values)
    mean = sum(values, Fraction()) / n
    return (
        ("eligible", Fraction(n)),
        ("reversals", Fraction(count)),
        ("ties", Fraction(values.count(Fraction()))),
        ("rate", Fraction(count, n)),
        ("mean", mean),
        ("variance", sum((q * q for q in values), Fraction()) / n - mean * mean),
    )


def selections(records: o.Records, ref: o.ArtifactRef, *, verify: bool):
    """Resolve one batch policy and optionally replay its statistics."""
    if not isinstance(ref, o.ArtifactRef) or ref.selector:
        raise VerificationError("expected a whole diagnostic")
    result = records.read(ref, o.ReferenceResult)
    app = records.read(result.producer, o.Application)
    if (
        not app.arguments
        or app.arguments[0][0] != "verification"
        or app.arguments[1:] != result.fields
    ):
        return None
    definition = records.read(app.definition, o.Definition)
    if ref.selector or definition.purpose != "diagnostic" or not result.fields:
        raise VerificationError("expected a complete batch diagnostic")
    proof = app.arguments[0][1]
    check = records.read(proof, o.VerificationResult)
    source = records.read(check.producer, o.Application).arguments[0][1]
    evidence = _verified(records, source, proof)
    if evidence is None:
        raise VerificationError("missing source verification")
    request = _issued(records, source).assignment
    size = len(records.read(request, o.Assignment).calls)
    refs = tuple(records.lookup("result", request.digest, i) for i in range(size))
    if None in refs:
        raise VerificationError("missing source measurement")
    values = (
        tuple(dict(row) for row in _fields(records, source, evidence)) if verify else ()
    )
    groups = {}
    common = None
    labels = ()
    for _, summary in result.fields:
        metric = records.read(summary, o.Result)
        call = records.read(metric.producer, o.Application)
        if (
            tuple(k for k, _ in call.arguments)
            != ("verification", "subjects", "membership")
            or call.arguments[0][1] != proof
        ):
            raise VerificationError("different summary verification")
        subjects = call.arguments[1][1]
        membership = records.read(call.arguments[2][1], o.Data)
        if membership.format != "viper/metric-membership/1":
            raise VerificationError("invalid batch membership")
        field, name, policy, included, excluded = json.loads(membership.content)
        if common is None:
            common = field, policy, subjects
            names = records.read(subjects, o.Data)
            labels = tuple(json.loads(names.content))
            encoded = json.dumps(policy, separators=(",", ":"), sort_keys=True).encode()
            if (
                names.format != "viper/metric-subjects/1"
                or len(labels) != size
                or len(set(labels)) != size
                or not all(type(k) is str and k for k in labels)
                or hashlib.sha256(encoded).hexdigest() != definition.implementation
            ):
                raise VerificationError("different batch subjects or policy")
        reasons = dict(excluded)
        if (
            common != (field, policy, subjects)
            or name in groups
            or not included
            or len(reasons) != len(excluded)
            or not all(type(reason) is str and reason for reason in reasons.values())
            or included != sorted(set(included))
            or set(included).intersection(reasons)
            or any(
                type(i) is not int or not 0 <= i < size for i in (*included, *reasons)
            )
        ):
            raise VerificationError("invalid group positions or exclusion reasons")
        positions = sorted((*included, *reasons)) if reasons else included
        groups[name] = tuple(
            (labels[i], refs[i], reasons[i]) if i in reasons else (labels[i], refs[i])
            for i in positions
        )
        if verify:
            if any(field not in values[i] for i in positions) or selected_fields(
                records, summary
            ) != _statistics([values[i][field] for i in included]):
                raise VerificationError("different verified batch statistics")
    if common is None:
        raise VerificationError("expected a complete batch diagnostic")
    return common[0], common[1], groups
