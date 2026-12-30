"""Exercise the public workflow through the actual declared-access worker."""

import json
import shutil
from collections import Counter
from itertools import product
from pathlib import Path

import numpy as np
import pytest

from tests.fixtures import build_application, metric_signature, metric_spec
from tests.test_documentation_workflows import run_documented_script
from viper import _metric_numpy, _metric_records, bundles, metrics
from viper import _portable_rational_graph as graph
from viper._binaries import result_pair
from viper._metric_call import _Preview
from viper._metric_signature import SpecificationBinding
from viper.artifact_values import StageArtifactRef
from viper.config import MetricConfig
from viper.evidence import VerificationError, result_bindings


def test_stage_rejects_unused_observation(tmp_path: Path) -> None:
    """Writing the stage output alone cannot satisfy a declared measurement."""
    run_documented_script(
        tmp_path,
        "missing_measurement",
        """
from viper import execution, metrics
from viper.authoring import plan, stage
from viper.config import BuildConfig
from viper.execution.errors import RunError
from viper.outputs import output
from viper.roles import DataRole
from viper.stages import StageContext, build

@metrics.metric
def score(value):
    return value

@build(config=BuildConfig)
def calculate(context: StageContext[BuildConfig]) -> None:
    context.outputs["summary"].write_text("done")

selected = stage(
    calculate, stage_id="measure", file_access="declared",
    outputs={"summary": output(relative_path="summary.txt", data_role=DataRole.TRAIN)},
    computations=(score,),
)
""",
        """
try:
    execution.run(plan(stage=selected, framework="numpy"))
except RunError as exc:
    outcome = exc.result
else:
    raise AssertionError("stage with an unused declaration succeeded")
assert outcome is not None and outcome.status == "failed"
failure = outcome.latest_attempt.failure
assert "at least one measurement for metric 'score'" in failure.message
assert not outcome.latest_attempt.measurement_files
""",
    )


def test_named_stage_and_catalog(tmp_path: Path) -> None:
    """The same occurrence survives recording, stage exit and catalog indexing."""
    run_documented_script(
        tmp_path,
        "named_stage",
        """
from pathlib import Path
import numpy as np
import pytest
from numpy.typing import NDArray
from viper import execution, metrics
from viper.authoring import stage, plan, input
from viper.catalog import Catalog
from viper.metrics import RecordedMetric, stage_recording
from viper.config import BuildConfig
from viper.outputs import output
from viper.roles import DataRole
from viper.stages import build, StageContext
from examples.workflow_functions import load_text

@metrics.metric
def pair_score(x: NDArray[np.float32], y: NDArray[np.float32]):
    a, b = x.mean(axis=0), y.mean(axis=0)
    return {"dot": a @ b, "twice": (a @ b) * 2}

@metrics.metric
def scalar_score(x: NDArray[np.float32], y: NDArray[np.float32]):
    return x.mean(axis=0) @ y.mean(axis=0)

@build(config=BuildConfig)
def calculate(context: StageContext[BuildConfig]) -> None:
    source=context.input_file("matrix")
    assert not hasattr(source, "identity")
    data=source.read_bytes()
    groups=metrics.select_rows((data[:4],data[4:]),columns=("x",),
        selections={"x":(0,),"y":(1,)},source="matrix")
    result=context.evaluate(pair_score,**groups,epoch=1,step=2,require_certified=True)
    assert result["dot"]==4 and result.exact("twice")==8
    assert (result.metric_id, result.epoch, result.step)==("pair_score",1,2)
    repeated=[context.evaluate(scalar_score,**groups,epoch=1,step=2)
              for _ in range(2)]
    assert repeated[0].ref!=repeated[1].ref
    assert all(r.exact("value")==4 for r in repeated)
    context.outputs["score"].write_text(result.ref.model_dump_json())

selected=stage(calculate,stage_id="measure",file_access="declared",
    inputs=(input("matrix",path="matrix.bin",data_role=DataRole.TRAIN),),
    outputs={"score":output(relative_path="score.txt",loader=load_text,data_role=DataRole.TRAIN)},
    computations=(pair_score,scalar_score))
""",
        """
outcome=execution.run(plan(stage=selected))
assert outcome.status=="succeeded",str(outcome.latest_attempt)[-2200:]
files=outcome.latest_attempt.measurement_files
assert len(files)==2
entries=[stage_recording(RecordedMetric.model_validate_json(line))
         for file in files
         for line in Path(file.stored_at.path).read_bytes().splitlines()]
assert len(entries)==3
assert all(entry.observation.status=="certified" for entry in entries)
ref,=[e.ref for e in entries if e.metric_id=="pair_score"]
named=metrics.load(ref)
assert named.exact("dot")==4
assert (named.metric_id,named.epoch,named.step)==("pair_score",1,2)
with pytest.raises(ValueError,match="named"):
    _=named.bits
changed=named.model_copy(update={"fields":named.fields[::-1]})
assert changed.status=="unverified"
assert (changed.metric_id,changed.epoch,changed.step)==(None,None,None)
catalog=Catalog()
items=catalog.measurements().items
item,=[i for i in items if i.metric_id=="pair_score"]
assert item.citation==ref and item.value=={"dot":4.0,"twice":8.0}
assert catalog.resolve(item.citation)==metrics.load(ref)
rows=sorted((i for i in items if i.metric_id=="scalar_score"),key=lambda i:i.position)
assert [(r.position,r.epoch,r.step,r.value) for r in rows]==[(0,1,2,4.),(1,1,2,4.)]
refs=[e.ref for e in entries if e.metric_id=="scalar_score"]
assert [r.citation for r in rows]==refs
left,right=(metrics.load(r.citation) for r in rows)
assert left.exact("value")==right.exact("value")==4
assert left.producer!=right.producer
assert left.bits==right.bits==0x4010000000000000
assert (left.metric_id,left.epoch,left.step)==("scalar_score",1,2)
assert set(left.model_dump())=={"producer","fields"}
changed=left.model_copy(update={"producer":right.producer})
assert changed.status=="unverified"
assert (changed.metric_id,changed.epoch,changed.step)==(None,None,None)
""",
        files={"matrix.bin": "\x00\x00\x00@" * 2},
    )


_CLUSTER_STAGE = """
import json
from fractions import Fraction
from pathlib import Path

import pytest
from viper import api, artifact, execution, methods, metrics, publication
from viper.authoring import input, plan, stage
from viper.catalog import Catalog
from viper.evidence import VerificationError
from viper.execution.errors import RunError
from viper.ontology import ArtifactRef
from viper.config import BuildConfig
from viper.outputs import output
from viper.roles import DataRole
from viper.stages import StageContext, build

@build(config=BuildConfig)
def cluster(context: StageContext[BuildConfig]) -> None:
    data = json.loads(context.input_file("samples").read_bytes())
    points = data["points"]
    centers = data["centers"]
    refs = []
    for step in (1, 3):
        fit = context.evaluate(
            methods.kmeans, points, centers, max_iterations=3, step=step
        )
        assert tuple(fit.assignments) == (0, 0, 1, 1)
        assert fit.assignments.ref == fit.ref.select("assignments")
        refs.append(fit.ref.digest)
        if data.get("skip_score"):
            break
        if step == 1:
            # Translation preserves labels, distances and score, but changes the input.
            shifted = [[x + 1] for (x,) in points]
            # Swapping label IDs preserves the score but changes the selected field.
            swapped = type(fit.assignments)((1, 1, 0, 0), fit.assignments.ref)
            for matrix, labels in ((shifted, fit.assignments), (points, swapped)):
                try:
                    context.evaluate(metrics.silhouette_score, matrix, labels)
                except ValueError:
                    pass
                else:
                    raise AssertionError("accepted an inconsistent assignment citation")
        score = context.evaluate(
            metrics.silhouette_score, points, fit.assignments, step=step + 1
        )
        assert score.exact("value") == Fraction(47, 63)
        refs.append(score.ref.digest)
    if not data.get("skip_score"):
        # A copy is a literal input. Equal numbers cannot establish provenance.
        raw = context.evaluate(
            metrics.silhouette_score, points, tuple(fit.assignments), step=5
        )
        refs.append(raw.ref.digest)
    context.outputs["results"].write_text(json.dumps(refs))

selected = stage(
    cluster, stage_id="cluster", file_access="declared",
    inputs=(input("samples", path="samples.json", data_role=DataRole.TRAIN),),
    outputs={"results": output(relative_path="results.json", data_role=DataRole.TRAIN)},
    computations=(methods.kmeans, metrics.silhouette_score),
)
"""


def test_frozen_result_bindings_preserve_names_and_metric_identity() -> None:
    """A producer can expose one certified stream alongside ordinary metrics."""
    ordinary = metric_spec("loss", "training")
    certified = metrics.MetricSpec.model_validate(
        {
            **ordinary.model_dump(),
            "metric_id": "cluster",
            "signature": {
                **metric_signature("values").model_dump(),
                "specification": SpecificationBinding(
                    kind="registered",
                    definition="Example.cluster",
                    specification_sha256="1" * 64,
                    plan="2" * 64,
                ),
            },
        }
    )
    specs = {"cluster": certified, "loss": ordinary}
    stages = {
        "fit": build_application("fit", metric_ids=("loss", "cluster")),
        "score": build_application(
            "score",
            inputs={
                key: StageArtifactRef(stage_id="fit", artifact_name="data")
                for key in ("first", "second")
            },
            metric_ids=("loss",),
        ),
        "report": build_application(
            "report",
            inputs={"labels": StageArtifactRef(stage_id="score", artifact_name="data")},
        ),
    }
    expected = ({"fit", "score"}, {("fit", "cluster")})
    assert result_bindings(stages, specs) == expected
    assert result_bindings(dict(reversed(stages.items())), specs) == expected
    # The completed prefix alone cannot replace the frozen plan on retry.
    assert result_bindings({"fit": stages["fit"]}, specs) == (set(), set())


def test_native_result_pair_matches_frozen_fields() -> None:
    """Vary every field independently, including missing and wrong sources."""
    owner, consumer = 0xFFFFFFFF, 0x80000001
    for source in (0, 1, owner):
        for flags in product((False, True), repeat=5):
            producer_stage, consumer_stage, dependencies, array, spec = flags
            pair = result_pair(
                owner,
                source,
                consumer,
                producer_stage=producer_stage,
                consumer_stage=consumer_stage,
                dependencies=dependencies,
                array=array,
                specification=spec,
            )
            # One of 96 combinations admits a result binding.
            expected = source == owner and flags == (True, True, False, True, True)
            assert pair == ((owner, consumer) if expected else None)


def test_attempt_local_results_require_fresh_stages(tmp_path: Path) -> None:
    """Equal files can expose different results, even when both runs verify."""
    run_documented_script(
        tmp_path,
        "result_reuse",
        """
import json

from viper import execution, methods
from viper.authoring import experiment, input, plan, replicate, stage, variant
from viper.config import BuildConfig
from viper.outputs import output
from viper.roles import DataRole
from viper.stages import StageContext, build

@build(config=BuildConfig)
def cluster(ctx: StageContext[BuildConfig]) -> None:
    centers = json.loads(ctx.input_file("centers").read_bytes())
    ctx.evaluate(methods.kmeans, [[0], [1], [4], [5]], centers, max_iterations=3)
    # Keep the file identical while the certified assignments change.
    ctx.outputs["marker"].write_text("ready")

@build(config=BuildConfig)
def consume(ctx: StageContext[BuildConfig]) -> None:
    assert ctx.input_file("marker").read_bytes() == b"ready"
    fit = ctx.result("marker", methods.kmeans)
    ctx.outputs["labels"].write_text(json.dumps(list(fit.assignments)))

def labels(path, reuse="verified"):
    producer = stage(
        cluster, file_access="declared", stage_id="cluster",
        inputs=(input("centers", path=path, data_role=DataRole.TRAIN),),
        outputs={"marker": output(relative_path="ready.txt", data_role=DataRole.TRAIN)},
        computations=(methods.kmeans,),
    )
    consumer = stage(
        consume, file_access="declared", stage_id="consume", reuse=reuse,
        inputs=(producer.outputs["marker"],),
        outputs={
            "labels": output(relative_path="labels.json", data_role=DataRole.TRAIN)
        },
    )
    study = experiment(
        experiment_id="upstream",
        variants=(variant("baseline", stages=(producer, consumer),
                          estimator=consumer.outputs["labels"]),),
        replicates=(replicate(seed=7),),
    )
    result = execution.run(plan(experiment=study, framework="numpy"))
    assert result.status == "succeeded"
    return json.loads(result.output.read_text())
""",
        """
assert labels("a.json") == [0, 0, 1, 1]
# Reversing the centers must invalidate the consumer despite the equal marker.
assert labels("b.json") == [1, 1, 0, 0]
# A fresh consumer still needs a result issued by this attempt's producer.
assert labels("b.json", reuse="never") == [1, 1, 0, 0]
""",
        files={"a.json": "[[0],[5]]", "b.json": "[[5],[0]]"},
    )


def test_cross_stage_result_bundle(tmp_path: Path) -> None:
    """Replay a selected field from a different worker in an isolated reader."""
    run_documented_script(
        tmp_path,
        "cross_stage",
        _CLUSTER_STAGE
        + """
from viper.authoring import experiment, replicate, variant

@build(config=BuildConfig)
def refine(context: StageContext[BuildConfig]) -> None:
    digests = json.loads(context.input_file("results").read_bytes())
    with pytest.raises(ValueError, match="specify position"):
        context.result("results", methods.kmeans)
    for invalid in (-1, True, 2):
        with pytest.raises(ValueError, match="invalid upstream"):
            context.result("results", methods.kmeans, position=invalid)
    with pytest.raises(ValueError, match="does not provide"):
        context.result("unknown", methods.kmeans)
    first = context.result("results", methods.kmeans, position=0)
    fit = context.result("results", methods.kmeans, position=1)
    assert first.ref.digest == digests[0] and fit.ref.digest == digests[2]
    assert first.assignments == fit.assignments
    refined = context.evaluate(
        methods.kmeans, [[0], [1], [4], [5]], fit.centers,
        max_iterations=fit.field("iterations"),
    )
    refs = [fit.ref.digest, refined.ref.digest]
    context.outputs["model"].write_text(json.dumps(refs))

refined = stage(
    refine, stage_id="refine", file_access="declared",
    inputs=(selected.outputs["results"],),
    outputs={"model": output(relative_path="fit.json", data_role=DataRole.TRAIN)},
    computations=(methods.kmeans,),
)

@build(config=BuildConfig)
def score_fit(context: StageContext[BuildConfig]) -> None:
    origin, parent = json.loads(context.input_file("model").read_bytes())
    fit = context.result("model", methods.kmeans)
    assert fit.ref.digest == parent
    points = [[0], [1], [4], [5]]
    ancestor = ArtifactRef(digest=origin)
    # Even an equal-valued grandparent present in the proof closure is private.
    with pytest.raises(ValueError, match="declared stage input"):
        metrics.load(ancestor)
    labels = type(fit.assignments)(fit.assignments, ancestor.select("assignments"))
    with pytest.raises(ValueError, match="declared stage input"):
        context.evaluate(metrics.silhouette_score, points, labels)
    score = context.evaluate(metrics.silhouette_score, points, fit.assignments)
    refs = [origin, parent, score.ref.digest]
    context.outputs["quality"].write_text(json.dumps(refs))

scored = stage(
    score_fit, stage_id="score", file_access="declared",
    inputs=(refined.outputs["model"],),
    outputs={"quality": output(relative_path="quality.json", data_role=DataRole.TRAIN)},
    computations=(metrics.silhouette_score,),
)
study = experiment(
    experiment_id="cross_stage",
    variants=(variant(
        "baseline", stages=(selected, refined, scored),
        estimator=scored.outputs["quality"],
    ),),
    replicates=(replicate(seed=7),),
)
""",
        """
outcome = execution.run(plan(experiment=study, framework="numpy"))
assert outcome.status == "succeeded", str(outcome.latest_attempt)[-3500:]
origin, parent, child = json.loads(artifact(outcome.reference).read_text())
score = metrics.load(ArtifactRef(digest=child))
checked = publication.verify_result(computation=metrics.silhouette_score, result=score)
assert checked.exact("value") == Fraction(47, 63)
graph = api.lineage(run=outcome.run_id)
nodes = {n.citation.digest: n.node_id for n in graph.nodes if n.kind == "metric_result"}
assert {(e.source, e.field, e.argument) for e in graph.edges
        if e.relation == "consumes" and e.target == nodes[parent]} == {
    (nodes[origin], "centers", "initial_centers"),
    (nodes[origin], "iterations", "max_iterations"),
}
assert [(edge.source, edge.field, edge.argument) for edge in graph.edges
        if edge.relation == "consumes" and edge.target == nodes[child]] == [
    (nodes[parent], "assignments", "labels")
]
exported = execution.export(outcome.run_id, Path("../transfer").resolve())
Path("digest").write_text(exported.manifest_sha256)
""",
        files={"samples.json": '{"points":[[0],[1],[4],[5]],"centers":[[0],[5]]}'},
    )
    writer = tmp_path / "cross_stage"
    reader = tmp_path / "reader"
    digest = (writer / "digest").read_text()
    shutil.copytree(writer / ".git", reader / ".git")
    shutil.copyfile(writer / "viper.toml", reader / "viper.toml")
    writer.rename(tmp_path / "archived")
    verified = bundles.verify(
        tmp_path / "transfer", root=reader, expected_manifest_sha256=digest
    )
    assert verified.manifest_sha256 == digest
    assert not (reader / ".viper").exists()


def test_registered_computation_chain(tmp_path: Path) -> None:
    """Retain the exact selected field across worker exit, replay and publication."""
    run_documented_script(
        tmp_path,
        "registered_chain",
        _CLUSTER_STAGE,
        """
outcome = execution.run(plan(stage=selected, framework="numpy"))
assert outcome.status == "succeeded", str(outcome.latest_attempt)[-3500:]
digests = json.loads(artifact(outcome.reference).read_text())
assert len(set(digests)) == len(digests) == 5
refs = [ArtifactRef(digest=value) for value in digests]
entries = sorted(Catalog().measurements().items, key=lambda item: item.step)
assert [item.citation for item in entries] == refs
assert [item.step for item in entries] == [1, 2, 3, 4, 5]
fit, score, other_fit, other_score, raw = (metrics.load(ref) for ref in refs)
assert raw.exact("value") == score.exact("value")
graph = api.lineage(run=outcome.run_id)
nodes = {n.citation.digest: n.node_id for n in graph.nodes if n.kind == "metric_result"}
assert set(nodes) == set(digests)
assert {
    (edge.source, edge.target, edge.field, edge.argument)
    for edge in graph.edges
    if edge.relation == "consumes" and edge.source in nodes.values()
} == {
    (nodes[fit.ref.digest], nodes[score.ref.digest], "assignments", "labels"),
    (nodes[other_fit.ref.digest], nodes[other_score.ref.digest],
     "assignments", "labels"),
}
for model, quality in ((fit, score), (other_fit, other_score)):
    checked = publication.verify_result(computation=methods.kmeans, result=model)
    assert checked.ref == model.ref
    assert checked.assignments.ref == model.ref.select("assignments")
    assert checked.centers.ref == model.ref.select("centers")
    assert tuple(checked.assignments) == (0, 0, 1, 1)
    assert checked.centers == ((Fraction(1, 2),), (Fraction(9, 2),))
    assert checked.inertia == 1 and checked.converged and checked.iterations == 1
    verified = publication.verify_result(
        computation=metrics.silhouette_score, result=quality
    )
    assert verified.ref == quality.ref
    # Within each pair the distance is 1. The other-cluster means are 9/2 and 7/2.
    expected = (Fraction(7, 9) + Fraction(5, 7)) / 2
    assert verified.exact("value") == verified.value == expected

assert score.ref != other_score.ref and score.value == other_score.value
content = publication.document(computation=metrics.silhouette_score, result=score)
assert publication.verify(content, computation=metrics.silhouette_score, result=score)
with pytest.raises(VerificationError):
    publication.verify(
        content, computation=metrics.silhouette_score, result=other_score
    )
with pytest.raises(VerificationError):
    publication.verify_result(computation=metrics.mean_squared_error, result=score)
""",
        files={"samples.json": '{"points":[[0],[1],[4],[5]],"centers":[[0],[5]]}'},
    )


def test_registered_computation_must_run(tmp_path: Path) -> None:
    """Producing a valid fit cannot satisfy the separate score declaration."""
    run_documented_script(
        tmp_path,
        "missing_score",
        _CLUSTER_STAGE,
        """
try:
    execution.run(plan(stage=selected, framework="numpy"))
except RunError as exc:
    outcome = exc.result
else:
    raise AssertionError("stage omitted its declared silhouette score")
assert outcome is not None and outcome.status == "failed"
message = outcome.latest_attempt.failure.message
assert "at least one measurement" in message and "silhouette_score" in message, message
""",
        files={
            "samples.json": (
                '{"points":[[0],[1],[4],[5]],"centers":[[0],[5]],"skip_score":true}'
            )
        },
    )


def test_registered_dependency_bundle(tmp_path: Path) -> None:
    """Verify selected fields and literal labels with no access to the writer."""
    run_documented_script(
        tmp_path,
        "registered_export",
        _CLUSTER_STAGE,
        """
outcome = execution.run(plan(stage=selected, framework="numpy"))
assert outcome.status == "succeeded", str(outcome.latest_attempt)[-3500:]
digests = json.loads(artifact(outcome.reference).read_text())
exported = execution.export(outcome.run_id, Path("../transfer").resolve())
Path("index.json").write_text(json.dumps([exported.manifest_sha256, digests]))
""",
        files={"samples.json": '{"points":[[0],[1],[4],[5]],"centers":[[0],[5]]}'},
    )
    writer = tmp_path / "registered_export"
    reader = tmp_path / "reader"
    bundle = tmp_path / "transfer"
    digest, results = json.loads((writer / "index.json").read_bytes())
    shutil.copytree(writer / ".git", reader / ".git")
    shutil.copyfile(writer / "viper.toml", reader / "viper.toml")
    writer.rename(tmp_path / "archived")
    verified = bundles.verify(bundle, root=reader, expected_manifest_sha256=digest)
    assert verified.manifest_sha256 == digest
    assert not (reader / ".viper").exists()
    manifest = json.loads((bundle / "manifest.json").read_bytes())
    streams = [
        entry["source"]["results"]
        for entry in manifest["entries"]
        if entry["source"].get("kind") == "metric_evidence"
    ]
    first_fit, first_score, second_fit, second_score, literal = results
    assert sorted(streams) == sorted(
        [[first_fit, second_fit], [first_score, second_score, literal]]
    )


def test_registered_and_project_mse(tmp_path: Path) -> None:
    """Check two implementations of one specification without conflating them."""
    run_documented_script(
        tmp_path,
        "stage_mse",
        """
import json
from fractions import Fraction

import pytest
from viper import api, artifact, execution, methods, metrics, publication
from viper.authoring import plan, stage
from viper.evidence import VerificationError
from viper.ontology import ArtifactRef
from viper.config import BuildConfig
from viper.outputs import output
from viper.roles import DataRole
from viper.stages import StageContext, build

@metrics.metric(specification=metrics.mean_squared_error)
def prediction_error(predictions, targets):
    return ((predictions - targets) ** 2).mean()

@build(config=BuildConfig)
def compare(context: StageContext[BuildConfig]) -> None:
    fit = context.evaluate(
        methods.kmeans, [[0], [1], [4]], [[0], [4]], max_iterations=3
    )
    # Neither a Boolean flag nor an inertia can supply a natural count.
    for invalid in (fit.field("converged"), fit.field("inertia"), fit.ref):
        with pytest.raises(ValueError, match="invalid selected computation field"):
            context.evaluate(methods.kmeans, [[0]], [[0]], max_iterations=invalid)
    with pytest.raises(TypeError, match="whole argument"):
        context.evaluate(
            methods.kmeans, [fit.assignments], [[0, 0, 1]], max_iterations=1
        )
    repeated = context.evaluate(
        methods.kmeans, [[0], [1], [4]], fit.field("centers"),
        max_iterations=fit.field("iterations"),
    )
    assert repeated.assignments == fit.assignments
    # Python cannot subtract these sequences. Both calls must use Lean.
    predictions, targets = fit.assignments, [0, 1, 1]
    reference = context.evaluate(metrics.mean_squared_error, predictions, targets)
    project = context.evaluate(
        prediction_error, targets=targets, predictions=fit.field("assignments")
    )
    assert reference.exact("value") == project.exact("value") == Fraction(1, 3)
    assert reference.ref != project.ref
    context.outputs["results"].write_text(
        json.dumps([fit.ref.digest, reference.ref.digest, project.ref.digest,
                    repeated.ref.digest])
    )

selected = stage(
    compare, stage_id="measure", file_access="declared",
    outputs={"results": output(relative_path="results.json", data_role=DataRole.TRAIN)},
    computations=(methods.kmeans, metrics.mean_squared_error, prediction_error),
)
""",
        """
outcome = execution.run(plan(stage=selected, framework="numpy"))
assert outcome.status == "succeeded", str(outcome.latest_attempt)[-3500:]
digests = json.loads(artifact(outcome.reference).read_text())
fit, reference, project, repeated = (
    metrics.load(ArtifactRef(digest=d)) for d in digests
)
checked = publication.verify_result(computation=methods.kmeans, result=repeated)
assert checked.assignments == fit.assignments
assert tuple(fit.assignments) == (0, 0, 1)
assert reference.fields == project.fields and reference.ref != project.ref
graph = api.lineage(run=outcome.run_id)
nodes = {n.citation.digest: n.node_id for n in graph.nodes if n.kind == "metric_result"}
assert {
    (edge.target, edge.field, edge.argument)
    for edge in graph.edges
    if edge.relation == "consumes" and edge.source == nodes[fit.ref.digest]
} == {
    (nodes[repeated.ref.digest], "centers", "initial_centers"),
    (nodes[repeated.ref.digest], "iterations", "max_iterations"),
    (nodes[reference.ref.digest], "assignments", "predictions"),
    (nodes[project.ref.digest], "assignments", "predictions"),
}
for fn, result, other in (
    (metrics.mean_squared_error, reference, project),
    (prediction_error, project, reference),
):
    checked = publication.verify_result(computation=fn, result=result)
    assert checked.ref == result.ref and checked.exact("value") == Fraction(1, 3)
    with pytest.raises(VerificationError):
        publication.verify_result(computation=fn, result=other)
""",
    )


@pytest.mark.usefixtures("metric_workspace")
def test_recording_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Recover native scalar bits and reject invalid occurrence coordinates."""

    def reading(x):
        return x

    sink = metrics.MeasurementSink(
        tmp_path / "readings",
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ0",
        attempt_id=1,
        stage_id="train",
        metric_id="loss",
    )
    handle = metrics.MetricHandle(reading, sink, metrics._MetricInputs(MetricConfig()))
    result = handle.evaluate(-0.0, epoch=0, step=42)
    assert result.bits == 1 << 63 and result.status == "native"
    saved = metrics.load(result.ref)
    assert saved.ref == result.ref
    assert result.model_dump() == saved.model_dump()
    assert saved.status == "native" and saved.bits == 1 << 63
    assert (saved.metric_id, saved.epoch, saved.step) == ("loss", 0, 42)
    assert set(saved.model_dump()) == {"producer", "fields"}
    altered = saved.model_copy(update={"fields": (("value", float(1 << 63)),)})
    assert altered.fields == saved.fields and altered.status == "unverified"
    with pytest.raises(ValueError, match="unchanged"):
        _ = altered.ref
    assert (altered.metric_id, altered.epoch, altered.step) == (None, None, None)
    coordinates = _metric_records._coordinates
    monkeypatch.setattr(
        _metric_records,
        "_coordinates",
        lambda records, stage: coordinates(records, (*stage[:4], -1, *stage[5:])),
    )
    forged = handle.evaluate(1.0, step=1).ref
    with pytest.raises(VerificationError, match="stage recording"):
        metrics.load(forged)


@pytest.mark.usefixtures("metric_workspace")
def test_log_observes_once_without_reload(tmp_path, monkeypatch):
    """Identical observed and computed scalars retain distinct provenance."""
    calls = []

    def loss(prediction, target):
        calls.append(1)
        return (prediction - target) ** 2

    sink = metrics.MeasurementSink(
        tmp_path / "observations",
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ0",
        attempt_id=1,
        stage_id="train",
        metric_id="loss",
    )
    handle = metrics.MetricHandle(loss, sink, metrics._MetricInputs(MetricConfig()))
    assert not hasattr(handle, "record")
    value = loss(3.0, 1.0)
    with monkeypatch.context() as patch:
        patch.setattr(_metric_records, "load", lambda *a: pytest.fail("storage reload"))
        observed = handle.log(value, epoch=2, step=3)
        assert calls == [1]
        assert observed.value == 4 and observed.operation == "log"
        assert observed.status == "native" and observed.reason == "observed"
        assert (observed.metric_id, observed.epoch, observed.step) == ("loss", 2, 3)
        with pytest.raises(ValueError, match="exact"):
            observed.exact("value")
        computed = handle.evaluate(3.0, 1.0, epoch=2, step=3)
        assert calls == [1, 1]
        assert computed.value == observed.value and computed.ref != observed.ref
        assert computed.reason != observed.reason
    for result in (observed, computed):
        saved = metrics.load(result.ref)
        assert (saved.ref, saved.reason, saved.bits) == (
            result.ref,
            result.reason,
            result.bits,
        )
    with pytest.raises((metrics.MetricError, VerificationError, ValueError)):
        handle.evaluate(3.0, 1.0, require_certified=True)
    assert calls == [1, 1]
    for invalid in (True, "4", np.array([1.0]), float("nan"), float("inf")):
        with pytest.raises((TypeError, ValueError)):
            handle.log(invalid)
    assert len((tmp_path / "observations").read_text().splitlines()) == 2


@pytest.mark.usefixtures("metric_workspace")
def test_log_torch_training_loss(tmp_path):
    """Use the same loss for autograd and the recorded observation."""
    torch = pytest.importorskip("torch")

    def training_loss(predictions, target):
        return ((predictions - target) ** 2).mean()

    sink = metrics.MeasurementSink(
        tmp_path / "observations",
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ0",
        attempt_id=1,
        stage_id="train",
        metric_id="training_loss",
    )
    handle = metrics.MetricHandle(
        training_loss, sink, metrics._MetricInputs(MetricConfig())
    )
    x = torch.tensor([3.0, 4.0], requires_grad=True)
    y = torch.tensor([2.0, 1.0])
    loss = training_loss(x, y)
    loss.backward()
    result = handle.log(loss.detach(), step=1)
    assert torch.equal(x.grad, torch.tensor([1.0, 3.0]))
    assert result.value == loss.item() == 5.0
    assert metrics.load(result.ref).reason == "observed"


def _comparison(x, y, z, w):
    a, b = x.mean(axis=0), y.mean(axis=0)
    c, d = z.mean(axis=0), w.mean(axis=0)
    ac, bd, ad, bc = a @ c, b @ d, a @ d, b @ c
    same, swapped = (ac + bd) / 2, (ad + bc) / 2
    return {
        "ac": ac,
        "bd": bd,
        "ad": ad,
        "bc": bc,
        "same": same,
        "swapped": swapped,
        "gap": same - swapped,
    }


def test_public_results_and_sharing(tmp_path, monkeypatch):
    """Verify selection privacy, sharing, fresh occurrences and independent replay."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").touch()
    data = np.arange(8, dtype="<f4").reshape(4, 2)
    groups = metrics.select_rows(
        tuple(row.tobytes() for row in data),
        columns=("a", "b"),
        selections={k: (i,) for i, k in enumerate("xyzw")},
        source="original",
    )
    assert all(
        not hasattr(x, "file") and not hasattr(x, "identity") for x in groups.values()
    )
    plan = metrics.compile(_comparison, **groups)
    assert isinstance(plan, _Preview)
    assert plan.eligible and plan.fields[-1] == "gap"
    assert not any(hasattr(plan, x) for x in ("expression", "route", "sources"))
    assert plan._plan.expression is not None
    request = plan._plan.expression.request

    roots = tuple(n for _, n in request.fields)

    def worker(mode, expressions=roots):
        values, g = graph.compute_fields(
            expressions,
            request.inputs.axis,
            dict(zip(request.names, request.inputs.groups, strict=True)),
            {},
            mode,
        )
        return values, Counter(g.nodes[i][0] for _, i in g.visits)

    exact, counts = worker("shared")
    expected, linear = worker("reference")
    assert exact == expected
    assert (counts["dot"], counts["mean"]) == (4, 4)
    assert (linear["dot"], linear["mean"]) == (12, 24)
    # Recreate the former shared worker by compiling each output separately.
    prior = Counter()
    for root in roots:
        prior.update(worker("shared", (root,))[1])
    assert (prior["dot"], prior["mean"]) == (12, 20)
    saved = metrics.evaluate(plan)
    repeated = metrics.evaluate(_comparison, **groups)
    ref = saved.ref
    assert metrics.load(ref).fields == saved.fields
    assert (saved.metric_id, saved.epoch, saved.step) == (None, None, None)
    assert ref != repeated.ref and repeated.fields == saved.fields
    assert tuple(saved.exact(k) for k in plan.fields) == exact
    with pytest.raises(ValueError, match="named"):
        _ = saved.value
    altered = saved.model_copy(update={"fields": saved.fields[::-1]})
    assert altered.status == "unverified"
    with pytest.raises(ValueError, match="verified"):
        altered.exact("gap")
    check = metrics.audit(ref)
    assert check.fields.decision == "passed" and check.subject == ref
    with _metric_records._records() as records:
        observation = _metric_records.expression(records, ref)
        assert observation is not None and observation.traces is not None
        shared, reference = observation.traces

        def visits(trace, name):
            return sum(
                count
                for (op, _), count in zip(trace.nodes, trace.visits, strict=True)
                if op == name
            )

        assert (visits(shared, "dot"), visits(reference, "dot")) == (4, 12)
        assert shared.costs[shared.winner] < shared.costs[0]
        assert len(reference.plans) == 1 and set(reference.plans[0]) == {"fraction"}
        for (op, _), route in zip(
            shared.nodes, shared.plans[shared.winner], strict=True
        ):
            if op in ("mean", "dot"):
                assert route == "integer"
        # Replay must rebuild the alternatives from the original request.
        # Even a forged, internally consistent new minimum is inadmissible.
        job = _metric_numpy._Job(
            owner=observation.owner,
            plan=observation.plan,
            execution=observation.executions[0],
            mode="shared",
            request=request,
        )
        for change in (
            {"visits": (0, *shared.visits[1:])},
            {"plans": shared.plans[::-1]},
            {"costs": (0, 1), "winner": 0},
            {"winner": 0},
        ):
            with pytest.raises(VerificationError, match="worker response"):
                _metric_numpy._validate_trace(job, shared.model_copy(update=change))

    monkeypatch.setattr(_metric_numpy, "_checker_pin", lambda: None)
    blocked = metrics.compile(_comparison, **groups)
    assert isinstance(blocked, _Preview)
    assert not blocked.eligible and blocked.reason == "unavailable_checker"
    with pytest.raises(VerificationError, match="checker"):
        metrics.evaluate(blocked)
    monkeypatch.setattr(_metric_records, "_checker_pin", lambda: None)
    with pytest.raises(VerificationError, match="checker"):
        metrics.audit(ref)
    with _metric_records._records() as records:
        checks = records.checks(ref)
        assert len(checks) == 3 and len(records.checks(repeated.ref)) == 1
        assert records.read(checks[-1], type(check)).fields.decision == "inconclusive"
