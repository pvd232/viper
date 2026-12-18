"""Own durable dispatch and atomic publication for independently checked batches."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

from . import ontology as o
from ._local_scope import local_scope_root
from ._metric_batch import _issued, _Values, _words, evidence
from .evidence import VerificationError
from .repository import ROOT_FILES, resolve_root
from .storage import ArtifactStore

_Inputs = Iterable[Mapping[str, o.Data | o.ArtifactRef]]
_Bindings = tuple[tuple[str, o.ArtifactRef], ...]
_Verifier = Callable[[tuple[_Values, ...]], o.Data]


def _start(
    records: o.Records, metric: o.Definition, arguments: _Inputs, workers: int
) -> o.ArtifactRef:
    if metric.purpose != "metric" or type(workers) is not int or workers < 1:
        raise VerificationError("expected a metric and a positive worker count")
    definition = records.publish(metric)
    shared: dict[o.Data, o.ArtifactRef] = {}

    def bind(value: o.Data | o.ArtifactRef) -> o.ArtifactRef:
        if isinstance(value, o.ArtifactRef):
            return value
        if not isinstance(value, o.Data):
            raise VerificationError("expected a data argument or published reference")
        if value not in shared:
            shared[value] = records.publish(value)
        return shared[value]

    calls = tuple(
        o.Application(
            definition=definition,
            arguments=tuple((name, bind(value)) for name, value in row.items()),
        )
        for row in arguments
    )
    request = records.issue(o.Assignment(scope=uuid4().hex, calls=calls))
    return records.start(
        o.Execution(
            assignment=request, starts=tuple(uuid4().hex for _ in range(workers))
        )
    )


def issue(
    root: Path | None, metric: o.Definition, arguments: _Inputs, workers: int
) -> o.ArtifactRef:
    """Commit every argument, occurrence and worker identity before dispatch."""
    if root is None:
        root = resolve_root(require_git=False)
    else:
        scope = local_scope_root()
        if scope is not None and root.resolve() != scope:
            raise VerificationError(
                "batch destination differs from the scoped workspace"
            )
    root.mkdir(exist_ok=True, parents=True)
    marker = root / "viper.toml"
    if not marker.exists():
        with marker.open("x") as workspace:
            workspace.write(ROOT_FILES["viper.toml"])
    with o.Records.transaction(ArtifactStore(root).registry, write=True) as records:
        return _start(records, metric, arguments, workers)


def _complete(
    records: o.Records,
    owner: o.ArtifactRef,
    rows: tuple[_Values, ...],
    checker: str,
    scope: o.Data,
    reason: str,
) -> tuple[o.ArtifactRef, tuple[o.ArtifactRef, ...]]:
    execution = _issued(records, owner)
    calls = records.read(execution.assignment, o.Assignment).calls
    if records.lookup("result", execution.assignment.digest) or records.checks(owner):
        raise VerificationError("batch already published")
    if len(rows) != len(calls):
        raise VerificationError("incomplete metric batch")
    refs = tuple(
        records.complete(o.MetricResult(producer=owner.select(i), fields=_words(row)))
        for i, row in enumerate(rows)
    )
    exact = evidence(records, owner, zip(refs, rows, strict=True))
    producer = records.begin_call(
        "verification",
        checker,
        (("subject", owner), ("scope", records.publish(scope)), ("evidence", exact)),
        ("verdict",),
    )
    proof = records.complete(
        o.VerificationResult(
            producer=producer, fields=o.Verdict(decision="passed", reason=reason)
        )
    )
    records.link_check(owner, proof)
    return proof, refs


def _checked(values: Iterable[_Values], verify: _Verifier):
    rows = tuple(tuple((name, q) for name, q in row) for row in values)
    if any(
        type(name) is not str or type(q) is not Fraction
        for row in rows
        for name, q in row
    ):
        raise VerificationError("expected named exact fractions")
    scope = verify(rows)
    if not isinstance(scope, o.Data) or not scope.content:
        raise VerificationError("expected independent verification scope")
    return rows, scope


@dataclass(frozen=True, slots=True)
class Publication:
    """Keep every dependent result in the transaction of its source measurements."""

    _records: o.Records = field(repr=False)
    verification: o.ArtifactRef
    measurements: tuple[o.ArtifactRef, ...]
    _results: set[o.ArtifactRef] = field(default_factory=set, init=False, repr=False)
    _diagnostics: set[o.ArtifactRef] = field(
        default_factory=set, init=False, repr=False
    )

    def __post_init__(self) -> None:
        self._results.update(self.measurements)

    def summaries(
        self,
        *,
        metric: o.Definition,
        arguments: _Inputs,
        values: Iterable[_Values],
        checker: str,
        verify: _Verifier,
        reason: str,
    ) -> tuple[o.ArtifactRef, ...]:
        """Bind checked group statistics to this exact source verification."""

        def requests() -> Iterator[Mapping[str, o.Data | o.ArtifactRef]]:
            for row in arguments:
                if "verification" in row:
                    raise VerificationError("summary cannot replace its verification")
                yield {"verification": self.verification, **row}

        owner = _start(self._records, metric, requests(), 1)
        rows, scope = _checked(values, verify)
        _, refs = _complete(self._records, owner, rows, checker, scope, reason)
        self._results.update(refs)
        return refs

    def diagnostic(
        self,
        *,
        implementation: str,
        fields: _Bindings,
        sources: _Bindings | None = None,
    ) -> o.ArtifactRef:
        """Publish one named selection of this batch's original occurrences."""
        refs = tuple(ref for _, ref in fields)
        if (
            not refs
            or len(set(refs)) != len(refs)
            or not self._results.issuperset(refs)
        ):
            raise VerificationError("expected distinct batch result references")
        if sources is not None:
            cited = tuple(o.ArtifactRef(digest=ref.digest) for _, ref in sources)
            if cited != self.measurements:
                raise VerificationError("different batch occurrence order")
        inputs = fields if sources is None else sources
        producer = self._records.begin_call(
            "diagnostic",
            implementation,
            (("verification", self.verification), *inputs),
            tuple(name for name, _ in fields),
        )
        ref = self._records.complete(
            o.ReferenceResult(producer=producer, fields=fields)
        )
        self._diagnostics.add(ref)
        return ref

    def report(
        self,
        *,
        implementation: str,
        diagnostics: dict[str, o.ArtifactRef],
        views: dict[str, o.Data],
    ) -> o.ArtifactRef:
        """Attach saved views to named findings within this publication."""
        from .visualization import save_views  # noqa: PLC0415

        if not self._diagnostics.issuperset(diagnostics.values()):
            raise VerificationError("expected this batch's diagnostic references")
        return save_views(
            self._records,
            implementation=implementation,
            diagnostics=diagnostics,
            views=views,
        )


@contextmanager
def publish(
    root: Path | None,
    execution: o.ArtifactRef,
    values: Iterable[_Values],
    checker: str,
    verify: _Verifier,
    reason: str,
) -> Iterator[Publication]:
    """Commit dependent results together and retain dispatch on failure."""
    store = ArtifactStore(root)
    rows, scope = _checked(values, verify)
    with o.Records.transaction(store.registry, write=True) as records:
        proof, refs = _complete(records, execution, rows, checker, scope, reason)
        yield Publication(records, proof, refs)


def read(root: Path | None):
    """Open an authenticated read-only snapshot for independent policy replay."""
    return o.Records.transaction(ArtifactStore(root).registry)
