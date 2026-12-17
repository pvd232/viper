"""Compare default verified reuse with forced computation using real training."""

import hashlib

from examples.cpu_quickstart import fit, load_json, load_state, mse, study
from viper import api, execution
from viper.authoring import experiment, input, plan, replicate, stage, variant
from viper.metrics import min
from viper.outputs import output
from viper.repository import resolve_root
from viper.restoration import ArtifactRestoreSelector
from viper.roles import DataRole

forced_training = stage(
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
    metrics=(mse,),
    objective=min(mse),
    reuse="never",
)
forced_study = experiment(
    experiment_id="forced_training",
    variants=(
        variant(
            "baseline",
            stages=(forced_training,),
            estimator=forced_training.outputs["model"],
        ),
    ),
    replicates=(replicate(seed=7),),
)


if __name__ == "__main__":
    root = resolve_root()
    digests = []
    for label, selected in (
        ("first", study),
        ("default", study),
        ("forced", forced_study),
    ):
        draft = plan(experiment=selected)
        result = execution.run(draft)
        trusted = frozenset({str(draft.source.repository)})
        checked = api.verify_run(
            api.VerificationRequest(
                root=root, path=result.path, trusted_source_repositories=trusted
            )
        )
        graph = api.lineage(
            api.VerificationRequest(
                root=root, path=result.path, trusted_source_repositories=trusted
            )
        )
        reused = sum(node.reuse_key_sha256 is not None for node in graph.nodes)
        restored = execution.restore(
            result.reference,
            root=root,
            artifacts=(
                ArtifactRestoreSelector(stage_id="train", artifact_name="model"),
            ),
            output=root / "restored" / f"{checked.run_id}.json",
        )
        model = restored.artifacts[0].files[0].path
        digests.append(hashlib.sha256(model.read_bytes()).hexdigest())
        print(f"{label}: {result.status}; reused stages: {reused}")
        print(
            f"verified measurements: {checked.measurement_count}; result: {result.path}"
        )
    assert len(set(digests)) == 1
    print("All three model files have identical bytes.")
