"""Exercise ER-01 and ER-03 against the compiled checker and real NPZ bytes."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass, replace
from io import BytesIO
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import pytest
from numpy.typing import NDArray

from viper import _entity_resolution as er
from viper import _subprocess as subprocess
from viper._entity_probe import Probe, ResolutionError
from viper._file_identity import identify_path
from viper.artifact_values import Readable, _FileObject
from viper.authoring import _freeze_output
from viper.outputs import EntitySpec, OutputSpec, output
from viper.references import SnapshotFileRef, _FileIdentity
from viper.roles import DataRole

ROOT = Path(__file__).resolve().parents[1]
KEYS = (21, 13, 15)
GENES = ("β", "A", "𐀀")
WORDS = np.array(
    [[0x80000000, 0, 0], [0x3F800001, 1, 0x80000000], [0x3F800001, 1, 0x80000000]],
    dtype="<u4",
)
PAIR = (("left", 13), ("right", 15))
ALL = (*PAIR, ("third", 21))


@dataclass(frozen=True)
class _Value:
    """Expose the two observables from a selected row."""

    gene_ids: tuple[str, ...]
    weights: NDArray[np.float32]


@dataclass(frozen=True)
class _Bank:
    """Stand in for a consumer-owned typed bank."""

    genes: tuple[str, ...]
    keys: NDArray[np.int32]
    rows: NDArray[np.float32]


def _load(file: Readable) -> _Bank:
    """Return data with independent immutable owners."""
    with file.open() as stream, np.load(stream) as data:
        rows = data["rows"]
        return _Bank(
            tuple(data["genes"].tolist()),
            np.frombuffer(data["keys"].tobytes(), dtype="<i4"),
            np.frombuffer(rows.tobytes(), dtype="<f4").reshape(rows.shape),
        )


def _mutable(file: Readable) -> _Bank:
    """Return a read-only view onto mutable storage."""
    bank = _load(file)
    rows = bank.rows.copy().view()
    rows.flags.writeable = False
    return replace(bank, rows=rows)


def _fit(
    keys: tuple[int, ...] = KEYS,
    words: NDArray[np.uint32] = WORDS,
    genes: tuple[str, ...] = GENES,
) -> _FileObject:
    """Write an in-memory archive with an independently identified payload."""
    stream = BytesIO()
    np.savez(
        stream,
        genes=np.array(genes),
        keys=np.array(keys, dtype="<i4"),
        rows=words.view("<f4"),
    )
    raw = stream.getvalue()
    return _FileObject(_FileIdentity._from_bytes(raw), lambda: BytesIO(raw))


def _source(file: _FileObject, *, mutable: bool = False) -> er.EntitySource:
    """Freeze the test loader and columns for one producing occurrence."""
    entity = EntitySpec(
        profile="control-fit/v1",
        bank_type="_Bank",
        value_type="_Value",
        key_field="keys",
        shared_field="genes",
        row_field="rows",
    )
    draft = output(
        relative_path="data.npz",
        data_role=DataRole.TRAIN,
        loader=_mutable if mutable else _load,
        entity=entity,
    )
    spec = _freeze_output(ROOT, "runs/example", "fit", "centers", draft)
    pinned = OutputSpec.model_validate_json(spec.model_dump_json())
    assert pinned.entity == entity and pinned.loader == spec.loader
    return er.EntitySource(
        run="01J00000000000000000000000",
        attempt=1,
        stage="fit",
        output="centers",
        artifact_sha256=file.identity.sha256,
        artifact_bytes=file.identity.bytes,
        declaration=pinned,
    )


@pytest.fixture(scope="session")
def probe() -> Probe:
    """Build the checked-in Lean sources once and use the actual executable."""
    project = ROOT / "lean"
    subprocess.run(["lake", "build", "probe"], cwd=project, check=True)
    path = project / ".lake" / "build" / "bin" / "probe"
    return Probe(path, identify_path(path)[0])


@pytest.fixture
def worker(probe: Probe) -> er.EntityWorker:
    """Create an independent worker for every test."""
    return er.EntityWorker(ROOT, probe)


def test_resolve_unique_row(worker: er.EntityWorker) -> None:
    """Check both implications of IndexOK, including distinct equal payloads."""
    file = _fit()
    source = _source(file)
    inputs = worker.resolve(source, file, source, ALL)
    assert [s.role for s in inputs] == ["left", "right", "third"]
    assert [s.row for s in inputs] == [1, 2, 0]
    index = worker._cache[source]
    assert len(index.positions) == len(KEYS)
    for key in (*KEYS, 0, 1, 2, 99):
        for row, stored in enumerate(KEYS):
            assert (index.positions.get(key) == row) == (stored == key)
    for (_, key), metric_input in zip(ALL, inputs, strict=True):
        assert metric_input.source == source and metric_input.key == key
        assert metric_input.value.gene_ids == GENES
        assert metric_input.value.weights.dtype == np.dtype("<f4")
        np.testing.assert_array_equal(
            metric_input.value.weights.view("<u4"), WORDS[KEYS.index(key)]
        )


@pytest.mark.parametrize(
    "fault",
    [
        "witness",
        "same_payload",
        "axis",
        "zeros",
        "bit",
        "signed_zero",
        "key",
        "role",
        "foreign",
        "false_absence",
        "negative_witness",
        "oversized_witness",
        "mixed_axis",
        "wrong_row",
    ],
)
def test_reject_false_selection(worker: er.EntityWorker, fault: str) -> None:
    """Inject faulty witnesses and projections after independent source admission."""
    file = _fit()
    source = _source(file)
    read_metric_input = er._Index.read_metric_input

    def corrupt(index: er._Index, role: str, row: int) -> er.MetricInput:
        """Alter only the proposal and leave the source intact."""
        metric_input = read_metric_input(index, role, row)
        if fault == "witness":
            return replace(metric_input, row=0)
        if fault == "same_payload":
            return replace(metric_input, row=2)
        if fault == "negative_witness":
            return replace(metric_input, row=-1)
        if fault == "oversized_witness":
            return replace(metric_input, row=row + 2**32)
        if fault == "mixed_axis" and row == 1:
            return metric_input
        if fault == "foreign":
            return replace(
                metric_input, source=source.model_copy(update={"attempt": 2})
            )
        if fault == "key":
            return replace(metric_input, key=15)
        if fault == "role":
            return replace(metric_input, role="other")
        if fault == "wrong_row":
            return replace(metric_input, value=read_metric_input(index, role, 0).value)
        if fault in ("axis", "mixed_axis"):
            return replace(
                metric_input, value=replace(metric_input.value, gene_ids=GENES[::-1])
            )
        bits = metric_input.value.weights.view("<u4").copy()
        if fault == "zeros":
            bits.fill(0)
        elif fault == "signed_zero":
            bits[-1] ^= np.uint32(0x80000000)
        else:
            bits[0] ^= np.uint32(1)
        weights = np.frombuffer(bits.tobytes(), dtype="<f4")
        return replace(metric_input, value=replace(metric_input.value, weights=weights))

    reason = "foreign observation" if fault == "foreign" else "checker rejected"
    with pytest.raises(ResolutionError, match=f"entity resolution: {reason}"):
        if fault == "false_absence":
            with patch.object(er, "_positions", return_value={}):
                worker.resolve(source, file, source, PAIR)
        else:
            with patch.object(er._Index, "read_metric_input", corrupt):
                worker.resolve(source, file, source, PAIR)


@pytest.mark.parametrize("genes", [GENES, ("AAA", "BBB", "CCC"), ("A", "AA", "AAA")])
def test_packed_bank(
    worker: er.EntityWorker, probe: Probe, genes: tuple[str, ...]
) -> None:
    """Compare all three sections to the wire specification and reuse checked slots."""
    file = _fit(genes=genes)
    source = _source(file)
    with (
        patch.object(probe, "packed", wraps=probe.packed) as packed,
        patch.object(er, "_observe", wraps=er._observe) as observed,
        patch.object(probe, "check", side_effect=AssertionError),
    ):
        bank = worker.certify(source, file, source)
        assert isinstance(bank, MappingProxyType)
        assert tuple(bank) == KEYS
        assert observed.call_count == len(KEYS)
        for k in (*KEYS, *reversed(KEYS)):
            assert bank[k] is observed.call_args_list[KEYS.index(k)].args[0]
        with pytest.raises(KeyError):
            _ = bank[99]

    def field(x: int | str) -> bytes:
        """Encode a primitive independently of the optimized serializer."""
        if isinstance(x, int):
            return x.to_bytes(4, "little")
        data = x.encode()
        return field(len(data)) + data

    header = b"".join(map(field, source.scope()))
    axis = field(len(genes)) + b"".join(map(field, genes))
    count = field(len(KEYS))
    table = request = hits = b""
    for i, k in enumerate(KEYS):
        raw = WORDS[i].tobytes()
        slot = field(f"row{i}") + field(k)
        table += field(k) + raw
        request += slot
        hits += slot + field(i) + raw
    packed.assert_called_once_with(
        header + axis + count + table,
        header + count + request,
        header + axis + count + hits,
        full=True,
    )


@pytest.mark.parametrize("fault", ["mutable", "width", "dtype"])
def test_reject_ambiguous_payload(
    worker: er.EntityWorker, probe: Probe, fault: str
) -> None:
    """Stop before serializing mutable or misrepresented coordinates."""
    file = _fit()
    source = _source(file)
    original = er._Index.read_metric_input

    def alter(index: er._Index, role: str, row: int) -> er.MetricInput:
        slot = original(index, role, row)
        w = slot.value.weights
        bad = {"mutable": w.copy(), "width": w[:-1], "dtype": w.view("<u4")}
        return replace(slot, value=replace(slot.value, weights=bad[fault]))

    with (
        patch.object(er._Index, "read_metric_input", alter),
        patch.object(probe, "packed") as packed,
        pytest.raises(ResolutionError, match="mutable argument|invalid weight vector"),
    ):
        worker.certify(source, file, source)
    packed.assert_not_called()


def test_missing_required_key_stops_invocation(worker: er.EntityWorker) -> None:
    """Accept a genuine negative certificate and prevent partial delivery."""
    file = _fit()
    source = _source(file)
    metric = Mock()
    with pytest.raises(ResolutionError, match="entity resolution: missing required"):
        metric(*worker.resolve(source, file, source, (("left", 13), ("right", 99))))
    metric.assert_not_called()


@pytest.mark.parametrize("keys", [(21, 13, 13), (21, 13, 21), (21, 13, -1)])
def test_bad_unused_keys(worker: er.EntityWorker, keys: tuple[int, ...]) -> None:
    """Reject identical and different duplicate rows before creating a lookup."""
    file = _fit(keys)
    source = _source(file)
    with pytest.raises(ValueError, match="entity resolution"):
        worker.resolve(source, file, source, (("only", 21),))


@pytest.mark.parametrize("bad", [True, -1, np.int32(13), 13.0])
def test_typed_keys(worker: er.EntityWorker, bad: int) -> None:
    """Exclude ambiguous Python dictionary aliases."""
    file = _fit()
    source = _source(file)
    with pytest.raises(ResolutionError, match="natural number"):
        worker.resolve(source, file, source, (("key", bad),))


def test_complete_lookup(worker: er.EntityWorker) -> None:
    """A verified pair and a repeated hit together can still omit a source key."""
    file = _fit()
    source = _source(file)
    partial = (*PAIR, ("again", 13))
    assert len(worker.resolve(source, file, source, partial)) == 3
    with pytest.raises(ResolutionError, match="checker rejected"):
        worker.collect(source, file, source, partial)
    lookup = worker.collect(source, file, source, (*ALL, ("again", 13)))
    for i, key in enumerate(KEYS):
        value = lookup(key)
        assert value is not None and value.gene_ids == GENES
        np.testing.assert_array_equal(value.weights.view("<u4"), WORDS[i])
    assert lookup(25) is None and lookup(2**31) is None


def test_reuse_index_within_worker(worker: er.EntityWorker, probe: Probe) -> None:
    """Count validations across calls, materializations, workers and producers."""
    file = _fit()
    source = _source(file)
    other = source.model_copy(update={"attempt": 2})
    with patch.object(er, "_positions", wraps=er._positions) as validate:
        worker.resolve(source, file, source, PAIR)
        worker.resolve(source, file, source, ALL)
        assert validate.call_count == 1
        separate = er.EntityWorker(ROOT, probe)
        separate.resolve(source, file, source, PAIR)
        assert validate.call_count == 2
        assert separate._cache[source] is not worker._cache[source]
        inputs = worker.resolve(other, file, other, PAIR)
        assert validate.call_count == 3
        assert all(s.source == other for s in inputs)
        assert (
            source.artifact_sha256 == other.artifact_sha256
            and source.scope() != other.scope()
        )
        clone = _FileObject(file.identity, file.open)
        worker.resolve(source, clone, source, PAIR)
        assert validate.call_count == 4
        changed = _fit(words=WORDS[::-1])
        changed_source = _source(changed)
        worker.resolve(changed_source, changed, changed_source, PAIR)
        assert validate.call_count == 5
        mutable = _source(file, mutable=True)
        worker.resolve(mutable, file, mutable, PAIR)
        worker.resolve(mutable, file, mutable, PAIR)
        assert mutable not in worker._cache and validate.call_count == 7


@pytest.mark.parametrize("fault", ["worker", "producer", "decoder", "fields"])
def test_reject_stale_index(worker: er.EntityWorker, probe: Probe, fault: str) -> None:
    """A forced mismatched cache entry must fail before selecting even one row."""
    file = _fit()
    source = _source(file)
    worker.resolve(source, file, source, PAIR)
    cached = worker._cache[source]
    if fault == "worker":
        worker = er.EntityWorker(ROOT, probe)
    elif fault == "producer":
        source = source.model_copy(update={"attempt": 2})
    elif fault == "decoder":
        source = _source(file, mutable=True)
    else:
        spec = source.declaration.entity
        assert spec is not None
        changed = spec.model_copy(update={"row_field": "different"})
        declaration = source.declaration.model_copy(update={"entity": changed})
        source = source.model_copy(update={"declaration": declaration})
    worker._cache[source] = cached
    with patch.object(er._Index, "read_metric_input") as read_metric_input:
        with pytest.raises(ValueError, match="stale entity index"):
            worker.resolve(source, file, source, PAIR)
        read_metric_input.assert_not_called()


def test_source_and_interpretation_pins(worker: er.EntityWorker) -> None:
    """Reject foreign ownership, altered bytes and changed decoder dependencies."""
    file = _fit()
    source = _source(file)
    other = source.model_copy(update={"attempt": 2})
    with pytest.raises(ResolutionError, match="foreign source"):
        worker.resolve(source, file, other, PAIR)
    forged = _FileObject(file.identity, lambda: BytesIO(b"changed"))
    with pytest.raises(ResolutionError, match="file identity"):
        worker.resolve(source, forged, source, PAIR)
    spec = source.declaration.entity
    assert spec is not None
    bad = SnapshotFileRef(path="pyproject.toml", bytes=1, sha256="0" * 64)
    revised = spec.model_copy(update={"dependencies": (bad,)})
    decl = source.declaration.model_copy(update={"entity": revised})
    changed = source.model_copy(update={"declaration": decl})
    assert changed.scope() != source.scope()
    with pytest.raises(ResolutionError, match="entity resolution"):
        worker.resolve(changed, file, changed, PAIR)


def test_full_size_checked_snapshot(worker: er.EntityWorker) -> None:
    """Check every word of 19 synthetic rows and reject one omitted key."""
    keys = (4, 7, 0, 2, 9, 6, 12, 13, 15, 18, 20, 1, 11, 21, 14, 25, 16, 17, 19)
    genes = tuple(f"feature-{j}" for j in range(2000))
    rows = np.arange(38000, dtype="<f4").reshape(19, 2000)
    stream = BytesIO()
    np.savez(stream, genes=np.array(genes), keys=np.array(keys, dtype="<i4"), rows=rows)
    raw = stream.getvalue()
    file = _FileObject(_FileIdentity._from_bytes(raw), lambda: BytesIO(raw))
    source = _source(file)
    selected = worker.resolve(source, file, source, PAIR)
    assert [metric_input.row for metric_input in selected] == [7, 8]
    request = tuple((f"slot{i}", key) for i, key in enumerate(keys))
    with pytest.raises(ResolutionError, match="checker rejected"):
        worker.collect(source, file, source, request[:-1])
    lookup = worker.collect(source, file, source, request)
    for i, key in enumerate(keys):
        value = lookup(key)
        assert value is not None and value.gene_ids == genes
        np.testing.assert_array_equal(value.weights.view("<u4"), rows[i].view("<u4"))


def test_nonfinite_unused_row(worker: er.EntityWorker) -> None:
    """The Lean profile admits every row before accepting the requested pair."""
    words = WORDS.copy()
    words[0, 0] = 0x7F800000
    file = _fit(words=words)
    source = _source(file)
    with pytest.raises(ResolutionError, match="checker rejected"):
        worker.resolve(source, file, source, PAIR)


@pytest.mark.parametrize("mutable", [False, True])
def test_bank_storage_ownership(mutable: bool) -> None:
    """Share bytes only for an immutable bank and always isolate array headers."""
    file = _fit()
    source = _source(file, mutable=mutable)
    bank = _mutable(file) if mutable else _load(file)
    module = SimpleNamespace(
        _load=lambda _: bank, _mutable=lambda _: bank, _Bank=_Bank, _Value=_Value
    )
    with patch.object(er, "load_module", return_value=nullcontext((module, {}))):
        index, reusable = er._admit(ROOT, object(), source, file, file.read_bytes())

    assert reusable == (not mutable)
    assert index.rows is not bank.rows
    assert np.shares_memory(index.rows, bank.rows) == (not mutable)
    assert er._immutable(index.rows)
    if mutable:
        # Mutate through the owner of the read-only view.
        owner = bank.rows.base
        assert isinstance(owner, np.ndarray)
        owner.fill(0)
    bank.rows.setflags(align=False)
    assert index.rows.flags.aligned and not bank.rows.flags.aligned
    np.testing.assert_array_equal(index.rows.view("<u4"), WORDS)
