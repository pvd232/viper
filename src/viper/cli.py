"""Expose VIPER API operations through the installed command."""

from __future__ import annotations

import argparse
import json
import re
import sys
from argparse import ArgumentParser
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, NoReturn

from ._cli_render import render_artifact_status, render_artifacts
from .api import (
    OPERATIONS,
    APIModel,
    ArtifactStatusSuccess,
    CompareRunsSuccess,
    OperationName,
    SearchArtifactsSuccess,
    SearchRunsSuccess,
    SuccessModel,
    ViperFailure,
    dispatch,
    result_json_bytes,
)
from .inspection import RunChange
from .serialization import document_digest

RootArg = Literal["root", "left_root", "right_root"]


class CliParseError(ValueError):
    """Carry one command-line syntax failure into the result renderer."""


class ViperArgumentParser(ArgumentParser):
    """Raise parser failures so JSON mode retains one-document output."""

    def error(self, message: str) -> NoReturn:
        """Convert one argparse syntax error into a catchable exception."""
        raise CliParseError(message)


def add_root(
    parser: ArgumentParser, name: RootArg = "root", *, infer_from_path: bool = False
) -> None:
    """Add one workspace-root option with current-directory discovery."""
    option = f"--{name.replace('_', '-')}"
    parser.add_argument(
        option,
        dest=name,
        type=Path,
        default=None if infer_from_path else Path.cwd(),
        help=(
            "VIPER workspace root; defaults to discovery from the selected record"
            if infer_from_path
            else "VIPER workspace root; defaults to the current directory"
        ),
    )


def _add_source_trust(parser: ArgumentParser, *, required: bool = False) -> None:
    """Accept repositories explicitly approved by the user to supply code."""
    parser.add_argument(
        "--trust-source",
        dest="trusted_source_repositories",
        action="append",
        default=argparse.SUPPRESS,
        required=required,
        help="Source repository URL approved to supply executable code",
    )


def parse_artifact_selector(value: str) -> tuple[str, str]:
    """Split one STAGE.ARTIFACT selector for the typed restore request."""
    if value.count(".") != 1:
        raise argparse.ArgumentTypeError("artifact selector must use STAGE.ARTIFACT")
    stage_id, artifact_name = value.split(".")
    if not stage_id or not artifact_name:
        raise argparse.ArgumentTypeError("artifact selector must use STAGE.ARTIFACT")
    return stage_id, artifact_name


class _StageInputAction(argparse.Action):
    """Parse a repeated named input selection for stage authoring."""

    def __call__(
        self,
        parser: ArgumentParser,
        namespace: argparse.Namespace,
        values: Any,
        option_string: str | None = None,
    ) -> None:
        if len(values) not in (2, 4):
            parser.error("--input requires NAME RUN_PATH [STAGE_ID ARTIFACT_NAME]")
        selection = dict(
            zip(("name", "run_path", "stage_id", "artifact_name"), values, strict=False)
        )
        setattr(namespace, self.dest, [*getattr(namespace, self.dest), selection])


def parse_retention_selector(value: str) -> str | dict[str, str]:
    """Parse a bare artifact name or an exact stage/output pair."""
    if "." not in value:
        return value
    stage_id, artifact_name = parse_artifact_selector(value)
    return {"stage_id": stage_id, "artifact_name": artifact_name}


def parse_query(value: str) -> dict[str, Any]:
    """Parse one catalog query object from the command line."""
    try:
        query = json.loads(value)
    except json.JSONDecodeError as error:
        raise argparse.ArgumentTypeError("query must be valid JSON") from error
    if not isinstance(query, dict):
        raise argparse.ArgumentTypeError("query must be a JSON object")
    return query


_NOISE = (
    r"^benchmark_spec(?:\.|$)",
    r"^(?:experiment_spec|run_spec|variant_spec)\.experiment_id$",
    r"^variant_spec\.variant_id$",
    r"^run_spec\.stages\[\d+\]\.spec\.",
    r"^terminal_run\.",
    r"\.(?:run_id|measured_at|completed_at|kind|relative_path)$",
    r"\.completion\.(?:invocation|source)\.",
    r"^resolved_stages\.[^.]+\.application\.",
    r"\.stored_at\.(?:path|revision)",
    r"\.file\.path$",
    r"^stage_specs\..*\.outputs\..*\.path$",
)
_NON_ARTIFACT_NOISE = r"\.bytes$|\.stored_at\."
_STAGE = re.compile(r"^(?:resolved_stages|stage_specs)\.([^.]+)\.")
_ARTIFACT = re.compile(r"^resolved_stages\.[^.]+\.artifacts\.[^.]+\.")


def _compare_runs_summary(result: CompareRunsSuccess) -> dict[str, Any]:
    """Summarize meaningful settings and output changes in a comparison."""
    order: dict[str, int] = {}
    for change in result.changes:
        match = re.match(r"run_spec\.stages\[(\d+)\]\.spec(?:\.|$)", change.path)
        if match:
            for value in (change.left, change.right):
                if isinstance(value, str):
                    stage = re.search(r"(?:^|/)stages/([^/]+)/spec\.yaml$", value)
                    if stage:
                        order.setdefault(stage[1], int(match[1]))

    def stage_id(change: RunChange) -> str:
        """Find the stage named in a comparison path."""
        match = _STAGE.match(change.path)
        return match[1] if match else ""

    def rank(change: RunChange) -> tuple[int, bool, str]:
        """Sort stage changes in plan order, then prefer artifact digests."""
        return (
            order.get(stage_id(change), 9000) if stage_id(change) else 10000,
            not change.path.endswith(".file.sha256"),
            change.path,
        )

    semantic = [
        change
        for change in result.changes
        if not any(re.search(pattern, change.path) for pattern in _NOISE)
        and (
            ".artifacts." in change.path
            or not re.search(_NON_ARTIFACT_NOISE, change.path)
        )
    ]
    artifacts, measurements, protocol = [], [], []
    stages: dict[str, dict[str, Any]] = {}
    for change in semantic:
        path = change.path
        is_digest = path.endswith((".file.sha256", ".file.bytes"))
        artifact = ".artifacts." in path and is_digest
        measurement = path.startswith("measurements[") and path.endswith(".value")
        (artifacts if artifact else measurements if measurement else protocol).append(
            change
        )
        if sid := stage_id(change):
            group = stages.setdefault(
                sid,
                {
                    "stage_id": sid,
                    "change_count": 0,
                    "artifact_identity_changes": [],
                    "protocol_change_paths": [],
                },
            )
            group["change_count"] += 1
            if _ARTIFACT.match(path):
                if is_digest:
                    group["artifact_identity_changes"].append(
                        change.model_dump(mode="json")
                    )
            else:
                group["protocol_change_paths"].append(path)
    artifacts.sort(key=rank)
    protocol.sort(key=rank)
    return {
        "schema_version": 1,
        **result.model_dump(
            mode="json", include={"left_run_id", "right_run_id", "identical"}
        ),
        "change_count": len(result.changes),
        "semantic_change_count": len(semantic),
        "filtered_noise_count": len(result.changes) - len(semantic),
        "filter": {"removed": [*_NOISE, f"non-artifact: {_NON_ARTIFACT_NOISE}"]},
        "first_protocol_change": protocol[0].model_dump(mode="json")
        if protocol
        else None,
        "first_artifact_identity_change": artifacts[0].model_dump(mode="json")
        if artifacts
        else None,
        "artifact_identity_changes": [
            item.model_dump(mode="json") for item in artifacts
        ],
        "measurement_value_changes": [
            item.model_dump(mode="json") for item in measurements
        ],
        "stages": tuple(
            stages[sid]
            for sid in sorted(stages, key=lambda sid: (order.get(sid, 9000), sid))
        ),
    }


def _write_json_sidecar(path: Path, value: dict[str, Any]) -> None:
    """Write a structured CLI sidecar while preserving the main result."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _add_artifact_filters(parser: ArgumentParser) -> None:
    """Share repeatable catalog filters between artifact discovery and observation."""
    for flag, field in (
        ("artifact", "artifact_names"),
        ("stage", "stage_ids"),
        ("run", "run_ids"),
        ("role", "data_roles"),
    ):
        parser.add_argument(
            f"--{flag}",
            dest=field,
            action="append",
            default=argparse.SUPPRESS,
            metavar=flag.upper(),
            help=f"exact {flag} filter; repeat to include several values",
        )
    parser.add_argument("--limit", type=int, default=argparse.SUPPRESS)
    parser.add_argument("--cursor", default=argparse.SUPPRESS)


def build_parser() -> ArgumentParser:
    """Build the VIPER command parser and its API subcommands."""
    parser = ViperArgumentParser(prog="viper")
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="emit compact JSON for automation",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    def rooted(
        name: str,
        help_text: str,
        *paths: str,
        roots: tuple[RootArg, ...] = ("root",),
        infer: bool = False,
        trust: Literal["optional", "required"] | None = None,
    ) -> ArgumentParser:
        """Build the common workspace-path and source-trust CLI grammar."""
        command = commands.add_parser(name, help=help_text)
        for path in paths:
            command.add_argument(path, type=Path)
        for root in roots:
            add_root(command, root, infer_from_path=infer)
        if trust:
            _add_source_trust(command, required=trust == "required")
        return command

    for name, help_text in (
        ("validate-stage", "validate one authored stage specification"),
        ("validate-resolved-stage", "validate one resolved stage specification"),
        ("validate-run", "validate one frozen run specification"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("path", type=Path)

    rooted(
        "preflight",
        "inspect every applicable check before local execution",
        "run_spec",
        infer=True,
        trust="optional",
    )

    freeze = rooted(
        "freeze-stage-plan",
        "author a complete single-stage plan without executing it",
        "stage_spec",
        infer=True,
        trust="optional",
    )
    freeze.add_argument(
        "--input",
        dest="inputs",
        nargs="+",
        action=_StageInputAction,
        default=[],
        metavar="VALUE",
        help="NAME RUN_PATH [STAGE_ID ARTIFACT_NAME]; repeat for each input",
    )
    freeze.add_argument("--output", help="select the terminal output during authoring")

    for name, operand, help_text in (
        ("stage", "stage_spec", "execute a frozen stage as a complete run"),
        ("run", "run_spec", "execute and verify one complete run"),
        ("retry", "run_spec", "append an attempt to a failed run"),
        ("execute-benchmark", "resolved_run", "execute benchmark confirmation"),
    ):
        rooted(name, help_text, operand, infer=True, trust="optional").add_argument(
            "--timeout-seconds", type=float
        )

    run_many = rooted(
        "run-many",
        "execute several frozen run plans with bounded concurrency",
        infer=True,
        trust="optional",
    )
    run_many.add_argument("run_specs", nargs="+", type=Path)
    run_many.add_argument("--max-concurrency", type=int, default=1)
    run_many.add_argument("--timeout-seconds", type=float)
    run_many.add_argument("--stop-on-failure", action="store_true")

    catalog_refresh = rooted(
        "catalog-refresh",
        "verify terminal runs and rebuild the local catalog",
        infer=True,
        trust="required",
    )
    catalog_refresh.add_argument("run_paths", nargs="+", type=Path)
    catalog_refresh.add_argument("--benchmark-paths", nargs="*", type=Path, default=[])

    rooted("catalog-sync", "verify and index new cloud results", trust="optional")

    for name, help_text in (
        ("search-runs", "query verified runs"),
        ("search-artifacts", "query verified artifacts"),
        ("search-measurements", "query verified measurements"),
        ("search-benchmarks", "query verified benchmark results"),
    ):
        search = rooted(name, help_text)
        search.add_argument(
            "--query",
            type=parse_query,
            default={},
            help="exact query model as one JSON object",
        )
        if name == "search-artifacts":
            _add_artifact_filters(search)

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
    add_root(journal_publish, infer_from_path=True)
    _add_source_trust(journal_publish, required=True)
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
    knowledge_search.add_argument("--query", type=parse_query, required=True)
    knowledge_publish = knowledge_commands.add_parser(
        "publish",
        help="publish one typed knowledge record",
    )
    add_root(knowledge_publish)
    knowledge_publish.add_argument("record", type=parse_query)

    mcp = rooted("mcp", "serve the typed VIPER API over local MCP stdio", infer=True)
    mcp.add_argument("--access", choices=("read", "execute"), default="read")

    export = rooted(
        "export-run",
        "write one terminal run as a portable verified evidence bundle",
        "resolved_run",
        infer=True,
        trust="required",
    )
    export.add_argument("--output", type=Path, required=True)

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

    restore = rooted(
        "restore", "restore verified artifacts from one successful run", infer=True
    )
    restore.add_argument("run_reference")
    restore.add_argument(
        "--artifacts",
        nargs="+",
        default=[],
        type=parse_artifact_selector,
        metavar="STAGE.ARTIFACT",
    )
    restore.add_argument("--output", type=Path)

    artifact_policy = rooted(
        "artifact-policy", "set local artifact storage policy", infer=True
    )
    selection = artifact_policy.add_mutually_exclusive_group(required=True)
    selection.add_argument("path", nargs="?", type=Path)
    selection.add_argument("--run", dest="run_id", metavar="RUN_ID")
    artifact_policy.add_argument(
        "--artifact",
        type=parse_retention_selector,
        metavar="STAGE.ARTIFACT|NAME",
        help=(
            "artifact selector; path defaults to the run estimator; "
            "--run requires a unique match"
        ),
    )
    preferences = artifact_policy.add_mutually_exclusive_group(required=True)
    for preference in ("keep", "offload", "inherit"):
        preferences.add_argument(
            f"--{preference}", dest="preference", action="store_const", const=preference
        )

    artifact_status = rooted("artifact-status", "inspect indexed artifact storage")
    artifact_status.add_argument(
        "--query", type=parse_query, default={}, help="exact artifact query as JSON"
    )
    _add_artifact_filters(artifact_status)
    artifact_status.add_argument(
        "--paths",
        dest="show_paths",
        action="store_true",
        help="show expanded local and recorded cloud locations",
    )

    rooted(
        "plan-diff",
        "compare two complete frozen run plans",
        "left_run_spec",
        "right_run_spec",
        roots=("left_root", "right_root"),
        infer=True,
    )

    status = rooted("status", "read the latest durable state of one local attempt")
    selection = status.add_mutually_exclusive_group(required=True)
    selection.add_argument("path", nargs="?", type=Path)
    selection.add_argument("--run-id")

    for name, help_text in (
        ("publication-status", "inspect saved background publication work"),
        ("retry-publication", "retry a failed publication operation"),
    ):
        rooted(name, help_text, "operation_path", infer=True)

    compare_runs = rooted(
        "compare-runs",
        "compare all connected evidence from two verified runs",
        "left_path",
        "right_path",
        roots=("left_root", "right_root"),
        infer=True,
        trust="required",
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
        rooted(name, help_text, "path", infer=True, trust="required")

    schema = commands.add_parser("schema", help="return one public JSON Schema")
    schema.add_argument("name")
    commands.add_parser("capabilities", help="list installed VIPER capabilities")
    initialize = commands.add_parser(
        "init",
        help="initialize a starter workspace in the selected directory",
    )
    initialize.add_argument(
        "path",
        nargs="?",
        type=Path,
        default=Path("."),
        help="workspace directory (defaults to the current directory)",
    )
    initialize.add_argument(
        "--package",
        help="override the Python package inferred from the directory name",
    )
    return parser


_CLI_COMMAND_OVERRIDES: dict[OperationName, str] = {
    "validate_run_spec": "validate-run",
    "execute_stage": "stage",
    "get_schema": "schema",
    "get_capabilities": "capabilities",
    "init_workspace": "init",
    "retain": "artifact-policy",
}
CLI_OPERATION_REGISTRY = {
    _CLI_COMMAND_OVERRIDES.get(operation, operation.replace("_", "-")): operation
    for operation in OPERATIONS
}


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
            command = f"{knowledge_command}-knowledge"
    operation = CLI_OPERATION_REGISTRY[command]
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
    if operation in {"search_artifacts", "artifact_status"}:
        explicit_query = bool(values["query"])
        query = values["query"].copy()
        for field in (
            "artifact_names",
            "stage_ids",
            "run_ids",
            "data_roles",
            "limit",
            "cursor",
        ):
            if field in values:
                if field in query:
                    raise CliParseError(
                        f"{field} appears in both --query and a filter flag"
                    )
                query[field] = values.pop(field)
        values["query"] = query
        if (
            operation == "artifact_status"
            and not explicit_query
            and set(query) <= {"run_ids", "artifact_names"}
            and len(query.get("run_ids", ())) == 1
            and len(query.get("artifact_names", ())) <= 1
        ):
            values.pop("query")
            values["run_id"] = query["run_ids"][0]
            names = query.get("artifact_names", ())
            try:
                values["artifact"] = (
                    parse_retention_selector(names[0]) if names else None
                )
            except argparse.ArgumentTypeError as error:
                raise CliParseError(str(error)) from error
    values.pop("summary_output", None)
    values.pop("show_paths", None)
    return operation, values


def _artifact_completion_times(
    result: SearchArtifactsSuccess,
    root: Path | None,
) -> tuple[dict[str, datetime], tuple[str, ...]]:
    """Read completion times together for the artifact page's immutable run records."""
    pending = {document_digest(item.run) for item in result.page.items}
    completed: dict[str, datetime] = {}
    query: dict[str, Any] = {
        "run_ids": sorted({str(item.run_id) for item in result.page.items}),
        "limit": 500,
    }
    while pending:
        response = dispatch("search_runs", {"root": root, "query": query})
        if isinstance(response, ViperFailure):
            return completed, (f"Completion times unavailable: {response.message}",)
        assert isinstance(response, SearchRunsSuccess)
        for run in response.page.items:
            key = document_digest(run.run)
            if key in pending:
                completed[key] = run.completed_at
                pending.remove(key)
        if response.page.next_cursor is None:
            break
        query["cursor"] = response.page.next_cursor
    return completed, (
        ("Some completion times are absent from the catalog.",) if pending else ()
    )


def _render(
    result: APIModel,
    *,
    json_output: bool,
    completion_times: dict[str, datetime] | None = None,
    show_paths: bool = False,
) -> int:
    """Write one result to its declared channel and return an exit status."""
    if json_output:
        sys.stdout.buffer.write(result_json_bytes(result))
    elif isinstance(result, (SearchArtifactsSuccess, ArtifactStatusSuccess)):
        print(
            render_artifacts(result.page, completion_times or {})
            if isinstance(result, SearchArtifactsSuccess)
            else render_artifact_status(result.result, show_paths=show_paths)
        )
        for warning in result.warnings:
            print(f"Warning: {warning}", file=sys.stderr)
    else:
        print(
            result.model_dump_json(indent=2),
            file=sys.stderr if isinstance(result, ViperFailure) else sys.stdout,
        )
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
        request = None if parsed.command == "mcp" else _operation_and_payload(parsed)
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

    if request is None:
        try:
            from . import mcp  # noqa: PLC0415
        except ModuleNotFoundError as error:
            if error.name not in {"mcp", "anyio"}:
                raise
            return _render(
                ViperFailure(
                    operation=None,
                    origin="cli",
                    code="invalid_request",
                    message="MCP requires viper-provenance[mcp]",
                ),
                json_output=parsed.json_output,
            )
        mcp.serve_stdio(parsed.root, parsed.access)
        return 0

    operation, payload = request
    result = dispatch(operation, payload)
    if isinstance(result, CompareRunsSuccess) and parsed.summary_output is not None:
        _write_json_sidecar(parsed.summary_output, _compare_runs_summary(result))
    completion_times = None
    if isinstance(result, SearchArtifactsSuccess) and not parsed.json_output:
        completion_times, warnings = _artifact_completion_times(
            result, payload.get("root")
        )
        result = result.model_copy(update={"warnings": (*result.warnings, *warnings)})
    return _render(
        result,
        json_output=parsed.json_output,
        completion_times=completion_times,
        show_paths=getattr(parsed, "show_paths", False),
    )


if __name__ == "__main__":
    raise SystemExit(main())
