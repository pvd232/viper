"""Download a pinned CSV and train a linear model from its verified bytes."""

from pydantic import HttpUrl

from examples.cpu_quickstart import fit, load_json, load_state, mse
from examples.workflow_functions import load_text
from viper import execution
from viper.authoring import download, experiment, plan, replicate, stage, variant
from viper.http import HttpRequestSpec
from viper.metrics import min
from viper.outputs import output
from viper.roles import DataRole

fetch_data = download(
    stage_id="download",
    inputs={
        "dataset": HttpRequestSpec(
            url=(
                HttpUrl(
                    "https://raw.githubusercontent.com/pvd232/viper/"
                    "327d1f89ad38d855e500f5386bdd2894d049a899/examples/data/tiny.csv"
                )
            ),
            version="327d1f89ad38d855e500f5386bdd2894d049a899",
            expected_body_sha256="5962ba6c35b56dabeb8121dd6656aba7b1e60afe0d2ddec498feb191057d15fe",
            expected_body_bytes=16,
        )
    },
    outputs={
        "dataset": output(
            relative_path="train.csv",
            loader=load_text,
            data_role=DataRole.TRAIN,
        )
    },
)

training = stage(
    fit,
    stage_id="train",
    inputs=(fetch_data.outputs["dataset"],),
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
    input_roots="download",
)
study = experiment(
    experiment_id="download_training",
    variants=(
        variant(
            "baseline",
            stages=(fetch_data, training),
            estimator=training.outputs["model"],
        ),
    ),
    replicates=(replicate(seed=7),),
)


if __name__ == "__main__":
    result = execution.run(plan(experiment=study))
    print(f"result: {result.status} {result.path}")
