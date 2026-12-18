"""Publish measured diagnostics, query their vectors, and retain journal claims."""

import json
from datetime import UTC, datetime

from examples.cpu_quickstart import fit, load_json, load_state, mse
from viper import execution
from viper.artifact_values import Readable
from viper.authoring import experiment, input, plan, replicate, stage, variant
from viper.catalog import MeasurementQuery, RunQuery, catalog
from viper.knowledge import (
    AssertionQuery,
    DiagnosticSignature,
    DiagnosticVectorView,
    JournalAssertion,
    JournalEvidence,
    KnowledgeVector,
    SimilarityQuery,
    knowledge,
)
from viper.metrics import (
    FloatComparator,
    MetricDependency,
    measure,
    min,
    observation,
)
from viper.outputs import output
from viper.repository import resolve_root
from viper.roles import DataRole


@observation
def slope_error(model: Readable) -> float:
    """Compare the saved model's slope with the simulated data's true slope."""
    fitted = json.loads(model.read_text(encoding="utf-8"))
    return abs(fitted["weight"] - 2.0)


slope = measure(
    slope_error,
    dependencies=(
        MetricDependency(source="artifact", name="model", data_role=DataRole.TRAIN),
    ),
    comparator=FloatComparator(mode="exact"),
)
training = stage(
    fit,
    stage_id="train",
    inputs=(input("dataset", path="examples/data/tiny.csv", data_role=DataRole.TRAIN),),
    outputs={
        "model": output(
            relative_path="model.json", loader=load_json, data_role=DataRole.TRAIN
        ),
        "resume_state": output(
            relative_path="resume_state.pt", loader=load_state, data_role=DataRole.TRAIN
        ),
    },
    computations=(mse, slope),
    objective=min(mse),
    reuse="never",
)
study = experiment(
    experiment_id="knowledge_search",
    variants=(
        variant("baseline", stages=(training,), estimator=training.outputs["model"]),
    ),
    replicates=(replicate(seed=7),),
)


if __name__ == "__main__":
    root = resolve_root()
    draft = plan(experiment=study)
    result = execution.run(draft)
    index = catalog(root=root)
    rows = index.measurements(MeasurementQuery(run_ids=(draft.run_id,))).items
    components = []
    errors = []
    for metric_id in ("training_mse", "slope_error"):
        selected = max(
            (row for row in rows if row.metric_id == metric_id),
            key=lambda row: (row.step or 0, row.measured_at),
        )
        if isinstance(selected.value, dict):
            raise ValueError(f"Expected a scalar for {metric_id}")
        components.append(selected)
        errors.append(selected.value)
    ordered = tuple(components)
    now = datetime.now(UTC)
    store = knowledge(root=root)
    signature = store.publish(
        DiagnosticSignature(
            run=result.reference,
            stage_id="train",
            components=tuple(part.citation.select(part.metric_id) for part in ordered),
            created_at=now,
        )
    )
    view = DiagnosticVectorView(
        view_id="training_errors",
        version="1",
        metric_ids=tuple(part.metric_id for part in ordered),
        dimensions=len(ordered),
    )
    values = tuple(errors)
    store.publish(
        KnowledgeVector(
            view=view, source=signature.record, values=values, created_at=now
        )
    )
    store.publish(
        JournalAssertion(
            assertion_id=f"slope_{draft.run_id}",
            kind="observation",
            text=f"The saved model has slope error {components[1].value!r} on y = 2x.",
            evidence=(JournalEvidence(kind="diagnostic", reference=signature.record),),
            status="proposed",
            authored_by="experiment_author",
            created_at=now,
        )
    )
    index.refresh_knowledge()
    observations = index.assertions(AssertionQuery(statuses=("proposed",)))
    matches = index.similar(
        SimilarityQuery(view_id=view.view_id, view_version=view.version, values=values)
    )
    print(f"observations: {len(observations.items)}")
    print(f"similarity matches: {len(matches.items)}")
    for match in matches.items:
        print(match.source.reference.sha256, match.distance)
    retained = index.runs(RunQuery(experiment_id="knowledge_search")).items
    assert any(row.run_id == draft.run_id for row in retained)
    print("The measured run remains indexed after knowledge refresh.")
