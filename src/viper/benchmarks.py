"""Publish verified VIPER benchmark receipts and explicitly select a result."""

from __future__ import annotations

import json
import re
from collections.abc import Generator, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path
from typing import Literal

from ._benchmark_store import (
    PromotionDurabilityError,
    Store,
    component,
    digest,
    encode,
    valid_key,
    write,
)
from ._source import RunFetcher, run_source_policy
from ._terminal import read_local_benchmark_terminal, read_verified_bytes
from ._verification.storage import RecordResolver
from .execution.results import BenchmarkExecutionResult
from .repository import read_source, resolve_root
from .storage import ArtifactStore
from .verification import VerificationSession

__all__ = [
    "PromotionDurabilityError",
    "Member",
    "Promotion",
    "Result",
    "aggregate",
    "current",
    "history",
    "pin",
    "publish",
    "verify",
]

Receipt = BenchmarkExecutionResult | Path | str


@dataclass(frozen=True)
class Member:
    """Bind one run and seed to the verified comparison and metric definitions."""

    run_id: str
    seed: int
    receipt: str
    sha256: str
    specification: str
    benchmark_id: str
    status: str
    scores: tuple[tuple[str, float, str], ...]


@dataclass(frozen=True)
class Result:
    """Describe a reproducible publication, including every member of a mean."""

    members: tuple[Member, ...]
    metric: str | None
    reduction: Literal["mean"] | None
    exact: str | None
    value: float | None

    @property
    def id(self) -> str:
        """Return the stable ID used by pin and verify."""
        return digest(_bytes(self))


@dataclass(frozen=True)
class Promotion:
    """Describe one explicit decision with a link to the preceding decision."""

    name: str
    previous: str | None
    result: Result

    @property
    def id(self) -> str:
        """Identify this position in the selection's immutable history."""
        return digest(_event(self))


def _bytes(result: Result) -> bytes:
    """Compute publication identity without placing the digest inside itself."""
    return encode({"schema": "viper.benchmark.publication.v1", **asdict(result)})


def _event(entry: Promotion) -> bytes:
    """Commit to the name, result and entire chain of previous selections."""
    return encode(
        {
            "schema": "viper.benchmark.promotion.v1",
            "name": entry.name,
            "previous": entry.previous,
            "result": entry.result.id,
        }
    )


def _head(name: str, key: str) -> bytes:
    """Define one portable selection pointer."""
    return encode(
        {"schema": "viper.benchmark.selection.v1", "name": name, "event": key}
    )


def _document(raw: bytes) -> dict:
    """Reject non-object or noncanonical JSON, including duplicate keys."""
    obj = json.loads(raw)
    if not isinstance(obj, dict) or encode(obj) != raw:
        raise ValueError("invalid benchmark record")
    return obj


def _combine(
    members: tuple[Member, ...], metric: str | None, reduction: str | None
) -> Result:
    """Admit only comparable occurrences and reduce their exact binary64 values."""
    if not members or any(m.status not in {"verified", "passed"} for m in members):
        raise ValueError("independently verified benchmarks required")
    if len({m.run_id for m in members}) != len(members) or len(
        {m.sha256 for m in members}
    ) != len(members):
        raise ValueError("duplicate benchmark member")
    if len({(m.benchmark_id, m.specification) for m in members}) != 1:
        raise ValueError("incompatible benchmark specifications")
    if reduction is None:
        if len(members) != 1 or metric is not None:
            raise ValueError("single benchmark required")
        scores = members[0].scores
        return Result(
            members, None, None, None, scores[0][1] if len(scores) == 1 else None
        )
    if reduction != "mean" or not metric:
        raise ValueError("mean requires a metric")
    terms = [
        (v, identity) for m in members for k, v, identity in m.scores if k == metric
    ]
    if len(terms) != len(members) or len({identity for _, identity in terms}) != 1:
        raise ValueError("missing or incompatible metric")
    mean = sum((Fraction.from_float(v) for v, _ in terms), Fraction(0)) / len(members)
    return Result(members, metric, "mean", str(mean), float(mean))


class _Audit:
    """Share a verification session within one operation, never across calls."""

    def __init__(
        self, store: Store, fetcher: RunFetcher, verifier: VerificationSession
    ):
        """Retain the exact verified specification bytes for publication."""
        self.store = store
        self.fetcher = fetcher
        self.verifier = verifier
        self.specs: dict[str, bytes] = {}
        self.cache: dict[str, Result] = {}

    def member(self, source: Receipt) -> Member:
        """Resolve canonical bytes and check both attempts via VIPER's verifier."""
        path = (
            source.path
            if isinstance(source, BenchmarkExecutionResult)
            else Path(source)
        )
        ref, record = read_local_benchmark_terminal(
            self.store.root, path, fetcher=self.fetcher
        )
        if isinstance(source, BenchmarkExecutionResult) and (
            source.reference != ref or source.record != record
        ):
            raise ValueError("substituted benchmark execution result")
        checked = self.verifier.verify_benchmark_reference(ref)
        if checked.result != record:
            raise ValueError("terminal receipt differs from verified evidence")
        plan = checked.run.plan
        spec = record.benchmark
        self.specs[spec.sha256] = read_verified_bytes(self.fetcher, spec)
        definitions = {
            m.metric_id: digest(encode(m.model_dump(mode="json")))
            for m in plan.experiment.metrics
        }
        scores = tuple(
            (m.metric_id, m.candidate_value, definitions[m.metric_id])
            for m in record.metrics
        )
        if plan.benchmark is None or not all(m.matched for m in record.metrics):
            raise ValueError("benchmark confirmation failed")
        return Member(
            plan.run.run_id,
            plan.run.seed,
            ref.stored_at.path,
            ref.sha256,
            spec.sha256,
            plan.benchmark.benchmark_id,
            record.status,
            scores,
        )

    def reconstruct(self, raw: bytes) -> Result:
        """Recompute every published field from immutable terminal references."""
        item = _document(raw)
        sources = tuple(self.member(m["receipt"]) for m in item["members"])
        result = _combine(sources, item["metric"], item["reduction"])
        if _bytes(result) != raw:
            raise ValueError("benchmark content disagrees with its evidence")
        return result

    def published(self, key: str) -> Result:
        """Check address, publication, terminal evidence and specification copy."""
        if key not in self.cache:
            raw = self.store.result(key).read_bytes()
            if digest(raw) != key:
                raise ValueError("benchmark digest mismatch")
            result = self.reconstruct(raw)
            spec = result.members[0].specification
            if self.store.spec(spec).read_bytes() != self.specs[spec]:
                raise ValueError("published specification mismatch")
            self.cache[key] = result
        return self.cache[key]

    def select(self, source: Receipt | Result) -> Result:
        """Resolve a published ID, published file or the exact original result."""
        if isinstance(source, Result):
            key = source.id
        elif isinstance(source, str) and re.fullmatch("[0-9a-f]{64}", source):
            key = source
        elif isinstance(source, (str, Path)) and Path(source).suffix == ".json":
            path = Path(source)
            key = path.stem
            if (self.store.root / path) != self.store.result(key):
                raise ValueError("expected canonical publication path")
        else:
            key = _combine((self.member(source),), None, None).id
        return self.published(key)

    def chain(self, name: str) -> Iterator[Promotion]:
        """Resolve a stable head snapshot and check each predecessor by digest."""
        path = self.store.head(name)
        if not path.exists():
            return
        raw = path.read_bytes()
        key = valid_key(_document(raw)["event"])
        if raw != _head(name, key):
            raise ValueError("selection name or schema mismatch")
        seen: set[str] = set()
        while True:
            if key in seen:
                raise ValueError("cyclic promotion history")
            seen.add(key)
            raw = self.store.event(key).read_bytes()
            if digest(raw) != key:
                raise ValueError("promotion digest mismatch")
            obj = _document(raw)
            entry = Promotion(
                name, obj["previous"], self.published(valid_key(obj["result"]))
            )
            if raw != _event(entry):
                raise ValueError("invalid promotion record")
            yield entry
            if entry.previous is None:
                return
            key = valid_key(entry.previous)


@contextmanager
def _audit(
    root: Path | None, trusted_source_repositories: frozenset[str] | None
) -> Generator[_Audit]:
    """Confine implicit trust to local history in the active workspace."""
    policy, local = run_source_policy(None, trusted_source_repositories)
    if local is not None:
        if root is not None and resolve_root(root) != local:
            raise ValueError("explicit trust required outside the active workspace")
        store = Store(local)
        repo = next(iter(policy.trusted_source_repositories))
    else:
        store = Store(resolve_root(root))
        repo = str(read_source(store.root).repository)
    if not policy.permits_source(repo):
        raise ValueError("workspace origin is outside the approved sources")
    with RunFetcher(
        store.root, ArtifactStore(store.root), repo, local_source=local
    ) as fetcher:
        yield _Audit(
            store, fetcher, VerificationSession(policy, RecordResolver(fetcher))
        )


def _name(store: Store, name: str | None) -> str:
    """Prefer the caller's selection name over its configured default."""
    return component(store.cfg.name if name is None else name)


def aggregate(
    confirmations: Iterable[Receipt],
    *,
    metric: str,
    reduction: str = "mean",
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] | None = None,
) -> Result:
    """Compute a mean in caller order without publishing or selecting it."""
    with _audit(root, trusted_source_repositories) as audit:
        return _combine(
            tuple(audit.member(r) for r in confirmations), metric, reduction
        )


def publish(
    result: Receipt | Result,
    *,
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] | None = None,
) -> Result:
    """Persist a confirmed result and its specification without changing a head."""
    with _audit(root, trusted_source_repositories) as audit:
        checked = (
            audit.reconstruct(_bytes(result))
            if isinstance(result, Result)
            else _combine((audit.member(result),), None, None)
        )
        spec = checked.members[0].specification
        write(audit.store.root, audit.store.spec(spec), audit.specs[spec])
        write(audit.store.root, audit.store.result(checked.id), _bytes(checked))
        return checked


def pin(
    result: Receipt | Result,
    *,
    name: str | None = None,
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] | None = None,
) -> Promotion:
    """Select an existing publication explicitly, even when another scores higher."""
    with _audit(root, trusted_source_repositories) as audit:
        selected = _name(audit.store, name)
        with audit.store.locked():
            confirmed = audit.select(result)
            history = tuple(audit.chain(selected))
            entry = Promotion(selected, history[0].id if history else None, confirmed)
            write(audit.store.root, audit.store.event(entry.id), _event(entry))
            write(
                audit.store.root,
                audit.store.head(selected),
                _head(selected, entry.id),
                event_id=entry.id,
            )
            return entry


def current(
    *,
    name: str | None = None,
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] | None = None,
) -> Result | None:
    """Read the selected result, returning None only for an absent selection."""
    with _audit(root, trusted_source_repositories) as audit:
        entry = next(audit.chain(_name(audit.store, name)), None)
        return entry.result if entry else None


def history(
    *,
    name: str | None = None,
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] | None = None,
) -> tuple[Promotion, ...]:
    """Return verified promotions newest first, including repeated selections."""
    with _audit(root, trusted_source_repositories) as audit:
        return tuple(audit.chain(_name(audit.store, name)))


def verify(
    result: Receipt | Result | None = None,
    *,
    name: str | None = None,
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] | None = None,
) -> Result:
    """Recheck a specific publication or the selected result and its full history."""
    if result is not None and name is not None:
        raise ValueError("choose a publication or a named selection")
    with _audit(root, trusted_source_repositories) as audit:
        if result is not None:
            return audit.select(result)
        entries = tuple(audit.chain(_name(audit.store, name)))
        if not entries:
            raise ValueError("no benchmark pinned")
        return entries[0].result
