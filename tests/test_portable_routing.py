"""Test bindings at issuance, start, publication and authenticated reload."""

import importlib
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from viper import api
from viper import ontology as o
from viper._measurement import citations
from viper._projections import PROJECTIONS
from viper._storage_registry import StorageRegistry
from viper.metrics import Measurement
from viper.references import LocalFileRef, RunPlanRef, RunResultRef


def _issue(c: o.Catalog, *, scope: str = "call", stamp: str = "c") -> o.ArtifactRef:
    with c.transaction(write=True) as r:
        definition = r.publish(
            o.Definition(
                implementation=stamp * 64,
                purpose="metric",
                inputs=(),
                outputs=("x", "y"),
            )
        )
        call = o.Application(definition=definition, arguments=())
        return r.issue(o.Assignment(scope=scope, calls=(call, call)))


def _start(c: o.Catalog, assignment: o.ArtifactRef) -> o.ArtifactRef:
    with c.transaction(write=True) as r:
        return r.start(o.Execution(assignment=assignment, starts=("measure", "check")))


def _row(e: o.ArtifactRef, i: int, bit: int = 1) -> o.MetricResult:
    return o.MetricResult(producer=e.select(i), fields=(("x", bit), ("y", 2)))


def test_issued_positions(tmp_path: Path) -> None:
    """Crash recovery, repeated applications, independent checks and conflicts."""
    c = o.Catalog(StorageRegistry(tmp_path))
    a = _issue(c)
    assert _issue(c) == a
    with pytest.raises(o.PublicationError):
        _issue(c, stamp="a")
    e = _start(c, a)
    assert _start(c, a) == e
    with c.transaction(write=True) as records:
        assert records.lookup("assignment", "call") == a
        assert records.lookup("execution", a.digest) == e
        x, y = (records.complete(_row(e, i)) for i in range(2))
        assert x != y
        assert records.complete(_row(e, 0)) == x
        with pytest.raises(o.PublicationError):
            records.complete(_row(e, 0, 3))
        with pytest.raises(o.PublicationError):
            records.resolve(o.reference(_row(e, 0, 3)))
        for fields in [(("x", 0),), (("x", None), ("y", 1)), (("y", 2), ("x", 1))]:
            with pytest.raises(o.PublicationError):
                records.complete(o.MetricResult(producer=e.select(1), fields=fields))
        with pytest.raises(o.PublicationError):
            records.complete(
                o.VerificationResult(
                    producer=e.select(0),
                    fields=o.Verdict(decision="failed", reason="wrong producer"),
                )
            )
    with o.Catalog(StorageRegistry(tmp_path)).transaction() as r:
        assert r.lookup("result", a.digest, 1) == y
        assert r.resolve(x.select("x")) == r.resolve(y.select("x")) == 1
        with pytest.raises(o.PublicationError):
            r.read(y, o.MetricResult, producer=e.select(0))
        with pytest.raises(o.PublicationError):
            r.resolve(x.select(0))
        with pytest.raises(o.PublicationError):
            r.resolve(x.select("other"))
        with pytest.raises(ValidationError):
            x.select(True)


def test_history(tmp_path: Path) -> None:
    """Repeated observations occupy distinct positions in one sealed owner."""
    c = o.Catalog(StorageRegistry(tmp_path))
    a = _issue(c)
    e = _start(c, a)
    with c.transaction(write=True) as r:
        h = o.History(scope=a.digest, observations=(_row(e, 0), _row(e, 1)))
        owner = r.seal(h)
        assert owner.select(0) != owner.select(1)
        assert r.resolve(owner.select(1).select("x")) == 1
        for rows in [
            h.observations[::-1],
            h.observations[:1],
            (_row(e, 0, 7), _row(e, 1)),
        ]:
            with pytest.raises(o.PublicationError):
                r.seal(o.History(scope=a.digest, observations=rows))


def test_shared_result(tmp_path: Path) -> None:
    """Following two different stage outputs reaches a single metric result."""
    c = o.Catalog(StorageRegistry(tmp_path))
    e = _start(c, _issue(c))
    with c.transaction(write=True) as r:
        x = r.complete(_row(e, 0))
        d = r.publish(
            o.Definition(
                implementation="d" * 64,
                purpose="stage",
                inputs=("source",),
                outputs=("model", "score"),
            )
        )
        app = o.Application(definition=d, arguments=(("source", x),))
        a = r.issue(o.Assignment(scope="stage", calls=(app,)))
        stage = r.start(o.Execution(assignment=a, starts=("worker",)))
        ref = r.complete(
            o.ReferenceResult(
                producer=stage.select(0), fields=(("model", x), ("score", x))
            )
        )
        assert ref.select("model") != ref.select("score")
        assert r.resolve(ref.select("model")) == r.resolve(ref.select("score")) == x


def test_collision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Preserve the initial binding even with a deliberately constant digest."""
    monkeypatch.setattr(o, "_digest", lambda _: "0" * 64)
    c = o.Catalog(StorageRegistry(tmp_path))
    v = o.Data(format="bytes", content=b"\xff")
    with c.transaction(write=True) as r:
        ref = r.publish(v)
    with pytest.raises(o.PublicationError), c.transaction(write=True) as r:
        r.publish(o.Data(format="bytes", content=b"new"))
    with c.transaction() as r:
        assert r.read(ref, o.Data) == v
    with pytest.raises(o.PublicationError):
        o._decode(o._encode(v) + b" ")


def test_mapping() -> None:
    """Retain duplicate values, generic result fields and the original names."""
    ref = o.ArtifactRef(digest="a" * 64)
    result = _row(ref, 0)
    projected = o.project(result)
    assert [key for _, key, _ in projected[2]] == ["producer", "fields"]
    assert o.recover(o.MetricResult, projected) == result
    with pytest.raises(o.PublicationError):
        o.recover(o.MetricResult, (projected[0], projected[1], projected[2][::-1]))
    assert o.recover(o.ArtifactRef, o.project(ref)) == ref


def test_inherited_fields() -> None:
    """Match every loaded model's public fields, including inherited order."""
    assert o.ArtifactRef[int] is o.ArtifactRef[int, int]
    modules = {name.rpartition(".")[0] for name in PROJECTIONS}
    for module in sorted(modules):
        for obj in vars(importlib.import_module(module)).copy().values():
            if (
                isinstance(obj, type)
                and obj.__module__ == module
                and issubclass(obj, BaseModel)
            ):
                _, fields = o._layout(obj)
                assert [key for _, key in fields] == list(obj.model_fields)


def test_independent_observation(tmp_path: Path) -> None:
    """Seal a mixed stream without rebinding an earlier publication."""
    c = o.Catalog(StorageRegistry(tmp_path))
    a = _issue(c)
    e = _start(c, a)
    with c.transaction(write=True) as r:
        early = r.complete(_row(e, 0))
    with c.transaction(write=True) as r:
        late = _row(e, 1)
        for bad in (
            (early, early),
            (late, early),
            (early.select("x"), late),
            (o.reference(late), late),
            (_row(e, 0), late),
            (_row(e, 0, 7), late),
        ):
            with pytest.raises(o.PublicationError):
                r.seal(o.History(scope=a.digest, observations=bad))
        history = o.History(scope=a.digest, observations=(early, late))
        sealed = r.seal(history)
        assert sealed == r.seal(history)
    with o.Catalog(StorageRegistry(tmp_path)).transaction() as r:
        assert r.read(sealed, o.History) == history
        assert r.lookup("result", a.digest, 0) == early
        assert r.lookup("result", a.digest, 1) == sealed.select(1)
        assert r.resolve(sealed.select(0)) == early
        assert r.read(early, o.MetricResult, producer=e.select(0)) == _row(e, 0)
        assert r.read(sealed.select(1), o.MetricResult, producer=e.select(1)) == late
        assert r.resolve(early.select("x")) == r.resolve(sealed.select(1).select("x"))


def test_consolidated_operation_tags() -> None:
    """A shared payload shape must preserve the operation the caller requested."""
    checked = api.ValidateStageSuccess(
        operation="validate_stage", path=Path("stage.yaml"), stage_kind="build"
    )
    assert o.recover(type(checked), o.project(checked)) == checked
    with pytest.raises(ValidationError):
        api.ValidateResolvedStageSuccess.model_validate(checked.model_dump())


def test_document_reference_roles() -> None:
    """Reading a plan as a result must fail even with identical bytes and location."""
    location = LocalFileRef(workspace=Path.cwd(), path="plan.yaml", commit="b" * 64)
    plan = RunPlanRef(stored_at=location, sha256="a" * 64, bytes=1)
    assert plan.kind == "run_spec"
    assert o.recover(type(plan), o.project(plan)) == plan
    with pytest.raises(ValidationError):
        RunResultRef.model_validate(plan.model_dump())


def test_history_addresses_survive_duplicate_values() -> None:
    """Identical observations keep distinct positions under one sealed owner."""
    sample = Measurement(
        run_id="01M9T4BSFRVMK5YZMV0935DDT6",
        attempt_id=1,
        stage_id="training",
        metric_id="loss",
        value=-0.0,
        measured_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    one, two = citations((sample, sample), None)
    assert one.digest == two.digest
    assert one.selector == (0,) and two.selector == (1,)
    assert one.select("loss") != two.select("loss")
    assert sample.result(one).fields == (("loss", 1 << 63),)
