"""Record and check the exact single-call CPU schedule of a portable worker."""

from __future__ import annotations

import hashlib
import struct
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, TypeAdapter

from . import _portable_scheduling as scheduling
from . import _portable_sharing as sharing
from ._cloud import canonical_json_bytes
from ._diagnostic import Authorization, Purpose, Token
from ._portable_plan import Plan, Rows
from ._portable_types import ExactFields, FieldBits
from ._schema import SHA256, NonEmptyStr, ProtocolModel
from .evidence import VerificationError

Index = Annotated[int, Field(strict=True, ge=0)]
_axis = TypeAdapter(tuple[str, ...])
_results = TypeAdapter(FieldBits)


class Operation(ProtocolModel):
    """One typed node, identified locally by its position in the node table."""

    model_config = ConfigDict(strict=True)
    tag: NonEmptyStr = Field(description="Original v1 operator before optimization.")
    children: tuple[Index, ...] = Field(description="Ordered operand node IDs.")
    axis: SHA256 | None = Field(description="Identity of the original ordered axis.")
    rows: tuple[tuple[Index, Index], ...] = Field(
        description="Ordered source keys and physical rows for this operand."
    )
    factor: tuple[int, int] | None = Field(description="Exact reduced scale, if any.")


class Trace(ProtocolModel):
    """A single resident call with one tile, one slot and no rewrites or evictions."""

    model_config = ConfigDict(strict=True)
    route: Literal["exact-cpu-v1"] = Field(description="Checked execution policy.")
    authorization: SHA256 = Field(
        description="Owner, complete plan identity and both authorized executions."
    )
    purpose: Purpose = Field(description="Worker responsible for these events.")
    execution: Token = Field(description="Invocation that owns this graph and cache.")
    nodes: tuple[Operation, ...] = Field(
        min_length=1, description="Operations used by this calculation."
    )
    uses: tuple[tuple[Index, tuple[Index, ...], str | None, Index], ...] = Field(
        min_length=1,
        description="Field index, operand path, role and node for each use.",
    )
    roots: tuple[tuple[str, Index], ...] = Field(
        min_length=1, description="Requested field names and their producing nodes."
    )
    visits: tuple[tuple[Index, Index, Index], ...] = Field(
        min_length=1, description="Actual tile, slot and node for every computation."
    )


def scope(auth: Authorization, purpose: Purpose) -> sharing.Scope:
    """Authorize one worker with identities derived before either process starts."""
    grant = hashlib.sha256(canonical_json_bytes(auth)).hexdigest()
    return sharing.Scope(
        auth.origin.file, auth.plan, grant, purpose, getattr(auth, purpose)
    )


def _operation(node: sharing.Node, ids: tuple[int, ...]) -> Operation:
    """Describe an operator without duplicating the input vectors on disk."""
    op = node.op
    members = op.source.members if op.source is not None else ()
    return Operation(
        tag=op.tag,
        children=tuple(ids[k] for k in node.children),
        axis=None
        if op.axis is None
        else hashlib.sha256(_axis.dump_json(op.axis)).hexdigest(),
        rows=tuple((m.label, m.column) for m in members),
        factor=None if op.factor is None else op.factor.as_integer_ratio(),
    )


def _describe(
    graph: sharing.Graph,
    owner: sharing.Scope,
    purpose: Purpose,
    ids: tuple[int, ...],
    visits: tuple[tuple[int, int, int], ...],
) -> Trace:
    """Translate graph references into the worker's local numbering."""
    table = tuple(_operation(node, ids) for node in graph.nodes)
    ordered = tuple(table[i] for i in sorted(range(len(ids)), key=ids.__getitem__))
    return Trace(
        route="exact-cpu-v1",
        authorization=owner.authorization,
        purpose=purpose,
        execution=owner.execution,
        nodes=ordered,
        uses=tuple(
            (u.address.field, u.path, u.role, ids[k])
            for u, k in zip(graph.uses, graph.links, strict=True)
        ),
        roots=tuple((a.name, ids[k]) for a, k in graph.roots),
        visits=visits,
    )


def calculate(
    plan: Plan, rows: Rows, auth: Authorization, purpose: Purpose
) -> tuple[FieldBits, ExactFields, Trace]:
    """Use the scheduler's actual fields and cache misses for this worker's reply."""
    owner = scope(auth, purpose)
    graph = sharing.keyed_graph(owner, plan, rows)
    run = scheduling.execute_single(graph)
    if run.failed or run.evictions or any(a.error is not None for a in run.attempts):
        raise VerificationError("VR-REPLAY incomplete resident computation")
    visits = tuple((a.tile, a.slot, a.node) for a in run.attempts)
    ids = tuple(range(len(graph.nodes)))
    trace = _describe(graph, owner, purpose, ids, visits)
    result = tuple(
        (address.name, int.from_bytes(struct.pack(">d", float(value)), "big"))
        for address, value in run.fields
    )
    return result, tuple((a.name, q) for a, q in run.fields), trace


def encode_result(result: FieldBits) -> bytes:
    """Encode the exact bit patterns passed to the independent Lean checker."""
    return _results.dump_json(result)


def digest(trace: Trace, result: FieldBits) -> str:
    """Bind this ordered answer to the complete trace of the authorized worker."""
    return hashlib.sha256(
        canonical_json_bytes(trace) + encode_result(result)
    ).hexdigest()


def check(
    plan: Plan, rows: Rows, auth: Authorization, purpose: Purpose, trace: Trace
) -> None:
    """Rebuild the graph from the original rows and check the execution sequence."""
    owner = scope(auth, purpose)
    graph = sharing.keyed_graph(owner, plan, rows)
    # The resident scheduler visits each dependency before its first consumer.
    # A worker may label those visits differently. The labels must form a bijection.
    ids = tuple(k for _, _, k in trace.visits)
    if sorted(ids) != list(range(len(graph.nodes))):
        raise VerificationError("VR-REPLAY missing or repeated node execution")
    expected = _describe(graph, owner, purpose, ids, tuple((0, 0, k) for k in ids))
    if trace != expected:
        raise VerificationError("VR-REPLAY trace differs from the authorized graph")
