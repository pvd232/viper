"""Record and check the exact single-call CPU schedule of a portable worker."""

from __future__ import annotations

import hashlib
import struct
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, TypeAdapter

from . import _portable_checker as verifier
from . import _portable_planning as planning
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
    tag: NonEmptyStr = Field(description="Executed v1 operator after lowering.")
    children: tuple[Index, ...] = Field(description="Ordered operand node IDs.")
    axis: SHA256 | None = Field(description="Identity of the original ordered axis.")
    rows: tuple[tuple[Index, Index], ...] = Field(
        description="Ordered source keys and physical rows for this operand."
    )
    factor: tuple[int, int] | None = Field(description="Exact reduced scale, if any.")


class Rewrite(ProtocolModel):
    """One exact factor, expressed entirely in original node indices."""

    model_config = ConfigDict(strict=True)
    node: Index
    left: tuple[Index, ...]
    right: tuple[Index, ...]
    multiplier: tuple[int, int]
    checks: tuple[Index, ...]


class Selection(ProtocolModel):
    """Retain the original occurrences separately from physical execution IDs."""

    model_config = ConfigDict(strict=True)
    rule: Literal["dot-bilinearity-v1"]
    limit: Index
    prices: tuple[Index, Index, Index]
    alternatives: tuple[tuple[Rewrite, ...], ...]
    costs: tuple[Index, ...]
    winner: Index
    occurrences: tuple[tuple[Index, tuple[Index, ...], str | None, Index], ...]
    original_nodes: tuple[Operation, ...]
    original_roots: tuple[tuple[str, Index], ...]
    signs: tuple[Annotated[int, Field(strict=True, ge=-1, le=1)], ...]


def _selection(
    graph: sharing.Graph,
    decision: planning.Decision[planning.Program],
    signs: tuple[int, ...],
) -> Selection:
    ids = tuple(range(len(graph.nodes)))
    prices = planning.Prices()
    factors = planning.discover_factors(graph)

    def witness(index: int) -> Rewrite:
        terms = factors[index]
        left, right = planning.operands(terms)
        return Rewrite(
            node=index,
            left=left,
            right=right,
            multiplier=terms[0][2].as_integer_ratio(),
            checks=tuple(k for a, b, _ in terms for k in (a, b)),
        )

    return Selection(
        rule="dot-bilinearity-v1",
        limit=planning.MAX_TRIALS,
        prices=(prices.dot, prices.vsub, prices.scalar),
        alternatives=tuple(
            tuple(witness(f) for f in option.factors) for option in decision.options
        ),
        costs=decision.costs,
        winner=decision.winner,
        occurrences=tuple(
            (u.address.field, u.path, u.role, i)
            for u, i in zip(graph.uses, graph.links, strict=True)
        ),
        original_nodes=tuple(_operation(node, ids) for node in graph.nodes),
        original_roots=tuple((a.name, k) for a, k in graph.roots),
        signs=signs,
    )


def _physical(
    graph: sharing.Graph, decision: planning.Decision[planning.Program]
) -> tuple[sharing.Graph, dict[int, int]]:
    """Number actual arithmetic only. The certificate retains every guard edge."""
    choice = decision.options[decision.winner]
    if not choice.factors:
        return graph, {i: i for i in range(len(graph.nodes))}
    # Replay the original rule premises before interpreting any new arithmetic.
    program = planning.lower(graph, choice.factors)
    if program != choice:
        raise VerificationError("VR-PLAN proposal differs from checked derivation")
    nodes: list[sharing.Node] = []
    indices: dict[int, int] = {}
    leaves: dict[sharing.Op, int] = {}
    for i, step in enumerate(program.nodes):
        if step.op.tag == "guard":
            indices[i] = indices[step.children[-1]]
            continue
        indices[i] = len(nodes)
        if step.op.source is not None:
            leaves[step.op] = len(nodes)
        nodes.append(sharing.Node(step.op, tuple(indices[j] for j in step.children)))
    # Preserve empty paths for roots and every source occurrence. Interior
    # uses of the unoptimized graph remain in the selection certificate.
    roots = {address: indices[i] for address, i in program.roots}
    uses = tuple(u for u in graph.uses if u.role is not None or not u.path)
    return sharing.Graph(
        uses=uses,
        links=tuple(
            leaves[u.op] if u.role is not None else roots[u.address] for u in uses
        ),
        nodes=tuple(nodes),
        sharing=True,
    ), indices


class Trace(ProtocolModel):
    """Physical CPU arithmetic and its independently replayable selection."""

    model_config = ConfigDict(strict=True)
    selection: Selection | None = Field(
        default=None,
        exclude_if=lambda v: v is None,
        description="Original uses and legal alternatives.",
    )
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
    original = sharing.keyed_graph(owner, plan, rows)
    run = scheduling.execute_single(original)
    if run.failed or run.evictions or any(a.error is not None for a in run.attempts):
        raise VerificationError("VR-REPLAY incomplete resident computation")
    if run.decision is None:
        raise VerificationError("VR-PLAN worker omitted automatic selection")
    graph, mapping = _physical(original, run.decision)
    signs = tuple((v > 0) - (v < 0) for _, v in run.fields)
    cert = _selection(original, run.decision, signs)
    visits = tuple((a.tile, a.slot, mapping[a.node]) for a in run.attempts)
    ids = tuple(range(len(graph.nodes)))
    trace = _describe(graph, owner, purpose, ids, visits).model_copy(
        update={"selection": cert}
    )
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


def _check_factor(g: sharing.Graph, factor: Rewrite) -> None:
    """Expand a claimed local product back to the source, without discovery."""
    terms: list[tuple[int, int, Fraction]] = []

    def visit(index: int, coefficient: Fraction) -> None:
        node = g.nodes[index]
        tag = node.op.tag
        if tag == "dot" and len(terms) < 4:
            a, b = node.children
            terms.append((a, b, coefficient))
        elif tag == "scale" and node.op.factor is not None:
            visit(node.children[0], coefficient * node.op.factor)
        elif tag in ("add", "sub"):
            visit(node.children[0], coefficient)
            visit(node.children[1], coefficient if tag == "add" else -coefficient)
        else:
            raise VerificationError("VR-PLAN non-bilinear proof edge")

    if not 0 <= factor.node < len(g.nodes):
        raise VerificationError("VR-PLAN missing proof root")
    visit(factor.node, Fraction(1))
    if any(len(side) not in (1, 2) for side in (factor.left, factor.right)):
        raise VerificationError("VR-PLAN invalid difference")
    expanded = [
        (
            a,
            b,
            Fraction(*factor.multiplier) if i == j else -Fraction(*factor.multiplier),
        )
        for i, a in enumerate(factor.left)
        for j, b in enumerate(factor.right)
    ]
    checks = tuple(k for x, y, _ in terms for k in (x, y))
    if sorted(terms) != sorted(expanded) or checks != factor.checks:
        raise VerificationError("VR-PLAN proof changes coefficients or visits")


def inventory_packet(
    g: sharing.Graph,
    decision: planning.Decision[planning.Program],
    request: bytes,
    plan: Plan,
) -> object:
    """Encode arithmetic with stable source indices independent of worker labels."""
    leaves = {n.op: i for i, n in enumerate(g.nodes) if n.op.source is not None}

    def describe(step: sharing.Node) -> dict[str, object]:
        tag, width, source, members, num, den = "guard", 0, 0, 0, 0, 1
        if isinstance(step, sharing.Node):
            op = step.op
            tag, width = op.tag, len(op.axis or ())
            if op.source is not None:
                if op not in leaves:
                    raise VerificationError("VR-PLAN unbound source")
                source, members = leaves[op], len(op.source.members)
            if op.factor is not None:
                num, den = op.factor.as_integer_ratio()
        return {
            "tag": tag,
            "args": step.children,
            "width": width,
            "source": source,
            "members": members,
            "num": num,
            "den": den,
        }

    programs = [
        {
            "rules": list(c.factors),
            "nodes": [describe(n) for n in c.nodes],
            "roots": [i for _, i in c.roots],
        }
        for c in decision.options
    ]
    return (
        request.decode(),
        (
            list(plan.keys),
            (programs, (decision.costs, decision.winner)),
        ),
    )


def reconstruct(
    g: sharing.Graph, binary: Path, request: bytes, plan: Plan
) -> planning.Decision[planning.Program]:
    """Rebuild every candidate and reprice it without calling the selector."""
    options = planning.candidates(g)
    if not options or options[0].factors or len(options) > planning.MAX_TRIALS:
        raise VerificationError("VR-PLAN invalid reference or search bound")
    prices = planning.Prices()
    costs = []
    for candidate in options:
        built = planning.lower(g, candidate.factors)
        if candidate != built:
            raise VerificationError("VR-PLAN invalid candidate graph")
        costs.append(sum(map(prices.work, built.nodes)))
    decision = planning.Decision(options, tuple(costs), costs.index(min(costs)))
    for alternative in _selection(g, decision, ()).alternatives:
        for factor in alternative:
            _check_factor(g, factor)
    # Python's inventory is a proposal. Lean independently enumerates and
    # lowers the bounded alternatives before accepting even the reference.
    verifier.confirm(
        "VR-PLAN-INVENTORY",
        binary,
        plan.checker,
        inventory_packet(g, decision, request, plan),
    )
    return decision


def check(
    graph: sharing.Graph,
    decision: planning.Decision[planning.Program],
    signs: tuple[int, ...],
    auth: Authorization,
    purpose: Purpose,
    trace: Trace,
) -> None:
    """Bind the reconstructed calculation to this worker's own execution."""
    owner = scope(auth, purpose)
    if trace.selection is None:
        raise VerificationError("VR-REPLAY missing plan selection")
    cert = _selection(graph, decision, signs)
    if trace.selection != cert:
        raise VerificationError(
            "VR-REPLAY VR-PLAN altered choice, sign or original use"
        )
    graph, _ = _physical(graph, decision)
    # The resident scheduler visits each dependency before its first consumer.
    # A worker may label those visits differently. The labels must form a bijection.
    ids = tuple(k for _, _, k in trace.visits)
    if sorted(ids) != list(range(len(graph.nodes))):
        raise VerificationError("VR-REPLAY missing or repeated node execution")
    expected = _describe(graph, owner, purpose, ids, tuple((0, 0, k) for k in ids))
    if trace != expected.model_copy(update={"selection": cert}):
        raise VerificationError("VR-REPLAY trace differs from the authorized graph")
