"""Tests for the documented source and installed-package import inventory."""

from __future__ import annotations

import ast
from importlib import resources
from importlib.util import resolve_name
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

import viper
import viper.api as api
import viper.artifact_loaders as artifact_loaders
import viper.artifact_values as artifact_values
import viper.artifacts as artifacts
import viper.authoring as authoring
import viper.benchmark as benchmark
import viper.catalog as catalog
import viper.cli as cli
import viper.cloud as cloud
import viper.config as config
import viper.execution as execution
import viper.execution.errors as execution_errors
import viper.execution.results as execution_results
import viper.experiments as experiments
import viper.gcs as gcs
import viper.http as http
import viper.huggingface as huggingface
import viper.ids as ids
import viper.inputs as inputs
import viper.inspection as inspection
import viper.journal as journal
import viper.journals as journals
import viper.keys as keys
import viper.knowledge as knowledge
import viper.mcp as mcp
import viper.metrics as metrics
import viper.outputs as outputs
import viper.preflight as preflight
import viper.randomness as randomness
import viper.references as references
import viper.repository as repository
import viper.restoration as restoration
import viper.resume as resume
import viper.retention as retention
import viper.reuse as reuse
import viper.roles as roles
import viper.runs as runs
import viper.runtime as runtime
import viper.serialization as serialization
import viper.stages as stages
import viper.storage as storage
import viper.test_impact as test_impact
import viper.verification as verification
import viper.worker as worker
import viper.workspace as workspace
from viper import evidence
from viper.execution.errors import BenchmarkExecutionError, RunError, RunExportError
from viper.execution.results import (
    BenchmarkExecutionResult,
    RunExecutionResult,
    RunExportResult,
)
from viper.stages import eval

PUBLIC_MODULES_BY_NAME = {
    module.__name__: module
    for module in (
        api,
        artifact_loaders,
        artifacts,
        artifact_values,
        authoring,
        benchmark,
        catalog,
        cli,
        cloud,
        config,
        evidence,
        execution,
        execution_errors,
        execution_results,
        experiments,
        gcs,
        http,
        huggingface,
        ids,
        inputs,
        inspection,
        journal,
        journals,
        keys,
        knowledge,
        mcp,
        metrics,
        outputs,
        preflight,
        repository,
        randomness,
        references,
        restoration,
        retention,
        resume,
        reuse,
        runs,
        roles,
        runtime,
        serialization,
        stages,
        storage,
        test_impact,
        verification,
        worker,
        workspace,
    )
}


def test_root_package_defines_no_forwarding_exports() -> None:
    """Require callers to import each public name from its defining module."""
    package_root = Path(viper.__file__)
    tree = ast.parse(package_root.read_text(encoding="utf-8"))

    assert ast.get_docstring(tree) == "VIPER package."
    assert len(tree.body) == 1


def test_artifact_namespace_owns_saved_artifact_selection() -> None:
    """Keep the consumer entry point separate from immutable value definitions."""
    assert artifacts.__all__ == ["artifact", "artifact_path", "artifact_reference"]
    assert artifacts.artifact.__module__ == "viper.artifacts"
    assert artifact_values.FileObject.__module__ == "viper.artifact_values"
    assert not hasattr(execution, "artifact")
    assert not hasattr(execution, "artifact_object")


def test_public_data_role_enum_has_canonical_values() -> None:
    """Expose only the scientific role vocabulary used by protocol records."""
    adapter = TypeAdapter(roles.DataRole)
    assert tuple(role.value for role in roles.DataRole) == (
        "train",
        "validation",
        "test",
        "benchmark",
    )
    assert adapter.validate_python("train") is roles.DataRole.TRAIN
    assert adapter.dump_json(roles.DataRole.TEST) == b'"test"'
    for retired in ("training", "eval", "evaluation", "custom"):
        with pytest.raises(ValidationError):
            adapter.validate_python(retired)


def test_execution_namespace_owns_only_operations() -> None:
    """Keep execution records and errors in their defining modules."""
    assert tuple(execution.__all__) == (
        "benchmark",
        "enroll",
        "export_run",
        "promote_run_to_cloud",
        "resolve_run_reference",
        "retry",
        "restore",
        "run",
        "run_many",
        "stage",
        "verify_run_bundle",
    )
    assert issubclass(BenchmarkExecutionError, RuntimeError)
    assert issubclass(RunError, RuntimeError)
    assert issubclass(RunExportError, RuntimeError)
    assert BenchmarkExecutionResult.__module__ == "viper.execution.results"
    assert RunExecutionResult.__module__ == "viper.execution.results"
    assert RunExportResult.__module__ == "viper.execution.results"
    assert callable(execution.run)
    assert callable(execution.retry)
    assert callable(execution.benchmark)
    assert callable(execution.promote_run_to_cloud)
    assert callable(execution.resolve_run_reference)
    assert callable(execution.restore)
    assert callable(execution.run_many)
    assert callable(execution.stage)
    assert callable(execution.export_run)
    assert callable(execution.verify_run_bundle)


def test_canonical_application_and_run_record_names() -> None:
    """Keep definitions, applications, run plans and results distinct."""
    assert issubclass(stages.DownloadApplication, stages.StageApplication)
    for application in (
        stages.BuildApplication,
        stages.EmbedApplication,
        stages.TrainApplication,
        stages.EvalApplication,
        stages.DiagnosticApplication,
    ):
        assert issubclass(application, stages.ComputationApplication)
    assert issubclass(stages.ComputationApplication, stages.StageApplication)
    assert issubclass(stages.ComputationResult, stages.StageResult)
    assert runs.RunResult is not RunExecutionResult
    assert runs.RunResult.model_fields["spec"].annotation is references.RunPlanRef
    assert not hasattr(runs, "RunSpec")
    assert not hasattr(runs, "ResolvedRun")
    assert not hasattr(stages, "StageSpec")
    assert not hasattr(stages, "Spec")


def test_stage_interface_names_its_context_and_operations() -> None:
    """Name the context's role explicitly and keep stage operations as verbs."""
    assert stages.StageContext.__module__ == "viper.stages"
    assert not hasattr(stages, "Context")
    assert tuple(
        operation.__name__ for operation in (stages.build, stages.embed, stages.train)
    ) == ("build", "embed", "train")
    assert stages.eval.__name__ == "eval"


def test_public_modules_export_only_local_definitions() -> None:
    """Reject a public ``__all__`` entry imported from another module."""
    package_root = Path(viper.__file__).parent
    for path in sorted(package_root.rglob("*.py")):
        relative = path.relative_to(package_root)
        if any(part.startswith("_") for part in relative.parts):
            continue
        module_name = ".".join(("viper", *relative.with_suffix("").parts))
        if module_name.endswith(".__init__"):
            module_name = module_name.removesuffix(".__init__")
        module = PUBLIC_MODULES_BY_NAME[module_name]
        tree = ast.parse(path.read_text(encoding="utf-8"))
        local_names = {
            node.name
            for node in tree.body
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for node in tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = (
                    node.targets if isinstance(node, ast.Assign) else (node.target,)
                )
                local_names.update(
                    target.id for target in targets if isinstance(target, ast.Name)
                )
        assert set(getattr(module, "__all__", ())) <= local_names, module_name


def test_api_exports_and_registries_are_complete() -> None:
    """Resolve every exported name and every declared API operation."""
    for name in api.__all__:
        assert getattr(api, name) is not None
    assert tuple(api.REQUEST_REGISTRY) == api.OPERATIONS
    assert tuple(api.HANDLER_REGISTRY) == api.OPERATIONS
    assert {"EnvDoctorRequest", "EnvDoctorSuccess", "env_doctor"} <= set(api.__all__)


def test_api_operations_are_locally_defined() -> None:
    """Require each registered API operation to be defined by viper.api."""
    assert tuple(api.HANDLER_REGISTRY) == api.OPERATIONS
    for operation in api.HANDLER_REGISTRY.values():
        assert operation.__module__ == "viper.api"
    package = Path(api.__file__).parent
    assert not package.joinpath("_api", "handlers.py").exists()


def test_verification_operations_depend_on_independent_evidence() -> None:
    """Keep verification operations separate from independent evidence records."""
    operations = (
        verification.verify_download_source_closure,
        verification.verify_run_result,
        verification.verify_promoted_artifact,
        verification.verify_stage_reuse,
        verification.verify_stored_input_selections,
        verification.verify_stored_inputs,
        verification.verify_attempt_future_inputs,
        verification.verify_benchmark_result,
    )
    models = (
        evidence.VerificationError,
        evidence.VerificationPolicy,
        evidence.VerifiedArtifact,
        evidence.VerifiedBenchmarkResult,
        evidence.VerifiedInput,
        evidence.VerifiedRunPlan,
        evidence.VerifiedRunResult,
        evidence.VerifiedSnapshotFile,
    )
    assert all(value.__module__ == "viper.verification" for value in operations)
    assert all(value.__module__ == "viper.evidence" for value in models)
    assert set(verification.__all__) == {
        "verify_download_source_closure",
        "verify_promoted_artifact",
        "verify_stored_input_selections",
        "verify_attempt_future_inputs",
        "verify_benchmark_result",
        "verify_stage_reuse",
        "verify_run_result",
        "verify_stored_inputs",
    }
    assert set(evidence.__all__) == {
        "VerificationError",
        "VerifiedInput",
        "VerifiedBenchmarkResult",
        "VerifiedRunPlan",
        "StorageFetcher",
        "VerificationPolicy",
        "VerifiedSnapshotFile",
        "VerifiedRunResult",
        "VerifiedArtifact",
    }
    package = Path(viper.__file__).parent
    assert package.joinpath("verification.py").is_file()
    assert not package.joinpath("verification").exists()


def test_config_categories_form_the_public_extension_namespace() -> None:
    """Expose one config base for each supported extension role."""
    assert tuple(config.__all__) == (
        "BuildConfig",
        "ConfigOwner",
        "ConfigTypeRef",
        "Config",
        "DiagnosticConfig",
        "EmbedConfig",
        "EvalConfig",
        "HttpConfig",
        "MetricConfig",
        "TrainConfig",
        "type_ref",
    )
    assert issubclass(config.TrainConfig, config.Config)


def test_installed_package_declares_inline_type_information() -> None:
    """Ship the PEP 561 marker beside VIPER's inline type annotations."""
    assert resources.files(viper).joinpath("py.typed").is_file()


def test_stage_api_uses_target_decorators_params_and_keys() -> None:
    """Expose the concise parameter, key, and evaluation vocabulary."""
    assert keys.Train.MODEL == "model"
    assert keys.Train.RESUME_STATE == "resume_state"
    assert keys.Eval.MODEL == "model"
    assert keys.Eval.TEST == "test"
    assert keys.Eval.PREDICTIONS == "predictions"
    assert issubclass(config.EvalConfig, config.Config)
    assert callable(eval)


def test_env_vocabulary_is_complete() -> None:
    """Expose only the concise environment protocol vocabulary."""
    assert runtime.PythonEnvSpec.__name__ == "PythonEnvSpec"
    assert runtime.EnvSpec is not None
    assert runtime.ResolvedEnv is not None
    assert runtime.PythonEnvironmentDiagnosis.__name__ == "PythonEnvironmentDiagnosis"
    assert runtime.PythonEnvironmentError.__name__ == "PythonEnvironmentError"
    assert callable(runtime.diagnose_python_env)
    assert callable(runtime.observe_python_env)
    assert not hasattr(runtime, "PythonEnvironmentSpec")
    assert not hasattr(runtime, "EnvironmentSpec")


def test_verification_dependencies_are_acyclic() -> None:
    """Reject direct or transitive imports back into the public verifier."""
    package = Path(viper.__file__).parent
    modules: dict[str, Path] = {}
    for path in package.rglob("*.py"):
        parts = path.relative_to(package.parent).with_suffix("").parts
        name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        modules[name] = path

    imports: dict[str, set[str]] = {}
    for name, path in modules.items():
        owner = name if path.name == "__init__.py" else name.rpartition(".")[0]
        dependencies: set[str] = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                dependencies.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                target = "." * node.level + (node.module or "")
                base = resolve_name(target, owner) if node.level else target
                dependencies.add(base)
                dependencies.update(f"{base}.{alias.name}" for alias in node.names)
        imports[name] = dependencies & modules.keys()

    def reachable(start: str) -> set[str]:
        """Follow module imports without executing package code."""
        seen: set[str] = set()
        pending = list(imports[start])
        while pending:
            current = pending.pop()
            if current not in seen:
                seen.add(current)
                pending.extend(imports[current] - seen)
        return seen

    assert "viper.verification" not in reachable("viper.verification")
    evidence_dependencies = reachable("viper.evidence")
    assert "viper.verification" not in evidence_dependencies
    assert not any(
        name.startswith("viper._verification") for name in evidence_dependencies
    )
