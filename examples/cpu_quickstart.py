"""Run one complete VIPER training plan on the local CPU."""

from __future__ import annotations

import json

from viper import execution, metrics
from viper.artifact_values import Readable
from viper.artifacts import artifact
from viper.authoring import experiment, input, plan, replicate, stage, variant
from viper.config import TrainConfig
from viper.metrics import measure, metric, min
from viper.outputs import output
from viper.randomness import capture_main_process_rng
from viper.resume import (
    DataLoaderConfiguration,
    DataLoaderResumeState,
    ResumeState,
    load_resume_state,
    save_resume_state,
)
from viper.roles import DataRole
from viper.stages import StageContext, train


def load_json(path: Readable) -> dict[str, float | int]:
    """Load one model or checkpoint written by the training stage."""
    return json.loads(path.read_text(encoding="utf-8"))


def load_state(path: Readable) -> ResumeState:
    """Load and validate the terminal training state."""
    with path.open() as stream:
        return load_resume_state(stream)


@metric
def mean_squared_error(
    predictions: tuple[float, ...],
    targets: tuple[float, ...],
) -> float:
    """Compute mean squared error over matching predictions and targets."""
    if not targets:
        raise ValueError("mean_squared_error requires at least one target")
    return sum(
        (prediction - target) ** 2
        for prediction, target in zip(predictions, targets, strict=True)
    ) / len(targets)


@train(config=TrainConfig)
def fit(context: StageContext[TrainConfig]) -> None:
    """Fit ``y = weight * x`` with gradient descent on the local CPU."""
    dataset = context.input_file("dataset")
    rows = [
        tuple(float(value) for value in line.split(","))
        for line in dataset.read_text(encoding="utf-8").splitlines()[1:]
    ]
    targets = tuple(y for _, y in rows)
    weight = 0.0
    loss = 0.0
    epoch = 0
    for epoch in range(1, 21):
        predictions = tuple(weight * x for x, _ in rows)
        errors = tuple(
            prediction - target for prediction, target in zip(predictions, targets)
        )
        gradient = 2 * sum(error * x for error, (x, _) in zip(errors, rows)) / len(rows)
        weight -= 0.05 * gradient
        # Record the loss of the same weights that the checkpoint will restore.
        updated = tuple(weight * x for x, _ in rows)
        ref = context.metrics[mean_squared_error].record(
            updated, targets, epoch=epoch, step=epoch
        )
        loss = metrics.load(ref).value

    model = context.outputs["model"]
    model.parent.mkdir(parents=True, exist_ok=True)
    model.write_text(json.dumps({"weight": weight}) + "\n", encoding="utf-8")
    save_resume_state(
        context.outputs["resume_state"],
        ResumeState(
            optimizer_state={"weight": weight, "loss": loss},
            main_process_rng=capture_main_process_rng(
                context.numpy_generators,
                capture_legacy_global=True,
            ),
            dataloader=DataLoaderResumeState(
                configuration=DataLoaderConfiguration(workers=0),
                state_dict={"epoch": epoch},
            ),
        ),
    )


mse = measure(mean_squared_error)
training = stage(
    fit,
    stage_id="train",
    file_access="declared",
    inputs=(input("dataset", path="examples/data/tiny.csv", data_role=DataRole.TRAIN),),
    outputs={
        "model": output(
            relative_path="model.json",
            loader=load_json,
            data_role=DataRole.TRAIN,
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
study = experiment(
    experiment_id="cpu_quickstart",
    variants=(
        variant(
            "baseline",
            stages=(training,),
            estimator=training.outputs["model"],
        ),
    ),
    replicates=(replicate(seed=7),),
)


if __name__ == "__main__":
    draft = plan(experiment=study)
    resolved_run = execution.run(draft)
    print(f"status: {resolved_run.status}")
    with artifact(resolved_run.reference).open() as stream:
        print(f"model: {stream.read().decode('utf-8').strip()}")
    print(f"result: {resolved_run.path}")
