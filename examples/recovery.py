"""Retry a controlled failure, then reuse its verified training result."""

from examples.cpu_quickstart import fit, load_json, load_state, mse
from viper import execution
from viper.authoring import experiment, input, plan, replicate, stage, variant
from viper.execution.errors import RunError
from viper.metrics import min
from viper.outputs import output
from viper.repository import resolve_root
from viper.roles import DataRole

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
    computations=(mse,),
    objective=min(mse),
    reuse="never",
)
study = experiment(
    experiment_id="recovery",
    variants=(
        variant("baseline", stages=(training,), estimator=training.outputs["model"]),
    ),
    replicates=(replicate(seed=7),),
)


if __name__ == "__main__":
    root = resolve_root()
    draft = plan(experiment=study)
    try:
        execution.run(draft, timeout_seconds=0.001)
    except RunError:
        # Retry the identical computation after removing the worker deadline.
        plan_path = (
            root / f"experiments/recovery/runs/baseline/{draft.run_id}/spec.yaml"
        )
        recovered = execution.retry(plan_path)
    else:
        raise RuntimeError("The demonstration expected its first attempt to fail")
    print(f"successful attempt: {recovered.record.successful_attempt_id}")
    reusable = stage(
        fit,
        stage_id="train",
        inputs=(
            input("dataset", path="examples/data/tiny.csv", data_role=DataRole.TRAIN),
        ),
        outputs=training.spec.outputs,
        computations=(mse,),
        objective=min(mse),
    )
    reuse_study = experiment(
        experiment_id="recovery_reuse",
        variants=(
            variant(
                "baseline", stages=(reusable,), estimator=reusable.outputs["model"]
            ),
        ),
        replicates=(replicate(seed=7),),
    )
    second = execution.run(plan(experiment=reuse_study))
    print(f"verified matching run: {second.status}")
    print(f"result: {second.path}")
