"""Describe an exact grouped metric and compare Python's result with Lean."""

from __future__ import annotations

import json
import struct
from fractions import Fraction
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator

from . import _subprocess as subprocess
from ._cloud import canonical_json_bytes
from ._schema import NonEmptyStr, ProtocolModel
from .evidence import VerificationError
from .references import ArtifactRef, FileIdentity, ResolvedFileRef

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
        if self.metric_id is not None and self.metric_id.selector:
            raise VerificationError("an observation requires a whole metric result")
        if self.metric_id is None and self.exclusion is None:
            raise ValueError("an included observation requires a measurement")
        return self


class Diagnostic(ProtocolModel):
    """Compare a named exact field with zero under the caller's selection rule."""

    question: NonEmptyStr
    field: NonEmptyStr
    group_by: NonEmptyStr
    inclusion: NonEmptyStr
    interpretation: NonEmptyStr
    comparison: Literal["negative-is-reversal"] = "negative-is-reversal"

    def save(self, observations: tuple[Observation, ...]) -> ArtifactRef:
        """Publish verified summaries and retain the complete selection."""
        from ._portable_results import diagnose  # noqa: PLC0415

        return diagnose(self, observations)


class Member(ProtocolModel):
    """Bind membership to a field address and its exact classification."""

    observation: Observation
    address: ArtifactRef | None
    decision: Literal["excluded", "reversal", "tie", "positive"]


class SummaryPlan(ProtocolModel):
    """Retain the ordered observations, including exclusions, behind one group."""

    diagnostic: Diagnostic
    group: NonEmptyStr
    members: tuple[Member, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def check_members(self) -> Self:
        """Count each subject and each producing address at most once per group."""
        subjects = set()
        addresses = set()
        for member in self.members:
            row = member.observation
            if row.group != self.group or row.subject in subjects:
                raise VerificationError("different group or duplicate subject")
            if (row.metric_id is None) != (member.address is None) or (
                row.exclusion is None
            ) == (member.decision == "excluded"):
                raise VerificationError("inconsistent exclusion or measurement")
            subjects.add(row.subject)
            if row.metric_id is not None and member.address != row.metric_id.select(
                self.diagnostic.field
            ):
                raise VerificationError(
                    "summary member selects a different metric field"
                )
            if member.address is not None:
                if member.address in addresses:
                    raise VerificationError("duplicate measurement")
                addresses.add(member.address)
        return self

    def fingerprint(self, checker: ResolvedFileRef) -> str:
        """Bind the original group and the verifier before aggregation."""
        return FileIdentity.from_bytes(
            canonical_json_bytes(self) + canonical_json_bytes(checker)
        ).sha256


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


def summarize(rows: list[tuple[bool, Fraction]], checker: Path) -> Statistics:
    """Check exact means, negative counts, ties and both final encodings in Lean."""
    xs = [q for keep, q in rows if keep]
    n = len(xs)
    stats = Statistics(
        denominator=n,
        ties=xs.count(Fraction()),
        mean=sum(xs, Fraction()) / n if n else None,
        reversal_fraction=Fraction(sum(x < 0 for x in xs), n) if n else None,
    )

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
