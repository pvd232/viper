"""Run the complete CPU example with a selected execution policy."""

from argparse import ArgumentParser

from cpu_quickstart import study

from viper import execution
from viper.artifacts import artifact
from viper.authoring import plan
from viper.resume import DataLoaderConfiguration
from viper.runtime import (
    NumPyRandomnessSpec,
    ParallelismSpec,
    ReproducibilitySpec,
    TorchDeterminismSpec,
    TorchPrecisionSpec,
)

if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("policy", choices=("reproducible", "relaxed", "custom"))
    arguments = parser.parse_args()
    selection = arguments.policy
    if selection == "custom":
        selection = ReproducibilitySpec(
            determinism=TorchDeterminismSpec(
                deterministic_algorithms=False,
                deterministic_warn_only=False,
                cudnn_deterministic=False,
                cudnn_benchmark=True,
                cublas_workspace_config=None,
            ),
            precision=TorchPrecisionSpec(
                float32_matmul_precision="highest",
                cudnn_allow_tf32=False,
                autocast_enabled=False,
                autocast_dtype=None,
            ),
            parallelism=ParallelismSpec(
                process_count=1,
                torch_intraop_threads=2,
                torch_interop_threads=1,
                dataloader=DataLoaderConfiguration(workers=0),
            ),
            numpy_randomness=NumPyRandomnessSpec(
                generators={},
                capture_legacy_global=True,
            ),
        )

    draft = plan(
        experiment=study,
        reproducibility=selection,
    )
    resolved_run = execution.run(draft)
    print(f"status: {resolved_run.status}")
    with artifact(resolved_run.reference).open() as stream:
        print(f"model: {stream.read().decode('utf-8').strip()}")
    print(f"result: {resolved_run.path}")
