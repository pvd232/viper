"""Resolve ordered keys against a verified single-file output in one worker."""

from __future__ import annotations

import inspect
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from types import MappingProxyType
from typing import Any
from zipfile import BadZipFile

import numpy as np
from numpy.lib.npyio import NpzFile
from numpy.typing import NDArray
from pydantic import Field

from ._cloud import canonical_json_bytes
from ._entity_probe import Probe, ResolutionError, envelope, label, u32
from ._file_identity import identify_path
from ._modules import load_module, verify_artifact_loader_bytes
from ._schema import SHA256, ProtocolModel
from .artifact_values import _FileObject, readable
from .ids import OutputName, RunId, StageId
from .outputs import EntitySpec, OutputSpec
from .references import _FileIdentity
from .repository import resolve_path

Request = tuple[tuple[str, int], ...]


class EntitySource(ProtocolModel):
    """Retain the original producer independently of equal artifact bytes."""

    run: RunId
    attempt: int = Field(strict=True, gt=0)
    stage: StageId
    output: OutputName
    artifact_sha256: SHA256
    artifact_bytes: int = Field(ge=0)
    declaration: OutputSpec

    def _identity(self) -> _FileIdentity:
        """Restore the internal check for a candidate artifact at any location."""
        return _FileIdentity(sha256=self.artifact_sha256, bytes=self.artifact_bytes)

    def scope(self) -> tuple[str, str, int, str, str, str, str]:
        """Commit the loader, fields, concrete types and dependencies together."""
        spec = self.declaration.entity
        if spec is None or self.declaration.loader is None:
            raise ResolutionError("missing interpretation")
        digest = _FileIdentity._from_bytes(canonical_json_bytes(self.declaration))
        return (
            spec.profile,
            self.run,
            self.attempt,
            self.stage,
            self.output,
            self.artifact_sha256,
            digest.sha256,
        )

    def header(self) -> bytes:
        """Encode the seven fields in PackedFit.Codec.scope order."""
        profile, run, attempt, stage, output, sha, interp = self.scope()
        return (
            label(profile)
            + label(run)
            + u32(attempt)
            + label(stage)
            + label(output)
            + label(sha)
            + label(interp)
        )


@dataclass(frozen=True, slots=True)
class MetricInput:
    """Keep one value for a named metric input together with its source key and row."""

    source: EntitySource
    role: str
    key: int
    row: int
    value: Any


def _immutable(array: NDArray[Any]) -> bool:
    """A read-only view can still have a mutable owner."""
    base: object = array
    while isinstance(base, np.ndarray):
        if base.flags.writeable:
            return False
        base = base.base
    return type(base) is bytes


def _labels(axis: tuple[str, ...]) -> bytes:
    """Prefix each label with its UTF-8 byte count, including fixed-width IDs."""
    count = u32(len(axis))
    width = len(axis[0]) if axis else 0
    if 0 < width < 128 and all(g.isascii() and len(g) == width for g in axis):
        prefix = u32(width)
        return count + prefix + prefix.decode("ascii").join(axis).encode("ascii")
    return count + b"".join(map(label, axis))


def _axis(genes: object) -> tuple[str, ...]:
    """Exclude lossy conversions before encoding the typed value."""
    if type(genes) is not tuple or any(type(g) is not str for g in genes):
        raise ResolutionError("invalid gene axis")
    return genes


@dataclass(frozen=True, slots=True)
class _Table:
    """Keep the independent source bytes for positive and negative certificates."""

    genes: tuple[str, ...]
    keys: tuple[int, ...]
    rows: tuple[bytes, ...]

    def packed(self, source: EntitySource) -> bytes:
        """Preserve every weight bit, including the sign of zero."""
        body = b"".join(
            u32(k) + row for k, row in zip(self.keys, self.rows, strict=True)
        )
        return source.header() + _labels(self.genes) + u32(len(self.keys)) + body

    def absent(self, source: EntitySource) -> bytes:
        """Materialize JSON words only for the checker's null observation mode."""
        rows = [
            (k, np.frombuffer(row, dtype="<u4").tolist())
            for k, row in zip(self.keys, self.rows, strict=True)
        ]
        return envelope(source.scope(), (self.genes, rows))


def _reference(raw: bytes, spec: EntitySpec) -> _Table:
    """Decode the original bytes independently of the candidate loader and view."""
    archive = np.load(BytesIO(raw))
    if not isinstance(archive, NpzFile):
        raise ResolutionError("expected an NPZ file")
    with archive:
        fields = (spec.shared_field, spec.key_field, spec.row_field)
        if any(archive.files.count(name) != 1 for name in fields):
            raise ResolutionError("missing or ambiguous source column")
        genes, ids, rows = (archive[name] for name in fields)
        if (
            genes.ndim != 1
            or genes.dtype.kind != "U"
            or ids.ndim != 1
            or ids.dtype != np.dtype("<i4")
            or rows.dtype != np.dtype("<f4")
            or rows.shape != (ids.size, genes.size)
        ):
            raise ResolutionError("invalid source representation")
        return _Table(
            tuple(genes.tolist()), tuple(ids.tolist()), tuple(r.tobytes() for r in rows)
        )


def selected_rows(
    source: EntitySource, raw: bytes, keys: tuple[int, ...]
) -> tuple[tuple[str, ...], tuple[tuple[int, list[int]], ...]]:
    """Resolve IDs from the original NPZ columns and preserve every binary32 bit."""
    entity = source.declaration.entity
    if entity is None:
        raise ResolutionError("missing interpretation")
    table = _reference(raw, entity)
    positions = _positions(table.keys)
    try:
        rows = tuple(positions[key] for key in keys)
    except KeyError as exc:
        raise ResolutionError("unknown portable input key") from exc
    return table.genes, tuple(
        (row, np.frombuffer(table.rows[row], dtype="<u4").tolist()) for row in rows
    )


def packed_source(source: EntitySource, raw: bytes) -> bytes:
    """Use the same independent NPZ interpretation for numeric certification."""
    entity = source.declaration.entity
    if entity is None:
        raise ResolutionError("missing interpretation")
    return _reference(raw, entity).packed(source)


def _positions(keys: tuple[int, ...]) -> Mapping[int, int]:
    """Establish both directions of IndexOK before publishing the index."""
    positions: dict[int, int] = {}
    for i, key in enumerate(keys):
        if key < 0 or key in positions:
            raise ResolutionError("negative or duplicate source key")
        positions[key] = i
    return MappingProxyType(positions)


@dataclass(frozen=True, slots=True)
class _Index:
    """Own one immutable interpretation and a separate Lean reference envelope."""

    owner: object
    source: EntitySource
    file: _FileObject
    reference: _Table
    positions: Mapping[int, int]
    genes: tuple[str, ...]
    rows: NDArray[np.float32]
    value_type: type[Any]

    def read_metric_input(self, role: str, row: int) -> MetricInput:
        """Read the observed key at the witness, independently of the request."""
        value = self.value_type(gene_ids=self.genes, weights=self.rows[row])
        if type(value) is not self.value_type:
            raise ResolutionError("wrong argument type")
        return MetricInput(
            source=self.source,
            role=role,
            key=self.reference.keys[row],
            row=row,
            value=value,
        )


def _admit(
    root: Path,
    owner: object,
    source: EntitySource,
    file: _FileObject,
    raw: bytes,
    argument_type: type[Any] | None = None,
) -> tuple[_Index, bool]:
    """Load the declared bank from the same bytes used by the reference decoder."""
    loader, spec = source.declaration.loader, source.declaration.entity
    if loader is None or spec is None:
        raise ResolutionError("undeclared entity loader")
    reference = _reference(raw, spec)
    originals = reference.keys
    path = resolve_path(root, loader.path, operation="read")
    verify_artifact_loader_bytes(loader, path.read_bytes())
    for dep in spec.dependencies:
        identify_path(resolve_path(root, dep.path, operation="read"), expected=dep)
    with load_module(path, root=root) as (module, _):
        bank = getattr(module, loader.symbol)(
            readable(_FileObject(file.identity, lambda: BytesIO(raw)))
        )
        if type(bank) is not getattr(module, spec.bank_type):
            raise ResolutionError("wrong bank type")
        value_type = getattr(module, spec.value_type)
        genes = _axis(getattr(bank, spec.shared_field))
        ids, rows = getattr(bank, spec.key_field), getattr(bank, spec.row_field)
    if (
        type(ids) is not np.ndarray
        or ids.dtype != np.dtype("<i4")
        or ids.ndim != 1
        or tuple(ids.tolist()) != originals
        or type(rows) is not np.ndarray
        or rows.dtype != np.dtype("<f4")
        or rows.shape != (len(originals), len(genes))
    ):
        raise ResolutionError("decoder changed key order or representation")
    # An isolated loader import creates a distinct Python class. Use the
    # declared metric class only when it comes from the identical loader file.
    if argument_type is not None:
        if (
            argument_type.__qualname__ != spec.value_type
            or Path(inspect.getfile(argument_type)).resolve() != path.resolve()
        ):
            raise ResolutionError("argument class differs from loader")
        value_type = argument_type
    # Keep a private array header. Share only storage backed by immutable bytes.
    stable_rows = _immutable(rows)
    if stable_rows:
        frozen = rows.view()
    else:
        frozen = np.frombuffer(rows.tobytes(), dtype="<f4").reshape(rows.shape)
    index = _Index(
        owner,
        source,
        file,
        reference,
        _positions(originals),
        genes,
        frozen,
        value_type,
    )
    return index, stable_rows and _immutable(ids)


def _observe(metric_input: MetricInput) -> tuple[tuple[str, ...], bytes]:
    """Observe the actual candidate through its public coordinates."""
    genes, weights = metric_input.value.gene_ids, metric_input.value.weights
    if (
        type(weights) is not np.ndarray
        or weights.dtype != np.dtype("<f4")
        or weights.shape != (len(genes),)
    ):
        raise ResolutionError("invalid weight vector")
    if not _immutable(weights):
        raise ResolutionError("mutable argument")
    witness = label(metric_input.role) + u32(metric_input.key) + u32(metric_input.row)
    return genes, witness + weights.tobytes()


def _observations(slots: tuple[MetricInput, ...]) -> bytes:
    """Write one observed axis only after checking all slots share it."""
    genes, first = _observe(slots[0])
    axis = _axis(genes)
    hits = [first]
    for slot in slots[1:]:
        other, hit = _observe(slot)
        if other is not axis and _axis(other) != axis:
            raise ResolutionError("checker rejected mixed axes")
        hits.append(hit)
    return slots[0].source.header() + _labels(axis) + u32(len(hits)) + b"".join(hits)


def _validate_key(key: int) -> None:
    """Match Lean natural numbers and reject Boolean aliases."""
    if type(key) is not int or key < 0:
        raise ResolutionError("expected a natural number key")


class EntityWorker:
    """Keep a process-local cache for this worker's immutable materializations."""

    def __init__(
        self, root: Path, probe: Probe, *, argument_type: type[Any] | None = None
    ) -> None:
        """Start with a private cache, including inside a shared process."""
        self._root = root
        self._probe = probe
        self._argument_type = argument_type
        self._pid = os.getpid()
        self._owner = object()
        self._cache: dict[EntitySource, _Index] = {}

    def _index(self, source: EntitySource, file: _FileObject) -> _Index:
        """Reuse a verified snapshot only in its owning process and worker."""
        if os.getpid() != self._pid:
            self._cache.clear()
            self._pid, self._owner = os.getpid(), object()
        cached = self._cache.get(source)
        if cached is not None:
            if cached.owner is not self._owner or cached.source != source:
                raise ResolutionError("stale entity index")
            if cached.file is file:
                return cached
            del self._cache[source]
        raw = file.read_bytes()
        if (
            source._identity() != file.identity
            or _FileIdentity._from_bytes(raw) != source._identity()
        ):
            raise ResolutionError("file identity mismatch")
        index, reusable = _admit(
            self._root, self._owner, source, file, raw, self._argument_type
        )
        if reusable:
            self._cache[source] = index
        return index

    def resolve(
        self,
        source: EntitySource,
        file: _FileObject,
        expected: EntitySource,
        request: Request,
        *,
        full: bool = False,
    ) -> tuple[MetricInput, ...]:
        """Return metric inputs in request order after all of them pass verification."""
        return self.prepare(source, file, expected, request, full=full)[0]

    def prepare(
        self,
        source: EntitySource,
        file: _FileObject,
        expected: EntitySource,
        request: Request | None,
        *,
        full: bool = False,
    ) -> tuple[tuple[MetricInput, ...], tuple[Any, ...]]:
        """Capture the final arguments before observing and certifying their slots."""
        try:
            if source != expected:
                raise ResolutionError("foreign source")
            index = self._index(source, file)
            if full and request is None:
                request = tuple(
                    (f"row{i}", k) for i, k in enumerate(index.reference.keys)
                )
            if not request:
                raise ResolutionError("empty request")
            inputs: list[MetricInput] = []
            for role, key in request:
                if type(role) is not str or not role:
                    raise ResolutionError("empty or invalid role")
                _validate_key(key)
                row = index.positions.get(key)
                if row is None:
                    self._probe.check(
                        index.reference.absent(index.source),
                        envelope(expected.scope(), [(role, key)]),
                        envelope(index.source.scope(), [(role, key, 0, None)]),
                        "absent",
                    )
                    raise ResolutionError("missing required key")
                inputs.append(index.read_metric_input(role, row))
            result = tuple(inputs)
            args = tuple(s.value for s in result)
            if any(metric_input.source != index.source for metric_input in result):
                raise ResolutionError("foreign observation")
            self._probe.packed(
                index.reference.packed(index.source),
                expected.header()
                + u32(len(request))
                + b"".join(label(role) + u32(key) for role, key in request),
                _observations(result),
                full=full,
            )
            return result, args
        except ResolutionError:
            raise
        except (
            AttributeError,
            ImportError,
            LookupError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
            BadZipFile,
            EOFError,
        ) as exc:
            raise ResolutionError("invalid artifact or observation") from exc

    def certify(
        self, source: EntitySource, file: _FileObject, expected: EntitySource
    ) -> Mapping[int, MetricInput]:
        """Check all rows once and expose the same slots to ordered metric calls."""
        slots, args = self.prepare(source, file, expected, None, full=True)
        if len(slots) != len(args) or any(
            slot.row != i or slot.role != f"row{i}" or slot.value is not args[i]
            for i, slot in enumerate(slots)
        ):
            raise ResolutionError("changed certified argument or order")
        return MappingProxyType({slot.key: slot for slot in slots})

    def collect(
        self,
        source: EntitySource,
        file: _FileObject,
        expected: EntitySource,
        request: Request,
    ) -> Callable[[int], Any | None]:
        """Build Lean's first-hit collected lookup only after full coverage."""
        checked = self.resolve(source, file, expected, request, full=True)
        first: dict[int, Any] = {}
        for metric_input in checked:
            first.setdefault(metric_input.key, metric_input.value)

        def lookup(key: int) -> Any | None:
            """Return the first certified value for a supported key."""
            _validate_key(key)
            return first.get(key)

        return lookup
