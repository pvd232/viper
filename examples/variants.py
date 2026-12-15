"""Compare training on two or three rows across two replicate seeds."""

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
from viper.repository import resolve_root
from viper.roles import DataRole

training_rows = factor("training_rows", levels=("two", "three"))


def training_variant(name: str, rows: int, level: str) -> VariantDraft:
    """Connect row selection to the complete quickstart training function."""
    prepared = stage(
        limit_rows,
        stage_id="prepare",
        config=RowLimit(rows=rows),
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
        metrics=(mse,),
        objective=min(mse),
    )
    return variant(
        name,
        levels=(training_rows.level(level),),
        stages=(
            prepared,
            training,
        ),
        estimator=training.outputs["model"],
    )


study = experiment(
    experiment_id="training_rows",
    factors=(training_rows,),
    variants=matrix(
        (training_rows,),
        lambda cell: training_variant(
            f"{cell[0].level_id}_rows",
            2 if cell[0].level_id == "two" else 3,
            cell[0].level_id,
        ),
    ),
    replicates=(replicate(seed=7), replicate(seed=19)),
)


if __name__ == "__main__":
    drafts = expand(study)
    root = resolve_root()
    batch = execution.run_many(drafts, root=root, max_concurrency=2)
    for entry in batch.runs:
        if entry.result is not None:
            print(f"{entry.run_id}: {entry.result.status} {entry.result.path}")
        elif entry.failure is not None:
            print(f"{entry.run_id}: failed {entry.failure.message}")
        else:
            print(f"{entry.run_id}: skipped {entry.skip_reason}")
