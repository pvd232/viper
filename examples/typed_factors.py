"""Compile four matrix cells from a nested configuration with two factors."""

from collections.abc import Mapping

from pydantic import ConfigDict, PositiveInt

from viper.authoring import (
    FactorConfig,
    Param,
    Phase,
    VariantDraft,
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


class Teacher(FactorConfig[Phase]):
    """Declare plain defaults for settings that a matrix can vary."""

    batch_size: Param[PositiveInt] = 128
    use_direct_loss: Param[bool] = True


class Job(FactorConfig[Phase], BuildConfig):
    """Keep the teacher's phase visible at the stage boundary."""

    model_config = ConfigDict(extra="forbid")
    teacher: Teacher[Phase]


BATCH = factor("batch", levels={"small": 64, "large": 128})
DIRECT = factor("direct", levels={"on": True, "off": False})
TEMPLATE = Job(teacher=Teacher(batch_size=BATCH, use_direct_loss=DIRECT))


@build(config=Job)
def record(context: StageContext[Job]) -> None:
    """Write the validated, concrete settings seen by this stage."""
    context.outputs["settings"].write_text(
        context.config.teacher.model_dump_json(), encoding="utf-8"
    )


def _variant(levels: Mapping[str, str]) -> VariantDraft:
    """Resolve the template once for this cell, before constructing the stage."""
    settings = stage(
        record,
        stage_id="record",
        config=Job.resolve(TEMPLATE, levels),
        outputs={
            "settings": output(relative_path="settings.json", data_role=DataRole.TRAIN)
        },
    )
    return variant(
        f"batch_{levels['batch']}_direct_{levels['direct']}",
        levels=levels,
        stages=(settings,),
        estimator=settings.outputs["settings"],
    )


FACTORS = TEMPLATE.factors()
DESIGN = experiment(
    experiment_id="typed_factors",
    factors=FACTORS,
    variants=matrix(FACTORS, _variant),
    replicates=(replicate(seed=123464),),
)


if __name__ == "__main__":
    for name, cell in DESIGN.variants.items():
        print(name, Job.resolve(TEMPLATE, cell.levels).teacher.model_dump_json())
