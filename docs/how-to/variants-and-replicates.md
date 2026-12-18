# Run variants and replicates

A variant selects the computation and configuration to compare. A replicate
selects the random seed for one execution of that variant.

## Compare training-set sizes

This example trains the same linear model on either two or three CSV rows,
with two replicate seeds for each choice. The build function reads the row
limit from its config and writes the selected data. The training function
then reads that output.

Run the complete [variants example](../../examples/variants.py) from the
repository root after following the [installation steps](../tutorials/getting-started.md#install-the-repository):

```bash
python -m examples.variants
```

The program imports training from [cpu_quickstart.py](../../examples/cpu_quickstart.py)
and CSV preparation from [workflow_functions.py](../../examples/workflow_functions.py).
Keep these files in the `examples` directory and run the command from the
repository root. `limit_rows()` reads `context.config.rows`, keeps that many
CSV rows after the header, and writes them to `context.outputs["dataset"]`.

```python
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
```

Variants declare their names. `replicate(seed=7)` automatically names the
replicate `seed_7` and uses `7` to initialize its random generators.
The name can describe a trial instead: `replicate("trial_a", seed=7)` has the
same seed. Distinct replicates may deliberately share a seed.

`stage_id` identifies a stage within the variant. Its decorator determines
its kind. For example, two stages named `encoder` and `classifier` can both
use `@train`; the names distinguish their outputs and measurements. Tuples
preserve declaration order and reject duplicate names. Mappings remain useful
when building experiments from a configuration file; a mapping key must agree
with any name on its value.

Each factor lists the permitted labels for one experimental choice. In this
example, `levels["training_rows"]` selects `"two"` or `"three"`. The
`row_counts` mapping supplies the corresponding number to `RowLimit.rows`.

`matrix()` calls `training_variant` once for each combination in factor and
level declaration order. The function receives a read-only mapping from factor
names to selected levels. Read the choices by name and pass `levels=levels`
directly to `variant()`. Each combination requires a uniquely named variant
with exactly the supplied choices. VIPER rejects omitted combinations,
changed levels and duplicate variant IDs before building the experiment.

`expand()` creates one plan for each variant-replicate pair and generates their
run IDs. `run_many()` saves the plans and executes the batch. To run one pair
instead, call `plan()` with explicit `variant=` and `replicate=` selections.

The program prints four outcomes. The two variants learn different weights
after twenty updates. This training function uses fixed inputs and a fixed
initial weight, so changing the seed alone preserves its result.

## Supply run IDs with expand

Use `expand()` when your caller already has a run ID for every selected pair.
Inside the entry-point guard above, replace the `drafts = expand(...)` assignment with:

```python
drafts = expand(
    study,
    run_ids={
        "two_rows": {
            "seed_7": "01ARZ3NDEKTSV4RRFFQ69G5FAV",
            "seed_19": "01ARZ3NDEKTSV4RRFFQ69G5FAW",
        },
        "three_rows": {
            "seed_7": "01ARZ3NDEKTSV4RRFFQ69G5FAX",
            "seed_19": "01ARZ3NDEKTSV4RRFFQ69G5FAY",
        },
    },
)
```

These fixed IDs permit one batch; use fresh IDs for another. `expand()` orders
the drafts by variant declaration, then replicate declaration. To select a
subset, pass `variants=("two_rows",)` or `replicates=("seed_7",)`. When supplying
`run_ids`, restrict the mapping to exactly those pairs. Missing pairs, extra pairs, and duplicate IDs
are rejected.

For either approach, `max_concurrency` limits simultaneous local runs. See
[batch failures](execution.md#handle-partial-batch-failure) for failure and
skip outcomes.
