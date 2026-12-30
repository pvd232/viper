"""Test bindings at issuance, start, publication and authenticated reload."""

import csv
import importlib
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from viper import ontology as o
from viper._portable_planning import Decision
from viper._projections import PRODUCTS, PROJECTIONS, WIRE_SHAPES
from viper._storage_registry import StorageRegistry
from viper.api import REQUEST_REGISTRY


def _issue(
    c: StorageRegistry, *, scope: str = "call", stamp: str = "c"
) -> o.ArtifactRef:
    with o.Records.transaction(c, write=True) as r:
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


def _start(c: StorageRegistry, assignment: o.ArtifactRef) -> o.ArtifactRef:
    with o.Records.transaction(c, write=True) as r:
        return r.start(o.Execution(assignment=assignment, starts=("measure", "check")))


def _row(e: o.ArtifactRef, i: int, bit: int = 1) -> o.Result:
    return o.Result(producer=e.select(i), fields=(("x", bit), ("y", 2)))


def test_issued_positions(tmp_path: Path) -> None:
    """Crash recovery, repeated applications, independent checks and conflicts."""
    c = StorageRegistry(tmp_path)
    a = _issue(c)
    assert _issue(c) == a
    with pytest.raises(o.PublicationError):
        _issue(c, stamp="a")
    e = _start(c, a)
    assert _start(c, a) == e
    with o.Records.transaction(c, write=True) as records:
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
                records.complete(o.Result(producer=e.select(1), fields=fields))
        with pytest.raises(o.PublicationError):
            records.complete(
                o.VerificationResult(
                    producer=e.select(0),
                    fields=o.Verdict(decision="failed", reason="wrong producer"),
                )
            )
    with o.Records.transaction(StorageRegistry(tmp_path)) as r:
        assert r.lookup("result", a.digest, 1) == y
        assert r.resolve(x.select("x")) == r.resolve(y.select("x")) == 1
        with pytest.raises(o.PublicationError):
            r.read(y, o.Result, producer=e.select(0))
        with pytest.raises(o.PublicationError):
            r.resolve(x.select(0))
        with pytest.raises(o.PublicationError):
            r.resolve(x.select("other"))
        with pytest.raises(ValidationError):
            x.select(True)


def test_history(tmp_path: Path) -> None:
    """Repeated observations occupy distinct positions in one sealed owner."""
    c = StorageRegistry(tmp_path)
    a = _issue(c)
    e = _start(c, a)
    with o.Records.transaction(c, write=True) as r:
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
    c = StorageRegistry(tmp_path)
    e = _start(c, _issue(c))
    with o.Records.transaction(c, write=True) as r:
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
        spec = r.publish(app)
        assert r.read(spec, o.Application) == app
        assert r.resolve(spec.select("source")) == x
        assert r.publish(app) == spec
        with pytest.raises(o.PublicationError, match="execution position"):
            r.complete(
                o.ReferenceResult(producer=spec, fields=(("model", x), ("score", x)))
            )
        with pytest.raises(o.PublicationError, match="unknown or changed"):
            r.publish(
                o.Application(
                    definition=d,
                    arguments=(("source", o.ArtifactRef(digest="f" * 64)),),
                )
            )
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
    c = StorageRegistry(tmp_path)
    v = o.Data(format="bytes", content=b"\xff")
    with o.Records.transaction(c, write=True) as r:
        ref = r.publish(v)
    with pytest.raises(o.PublicationError), o.Records.transaction(c, write=True) as r:
        r.publish(o.Data(format="bytes", content=b"new"))
    with o.Records.transaction(c) as r:
        assert r.read(ref, o.Data) == v
    with pytest.raises(o.PublicationError):
        o._decode(o._encode(v) + b" ")


def test_mapping() -> None:
    """Retain duplicate values, generic result fields and the original names."""
    ref = o.ArtifactRef(digest="a" * 64)
    result = _row(ref, 0)
    projected = o.project(result)
    assert [key for _, key, _ in projected[2]] == ["producer", "fields"]
    assert o.recover(o.Result, projected) == result
    with pytest.raises(o.PublicationError):
        o.recover(o.Result, (projected[0], projected[1], projected[2][::-1]))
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
    c = StorageRegistry(tmp_path)
    a = _issue(c)
    e = _start(c, a)
    with o.Records.transaction(c, write=True) as r:
        early = r.complete(_row(e, 0))
    with o.Records.transaction(c, write=True) as r:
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
    with o.Records.transaction(StorageRegistry(tmp_path)) as r:
        assert r.read(sealed, o.History) == history
        assert r.lookup("result", a.digest, 0) == early
        assert r.lookup("result", a.digest, 1) == sealed.select(1)
        assert r.resolve(sealed.select(0)) == early
        assert r.read(early, o.Result, producer=e.select(0)) == _row(e, 0)
        assert r.read(sealed.select(1), o.Result, producer=e.select(1)) == late
        assert r.resolve(early.select("x")) == r.resolve(sealed.select(1).select("x"))


def test_the_lean_product_inventory_has_no_nominal_index() -> None:
    """Every audited passive adapter admits an anonymous in-memory projection."""
    source = Path(__file__).parents[1] / "docs/reference/reopened-audit.csv"
    with source.open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    assert sum(len(r["passive sources"].split()) for r in rows) == 259
    assert {
        "viper." + r["module"][:-3].replace("/", ".") + "." + r["current"]
        for r in rows
        if r["passive sources"]
    } == PRODUCTS
    for name in ("Finding", "Cell"):
        assert [
            (r["module"], r["current"])
            for r in rows
            if name in r["passive sources"].split()
        ] == [("_ontology.py", "ArtifactRef")]
        assert not hasattr(importlib.import_module("viper._portable_results"), name)
    with (source.parent / "ontology-reduction.csv").open(
        newline="", encoding="utf-8"
    ) as file:
        retired = {
            row[1]: row[3:5]
            for row in csv.reader(file)
            if row[0] == "_portable_results.py"
        }
    for name, target in (("DiagnosticResult", "_Result"), ("Report", "Application")):
        assert retired[name] == ["_ontology.py", target]
        for module in ("viper.compiler", "viper._portable_results"):
            assert not hasattr(importlib.import_module(module), name)
    for name in ("Diagnostic", "SummaryPlan", "Observation", "Statistics"):
        for module in ("viper.compiler", "viper._portable_summary"):
            assert not hasattr(importlib.import_module(module), name)
    for key in sorted(PRODUCTS):
        module, _, name = key.rpartition(".")
        adapter = getattr(importlib.import_module(module), name)
        role, _ = o._layout(adapter)
        assert not isinstance(o._shape(adapter, role), type), key
    assert {name for name in WIRE_SHAPES} == {
        r["current"] for r in rows if r["decision"] == "wire distinction witnessed"
    }


def test_expression_sources_have_one_authority() -> None:
    """Retired binding and source classes must disappear from code and projections."""
    for name, retired in (
        (
            "_portable_scalar_inputs",
            (
                "SourceBinding",
                "IndexedBinding",
                "VectorReduction",
                "GeometryBinding",
                "ReducedBinding",
            ),
        ),
        ("_portable_sharing", ("KeyedSource",)),
    ):
        module = importlib.import_module("viper." + name)
        for old in retired:
            assert not hasattr(module, old)
            assert f"viper.{name}.{old}" not in PRODUCTS


def test_computation_projections() -> None:
    """A removed class cannot return through a producer or the generated catalog."""
    for module, retired in (
        ("_portable_plan", ("Argument",)),
        ("_portable_planning", ("Candidate", "Factor", "Guard")),
        ("_portable_scheduling", ("Slot",)),
    ):
        implementation = importlib.import_module("viper." + module)
        for old in retired:
            assert not hasattr(implementation, old)
            assert f"viper.{module}.{old}" not in PRODUCTS


def test_projection_keeps_the_interpretation() -> None:
    """An empty output tuple still has a precise type."""
    ref = o.ArtifactRef(digest="b" * 64)
    numbers = o.Result(producer=ref, fields=())
    links = o.ReferenceResult(producer=ref, fields=())
    assert o.project(numbers)[1:] == o.project(links)[1:]
    with pytest.raises(o.PublicationError):
        o.recover(o.ReferenceResult, o.project(numbers))


def test_operation_owns_the_path_interpretation() -> None:
    """The transport can forget which operation requested the path."""
    payload = {"path": "plan.yaml", "timeout_seconds": 1.25}
    expected = REQUEST_REGISTRY["run"].validate_python(payload)
    for op in ("run", "retry", "execute_stage", "execute_benchmark"):
        assert (
            REQUEST_REGISTRY[op].json_schema() == REQUEST_REGISTRY["run"].json_schema()
        )
        request = REQUEST_REGISTRY[op].validate_python(payload)
        assert request == expected and request["path"] == Path("plan.yaml")
        with pytest.raises(ValidationError):
            REQUEST_REGISTRY[op].validate_python({**payload, "timeout_seconds": 0})


def test_planner_tie_preserves_the_reported_position() -> None:
    """The same value twice still has two possible execution positions."""
    tie = Decision.choose((7, 7), (3, 3))
    alternate = replace(tie, winner=1)
    assert tie.winner == 0 and tie.selected == alternate.selected == 7
    assert o.project(tie) != o.project(alternate)
    assert o.recover(Decision, o.project(tie)) == tie
    with pytest.raises(ValueError):
        Decision.choose((7, 7), (3,))


@pytest.mark.parametrize(
    "purpose", ("metric", "verification", "stage", "diagnostic", "report")
)
@pytest.mark.parametrize("payload", ("metric", "verification", "references"))
def test_publication_matrix(tmp_path: Path, purpose: str, payload: str) -> None:
    """Exercise every cell of the admission matrix against the real store."""
    registry = StorageRegistry(tmp_path)
    with o.Records.transaction(registry, write=True) as records:
        datum = records.publish(o.Data(format="bytes", content=b"fixed"))
        inputs = ("subject", "scope", "evidence") if purpose == "verification" else ()
        definition = o.Definition.model_validate(
            {
                "purpose": purpose,
                "implementation": "a" * 64,
                "inputs": inputs,
                "outputs": ("verdict",),
            }
        )
        application = o.Application(
            definition=records.publish(definition),
            arguments=tuple((key, datum) for key in inputs),
        )
        grant = records.issue(o.Assignment(scope="test", calls=(application,)))
        producer = records.start(
            o.Execution(assignment=grant, starts=("first", "second"))
        ).select(0)
        proposals: dict[str, Any] = {
            "metric": o.Result(producer=producer, fields=(("verdict", 0),)),
            "verification": o.VerificationResult(
                producer=producer, fields=o.Verdict(decision="passed", reason="test")
            ),
            "references": o.ReferenceResult(
                producer=producer, fields=(("verdict", datum),)
            ),
        }
        proposed = proposals[payload]
        accepted = purpose if purpose in ("metric", "verification") else "references"
        if accepted == payload:
            assert records.resolve(records.complete(proposed)) == proposed
        else:
            with pytest.raises(o.PublicationError):
                records.complete(proposed)
            assert records.lookup("result", grant.digest, 0) is None


def test_all_passive_sources_have_consumer_evidence() -> None:
    """Guard the frozen population and the linkage of the last cohort."""
    directory = Path(__file__).parents[1] / "docs/reference"
    with (directory / "reopened-audit.csv").open(newline="", encoding="utf-8") as file:
        rows = [r for r in csv.DictReader(file) if r["passive sources"]]
    assert sum(len(r["passive sources"].split()) for r in rows) == 259
    assert {r["decision"] for r in rows} <= {
        "independent observation",
        "wire distinction witnessed",
        "projection witnessed",
    }
    with (directory / "counterexamples.csv").open(newline="", encoding="utf-8") as file:
        cases = [r for r in csv.DictReader(file) if r["scope"] == "lifecycle"]
    names = {r["name"] for r in cases}
    assert len(names) == len(cases)
    assert all(r["answer A"] != r["answer B"] for r in cases)
    selected = [
        r
        for r in rows
        if r["module"][:-3].replace("/", ".") + "." + r["current"] in names
    ]
    assert sum(len(r["passive sources"].split()) for r in selected) == 50


def test_transaction_aborts_all_staged_owners(tmp_path: Path) -> None:
    """A rollback preserves earlier commits and discards every staged publication."""
    registry = StorageRegistry(tmp_path)
    prior = o.Data(format="bytes", content=b"old")
    with o.Records.transaction(registry, write=True) as r:
        original = r.publish(prior)
    with (
        pytest.raises(RuntimeError, match="stop"),
        o.Records.transaction(registry, write=True) as r,
    ):
        staged = tuple(
            r.publish(o.Data(format="bytes", content=v)) for v in (b"a", b"b")
        )
        raise RuntimeError("stop")
    with o.Records.transaction(registry) as r:
        assert r.read(original, o.Data) == prior
        for ref in staged:
            with pytest.raises(o.PublicationError):
                r.read(ref, o.Data)


def test_complete_library_has_consumer_evidence() -> None:
    """The full emitted inventory must be closed, including service declarations."""
    directory = Path(__file__).parents[1] / "docs/reference"
    with (directory / "reopened-audit.csv").open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    decisions = {
        r["module"][:-3].replace("/", ".") + "." + r["current"]: r["decision"]
        for r in rows
    }
    assert len(decisions) == len(rows)
    assert {"viper." + k for k in decisions} == set(PROJECTIONS)
    assert set(decisions.values()) == {
        "independent observation",
        "wire distinction witnessed",
        "projection witnessed",
    }
    with (directory / "counterexamples.csv").open(newline="", encoding="utf-8") as file:
        cases = [r for r in csv.DictReader(file) if r["scope"] == "behavior"]
    # Original, compiler, saved views, specs, registered computations, storage.
    existing = 242 + 56 + 2 + 10 + 8 + 7
    selections = {
        "_verification.attempt._StageSnapshot",
        "_verification.metrics._BenchmarkMeasurement",
        "authoring._Resolved",
        "authoring.Draft",
        "authoring.Factor",
        "authoring._ParamSchema",
        "authoring.Param",
        "_gcp_hf_migration.Rate",
        "_gcp_hf_migration.Generation",
        "_gcp_hf_migration.Scope",
        "_gcp_hf_migration.Graph",
        "_gcp_hf_migration.Plan",
        "_gcp_hf_migration.ParityRun",
        "_gcp_hf_migration.Rollout",
        "_gcp_hf_migration._LocalReader",
        "authoring.FactorConfig",
        "_benchmark_store.PromotionDurabilityError",
        "_benchmark_store.Settings",
        "_benchmark_store.Store",
        "benchmarks.Member",
        "benchmarks.Result",
        "benchmarks.Promotion",
        "benchmarks._Audit",
        "_cli_render.CliFormatter",
        "catalog.CatalogResult",
        "catalog.CatalogScanResult",
        "publication.MetricCitation",
        "publication.ResultCitation",
        "runs.ExternalRun",
    }
    names = {r["name"] for r in cases}
    assert selections <= names
    assert len(cases) == len(names) == existing + len(selections)
    assert {
        "_metric_signature.SpecificationBinding",
        "_metric_call.SpecificationObservation",
        "publication._Claim",
        "_methods.Computation",
        "_result.Clustering",
        "_result.Bounded",
        "_result.Selected",
        "_metric_numpy._RegisteredCall",
        "_metric_numpy._RegisteredReply",
        "_registered.RegisteredPlan",
    } <= {r["name"] for r in cases}
    for owner in ("metrics.MetricDefinition", "_metric_signature.ArraySignature"):
        assert ("definition", "specification") in PROJECTIONS["viper." + owner][1]
    assert ("source", "dependencies") in PROJECTIONS[
        "viper._metric_call.SpecificationObservation"
    ][1]
    assert {("selector", "field"), ("arguments", "argument")} <= set(
        PROJECTIONS["viper.inspection.LineageEdge"][1]
    )
    assert {
        "artifact_values.Artifact",
        "execution.results._RunOutputs",
        "benchmark._SavedInput",
    } <= decisions.keys()
    for case in cases:
        assert decisions[case["name"]] == "independent observation"
        assert case["answer A"] != case["answer B"]
    assert "ontology.Catalog" not in decisions
    assert "catalog.KnowledgeCatalog" not in decisions
