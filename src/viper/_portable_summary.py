"""Describe an exact grouped metric and compare Python's result with Lean."""

from __future__ import annotations

import json
import struct
from collections.abc import Mapping
from fractions import Fraction
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, TypeAdapter, model_validator

from . import _subprocess as subprocess
from . import ontology as o
from ._schema import NonEmptyStr, ProtocolModel
from .evidence import VerificationError
from .references import ArtifactRef, FileIdentity

SummaryField = Literal["mean", "reversal_fraction"]


class Observation(ProtocolModel):
    """Assign an identified comparison to one group under a declared policy."""

    subject: NonEmptyStr
    group: NonEmptyStr
    metric_id: ArtifactRef | None
    exclusion: NonEmptyStr | None = None

    @model_validator(mode="after")
    def require_evidence(self) -> Self:
        """Keep a failed comparison only with a recorded reason."""
        if self.metric_id is None and self.exclusion is None:
            raise ValueError("an included observation requires a measurement")
        return self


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


def partition(
    observations: tuple[Observation, ...],
) -> tuple[tuple[Observation, ...], ...]:
    """Partition stably and enforce uniqueness within each group."""
    groups: dict[str, list[Observation]] = {}
    subjects: set[tuple[str, str]] = set()
    measurements: set[tuple[str, ArtifactRef]] = set()
    for row in observations:
        if (row.group, row.subject) in subjects:
            raise VerificationError("duplicate subject")
        subjects.add((row.group, row.subject))
        if row.metric_id is not None:
            if row.metric_id.selector or (row.group, row.metric_id) in measurements:
                raise VerificationError("expected a whole, nonduplicate measurement")
            measurements.add((row.group, row.metric_id))
        groups.setdefault(row.group, []).append(row)
    if not groups:
        raise VerificationError("specify at least one comparison group")
    return tuple(tuple(group) for group in groups.values())


def _definition(names: tuple[str, ...]) -> o.Definition:
    outputs = ("mean", "reversal_fraction")
    return o.Definition(
        purpose="metric",
        implementation=FileIdentity.from_bytes(
            b"viper/exact-mean-negative-fraction/1"
        ).sha256,
        inputs=names,
        outputs=outputs,
        nullable=outputs,
    )


def bind(
    field: str,
    metadata: Mapping[str, str],
    rows: tuple[Observation, ...],
    *,
    publish: o.Records | None = None,
) -> o.Application:
    """Compile one group into ordered, independently resolvable arguments."""
    if not isinstance(field, str) or not field or not rows:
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
        ("group", text(rows[0].group)),
    ]
    # A completely failed group has no selected operand to carry its field.
    if all(row.metric_id is None for row in rows):
        args.append(("field", text(field)))
    for i, row in enumerate(rows):
        args.append((f"subject_{i}", text(row.subject)))
        if row.metric_id is not None:
            args.append((f"value_{i}", row.metric_id.select(field)))
        if row.exclusion is not None:
            args.append((f"exclusion_{i}", text(row.exclusion)))
    return o.Application(
        definition=store(_definition(tuple(k for k, _ in args))),
        arguments=tuple(args),
    )


def unbind(
    records: o.Records, app: o.Application
) -> tuple[str, dict[str, str], tuple[Observation, ...]]:
    """Invert a canonical binding and reject missing, reordered or extra roles."""
    args = dict(app.arguments)

    def data(name: str) -> bytes:
        if name not in args:
            raise VerificationError("incomplete summary application")
        return records.read(args[name], o.Data).content

    metadata = _metadata.validate_json(data("metadata"), strict=True)
    group = data("group").decode()
    field = data("field").decode() if "field" in args else None
    rows = []
    for i in range(sum(k.startswith("subject_") for k in args)):
        selected = args.get(f"value_{i}")
        owner = None
        if selected is not None:
            if len(selected.selector) != 1 or not isinstance(selected.selector[0], str):
                raise VerificationError("expected one named metric selection")
            field = selected.selector[0] if field is None else field
            owner = ArtifactRef(digest=selected.digest)
        reason = f"exclusion_{i}"
        rows.append(
            Observation(
                subject=data(f"subject_{i}").decode(),
                group=group,
                metric_id=owner,
                exclusion=data(reason).decode() if reason in args else None,
            )
        )
    members = tuple(rows)
    if (
        field is None
        or bind(field, metadata, members) != app
        or records.read(app.definition, o.Definition) != _definition(tuple(args))
    ):
        raise VerificationError("invalid summary application")
    partition(members)
    return field, metadata, members


class Statistics(ProtocolModel):
    """The two summary fields share one eligible denominator, including ties."""

    denominator: int = Field(ge=0, strict=True)
    ties: int = Field(ge=0, strict=True)
    mean: Fraction | None
    reversal_fraction: Fraction | None

    @model_validator(mode="after")
    def check_defined(self) -> Self:
        """Represent a wholly excluded group with two undefined values."""
        if self.ties > self.denominator or any(
            (q is None) != (self.denominator == 0) for q in self.exact.values()
        ):
            raise VerificationError("inconsistent summary denominator")
        return self

    @property
    def exact(self) -> dict[str, Fraction | None]:
        """Preserve field order for both defined and undefined summaries."""
        return {"mean": self.mean, "reversal_fraction": self.reversal_fraction}


def statistics(rows: list[tuple[bool, Fraction]]) -> Statistics:
    """Compute the exact statistics shared by publication and offline validation."""
    xs = [q for keep, q in rows if keep]
    n = len(xs)
    decisions = [classify(q, excluded=False) for q in xs]
    return Statistics(
        denominator=n,
        ties=decisions.count("tie"),
        mean=sum(xs, Fraction()) / n if n else None,
        reversal_fraction=Fraction(decisions.count("reversal"), n) if n else None,
    )


def summarize(rows: list[tuple[bool, Fraction]], checker: Path) -> Statistics:
    """Check exact means, negative counts, ties and both final encodings in Lean."""
    stats = statistics(rows)
    n = stats.denominator

    def pair(q: Fraction) -> list[str]:
        """Avoid machine-integer limits at the checker boundary."""
        return [str(q.numerator), str(q.denominator)]

    request = [[keep, pair(q)] for keep, q in rows]
    result = subprocess.run(
        [checker, "--summary"],
        input=json.dumps(request).encode(),
        capture_output=True,
        timeout=30,
    )
    fields = [
        [pair(q), int.from_bytes(struct.pack(">d", float(q)), "big")]
        for q in stats.exact.values()
        if q is not None
    ]
    expected = [n, stats.ties, fields] if n else None
    if (
        result.returncode
        or result.stdout.strip() != json.dumps(expected, separators=(",", ":")).encode()
    ):
        raise VerificationError("Lean rejected grouped metric")
    return stats
