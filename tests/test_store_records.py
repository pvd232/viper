"""Test record access through the public workspace store."""

from pathlib import Path

import pytest

from viper import ontology as o
from viper.storage import ArtifactStore


def test_store_record_access(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Single operations use the owning workspace and check the selected type."""
    (tmp_path / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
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
        result = o.MetricResult(producer=producer, fields=(("loss", 0),))
        ref = records.complete(result)
    assert store.read_record(ref, o.MetricResult, producer=producer) == result
    with pytest.raises(o.PublicationError, match="substituted producer"):
        store.read_record(ref, o.MetricResult, producer=source)
    with pytest.raises(o.PublicationError, match="owning publication"):
        store.publish(result)  # type: ignore[arg-type]
    with store.transaction() as records:
        assert records.read(ref, o.MetricResult) == result
