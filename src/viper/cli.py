"""Expose VIPER API operations through the installed command."""

from __future__ import annotations

import argparse
import json
import re
import sys
from argparse import ArgumentParser
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from difflib import get_close_matches
from pathlib import Path
from typing import Any, Literal, NoReturn

from ._cli_render import (
    ExecutionReceipt,
    render_artifact_status,
    render_artifacts,
    render_catalog_page,
    render_environment,
    render_execution,
)
from ._deferred import mcp
from ._progress import machine_output
from .api import (
    OPERATIONS,
    APIModel,
    ArtifactPolicySuccess,
    ArtifactStorageStatus,
    CatalogArtifact,
    CatalogPage,
    CatalogRefreshSuccess,
    CatalogSyncSuccess,
    CompareRunsSuccess,
    EnvDoctorSuccess,
    InitWorkspaceSuccess,
    LineageSuccess,
    OperationName,
    PreflightSuccess,
    Response,
    RestoreSuccess,
    RunManySuccess,
    SaveSuccess,
    SearchBenchmarksSuccess,
    SearchMeasurementsSuccess,
    SearchRunsSuccess,
    SuccessModel,
    VerifyBenchmarkSuccess,
    VerifyRunSuccess,
    ViperFailure,
    WorkspaceStatusSuccess,
    dispatch,
    result_json_bytes,
)
from .inspection import Change, RunLineage
from .repository import RootError, find_root
from .runtime import PythonEnvironmentDiagnosis
from .serialization import document_digest

RootArg = Literal["root", "left_root", "right_root"]


class CliParseError(ValueError):
    """Carry one command-line syntax failure into the result renderer."""


# Root help follows the user workflow instead of the API registration order.
_COMMAND_GROUPS = (
    (
        "Artifacts and cloud storage",
        (
            "catalog",
            "save",
            "search-artifacts",
            "artifact-status",
            "artifact-policy",
            "restore",
            "catalog-sync",
            "publication-status",
            "retry-publication",
        ),
    ),
    (
        "Run experiments",
        (
            "run",
            "stage",
            "run-many",
            "retry",
            "status",
            "preflight",
            "freeze-stage-plan",
            "execute-benchmark",
        ),
    ),
    (
        "Find and inspect evidence",
        (
            "search-runs",
            "search-measurements",
            "search-benchmarks",
            "compare-runs",
            "plan-diff",
            "lineage",
            "export-run",
            "catalog-refresh",
        ),
    ),
    (
        "Verify evidence",
        (
            "verify-run",
            "verify-benchmark",
            "verify-pointer",
            "validate-stage",
            "validate-resolved-stage",
            "validate-run",
        ),
    ),
    (
        "Workspace and publishing",
        ("init", "workspace-status", "env", "paper", "knowledge"),
    ),
    ("Developer tools", ("capabilities", "schema", "mcp")),
)


# Canonical command paths translate to private parser operation names. The
# operation registry is independent of the public command grammar.
_COMMAND_PATHS = {
    ("catalog", "sync"): ("catalog-sync",),
    ("catalog", "refresh"): ("catalog-refresh",),
    ("catalog", "status"): ("artifact-status",),
    ("catalog", "policy"): ("artifact-policy",),
    ("catalog", "restore"): ("restore",),
    ("catalog", "trace"): ("lineage",),
    ("run", "many"): ("run-many",),
    ("run", "compare"): ("compare-runs",),
    ("run", "diff"): ("plan-diff",),
    ("run", "export"): ("export-run",),
    ("verify", "run"): ("verify-run",),
    ("validate", "run"): ("validate-run",),
    ("stage", "freeze"): ("freeze-stage-plan",),
    ("validate", "stage"): ("validate-stage",),
    ("validate", "resolved"): ("validate-resolved-stage",),
    ("benchmark", "execute"): ("execute-benchmark",),
    ("verify", "benchmark"): ("verify-benchmark",),
    ("verify", "pointer"): ("verify-pointer",),
    ("publication", "status"): ("publication-status",),
    ("publication", "retry"): ("retry-publication",),
    ("workspace", "status"): ("workspace-status",),
}
_CATALOG_COLLECTIONS = ("artifacts", "runs", "measurements", "benchmarks")


def _command_path(words: list[str], *, for_help: bool = False) -> list[str]:
    """Translate canonical command paths to private parser operation names."""
    if len(words) >= 2:
        if for_help and words[0] == "catalog" and words[1] in _CATALOG_COLLECTIONS:
            return ["catalog"]
        if path := _COMMAND_PATHS.get((words[0], words[1])):
            return [*path, *words[2:]]
    if words:
        private = {target[0]: " ".join(path) for path, target in _COMMAND_PATHS.items()}
        private.update(
            {f"search-{name}": f"catalog {name}" for name in _CATALOG_COLLECTIONS}
        )
        if words[0] in private:
            raise CliParseError(
                f"Unknown command '{words[0]}'. Use 'viper {private[words[0]]}'."
            )
    return words


def _command_help(commands: argparse._SubParsersAction) -> str:
    """Group the actual parser descriptions, including newly added commands."""
    descriptions = {action.dest: action.help for action in commands._choices_actions}
    descriptions.update(
        {f"search-{name}": f"browse verified {name}" for name in _CATALOG_COLLECTIONS}
    )
    paths = {target[0]: " ".join(path) for path, target in _COMMAND_PATHS.items()}
    paths.update({f"search-{name}": f"catalog {name}" for name in _CATALOG_COLLECTIONS})
    width = max(len(paths.get(name, name)) for name in descriptions)
    lines = []
    for heading, names in _COMMAND_GROUPS:
        lines.extend(("", heading + ":"))
        for name in names:
            if name in descriptions:
                label = paths.get(name, name)
                lines.append(f"  {label:<{width}}  {descriptions.pop(name)}")
    if descriptions:
        lines.extend(("", "Other commands:"))
        for name, description in descriptions.items():
            label = paths.get(name, name)
            lines.append(f"  {label:<{width}}  {description}")
    lines.extend(
        (
            "",
            "Examples:",
            "  viper save                              Publish unsaved artifacts",
            "  viper save --plan                       Preview pending publication",
            "  viper catalog atlas                     Find an artifact",
            "  viper catalog runs --since 24h          Find recent runs",
            "  viper catalog status --artifact atlas   Check local/cloud availability",
            "  viper env doctor                        Diagnose the environment",
            "",
            "Use viper help COMMAND (or viper COMMAND --help) for options.",
        )
    )
    return "\n".join(lines).lstrip()


def _help_parser(parser: ArgumentParser, words: list[str]) -> ArgumentParser:
    """Resolve a command path, without dispatching or interpreting operands."""
    for word in words:
        commands = next(
            (
                action
                for action in parser._actions
                if isinstance(action, argparse._SubParsersAction)
            ),
            None,
        )
        if commands is None or word not in commands.choices:
            choices = () if commands is None else tuple(commands.choices)
            matches = get_close_matches(word, choices, n=1, cutoff=0.5)
            suggestion = f" Did you mean '{matches[0]}'?" if matches else ""
            raise CliParseError(f"Unknown command '{word}'.{suggestion}")
        parser = commands.choices[word]
    return parser


class ViperArgumentParser(ArgumentParser):
    """Raise parser failures so JSON mode retains one-document output."""

    def __init__(self, *args, **kwargs):
        """Disable partial spellings so the command grammar is exact."""
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def parse_args(self, args=None, namespace=None):
        """Accept only public command paths at the root parser."""
        if self.prog == "viper":
            words = list(sys.argv[1:] if args is None else args)
            prefix = ["--json"] if words[:1] == ["--json"] else []
            args = [*prefix, *_command_path(words[len(prefix) :])]
        return super().parse_args(args, namespace)

    def error(self, message: str) -> NoReturn:
        """Convert one argparse syntax error into a catchable exception."""
        raise CliParseError(message)


def add_root(
    parser: ArgumentParser, name: RootArg = "root", *, infer_from_path: bool = False
) -> None:
    """Add one workspace-root option with current-directory discovery."""
    option = {"root": "--root", "left_root": "--left", "right_root": "--right"}[name]
    parser.add_argument(
        option,
        dest=name,
        type=Path,
        default=None if infer_from_path else Path.cwd(),
        help=(
            "workspace directory (default: discover from the selected path, "
            "or the current directory when a path is absent)"
            if infer_from_path
            else "workspace directory (default: discover from the current directory)"
        ),
    )


def _add_source_trust(parser: ArgumentParser, *, required: bool = False) -> None:
    """Accept repositories explicitly approved by the user to supply code."""
    parser.add_argument(
        "--trust",
        dest="trusted_source_repositories",
        metavar="REPOSITORY",
        action="append",
        default=argparse.SUPPRESS,
        required=required,
        help=(
            "repository URL approved to supply executable code; repeat for each "
            "repository (required; supply at least one URL)"
            if required
            else "additional repository URL approved to supply executable code; "
            "repeat as needed (default: current workspace source only)"
        ),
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


def _compare_runs_summary(response: CompareRunsSuccess) -> dict[str, Any]:
    """Summarize meaningful settings and output changes in a comparison."""
    result = response.result
    order: dict[str, int] = {}
    for change in result.changes:
        match = re.match(r"run_spec\.stages\[(\d+)\]\.spec(?:\.|$)", change.path)
        if match:
            for value in (change.left, change.right):
                if isinstance(value, str):
                    stage = re.search(r"(?:^|/)stages/([^/]+)/spec\.yaml$", value)
                    if stage:
                        order.setdefault(stage[1], int(match[1]))

    def stage_id(change: Change) -> str:
        """Find the stage named in a comparison path."""
        match = _STAGE.match(change.path)
        return match[1] if match else ""

    def rank(change: Change) -> tuple[int, bool, str]:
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
        **result.model_dump(mode="json", include={"left_run_id", "right_run_id"}),
        "identical": result.identical,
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


_SEARCH_FILTERS = {
    "search-runs": (("status", "statuses", "run status"),),
    "catalog": (
        ("artifact", "artifact_names", "output name"),
        ("stage", "stage_ids", "producer stage ID"),
        ("role", "data_roles", "data role"),
        ("metric", "metric_ids", "metric ID"),
        ("origin", "origins", "measurement origin"),
        ("benchmark", "benchmark_ids", "benchmark ID"),
        ("status", "statuses", "run or benchmark status"),
    ),
    "search-artifacts": (
        ("artifact", "artifact_names", "output name"),
        ("stage", "stage_ids", "producer stage ID"),
        ("role", "data_roles", "data role: train, tune, test, or benchmark"),
    ),
    "search-measurements": (
        ("metric", "metric_ids", "metric ID"),
        ("stage", "stage_ids", "producer stage ID"),
        ("origin", "origins", "measurement origin"),
    ),
    "search-benchmarks": (
        ("benchmark", "benchmark_ids", "benchmark ID"),
        ("metric", "metric_ids", "metric ID"),
        ("status", "statuses", "benchmark status"),
    ),
}
_QUERY_FIELDS = {
    field for filters in _SEARCH_FILTERS.values() for _, field, _ in filters
} | {"run_ids", "variant_ids", "experiment_id", "limit", "cursor", "kind", "sha256"}


def _add_catalog_filters(parser: ArgumentParser, command: str) -> None:
    """Expose common selectors without requiring users to construct JSON."""
    for flag, field, meaning in (
        ("run", "run_ids", "full run ID"),
        ("variant", "variant_ids", "variant ID"),
        *_SEARCH_FILTERS[command],
    ):
        parser.add_argument(
            f"--{flag}",
            dest=field,
            action="append",
            default=argparse.SUPPRESS,
            metavar=flag.upper(),
            help=f"exact {meaning}; repeat to include several values",
        )
    parser.add_argument(
        "--experiment",
        dest="experiment_id",
        default=argparse.SUPPRESS,
        help="exact experiment ID",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=argparse.SUPPRESS,
        help="maximum items per query page, 1 through 500 "
        f"(default: {20 if command == 'catalog' else 50})",
    )
    parser.add_argument(
        "--cursor",
        default=argparse.SUPPRESS,
        help="continue a returned page using the same filters (default: first page)",
    )


def build_parser() -> ArgumentParser:
    """Build the VIPER command parser and its API subcommands."""
    parser = ViperArgumentParser(
        prog="viper",
        description="Discover, inspect, and manage reproducible experiment evidence.",
        usage="viper [--json] COMMAND [ARGS]",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="emit one compact typed result or failure on stdout",
    )
    commands = parser.add_subparsers(
        dest="command",
        required=True,
        metavar="COMMAND",
        help=argparse.SUPPRESS,
    )

    def rooted(
        name: str,
        help_text: str,
        *paths: str,
        roots: tuple[RootArg, ...] = ("root",),
        infer: bool = False,
        trust: Literal["optional", "required"] | None = None,
    ) -> ArgumentParser:
        """Build the common workspace-path and source-trust CLI grammar."""
        command = commands.add_parser(
            name,
            help=help_text,
            description=help_text,
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        for path in paths:
            run_selector = name in {
                "verify-run",
                "lineage",
                "compare-runs",
                "export-run",
            }
            command.add_argument(
                path,
                type=str if run_selector else Path,
                help=(
                    "artifact member, full run ID, resolved run YAML path or run URI"
                    if name == "lineage"
                    else "full run ID, resolved run YAML path, or viper:// run URI"
                    if run_selector
                    else "saved publication operation JSON path"
                    if path == "operation_path"
                    else f"{path.replace('_', ' ')} YAML path"
                ),
            )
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
        command.add_argument("path", type=Path, help="YAML document to validate")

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
        help="NAME RUN_PATH [STAGE_ID ARTIFACT_NAME]; repeat for each named "
        "input; short form selects the producer estimator "
        "(default: no explicit input selections)",
    )
    freeze.add_argument(
        "--output",
        help="terminal output name (default: infer from the stage)",
    )

    for name, operand, help_text in (
        ("stage", "path", "execute a frozen stage as a complete run"),
        ("run", "path", "execute and verify one complete run"),
        ("retry", "path", "append an attempt to a failed run"),
        ("execute-benchmark", "path", "execute benchmark confirmation"),
    ):
        rooted(name, help_text, operand, infer=True, trust="optional").add_argument(
            "--timeout",
            dest="timeout_seconds",
            type=float,
            help="positive time limit for each stage or metric worker "
            "(default: wait without a time limit)",
        )

    run_many = rooted(
        "run-many",
        "execute several frozen run plans with bounded concurrency",
        infer=True,
        trust="optional",
    )
    run_many.add_argument(
        "run_specs",
        nargs="+",
        type=Path,
        help="one or more frozen run-plan YAML paths",
    )
    run_many.add_argument(
        "--workers",
        dest="max_concurrency",
        type=int,
        default=1,
        help="maximum simultaneous runs, at least 1 (default: 1)",
    )
    run_many.add_argument(
        "--timeout",
        dest="timeout_seconds",
        type=float,
        help="positive time limit for each stage or metric worker "
        "(default: wait without a time limit)",
    )
    run_many.add_argument(
        "--failfast",
        dest="stop_on_failure",
        action="store_true",
        help="stop scheduling further runs after a failure "
        "(default: continue scheduling)",
    )

    catalog_refresh = rooted(
        "catalog-refresh",
        "verify terminal runs and rebuild the local catalog",
        infer=True,
        trust="required",
    )
    catalog_refresh.add_argument(
        "run_paths",
        nargs="+",
        type=Path,
        help="terminal run YAML paths to verify and index",
    )
    catalog_refresh.add_argument(
        "--benchmarks",
        dest="benchmark_paths",
        nargs="*",
        type=Path,
        default=[],
        help="benchmark-result YAML paths to index with their runs "
        "(default: no benchmark results)",
    )

    rooted("catalog-sync", "verify and index new cloud results", trust="optional")

    catalog = rooted(
        "catalog", "browse recent verified artifacts and provenance", infer=True
    )
    catalog.add_argument(
        "selector",
        nargs="?",
        help="collection (artifacts, runs, measurements, benchmarks), or exact "
        "artifact name, digest, run ID or path",
    )
    catalog.add_argument(
        "member",
        nargs="?",
        help="optional exact selector after a collection name",
    )
    catalog.add_argument(
        "--since",
        help="run completion window: 30m, 2h, 7d, 1w, "
        "or an absolute ISO-8601 UTC timestamp",
    )
    catalog.add_argument(
        "--query",
        type=parse_query,
        default={},
        help="advanced typed query JSON for the selected collection",
    )
    catalog.add_argument(
        "--details",
        dest="show_paths",
        action="store_true",
        help="include exact manifest and artifact member paths and SHA-256 digests",
    )
    catalog.add_argument(
        "--kind",
        choices=("file", "bundle"),
        default=argparse.SUPPRESS,
        help="restrict artifacts to files or bundles",
    )
    catalog.add_argument(
        "--sha256",
        default=argparse.SUPPRESS,
        help="exact artifact member content digest",
    )
    _add_catalog_filters(catalog, "catalog")
    catalog.epilog = (
        "Collections: artifacts, runs, measurements, benchmarks\n\n"
        "Examples:\n"
        "  viper catalog --since 24h\n"
        "  viper catalog control_programs --details\n"
        "  viper catalog runs --since 7d\n"
        "  viper catalog measurements --metric loss\n"
        "  viper catalog experiments/.../resolved.yaml\n"
        "  viper catalog trace RUN_ID --trust REPOSITORY\n\n"
        "Management:\n"
        "  catalog sync       Index published results\n"
        "  catalog refresh    Rebuild the verified index\n"
        "  catalog status     Inspect storage availability\n"
        "  catalog policy     Set artifact retention\n"
        "  catalog restore    Recover published artifacts\n"
        "  catalog trace      Verify generating source and dependencies"
    )

    paper = commands.add_parser(
        "paper", help="build or verify a paper from VIPER results"
    )
    paper_commands = paper.add_subparsers(dest="paper_command", required=True)
    for action, description in (
        ("build", "verify claims and build the paper PDF"),
        ("verify", "check the existing PDF against its claims"),
    ):
        command = paper_commands.add_parser(action, help=description)
        add_root(command)
        if action == "build":
            command.add_argument(
                "--logo",
                action="store_true",
                help="add the VIPER coil to the last page",
            )
        command.add_argument(
            "bindings",
            nargs="?",
            type=Path,
            default=argparse.SUPPRESS,
            help="trusted Python file to execute relative to the workspace "
            "(default: paper/bindings.py)",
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
    add_root(journal_publish, infer_from_path=True)
    _add_source_trust(journal_publish, required=True)
    journal_publish.add_argument(
        "resolved_run",
        type=Path,
        help="terminal run YAML whose journal will be encoded",
    )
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
        help="immutable knowledge manifest reference as JSON; repeat to include "
        "several (default: no explicit heads)",
    )
    knowledge_search = knowledge_commands.add_parser(
        "search",
        help="run one exact knowledge query",
    )
    add_root(knowledge_search)
    knowledge_search.add_argument(
        "--query",
        type=parse_query,
        required=True,
        help="required typed knowledge query JSON, including its kind discriminator",
    )
    knowledge_publish = knowledge_commands.add_parser(
        "publish",
        help="publish one typed knowledge record",
    )
    add_root(knowledge_publish)
    knowledge_publish.add_argument(
        "record",
        type=parse_query,
        help="typed knowledge record as one JSON object",
    )

    mcp = rooted("mcp", "serve the typed VIPER API over local MCP stdio", infer=True)
    mcp.add_argument(
        "--access",
        choices=("read", "execute"),
        default="read",
        help="read exposes observation tools; execute also permits mutation "
        "(default: read)",
    )

    export = rooted(
        "export-run",
        "write one terminal run as a portable verified evidence bundle",
        "resolved_run",
        infer=True,
        trust="required",
    )
    export.add_argument(
        "--output",
        type=Path,
        required=True,
        help="required new destination directory for the verified evidence bundle",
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

    save = rooted("save", "publish all unsaved tracked artifacts and wait")
    save.add_argument(
        "--plan", action="store_true", help="show pending work without uploading"
    )
    save.add_argument(
        "--timeout",
        dest="timeout_seconds",
        type=float,
        help="maximum wait for publication (default: wait until finished)",
    )
    save.epilog = (
        "Uses the workspace's configured ViperCloud destination. Existing verified "
        "copies are reused; unfinished publication operations are resumed.\n"
        "Examples:\n"
        "  viper save\n"
        "  viper save --plan\n"
        "  viper save --timeout 600 --json"
    )

    restore = rooted(
        "restore", "restore verified artifacts from one successful run", infer=True
    )
    restore.add_argument(
        "run_reference",
        help="full run ID, successful run YAML path, or immutable viper:// run URI",
    )
    restore.add_argument(
        "--artifact",
        "--artifacts",
        dest="artifacts",
        nargs="+",
        default=[],
        type=parse_artifact_selector,
        metavar="STAGE.ARTIFACT",
        help="exact stage/output selections (default: all outputs from the "
        "successful attempt)",
    )
    restore.add_argument(
        "--output",
        type=Path,
        help="destination inside the workspace; one file uses this exact path, "
        "multiple files use it as a directory (default: recorded file paths)",
    )
    restore.epilog = (
        "Restore verifies sources and copies synchronously before returning. New\n"
        "destinations are independent user-owned copies; matching files are reused\n"
        "and conflicting bytes cause an error. Large copies and local hashing may\n"
        "remain quiet until completion. Use artifact-policy to manage retention.\n"
        "See also: viper catalog policy --help; viper catalog status --help"
    )

    artifact_policy = rooted(
        "artifact-policy", "set local artifact storage policy", infer=True
    )
    selection = artifact_policy.add_mutually_exclusive_group(required=True)
    selection.add_argument(
        "path",
        nargs="?",
        type=Path,
        help="successful run YAML path; choose this or --run",
    )
    selection.add_argument(
        "--run",
        dest="run_id",
        metavar="RUN_ID",
        help="full catalog run ID; choose this or path; use --artifact for "
        "runs with several indexed outputs",
    )
    artifact_policy.add_argument(
        "--artifact",
        type=parse_retention_selector,
        metavar="STAGE.ARTIFACT|NAME",
        help=(
            "NAME or STAGE.ARTIFACT; a bare name must be unique across stages "
            "(default with path: run estimator; with --run: sole indexed output)"
        ),
    )
    preferences = artifact_policy.add_mutually_exclusive_group(required=True)
    for preference, effect in (
        (
            "keep",
            "save keep, then synchronously verify or restore every member; "
            "protect the shared bytes from cleanup",
        ),
        (
            "offload",
            "save permission to remove eligible managed copies; "
            "wake the existing cleanup worker",
        ),
        (
            "inherit",
            "follow the current storage.offload workspace setting "
            "(its default is false, meaning keep); wake the cleanup worker",
        ),
    ):
        preferences.add_argument(
            f"--{preference}",
            dest="preference",
            action="store_const",
            const=preference,
            help=effect,
        )
    artifact_policy.epilog = (
        "Choose exactly one of --keep, --offload, or --inherit; there is no\n"
        "implicit policy change. Every choice verifies producer evidence and saves\n"
        "policy synchronously. Keep can restore or hash large files before the\n"
        "final result appears; an error after saving keep leaves that preference.\n\n"
        "Offload is permission, rather than immediate deletion. Worker cleanup\n"
        "requires completed publication, verified backing, released readers and\n"
        "an unchanged managed copy. Another artifact's keep protects shared bytes.\n"
        "Existing uploads and cleanup run in the detached publication worker.\n\n"
        "Examples (replace RUN_ID with a full ID from catalog):\n"
        "  viper catalog policy --run RUN_ID --artifact atlas --keep\n"
        "  viper catalog status --run RUN_ID --artifact atlas --paths\n"
        "  viper catalog policy --run RUN_ID --artifact atlas --inherit\n\n"
        "See also: viper catalog artifacts --help; viper publication status --help\n"
        "Guide: https://github.com/pvd232/viper/blob/main/docs/how-to/"
        "cloud-storage.md#local-availability-and-retention"
    )

    artifact_status = rooted("artifact-status", "inspect indexed artifact storage")
    artifact_status.add_argument(
        "--query",
        type=parse_query,
        default={},
        help="artifact query JSON; a nonempty object selects paged mode "
        "(default: {}, all matches, 50 per page)",
    )
    _add_catalog_filters(artifact_status, "search-artifacts")
    artifact_status.add_argument(
        "--paths",
        dest="show_paths",
        action="store_true",
        help="show member states, absolute local paths and full recorded remote "
        "addresses (default: compact table; --json keeps the typed JSON result)",
    )
    artifact_status.epilog = (
        "Observe saved policy, local file metadata and recorded backing without\n"
        "restoring, hashing payloads, or contacting remote storage. Recorded remote\n"
        "evidence describes earlier verification; current remote availability "
        "is unknown.\n\n"
        "One --run and optional --artifact select one unique indexed output; use\n"
        "STAGE.ARTIFACT to resolve a repeated name. --stage, --role, --limit,\n"
        "--cursor, a nonempty --query, or repeated run/name flags select a page;\n"
        "use separate --stage and --artifact name filters in paged mode.\n"
        "Repeated values are alternatives; different filters intersect. Define each\n"
        "field once through --query or flags, and keep filters when using --cursor.\n\n"
        "PREFERENCE is saved per artifact. POLICY resolves that preference against\n"
        "the workspace default. LOCAL counts unchanged members; 'shared' means\n"
        "another reference protects bytes despite this artifact's offload policy.\n"
        "--paths and JSON expose per-member offload permission; deletion also\n"
        "requires publication, reader and ownership checks.\n\n"
        "Examples (replace RUN_ID with a full ID from catalog):\n"
        "  viper catalog status --artifact atlas\n"
        "  viper catalog status --run RUN_ID --artifact atlas --paths\n"
        "  viper --json artifact-status --run RUN_ID --artifact atlas\n\n"
        "See also: viper catalog artifacts --help; viper catalog policy --help"
    )

    rooted(
        "plan-diff",
        "compare two complete frozen run plans",
        "left_run_spec",
        "right_run_spec",
        roots=("left_root", "right_root"),
        infer=True,
    )

    rooted("workspace-status", "summarize tracked evidence and cloud publication")
    status = rooted("status", "show workspace status or inspect one run")
    selection = status.add_mutually_exclusive_group()
    selection.add_argument(
        "path",
        nargs="?",
        type=Path,
        help="attempt journal path (omit for workspace status)",
    )
    selection.add_argument(
        "--run",
        dest="run_id",
        help="full local run ID whose latest journal will be read",
    )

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
        "--summary",
        dest="summary_output",
        type=Path,
        help="also write a compact JSON summary with low-signal changes filtered "
        "out (default: no summary file)",
    )

    for name, help_text in (
        ("verify-run", "verify one terminal resolved run"),
        ("verify-benchmark", "verify one benchmark result"),
        ("verify-pointer", "verify one promoted artifact pointer"),
        ("lineage", "return the verified upstream lineage of one run"),
    ):
        command = rooted(name, help_text, "path", infer=True, trust="required")
        if name == "lineage":
            command.set_defaults(human=True)
            command.add_argument(
                "--artifact",
                type=parse_artifact_selector,
                metavar="STAGE.ARTIFACT",
                help="focus the graph on one artifact",
            )

    schema = commands.add_parser("schema", help="return one public JSON Schema")
    schema.add_argument("name", help="public schema name listed by viper capabilities")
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
        help="Python import package (default: normalized workspace directory name)",
    )
    # Human help names the real public command, even when the internal parser
    # has a different operation key.
    for path, target in _COMMAND_PATHS.items():
        commands.choices[target[0]].prog = "viper " + " ".join(path)
    parser.epilog = _command_help(commands)
    return parser


_CLI_COMMAND_OVERRIDES: dict[OperationName, str] = {
    "validate_run_spec": "validate-run",
    "execute_stage": "stage",
    "get_schema": "schema",
    "get_capabilities": "capabilities",
    "init_workspace": "init",
}
CLI_OPERATION_REGISTRY = {
    _CLI_COMMAND_OVERRIDES.get(operation, operation.replace("_", "-")): operation
    for operation in OPERATIONS
}


def _catalog_window(value: str) -> str:
    """Resolve a relative window once, or accept a timezone-aware absolute cutoff."""
    relative = re.fullmatch(r"([1-9][0-9]*)([mhdw])", value)
    try:
        if relative:
            amount, unit = relative.groups()
            seconds = int(amount) * {"m": 60, "h": 3600, "d": 86400, "w": 604800}[unit]
            cutoff = datetime.now(UTC) - timedelta(seconds=seconds)
        else:
            cutoff = datetime.fromisoformat(value)
            if cutoff.tzinfo is None:
                raise ValueError("timezone required")
        return cutoff.astimezone(UTC).isoformat()
    except (ValueError, OverflowError) as exc:
        raise CliParseError(
            "--since requires a positive duration (30m, 2h, 7d, 1w) "
            "or a timezone-aware ISO timestamp"
        ) from exc


def _catalog_logical_path(selector: str, root: Path | None) -> tuple[str, Path]:
    """Normalize a workspace path without accessing the selected artifact bytes."""
    path = Path(selector)
    try:
        explicit = root is not None
        root = (root or find_root(path if path.is_absolute() else Path.cwd())).resolve()
        if path.is_absolute():
            absolute = path.resolve()
        elif explicit or path.parts[0] in {"experiments", "artifacts", "runs"}:
            absolute = (root / path).resolve()
        else:
            absolute = path.resolve()
        return absolute.relative_to(root).as_posix(), root
    except (RootError, ValueError, OSError) as exc:
        raise CliParseError(
            f"selector must be a path inside the workspace: {selector}"
        ) from exc


def _catalog_command(values: dict[str, Any]) -> str:
    """Translate the convenient browser into the existing typed query operations."""
    selector = values.pop("selector")
    member = values.pop("member")
    kind = None
    if selector in _CATALOG_COLLECTIONS:
        kind, selector = selector, member
    elif member is not None:
        raise CliParseError("a second selector requires a catalog collection")
    since = values.pop("since")
    query = values["query"].copy()
    if kind is None:
        if "benchmark_ids" in values:
            kind = "benchmarks"
        elif "metric_ids" in values or "origins" in values:
            kind = "measurements"
        elif "statuses" in values:
            kind = "runs"

    def add(field: str, value: Any) -> None:
        if field in query or field in values:
            raise CliParseError(f"{field} specified more than once")
        query[field] = value

    if selector:
        if re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", selector):
            add("run_ids", [selector])
            kind = kind or (
                "artifacts"
                if "artifact_names" in values or "stage_ids" in values
                else "runs"
            )
        elif re.fullmatch(r"[0-9a-fA-F]{64}", selector):
            add("sha256", selector.lower())
            kind = kind or "artifacts"
        elif "/" in selector or selector.endswith(".yaml"):
            path = Path(selector)
            logical, root = _catalog_logical_path(selector, values["root"])
            values["root"] = root
            if path.name == "resolved.yaml":
                add("run_path", logical)
                kind = kind or (
                    "artifacts"
                    if "artifact_names" in values or "stage_ids" in values
                    else "runs"
                )
            else:
                add("path", logical)
                kind = kind or "artifacts"
        elif kind == "measurements":
            add("metric_ids", [selector])
        elif kind == "benchmarks":
            add("benchmark_ids", [selector])
        elif kind == "runs":
            add("experiment_id", selector)
        else:
            add("artifact_names", [selector])
            kind = kind or "artifacts"
    if since is not None:
        add("completed_after", _catalog_window(since))
    query.setdefault("newest_first", True)
    if "limit" not in query and "limit" not in values:
        query["limit"] = 20
    values["query"] = query
    return "search-" + (kind or "artifacts")


def _operation_and_payload(
    arguments: argparse.Namespace,
) -> tuple[OperationName, dict[str, Any]]:
    """Map parsed command arguments onto one API operation."""
    values = vars(arguments).copy()
    command = values.pop("command")
    values.pop("json_output")
    if command == "env":
        command = f"env-{values.pop('environment_command')}"
    if command == "paper":
        command = f"{values.pop('paper_command')}-paper"
    if command == "knowledge":
        knowledge_command = values.pop("knowledge_command")
        if knowledge_command == "refresh":
            values["heads"] = values.pop("head")
            command = "knowledge-refresh"
        elif knowledge_command == "journal":
            command = "publish-run-journal"
        else:
            command = f"{knowledge_command}-knowledge"
    if command == "status" and not values.get("path") and not values.get("run_id"):
        command = "workspace-status"
        values.pop("path", None)
        values.pop("run_id", None)
    if command == "catalog":
        command = _catalog_command(values)
    operation = CLI_OPERATION_REGISTRY[command]
    if operation == "restore":
        reference = values.pop("run_reference")
        values["run_reference"] = (
            {"kind": "viper_cloud_uri", "uri": reference}
            if reference.startswith("viper://")
            else {"kind": "run_id", "run_id": reference}
            if re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", reference)
            else {"kind": "local_path", "path": reference}
        )
        selectors = []
        for stage_id, artifact_name in values.pop("artifacts"):
            selectors.append({"stage_id": stage_id, "artifact_name": artifact_name})
        values["artifacts"] = selectors
        values["repository_root"] = values.pop("root")
    if operation in {
        "search_artifacts",
        "artifact_status",
        "search_runs",
        "search_measurements",
        "search_benchmarks",
    }:
        explicit_query = bool(values["query"])
        query = values["query"].copy()
        for field in sorted(_QUERY_FIELDS):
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
    values.pop("human", None)
    if command == "lineage":
        values.pop("artifact", None)
    values.pop("summary_output", None)
    values.pop("show_paths", None)
    return operation, values


def _artifact_completion_times(
    result: Response[Literal["search_artifacts"], CatalogPage[CatalogArtifact]],
    root: Path | None,
) -> tuple[dict[str, datetime], tuple[str, ...]]:
    """Read completion times together for the artifact page's immutable run records."""
    pending = {document_digest(item.run) for item in result.result.items}
    completed: dict[str, datetime] = {}
    query: dict[str, Any] = {
        "run_ids": sorted({str(item.run_id) for item in result.result.items}),
        "limit": 500,
    }
    while pending:
        response = dispatch("search_runs", {"root": root, "query": query})
        if isinstance(response, ViperFailure):
            return completed, (f"Completion times unavailable: {response.message}",)
        assert isinstance(response, Response) and response.operation == "search_runs"
        for run in response.result.items:
            key = document_digest(run.run)
            if key in pending:
                completed[key] = run.completed_at
                pending.remove(key)
        if response.result.next_cursor is None:
            break
        query["cursor"] = response.result.next_cursor
    return completed, (
        ("Some completion times are absent from the catalog.",) if pending else ()
    )


def _render_lineage(graph: RunLineage, focus: tuple[str, str] | None) -> str:
    """Display dependencies, optionally restricted to the selected upstream graph."""
    nodes = {node.node_id: node for node in graph.nodes}
    selected = set(nodes)
    if focus is not None:
        target = f"artifact:{focus[0]}:{focus[1]}"
        if target not in nodes:
            raise CliParseError(
                f"artifact {focus[0]}.{focus[1]} is absent from run {graph.run_id}"
            )
        selected = {target}
        pending = [target]
        while pending:
            current = pending.pop()
            for edge in graph.edges:
                if edge.target == current and edge.source not in selected:
                    selected.add(edge.source)
                    pending.append(edge.source)
    lines = [f"Run {graph.run_id} · verified lineage"]
    for node in graph.nodes:
        if node.node_id not in selected or node.kind != "stage":
            continue
        lines.append(f"\n{node.node_id.removeprefix('stage:')}")
        if node.implementation is not None:
            source = node.implementation
            lines.append(f"  function: {source.path}:{source.symbol}")
            lines.append(f"  source sha256:{source.sha256}")
        elif node.path:
            lines.append(f"  stage specification: {node.path}")
        for edge in graph.edges:
            if edge.target == node.node_id and edge.source in selected:
                upstream = nodes[edge.source]
                lines.append(
                    f"  {edge.relation}: {upstream.node_id} · {upstream.path or '-'}"
                )
                for parent in graph.edges:
                    if parent.target == upstream.node_id and parent.source in selected:
                        dependency = nodes[parent.source]
                        lines.append(
                            f"    {parent.relation}: {dependency.node_id}"
                            f" · {dependency.path or '-'}"
                        )
            elif edge.source == node.node_id and edge.target in selected:
                output = nodes[edge.target]
                lines.append(
                    f"  {edge.relation}: {output.node_id} · {output.path or '-'}"
                )
    return "\n".join(lines)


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
    elif isinstance(result, ViperFailure):
        print(f"Error: {result.message} [{result.code}]", file=sys.stderr)
        if result.operation == "env_doctor" and "diagnosis" in result.details:
            diagnosis = PythonEnvironmentDiagnosis.model_validate(
                result.details["diagnosis"]
            )
            print(render_environment(diagnosis), file=sys.stderr)
        for key, value in result.details.items():
            if result.operation == "env_doctor" and key == "diagnosis":
                continue
            print(f"  {key}: {value}", file=sys.stderr)
        for warning in result.warnings:
            print(f"Warning: {warning}", file=sys.stderr)
    elif isinstance(result, EnvDoctorSuccess):
        print(render_environment(result.result))
    elif isinstance(
        result, SearchRunsSuccess | SearchMeasurementsSuccess | SearchBenchmarksSuccess
    ):
        print(render_catalog_page(result.result))
        for warning in result.warnings:
            print(f"Warning: {warning}", file=sys.stderr)
    elif isinstance(result, ArtifactPolicySuccess):
        print(
            f"Artifact policy: {result.artifact.stage_id}."
            f"{result.artifact.artifact_name} · {result.preference}"
        )
    elif isinstance(result, RestoreSuccess):
        for artifact in result.result.artifacts:
            print(f"{artifact.selector.stage_id}.{artifact.selector.artifact_name}:")
            for file in artifact.files:
                print(f"  {file.status.replace('_', ' ')} · {file.path}")
    elif isinstance(result, CatalogSyncSuccess | CatalogRefreshSuccess):
        catalog = result.result
        print(f"Catalog: {catalog.accepted} accepted · {catalog.rejected} rejected")
        print(f"Database: {catalog.database}")
    elif isinstance(result, RunManySuccess):
        batch = result.result
        for entry in batch.runs:
            print(
                f"{entry.run_id} · {entry.variant_id}/{entry.replicate_id}"
                f" · {entry.status}"
            )
            if entry.failure:
                print(f"  {entry.failure.message}")
            elif entry.skip_reason:
                print(f"  {entry.skip_reason}")
        if batch.publication_path:
            print(f"Publication: {batch.publication_path}")
    elif isinstance(result, PreflightSuccess):
        report = result.result
        print(f"Preflight: {'ready' if report.ready else 'blocked'}")
        for check in report.checks:
            if check.status != "pass":
                print(f"  {check.status}: {check.target} · {check.message}")
    elif isinstance(result, VerifyRunSuccess):
        print(f"Verified run {result.run_id} · {result.run_status}")
        print(
            f"Stages: {len(result.stage_ids)} · "
            f"Measurements: {result.measurement_count}"
        )
    elif isinstance(result, VerifyBenchmarkSuccess):
        print(
            f"Verified benchmark {result.benchmark_id} · {result.benchmark_status}"
            f" · run {result.run_id}"
        )
    elif isinstance(result, InitWorkspaceSuccess):
        print(f"Initialized workspace: {result.repository_root}")
        for file in result.files:
            print(f"  {file}")
    elif isinstance(result, WorkspaceStatusSuccess):
        status = result.result
        print(f"Workspace: {status.root}")
        print(f"Destination: {status.destination}")
        print(
            f"Snapshots: {status.snapshots} tracked · {status.resident} cloud-backed "
            f"· {status.unsaved} unsaved"
        )
        print(
            f"Publication: {status.active_operations} active · "
            f"{status.pending_operations} pending · {status.failed_operations} failed"
        )
        print(
            f"Ontology: {status.ontology_records} records · "
            f"{status.ontology_bindings} bindings · "
            f"{status.ontology_unsaved_records} records and "
            f"{status.ontology_unsaved_bindings} bindings unpacked"
        )
        if (
            status.unsaved
            or status.pending_operations
            or status.failed_operations
            or status.ontology_unsaved_records
            or status.ontology_unsaved_bindings
        ):
            print("Run viper save to publish pending artifacts.")
    elif isinstance(result, SaveSuccess):
        saved = result.result
        print(
            f"Save: {saved.status} · {saved.resident} already resident · "
            f"{saved.unsaved} snapshot(s) needed saving · "
            f"{saved.pending_operations} pending publication(s)"
        )
        print(
            f"Ontology delta: {saved.ontology_records} records · "
            f"{saved.ontology_bindings} bindings"
        )
        for path in saved.incomplete_operations:
            print(f"  Incomplete: {path}")
        if saved.status == "plan":
            print("Preview only. Run viper save to publish.")
    elif isinstance(result, Response) and result.operation in {
        "build_paper",
        "verify_paper",
    }:
        print(result.result)
    elif isinstance(
        result,
        ExecutionReceipt
        | Response[Literal["search_artifacts"], CatalogPage[CatalogArtifact]]
        | Response[
            Literal["artifact_status"],
            ArtifactStorageStatus | CatalogPage[ArtifactStorageStatus],
        ],
    ):
        if isinstance(result, Response) and result.operation == "search_artifacts":
            print(render_artifacts(result.result, completion_times or {}))
        elif isinstance(result, Response) and result.operation == "artifact_status":
            print(render_artifact_status(result.result, show_paths=show_paths))
        else:
            print(render_execution(result))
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
    if isinstance(result, SaveSuccess) and result.result.status == "incomplete":
        return 1
    if result.operation == "preflight" and not getattr(result, "result").ready:
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse, dispatch, and render one VIPER command."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    boundary = arguments.index("--") if "--" in arguments else len(arguments)
    json_output = "--json" in arguments[:boundary]
    if json_output:
        arguments = [
            "--json",
            *(arg for arg in arguments[:boundary] if arg != "--json"),
            *arguments[boundary:],
        ]
    parser = build_parser()
    help_words = arguments[1:] if json_output else arguments
    expanded = help_words
    try:
        if not arguments or help_words[:1] == ["help"]:
            target = _help_parser(
                parser,
                _command_path(help_words[1:], for_help=True),
            )
            target.print_help()
            return 0
        expanded = _command_path(help_words)
        if not json_output and expanded in (["paper"], ["knowledge"], ["env"]):
            _help_parser(parser, expanded).print_help()
            return 0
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
        message = str(exc)
        # argparse prints every command choice even for a simple typo.
        if "invalid choice:" in message and message.startswith(
            (
                "argument COMMAND:",
                "argument command:",
                "argument paper_command:",
                "argument environment_command:",
                "argument knowledge_command:",
            )
        ):
            message = message.split(" (choose from", 1)[0]
        print(f"Error: {message}", file=sys.stderr)
        path = []
        target = parser
        for word in expanded:
            if word.startswith("-"):
                break
            try:
                target = _help_parser(target, [word])
            except CliParseError as error:
                if not path and "invalid choice:" in message:
                    print(str(error), file=sys.stderr)
                break
            path.append(word)
        suffix = target.prog.removeprefix("viper").strip() if path else ""
        print(f"Try: viper help{(' ' + suffix) if suffix else ''}", file=sys.stderr)
        return 1

    if request is None:
        try:
            serve_stdio = mcp.serve_stdio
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
        serve_stdio(parsed.root, parsed.access)
        return 0

    operation, payload = request
    if (
        operation == "lineage"
        and getattr(parsed, "human", False)
        and "/" in parsed.path
        and not parsed.path.startswith("viper://")
        and Path(parsed.path).name != "resolved.yaml"
    ):
        try:
            logical, root = _catalog_logical_path(parsed.path, payload.get("root"))
            lookup = dispatch(
                "search_artifacts",
                {"root": root, "query": {"path": logical, "limit": 2}},
            )
            if isinstance(lookup, ViperFailure):
                return _render(lookup, json_output=parsed.json_output)
            items = lookup.result.items
            if len(items) != 1 or lookup.result.next_cursor:
                raise CliParseError(
                    "artifact path must identify exactly one catalog occurrence; "
                    "use a run ID with --artifact STAGE.ARTIFACT instead"
                )
            item = items[0]
            focus = (item.stage_id, item.artifact_name)
            if parsed.artifact is not None and parsed.artifact != focus:
                raise CliParseError(
                    "--artifact conflicts with the selected member path"
                )
            parsed.artifact = focus
            payload["path"] = item.run
            payload["root"] = root
        except CliParseError as exc:
            return _render(
                ViperFailure(
                    operation="lineage",
                    origin="cli",
                    code="invalid_request",
                    message=str(exc),
                ),
                json_output=parsed.json_output,
            )
    with machine_output(parsed.json_output):
        if parsed.command == "paper":
            # Bindings may print diagnostics. Reserve stdout for the PDF path or JSON.
            with redirect_stdout(sys.stderr):
                result = dispatch(operation, payload)
        else:
            result = dispatch(operation, payload)
    if isinstance(result, CompareRunsSuccess) and parsed.summary_output is not None:
        _write_json_sidecar(parsed.summary_output, _compare_runs_summary(result))
    completion_times = None
    if (
        isinstance(result, Response)
        and result.operation == "search_artifacts"
        and not parsed.json_output
    ):
        completion_times, warnings = _artifact_completion_times(
            result, payload.get("root")
        )
        result = result.model_copy(update={"warnings": (*result.warnings, *warnings)})
    if (
        isinstance(result, LineageSuccess)
        and getattr(parsed, "human", False)
        and not parsed.json_output
    ):
        try:
            print(_render_lineage(result.result, parsed.artifact))
        except CliParseError as exc:
            return _render(
                ViperFailure(
                    operation="lineage",
                    origin="cli",
                    code="invalid_request",
                    message=str(exc),
                ),
                json_output=False,
            )
        return 0
    if (
        parsed.command == "catalog"
        and not parsed.json_output
        and not isinstance(result, ViperFailure)
    ):
        if isinstance(result, Response):
            if (
                getattr(parsed, "show_paths", False)
                or parsed.member
                or (parsed.selector and parsed.selector not in _CATALOG_COLLECTIONS)
            ):
                for item in result.result.items:
                    if isinstance(item, CatalogArtifact):
                        print(f"{item.stage_id}.{item.artifact_name} · {item.run_id}")
                        print(f"  manifest: {item.run.stored_at.path}")
                        print(f"  kind: {item.kind} · role: {item.data_role}")
                        for member in item.files:
                            print(f"  {member.file.path} · sha256:{member.file.sha256}")
                    elif operation == "search_runs":
                        print(f"{item.run_id} · {item.run.stored_at.path}")
                        print(
                            f"  source: {item.source_commit}"
                            f" · manifest sha256:{item.run.sha256}"
                        )
                        print(f"  environment sha256:{item.env_sha256}")
            cutoff = payload["query"].get("completed_after")
            if cutoff and result.result.next_cursor:
                print(f"Continue using --since {cutoff} and the cursor below.")
    return _render(
        result,
        json_output=parsed.json_output,
        completion_times=completion_times,
        show_paths=getattr(parsed, "show_paths", False),
    )


if __name__ == "__main__":
    raise SystemExit(main())
