"""Expose VIPER API operations through the installed command."""

from __future__ import annotations

import argparse
import json
import re
import sys
from argparse import ArgumentParser
from pathlib import Path
from typing import Any, Literal, NoReturn

import viper._subprocess as subprocess

from .api import (
    APIModel,
    OperationName,
    SuccessModel,
    ViperFailure,
    dispatch,
    result_json_bytes,
)

RootArg = Literal["root", "left_root", "right_root"]


class CliParseError(ValueError):
    """Carry one command-line syntax failure into the result renderer."""


class ViperArgumentParser(ArgumentParser):
    """Raise parser failures so JSON mode retains one-document output."""

    def error(self, message: str) -> NoReturn:
        """Convert one argparse syntax error into a catchable exception."""
        raise CliParseError(message)


def add_root(parser: ArgumentParser, name: RootArg = "root") -> None:
    """Add one workspace-root option with current-directory discovery."""
    option = f"--{name.replace('_', '-')}"
    parser.add_argument(
        option,
        dest=name,
        type=Path,
        default=Path.cwd(),
        help="VIPER workspace root; defaults to discovery from the current directory",
    )


def parse_artifact_selector(value: str) -> tuple[str, str]:
    """Split one STAGE.ARTIFACT selector for the typed restore request."""
    if value.count(".") != 1:
        raise argparse.ArgumentTypeError("artifact selector must use STAGE.ARTIFACT")
    stage_id, artifact_name = value.split(".")
    if not stage_id or not artifact_name:
        raise argparse.ArgumentTypeError("artifact selector must use STAGE.ARTIFACT")
    return stage_id, artifact_name


def parse_query(value: str) -> dict[str, Any]:
    """Parse one catalog query object from the command line."""
    try:
        query = json.loads(value)
    except json.JSONDecodeError as error:
        raise argparse.ArgumentTypeError("query must be valid JSON") from error
    if not isinstance(query, dict):
        raise argparse.ArgumentTypeError("query must be a JSON object")
    return query


def _run_change_payload(change: Any) -> dict[str, Any]:
    """Render one RunChange-like object as a stable JSON mapping."""
    return {
        "path": change.path,
        "kind": change.kind,
        "left": change.left,
        "right": change.right,
    }


def _compare_summary_noise(path: str) -> bool:
    """Identify comparison paths that obscure semantic run differences."""
    if path == "benchmark_spec" or path.startswith("benchmark_spec."):
        return True
    if path in {
        "experiment_spec.experiment_id",
        "run_spec.experiment_id",
        "variant_spec.experiment_id",
        "variant_spec.variant_id",
    }:
        return True
    if re.match(r"run_spec\.stages\[\d+\]\.spec\.", path) is not None:
        return True
    if path.startswith("terminal_run."):
        return True
    if path.endswith((".run_id", ".measured_at", ".completed_at", ".kind")):
        return True
    if path.endswith((".file.bytes", ".bytes")) and ".artifacts." not in path:
        return True
    if (
        ".completion.invocation." in path
        or ".completion.source." in path
        or re.match(r"resolved_stages\.[^.]+\.application\.", path) is not None
    ):
        return True
    if ".stored_at.path" in path or ".stored_at.revision" in path:
        return True
    if ".stored_at." in path and ".artifacts." not in path:
        return True
    if path.endswith((".file.path", ".relative_path")):
        return True
    if (
        path.startswith("stage_specs.")
        and ".outputs." in path
        and path.endswith(".path")
    ):
        return True
    return False


def _stage_id_from_change(path: str) -> str | None:
    """Extract the stage identifier named by one flattened path."""
    match = re.match(r"(?:resolved_stages|stage_specs)\.([^.]+)\.", path)
    return None if match is None else match.group(1)


def _artifact_from_change(path: str) -> tuple[str, str] | None:
    """Extract a stage and artifact selected by one artifact identity change."""
    match = re.match(r"resolved_stages\.([^.]+)\.artifacts\.([^.]+)\.", path)
    if match is None:
        return None
    return match.group(1), match.group(2)


def _stage_id_from_stage_spec_ref(value: Any) -> str | None:
    """Extract the stage directory from one run_spec stage spec reference."""
    if not isinstance(value, str):
        return None
    match = re.search(r"(?:^|/)stages/([^/]+)/spec\.yaml$", value)
    if match is None:
        return None
    return match.group(1)


def _stage_order(changes: tuple[Any, ...]) -> dict[str, int]:
    """Infer run-stage order from run_spec stage references in changes."""
    ordered: dict[str, int] = {}
    for change in changes:
        match = re.match(r"run_spec\.stages\[(\d+)\]\.spec(?:\.|$)", change.path)
        if match is None:
            continue
        for value in (change.left, change.right):
            stage_id = _stage_id_from_stage_spec_ref(value)
            if stage_id is not None:
                ordered.setdefault(stage_id, int(match.group(1)))
    return ordered


def _change_sort_key(change: Any, stage_order: dict[str, int]) -> tuple[int, int, str]:
    """Sort stage-local changes by execution order before flattened path."""
    stage_id = _stage_id_from_change(change.path)
    stage_index = 10_000 if stage_id is None else stage_order.get(stage_id, 9_000)
    digest_rank = 0 if change.path.endswith(".file.sha256") else 1
    return stage_index, digest_rank, change.path


def _compare_runs_summary(result: SuccessModel) -> dict[str, Any]:
    """Build a compact, noise-filtered sidecar for a compare-runs result."""
    changes = tuple(getattr(result, "changes"))
    stage_order = _stage_order(changes)
    semantic_changes = [
        change for change in changes if not _compare_summary_noise(change.path)
    ]
    artifact_identity_changes = [
        change
        for change in semantic_changes
        if ".artifacts." in change.path
        and change.path.endswith((".file.sha256", ".file.bytes"))
    ]
    measurement_value_changes = [
        change
        for change in semantic_changes
        if change.path.startswith("measurements[") and change.path.endswith(".value")
    ]
    protocol_changes = [
        change
        for change in semantic_changes
        if change not in artifact_identity_changes
        and change not in measurement_value_changes
    ]
    artifact_identity_changes.sort(
        key=lambda change: _change_sort_key(change, stage_order)
    )
    protocol_changes.sort(key=lambda change: _change_sort_key(change, stage_order))
    stages: dict[str, dict[str, Any]] = {}
    for change in semantic_changes:
        stage_id = _stage_id_from_change(change.path)
        if stage_id is None:
            continue
        stage = stages.setdefault(
            stage_id,
            {
                "stage_id": stage_id,
                "change_count": 0,
                "artifact_identity_changes": [],
                "protocol_change_paths": [],
            },
        )
        stage["change_count"] += 1
        artifact = _artifact_from_change(change.path)
        if artifact is not None and change.path.endswith(
            (".file.sha256", ".file.bytes")
        ):
            stage["artifact_identity_changes"].append(_run_change_payload(change))
        elif artifact is None:
            stage["protocol_change_paths"].append(change.path)
    return {
        "schema_version": 1,
        "left_run_id": getattr(result, "left_run_id"),
        "right_run_id": getattr(result, "right_run_id"),
        "identical": getattr(result, "identical"),
        "change_count": len(changes),
        "semantic_change_count": len(semantic_changes),
        "filtered_noise_count": len(changes) - len(semantic_changes),
        "filter": {
            "removed": [
                "benchmark_spec.*",
                "terminal_run.*",
                "*.run_id",
                "*.measured_at",
                "*.completed_at",
                "*.kind",
                "non-artifact *.bytes",
                "non-artifact *.file.bytes",
                "*.completion.invocation.*",
                "*.completion.source.*",
                "non-artifact *.stored_at.*",
                "*.stored_at.path",
                "*.stored_at.revision",
                "*.file.path",
                "*.relative_path",
                "stage_specs.*.outputs.*.path",
                "resolved_stages.*.application.*",
            ]
        },
        "first_protocol_change": (
            None if not protocol_changes else _run_change_payload(protocol_changes[0])
        ),
        "first_artifact_identity_change": (
            None
            if not artifact_identity_changes
            else _run_change_payload(artifact_identity_changes[0])
        ),
        "artifact_identity_changes": [
            _run_change_payload(change) for change in artifact_identity_changes
        ],
        "measurement_value_changes": [
            _run_change_payload(change) for change in measurement_value_changes
        ],
        "stages": tuple(
            stages[stage_id]
            for stage_id in sorted(
                stages,
                key=lambda item: (stage_order.get(item, 9_000), item),
            )
        ),
    }


def _write_json_sidecar(path: Path, value: dict[str, Any]) -> None:
    """Write one structured CLI sidecar without changing the main result."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def build_parser() -> ArgumentParser:
    """Build the VIPER command parser and its API subcommands."""
    parser = ViperArgumentParser(prog="viper")
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="emit one machine-readable result document",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (
        ("validate-stage", "validate one authored stage specification"),
        ("validate-resolved-stage", "validate one resolved stage specification"),
        ("validate-run", "validate one frozen run specification"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("path", type=Path)

    freeze = commands.add_parser(
        "freeze-run",
        help="write canonical stage specs and a hash-bound RunPlan",
    )
    freeze.add_argument("draft", type=Path)
    add_root(freeze)

    preflight = commands.add_parser(
        "preflight",
        help="inspect every applicable check before local execution",
    )
    preflight.add_argument("run_spec", type=Path)
    add_root(preflight)

    execute = commands.add_parser(
        "execute-stage",
        help="run one stage from a frozen local run plan",
    )
    execute.add_argument("run_spec", type=Path)
    execute.add_argument("stage_id")
    add_root(execute)
    execute.add_argument("--timeout-seconds", type=float)

    run_command = commands.add_parser(
        "run",
        help="execute and verify one complete run on this host",
    )
    run_command.add_argument("run_spec", type=Path)
    add_root(run_command)
    run_command.add_argument("--timeout-seconds", type=float)

    run_many = commands.add_parser(
        "run-many",
        help="execute several frozen run plans with bounded concurrency",
    )
    run_many.add_argument("run_specs", nargs="+", type=Path)
    add_root(run_many)
    run_many.add_argument("--max-concurrency", type=int, default=1)
    run_many.add_argument("--timeout-seconds", type=float)
    run_many.add_argument("--stop-on-failure", action="store_true")

    catalog_refresh = commands.add_parser(
        "catalog-refresh",
        help="verify terminal runs and rebuild the local catalog",
    )
    catalog_refresh.add_argument("run_paths", nargs="+", type=Path)
    add_root(catalog_refresh)
    catalog_refresh.add_argument(
        "--trust-source",
        action="append",
        required=True,
        help="source repository URL approved to supply executable loaders",
    )

    for name, help_text in (
        ("search-runs", "query verified runs"),
        ("search-artifacts", "query verified artifacts"),
        ("search-measurements", "query verified measurements"),
        ("search-benchmarks", "query verified benchmark results"),
    ):
        search = commands.add_parser(name, help=help_text)
        add_root(search)
        search.add_argument(
            "--query",
            type=parse_query,
            default={},
            help="exact query model as one JSON object",
        )

    knowledge = commands.add_parser(
        "knowledge",
        help="publish and search experiment knowledge",
    )
    knowledge_commands = knowledge.add_subparsers(
        dest="knowledge_command",
        required=True,
    )
    journal_publish = knowledge_commands.add_parser(
        "journal",
        help="parse and encode a saved run's current journal",
    )
    add_root(journal_publish)
    journal_publish.add_argument(
        "--trust-source",
        dest="trusted_source_repositories",
        action="append",
        required=True,
    )
    journal_publish.add_argument("resolved_run", type=Path)
    knowledge_refresh = knowledge_commands.add_parser(
        "refresh",
        help="rebuild the local knowledge projection",
    )
    add_root(knowledge_refresh)
    knowledge_refresh.add_argument(
        "--head",
        action="append",
        type=parse_query,
        default=[],
        help="immutable knowledge manifest reference as JSON",
    )
    knowledge_search = knowledge_commands.add_parser(
        "search",
        help="run one exact knowledge query",
    )
    add_root(knowledge_search)
    knowledge_search.add_argument(
        "kind",
        choices=(
            "search_assertions",
            "search_assignments",
            "search_diagnostics",
            "search_effects",
            "search_impacts",
            "search_modulations",
            "search_primitives",
            "search_retrieval_judgments",
            "search_similar",
        ),
    )
    knowledge_search.add_argument("--query", type=parse_query, default={})
    knowledge_publish = knowledge_commands.add_parser(
        "publish",
        help="publish one typed knowledge record",
    )
    add_root(knowledge_publish)
    knowledge_publish.add_argument(
        "kind",
        choices=(
            "publish_assertion",
            "publish_assignment",
            "publish_diagnostic",
            "publish_effect",
            "publish_impact",
            "publish_impact_policy",
            "publish_modulation",
            "publish_ontology",
            "publish_retrieval_judgment",
            "publish_vector",
        ),
    )
    knowledge_publish.add_argument("record", type=parse_query)
    knowledge_publish.add_argument("--published-at")

    mcp = commands.add_parser(
        "mcp",
        help="serve the typed VIPER API over local MCP stdio",
    )
    add_root(mcp)
    mcp.add_argument("--access", choices=("read", "execute"), default="read")

    retry_command = commands.add_parser(
        "retry",
        help="append one attempt to a failed frozen run",
    )
    retry_command.add_argument("run_spec", type=Path)
    add_root(retry_command)
    retry_command.add_argument("--timeout-seconds", type=float)

    benchmark_command = commands.add_parser(
        "execute-benchmark",
        help="execute and verify one independent benchmark confirmation",
    )
    benchmark_command.add_argument("resolved_run", type=Path)
    benchmark_command.add_argument("benchmark_spec", type=Path)
    add_root(benchmark_command)
    benchmark_command.add_argument("--timeout-seconds", type=float)

    export = commands.add_parser(
        "export-run",
        help="write one terminal run as a portable verified evidence bundle",
    )
    export.add_argument("resolved_run", type=Path)
    export.add_argument("--output", type=Path, required=True)
    add_root(export)
    export.add_argument(
        "--trust-source",
        action="append",
        required=True,
        help="source repository URL approved to supply executable loaders",
    )

    environment = commands.add_parser(
        "env",
        help="inspect the active execution environment",
    )
    environment_commands = environment.add_subparsers(
        dest="environment_command",
        required=True,
    )
    environment_commands.add_parser(
        "doctor",
        help="diagnose strict Python-environment violations",
    )

    restore = commands.add_parser(
        "restore",
        help="restore verified artifacts from one successful run",
    )
    restore.add_argument("run_reference")
    add_root(restore)
    restore.add_argument(
        "--artifacts",
        nargs="+",
        default=[],
        type=parse_artifact_selector,
        metavar="STAGE.ARTIFACT",
    )
    restore.add_argument("--output", type=Path)

    plan_diff = commands.add_parser(
        "plan-diff",
        help="compare two complete frozen run plans",
    )
    plan_diff.add_argument("left_run_spec", type=Path)
    plan_diff.add_argument("right_run_spec", type=Path)
    add_root(plan_diff, "left_root")
    add_root(plan_diff, "right_root")

    status = commands.add_parser(
        "status",
        help="read the latest durable state of one local attempt",
    )
    status.add_argument("path", type=Path)

    compare_runs = commands.add_parser(
        "compare-runs",
        help="compare all connected evidence from two verified runs",
    )
    compare_runs.add_argument("left_path", type=Path)
    compare_runs.add_argument("right_path", type=Path)
    add_root(compare_runs, "left_root")
    add_root(compare_runs, "right_root")
    compare_runs.add_argument(
        "--trust-source",
        action="append",
        required=True,
        help="source repository URL approved to supply executable loaders",
    )
    compare_runs.add_argument(
        "--summary-output",
        type=Path,
        help="write a compact JSON summary with low-signal changes filtered out",
    )

    for name, help_text in (
        ("verify-run", "verify one terminal resolved run"),
        ("verify-benchmark", "verify one benchmark result"),
        ("verify-pointer", "verify one promoted artifact pointer"),
        ("lineage", "return the verified upstream lineage of one run"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("path", type=Path)
        add_root(command)
        command.add_argument(
            "--trust-source",
            action="append",
            required=True,
            help="source repository URL approved to supply executable loaders",
        )

    schema = commands.add_parser("schema", help="return one public JSON Schema")
    schema.add_argument("name")
    commands.add_parser("capabilities", help="list installed VIPER capabilities")
    initialize = commands.add_parser(
        "init",
        help="create a five-stage starter workspace",
    )
    initialize.add_argument("path", type=Path)
    initialize.add_argument("--package", required=True)
    return parser


def _operation_and_payload(
    arguments: argparse.Namespace,
) -> tuple[OperationName, dict[str, Any]]:
    """Map parsed command arguments onto one API operation."""
    values = vars(arguments).copy()
    command = values.pop("command")
    values.pop("json_output")
    if command == "env":
        command = f"env-{values.pop('environment_command')}"
    if command == "knowledge":
        knowledge_command = values.pop("knowledge_command")
        if knowledge_command == "refresh":
            values["heads"] = values.pop("head")
            command = "knowledge-refresh"
        elif knowledge_command == "journal":
            command = "publish-run-journal"
        else:
            command = values.pop("kind").replace("_", "-")
    mapping: dict[str, OperationName] = {
        "validate-stage": "validate_stage",
        "validate-resolved-stage": "validate_resolved_stage",
        "validate-run": "validate_run_spec",
        "freeze-run": "freeze_run",
        "preflight": "preflight",
        "execute-stage": "execute_stage",
        "run": "run",
        "run-many": "run_many",
        "catalog-refresh": "catalog_refresh",
        "search-runs": "search_runs",
        "search-artifacts": "search_artifacts",
        "search-measurements": "search_measurements",
        "search-benchmarks": "search_benchmarks",
        "knowledge-refresh": "knowledge_refresh",
        "publish-run-journal": "publish_run_journal",
        "search-primitives": "search_primitives",
        "search-assignments": "search_assignments",
        "search-modulations": "search_modulations",
        "search-effects": "search_effects",
        "search-impacts": "search_impacts",
        "search-diagnostics": "search_diagnostics",
        "search-assertions": "search_assertions",
        "search-retrieval-judgments": "search_retrieval_judgments",
        "search-similar": "search_similar",
        "publish-ontology": "publish_ontology",
        "publish-assignment": "publish_assignment",
        "publish-modulation": "publish_modulation",
        "publish-effect": "publish_effect",
        "publish-impact-policy": "publish_impact_policy",
        "publish-impact": "publish_impact",
        "publish-diagnostic": "publish_diagnostic",
        "publish-assertion": "publish_assertion",
        "publish-vector": "publish_vector",
        "publish-retrieval-judgment": "publish_retrieval_judgment",
        "retry": "retry",
        "execute-benchmark": "execute_benchmark",
        "export-run": "export_run",
        "env-doctor": "env_doctor",
        "restore": "restore",
        "plan-diff": "plan_diff",
        "lineage": "lineage",
        "status": "status",
        "compare-runs": "compare_runs",
        "verify-run": "verify_run",
        "verify-benchmark": "verify_benchmark",
        "verify-pointer": "verify_pointer",
        "schema": "get_schema",
        "capabilities": "get_capabilities",
        "init": "init_workspace",
    }
    operation = mapping[command]
    if operation == "restore":
        reference = values.pop("run_reference")
        values["run_reference"] = (
            {"kind": "viper_cloud_uri", "uri": reference}
            if reference.startswith("viper://")
            else {"kind": "local_path", "path": reference}
        )
        selectors = []
        for stage_id, artifact_name in values.pop("artifacts"):
            selectors.append({"stage_id": stage_id, "artifact_name": artifact_name})
        values["artifacts"] = selectors
        values["repository_root"] = values.pop("root")
    trusted = values.pop("trust_source", None)
    values.pop("summary_output", None)
    if trusted is not None:
        values["trusted_source_repositories"] = trusted
    return operation, values


def _human_success(result: SuccessModel) -> str:
    """Render one concise human result for an API success."""
    if result.operation == "validate_stage":
        return f"valid {getattr(result, 'stage_kind')} stage"
    if result.operation == "validate_resolved_stage":
        return f"valid resolved {getattr(result, 'stage_kind')} stage"
    if result.operation == "validate_run_spec":
        return "valid run plan"
    if result.operation == "freeze_run":
        files = getattr(result, "files")
        return f"froze run {getattr(result, 'run_id')} in {len(files)} files"
    if result.operation == "preflight":
        checks = getattr(result, "checks")
        failures = sum(check.status == "failure" for check in checks)
        return (
            "preflight ready"
            if failures == 0
            else f"preflight found {failures} failures"
        )
    if result.operation == "execute_stage":
        artifacts = getattr(result, "artifacts")
        count = sum(
            1 if artifact.kind == "file" else len(artifact.members)
            for artifact in artifacts.values()
        )
        return (
            f"executed stage {getattr(result, 'stage_id')} and identified {count} files"
        )
    if result.operation == "run":
        return f"completed and verified run {getattr(result, 'run_id')}"
    if result.operation == "run_many":
        runs = getattr(result, "result").runs
        failures = sum(run.status == "failed" for run in runs)
        return f"completed {len(runs)} runs with {failures} failures"
    if result.operation == "catalog_refresh":
        refreshed = getattr(result, "result")
        return f"cataloged {refreshed.accepted} sources; rejected {refreshed.rejected}"
    if result.operation == "knowledge_refresh":
        refreshed = getattr(result, "result")
        return f"cataloged {refreshed.accepted} knowledge records"
    if result.operation.startswith("search_"):
        page = getattr(result, "page")
        return f"returned {len(page.items)} catalog results"
    if result.operation == "publish_run_journal":
        publication = getattr(result, "result")
        return (
            f"published {len(publication.assertions)} journal passages "
            f"and {len(publication.vectors)} vectors; skipped: {publication.skipped}"
        )
    if result.operation.startswith("publish_"):
        publication = getattr(result, "publication")
        return f"published knowledge record {publication.record.sha256}"
    if result.operation == "retry":
        return (
            f"completed attempt {getattr(result, 'attempt_id')} for run "
            f"{getattr(result, 'run_id')}"
        )
    if result.operation == "execute_benchmark":
        benchmark = getattr(result, "result")
        return (
            f"benchmark {benchmark.status}: confirmation attempt "
            f"{benchmark.confirmation.stored_at.path}"
        )
    if result.operation == "export_run":
        exported = getattr(result, "result")
        return f"exported {exported.file_count} files to {exported.bundle_path}"
    if result.operation == "env_doctor":
        diagnosis = getattr(result, "diagnosis")
        return f"Python environment is healthy: {diagnosis.interpreter}"
    if result.operation == "restore":
        restored = getattr(result, "result")
        file_count = sum(len(artifact.files) for artifact in restored.artifacts)
        return f"restored {file_count} verified files"
    if result.operation == "plan_diff":
        changes = getattr(result, "changes")
        if not changes:
            return "plans are identical"
        return "\n".join(f"{change.kind}: {change.path}" for change in changes)
    if result.operation == "lineage":
        return (
            f"verified lineage with {len(getattr(result, 'nodes'))} nodes and "
            f"{len(getattr(result, 'edges'))} edges"
        )
    if result.operation == "status":
        state = getattr(result, "state")
        entries = getattr(result, "entry_count")
        return f"attempt state {state or 'empty'} after {entries} journal entries"
    if result.operation == "compare_runs":
        changes = getattr(result, "changes")
        if not changes:
            return "verified runs are identical"
        return "\n".join(f"{change.kind}: {change.path}" for change in changes)
    if result.operation == "verify_run":
        return f"verified run {getattr(result, 'run_id')}"
    if result.operation == "verify_benchmark":
        return f"verified benchmark result {getattr(result, 'benchmark_status')}"
    if result.operation == "verify_pointer":
        return f"verified artifact with {getattr(result, 'file_count')} files"
    if result.operation == "get_schema":
        return result.model_dump_json(indent=2)
    if result.operation == "init_workspace":
        return f"created workspace at {getattr(result, 'repository_root')}"
    capabilities = getattr(result, "operations")
    return "\n".join(capabilities)


def _render(result: APIModel, *, json_output: bool) -> int:
    """Write one result to its declared channel and return an exit status."""
    if json_output:
        sys.stdout.buffer.write(result_json_bytes(result))
    elif isinstance(result, ViperFailure):
        print(result.message, file=sys.stderr)
    else:
        assert isinstance(result, SuccessModel)
        print(_human_success(result))
    if isinstance(result, ViperFailure):
        return 1
    assert isinstance(result, SuccessModel)
    if result.operation == "preflight" and not getattr(result, "ready"):
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse, dispatch, and render one VIPER command."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    json_output = "--json" in arguments
    parser = build_parser()
    try:
        parsed = parser.parse_args(arguments)
    except CliParseError as exc:
        failure = ViperFailure(
            operation=None,
            origin="cli",
            code="invalid_request",
            message=str(exc),
        )
        if json_output:
            return _render(failure, json_output=True)
        parser.print_usage(sys.stderr)
        return _render(failure, json_output=False)

    if parsed.command == "mcp":
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "viper.mcp",
                "--root",
                str(parsed.root),
                "--access",
                parsed.access,
            ],
            check=False,
        )
        return completed.returncode

    operation, payload = _operation_and_payload(parsed)
    result = dispatch(operation, payload)
    if (
        operation == "compare_runs"
        and isinstance(result, SuccessModel)
        and parsed.summary_output is not None
    ):
        _write_json_sidecar(parsed.summary_output, _compare_runs_summary(result))
    return _render(result, json_output=parsed.json_output)


if __name__ == "__main__":
    raise SystemExit(main())
