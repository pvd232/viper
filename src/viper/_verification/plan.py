"""Verify a frozen run plan and every selected source-bound specification."""

from __future__ import annotations

import ast
import hashlib
import inspect
from collections.abc import Mapping
from pathlib import Path

import yaml

from .. import keys
from .._config.validation import ConfigValidationError, verify_config_type_bytes
from .._schema import RelPath, repo_file_paths_overlap
from ..artifact_loaders import ArtifactLoaderError, verify_artifact_loader_bytes
from ..benchmark import BenchmarkSpec
from ..config import Config, ConfigTypeRef
from ..evidence import StorageFetcher, VerificationError, VerifiedRunPlan
from ..experiments import ExperimentSpec, VariantSpec, stage_config_sha256
from ..http import WorkspaceHttpImplementationSpec
from ..ids import InputName, StageId
from ..inputs import (
    ExternalInputRef,
    FutureInputRef,
    StoredInputRef,
    pointer_location_matches,
)
from ..metrics import is_recomputed_metric
from ..outputs import OutputSpec
from ..references import (
    GitFileRef,
    ResolvedArtifactPointerRef,
    RunPlanRef,
    StorageModel,
    storage_file,
)
from ..roles import DataRole
from ..runs import RunPlan, RunResult
from ..serialization import load_stage_document, parse_yaml_bytes
from ..stages import (
    BuildApplication,
    ComputationApplication,
    DiagnosticApplication,
    DownloadApplication,
    EmbedApplication,
    EvalApplication,
    StageApplication,
    StageDefinitionError,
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
    DataRole.VALIDATION: 1,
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
        tree = ast.parse(raw, filename=reference.path)
    except (KeyError, OSError, SyntaxError, ConfigValidationError) as exc:
        raise VerificationError(f"{label} failed source verification") from exc
    if not any(
        isinstance(node, ast.ClassDef) and node.name == reference.symbol
        for node in tree.body
    ):
        raise VerificationError(f"{label} must define {reference.symbol}")


def _verify_http_dependencies(
    run: RunPlan,
    spec: DownloadApplication,
    *,
    fetcher: StorageFetcher | None,
) -> None:
    """Verify every frozen source and host payload of a workspace HTTP stage."""
    if not isinstance(spec.http, WorkspaceHttpImplementationSpec):
        return
    plan_reader = getattr(fetcher, "read_plan_source", None)
    if plan_reader is None:
        return
    http = spec.http
    implementation_raw = plan_reader(_source_file(run, http.implementation.path))
    if (
        len(implementation_raw) != http.implementation.bytes
        or hashlib.sha256(implementation_raw).hexdigest() != http.implementation.sha256
    ):
        raise VerificationError(
            f"HTTP implementation {http.id!r} failed source verification"
        )
    try:
        implementation_tree = ast.parse(
            implementation_raw,
            filename=http.implementation.path,
        )
    except SyntaxError as exc:
        raise VerificationError(
            f"HTTP implementation {http.id!r} is not valid Python"
        ) from exc
    if not any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == http.implementation.symbol
        for node in implementation_tree.body
    ):
        raise VerificationError(
            f"HTTP implementation {http.id!r} must define {http.implementation.symbol}"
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
        if (
            len(raw) != executable.bytes
            or hashlib.sha256(raw).hexdigest() != executable.sha256
        ):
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
            if _DATA_ROLE_RANK[role] > _DATA_ROLE_RANK[DataRole.VALIDATION]
        }
        if restricted:
            names = ", ".join(sorted(restricted))
            raise VerificationError(
                f"training stage {stage_id!r} cannot consume evaluation or "
                f"benchmark inputs: {names}"
            )

    if isinstance(stage, EvalApplication):
        model_role = input_roles[keys.Eval.MODEL]
        if _DATA_ROLE_RANK[model_role] > _DATA_ROLE_RANK[DataRole.VALIDATION]:
            raise VerificationError(
                f"evaluation stage {stage_id!r} model must have training "
                "or validation data_role"
            )

        dataset_input = stage.inputs[keys.Eval.TEST]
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
    input_ref: FutureInputRef,
    earlier_stages: Mapping[StageId, StageApplication],
) -> OutputSpec | None:
    """Select only a declared output of an earlier stage."""
    producer = earlier_stages.get(input_ref.producer_stage_id)
    if producer is None or input_ref.name not in producer.outputs.keys():
        return None
    return producer.outputs[input_ref.name]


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

        producer = prior_stages.get(input_ref.producer_stage_id)
        if producer is None:
            raise VerificationError(
                f"future input {input_name!r} of stage {stage_id!r} must select "
                "an earlier stage"
            )
        if isinstance(producer, DiagnosticApplication):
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
    resolved_run: RunResult,
    *,
    fetcher: StorageFetcher | None = None,
    records: storage.RecordResolver | None = None,
) -> RunPlan:
    """Retrieve and verify the RunPlan governing a resolved run."""
    file_run = (records or storage.RecordResolver(fetcher)).resolve(
        resolved_run.spec,
        RunPlan.model_validate,
        "resolved run spec is not a valid RunPlan",
    )

    expected_path = f"{run_root(file_run)}/spec.yaml"
    if resolved_run.spec.stored_at.path != expected_path:
        raise VerificationError(
            "resolved run spec reference is outside the canonical run path"
        )
    if (
        isinstance(resolved_run.spec.stored_at, GitFileRef)
        and resolved_run.spec.stored_at.repository != file_run.source.repository
    ):
        raise VerificationError(
            "resolved run spec and source snapshot must use one Git repository"
        )

    return file_run


def verify_experiment_and_variant(
    run: RunPlan,
    *,
    plan: RunPlanRef | None = None,
    fetcher: StorageFetcher | None = None,
) -> tuple[ExperimentSpec, VariantSpec]:
    """Load and verify the experiment and variant selected by a run."""
    retrieve = storage.fetch_storage_bytes if fetcher is None else fetcher

    experiment_path = experiment_spec_path(run.experiment_id)
    variant_path = variant_spec_path(run.experiment_id, run.variant_id)
    if plan is None:
        experiment_location: StorageModel = GitFileRef(
            repository=run.source.repository,
            commit=run.source.commit,
            path=experiment_path,
        )
        variant_location: StorageModel = GitFileRef(
            repository=run.source.repository,
            commit=run.source.commit,
            path=variant_path,
        )
    else:
        experiment_location = storage_file(plan.stored_at, experiment_path)
        variant_location = storage_file(plan.stored_at, variant_path)

    try:
        experiment = ExperimentSpec.model_validate(
            parse_yaml_bytes(retrieve(experiment_location))
        )
    except (yaml.YAMLError, ValueError) as exc:
        raise VerificationError(
            "experiment file is not a valid ExperimentSpec document"
        ) from exc

    try:
        variant = VariantSpec.model_validate(
            parse_yaml_bytes(retrieve(variant_location))
        )
    except (yaml.YAMLError, ValueError) as exc:
        raise VerificationError(
            "variant file is not a valid VariantSpec document"
        ) from exc

    for metric in experiment.metrics:
        implementation = metric.implementation
        metric_raw = retrieve(_source_file(run, implementation.path))
        if len(metric_raw) != implementation.bytes:
            raise VerificationError("metric implementation byte count differs")
        if hashlib.sha256(metric_raw).hexdigest() != implementation.sha256:
            raise VerificationError("metric implementation SHA-256 differs")
        try:
            metric_tree = ast.parse(metric_raw, filename=implementation.path)
        except SyntaxError as exc:
            raise VerificationError(
                f"metric {metric.metric_id!r} implementation is not valid Python"
            ) from exc
        permitted_nodes: tuple[type[ast.AST], ...] = (
            (ast.ClassDef,)
            if metric.mode == "stateful"
            else (ast.FunctionDef, ast.AsyncFunctionDef)
        )
        if not any(
            isinstance(node, permitted_nodes)
            and getattr(node, "name", None) == implementation.symbol
            for node in metric_tree.body
        ):
            raise VerificationError(
                f"metric {metric.metric_id!r} implementation must define "
                f"{implementation.symbol}"
            )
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

    replicates = {
        replicate.replicate_id: replicate for replicate in experiment.replicates
    }
    if run.replicate_id not in replicates:
        raise VerificationError("run replicate is not declared by the experiment")

    if run.seed != replicates[run.replicate_id].seed:
        raise VerificationError("run seed does not match the experiment replicate")

    return experiment, variant


def verify_benchmark_spec(
    run: RunPlan,
    *,
    plan: RunPlanRef | None = None,
    fetcher: StorageFetcher | None = None,
) -> BenchmarkSpec | None:
    """Load the benchmark selected by a run, when one is selected."""
    if run.benchmark_id is None:
        return None

    retrieve = storage.fetch_storage_bytes if fetcher is None else fetcher
    path = benchmark_spec_path(run.benchmark_id)
    location: StorageModel
    if plan is None:
        location = GitFileRef(
            repository=run.source.repository,
            commit=run.source.commit,
            path=path,
        )
    else:
        location = storage_file(plan.stored_at, path)
    try:
        benchmark = BenchmarkSpec.model_validate(parse_yaml_bytes(retrieve(location)))
    except (yaml.YAMLError, ValueError) as exc:
        raise VerificationError(
            "benchmark file is not a valid BenchmarkSpec document"
        ) from exc

    if benchmark.benchmark_id != run.benchmark_id:
        raise VerificationError("run and benchmark IDs do not match")
    return benchmark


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
            location.repository != run.source.repository
            or location.commit != run.source.commit
        ):
            raise VerificationError(f"{label} must belong to the run source snapshot")

    require_source_snapshot(run.env.lockfile, "shared lockfile")

    for stage_id, stage in stages.items():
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
        stage_id: stage_config_sha256(stage.kind, stage.config)
        for stage_id, stage in stages.items()
        if isinstance(
            stage,
            (
                BuildApplication,
                EmbedApplication,
                DiagnosticApplication,
                TrainApplication,
                EvalApplication,
            ),
        )
    }
    if set(variant.config_digests) != set(configs):
        raise VerificationError(
            "variant config digests must match all computation stages"
        )
    for stage_id, digest in configs.items():
        if variant.config_digests[stage_id] != digest:
            raise VerificationError(f"variant config does not match stage {stage_id!r}")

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
        dataset_input = eval.inputs[keys.Eval.TEST]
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

    for stage_id, stage in stages.items():
        if (
            isinstance(stage, ComputationApplication)
            and stage.file_access != "declared"
        ):
            raise VerificationError(
                f"benchmark stage {stage_id!r} requires file_access='declared'"
            )

    if len(eval_stages) != 1:
        raise VerificationError("benchmark runs require exactly one eval stage")

    eval = eval_stages[0]
    model_input = eval.inputs[keys.Eval.MODEL]
    if not isinstance(model_input, FutureInputRef):
        raise VerificationError("benchmark eval model must select the run estimator")
    if (
        model_input.producer_stage_id != run.estimator.stage_id
        or model_input.name != run.estimator.artifact_name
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
    dataset_input = eval.inputs[keys.Eval.TEST]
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


def _benchmark_pointer_matches(
    declared: StoredInputRef, expected: ResolvedArtifactPointerRef
) -> bool:
    """Check exact resolved pointer identity or the pinned legacy address."""
    if isinstance(declared.pointer, ResolvedArtifactPointerRef):
        return declared.pointer == expected
    return pointer_location_matches(declared.pointer, expected.stored_at)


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


def verify_stage_plan(
    run: RunPlan,
    run_spec_reference: RunPlanRef,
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
            implementation = spec.implementation
            try:
                retrieve = storage.fetch_storage_bytes if fetcher is None else fetcher
                implementation_raw = retrieve(_source_file(run, implementation.path))
                verify_stage_implementation_bytes(implementation, implementation_raw)
                implementation_tree = ast.parse(
                    implementation_raw,
                    filename=implementation.path,
                )
            except (KeyError, OSError, SyntaxError, StageDefinitionError) as exc:
                raise VerificationError(
                    f"implementation of stage {stage.stage_id!r} "
                    "failed source verification"
                ) from exc
            if not any(
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == implementation.symbol
                for node in implementation_tree.body
            ):
                raise VerificationError(
                    f"implementation of stage {stage.stage_id!r} must define "
                    f"top-level callable {implementation.symbol!r}"
                )

        artifact_root = f"{run_root(run)}/artifacts/"
        for artifact_name, artifact in spec.outputs.items():
            if not str(artifact.path).startswith(artifact_root):
                raise VerificationError(
                    f"artifact {artifact_name!r} of stage {stage.stage_id!r} "
                    "is outside the canonical run artifact root"
                )

        if isinstance(spec, ComputationApplication):
            for input_name, input_ref in spec.inputs.items():
                if isinstance(
                    input_ref, StoredInputRef
                ) and not input_ref.path.startswith("inputs/"):
                    raise VerificationError(
                        f"stored input {input_name!r} of stage "
                        f"{stage.stage_id!r} is outside inputs"
                    )

        if isinstance(spec, ComputationApplication):
            stored_inputs = tuple(
                input_ref
                for input_ref in spec.inputs.values()
                if isinstance(input_ref, StoredInputRef)
            )
            future_materialization_paths: dict[RelPath, InputName] = {}

            for input_name, input_ref in spec.inputs.items():
                if not isinstance(input_ref, FutureInputRef):
                    continue

                producer_stage_id = input_ref.producer_stage_id
                if producer_stage_id not in loaded_stages:
                    raise VerificationError(
                        f"future input {input_name!r} of stage {stage.stage_id!r} "
                        "must name an earlier stage"
                    )

                producer_artifact = future_output(input_ref, loaded_stages)
                if producer_artifact is None:
                    raise VerificationError(
                        f"future input {input_name!r} of stage {stage.stage_id!r} "
                        f"selects undeclared artifact "
                        f"{input_ref.name!r}"
                    )

                producer_path = producer_artifact.path

                for (
                    previous_path,
                    previous_name,
                ) in future_materialization_paths.items():
                    if repo_file_paths_overlap(producer_path, previous_path):
                        raise VerificationError(
                            f"future input paths for {previous_name!r} and "
                            f"{input_name!r} of stage {stage.stage_id!r} collide"
                        )
                future_materialization_paths[producer_path] = input_name

                if repo_file_paths_overlap(producer_path, spec.implementation.path):
                    raise VerificationError(
                        f"future input {input_name!r} path collides with the "
                        f"implementation of stage {stage.stage_id!r}"
                    )

                for artifact_name, artifact in spec.outputs.items():
                    if repo_file_paths_overlap(producer_path, artifact.path):
                        raise VerificationError(
                            f"future input {input_name!r} path collides with "
                            f"artifact {artifact_name!r} of stage "
                            f"{stage.stage_id!r}"
                        )

                for stored_input in stored_inputs:
                    if repo_file_paths_overlap(producer_path, stored_input.path):
                        raise VerificationError(
                            f"future input {input_name!r} path collides with a "
                            f"stored input of stage {stage.stage_id!r}"
                        )

            _verify_stage_data_roles(stage.stage_id, spec, loaded_stages)

        loaded_stages[stage.stage_id] = spec

    return loaded_stages


def verify_run_plan(
    resolved_run: RunResult,
    *,
    fetcher: StorageFetcher | None = None,
    records: storage.RecordResolver | None = None,
) -> VerifiedRunPlan:
    """Retrieve and verify every record constituting a frozen run plan."""
    records = records or storage.RecordResolver(fetcher)
    run = verify_run_spec(resolved_run, fetcher=fetcher, records=records)
    experiment, variant = verify_experiment_and_variant(
        run,
        plan=resolved_run.spec,
        fetcher=fetcher,
    )
    benchmark = verify_benchmark_spec(
        run,
        plan=resolved_run.spec,
        fetcher=fetcher,
    )
    stages = verify_stage_plan(run, resolved_run.spec, fetcher=fetcher, records=records)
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
        reference=resolved_run.spec,
        experiment=experiment,
        variant=variant,
        benchmark=benchmark,
        stages=stages,
    )


def verify_stage_objectives(
    stages: Mapping[StageId, StageApplication],
    experiment: ExperimentSpec,
) -> None:
    """Match every stage objective with one selected metric of an allowed mode."""
    metrics = {metric.metric_id: metric for metric in experiment.metrics}
    for stage_id, stage in stages.items():
        objective = getattr(stage, "objective", None)
        if objective is None:
            continue
        if objective.metric_id not in stage.metric_ids:
            raise VerificationError(
                f"objective of stage {stage_id!r} is absent from metric IDs"
            )
        metric = metrics.get(objective.metric_id)
        if metric is None:
            raise VerificationError(
                f"objective of stage {stage_id!r} is absent from the experiment"
            )
        if isinstance(stage, TrainApplication) and is_recomputed_metric(metric):
            raise VerificationError(
                "training objectives require stage-recorded metrics"
            )
        if isinstance(stage, EvalApplication) and not is_recomputed_metric(metric):
            raise VerificationError("evaluation objectives require recomputed metrics")
