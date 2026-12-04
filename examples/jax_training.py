"""Verify JAX checkpoint continuation through ordinary VIPER training stages."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Literal

import jax
import jax.numpy as jnp
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

import viper.artifacts as artifact_access
from viper import execution
from viper.artifact_values import FileObject, StageArtifactRef
from viper.authoring import (
    StageDraft,
    experiment,
    input,
    plan,
    replicate,
    stage,
    variant,
)
from viper.config import MetricConfig, TrainConfig
from viper.metrics import MetricContext, measure, metric, min
from viper.outputs import TrainOutputs, output
from viper.randomness import capture_main_process_rng, restore_main_process_rng
from viper.references import GitFileRef
from viper.repository import read_source, resolve_root
from viper.resume import ResumeState
from viper.roles import DataRole
from viper.runtime import (
    CPUComputeSpec,
    CUDAComputeSpec,
    JaxReproducibilitySpec,
    LocalEnvSpec,
    observe_python_env,
)
from viper.stages import StageContext, train
from viper.storage import workflow


class Model(BaseModel):
    """Validate the scalar regression parameter saved for prediction."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    weight: float = Field(allow_inf_nan=False, description="Learned regression slope.")


class Checkpoint(BaseModel):
    """Preserve application-owned momentum and position."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = Field(
        default=1, description="Checkpoint format version."
    )
    velocity: float = Field(
        allow_inf_nan=False, description="SGD momentum accumulator."
    )
    step: int = Field(ge=0, description="Number of completed parameter updates.")


class JaxTrainConfig(TrainConfig):
    """Validate the number of additional SGD updates in one training stage."""

    steps: int = Field(default=8, gt=0, description="Updates performed by this stage.")


@partial(
    jax.tree_util.register_dataclass,
    data_fields=("weight", "velocity", "key", "step"),
    meta_fields=(),
)
@dataclass(frozen=True)
class TrainingState:
    """Carry the parameter, optimizer accumulator, random key and update count."""

    weight: jax.Array
    velocity: jax.Array
    key: jax.Array
    step: jax.Array


def load_model(value: Path | FileObject) -> Model:
    """Validate one prediction parameter from its JSON artifact."""
    return Model.model_validate_json(value.read_bytes())


def load_checkpoint(value: Path | FileObject) -> ResumeState:
    """Validate optimizer, sampler, and shared JAX key state."""
    state = ResumeState.model_validate_json(value.read_bytes())
    saved = Checkpoint.model_validate(state.optimizer_state)
    if state.data_state is None or state.data_state.get("step") != saved.step:
        raise ValueError("saved sampler position differs from the optimizer step")
    if set(state.main_process_rng.jax_keys) != {"training"}:
        raise ValueError("checkpoint must contain the training JAX key")
    return state


def restore_state(
    model_path: Path | FileObject,
    checkpoint_path: Path | FileObject,
    jax_keys: Mapping[str, jax.Array],
    numpy_generators: Mapping[str, np.random.Generator] | None = None,
) -> TrainingState:
    """Rebuild explicit training state from the paired model and checkpoint."""
    model = load_model(model_path)
    checkpoint = load_checkpoint(checkpoint_path)
    saved = Checkpoint.model_validate(checkpoint.optimizer_state)
    keys = dict(jax_keys)
    restore_main_process_rng(
        checkpoint.main_process_rng, numpy_generators or {}, jax_keys=keys
    )
    return TrainingState(
        weight=jnp.asarray(model.weight, dtype=jnp.float32),
        velocity=jnp.asarray(saved.velocity, dtype=jnp.float32),
        key=keys["training"],
        step=jnp.asarray(saved.step, dtype=jnp.int32),
    )


def save_state(
    state: TrainingState,
    model_path: Path,
    checkpoint_path: Path,
    numpy_generators: Mapping[str, np.random.Generator] | None = None,
) -> None:
    """Write prediction weights separately from the state needed to continue SGD."""
    model = Model(weight=float(state.weight))
    checkpoint = Checkpoint(
        velocity=float(state.velocity),
        step=int(state.step),
    )
    model_path.parent.mkdir(parents=True, exist_ok=True)
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    model_path.write_text(model.model_dump_json() + "\n", encoding="utf-8")
    saved = ResumeState(
        optimizer_state=checkpoint.model_dump(),
        main_process_rng=capture_main_process_rng(
            numpy_generators or {},
            capture_legacy_global=True,
            capture_torch=False,
            jax_keys={"training": state.key},
        ),
        data_state={"step": int(state.step)},
    )
    checkpoint_path.write_text(saved.model_dump_json() + "\n", encoding="utf-8")


def squared_error(weight: jax.Array, x: jax.Array, y: jax.Array) -> jax.Array:
    """Compute mean squared prediction error for the selected observations."""
    return jnp.mean(jnp.square(weight * x - y))


@jax.jit
def update(state: TrainingState, x: jax.Array, y: jax.Array) -> TrainingState:
    """Split the key, sample one row and apply one momentum SGD update."""
    next_key, sample_key = jax.random.split(state.key)
    row = jax.random.randint(sample_key, (), 0, x.shape[0])
    gradient = jax.grad(squared_error)(state.weight, x[row], y[row])
    velocity = 0.9 * state.velocity + gradient
    return TrainingState(
        weight=state.weight - 0.01 * velocity,
        velocity=velocity,
        key=next_key,
        step=state.step + 1,
    )


@metric(metric_id="jax_mse", mode="stateless")
def mean_squared_error(_context: MetricContext[MetricConfig], value: float) -> float:
    """Record the training stage's full-dataset squared error."""
    return value


@train(config=JaxTrainConfig)
def fit(context: StageContext[JaxTrainConfig]) -> None:
    """Perform JAX training with explicit keys inside VIPER's checkpoint schema."""
    dataset = context.inputs["dataset"]
    assert isinstance(dataset, FileObject)
    rows = [
        tuple(float(value) for value in line.split(","))
        for line in dataset.read_text().splitlines()[1:]
    ]
    x = jnp.asarray([row[0] for row in rows], dtype=jnp.float32)
    y = jnp.asarray([row[1] for row in rows], dtype=jnp.float32)
    if "model" in context.inputs:
        model = context.inputs["model"]
        checkpoint = context.inputs["resume_state"]
        assert isinstance(model, FileObject) and isinstance(checkpoint, FileObject)
        state = restore_state(
            model, checkpoint, context.jax_keys, context.numpy_generators
        )
    else:
        state = TrainingState(
            weight=jnp.asarray(0.0, dtype=jnp.float32),
            velocity=jnp.asarray(0.0, dtype=jnp.float32),
            key=context.jax_keys["training"],
            step=jnp.asarray(0, dtype=jnp.int32),
        )
    for _ in range(context.config.steps):
        state = update(state, x, y)
    context.metrics["jax_mse"].record(
        float(squared_error(state.weight, x, y)), step=int(state.step)
    )
    save_state(
        state,
        context.outputs["model"],
        context.outputs["resume_state"],
        context.numpy_generators,
    )


mse = measure(mean_squared_error)


def training_stage(
    name: str, steps: int, previous: StageDraft | None = None
) -> StageDraft:
    """Declare a fresh stage or consume both checkpoint files from its producer."""
    dataset = input("dataset", path="examples/data/tiny.csv", data_role=DataRole.TRAIN)
    inputs = (
        (dataset,)
        if previous is None
        else (dataset, previous.outputs["model"], previous.outputs["resume_state"])
    )
    return stage(
        fit,
        stage_id=name,
        config=JaxTrainConfig(steps=steps),
        inputs=tuple(inputs),
        outputs=TrainOutputs(
            model=output(
                path="model.json", loader=load_model, data_role=DataRole.TRAIN
            ),
            resume_state=output(
                path="state.json", loader=load_checkpoint, data_role=DataRole.TRAIN
            ),
        ),
        metrics=(mse,),
        objective=min(mse),
        reuse="never",
    )


whole = training_stage("whole", 8)
replay = training_stage("replay", 8)
first = training_stage("first", 3)
resumed = training_stage("resumed", 5, first)
study = experiment(
    experiment_id="jax_training",
    variants=(
        variant(
            "checkpoint",
            stages=(whole, replay, first, resumed),
            estimator=resumed.outputs["model"],
        ),
    ),
    replicates=(replicate(seed=7),),
)


def main() -> None:
    """Run fresh and resumed processes and compare every saved training value."""
    root = resolve_root()
    source = read_source(root)
    environment = LocalEnvSpec(
        lockfile=GitFileRef(
            repository=source.repository, commit=source.commit, path="pyproject.toml"
        ),
        python_env=observe_python_env(),
        compute=CUDAComputeSpec(model=os.environ["VIPER_JAX_CUDA_MODEL"], count=1)
        if "VIPER_JAX_CUDA_MODEL" in os.environ
        else CPUComputeSpec(),
    )
    reproducibility = JaxReproducibilitySpec(jax_keys={"training": "threefry2x32"})
    result = execution.run(
        plan(
            experiment=study,
            source=source,
            env=environment,
            reproducibility=reproducibility,
        )
    )
    with workflow(root):
        for name, loader in (("model", load_model), ("resume_state", load_checkpoint)):
            expected = loader(
                artifact_access.artifact_path(
                    result.reference,
                    StageArtifactRef(stage_id="whole", artifact_name=name),
                    root=root,
                )
            )
            for stage_id in ("replay", "resumed"):
                actual = loader(
                    artifact_access.artifact_path(
                        result.reference,
                        StageArtifactRef(stage_id=stage_id, artifact_name=name),
                        root=root,
                    )
                )
                if expected != actual:
                    raise AssertionError(f"JAX {stage_id} differs for {name}")
    print(f"status: {result.status}")
    print("JAX parameters, momentum, step and next key match after checkpoint resume.")
    print("JAX fresh-process replay matches.")


if __name__ == "__main__":
    main()
