"""Expose VIPER API operations through the installed command."""

from __future__ import annotations

import argparse
import json
import math
import re
import shlex
import sys
from argparse import ArgumentParser
from contextlib import redirect_stdout
from datetime import UTC, date, datetime, time, timedelta
from difflib import get_close_matches
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Literal, NoReturn

from . import _benchmark_cli
from . import ontology as o
from ._cli_render import (
    CliFormatter,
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
    CatalogPullSuccess,
    CatalogRebuildSuccess,
    CatalogScanSuccess,
    CatalogTagsSuccess,
    CatalogTagSuccess,
    CompareRunsSuccess,
    EnvDoctorSuccess,
    ExportPointerSuccess,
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
    SearchResultsSuccess,
    SearchRunsSuccess,
    SuccessModel,
    VerifyBenchmarkSuccess,
    VerifyRunSuccess,
    ViperFailure,
    WorkspaceStatusSuccess,
    dispatch,
    result_json_bytes,
)
from .artifact_values import ArtifactPointer, StageArtifactRef
from .catalog import (
    ArtifactQuery,
    BenchmarkQuery,
    CatalogResult,
    MeasurementQuery,
    RunQuery,
    _query_key,
)
from .inspection import Change, RunLineage
from .publication import MetricCitation, ResultCitation, _citation_value
from .references import resolve_snapshot_file_ref
from .repository import RootError, find_root
from .runtime import PythonEnvironmentDiagnosis
from .serialization import document_digest, write_synchronized
from .storage import ArtifactStore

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
            "catalog-pull",
            "catalog-tags",
            "catalog-tag",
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
            "finalize-run",
            "status",
            "preflight",
            "freeze-stage-plan",
            "execute-benchmark",
            "benchmarks",
        ),
    ),
    (
        "Find and inspect evidence",
        (
            "search-runs",
            "search-results",
            "search-measurements",
            "search-benchmarks",
            "compare-runs",
            "plan-diff",
            "lineage",
            "export-pointer",
            "export-run",
            "catalog-rebuild",
            "catalog-scan",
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
    ("catalog", "pull"): ("catalog-pull",),
    ("catalog", "scan"): ("catalog-scan",),
    ("catalog", "tags"): ("catalog-tags",),
    ("catalog", "tag"): ("catalog-tag",),
    ("catalog", "rebuild"): ("catalog-rebuild",),
    ("catalog", "locate"): ("artifact-status",),
    ("catalog", "retention"): ("artifact-policy",),
    ("catalog", "restore"): ("restore",),
    ("run", "trace"): ("lineage",),
    ("run", "many"): ("run-many",),
    ("run", "compare"): ("compare-runs",),
    ("plan", "diff"): ("plan-diff",),
    ("run", "export"): ("export-run",),
    ("export", "pointer"): ("export-pointer",),
    ("run", "finalize"): ("finalize-run",),
    ("verify", "run"): ("verify-run",),
    ("validate", "run"): ("validate-run",),
    ("stage", "freeze"): ("freeze-stage-plan",),
    ("validate", "stage"): ("validate-stage",),
    ("validate", "resolved-stage"): ("validate-resolved-stage",),
    ("benchmark", "execute"): ("execute-benchmark",),
    ("verify", "benchmark"): ("verify-benchmark",),
    ("verify", "pointer"): ("verify-pointer",),
    ("publication", "progress"): ("publication-status",),
    ("publication", "retry"): ("retry-publication",),
    ("workspace", "summary"): ("workspace-status",),
    ("run", "progress"): ("status",),
    ("plan", "check"): ("preflight",),
}
_CATALOG_COLLECTIONS = ("artifacts", "runs", "results", "measurements", "benchmarks")


def _command_path(words: list[str], *, for_help: bool = False) -> list[str]:
    """Translate canonical command paths to private parser operation names."""
    if len(words) >= 2:
        if words[0] == "catalog" and words[1] in {
            "status",
            "policy",
            "refresh",
            "sync",
            "trace",
        }:
            replacement = {
                "status": "catalog locate",
                "policy": "catalog retention",
                "refresh": "catalog rebuild",
                "sync": "catalog pull",
                "trace": "run trace",
            }[words[1]]
            raise CliParseError(
                f"Unknown command 'catalog {words[1]}'. Use 'viper {replacement}'."
            )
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
            "  viper catalog locate atlas   Check local/cloud availability",
            "  viper env check                        Diagnose the environment",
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
            if words[len(prefix) : len(prefix) + 1] == ["--version"]:
                try:
                    installed = version("viper-provenance")
                except PackageNotFoundError as error:
                    raise CliParseError(
                        "VIPER package metadata is unavailable"
                    ) from error
                print(f"{self.prog} {installed}")
                self.exit(0)
            args = [*prefix, *_command_path(words[len(prefix) :])]
        return super().parse_args(args, namespace)

    def error(self, message: str) -> NoReturn:
        """Convert one argparse syntax error into a catchable exception."""
        raise CliParseError(message)


def add_root(
    parser: ArgumentParser, name: RootArg = "root", *, infer_from_path: bool = False
) -> None:
    """Add one workspace-root option with current-directory discovery."""
    option = {
        "root": "--root",
        "left_root": "--left-root",
        "right_root": "--right-root",
    }[name]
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
        ("stage", "stage_ids", "producer stage ID"),
        ("role", "data_roles", "data role"),
        ("origin", "origins", "measurement origin"),
        ("status", "statuses", "run or benchmark status"),
    ),
    "search-artifacts": (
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
} | {
    "run_ids",
    "variant_ids",
    "experiment_id",
    "limit",
    "cursor",
    "kind",
    "sha256",
    "tags",
}


def _add_catalog_filters(parser: ArgumentParser, command: str) -> None:
    """Expose common selectors without requiring users to construct JSON."""
    for flag, field, meaning in (
        ("run", "run_ids", "full run ID"),
        ("tag", "tags", "run tag"),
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
        help="maximum items per query page, 1 through 500 (default: 20)",
    )
    parser.add_argument(
        "--offset",
        type=int,
        default=argparse.SUPPRESS,
        help="skip this many matching results (default: 0)",
    )


def _add_catalog_dates(parser: ArgumentParser) -> None:
    """Expose one date grammar for searches and bulk tag membership."""
    parser.add_argument(
        "--since",
        help="completion since today, yesterday, 30m, 2h, 7d, 1w, "
        "a local calendar date or an ISO-8601 timestamp",
    )
    parser.add_argument(
        "--until", help="exclusive completion cutoff: local date or ISO-8601 timestamp"
    )
    parser.add_argument(
        "--date", help="completion on a local calendar date, today or yesterday"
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
    parser.add_argument(
        "--version",
        action="store_true",
        default=argparse.SUPPRESS,
        help="show the installed VIPER version and exit",
    )
    commands = parser.add_subparsers(
        dest="command",
        required=True,
        metavar="COMMAND",
        help=argparse.SUPPRESS,
    )

    _benchmark_cli.configure(
        commands.add_parser(
            "benchmarks", help="publish, select and verify benchmark results"
        )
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
                    else "artifact pointer JSON or YAML path"
                    if name == "verify-pointer"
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

    finalize = rooted(
        "finalize-run",
        "recover a persisted successful attempt without executing stages",
        trust="optional",
    )
    finalize.add_argument(
        "attempts",
        nargs="+",
        type=json.loads,
        metavar="ATTEMPT_JSON",
        help="immutable AttemptFile JSON references in allocation order",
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

    catalog_rebuild = rooted(
        "catalog-rebuild",
        "verify terminal runs and rebuild the local catalog",
        infer=True,
        trust="required",
    )
    catalog_rebuild.add_argument(
        "run_paths",
        nargs="+",
        type=Path,
        help="terminal run YAML paths to verify and index",
    )
    catalog_rebuild.add_argument(
        "--benchmarks",
        dest="benchmark_paths",
        nargs="*",
        type=Path,
        default=[],
        help="benchmark-result YAML paths to index with their runs "
        "(default: no benchmark results)",
    )

    rooted("catalog-pull", "verify and index new cloud results", trust="optional")
    rooted(
        "catalog-scan", "verify and index local results", trust="optional"
    ).add_argument(
        "--details",
        dest="show_paths",
        action="store_true",
        help="list terminal files without inventory or journal evidence",
    )

    rooted("catalog-tags", "list run tags", infer=True)
    tag = rooted("catalog-tag", "edit run tags", infer=True)
    tag.add_argument(
        "action",
        choices=("create", "add", "remove", "rename", "delete"),
        help="tag operation",
    )
    tag.add_argument("name", help="tag name")
    tag.add_argument("members", nargs="*", help="run IDs, or the new name for rename")
    _add_catalog_dates(tag)
    tag.add_argument(
        "--tag",
        dest="tags",
        action="append",
        default=argparse.SUPPRESS,
        help="select runs already carrying this tag; repeat to intersect",
    )
    tag.add_argument(
        "--experiment",
        dest="experiment_id",
        default=argparse.SUPPRESS,
        help="select runs by exact experiment ID",
    )
    tag.add_argument(
        "--status",
        dest="statuses",
        action="append",
        default=argparse.SUPPRESS,
        help="select runs by terminal status; repeat to include several statuses",
    )

    catalog = rooted(
        "catalog", "browse recent verified artifacts and provenance", infer=True
    )
    catalog.add_argument(
        "selectors",
        nargs="*",
        help="optional collection followed by exact artifact names, run IDs, "
        "metric IDs, or benchmark IDs",
    )
    _add_catalog_dates(catalog)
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
    catalog.add_argument(
        "--path",
        default=argparse.SUPPRESS,
        help="exact artifact path relative to the workspace",
    )
    catalog.add_argument(
        "--output",
        type=Path,
        dest="results_output",
        help="export matching results and BibTeX citations into DIR",
        metavar="DIR",
    )
    _add_catalog_filters(catalog, "catalog")
    catalog.epilog = (
        "Collections: artifacts, runs, results, measurements, benchmarks\n\n"
        "Examples:\n"
        "  viper catalog --since 24h\n"
        "  viper catalog control_programs --details\n"
        "  viper catalog runs --since 7d\n"
        "  viper catalog results --since 24h\n"
        "  viper catalog measurements loss\n"
        "  viper catalog experiments/.../resolved.yaml\n"
        "  viper run trace RUN_ID --trust REPOSITORY\n\n"
        "Management:\n"
        "  catalog pull       Index published results\n"
        "  catalog scan       Index local publication journals\n"
        "  catalog rebuild    Rebuild the verified index\n"
        "  catalog tags       List editable run tags\n"
        "  catalog tag        Create, add, remove, rename or delete tags\n"
        "  catalog locate     Inspect storage availability\n"
        "  catalog retention     Set artifact retention\n"
        "  catalog restore    Recover published artifacts\n"
        "  run trace      Verify generating source and dependencies"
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
        "rebuild",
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
        "query",
        type=parse_query,
        help="typed knowledge query JSON, including its kind discriminator",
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
        "output",
        type=Path,
        help="new destination directory for the verified evidence bundle",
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
        "check",
        help="diagnose strict Python-environment violations",
    )

    save = rooted("save", "publish all unsaved tracked artifacts and wait")
    save.add_argument(
        "--plan",
        dest="plan",
        action="store_true",
        help="show pending work without uploading",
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
        "artifacts",
        nargs="*",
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
        "remain quiet until completion. Use catalog retention to manage retention.\n"
        "See also: viper catalog retention --help; viper catalog locate --help"
    )

    artifact_policy = rooted(
        "artifact-policy", "set local artifact storage policy", infer=True
    )
    artifact_policy.add_argument(
        "reference",
        help="full catalog run ID or successful run YAML path",
    )
    artifact_policy.add_argument(
        "artifact",
        type=parse_retention_selector,
        metavar="STAGE.ARTIFACT|NAME",
        help="exact output name; qualify with its stage if the name is ambiguous",
    )
    artifact_policy.add_argument(
        "preference",
        choices=("keep", "offload", "inherit"),
        help="keep: verify/restore and protect; offload: permit eligible cleanup; "
        "inherit: use workspace preference",
    )
    artifact_policy.epilog = (
        "Every choice verifies producer evidence and saves policy synchronously. "
        "Keep can restore files. Offload permits eligible cleanup after verified "
        "publication and released readers; it does not delete immediately.\n\n"
        "Examples:\n  viper catalog retention RUN_ID atlas keep"
    )

    artifact_status = rooted("artifact-status", "inspect indexed artifact storage")
    artifact_status.add_argument(
        "--query",
        type=parse_query,
        default={},
        help="advanced typed artifact query JSON "
        "(default: {}, all matches, 20 per page)",
    )
    artifact_status.add_argument(
        "names", nargs="*", help="artifact names (or a single STAGE.ARTIFACT)"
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
        "Observe saved policy, unchanged local files and recorded remote backing. "
        "Current remote availability is unknown; no payload is restored or hashed. "
        "Filters intersect; repeated values are alternatives. Use --paths for member "
        "locations, or --offset for another page.\n\n"
        "Examples:\n  viper catalog locate atlas cell_qc --run RUN_ID"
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
    status = rooted("status", "inspect the latest recorded run transition")
    status.add_argument(
        "reference",
        help="full local run ID or attempt journal path",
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
                "artifact",
                nargs="?",
                type=parse_artifact_selector,
                metavar="STAGE.ARTIFACT",
                help="focus the graph on one artifact",
            )

    export_pointer = rooted(
        "export-pointer",
        "export an authenticated artifact pointer",
        infer=True,
        trust="optional",
    )
    export_pointer.add_argument(
        "run", help="full run ID, resolved run YAML path, or viper:// run URI"
    )
    export_pointer.add_argument(
        "selector",
        nargs="?",
        metavar="[STAGE.]ARTIFACT",
        help="unique output name or qualified stage and output (default: estimator)",
    )
    export_pointer.epilog = (
        "Writes native ArtifactPointer JSON to stdout. "
        "Use --json for the typed response envelope.\n"
        "Example: viper export pointer RUN_ID train.model > config/model.json"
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


def _catalog_day(value: str) -> date:
    """Resolve a local calendar date, including today and yesterday."""
    if value in {"today", "yesterday"}:
        return date.today() - timedelta(days=value == "yesterday")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("expected YYYY-MM-DD, today or yesterday")
    return date.fromisoformat(value)


def _midnight(day: date) -> datetime:
    """Convert local midnight to UTC using the offset on that specific date."""
    return datetime.combine(day, time.min).astimezone(UTC)


def _catalog_window(value: str, *, flag: str = "--since") -> datetime:
    """Resolve a relative window, local calendar day or absolute cutoff."""
    relative = re.fullmatch(r"([1-9][0-9]*)([mhdw])", value)
    try:
        if relative and flag == "--since":
            amount, unit = relative.groups()
            seconds = int(amount) * {"m": 60, "h": 3600, "d": 86400, "w": 604800}[unit]
            return datetime.now(UTC) - timedelta(seconds=seconds)
        if value in {"today", "yesterday"} or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return _midnight(_catalog_day(value))
        cutoff = datetime.fromisoformat(value)
        if cutoff.tzinfo is None:
            raise ValueError("timezone required")
        return cutoff.astimezone(UTC)
    except (ValueError, OverflowError) as exc:
        raise CliParseError(
            f"{flag} requires a local calendar date, today, yesterday, "
            "or a timezone-aware ISO timestamp"
            + (
                ", or a positive duration (30m, 2h, 7d, 1w)"
                if flag == "--since"
                else ""
            )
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


def _catalog_dates(values: dict[str, Any], query: dict[str, Any]) -> None:
    """Intersect calendar dates and explicit completion bounds."""
    since, until, day = (values.pop(name) for name in ("since", "until", "date"))
    if since is not None or until is not None or day is not None:
        starts = []
        ends = []
        if since is not None:
            starts.append(_catalog_window(since))
        if until is not None:
            ends.append(_catalog_window(until, flag="--until"))
        if day is not None:
            try:
                selected = _catalog_day(day)
                starts.append(_midnight(selected))
                ends.append(_midnight(selected + timedelta(days=1)))
            except (ValueError, OverflowError) as exc:
                raise CliParseError(
                    "--date requires YYYY-MM-DD, today or yesterday"
                ) from exc
        for field, bounds, select in (
            ("completed_after", starts, max),
            ("completed_before", ends, min),
        ):
            if bounds:
                if field in query and query[field] is not None:
                    bounds.append(_catalog_window(query.pop(field), flag="--query"))
                query[field] = select(bounds).isoformat()


def _catalog_command(values: dict[str, Any]) -> str:
    """Translate explicit collection operands into the corresponding typed query."""
    selectors = list(values.pop("selectors"))
    kind = (
        selectors.pop(0) if selectors and selectors[0] in _CATALOG_COLLECTIONS else None
    )
    query = values["query"].copy()

    def add(field: str, value: Any) -> None:
        if field in query or field in values:
            raise CliParseError(f"{field} specified more than once")
        query[field] = value

    # Preserve exact single-path/digest/ID browsing. Otherwise operands
    # are names in the selected collection (artifacts by default).
    if kind is None and len(selectors) == 1:
        selector = selectors[0]
        if re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", selector):
            add("run_ids", selectors)
            kind, selectors = "runs", []
        elif re.fullmatch(r"[0-9a-fA-F]{64}", selector):
            add("sha256", selector.lower())
            selectors = []
        elif "/" in selector or selector.endswith(".yaml"):
            logical, root = _catalog_logical_path(selector, values["root"])
            values["root"] = root
            if Path(selector).name == "resolved.yaml":
                add("run_path", logical)
                kind = "runs"
            else:
                add("path", logical)
            selectors = []
    kind = kind or "artifacts"
    if values.pop("results_output", None) is not None:
        if kind != "results":
            raise CliParseError("--output requires catalog results")
        if values.get("offset") is not None or query.get("cursor") is not None:
            raise CliParseError(
                "--output exports all matching results; omit pagination offsets"
            )
        query.setdefault("completed_before", datetime.now(UTC).isoformat())
    if kind in {"runs", "results"} and "run_ids" in values:
        raise CliParseError(f"run IDs are positional in catalog {kind}")
    if selectors:
        add(
            {
                "artifacts": "artifact_names",
                "runs": "run_ids",
                "results": "run_ids",
                "measurements": "metric_ids",
                "benchmarks": "benchmark_ids",
            }[kind],
            selectors,
        )
    if "path" in values:
        logical, root = _catalog_logical_path(values.pop("path"), values["root"])
        values["root"] = root
        add("path", logical)
    _catalog_dates(values, query)
    query.setdefault("newest_first", True)
    if "limit" not in query and "limit" not in values:
        query["limit"] = 20
    values["query"] = query
    return "search-" + kind


def _operation_and_payload(
    arguments: argparse.Namespace,
) -> tuple[OperationName, dict[str, Any]]:
    """Map parsed command arguments onto one API operation."""
    values = vars(arguments).copy()
    command = values.pop("command")
    values.pop("json_output")
    if command == "env":
        values.pop("environment_command")
        command = "env-doctor"
    if command == "paper":
        command = f"{values.pop('paper_command')}-paper"
    if command == "knowledge":
        knowledge_command = values.pop("knowledge_command")
        if knowledge_command == "rebuild":
            values["heads"] = values.pop("head")
            command = "knowledge-refresh"
        elif knowledge_command == "journal":
            command = "publish-run-journal"
        else:
            command = f"{knowledge_command}-knowledge"
    if command in {"status", "artifact-policy"}:
        reference = values.pop("reference")
        if re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", reference):
            values["run_id"] = reference
        else:
            path = Path(reference)
            if command == "artifact-policy" and path.suffix != ".yaml":
                raise CliParseError(
                    "retention requires a full run ID or resolved run YAML path"
                )
            values["path"] = path
    if command == "catalog":
        command = _catalog_command(values)
    if command == "catalog-tag":
        members = values.pop("members")
        query = {
            key: values.pop(key)
            for key in ("tags", "experiment_id", "statuses")
            if key in values
        }
        _catalog_dates(values, query)
        if query:
            if members:
                raise CliParseError("use run IDs or tag query filters, not both")
            values["query"] = query
        elif values["action"] == "rename":
            if len(members) != 1:
                raise CliParseError("rename requires exactly one new tag name")
            values["new_name"] = members[0]
        else:
            values["run_ids"] = members
    operation = CLI_OPERATION_REGISTRY[command]
    if operation == "export_pointer":
        selector = values.pop("selector")
        if selector is not None:
            try:
                if "." in selector:
                    values["stage"], values["name"] = parse_artifact_selector(selector)
                else:
                    values["name"] = selector
            except argparse.ArgumentTypeError as error:
                raise CliParseError(str(error)) from error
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
        "search_results",
        "search_measurements",
        "search_benchmarks",
    }:
        query = values["query"].copy()
        if operation == "artifact_status":
            names = values.pop("names")
            if names:
                if "artifact_names" in query:
                    raise CliParseError("artifact_names specified more than once")
                if any("." in name for name in names):
                    if len(names) != 1 or "stage_ids" in query or "stage_ids" in values:
                        raise CliParseError(
                            "use one qualified artifact without a separate stage filter"
                        )
                    try:
                        stage_id, name = parse_artifact_selector(names[0])
                    except argparse.ArgumentTypeError as error:
                        raise CliParseError(str(error)) from error
                    query["stage_ids"] = [stage_id]
                    names = [name]
                query["artifact_names"] = names
            query.setdefault("newest_first", True)
            if "limit" not in query and "limit" not in values:
                query["limit"] = 20
        for field in sorted(_QUERY_FIELDS):
            if field in values:
                if field in query:
                    raise CliParseError(
                        f"{field} appears in both --query and a filter flag"
                    )
                query[field] = values.pop(field)
        offset = values.pop("offset", None)
        if offset is not None:
            if offset < 0 or query.get("cursor") is not None:
                raise CliParseError(
                    "offset must be nonnegative and cannot accompany a query cursor"
                )
            model = {
                "search_artifacts": ArtifactQuery,
                "artifact_status": ArtifactQuery,
                "search_runs": RunQuery,
                "search_results": RunQuery,
                "search_measurements": MeasurementQuery,
                "search_benchmarks": BenchmarkQuery,
            }[operation]
            try:
                typed_query = model.model_validate(query)
            except ValueError as error:
                raise CliParseError(str(error)) from error
            query["cursor"] = f"{_query_key(typed_query)}:{offset}"
        values["query"] = query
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
        "run_ids": sorted({item.run_id for item in result.result.items}),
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
    lines = [CliFormatter.fields("Verified lineage", ("Run", graph.run_id))]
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
                    f"  {edge.relation}: {upstream.node_id}"
                    f"\n    Path: {upstream.path or '-'}"
                )
                for parent in graph.edges:
                    if parent.target == upstream.node_id and parent.source in selected:
                        dependency = nodes[parent.source]
                        lines.append(
                            f"    {parent.relation}: {dependency.node_id}"
                            f"\n      Path: {dependency.path or '-'}"
                        )
            elif edge.source == node.node_id and edge.target in selected:
                output = nodes[edge.target]
                lines.append(
                    f"  {edge.relation}: {output.node_id}"
                    f"\n    Path: {output.path or '-'}"
                )
    return "\n".join(lines)


def _next_catalog_page(
    arguments: list[str], query: dict[str, Any], cursor: str | None
) -> str | None:
    """Copy the original query, replacing only pagination and relative dates."""
    if cursor is None:
        return None
    offset = cursor.rpartition(":")[2]
    if not offset.isascii() or not offset.isdecimal():
        return None
    boundary = arguments.index("--") if "--" in arguments else len(arguments)
    words = arguments[:boundary]
    dates = {"--date", "--since", "--until"}
    freeze_dates = any(word.partition("=")[0] in dates for word in words)
    result = ["viper"]
    i = 0
    while i < len(words):
        word = words[i]
        flag, equals, value = word.partition("=")
        if flag in dates | {"--offset", "--query"}:
            if not equals:
                i += 1
                value = words[i]
            if flag == "--query":
                advanced = parse_query(value)
                advanced.pop("cursor", None)
                if freeze_dates:
                    advanced.pop("completed_after", None)
                    advanced.pop("completed_before", None)
                if advanced:
                    result.extend(
                        ("--query", json.dumps(advanced, separators=(",", ":")))
                    )
        else:
            result.append(word)
        i += 1
    if freeze_dates:
        for flag, field in (
            ("--since", "completed_after"),
            ("--until", "completed_before"),
        ):
            if query.get(field):
                result.extend((flag, str(query[field])))
    result.extend(("--offset", offset))
    result.extend(arguments[boundary:])
    return shlex.join(result)


def _numeric_values(value: Any, path: str) -> list[str]:
    """Extract labeled finite numeric JSON leaves, preserving their field paths."""
    if isinstance(value, dict):
        return [
            leaf
            for key, child in value.items()
            for leaf in _numeric_values(child, f"{path}.{key}")
        ]
    if isinstance(value, list):
        return [
            leaf
            for index, child in enumerate(value)
            for leaf in _numeric_values(child, f"{path}[{index}]")
        ]
    if isinstance(value, bool):
        return []
    if isinstance(value, int):
        return [f"{path}={value}"]
    if isinstance(value, float) and math.isfinite(value):
        return [f"{path}={value:.7g}"]
    return []


def _covered_metric_receipt(value: Any, item: CatalogResult, stage_id: str) -> bool:
    """Suppress a receipt only when its declared result fields match the metric."""
    rows = value if isinstance(value, list) else [value]
    if not rows:
        return False
    projected: dict[str, dict[str, float]] = {}

    def fields(obj: Any, prefix: str) -> dict[str, float]:
        if isinstance(obj, dict):
            return {
                key: number
                for name, child in obj.items()
                for key, number in fields(
                    child, f"{prefix}_{name}" if prefix else name
                ).items()
            }
        if type(obj) in (float, int) and math.isfinite(obj):
            return {prefix: float(obj)}
        raise ValueError("not a named numeric result")

    try:
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("metric_id"), str):
                return False
            if not isinstance(row.get("results"), dict) or not row["results"]:
                return False
            prefix = ""
            if "seed" in row:
                if type(row["seed"]) is not int:
                    return False
                prefix = f"seed_{row['seed']}"
            named = fields(row["results"], prefix)
            target = projected.setdefault(row["metric_id"], {})
            if not named or target.keys() & named.keys():
                return False
            target.update(named)
    except (ValueError, OverflowError, RecursionError):
        return False
    native = {
        metric.metric_id: metric.value
        for metric in item.latest_measurements
        if metric.stage_id == stage_id and isinstance(metric.value, dict)
    }
    return bool(projected) and all(
        native.get(name) == values for name, values in projected.items()
    )


def _result_json_output(
    items: tuple[CatalogResult, ...], root: Path | None, *, details: bool
) -> tuple[dict[str, tuple[str, ...]], tuple[str, ...]]:
    """Extract compact local JSON result values; details retain the full JSON."""
    values = {}
    sections = []
    remaining = 128 * 1024
    store = None
    for item in items:
        fields = []
        for artifact in item.outputs:
            for member in artifact.files:
                if not member.file.path.endswith(".json"):
                    continue
                name = artifact.artifact_name
                title = f"JSON artifact: {artifact.stage_id}.{name} ({item.run.run_id})"
                if member.file.bytes > min(8 * 1024, remaining):
                    fields.append(f"{name}: size limit")
                    if details:
                        sections.append(f"{title}\n  Preview omitted (size limit).")
                    continue
                reference = resolve_snapshot_file_ref(member.snapshot, member.file)
                try:
                    if store is None:
                        store = ArtifactStore(root)
                    raw, _ = store.read_local(reference)
                    value = json.loads(raw)
                except (OSError, ValueError, RuntimeError):
                    fields.append(f"{name}: local JSON unavailable")
                    if details:
                        sections.append(f"{title}\n  Verified local JSON unavailable.")
                    continue
                remaining -= len(raw)
                if not _covered_metric_receipt(value, item, artifact.stage_id):
                    numbers = _numeric_values(value, name)
                    fields.extend(numbers[:24])
                    if len(numbers) > 24:
                        fields.append(f"{name}: {len(numbers) - 24} more (--details)")
                if details:
                    lines = json.dumps(value, indent=2).splitlines()
                    sections.append(
                        title + "\n" + "\n".join(f"  {line}" for line in lines)
                    )
        values[document_digest(item.run.run)] = tuple(fields)
    return values, tuple(sections)


def _citation_fields(
    records: o.Records, ref: o.ArtifactRef, expected: float | dict[str, float]
) -> tuple[o.ArtifactRef, o.Definition, tuple[tuple[str, float], ...]]:
    """Authenticate the original result and its definition; reject changed values."""
    result = records.read(ref, o.Result)
    call = records.read(result.producer, o.Application)
    definition = records.read(call.definition, o.Definition)
    if definition.purpose != "metric" or call.definition.selector:
        raise ValueError("citation does not identify a metric definition")
    fields = tuple(name for name, _ in result.fields)
    if len(set(fields)) != len(fields) or not fields:
        raise ValueError("ambiguous metric fields")
    if isinstance(expected, dict):
        if set(expected) != set(fields):
            raise ValueError("cited fields differ from the original result")
        values = tuple((name, expected[name]) for name in fields)
    elif len(fields) == 1:
        values = ((fields[0], expected),)
    else:
        raise ValueError("select a named metric field")
    for name, value in values:
        _citation_value(result, name, value)
    return call.definition, definition, values


def _citation_records(
    items: tuple[CatalogResult, ...], root: Path | None
) -> dict[str, MetricCitation | ResultCitation]:
    """Project authenticated numeric observations and their existing definitions."""
    entries: dict[str, MetricCitation | ResultCitation] = {}
    if not any(item.latest_measurements or item.benchmarks for item in items):
        return entries
    with ArtifactStore(root).transaction() as records:
        for item in items:
            observations = [
                (
                    m.metric_id,
                    m.citation,
                    m.value,
                    "certified"
                    if m.observation and m.observation.status == "certified"
                    else "recorded",
                )
                for m in item.latest_measurements
            ]
            for benchmark in item.benchmarks:
                for metric in benchmark.metrics:
                    observations.extend(
                        (
                            (
                                metric.metric_id,
                                metric.candidate_citation,
                                metric.candidate_value,
                                "benchmark",
                            ),
                            (
                                metric.metric_id,
                                metric.confirmation_citation,
                                metric.confirmation_value,
                                "benchmark",
                            ),
                        )
                    )
            for metric_id, ref, value, status in observations:
                definition_ref, definition, fields = _citation_fields(
                    records, ref, value
                )
                method = MetricCitation(
                    metric_id=metric_id,
                    reference=definition_ref,
                    definition=definition,
                    year=item.run.completed_at.year,
                )
                entries.setdefault(method.key, method)
                for name, number in fields:
                    citation = ResultCitation(
                        metric_id=metric_id,
                        field=name,
                        reference=ref.select(name),
                        value=number,
                        definition=definition_ref,
                        run_id=item.run.run_id,
                        source_commit=item.run.source_commit,
                        year=item.run.completed_at.year,
                        evidence_status=status,
                    )
                    entries.setdefault(citation.key, citation)
    return entries


def _citation_files(
    entries: dict[str, MetricCitation | ResultCitation],
) -> dict[str, bytes]:
    """Serialize the same typed citations to JSON and standard BibTeX."""
    return {
        "citations.json": (
            json.dumps(
                {key: v.model_dump(mode="json") for key, v in entries.items()},
                indent=2,
                allow_nan=False,
            )
            + "\n"
        ).encode(),
        "evidence.bib": "\n".join(v.bibtex() for v in entries.values()).encode(),
    }


def _export_results(
    output: Path, response: SearchResultsSuccess, payload: dict[str, Any]
) -> SearchResultsSuccess | ViperFailure:
    """Export indexed evidence and compact local JSON without hydrating payloads."""
    items = list(response.result.items)
    warnings = list(response.warnings)
    cursor = response.result.next_cursor
    seen = set()
    while cursor is not None:
        if cursor in seen:
            raise ValueError("catalog returned a repeated cursor")
        seen.add(cursor)
        page = dispatch(
            "search_results",
            {**payload, "query": {**payload["query"], "cursor": cursor}},
        )
        if isinstance(page, ViperFailure):
            return page
        assert isinstance(page, SearchResultsSuccess)
        items.extend(page.result.items)
        warnings.extend(page.warnings)
        cursor = page.result.next_cursor
    if len({document_digest(item.run.run) for item in items}) != len(items):
        raise ValueError("catalog changed during export; retry the query")
    store = None
    results = []
    for item in items:
        citations = []
        for artifact in item.outputs:
            pointer = ArtifactPointer(
                run=artifact.run,
                artifact=StageArtifactRef(
                    stage_id=artifact.stage_id, artifact_name=artifact.artifact_name
                ),
            )
            members = []
            for member in artifact.files:
                if not member.file.path.endswith(".json"):
                    continue
                record = {"path": member.file.path, "sha256": member.file.sha256}
                if member.file.bytes > 8 * 1024:
                    record["status"] = "size_limit"
                else:
                    try:
                        if store is None:
                            store = ArtifactStore(payload.get("root"))
                        raw, _ = store.read_local(
                            resolve_snapshot_file_ref(member.snapshot, member.file)
                        )
                        json.loads(raw)
                        # Retain exact source text without rounding numeric values.
                        record.update(
                            status="verified_local", content=raw.decode("utf-8")
                        )
                    except (OSError, ValueError, RuntimeError):
                        record["status"] = "unavailable"
                members.append(record)
            citations.append(
                {"pointer": pointer.model_dump(mode="json"), "json_members": members}
            )
        results.append({**item.model_dump(mode="json"), "citations": citations})
    # The immutable ledger preserves the selection and exact evidence identities.
    ledger = {
        "query": {
            k: v for k, v in payload["query"].items() if k not in {"cursor", "limit"}
        },
        "results": results,
        "warnings": warnings,
    }
    entries = _citation_records(tuple(items), payload.get("root"))
    files = _citation_files(entries)
    files["results.json"] = (json.dumps(ledger, indent=2, default=str) + "\n").encode()
    for name, raw in files.items():
        path = output / name
        if path.exists() and path.read_bytes() != raw:
            raise FileExistsError(f"refusing to replace different bytes at {path}")
    for name, raw in files.items():
        write_synchronized(output / name, raw)
    return response.model_copy(
        update={
            "result": CatalogPage[CatalogResult](items=tuple(items)),
            "warnings": tuple(warnings),
        }
    )


def _render(
    result: APIModel,
    *,
    json_output: bool,
    completion_times: dict[str, datetime] | None = None,
    show_paths: bool = False,
    next_page: str | None = None,
    sections: tuple[str, ...] = (),
    artifact_values: dict[str, tuple[str, ...]] | None = None,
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
    elif isinstance(result, ExportPointerSuccess):
        print(result.result.model_dump_json(indent=2))
    elif isinstance(result, EnvDoctorSuccess):
        print(render_environment(result.result))
    elif isinstance(
        result,
        SearchRunsSuccess
        | SearchResultsSuccess
        | SearchMeasurementsSuccess
        | SearchBenchmarksSuccess,
    ):
        print(
            render_catalog_page(
                result.result,
                next_page=next_page,
                sections=sections,
                artifact_values=artifact_values,
            )
        )
        for warning in result.warnings:
            print(f"Warning: {warning}", file=sys.stderr)
    elif isinstance(result, (CatalogTagsSuccess, CatalogTagSuccess)):
        if not result.result:
            print("No tags")
        else:
            print(
                CliFormatter.fields(
                    "Tags",
                    *(
                        (name, f"{len(ids)} {'run' if len(ids) == 1 else 'runs'}")
                        for name, ids in result.result.items()
                    ),
                )
            )
    elif isinstance(result, ArtifactPolicySuccess):
        print(
            CliFormatter.fields(
                "Artifact policy",
                (
                    "Artifact",
                    f"{result.artifact.stage_id}.{result.artifact.artifact_name}",
                ),
                ("Preference", result.preference),
            )
        )
    elif isinstance(result, RestoreSuccess):
        for artifact in result.result.artifacts:
            print(f"{artifact.selector.stage_id}.{artifact.selector.artifact_name}:")
            for file in artifact.files:
                print(f"  {file.status.replace('_', ' ')}: {file.path}")
    elif isinstance(
        result, CatalogPullSuccess | CatalogRebuildSuccess | CatalogScanSuccess
    ):
        catalog = result.result
        receipt = [
            CliFormatter.fields(
                "Catalog",
                ("Accepted", catalog.accepted),
                ("Rejected", catalog.rejected),
                ("Database", catalog.database),
            )
        ]
        if isinstance(result, CatalogScanSuccess):
            scan = result.result
            receipt.extend(
                (
                    CliFormatter.fields(
                        "Journal references",
                        ("Total", scan.journal_references),
                        ("Already indexed", scan.already_indexed),
                    ),
                    CliFormatter.fields(
                        "Local terminals",
                        ("Total", scan.terminal_files),
                        ("Without inventory", len(scan.unregistered)),
                        ("Without journal reference", len(scan.unjournaled)),
                    ),
                )
            )
            if show_paths:
                for label, paths in (
                    ("Without inventory", scan.unregistered),
                    ("Without journal reference", scan.unjournaled),
                ):
                    if paths:
                        receipt.append(
                            "\n".join((label, *(f"  {path}" for path in paths)))
                        )
        print(CliFormatter.blocks(*receipt))
    elif isinstance(result, RunManySuccess):
        batch = result.result
        for entry in batch.runs:
            print(
                CliFormatter.fields(
                    str(entry.run_id),
                    ("Variant", entry.variant_id),
                    ("Replicate", entry.replicate_id),
                    ("Status", entry.status),
                )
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
                print(f"  {check.status}: {check.target}\n    {check.message}")
    elif isinstance(result, VerifyRunSuccess):
        print(
            CliFormatter.fields(
                "Verified run",
                ("Run", result.run_id),
                ("Status", result.run_status),
                ("Stages", len(result.stage_ids)),
                ("Measurements", result.measurement_count),
            )
        )
    elif isinstance(result, VerifyBenchmarkSuccess):
        print(
            CliFormatter.fields(
                "Verified benchmark",
                ("Benchmark", result.benchmark_id),
                ("Status", result.benchmark_status),
                ("Run", result.run_id),
            )
        )
    elif isinstance(result, InitWorkspaceSuccess):
        print(f"Initialized workspace: {result.repository_root}")
        for file in result.files:
            print(f"  {file}")
    elif isinstance(result, WorkspaceStatusSuccess):
        status = result.result
        receipt = [
            CliFormatter.fields(
                "Workspace", ("Root", status.root), ("Destination", status.destination)
            ),
            CliFormatter.fields(
                "Snapshots",
                ("Tracked", status.snapshots),
                ("Cloud-backed", status.resident),
                ("Unsaved", status.unsaved),
            ),
            CliFormatter.fields(
                "Publication",
                ("Active", status.active_operations),
                ("Pending", status.pending_operations),
                ("Failed", status.failed_operations),
            ),
            CliFormatter.fields(
                "Ontology",
                ("Records", status.ontology_records),
                ("Bindings", status.ontology_bindings),
                ("Unpacked records", status.ontology_unsaved_records),
                ("Unpacked bindings", status.ontology_unsaved_bindings),
            ),
        ]
        if (
            status.unsaved
            or status.pending_operations
            or status.failed_operations
            or status.ontology_unsaved_records
            or status.ontology_unsaved_bindings
        ):
            receipt.append("Run viper save to publish pending artifacts.")
        print(CliFormatter.blocks(*receipt))
    elif isinstance(result, SaveSuccess):
        saved = result.result
        receipt = [
            CliFormatter.fields(
                "Save",
                ("Status", saved.status),
                ("Already resident", saved.resident),
                ("Snapshots needing save", saved.unsaved),
                ("Pending publications", saved.pending_operations),
            ),
            CliFormatter.fields(
                "Ontology delta",
                ("Records", saved.ontology_records),
                ("Bindings", saved.ontology_bindings),
            ),
        ]
        if saved.incomplete_operations:
            receipt.append(
                "\n".join(
                    (
                        "Incomplete",
                        *(f"  {path}" for path in saved.incomplete_operations),
                    )
                )
            )
        if saved.status == "plan":
            receipt.append("Preview only. Run viper save to publish.")
        print(CliFormatter.blocks(*receipt))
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
            print(
                render_artifacts(
                    result.result, completion_times or {}, next_page=next_page
                )
            )
        elif isinstance(result, Response) and result.operation == "artifact_status":
            print(
                render_artifact_status(
                    result.result, show_paths=show_paths, next_page=next_page
                )
            )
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
        if (
            help_words == ["catalog", "help"]
            or len(help_words) == 3
            and help_words[0] == "catalog"
            and help_words[-1] == "help"
            and (
                help_words[1] in _CATALOG_COLLECTIONS
                or tuple(help_words[:2]) in _COMMAND_PATHS
            )
        ):
            help_words = ["help", *help_words[:-1]]
        if not arguments or help_words[:1] == ["help"]:
            target = _help_parser(
                parser,
                _command_path(help_words[1:], for_help=True),
            )
            target.print_help()
            return 0
        expanded = _command_path(help_words)
        if not json_output and expanded in (
            ["catalog"],
            ["paper"],
            ["knowledge"],
            ["env"],
            ["benchmarks"],
        ):
            _help_parser(parser, expanded).print_help()
            return 0
        parsed = parser.parse_args(arguments)
        if parsed.command == "benchmarks":
            return _benchmark_cli.run(parsed, machine=json_output)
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
            assert (
                isinstance(lookup, Response) and lookup.operation == "search_artifacts"
            )
            items = lookup.result.items
            if len(items) != 1 or lookup.result.next_cursor:
                raise CliParseError(
                    "artifact path must identify exactly one catalog occurrence; "
                    "use a run ID followed by STAGE.ARTIFACT instead"
                )
            item = items[0]
            focus = (item.stage_id, item.artifact_name)
            if parsed.artifact is not None and parsed.artifact != focus:
                raise CliParseError(
                    "artifact operand conflicts with the selected member path"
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
        if parsed.command in {"paper", "export-pointer"}:
            # Bindings may print diagnostics. Reserve stdout for the requested object.
            with redirect_stdout(sys.stderr):
                result = dispatch(operation, payload)
        else:
            result = dispatch(operation, payload)
    if (
        isinstance(result, SearchResultsSuccess)
        and getattr(parsed, "results_output", None) is not None
    ):
        try:
            result = _export_results(parsed.results_output, result, payload)
        except (OSError, ValueError, RuntimeError) as exc:
            result = ViperFailure(
                operation=operation,
                origin="cli",
                code="invalid_request",
                message=str(exc),
            )
        if isinstance(result, SearchResultsSuccess) and not parsed.json_output:
            print(
                f"Exported {len(result.result.items)} runs to "
                f"{parsed.results_output / 'results.json'}"
                f"\nBibTeX: {parsed.results_output / 'evidence.bib'}"
            )
            return 0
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
            if getattr(parsed, "show_paths", False) or (
                len(parsed.selectors) == 1
                and (
                    "/" in parsed.selectors[0]
                    or re.fullmatch(r"[0-9a-fA-F]{64}", parsed.selectors[0])
                )
            ):
                for item in result.result.items:
                    if isinstance(item, CatalogArtifact):
                        print(
                            f"{item.stage_id}.{item.artifact_name}"
                            f"\n  Run: {item.run_id}"
                        )
                        print(f"  manifest: {item.run.stored_at.path}")
                        print(f"  kind: {item.kind}\n  role: {item.data_role}")
                        for member in item.files:
                            print(
                                f"  {member.file.path}"
                                f"\n    sha256: {member.file.sha256}"
                            )
                    elif isinstance(item, CatalogResult):
                        print(
                            f"{item.run.run_id}"
                            f"\n  Manifest: {item.run.run.stored_at.path}"
                        )
                        for artifact in item.outputs:
                            print(f"  {artifact.stage_id}.{artifact.artifact_name}")
                            for member in artifact.files:
                                print(
                                    f"    {member.file.path}"
                                    f"\n      sha256: {member.file.sha256}"
                                )
                    elif operation == "search_runs":
                        print(f"{item.run_id}\n  Manifest: {item.run.stored_at.path}")
                        print(
                            f"  source: {item.source_commit}"
                            f"\n  manifest sha256: {item.run.sha256}"
                        )
                        print(f"  environment sha256:{item.env_sha256}")
    artifact_values, sections = (
        _result_json_output(
            result.result.items,
            payload.get("root"),
            details=getattr(parsed, "show_paths", False),
        )
        if not parsed.json_output and isinstance(result, SearchResultsSuccess)
        else ({}, ())
    )
    next_page = (
        _next_catalog_page(arguments, payload["query"], result.result.next_cursor)
        if not parsed.json_output
        and operation
        in {
            "search_artifacts",
            "artifact_status",
            "search_runs",
            "search_results",
            "search_measurements",
            "search_benchmarks",
        }
        and isinstance(result, Response)
        else None
    )
    return _render(
        result,
        json_output=parsed.json_output,
        completion_times=completion_times,
        show_paths=getattr(parsed, "show_paths", False),
        next_page=next_page,
        sections=sections,
        artifact_values=artifact_values,
    )


if __name__ == "__main__":
    raise SystemExit(main())
