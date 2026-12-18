"""Compare training on two or three rows across two replicate seeds."""

from collections.abc import Mapping

from examples.cpu_quickstart import fit, load_json, load_state, mse
from examples.workflow_functions import RowLimit, limit_rows, load_text
from viper import execution
from viper.authoring import (
    VariantDraft,
    expand,
    experiment,
    factor,
    input,
    matrix,
    replicate,
    stage,
    variant,
)
from viper.metrics import min
from viper.outputs import output
from viper.roles import DataRole

row_counts = {"two": 2, "three": 3}
training_rows = factor("training_rows", levels=tuple(row_counts))


def training_variant(levels: Mapping[str, str]) -> VariantDraft:
    """Connect row selection to the complete quickstart training function."""
    size = levels["training_rows"]
    prepared = stage(
        limit_rows,
        stage_id="prepare",
        config=RowLimit(rows=row_counts[size]),
        inputs=(
            input("dataset", path="examples/data/tiny.csv", data_role=DataRole.TRAIN),
        ),
        outputs={
            "dataset": output(
                relative_path="selected.csv", loader=load_text, data_role=DataRole.TRAIN
            )
        },
    )
    training = stage(
        fit,
        stage_id="train",
        inputs=(prepared.outputs["dataset"],),
        outputs={
            "model": output(
                relative_path="model.json", loader=load_json, data_role=DataRole.TRAIN
            ),
            "resume_state": output(
                relative_path="resume_state.pt",
                loader=load_state,
                data_role=DataRole.TRAIN,
            ),
        },
        computations=(mse,),
        objective=min(mse),
    )
    return variant(
        f"{size}_rows",
        levels=levels,
        stages=(prepared, training),
        estimator=training.outputs["model"],
    )


study = experiment(
    experiment_id="training_rows",
    factors=(training_rows,),
    variants=matrix((training_rows,), training_variant),
    replicates=(replicate(seed=7), replicate(seed=19)),
)


if __name__ == "__main__":
    drafts = expand(study)
    batch = execution.run_many(drafts, max_concurrency=2)
    for entry in batch.runs:
        if entry.result is not None:
            print(f"{entry.run_id}: {entry.result.status} {entry.result.path}")
        elif entry.failure is not None:
            print(f"{entry.run_id}: failed {entry.failure.message}")
        else:
            print(f"{entry.run_id}: skipped {entry.skip_reason}")
