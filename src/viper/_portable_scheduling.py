"""Schedule checked v1 graphs and publish only complete logical batches."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from . import _portable_sharing as cs
from ._portable_planning import Decision, Factor, Guard, Prices, choose, lower
from .evidence import VerificationError


@dataclass(frozen=True, slots=True)
class Slot:
    """Bind physical placement to both caller position and original ID."""

    call: int
    ordinal: int


Tile = tuple[Slot | None, ...]


@dataclass(frozen=True, slots=True)
class Schedule:
    """Keep the whole authenticated graph independent of physical layout."""

    graph: cs.Graph
    tiles: tuple[Tile, ...]
    # None selects automatically. An empty tuple forces the reference.
    factors: tuple[Factor, ...] | None = None
    prices: Prices = Prices()


@dataclass(frozen=True, slots=True)
class Attempt:
    """Record a physical evaluation by lowered program index, including failure."""

    tile: int
    slot: int
    node: int
    error: str | None


@dataclass(frozen=True, slots=True)
class Result:
    """Return ordered fields and failed batches in first-use order."""

    fields: tuple[tuple[cs.Address, Fraction], ...]
    failed: tuple[str, ...]
    attempts: tuple[Attempt, ...]
    evictions: tuple[tuple[int, tuple[int, ...]], ...]
    decision: Decision | None = None


def _compatible(request: cs.Request) -> None:
    representatives: dict[str, int] = {}
    for i, batch in enumerate(request.batches):
        c = request.calls[i]
        first = request.calls[representatives.setdefault(batch, i)]
        if not cs.same(c.fields, first.fields) or not cs.same(
            c.pin.pin.checker, first.pin.pin.checker
        ):
            raise VerificationError("VR-BATCH incompatible calls in one batch")


def schedule(
    request: cs.Request,
    *,
    sharing: bool = True,
    width: int | None = None,
    pad: bool = False,
    order: tuple[int, ...] | None = None,
) -> Schedule:
    """Discover globally before splitting each batch into physical tiles."""
    graph = cs.discover(request, sharing=sharing)
    _compatible(request)
    n = len(request.calls)
    if type(pad) is not bool or (
        width is not None and (type(width) is not int or width < 1)
    ):
        raise VerificationError("VR-TILE invalid tile controls")
    if order is None:
        order = tuple(range(n))
    if (
        type(order) is not tuple
        or any(type(i) is not int for i in order)
        or sorted(order) != list(range(n))
    ):
        raise VerificationError("VR-TILE invalid gather order")
    groups: dict[str, list[Slot]] = {}
    for i in order:
        groups.setdefault(request.batches[i], []).append(
            Slot(i, request.calls[i].ordinal)
        )
    tiles: list[Tile] = []
    for group in groups.values():
        size = width or len(group)
        for j in range(0, len(group), size):
            live = tuple(group[j : j + size])
            tiles.append(live + (None,) * (size - len(live)) if pad else live)
    return Schedule(graph, tuple(tiles))


def _check(request: cs.Request, plan: Schedule, sharing: bool) -> None:
    if type(plan) is not Schedule or type(plan.tiles) is not tuple:
        raise VerificationError("VR-TILE malformed plan")
    cs.expand(request, plan.graph, sharing=sharing)
    _compatible(request)
    covered: set[int] = set()
    for tile in plan.tiles:
        if type(tile) is not tuple or not tile or tile[0] is None:
            raise VerificationError("VR-TILE empty tile")
        padding = False
        batch = None
        for slot in tile:
            if slot is None:
                padding = True
                continue
            if (
                padding
                or type(slot) is not Slot
                or type(slot.call) is not int
                or not 0 <= slot.call < len(request.calls)
                or slot.call in covered
                or type(slot.ordinal) is not int
                or slot.ordinal != request.calls[slot.call].ordinal
            ):
                raise VerificationError("VR-TILE invalid, repeated or misplaced call")
            label = request.batches[slot.call]
            if batch is not None and label != batch:
                raise VerificationError("VR-TILE mixed failure boundaries")
            batch = label
            covered.add(slot.call)
    if len(covered) != len(request.calls):
        raise VerificationError("VR-TILE missing call")


def execute(
    request: cs.Request,
    plan: Schedule,
    *,
    sharing: bool = True,
    flush_after: tuple[int, ...] = (),
) -> Result:
    """Run a checked CPU schedule with a fresh cache and deferred publication.

    A flush releases every resident value after the given zero-based tile.
    Failure of a node invalidates every consuming batch, even a prior tile.
    """
    _check(request, plan, sharing)
    return _execute_checked(plan, request.batches, flush_after)


def execute_single(graph: cs.Graph) -> Result:
    """Give a reconstructed single-call graph the same scheduler and fresh cache."""
    return _execute_checked(Schedule(graph, ((Slot(0, 0),),)), ("single",), ())


def _execute_checked(
    plan: Schedule, batches: tuple[str, ...], flush_after: tuple[int, ...]
) -> Result:
    """Resolve checked roots and record actual visits, including every cache miss."""
    if (
        type(flush_after) is not tuple
        or any(type(t) is not int or not 0 <= t < len(plan.tiles) for t in flush_after)
        or len(set(flush_after)) != len(flush_after)
    ):
        raise VerificationError("VR-TILE invalid eviction boundary")
    decision = None
    if plan.factors is None:
        epochs: list[int] = []
        if flush_after:
            # Tiles can run out of caller order. Assign each call its cache lifetime.
            epochs = [0] * len(batches)
            epoch = 0
            for t, tile in enumerate(plan.tiles):
                for slot in tile:
                    if slot is not None:
                        epochs[slot.call] = epoch
                if t in flush_after:
                    epoch += 1
        decision = choose(plan.graph, plan.prices, tuple(epochs))
        selected = decision.options[decision.winner]
        graph = lower(plan.graph, selected.factors)
        if graph != selected.program:
            raise VerificationError("VR-PLAN changed physical program")
    else:
        graph = lower(plan.graph, plan.factors)
    consumers: list[set[str]] = [set() for _ in graph.nodes]
    roots: list[list[tuple[cs.Address, int]]] = [[] for _ in batches]
    for address, node in graph.roots:
        roots[address.call].append((address, node))
        consumers[node].add(address.batch)
    # Propagate batch ownership through both new arithmetic and validation edges.
    for i in reversed(range(len(graph.nodes))):
        for child in graph.nodes[i].children:
            consumers[child].update(consumers[i])
    failed: set[str] = set()
    dead: set[int] = set()
    cache: dict[int, cs.Value] = {}
    attempts: list[Attempt] = []
    evictions: list[tuple[int, tuple[int, ...]]] = []
    staged: dict[cs.Address, Fraction] = {}

    def resolve(k: int, t: int, s: int) -> cs.Value | None:
        if k in dead:
            return None
        if k in cache:
            return cache[k]
        operation = graph.nodes[k]
        inputs: list[cs.Value] = []
        for child in operation.children:
            operand = resolve(child, t, s)
            if operand is None:
                return None
            inputs.append(operand)
        if isinstance(operation, Guard):
            # Checks have run. Only arithmetic and source reads count as attempts.
            return inputs[-1]
        try:
            value = cs.compute(operation.op, tuple(inputs))
        except (ArithmeticError, VerificationError) as exc:
            dead.add(k)
            failed.update(consumers[k])
            attempts.append(Attempt(t, s, k, type(exc).__name__))
            return None
        attempts.append(Attempt(t, s, k, None))
        cache[k] = value
        return value

    for t, tile in enumerate(plan.tiles):
        for s, slot in enumerate(tile):
            if slot is None:
                continue
            for address, k in roots[slot.call]:
                value = resolve(k, t, s)
                if value is None:
                    failed.add(address.batch)
                    continue
                if type(value) is not Fraction:
                    raise VerificationError("VR-TILE expected an exact scalar")
                try:
                    float(value)
                except OverflowError:
                    failed.add(address.batch)
                    continue
                staged[address] = value
        if t in flush_after:
            evictions.append((t, tuple(sorted(cache))))
            cache.clear()
    fields = tuple((a, staged[a]) for a, _ in graph.roots if a.batch not in failed)
    rejected = tuple(b for b in dict.fromkeys(batches) if b in failed)
    return Result(fields, rejected, tuple(attempts), tuple(evictions), decision)


def check_replies(
    request: cs.Request,
    plan: Schedule,
    result: Result,
    *,
    sharing: bool = True,
    flush_after: tuple[int, ...] = (),
) -> None:
    """Replay an exact CPU result and reject altered fields, traces or failures."""
    expected = execute(request, plan, sharing=sharing, flush_after=flush_after)
    if not cs.same(result, expected):
        # A different worker changes both the plan witness and the occurrence.
        # Diagnose that ownership violation before comparing optimization costs.
        if type(result) is Result and not cs.same(result.fields, expected.fields):
            raise VerificationError("VR-TILE ordered field or worker differs")
        if type(result) is Result and not cs.same(result.decision, expected.decision):
            raise VerificationError("VR-PLAN changed alternatives, costs or winner")
        raise VerificationError("VR-TILE result differs from checked execution")
