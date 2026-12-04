"""Publish held-out data, train a model, and confirm its evaluation benchmark."""

from examples.cpu_quickstart import fit, mse
from examples.cpu_quickstart import training as quickstart_training
from examples.stages import prepared
from examples.workflow_functions import (
    load_text,
    predict,
    prepare_test_data,
    root_mean_squared_error,
)
from viper import execution
from viper.authoring import (
    StageDraft,
    experiment,
    input,
    plan,
    replicate,
    run_artifact,
    stage,
    variant,
)
from viper.benchmark import RunArtifactDraft, at_most, benchmark
from viper.metrics import (
    FloatComparator,
    MetricDependency,
    measure,
    min,
)
from viper.outputs import output
from viper.references import GitFileRef
from viper.repository import read_source, resolve_root
from viper.roles import DataRole
from viper.runtime import LocalEnvSpec, observe_python_env

data_stage = stage(
    prepare_test_data,
    stage_id="build",
    inputs=(
        input(
            "source", path="examples/data/held_out.csv", data_role=DataRole.BENCHMARK
        ),
    ),
    outputs={
        "test_data": output(
            path="test.csv", loader=load_text, data_role=DataRole.BENCHMARK
        ),
        "test_split": output(
            path="holdout.json", loader=load_text, data_role=DataRole.BENCHMARK
        ),
    },
)
data_study = experiment(
    experiment_id="held_out_data",
    variants=(
        variant(
            "baseline",
            stages=(prepared, data_stage),
            estimator=data_stage.outputs["test_data"],
        ),
    ),
    replicates=(replicate(seed=7),),
)


rmse = measure(
    root_mean_squared_error,
    dependencies=(
        MetricDependency(
            source="artifact", name="predictions", data_role=DataRole.BENCHMARK
        ),
    ),
    comparator=FloatComparator(mode="absolute", tolerance=1e-12),
)


def evaluation_stage(
    training: StageDraft, test_data: RunArtifactDraft, test_split: RunArtifactDraft
) -> StageDraft:
    """Evaluate the trained model against saved test rows and split indices."""
    return stage(
        predict,
        stage_id="eval",
        file_access="declared",
        eval_id="holdout",
        inputs=(
            training.outputs["model"],
            input("test", source=test_data),
            input("holdout", source=test_split),
        ),
        split_inputs=("holdout",),
        outputs={
            "predictions": output(
                path="predictions.json", loader=load_text, data_role=DataRole.BENCHMARK
            )
        },
        metrics=(rmse,),
        objective=min(rmse),
    )


def main() -> None:
    """Run data preparation, evaluation, and an independent benchmark confirmation."""
    root = resolve_root()
    source = read_source(root)
    environment = LocalEnvSpec(
        lockfile=GitFileRef(
            repository=source.repository, commit=source.commit, path="pyproject.toml"
        ),
        python_env=observe_python_env(),
    )
    data_run = execution.run(
        plan(
            experiment=data_study,
            source=source,
            env=environment,
        )
    )
    test_data = run_artifact(
        data_run.path,
        "build",
        "test_data",
    )
    test_split = run_artifact(
        data_run.path,
        "build",
        "test_split",
    )
    training = stage(
        fit,
        stage_id="train",
        file_access="declared",
        inputs={"dataset": run_artifact(data_run.path, "prepare", "dataset")},
        outputs=quickstart_training.spec.outputs,
        metrics=(mse,),
        objective=min(mse),
    )
    evaluation = evaluation_stage(training, test_data, test_split)
    study = experiment(
        experiment_id="held_out_evaluation",
        variants=(
            variant(
                "baseline",
                stages=(training, evaluation),
                estimator=training.outputs["model"],
            ),
        ),
        replicates=(replicate(seed=7),),
    )
    criteria = benchmark(
        benchmark_id="holdout_v1",
        eval_id="holdout",
        test=test_data,
        splits={"holdout": test_split},
        metrics=(rmse,),
        criteria=(at_most(rmse, 0.1),),
    )
    draft = plan(
        experiment=study,
        source=source,
        env=environment,
        benchmark=criteria,
    )
    resolved_run = execution.run(draft)
    confirmation = execution.benchmark(resolved_run.path)
    print(f"data: {data_run.path}")
    print(f"result: {resolved_run.path}")
    print(f"benchmark: {confirmation.status} {confirmation.path}")


if __name__ == "__main__":
    main()
