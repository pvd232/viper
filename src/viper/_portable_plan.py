"""Tie portable formulas to a producer, its rows and the Lean checker."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, Self

from pydantic import ConfigDict, Field, model_validator

from . import _portable_expression as expr
from . import _subprocess as subprocess
from ._cloud import canonical_json_bytes
from ._entity_resolution import EntitySource, selected_rows
from ._file_identity import file_observation, identify_path, open_file
from ._occurrence import Natural
from ._portable_types import ExactFields
from ._schema import NonEmptyStr, ProtocolModel
from .evidence import VerificationError
from .references import ArtifactRef, FileIdentity


class Formula(ProtocolModel):
    """One named scalar in the order requested by the caller."""

    name: NonEmptyStr = Field(description="Unique name in the Lean metric result.")
    expression: expr.ScalarExpr = Field(description="Full formula before optimization.")


class Argument(ProtocolModel):
    """Choose one source key for an input or a member of a mean."""

    role: NonEmptyStr = Field(description="Input or collection name in the formula.")
    position: Natural | None = Field(
        description="Required row for a mean, otherwise null."
    )
    key: Natural = Field(description="ID to look up in the producer's key column.")


class InputUse(ProtocolModel):
    """One use of a source vector in a named formula, in evaluation order."""

    field: NonEmptyStr = Field(description="Result that uses the vector.")
    role: NonEmptyStr = Field(description="Input name or collection name.")
    key: Natural = Field(description="ID found in the original file.")
    row: Natural = Field(description="Zero-based row containing that ID.")


def _leaves(
    node: expr.ScalarExpr | expr.VectorExpr, depth: int = 1
) -> Iterator[expr.Input | expr.Mean]:
    """Visit each use in argument order, including both copies in dot(delta, delta)."""
    if depth > 64:
        raise ValueError("formula exceeds the Lean checker's depth limit")
    if isinstance(node, (expr.Input, expr.Mean)):
        yield node
    elif isinstance(node, expr.Scale):
        yield from _leaves(node.operand, depth + 1)
    else:
        yield from _leaves(node.left, depth + 1)
        yield from _leaves(node.right, depth + 1)


def _requirements(
    fields: tuple[Formula, ...],
) -> dict[str, tuple[int, ...] | None]:
    """Keep each role once for lookup. The formula retains every repeated use."""
    required: dict[str, tuple[int, ...] | None] = {}
    for field in fields:
        for leaf in _leaves(field.expression):
            if isinstance(leaf, expr.Input):
                role, rows = leaf.role, None
            else:
                role, rows = leaf.collection_name, leaf.expected_positions
            if role in required and required[role] != rows:
                raise ValueError(f"conflicting input declarations for {role}")
            required[role] = rows
    return required


class Plan(ProtocolModel):
    """Freeze a request against a caller-approved source, inventory and verifier."""

    model_config = ConfigDict(strict=True)
    version: int = Field(
        default=expr.EXPRESSION_VERSION,
        ge=expr.EXPRESSION_VERSION,
        le=expr.EXPRESSION_VERSION,
        description="Lean expression language version.",
    )
    rounding: Literal["binary64-nearest-even"] = Field(
        default="binary64-nearest-even", description="Round each exact result once."
    )
    source: EntitySource = Field(
        description="Producer, file identity and column mapping."
    )
    inventory: FileIdentity = Field(description="Inventory approved for this producer.")
    checker: FileIdentity = Field(description="Exact verifyPortableOutput executable.")
    fields: tuple[Formula, ...] = Field(
        min_length=1, description="Ordered named results."
    )
    arguments: tuple[Argument, ...] = Field(
        min_length=1, description="Source keys in order of first use."
    )

    @model_validator(mode="after")
    def check_arguments(self) -> Self:
        """Reject stray, missing or reordered inputs before reading any weights."""
        self.source.scope()
        if len({field.name for field in self.fields}) != len(self.fields):
            raise ValueError("duplicate output name")
        expected = [
            (role, position)
            for role, rows in _requirements(self.fields).items()
            for position in (rows if rows is not None else (None,))
        ]
        if [(arg.role, arg.position) for arg in self.arguments] != expected:
            raise ValueError("arguments differ from the requested formula")
        return self

    def measure(self, *, artifact: Path, checker: Path) -> ArtifactRef:
        """Execute the declared fields once and publish a new verified result."""
        from ._portable_run import measure  # noqa: PLC0415

        return measure(self, artifact, checker)

    def to_bytes(self) -> bytes:
        """Save the plan separately from the proposed answers."""
        return canonical_json_bytes(self)

    @classmethod
    def restore(cls, data: bytes, *, expected: FileIdentity) -> Self:
        """Check the identity retained by the caller before parsing the saved plan."""
        if FileIdentity.from_bytes(data) != expected:
            raise VerificationError("portable plan differs from the original")
        restored = cls.model_validate_json(data)
        if restored.to_bytes() != data:
            raise VerificationError("unexpected portable plan encoding")
        return restored


def plan(
    *,
    source: EntitySource,
    inventory: FileIdentity,
    checker: FileIdentity,
    fields: Mapping[str, expr.ScalarExpr],
    keys: Mapping[str, int | tuple[int, ...]],
) -> Plan:
    """Match each input to one key and each mean to one key per requested row."""
    formulas = tuple(Formula(name=k, expression=v) for k, v in fields.items())
    required = _requirements(formulas)
    if keys.keys() != required.keys():
        raise ValueError("input names differ from the formula")
    arguments = []
    for role, positions in required.items():
        selected = keys[role]
        if positions is None:
            if not isinstance(selected, int):
                raise ValueError(f"expected one key for {role}")
            arguments.append(Argument(role=role, key=selected, position=None))
        else:
            if not isinstance(selected, tuple) or len(selected) != len(positions):
                raise ValueError(f"expected one key per row for {role}")
            for row, key in zip(positions, selected, strict=True):
                arguments.append(Argument(role=role, key=key, position=row))
    return Plan(
        source=source,
        inventory=inventory,
        checker=checker,
        fields=formulas,
        arguments=tuple(arguments),
    )


def _request(original: Plan, artifact: Path) -> tuple[bytes, tuple[InputUse, ...]]:
    """Rebuild the Lean request from the original file and trusted plan."""
    data, uses, _ = resolve(original, artifact)
    return data, uses


Rows = tuple[tuple[int, list[int]], ...]


def resolve(original: Plan, artifact: Path) -> tuple[bytes, tuple[InputUse, ...], Rows]:
    """Produce the Lean request and graph inputs from the same authenticated bytes."""
    with open_file(artifact, expected=original.source.identity) as stream:
        raw = stream.read()
    columns, rows = selected_rows(
        original.source, raw, tuple(arg.key for arg in original.arguments)
    )
    inputs = []
    bindings: dict[str, list[tuple[int, int]]] = {}
    for argument, (row, words) in zip(original.arguments, rows, strict=True):
        if argument.position is not None and argument.position != row:
            raise VerificationError(f"wrong row for {argument.role} key {argument.key}")
        bindings.setdefault(argument.role, []).append((argument.key, row))
        inputs.append(
            dict(
                role=argument.role,
                position=argument.position,
                axis=columns,
                words=words,
            )
        )
    # Read each vector once. Keep every use, even when a formula reuses a subtree.
    uses = []
    for field in original.fields:
        for leaf in _leaves(field.expression):
            if leaf.axis != columns:
                raise VerificationError("formula columns differ from the source")
            role = leaf.role if isinstance(leaf, expr.Input) else leaf.collection_name
            for key, row in bindings[role]:
                uses.append(InputUse(field=field.name, role=role, key=key, row=row))
    request = dict(
        version=original.version,
        inputs=inputs,
        fields=[f.model_dump(mode="json") for f in original.fields],
    )
    data = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode()
    return data, tuple(uses), rows


def verify(
    original: Plan, result: bytes, *, artifact: Path, checker: Path
) -> tuple[InputUse, ...]:
    """Verify against a trusted plan or one recovered with Plan.restore."""
    request, uses = _request(original, artifact)
    _run_checker(original, checker, request, result)
    return uses


def _run_checker(
    original: Plan,
    checker: Path,
    request: bytes,
    result: bytes | None = None,
    *,
    exact: ExactFields | None = None,
) -> bytes:
    """Evaluate a request or check supplied answers with the same pinned binary."""
    binary = checker.absolute()
    _, before = identify_path(binary, expected=original.checker)
    with TemporaryDirectory() as folder:
        source = Path(folder) / "request.json"
        source.write_bytes(request)
        command: list[str | Path] = [binary, "--evaluate", source]
        if result is not None:
            answers = Path(folder) / "result.json"
            answers.write_bytes(result)
            command = [
                binary,
                "--verify-exact" if exact is not None else "--verify",
                source,
                answers,
            ]
        verdict = subprocess.run(command, capture_output=True, timeout=30)
    if file_observation(binary.lstat()) != before:
        raise VerificationError("portable checker changed while running")
    if result is None:
        if verdict.returncode:
            raise VerificationError("portable evaluation failed")
    elif exact is not None:
        expected = [[k, [str(q.numerator), str(q.denominator)]] for k, q in exact]
        if verdict.returncode or json.loads(verdict.stdout) != expected:
            raise VerificationError(
                "portable result verification failed for exact fields"
            )
    elif verdict.returncode or verdict.stdout != b"true\n":
        raise VerificationError("portable result verification failed")
    return verdict.stdout
