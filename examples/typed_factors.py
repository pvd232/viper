"""Inspect four Boolean configurations using VIPER's existing matrix API.

This CPU fixture writes the settings it receives. No model or dataset is needed.
"""

from collections.abc import Mapping
from typing import Literal

from pydantic import ConfigDict, PositiveFloat, PositiveInt

from viper.authoring import (
    FactorConfig,
    Param,
    Phase,
    VariantDraft,
    expand,
    experiment,
    factor,
    matrix,
    replicate,
    stage,
    variant,
)
from viper.config import BuildConfig
from viper.outputs import output
from viper.roles import DataRole
from viper.stages import StageContext, build

Sampling = Literal["all", "farthest"]


class TeacherUpdates(FactorConfig[Phase]):
    """Use one type parameter for every field that can vary."""

    use_direct_loss: Param[bool, Phase] = Param(True)
    use_retrieval_loss: Param[bool, Phase] = Param(True)
    batch_size: Param[PositiveInt, Phase] = Param(128)
    learning_rate: Param[PositiveFloat, Phase] = Param(0.001)
    sampling: Param[Sampling, Phase] = Param("farthest")


class JobConfig(FactorConfig[Phase], BuildConfig):
    """Keep the teacher's type parameter visible through the outer config."""

    model_config = ConfigDict(extra="forbid")
    teacher: TeacherUpdates[Phase]


DIRECT = factor("direct", levels={"on": True, "off": False})
RETRIEVAL = factor("retrieval", levels={"on": True, "off": False})

CONFIG = JobConfig(
    teacher=TeacherUpdates(
        use_direct_loss=DIRECT,
        use_retrieval_loss=RETRIEVAL,
    ),
)


@build(config=JobConfig)
def write_settings(context: StageContext[JobConfig]) -> None:
    """Record exactly what a stage sees after factor resolution."""
    context.outputs["settings"].write_text(
        context.config.teacher.model_dump_json(), encoding="utf-8"
    )


def _variant(levels: Mapping[str, str]) -> VariantDraft:
    """Resolve the shared template once for each matrix cell."""
    concrete = JobConfig.resolve(CONFIG, levels)
    record = stage(
        write_settings,
        stage_id="record",
        config=concrete,
        outputs={
            "settings": output(relative_path="settings.json", data_role=DataRole.TRAIN)
        },
    )
    return variant(
        f"direct_{levels['direct']}_retrieval_{levels['retrieval']}",
        levels=levels,
        stages=(record,),
        estimator=record.outputs["settings"],
    )


FACTORS = CONFIG.factors()
DESIGN = experiment(
    experiment_id="typed_factors",
    factors=FACTORS,
    variants=matrix(FACTORS, _variant),
    replicates=tuple(replicate(seed=s) for s in (123464, 123465, 123466)),
)


if __name__ == "__main__":
    for plan in expand(DESIGN, framework="numpy"):
        print(plan.variant, plan.replicate)
