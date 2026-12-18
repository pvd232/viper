"""Describe an exact grouped metric and compare Python's result with Lean."""

from __future__ import annotations

import json
import struct
from collections.abc import Mapping
from fractions import Fraction
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter

from . import _subprocess as subprocess
from . import ontology as o
from ._projections import SUMMARY_FIELDS, SUMMARY_NULLABLE
from ._schema import NonEmptyStr
from .evidence import VerificationError
from .references import ArtifactRef, _FileIdentity

# The group is bound once. A reason distinguishes an exclusion from an
# included measurement. Only the excluded form permits a missing source.
Members = tuple[
    tuple[NonEmptyStr, ArtifactRef]
    | tuple[NonEmptyStr, ArtifactRef | None, NonEmptyStr],
    ...,
]
Fields = tuple[tuple[NonEmptyStr, Fraction | None], ...]
_groups = TypeAdapter(dict[NonEmptyStr, Members])
Classification = Literal["excluded", "reversal", "tie", "positive"]
_metadata = TypeAdapter(dict[NonEmptyStr, NonEmptyStr])
_TEXT = "text/plain;charset=utf-8"


def classify(value: Fraction | None, *, excluded: bool) -> Classification:
    """Interpret the exact operand before rounding. Exclusion takes precedence."""
    if excluded:
        return "excluded"
    if value is None:
        raise VerificationError("an included observation requires a measurement")
    return "reversal" if value < 0 else "tie" if value == 0 else "positive"


def validate(groups: Mapping[str, Members]) -> dict[str, Members]:
    """Keep ordered, nonempty groups and reject duplicate sources within each."""
    try:
        checked = _groups.validate_python(dict(groups), strict=True)
    except (TypeError, ValueError) as exc:
        raise VerificationError(
            "inclusion requires a measurement and exclusion requires a reason"
        ) from exc
    if not checked or not all(checked.values()):
        raise VerificationError("specify nonempty comparison groups")
    for members in checked.values():
        subjects: set[str] = set()
        measurements: set[ArtifactRef] = set()
        for subject, ref, *_ in members:
            if subject in subjects:
                raise VerificationError("duplicate subject")
            subjects.add(subject)
            if ref is not None:
                if ref.selector:
                    raise VerificationError("expected a whole measurement")
                if ref in measurements:
                    raise VerificationError("duplicate measurement")
                measurements.add(ref)
    return checked


def _definition(names: tuple[str, ...]) -> o.Definition:
    return o.Definition(
        purpose="metric",
        implementation=_FileIdentity._from_bytes(
            b"viper/exact-mean-negative-fraction/2"
        ).sha256,
        inputs=names,
        outputs=SUMMARY_FIELDS,
        nullable=SUMMARY_NULLABLE,
    )


def bind(
    field: str,
    metadata: Mapping[str, str],
    group: str,
    members: Members,
    *,
    publish: o.Records | None = None,
) -> o.Application:
    """Compile one group into ordered, independently resolvable arguments."""
    if not isinstance(field, str) or not field or not group or not members:
        raise VerificationError("expected a named field and members")
    checked = _metadata.validate_python(metadata, strict=True)

    def store(data: o.Data | o.Definition) -> ArtifactRef:
        return o.reference(data) if publish is None else publish.publish(data)

    def text(value: str) -> ArtifactRef:
        return store(o.Data(format=_TEXT, content=value.encode()))

    args: list[tuple[str, ArtifactRef]] = [
        (
            "metadata",
            store(
                o.Data(
                    format="application/json",
                    content=json.dumps(
                        checked, sort_keys=True, separators=(",", ":")
                    ).encode(),
                )
            ),
        ),
        ("group", text(group)),
    ]
    # A completely failed group has no selected operand to carry its field.
    if all(ref is None for _, ref, *_ in members):
        args.append(("field", text(field)))
    for i, (subject, ref, *reason) in enumerate(members):
        args.append((f"subject_{i}", text(subject)))
        if ref is not None:
            args.append((f"value_{i}", ref.select(field)))
        if reason:
            args.append((f"exclusion_{i}", text(reason[0])))
    return o.Application(
        definition=store(_definition(tuple(k for k, _ in args))),
        arguments=tuple(args),
    )


def unbind(
    records: o.Records, app: o.Application
) -> tuple[str, dict[str, str], str, Members]:
    """Invert a canonical binding and reject missing, reordered or extra roles."""
    args = dict(app.arguments)

    def data(name: str) -> bytes:
        if name not in args:
            raise VerificationError("incomplete summary application")
        return records.read(args[name], o.Data).content

    metadata = _metadata.validate_json(data("metadata"), strict=True)
    group = data("group").decode()
    field = data("field").decode() if "field" in args else None
    rows: list[tuple[str, ArtifactRef] | tuple[str, ArtifactRef | None, str]] = []
    for i in range(sum(k.startswith("subject_") for k in args)):
        selected = args.get(f"value_{i}")
        owner = None
        if selected is not None:
            if len(selected.selector) != 1 or not isinstance(selected.selector[0], str):
                raise VerificationError("expected one named metric selection")
            field = selected.selector[0] if field is None else field
            owner = ArtifactRef(digest=selected.digest)
        reason = f"exclusion_{i}"
        subject = data(f"subject_{i}").decode()
        if reason in args:
            rows.append((subject, owner, data(reason).decode()))
        elif owner is not None:
            rows.append((subject, owner))
        else:
            raise VerificationError("missing measurement or exclusion reason")
    members = validate({group: tuple(rows)})[group]
    if (
        field is None
        or bind(field, metadata, group, members) != app
        or records.read(app.definition, o.Definition) != _definition(tuple(args))
    ):
        raise VerificationError("invalid summary application")
    return field, metadata, group, members


def statistics(rows: list[tuple[bool, Fraction]]) -> Fields:
    """Return exact metric fields in the order prescribed by Lean."""
    xs = [q for keep, q in rows if keep]
    n = len(xs)
    values = (
        Fraction(n),
        Fraction(xs.count(Fraction())),
        sum(xs, Fraction()) / n if n else None,
        Fraction(sum(q < 0 for q in xs), n) if n else None,
    )
    return tuple(zip(SUMMARY_FIELDS, values, strict=True))


def summarize(rows: list[tuple[bool, Fraction]], checker: Path) -> Fields:
    """Check all four named outputs, exact operands and binary64 encodings."""
    fields = statistics(rows)

    def pair(q: Fraction) -> list[str]:
        return [str(q.numerator), str(q.denominator)]

    request = [[keep, pair(q)] for keep, q in rows]
    result = subprocess.run(
        [checker, "--summary"],
        input=json.dumps(request).encode(),
        capture_output=True,
        timeout=30,
    )
    expected = [
        [
            name,
            None
            if q is None
            else [pair(q), int.from_bytes(struct.pack(">d", float(q)), "big")],
        ]
        for name, q in fields
    ]
    if (
        result.returncode
        or result.stdout.strip() != json.dumps(expected, separators=(",", ":")).encode()
    ):
        raise VerificationError("Lean rejected grouped metric")
    return fields
