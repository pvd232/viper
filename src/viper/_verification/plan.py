"""Check a saved run plan and its stage specifications against their source files."""

from __future__ import annotations

import ast
import inspect
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from .. import keys
from .._config.validation import ConfigValidationError, verify_config_type_bytes
from .._metric_signature import MetricSignature, check_source, registered_implementation
from .._modules import verify_artifact_loader_bytes
from .._schema import RelPath, validate_disjoint_paths
from ..artifact_loaders import ArtifactLoaderError
from ..artifact_values import StageArtifactRef
from ..benchmark import BenchmarkSpec
from ..config import Config, ConfigTypeRef, MetricConfig, type_ref
from ..evidence import StorageFetcher, VerificationError, VerifiedRunPlan
from ..experiments import ExperimentSpec, VariantSpec, stage_config_sha256
from ..http import WorkspaceHttpImplementationSpec
from ..ids import InputName, StageId
from ..inputs import (
    ExternalInputRef,
    StoredInputRef,
)
from ..metrics import MetricError, MetricSpec, freeze_signature, is_recomputed_metric
from ..outputs import OutputSpec
from ..references import (
    CallableRef,
    GitFileRef,
    PlanFile,
    PointerFile,
    SnapshotFileRef,
    mismatch,
    same_git_repository,
    storage_file,
)
from ..repository import read_local_git_sources, resolve_path
from ..roles import DataRole
from ..runs import RunPlan
from ..runtime import (
    JaxReproducibilitySpec,
    NumPyReproducibilitySpec,
    ReproducibilitySpec,
    RuntimeSpec,
)
from ..serialization import load_stage_document
from ..stages import (
    ComputationApplication,
    ComputationApplicationUnion,
    DownloadApplication,
    EvalApplication,
    StageApplication,
    StageDefinitionError,
    StageImplementationRef,
    TrainApplication,
    verify_stage_implementation_bytes,
)
from . import storage
from .paths import (
    benchmark_spec_path,
    experiment_spec_path,
    run_root,
    stage_spec_path,
    variant_spec_path,
)

_DATA_ROLE_RANK: dict[DataRole, int] = {
    DataRole.TRAIN: 0,
    DataRole.TUNE: 1,
    DataRole.TEST: 2,
    DataRole.BENCHMARK: 3,
}


def _source_file(run: RunPlan, path: RelPath) -> GitFileRef:
    """Locate a source file in the run's pinned Git commit."""
    return GitFileRef(
        repository=run.source.repository, commit=run.source.commit, path=path
    )


def _config_type_source(
    run: RunPlan,
    reference: ConfigTypeRef,
    fetcher: StorageFetcher | None,
) -> bytes:
    """Read the source of one workspace or installed Viper config class."""
    retrieve = storage.fetch_storage_bytes if fetcher is None else fetcher
    if reference.owner == "workspace":
        return retrieve(_source_file(run, reference.path))
    bundle_reader = getattr(fetcher, "read_viper_source", None)
    if bundle_reader is not None:
        return bundle_reader(reference)
    installed_path = Path(inspect.getfile(Config)).resolve().parent / reference.path
    return installed_path.read_bytes()


def _verify_symbol(
    raw: bytes,
    reference: CallableRef | ConfigTypeRef,
    label: str,
    *,
    class_definition: bool = False,
) -> None:
    """Require a pinned source file to define its selected top-level symbol."""
    try:
        tree = ast.parse(raw, filename=reference.path)
    except SyntaxError as exc:
        raise VerificationError(f"{label} is not valid Python") from exc
    permitted = (
        (ast.ClassDef,) if class_definition else (ast.FunctionDef, ast.AsyncFunctionDef)
    )
    if not any(
        isinstance(node, permitted) and node.name == reference.symbol
        for node in tree.body
    ):
        raise VerificationError(f"{label} must define {reference.symbol}")


def _verify_config_type_reference(
    run: RunPlan,
    reference: ConfigTypeRef,
    *,
    label: str,
    fetcher: StorageFetcher | None,
) -> None:
    """Verify one config class against its frozen source bytes and symbol."""
    try:
        raw = _config_type_source(run, reference, fetcher)
        verify_config_type_bytes(reference, raw)
    except (KeyError, OSError, ConfigValidationError) as exc:
        raise VerificationError(f"{label} failed source verification") from exc
    _verify_symbol(raw, reference, label, class_definition=True)


def _verify_http_dependencies(
    run: RunPlan,
    spec: DownloadApplication,
    *,
    fetcher: StorageFetcher | None,
) -> None:
    """Verify frozen workspace source and declared HTTP executables."""
    http = spec.http
    if isinstance(http, WorkspaceHttpImplementationSpec):
        plan_reader = getattr(fetcher, "read_plan_source", None)
        if plan_reader is None:
            plan_reader = storage.fetch_storage_bytes if fetcher is None else fetcher
        implementation_raw = plan_reader(_source_file(run, http.implementation.path))
        if mismatch(
            implementation_raw, http.implementation.bytes, http.implementation.sha256
        ):
            raise VerificationError(
                f"HTTP implementation {http.id!r} failed source verification"
            )
        _verify_symbol(
            implementation_raw, http.implementation, f"HTTP implementation {http.id!r}"
        )
        _verify_config_type_reference(
            run,
            http.config_type,
            label=f"config type of HTTP implementation {http.id!r}",
            fetcher=fetcher,
        )
    executable_reader = getattr(fetcher, "read_external_executable_spec", None)
    if executable_reader is None:
        return
    for executable in http.executables:
        raw = executable_reader(executable)
        if mismatch(raw, executable.bytes, executable.sha256):
            raise VerificationError(
                f"HTTP executable {executable.executable_id!r} identity differs"
            )


def _verify_stage_data_roles(
    stage_id: StageId,
    stage: StageApplication,
    prior_stages: Mapping[StageId, StageApplication],
) -> dict[InputName, DataRole]:
    """Reject restricted inputs and return their verified roles."""
    if not isinstance(stage, ComputationApplication):
        return {}

    input_roles = _stage_input_roles(stage_id, stage, prior_stages)

    if isinstance(stage, TrainApplication):
        restricted = {
            name: role
            for name, role in input_roles.items()
            if _DATA_ROLE_RANK[role] > _DATA_ROLE_RANK[DataRole.TUNE]
        }
        if restricted:
            names = ", ".join(sorted(restricted))
            raise VerificationError(
                f"training stage {stage_id!r} cannot consume evaluation or "
                f"benchmark inputs: {names}"
            )

    if isinstance(stage, EvalApplication):
        model_role = input_roles[keys.MODEL]
        if _DATA_ROLE_RANK[model_role] > _DATA_ROLE_RANK[DataRole.TUNE]:
            raise VerificationError(
                f"evaluation stage {stage_id!r} model must have training "
                "or tune data_role"
            )

        dataset_input = stage.inputs[keys.TEST]
        assert isinstance(dataset_input, StoredInputRef)
        evaluation_role = dataset_input.data_role
        incompatible = {
            name: role
            for name, role in input_roles.items()
            if _DATA_ROLE_RANK[role] > _DATA_ROLE_RANK[evaluation_role]
        }
        if incompatible:
            names = ", ".join(sorted(incompatible))
            raise VerificationError(
                f"evaluation stage {stage_id!r} consumes inputs more restricted "
                f"than its {str(evaluation_role)!r} evaluation: {names}"
            )

    if not input_roles:
        return input_roles

    highest_input_rank = max(_DATA_ROLE_RANK[role] for role in input_roles.values())
    downgraded_outputs = {
        name
        for name, artifact in stage.outputs.items()
        if _DATA_ROLE_RANK[artifact.data_role] < highest_input_rank
    }
    if downgraded_outputs:
        names = ", ".join(sorted(downgraded_outputs))
        raise VerificationError(
            f"stage {stage_id!r} artifacts cannot have a less restricted "
            f"data_role than their inputs: {names}"
        )

    return input_roles


def future_output(
    input_ref: StageArtifactRef,
    earlier_stages: Mapping[StageId, StageApplication],
) -> OutputSpec | None:
    """Select only a declared output of an earlier stage."""
    producer = earlier_stages.get(input_ref.stage_id)
    if producer is None or input_ref.artifact_name not in producer.outputs.keys():
        return None
    return producer.outputs[input_ref.artifact_name]


def _stage_input_roles(
    stage_id: StageId,
    stage: ComputationApplication,
    prior_stages: Mapping[StageId, StageApplication],
) -> dict[InputName, DataRole]:
    """Resolve each internal stage input to its declared data role."""
    input_roles: dict[InputName, DataRole] = {}
    for input_name, input_ref in stage.inputs.items():
        if isinstance(input_ref, (StoredInputRef, ExternalInputRef)):
            input_roles[input_name] = input_ref.data_role
            continue

        producer = prior_stages.get(input_ref.stage_id)
        if producer is None:
            raise VerificationError(
                f"future input {input_name!r} of stage {stage_id!r} must select "
                "an earlier stage"
            )
        if producer.kind == "diagnostic":
            raise VerificationError("diagnostic outputs cannot feed another stage")
        declaration = future_output(input_ref, prior_stages)
        if declaration is None:
            raise VerificationError(
                f"future input {input_name!r} of stage {stage_id!r} selects an "
                "undeclared producer artifact"
            )
        input_roles[input_name] = declaration.data_role
    return input_roles


def verify_run_spec(
    reference: PlanFile,
    *,
    fetcher: StorageFetcher | None = None,
    records: storage.RecordResolver | None = None,
) -> RunPlan:
    """Retrieve and verify the RunPlan selected by an immutable reference."""
    file_run = (records or storage.RecordResolver(fetcher)).resolve(
        reference,
        RunPlan.model_validate,
        "resolved run spec is not a valid RunPlan",
    )

    expected_path = f"{run_root(file_run)}/spec.yaml"
    if reference.stored_at.path != expected_path:
        raise VerificationError(
            "resolved run spec reference is outside the canonical run path"
        )
    if isinstance(reference.stored_at, GitFileRef) and not same_git_repository(
        reference.stored_at.repository, file_run.source.repository
    ):
        raise VerificationError(
            "resolved run spec and source snapshot must use one Git repository"
        )

    return file_run


def verify_metric_signature(
    metric: MetricSpec,
    raw: bytes,
    type_source: bytes | None = None,
) -> None:
    """Reject role edits against authenticated workspace sources without import."""
    signature = metric.signature
    try:
        check_source(raw, metric.implementation, signature, historical=True)
        if isinstance(signature, MetricSignature):
            ref = signature.value_type
            if type_source is None or mismatch(type_source, ref.bytes, ref.sha256):
                raise ValueError("role type bytes differ")
            _verify_symbol(
                type_source, ref, "metric signature type", class_definition=True
            )
    except (ValueError, SyntaxError) as exc:
        raise VerificationError(f"metric signature: {exc}") from exc


def verify_experiment_and_variant(
    run: RunPlan,
    *,
    plan: PlanFile,
    records: storage.RecordResolver,
) -> tuple[ExperimentSpec, VariantSpec]:
    """Load and verify the experiment and variant selected by a run."""
    fetcher = records.fetcher
    retrieve = storage.fetch_storage_bytes if fetcher is None else fetcher
    experiment = records.resolve(
        storage_file(plan.stored_at, experiment_spec_path(run.experiment_id)),
        ExperimentSpec.model_validate,
        "experiment file is not a valid ExperimentSpec document",
    )
    variant = records.resolve(
        storage_file(
            plan.stored_at, variant_spec_path(run.experiment_id, run.variant_id)
        ),
        VariantSpec.model_validate,
        "variant file is not a valid VariantSpec document",
    )

    for metric in experiment.metrics:
        implementation = metric.implementation
        try:
            builtin = registered_implementation(implementation)
            if builtin is not None:
                if (
                    metric.metric_id != builtin.name
                    or metric.config_type != type_ref(MetricConfig)
                    or metric.config != MetricConfig()
                    or metric.mode != "stateless"
                    or metric.dependencies
                    or metric.comparator is not None
                    or metric.signature
                    != freeze_signature(Path(), implementation, builtin)
                ):
                    raise VerificationError("different registered computation")
                continue
        except (MetricError, ValueError, OSError) as exc:
            raise VerificationError("invalid registered computation") from exc
        metric_raw = retrieve(_source_file(run, implementation.path))
        if difference := mismatch(
            metric_raw, implementation.bytes, implementation.sha256
        ):
            raise VerificationError(f"metric implementation {difference[0]} differs")
        _verify_symbol(
            metric_raw,
            implementation,
            f"metric {metric.metric_id!r} implementation",
            class_definition=metric.mode == "stateful",
        )
        role_source = None
        if isinstance(metric.signature, MetricSignature):
            type_path = metric.signature.value_type.path
            role_source = (
                metric_raw
                if type_path == implementation.path
                else retrieve(_source_file(run, type_path))
            )
        verify_metric_signature(metric, metric_raw, role_source)
        if getattr(fetcher, "read_plan_source", None) is not None:
            _verify_config_type_reference(
                run,
                metric.config_type,
                label=f"config type of metric {metric.metric_id!r}",
                fetcher=fetcher,
            )

    if experiment.experiment_id != run.experiment_id:
        raise VerificationError("run and experiment IDs do not match")

    if variant.experiment_id != run.experiment_id:
        raise VerificationError("run and variant experiment IDs do not match")

    if variant.variant_id != run.variant_id:
        raise VerificationError("run and variant IDs do not match")

    if run.variant_id not in experiment.variant_ids:
        raise VerificationError("run variant is not declared by the experiment")

    factors = {factor.factor_id: factor for factor in experiment.factors}
    if set(variant.levels) != set(factors):
        raise VerificationError(
            "variant must assign exactly one level to every experiment factor"
        )

    for factor_id, level_id in variant.levels.items():
        if level_id not in factors[factor_id].levels:
            raise VerificationError(
                f"variant level {level_id!r} is not permitted for factor {factor_id!r}"
            )

    replicates = dict(experiment.replicates)
    if run.replicate_id not in replicates:
        raise VerificationError("run replicate is not declared by the experiment")

    if run.seed != replicates[run.replicate_id]:
        raise VerificationError("run seed does not match the experiment replicate")

    return experiment, variant


def verify_benchmark_spec(
    run: RunPlan,
    *,
    plan: PlanFile,
    records: storage.RecordResolver,
) -> BenchmarkSpec | None:
    """Load the benchmark selected by a run, when one is selected."""
    if run.benchmark_id is None:
        return None

    benchmark = records.resolve(
        storage_file(plan.stored_at, benchmark_spec_path(run.benchmark_id)),
        BenchmarkSpec.model_validate,
        "benchmark file is not a valid BenchmarkSpec document",
    )

    if benchmark.benchmark_id != run.benchmark_id:
        raise VerificationError("run and benchmark IDs do not match")
    return benchmark


def _verify_benchmark_numerics(settings: RuntimeSpec, *, cuda: bool) -> None:
    """Admit verified deterministic controls, independently of preset labels."""
    if settings.jax_keys and not isinstance(settings, JaxReproducibilitySpec):
        raise VerificationError("benchmark JAX keys require the JAX runtime")
    deterministic = settings.numpy_randomness.capture_legacy_global
    if isinstance(settings, ReproducibilitySpec):
        controls = settings.determinism
        deterministic = (
            deterministic
            and controls.deterministic_algorithms
            and not controls.deterministic_warn_only
            and controls.cudnn_deterministic
            and not controls.cudnn_benchmark
            and (not cuda or controls.cublas_workspace_config is not None)
        )
    else:
        deterministic = deterministic and settings.threads == 1
        if isinstance(settings, JaxReproducibilitySpec):
            deterministic = deterministic and settings.deterministic_algorithms
    if not deterministic:
        raise VerificationError("benchmark requires deterministic numerical settings")


def verify_run_plan_relationships(
    run: RunPlan,
    experiment: ExperimentSpec,
    variant: VariantSpec,
    benchmark: BenchmarkSpec | None,
    stages: Mapping[StageId, StageApplication],
) -> None:
    """Verify plan relationships spanning experiment, variant, and stages."""

    def require_source_snapshot(location: GitFileRef, label: str) -> None:
        if (
            not same_git_repository(location.repository, run.source.repository)
            or location.commit != run.source.commit
        ):
            raise VerificationError(f"{label} must belong to the run source snapshot")

    require_source_snapshot(run.env.lockfile, "shared lockfile")

    for stage_id, stage in stages.items():
        if isinstance(run.reproducibility, NumPyReproducibilitySpec):
            if (stage.env or run.env).compute != "cpu":
                raise VerificationError("NumPy runtime supports CPU execution only")
        if stage.env is not None:
            require_source_snapshot(
                stage.env.lockfile,
                f"env lockfile of stage {stage_id!r}",
            )

    prior_stages: dict[StageId, StageApplication] = {}
    roles_by_stage: dict[StageId, dict[InputName, DataRole]] = {}
    for stage_reference in run.stages:
        stage = stages[stage_reference.stage_id]
        roles_by_stage[stage_reference.stage_id] = _verify_stage_data_roles(
            stage_reference.stage_id, stage, prior_stages
        )
        prior_stages[stage_reference.stage_id] = stage

    configs = {
        stage_id: stage_config_sha256(
            stage.kind, cast(ComputationApplicationUnion, stage).config
        )
        for stage_id, stage in stages.items()
        if isinstance(stage, ComputationApplication)
    }
    if variant.config_digests != configs:
        raise VerificationError(
            "variant config digests must match all computation stages"
        )

    estimator_stage = stages.get(run.estimator.stage_id)
    if (
        estimator_stage is None
        or run.estimator.artifact_name not in estimator_stage.outputs
    ):
        raise VerificationError("run estimator must select a declared stage artifact")
    if benchmark is not None and not isinstance(estimator_stage, TrainApplication):
        raise VerificationError("run estimator must select a training stage")

    experiment_metrics = {metric.metric_id: metric for metric in experiment.metrics}
    for stage_id, stage in stages.items():
        undeclared_metrics = set(stage.metric_ids) - set(experiment_metrics)
        if undeclared_metrics:
            raise VerificationError(f"stage {stage_id!r} selects undeclared metrics")

    eval_stages = [
        stage for stage in stages.values() if isinstance(stage, EvalApplication)
    ]
    for eval in eval_stages:
        dataset_input = eval.inputs[keys.TEST]
        assert isinstance(dataset_input, StoredInputRef)
        if benchmark is not None and dataset_input.data_role != DataRole.BENCHMARK:
            raise VerificationError(
                f"eval {eval.eval_id!r} must use 'benchmark' data_role"
            )
        if (
            benchmark is None
            and len(run.stages) != 1
            and dataset_input.data_role != DataRole.TEST
        ):
            raise VerificationError(f"eval {eval.eval_id!r} must use 'test' data_role")

    for stage_id, stage in stages.items():
        input_roles = roles_by_stage[stage_id]
        for metric_id in stage.metric_ids:
            metric = experiment_metrics[metric_id]
            for dependency in metric.dependencies:
                if dependency.source == "input":
                    role = input_roles.get(dependency.name)
                else:
                    artifact = (
                        stage.outputs[dependency.name]
                        if dependency.name in stage.outputs.keys()
                        else None
                    )
                    role = None if artifact is None else artifact.data_role
                if role is None:
                    raise VerificationError(
                        f"metric {metric_id!r} selects absent {dependency.source} "
                        f"dependency {dependency.name!r}"
                    )
                if role != dependency.data_role:
                    raise VerificationError(
                        f"metric {metric_id!r} dependency {dependency.name!r} "
                        "data role differs from its stage declaration"
                    )

    if benchmark is None:
        return

    _verify_benchmark_numerics(
        run.reproducibility,
        cuda=any((stage.env or run.env).compute != "cpu" for stage in stages.values()),
    )
    for stage_id, stage in stages.items():
        if isinstance(stage, DownloadApplication):
            raise VerificationError(
                f"benchmark stage {stage_id!r} cannot perform live downloads; "
                "select a previously sealed artifact"
            )
        if isinstance(stage, ComputationApplication):
            if any(
                isinstance(source, ExternalInputRef) for source in stage.inputs.values()
            ):
                raise VerificationError(
                    f"benchmark stage {stage_id!r} requires immutable input identities"
                )
            if stage.file_access != "declared":
                raise VerificationError(
                    f"benchmark stage {stage_id!r} requires file_access='declared'"
                )

    if len(eval_stages) != 1:
        raise VerificationError("benchmark runs require exactly one eval stage")

    eval = eval_stages[0]
    model_input = eval.inputs[keys.MODEL]
    if not isinstance(model_input, StageArtifactRef):
        raise VerificationError("benchmark eval model must select the run estimator")
    if (
        model_input.stage_id != run.estimator.stage_id
        or model_input.artifact_name != run.estimator.artifact_name
    ):
        raise VerificationError("benchmark eval model must select the run estimator")

    if eval.eval_id != benchmark.eval_id:
        raise VerificationError("eval stage ID does not match the benchmark eval ID")

    verify_benchmark_inputs(eval, benchmark)
    for metric_id in benchmark.metric_ids:
        metric = experiment_metrics[metric_id]
        if not is_recomputed_metric(metric):
            raise VerificationError(
                f"benchmark metric {metric_id!r} must select a recomputed eval metric"
            )


def verify_benchmark_inputs(eval: EvalApplication, benchmark: BenchmarkSpec) -> None:
    """Require the evaluation's exact dataset, split and metric selections."""
    dataset_input = eval.inputs[keys.TEST]
    if not isinstance(dataset_input, StoredInputRef):
        raise VerificationError("benchmark eval dataset must be stored")
    if not _benchmark_pointer_matches(dataset_input, benchmark.test):
        raise VerificationError(
            "eval dataset does not match the benchmark specification"
        )

    if set(eval.split_inputs) != set(benchmark.splits):
        raise VerificationError(
            "eval split names do not match the benchmark specification"
        )
    for split_name, pointer in benchmark.splits.items():
        split_input = eval.inputs[split_name]
        if not isinstance(split_input, StoredInputRef):
            raise VerificationError(f"benchmark split {split_name!r} must be stored")
        if not _benchmark_pointer_matches(split_input, pointer):
            raise VerificationError(
                f"eval split {split_name!r} does not match the benchmark"
            )

    benchmark_metric_ids = set(benchmark.metric_ids)
    if set(eval.metric_ids) != benchmark_metric_ids:
        raise VerificationError("eval metrics do not match the benchmark specification")


def _benchmark_pointer_matches(declared: StoredInputRef, expected: PointerFile) -> bool:
    """A benchmark binds the exact pointer bytes and storage location."""
    return declared.pointer == expected


def verify_config_type_references(
    run: RunPlan,
    stages: Mapping[StageId, StageApplication],
    *,
    fetcher: StorageFetcher | None = None,
) -> None:
    """Verify each parameterized stage's class against frozen source bytes."""
    for stage_id, stage in stages.items():
        if not isinstance(stage, ComputationApplication):
            continue
        _verify_config_type_reference(
            run,
            stage.config_type,
            label=f"config type of stage {stage_id!r}",
            fetcher=fetcher,
        )


def verify_stage_source(
    run: RunPlan,
    stage_id: StageId,
    implementation: StageImplementationRef,
    *,
    fetcher: StorageFetcher | None = None,
) -> None:
    """Verify the callable and every recorded dependency at the frozen Git commit."""
    retrieve = storage.fetch_storage_bytes if fetcher is None else fetcher
    try:
        raw = retrieve(_source_file(run, implementation.path))
        verify_stage_implementation_bytes(implementation, raw)
    except (KeyError, OSError, StageDefinitionError) as exc:
        raise VerificationError(
            f"implementation of stage {stage_id!r} failed source verification"
        ) from exc
    _verify_symbol(raw, implementation, f"implementation of stage {stage_id!r}")
    for dependency in implementation.dependencies:
        label = f"stage {stage_id!r} dependency {dependency.path!r}"
        try:
            raw = retrieve(_source_file(run, dependency.path))
        except (KeyError, OSError, VerificationError) as exc:
            raise VerificationError(f"{label} is unavailable in frozen Git") from exc
        if mismatch(raw, dependency.bytes, dependency.sha256):
            raise VerificationError(f"{label} differs from frozen Git")


def verify_workspace_sources(
    root: Path,
    run: RunPlan,
    stages: Mapping[StageId, StageApplication],
    experiment: ExperimentSpec,
) -> None:
    """Admit all pinned workspace source bytes before any payload is resolved."""
    references: set[CallableRef | ConfigTypeRef | SnapshotFileRef] = set()
    for spec in stages.values():
        references.update(
            output.loader
            for output in spec.outputs.values()
            if output.loader is not None
        )
        if isinstance(spec, ComputationApplication):
            references.add(spec.implementation)
            references.update(spec.implementation.dependencies)
            if spec.config_type.owner == "workspace":
                references.add(spec.config_type)
        elif isinstance(spec, DownloadApplication) and isinstance(
            spec.http, WorkspaceHttpImplementationSpec
        ):
            references.add(spec.http.implementation)
            if spec.http.config_type.owner == "workspace":
                references.add(spec.http.config_type)
    for metric in experiment.metrics:
        try:
            if registered_implementation(metric.implementation) is not None:
                continue
        except ValueError as exc:
            raise VerificationError("invalid registered computation") from exc
        references.add(metric.implementation)
        if isinstance(metric.signature, MetricSignature):
            references.add(metric.signature.value_type)
        if metric.config_type.owner == "workspace":
            references.add(metric.config_type)

    files = sorted({(ref.path, ref.sha256, ref.bytes) for ref in references})
    blobs = read_local_git_sources(root, run.source, (path for path, _, _ in files))
    for path, sha256, size in files:
        try:
            raw = next(blobs)
        except (OSError, ValueError) as exc:
            raise VerificationError(
                f"source dependency {path!r} is unavailable in frozen Git"
            ) from exc
        if (
            mismatch(raw, size, sha256)
            or resolve_path(root, path, operation="read").read_bytes() != raw
        ):
            raise VerificationError(
                f"source dependency {path!r} differs from frozen Git"
            )


def verify_stage_plan(
    run: RunPlan,
    run_spec_reference: PlanFile,
    *,
    fetcher: StorageFetcher | None = None,
    records: storage.RecordResolver | None = None,
) -> dict[StageId, StageApplication]:
    """Load and verify stage specs from the run-plan snapshot."""
    loaded_stages: dict[StageId, StageApplication] = {}
    records = records or storage.RecordResolver(fetcher)

    for stage in run.stages:
        if stage.spec != stage_spec_path(run, stage.stage_id):
            raise VerificationError(
                f"stage {stage.stage_id!r} spec is outside its canonical run path"
            )

        stage_reference = stage.resolve(run_spec_reference.stored_at)
        spec = records.resolve(
            stage_reference,
            load_stage_document,
            f"stage {stage.stage_id!r} file is not a valid stage spec",
        )

        plan_reader = getattr(fetcher, "read_plan_source", None)
        if plan_reader is not None:
            for artifact_name, artifact in spec.outputs.items():
                loader = artifact.loader
                if loader is None:
                    continue
                try:
                    loader_raw = plan_reader(_source_file(run, loader.path))
                    verify_artifact_loader_bytes(loader, loader_raw)
                except ArtifactLoaderError as exc:
                    raise VerificationError(
                        f"loader of artifact {artifact_name!r} in stage "
                        f"{stage.stage_id!r} failed source verification"
                    ) from exc

        if isinstance(spec, DownloadApplication):
            _verify_http_dependencies(run, spec, fetcher=fetcher)

        if isinstance(spec, ComputationApplication):
            verify_stage_source(
                run, stage.stage_id, spec.implementation, fetcher=fetcher
            )

        artifact_root = f"{run_root(run)}/artifacts/"
        for artifact_name, artifact in spec.outputs.items():
            if not str(artifact.path).startswith(artifact_root):
                raise VerificationError(
                    f"artifact {artifact_name!r} of stage {stage.stage_id!r} "
                    "is outside the canonical run artifact root"
                )

        if isinstance(spec, ComputationApplication):
            materialized_paths = {
                "implementation": spec.implementation.path,
                **{
                    f"artifact {name!r}": artifact.path
                    for name, artifact in spec.outputs.items()
                },
                **{
                    f"stored input {name!r}": value.path
                    for name, value in spec.inputs.items()
                    if isinstance(value, StoredInputRef)
                },
            }
            for input_name, input_ref in spec.inputs.items():
                if not isinstance(input_ref, StageArtifactRef):
                    continue
                if input_ref.stage_id not in loaded_stages:
                    raise VerificationError(
                        f"future input {input_name!r} of stage {stage.stage_id!r} "
                        "must name an earlier stage"
                    )
                producer_artifact = future_output(input_ref, loaded_stages)
                if producer_artifact is None:
                    raise VerificationError(
                        f"future input {input_name!r} of stage {stage.stage_id!r} "
                        f"selects undeclared artifact {input_ref.artifact_name!r}"
                    )
                materialized_paths[f"future input {input_name!r}"] = (
                    producer_artifact.path
                )
            try:
                validate_disjoint_paths(materialized_paths)
            except ValueError as exc:
                raise VerificationError(f"stage {stage.stage_id!r} {exc}") from exc

        loaded_stages[stage.stage_id] = spec

    return loaded_stages


def verify_run_plan(
    reference: PlanFile,
    *,
    fetcher: StorageFetcher | None = None,
    records: storage.RecordResolver | None = None,
) -> VerifiedRunPlan:
    """Retrieve and verify every record constituting a frozen run plan."""
    records = records or storage.RecordResolver(fetcher)
    run = verify_run_spec(reference, fetcher=fetcher, records=records)
    experiment, variant = verify_experiment_and_variant(
        run,
        plan=reference,
        records=records,
    )
    benchmark = verify_benchmark_spec(
        run,
        plan=reference,
        records=records,
    )
    stages = verify_stage_plan(run, reference, fetcher=fetcher, records=records)
    plan_reader = getattr(fetcher, "read_plan_source", None)
    if plan_reader is not None:
        plan_reader(run.env.lockfile)
        for stage in stages.values():
            if stage.env is not None:
                plan_reader(stage.env.lockfile)
    verify_run_plan_relationships(
        run,
        experiment,
        variant,
        benchmark,
        stages,
    )
    verify_config_type_references(run, stages, fetcher=fetcher)
    return VerifiedRunPlan(
        run=run,
        reference=reference,
        experiment=experiment,
        variant=variant,
        benchmark=benchmark,
        stages=stages,
    )
