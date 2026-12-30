"""Test record access through the public workspace store."""

from copy import copy, deepcopy
from fractions import Fraction
from pathlib import Path

import pytest

from viper import _metric_records, _result
from viper import ontology as o
from viper.storage import ArtifactStore


def test_store_record_access(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Single operations use the owning workspace and check the selected type."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    child = tmp_path / "notebooks"
    child.mkdir()
    monkeypatch.chdir(child)
    data = o.Data(format="text", content=b"sample")
    ref = ArtifactStore().publish(data)
    assert ref == o.reference(data)
    store = ArtifactStore(tmp_path)
    assert store.read_record(ref, o.Data) == data
    with pytest.raises(o.PublicationError, match="unexpected selected type"):
        store.read_record(ref, o.Definition)


def test_store_record_rollback(tmp_path: Path) -> None:
    """Only the records in a rejected group roll back."""
    store = ArtifactStore(tmp_path)
    definition = o.Definition(
        purpose="metric", implementation="a" * 64, inputs=("x",), outputs=("loss",)
    )
    metric = store.publish(definition)
    data = o.Data(format="text", content=b"sample")
    with pytest.raises(o.PublicationError, match="argument order"):
        with store.transaction(write=True) as records:
            selected = records.publish(data)
            records.publish(
                o.Application(definition=metric, arguments=(("wrong", selected),))
            )
    assert store.read_record(metric, o.Definition) == definition
    with pytest.raises(o.PublicationError, match="unknown or changed owner"):
        store.read_record(o.reference(data), o.Data)


def test_store_result_ownership(tmp_path: Path) -> None:
    """The convenience methods preserve issuance, completion and producer checks."""
    store = ArtifactStore(tmp_path)
    with store.transaction(write=True) as records:
        source = records.publish(o.Data(format="text", content=b"sample"))
        producer = records.begin_call("metric", "a" * 64, (("x", source),), ("loss",))
        result = o.Result(producer=producer, fields=(("loss", 0),))
        ref = records.complete(result)
    assert store.read_record(ref, o.Result, producer=producer) == result
    with pytest.raises(o.PublicationError, match="substituted producer"):
        store.read_record(ref, o.Result, producer=source)
    with pytest.raises(o.PublicationError, match="owning publication"):
        store.publish(result)  # type: ignore[arg-type]
    with store.transaction() as records:
        assert records.read(ref, o.Result) == result


def test_distinct_result_domains() -> None:
    """A verdict and a list of references keep their own validation routes."""
    source = o.ArtifactRef(digest="a" * 64)
    call = source.select(0)
    rows = (
        o.Result(producer=call, fields=(("loss", 0),)),
        o.VerificationResult(
            producer=call, fields=o.Verdict(decision="passed", reason="replayed")
        ),
        o.ReferenceResult(producer=call, fields=(("model", source),)),
    )
    for i, row in enumerate(rows):
        recovered = o._decode(o._encode(row))
        assert type(recovered) is type(row)
        assert recovered == row
        assert isinstance(recovered, o.Result) == (i == 0)


def test_structured_result_identity() -> None:
    """Only an authenticated selection retains the exact field citation."""
    value = _result.Clustering(
        (0, 1), ((Fraction(0),), (Fraction(1),)), Fraction(0), 1, True
    )
    assert _result.decode(_result.encode(value)) == value
    raw = _result.direct(value)
    with pytest.raises(o.PublicationError, match="issued producer"):
        o.reference(raw)
    assert not hasattr(raw.assignments, "ref")
    producer = o.ArtifactRef(digest="a" * 64).select(0)
    row = o.Result(producer=producer, fields=_result.words(value))
    ref = o.reference(row)
    exact = (("inertia", value.inertia),)
    issued = _metric_records._bind(row, ref, exact=exact)
    result = _result.attach(issued, value)
    assert result.payload == value
    with pytest.raises(ValueError, match="certified stage"):
        result.field("inertia")
    assert result.model_copy(update={"_metric_id": "kmeans"}).status == "unverified"
    issued = _metric_records._bind(
        row,
        ref,
        exact=exact,
        stage=("run", 1, "stage", "kmeans", 0, None, None, "time", True),
    )
    result = _result.attach(issued, value)
    assert result.model_copy(update={"_step": 1}).status == "unverified"
    with pytest.raises(ValueError, match="one exact scalar"):
        _result.scalar_ref(result)
    for name in ("inertia", "iterations", "converged"):
        assert result.field(name) == ref.select(name)
    for field in ("assignments", "centers"):
        selected = getattr(result, field)
        assert selected.ref == result.field(field) == ref.select(field)
        assert selected is getattr(result, field)
        for copied in (
            tuple(selected),
            selected[:],
            copy(selected),
            deepcopy(selected),
        ):
            assert copied == selected and not hasattr(copied, "ref")
    alternate = _result.Clustering(
        (1, 0), value.centers, value.inertia, value.iterations, value.converged
    )
    spoof = result.model_copy(update={"_science": (ref, alternate)})
    assert spoof.status == "unverified"
    with pytest.raises(ValueError, match="certified stage"):
        spoof.field("assignments")
    with pytest.raises(ValueError, match="unchanged"):
        _ = spoof.assignments
    with pytest.raises(ValueError, match="unchanged"):
        _ = result.model_copy(update={"fields": ()}).assignments


def test_bounded_result_has_no_exact_scalar() -> None:
    """An approximate score can expose its interval without asserting equality."""
    value = _result.Bounded(Fraction(1, 3), Fraction(1, 3), 0x3FD5555555555555)
    score = _result.direct(_result.decode(_result.encode(value)))
    assert score.bounds == (Fraction(1, 3), Fraction(1, 3))
    assert score.value == 1 / 3
    with pytest.raises(ValueError, match="bounded"):
        score.exact("value")
    with pytest.raises(ValueError, match="certified stage"):
        score.field("value")
    row = o.Result(
        producer=o.ArtifactRef(digest="a" * 64).select(0), fields=_result.words(value)
    )
    ref = o.reference(row)
    issued = _metric_records._bind(
        row,
        ref,
        exact=(("value", Fraction.from_float(score.value)),),
        stage=("run", 1, "stage", "score", 0, None, None, "time", False),
    )
    bounded = _result.attach(issued, value)
    for name in ("value", "lower", "upper"):
        assert bounded.field(name) == ref.select(name)
    with pytest.raises(ValueError, match="one exact scalar"):
        _result.scalar_ref(bounded)


def test_exact_field_selection_preserves_occurrences() -> None:
    """Equal quantities receive the selector of their own issued result."""
    q = Fraction(1, 3)
    bits = _result.words(q)[0][1]
    refs = []
    for digest in ("a", "b"):
        row = o.Result(
            producer=o.ArtifactRef(digest=digest * 64).select(0),
            fields=(("value", bits),),
        )
        ref = o.reference(row)
        issued = _metric_records._bind(
            row,
            ref,
            exact=(("value", q),),
            stage=("run", 1, "stage", "rate", 0, None, None, "time", False),
        )
        assert (
            _result.scalar_ref(issued) == issued.field("value") == ref.select("value")
        )
        refs.append(issued.field("value"))
    assert refs[0] != refs[1]

    fields = ("retention", "exclusion")
    row = o.Result(
        producer=o.ArtifactRef(digest="c" * 64).select(0),
        fields=tuple((name, bits) for name in fields),
    )
    ref = o.reference(row)
    rates = _metric_records._bind(
        row,
        ref,
        exact=tuple((name, q) for name in fields),
        stage=("run", 1, "stage", "rates", 0, None, None, "time", True),
    )
    assert rates.field("retention") != rates.field("exclusion")
    with pytest.raises(KeyError):
        rates.field("value")
    with pytest.raises(ValueError, match="one exact scalar"):
        _result.scalar_ref(rates)


def test_changed_scalar_evidence_loses_issuance() -> None:
    """Only the original exact value and recording can supply a field citation."""
    q = Fraction(1, 3)
    row = o.Result(
        producer=o.ArtifactRef(digest="a" * 64).select(0), fields=_result.words(q)
    )
    ref = o.reference(row)
    issued = _metric_records._bind(
        row,
        ref,
        exact=(("value", q),),
        stage=("run", 1, "stage", "rate", 0, 1, 2, "time", False),
    )
    assert issued.model_copy().field("value") == ref.select("value")
    for update in (
        {"_exact": (("value", Fraction(66)),)},
        {"_exact": (("value", Fraction.from_float(float(q))),)},
        {"_metric_id": "other"},
        {"_epoch": True},
        {"_step": 2.0},
        {"_status": "native"},
    ):
        edited = issued.model_copy(update=update)
        assert edited.status == "unverified"
        assert edited.metric_id is edited.epoch is edited.step is None
        with pytest.raises(ValueError, match="verified numerical evidence"):
            edited.exact("value")
        with pytest.raises(ValueError, match="certified stage"):
            edited.field("value")
        with pytest.raises(ValueError, match="certified stage"):
            _result.scalar_ref(edited)
