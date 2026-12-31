"""Classify every test module by validation cost and owned domain."""

import json
from collections.abc import Callable, Generator
from pathlib import Path

import pytest

from tests.sharding import parse_shard, shard_nodeids
from viper import _offload
from viper._metric_records import stage_results

TIER_BY_MODULE = {
    "test_cloud_discovery": "contract",
    "test_git_proof": "contract",
    "test_offload_cleanup": "contract",
    "test_regional_handoff": "contract",
    "test_gcp_hf_migration": "contract",
    "test_background_publication": "contract",
    "test_offload_workflow": "contract",
    "test_offload_recovery": "contract",
    "test_managed_file_access": "contract",
    "test_artifact_retention": "contract",
    "test_artifact_storage": "contract",
    "test_shared_storage": "contract",
    "test_storage_readers": "contract",
    "test_store_records": "contract",
    "test_storage_registry": "contract",
    "test_storage_inventory": "contract",
    "test_offload": "contract",
    "test_autocast_weight_updates": "unit",
    "test_journals": "contract",
    "test_markdown_math": "unit",
    "test_mcp_transport": "integration",
    "test_api": "contract",
    "test_api_json": "unit",
    "test_artifact_validation": "contract",
    "test_entity_resolution": "integration",
    "test_lean_replay": "integration",
    "test_metric_signature": "integration",
    "test_historical_metric_signature": "unit",
    "test_bound_measurement": "integration",
    "test_diagnostic_imports": "integration",
    "test_diagnostic_visualization": "integration",
    "test_probe_session": "integration",
    "test_bound_verification": "integration",
    "test_portable_batch": "integration",
    "test_portable_sharing": "integration",
    "test_portable_columns": "unit",
    "test_portable_device_bounds": "unit",
    "test_portable_vector_planes": "unit",
    "test_portable_exact_columns": "unit",
    "test_portable_adaptive_precision": "unit",
    "test_portable_parameters": "unit",
    "test_portable_planning": "integration",
    "test_portable_gram": "integration",
    "test_portable_radix": "integration",
    "test_packed_diagnostics": "integration",
    "test_portable_bank": "integration",
    "test_portable_resident": "integration",
    "test_portable_compact": "integration",
    "test_portable_reuse": "integration",
    "test_portable_prepared": "integration",
    "test_portable_scheduling": "integration",
    "test_portable_sharing_replay": "integration",
    "test_portable_ontology_routing": "contract",
    "test_portable_retention": "integration",
    "test_portable_scientific": "integration",
    "test_portable_graph_trace": "integration",
    "test_portable_result_artifact": "integration",
    "test_portable_metric_reuse": "integration",
    "test_portable_sharing_reference": "integration",
    "test_portable_uses": "integration",
    "test_portable_projection": "integration",
    "test_portable_cosine": "integration",
    "test_portable_verification": "integration",
    "test_portable_rational": "integration",
    "test_portable_scalar_inputs": "integration",
    "test_portable_independent_verification": "integration",
    "test_portable_rational_replay": "integration",
    "test_portable_tree": "integration",
    "test_portable_numpy_frontend": "integration",
    "test_portable_torch_frontend": "integration",
    "test_portable_jax_frontend": "integration",
    "test_portable_frontend_parity": "integration",
    "test_array_primitives": "integration",
    "test_portable_source_validation": "integration",
    "test_portable_correspondence": "integration",
    "test_portable_capture": "integration",
    "test_portable_reductions": "integration",
    "test_portable_selection": "integration",
    "test_portable_coordinates": "integration",
    "test_portable_plan": "integration",
    "test_portable_metric_api": "integration",
    "test_metric_stage_public": "integration",
    "test_rational_frontend": "integration",
    "test_paper": "integration",
    "test_portable_routing": "integration",
    "test_portable_expression": "contract",
    "test_authoring": "contract",
    "test_factor_configs": "integration",
    "test_benchmark_execution": "contract",
    "test_benchmark_selection": "contract",
    "test_cli": "integration",
    "test_cli_render": "unit",
    "test_cloud_service": "contract",
    "test_cloud_execution": "contract",
    "test_documentation": "contract",
    "test_documentation_commands": "integration",
    "test_documentation_shell": "contract",
    "test_documentation_workflows": "integration",
    "test_documentation_reference": "integration",
    "test_distribution_contents": "release",
    "test_execution_acceptance": "integration",
    "test_generated_project_acceptance": "release",
    "test_gcs_storage": "contract",
    "test_http_retrieval": "contract",
    "test_impact_graph_build": "unit",
    "test_impacted_test_selection": "unit",
    "test_test_impact": "unit",
    "test_unittest_test_selection": "unit",
    "test_inspection": "contract",
    "test_live_process_startup": "integration",
    "test_storage": "unit",
    "test_callable_metrics": "contract",
    "test_direct_metric_inputs": "contract",
    "test_metric_interface": "contract",
    "test_metric_batch": "integration",
    "test_metric_provenance": "integration",
    "test_output_contract": "contract",
    "test_output_paths": "contract",
    "test_diagnostic_stage": "contract",
    "test_runtime_boundary": "contract",
    "test_runtime": "unit",
    "test_config_validation": "contract",
    "test_prior_run_inputs": "contract",
    "test_saved_artifacts": "contract",
    "test_preflight": "contract",
    "test_process_startup": "unit",
    "test_pb10_runtime_regressions": "integration",
    "test_project_init": "contract",
    "test_protocol": "contract",
    "test_public_api": "contract",
    "test_readme_workflow": "integration",
    "test_release_tools": "unit",
    "test_resume": "integration",
    "test_run_execution": "integration",
    "test_external_run": "unit",
    "test_execution_signals": "integration",
    "test_export": "integration",
    "test_execution_policy_controls": "integration",
    "test_execution_policy_acceptance": "integration",
    "test_stage_invocation": "contract",
    "test_stage_provenance": "integration",
    "test_stage_file_access": "unit",
    "test_validation_architecture": "contract",
    "test_verification": "contract",
    "test_verification_acceptance": "integration",
    "test_worker": "integration",
    "test_workflow_documentation": "contract",
}

DOMAIN_BY_MODULE = {
    "test_cloud_discovery": "domain_storage",
    "test_git_proof": "domain_storage",
    "test_offload_cleanup": "domain_storage",
    "test_regional_handoff": "domain_storage",
    "test_gcp_hf_migration": "domain_storage",
    "test_background_publication": "domain_storage",
    "test_offload_workflow": "domain_execution",
    "test_offload_recovery": "domain_storage",
    "test_managed_file_access": "domain_execution",
    "test_artifact_retention": "domain_storage",
    "test_artifact_storage": "domain_storage",
    "test_shared_storage": "domain_storage",
    "test_storage_readers": "domain_storage",
    "test_store_records": "domain_storage",
    "test_storage_registry": "domain_storage",
    "test_storage_inventory": "domain_storage",
    "test_offload": "domain_storage",
    "test_autocast_weight_updates": "domain_execution",
    "test_journals": "domain_verification",
    "test_markdown_math": "domain_verification",
    "test_mcp_transport": "domain_application",
    "test_api": "domain_application",
    "test_api_json": "domain_application",
    "test_artifact_validation": "domain_artifacts",
    "test_entity_resolution": "domain_artifacts",
    "test_lean_replay": "domain_verification",
    "test_metric_signature": "domain_artifacts",
    "test_historical_metric_signature": "domain_artifacts",
    "test_bound_measurement": "domain_artifacts",
    "test_diagnostic_imports": "domain_metrics",
    "test_diagnostic_visualization": "domain_metrics",
    "test_probe_session": "domain_verification",
    "test_bound_verification": "domain_artifacts",
    "test_portable_batch": "domain_artifacts",
    "test_portable_sharing": "domain_artifacts",
    "test_portable_columns": "domain_artifacts",
    "test_portable_device_bounds": "domain_artifacts",
    "test_portable_vector_planes": "domain_artifacts",
    "test_portable_exact_columns": "domain_artifacts",
    "test_portable_adaptive_precision": "domain_artifacts",
    "test_portable_parameters": "domain_artifacts",
    "test_portable_planning": "domain_artifacts",
    "test_portable_gram": "domain_artifacts",
    "test_portable_radix": "domain_artifacts",
    "test_packed_diagnostics": "domain_artifacts",
    "test_portable_bank": "domain_artifacts",
    "test_portable_resident": "domain_artifacts",
    "test_portable_compact": "domain_artifacts",
    "test_portable_reuse": "domain_artifacts",
    "test_portable_prepared": "domain_artifacts",
    "test_portable_scheduling": "domain_artifacts",
    "test_portable_sharing_replay": "domain_artifacts",
    "test_portable_ontology_routing": "domain_artifacts",
    "test_portable_retention": "domain_artifacts",
    "test_portable_scientific": "domain_artifacts",
    "test_portable_graph_trace": "domain_artifacts",
    "test_portable_result_artifact": "domain_artifacts",
    "test_portable_metric_reuse": "domain_artifacts",
    "test_portable_sharing_reference": "domain_artifacts",
    "test_portable_uses": "domain_artifacts",
    "test_portable_projection": "domain_artifacts",
    "test_portable_cosine": "domain_artifacts",
    "test_portable_verification": "domain_artifacts",
    "test_portable_rational": "domain_artifacts",
    "test_portable_scalar_inputs": "domain_artifacts",
    "test_portable_independent_verification": "domain_artifacts",
    "test_portable_rational_replay": "domain_artifacts",
    "test_portable_tree": "domain_artifacts",
    "test_portable_numpy_frontend": "domain_artifacts",
    "test_portable_torch_frontend": "domain_artifacts",
    "test_portable_jax_frontend": "domain_artifacts",
    "test_portable_frontend_parity": "domain_artifacts",
    "test_array_primitives": "domain_artifacts",
    "test_portable_source_validation": "domain_artifacts",
    "test_portable_correspondence": "domain_artifacts",
    "test_portable_capture": "domain_artifacts",
    "test_portable_reductions": "domain_artifacts",
    "test_portable_selection": "domain_artifacts",
    "test_portable_coordinates": "domain_artifacts",
    "test_portable_plan": "domain_artifacts",
    "test_portable_metric_api": "domain_metrics",
    "test_metric_stage_public": "domain_metrics",
    "test_rational_frontend": "domain_metrics",
    "test_paper": "domain_metrics",
    "test_portable_routing": "domain_metrics",
    "test_portable_expression": "domain_authoring",
    "test_authoring": "domain_authoring",
    "test_factor_configs": "domain_authoring",
    "test_benchmark_execution": "domain_execution",
    "test_benchmark_selection": "domain_execution",
    "test_cli": "domain_application",
    "test_cli_render": "domain_application",
    "test_cloud_service": "domain_storage",
    "test_cloud_execution": "domain_execution",
    "test_documentation": "domain_protocol",
    "test_documentation_commands": "domain_application",
    "test_documentation_shell": "domain_application",
    "test_documentation_workflows": "domain_application",
    "test_documentation_reference": "domain_application",
    "test_distribution_contents": "domain_release",
    "test_execution_acceptance": "domain_execution",
    "test_execution_policy_controls": "domain_execution",
    "test_execution_policy_acceptance": "domain_execution",
    "test_generated_project_acceptance": "domain_release",
    "test_gcs_storage": "domain_storage",
    "test_http_retrieval": "domain_http",
    "test_impact_graph_build": "domain_protocol",
    "test_impacted_test_selection": "domain_protocol",
    "test_test_impact": "domain_protocol",
    "test_unittest_test_selection": "domain_protocol",
    "test_inspection": "domain_verification",
    "test_live_process_startup": "domain_execution",
    "test_storage": "domain_storage",
    "test_callable_metrics": "domain_metrics",
    "test_direct_metric_inputs": "domain_metrics",
    "test_metric_interface": "domain_metrics",
    "test_metric_batch": "domain_metrics",
    "test_metric_provenance": "domain_metrics",
    "test_output_contract": "domain_authoring",
    "test_output_paths": "domain_storage",
    "test_diagnostic_stage": "domain_authoring",
    "test_runtime_boundary": "domain_execution",
    "test_runtime": "domain_execution",
    "test_config_validation": "domain_parameters",
    "test_prior_run_inputs": "domain_authoring",
    "test_saved_artifacts": "domain_authoring",
    "test_preflight": "domain_verification",
    "test_process_startup": "domain_execution",
    "test_pb10_runtime_regressions": "domain_execution",
    "test_project_init": "domain_application",
    "test_protocol": "domain_protocol",
    "test_public_api": "domain_application",
    "test_readme_workflow": "domain_application",
    "test_release_tools": "domain_release",
    "test_resume": "domain_execution",
    "test_run_execution": "domain_execution",
    "test_external_run": "domain_execution",
    "test_execution_signals": "domain_execution",
    "test_export": "domain_execution",
    "test_stage_invocation": "domain_execution",
    "test_stage_provenance": "domain_verification",
    "test_stage_file_access": "domain_execution",
    "test_validation_architecture": "domain_protocol",
    "test_verification": "domain_verification",
    "test_verification_acceptance": "domain_verification",
    "test_worker": "domain_execution",
    "test_workflow_documentation": "domain_release",
}

if TIER_BY_MODULE.keys() != DOMAIN_BY_MODULE.keys():
    raise RuntimeError("test tier and domain manifests must contain the same modules")


def pytest_addoption(parser: pytest.Parser) -> None:
    """Expose optional disjoint test shards without changing ordinary gates."""
    parser.addoption("--viper-shard", type=parse_shard, default=None)
    parser.addoption("--viper-shard-manifest", type=Path, default=None)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> Generator[None, object, object]:
    """Classify tests, then shard the collection after pytest marker selection."""
    for item in items:
        module = Path(str(item.path)).stem
        if not module.startswith("test_"):
            continue

        try:
            tier = TIER_BY_MODULE[module]
            domain = DOMAIN_BY_MODULE[module]
        except KeyError as error:
            raise pytest.UsageError(
                f"{module}.py needs one tier and one domain in tests/conftest.py"
            ) from error

        item.add_marker(getattr(pytest.mark, tier))
        item.add_marker(getattr(pytest.mark, domain))

    result = yield
    shard = config.getoption("viper_shard")
    manifest = config.getoption("viper_shard_manifest")
    if shard is None:
        if manifest is not None:
            raise pytest.UsageError("--viper-shard-manifest requires --viper-shard")
        return result
    index, count = shard
    collected = sorted(item.nodeid for item in items)
    selected = shard_nodeids(collected, index, count)
    kept = [item for item in items if item.nodeid in selected]
    deselected = [item for item in items if item.nodeid not in selected]
    config.hook.pytest_deselected(items=deselected)
    items[:] = kept
    if manifest is not None:
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(
            json.dumps(
                {
                    "index": index,
                    "count": count,
                    "collected": collected,
                    "selected": sorted(selected),
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    return result


@pytest.fixture(autouse=True)
def publication_worker_start(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Keep CPU tests from launching unconfigured real cloud transfers.

    Tests that exercise detached launching receive the real starter explicitly;
    queue behavior tests drain the worker with their own verified fake provider.
    """
    original = _offload.start_publication_worker
    monkeypatch.setattr(
        _offload, "start_publication_worker", lambda *args, **kwargs: None
    )
    return original


@pytest.fixture
def metric_workspace(tmp_path_factory: pytest.TempPathFactory) -> Generator[None]:
    """Give direct handle tests the same publication scope as a stage worker."""
    with stage_results(tmp_path_factory.mktemp("stage-metrics")):
        yield
