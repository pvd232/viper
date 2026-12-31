"""Link Lean declarations with Python operations and check the checked-in package.

Use --emit DIR to build an importable tree, --wheel DIR to package it,
or --write to refresh data declarations, specializations and the projection index.
Functions, validators, decorators and native kernels are host implementations.
Their bodies are outside the declaration proof.
"""

from __future__ import annotations

import argparse
import ast
import collections
import csv
import hashlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import textwrap
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src/viper"
INDEX = "_projections.py"
Field = tuple[str, str, str, str | None]
Declaration = tuple[str, str, list[str], list[str], list[Field]]
Module = tuple[str, list[str], list[Declaration]]


Schema = dict[str, list[str]]
Qualified = tuple[str, str]
Reduction = tuple[Qualified, Qualified, str, str]
Bindings = dict[Qualified, str]
REFERENCE = ROOT / "docs/reference"
CROSSWALK = REFERENCE / "ontology-reduction.csv"


Trials = list[tuple[str, tuple[dict[str, str], tuple[int, int]]]]
Tests = list[tuple[str, str, str, str, int, int]]
Evidence = tuple[
    Trials,
    Tests,
    list[tuple[str, str]],
    list[Qualified],
    list[tuple[str, bool]],
    list[dict[str, Any]],
    list[dict[str, str]],
    list[tuple[str, str, str, str, str, str, bool, bool]],
    list[tuple[Qualified, list[str]]],
    list[tuple[str, str, str, str, str, str, bool, bool]],
    list[tuple[str, str, str, str, str, str, bool, bool]],
    list[tuple[str, str, str, str, str, str, bool, bool]],
]
INTERFACES = REFERENCE / "runtime-interfaces.csv"
GATE = REFERENCE / "counterexamples.csv"
REVIEW = REFERENCE / "reopened-audit.csv"
AUDIT = REFERENCE / "passive-audit.csv"


def audited() -> list[dict[str, str]]:
    """Pin the field-only population from 759a41ec independently of the new output."""
    if hashlib.sha256(AUDIT.read_bytes()).hexdigest() != (
        "83126d190f6eb4bd52f7a2ed865d811ff356bbda977befc4f2377a035b1373f6"
    ):
        raise ValueError("changed passive audit")
    with AUDIT.open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def baseline() -> list[dict[str, str]]:
    """Pin the independently enumerated 02ffe779 inventory, including field order."""
    original = REFERENCE / "ontology-map.csv"
    if hashlib.sha256(original.read_bytes()).hexdigest() != (
        "0b873f7769967149bb9ad591b2562f9f9cc09711c33da97822973bb003ad62ac"
    ):
        raise ValueError("the fixed pre-reduction inventory changed")
    with original.open(newline="") as file:
        return list(csv.DictReader(file))


def crosswalk(modules: list[Module], changes: list[Reduction]) -> str:
    """Resolve each original source to the emitted layout through the Lean rules."""
    targets = {
        (p, name): (concept, fields)
        for p, _, ds in modules
        for name, concept, _, _, fields in ds
    }
    redirects = {tuple(x): (tuple(y), rule, use) for x, y, rule, use in changes}
    if len(redirects) != len(changes):
        raise ValueError("ambiguous reduction")
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        (
            "baseline module",
            "baseline declaration",
            "baseline fields",
            "emitted module",
            "emitted declaration",
            "concept",
            "ordered field roles",
            "rule",
            "projection",
        )
    )
    for row in baseline():
        source = (row["module"], row["current"])
        target, law, use = redirects.get(source, (source, "identity", ""))
        concept, fields = targets[target]
        prior = [s.partition("=")[0] for s in row["ordered field roles"].split()]
        roles = " ".join(f"{n}={part}" for n, part, _, _ in fields)
        if source == target and prior != [n for n, _, _, _ in fields]:
            law, use = {
                ("_cloud.py", "ViperCloudProvider"): (
                    "role_required",
                    "Use portable discovery for managed public datasets",
                ),
                ("_offload.py", "PublicationStatus"): (
                    "role_required",
                    "Report cleanup independently of verified publication",
                ),
                ("_offload.py", "PublicationJob"): (
                    "role_required",
                    "Bind regional publication to the supplying GCS copy digest",
                ),
                ("verification.py", "_StageContext"): (
                    "derived",
                    "Identify the selected run by ID and resolve stages on demand",
                ),
                ("execution/_stage.py", "StageWorkerContext"): (
                    "derived",
                    "Project completed result streams through declared stage inputs",
                ),
                ("workspace.py", "AttemptWorkspace"): (
                    "derived",
                    "Derive local paths from root. The run owns its lock",
                ),
                ("_packed_diagnostics.py", "Grouping"): (
                    "derived",
                    "Read the bank size from the first validated count",
                ),
                ("_diagnostic.py", "Job"): (
                    "derived",
                    "Use one nonempty ordered batch for both worker lifetimes",
                ),
                ("worker.py", "WorkerRequest"): (
                    "derived",
                    "Only a timeout varies on the local worker",
                ),
                ("worker.py", "WorkerResult"): (
                    "derived",
                    "The executor fixes the local backend",
                ),
                ("execution/results.py", "RunExecutionResult"): (
                    "derived",
                    "Keep the verified output lookup in private execution context",
                ),
                ("execution/results.py", "RunExportResult"): (
                    "derived",
                    "Resolve manifest.json under the bundle path",
                ),
                ("execution/_attempt.py", "_AttemptAllocation"): (
                    "derived",
                    "Use the previous terminal pin to decide replacement "
                    "and keep recovered attempts separately",
                ),
                ("journals.py", "JournalPassage"): (
                    "derived",
                    "Compute the end from the UTF-8 bytes and the "
                    "classification from the section and fields",
                ),
                ("http.py", "ResolvedHttpImplementation"): (
                    "derived",
                    "Pair the declared executables with the exact "
                    "ordered path sequence",
                ),
                ("benchmark.py", "ArtifactComparisonReceipt"): (
                    "derived",
                    "Compare candidate and confirmation digests directly",
                ),
                ("_portable_plan.py", "Plan"): (
                    "derived",
                    "Keep only keys in the order dictated by the formula",
                ),
                ("_portable_planning.py", "Program"): (
                    "derived",
                    "Retain the original nodes selected for rewriting",
                ),
                ("_portable_execution.py", "_Execution"): (
                    "derived",
                    "Recover worker identity and ordered uses from the checked trace",
                ),
                ("_portable_energy.py", "Energy"): (
                    "derived",
                    "Derive the kernel from its ordered cost estimates",
                ),
                ("_portable_energy.py", "PairMean"): (
                    "derived",
                    "Use the panel when the native cost table is empty",
                ),
                ("_portable_radix.py", "Layout"): (
                    "derived",
                    "Count products by mode and digit count",
                ),
                ("_portable_scalar_inputs.py", "Binding"): (
                    "derived",
                    "Pair ordered source assignments with one exact scalar expression",
                ),
                ("_portable_sharing.py", "Source"): (
                    "derived",
                    "Distinguish a keyed plan from a producer pin with its selection",
                ),
                ("_portable_sharing.py", "Op"): (
                    "derived",
                    "Arithmetic and schema are fixed for every admitted operator",
                ),
                ("_portable_sharing.py", "Use"): (
                    "derived",
                    "Zip the operator positions with its ordered authenticated members",
                ),
                ("_portable_sharing.py", "Graph"): (
                    "derived",
                    "Derive root addresses and links from empty paths",
                ),
                ("execution/_promotion.py", "CopyRequest"): (
                    "derived",
                    "Validate ordered nonempty hosts on the copy request",
                ),
                ("reuse.py", "StageReuseReceipt"): (
                    "derived",
                    "Select stage_id from the reuse key",
                ),
                ("execution/_stage.py", "StageProcessResult"): (
                    "derived",
                    "Keep physical output paths local to artifact resolution",
                ),
                ("runtime.py", "PythonEnvironmentDiagnosis"): (
                    "derived",
                    "Derive health and conflicts from installations",
                ),
                ("runtime.py", "CUDAComputeSpec"): (
                    "derived",
                    "The CUDA branch is selected by model and count",
                ),
                ("runtime.py", "CUDABackendContext"): (
                    "derived",
                    "Only the CUDA observation carries devices",
                ),
                ("randomness.py", "PCG64GeneratorState"): (
                    "derived",
                    "PCG64 fixes the algorithm and owns state and increment",
                ),
                ("randomness.py", "LegacyNumPyRNGState"): (
                    "derived",
                    "The global stream fixes the algorithm to MT19937",
                ),
                ("randomness.py", "MainProcessRNGState"): (
                    "derived",
                    "The process owns both NumPy streams",
                ),
                ("evidence.py", "VerifiedRunResult"): (
                    "derived",
                    "Extend verified structure with checked payloads",
                ),
                ("runtime.py", "TorchPrecisionSpec"): (
                    "derived",
                    "An optional dtype fixes whether autocast is requested",
                ),
                ("inspection.py", "AttemptJournalStatus"): (
                    "derived",
                    "Use path. The state determines termination and successors.",
                ),
                ("inspection.py", "LineageEdge"): (
                    "derived",
                    "Identify the input argument and selected result field",
                ),
                ("inspection.py", "LineageNode"): (
                    "derived",
                    "Identify the stage metric and its verified result occurrence",
                ),
                ("_portable_execution.py", "Record"): (
                    "derived",
                    "Parent reconstructs exact bounds and dependency retries",
                ),
                ("_portable_trace.py", "Trace"): (
                    "derived",
                    "Reconstruct selection, ordered roots and exact signs on replay",
                ),
                ("metrics.py", "MetricDefinition"): (
                    "role_required",
                    "Bind the Lean specification to the stage metric signature",
                ),
                ("knowledge.py", "DiagnosticSignature"): (
                    "derived",
                    "Field selection supplies the metric name and resolves the value",
                ),
                ("_diagnostic.py", "DiagnosticPlan"): (
                    "derived",
                    "Authenticate the inventory and checker from supplied inputs",
                ),
                ("_diagnostic.py", "DiagnosticReceipt"): (
                    "derived",
                    "Verify the saved diagnostic against its record digest",
                ),
                ("_entity_resolution.py", "EntitySource"): (
                    "derived",
                    "Bind the verified payload to its producing run and output",
                ),
                ("http.py", "HttpResult"): (
                    "derived",
                    "Verify the response body once at the retrieval boundary",
                ),
                ("catalog.py", "ArtifactQuery"): (
                    "role_required",
                    "Select a particular artifact path and distinguish files "
                    "from bundles",
                ),
                ("catalog.py", "_RunQueryContext"): (
                    "role_required",
                    "Filter and order runs by completion time",
                ),
                ("catalog.py", "CatalogMeasurement"): (
                    "derived",
                    "Keep the original stream position with its result citation",
                ),
                ("_portable_scalar_inputs.py", "ExpressionPlan"): (
                    "derived",
                    "Inline inherited plan fields",
                ),
                ("evidence.py", "VerifiedSnapshotFile"): (
                    "derived",
                    "Read the verified snapshot bytes from the required local path",
                ),
                ("evidence.py", "MetricVerificationReceipt"): (
                    "receipt_projection",
                    "Read the cited row and compare its producer and bits",
                ),
                ("reuse.py", "StageReuseKey"): (
                    "derived",
                    "Schema 6 fixes the startup contract",
                ),
            }[source]
        writer.writerow((*source, " ".join(prior), *target, concept, roles, law, use))
    return buffer.getvalue()


def library() -> tuple[list[Module], Schema, Bindings, list[Reduction], Evidence]:
    """Evaluate the checked Lean inventory and reject drift before linking."""
    cwd = ROOT / "lean"
    subprocess.run(
        [
            "lake",
            "-q",
            "build",
            "Ontology.Inventory",
            "Ontology.Relations",
            "Ontology.Passive",
            "Ontology.Correspondence",
            "Ontology.Erasure",
            "Ontology.Operations",
            "Ontology.Runtime",
            "Ontology.Storage",
            "Ontology.Expressions",
            "Ontology.Computation",
            "Ontology.Lifecycle",
            "Ontology.Behavior",
            "Portable.Certification.Scientific",
        ],
        cwd=cwd,
        check=True,
    )
    audit = audited()
    payload = [
        [(r["module"], r["current"]) for r in baseline()],
        [((r["module"], r["source"]), r["columns"].split()) for r in audit],
    ]
    stream = subprocess.check_output(
        ["lake", "env", "lean", "--run", "GenerateLibrary.lean"],
        cwd=cwd,
        input=json.dumps(payload).encode(),
    )
    (
        decisions,
        aliases,
        reductions,
        header,
        trials,
        tests,
        routes,
        products,
        summary_schema,
        signatures,
        views,
        runtime,
        surfaces,
        witnesses,
        lifecycle,
        behavior,
        names,
        *modules,
    ) = stream.splitlines()
    train, evaluate = json.loads(names)
    keys = ast.parse((PACKAGE / "keys.py").read_text())
    reserved = {
        item.target.id: ast.literal_eval(item.value)
        for item in keys.body
        if isinstance(item, ast.AnnAssign)
        and isinstance(item.target, ast.Name)
        and item.value is not None
    }
    if train != [reserved["MODEL"], reserved["RESUME_STATE"]] or evaluate != [
        reserved["MODEL"],
        [reserved["TEST"], reserved["PREDICTIONS"]],
    ]:
        raise ValueError("reserved stage names differ from Lean")
    changes = [
        (x, y, rule, detail) for x, (y, (rule, detail)) in json.loads(reductions)
    ]
    targets = {tuple(source): target for source, target, _, _ in changes}
    for row, (owner, _) in zip(audit, json.loads(decisions), strict=True):
        projected = {
            ("runtime.py", "PythonDistributionSpec"): "PythonEnvSpec",
            ("runtime.py", "PythonDistributionConflict"): "PythonEnvironmentDiagnosis",
            ("runtime.py", "CPUComputeSpec"): "LocalEnvironment",
            ("runtime.py", "CPUBackendContext"): "ExecutionContext",
            ("runtime.py", "NumPyRuntimeControlsReceipt"): "ProcessStartupReceipt",
            ("randomness.py", "PCG64InternalState"): "PCG64GeneratorState",
            ("randomness.py", "NumPyRNGState"): "MainProcessRNGState",
            ("evidence.py", "VerifiedInput"): "VerifiedArtifact",
        }.get((row["module"], row["source"]))
        if projected:
            row["owner"] = projected
        if (
            row["module"] == "execution/_reuse.py"
            and row["source"] == "ReuseStageResult"
        ):
            row["module"], row["owner"] = "stages.py", "ComputationResult"
        replacement = targets.get((row["module"], row["source"]))
        if replacement:
            row["module"], row["owner"] = replacement
        if row["module"] == "api.py":
            if row["source"].endswith("Request") or row["source"] in (
                "_OptionalSourceTrust",
                "Search",
            ):
                row["module"], row["owner"] = "_ontology.py", "Application"
            elif row["source"] == "RetrySuccess":
                row["owner"] = "RunCompletion"
            elif row["source"] in {
                "PlanDiffSuccess",
                "CompareRunsSuccess",
                "PreflightSuccess",
                "StatusSuccess",
                "LineageSuccess",
                "VerifyPointerSuccess",
            }:
                row["owner"] = "Response"
        if row["module"] == "_portable_gram.py" and row["source"] == "Decision":
            row["module"] = "_portable_planning.py"
        if row["module"] == "_portable_results.py" and row["source"] in {
            "Finding",
            "Cell",
        }:
            row["module"], row["owner"] = "_ontology.py", "ArtifactRef"
        if owner != [row["module"], row["owner"]]:
            raise ValueError(f"unexpected target for {row['source']}: {owner}")
    entries = json.loads(aliases)
    bindings = {tuple(k): v for k, v in entries}
    if len(bindings) != len(entries):
        raise ValueError("duplicate type specialization")
    schema = dict(json.loads(header))
    for groups in (("STORAGE", "RETENTION", "PUBLICATION"), ("CATALOG",)):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("PRAGMA foreign_keys=ON")
            for group in (*groups, "RECORDS"):
                for ddl in schema[group]:
                    db.execute(ddl)
            db.execute("PRAGMA foreign_key_check").fetchall()
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("invalid generated SQLite schema")
    return (
        [json.loads(line) for line in modules],
        schema,
        bindings,
        changes,
        (
            json.loads(trials),
            json.loads(tests),
            json.loads(routes),
            json.loads(products),
            json.loads(summary_schema),
            [
                dict(endpoint, wire_names=wire_names)
                for endpoint, wire_names in json.loads(signatures)
            ],
            json.loads(views),
            json.loads(runtime),
            json.loads(surfaces),
            json.loads(witnesses),
            json.loads(lifecycle),
            json.loads(behavior),
        ),
    )


def _functions(node: ast.Module | ast.ClassDef) -> list[str]:
    return [
        f.name
        for f in node.body
        if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]


def _field(name: str, annotation: str, initial: str | None) -> ast.AnnAssign:
    value = None if initial is None else ast.parse(initial, mode="eval").body
    return ast.AnnAssign(
        target=ast.Name(id=name, ctx=ast.Store()),
        annotation=ast.parse(annotation, mode="eval").body,
        value=value,
        simple=1,
    )


def signatures(source: str, endpoints: list[dict[str, Any]]) -> str:
    """Emit keyword arguments, operation effects and return types from Lean.

    Only explicitly local fetchers are supplied by the Python implementation.
    Decoding a wire request can never inject these dependencies.
    """
    tree = ast.parse(source)
    handlers = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and any(
            isinstance(d, ast.Call) and ast.unparse(d.func) == "_operation"
            for d in node.decorator_list
        )
    }
    lines = source.splitlines(keepends=True)
    edits = []
    for endpoint in endpoints:
        fn = handlers.pop(endpoint["handler"])
        (decorator,) = fn.decorator_list
        args = [
            f"{a['name']}: {a['annotation']}"
            + (" = " + a["initial"] if a["initial"] is not None else "")
            for a in endpoint["inputs"]
        ]
        for param in fn.args.kwonlyargs:
            if param.arg in {"fetcher", "left_fetcher", "right_fetcher"}:
                args.append(param.arg + ": StorageFetcher | None = None")
        params = "*, " + ", ".join(args) if args else ""
        head = (
            f"@_operation({endpoint['operation']!r}, {endpoint['effect']!r})\n"
            f"def {fn.name}({params}) -> {endpoint['result']}:\n"
        )
        start, end = decorator.lineno - 1, fn.body[0].lineno - 1
        if ast.dump(ast.parse(head + "    pass")) != ast.dump(
            ast.parse("".join(lines[start:end]) + "    pass")
        ):
            edits.append((start, end, head))
    if handlers:
        raise ValueError(f"unregistered API handlers {list(handlers)}")
    for start, end, head in sorted(edits, reverse=True):
        lines[start:end] = [head]
    return "".join(lines)


def _model_config(node: ast.stmt) -> bool:
    """Preserve the host's validation policy when replacing generated fields."""
    return (
        isinstance(node, ast.Assign)
        and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "model_config"
    )


def schema_drift(module: Module, tree: ast.Module) -> list[str]:
    """Compare direct class declarations with the evaluated Lean inventory.

    Reuse the linker's field constructor. Compare before linking, while the
    original source locations and unexpected Python fields still exist.
    """
    path, _, declarations = module
    issues: list[str] = []
    classes = sorted(
        (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)),
        key=lambda node: node.lineno,
    )
    # Preserve repeated names in different scopes. link() also enforces order.
    remaining = collections.defaultdict[str, collections.deque[Declaration]](
        collections.deque
    )
    for decl in declarations:
        remaining[decl[0]].append(decl)
    for node in classes:
        location = f"{path}:{node.lineno} {node.name}"
        if not remaining[node.name]:
            issues.append(f"{location} has no Lean declaration")
            continue
        _, _, bases, _, fields = remaining[node.name].popleft()
        expected = [ast.unparse(ast.parse(b, mode="eval")) for b in bases]
        actual = [ast.unparse(b) for b in node.bases]
        if actual != expected:
            issues.append(f"{location} bases: Lean {expected}, Python {actual}")
        declared = {k: _field(k, t, v) for k, _, t, v in fields}
        seen: list[str] = []
        for item in node.body:
            if not isinstance(item, ast.AnnAssign):
                continue
            key = ast.unparse(item.target)
            where = f"{path}:{item.lineno} {node.name}.{key}"
            if key in seen:
                issues.append(f"{where} repeated Python field")
            seen.append(key)
            if key not in declared:
                issues.append(f"{where} has no Lean field")
            elif ast.dump(item) != ast.dump(declared[key]):
                issues.append(
                    f"{where} differs: Lean {ast.unparse(declared[key])}, "
                    f"Python {ast.unparse(item)}"
                )
        for missing in sorted(declared.keys() - set(seen)):
            issues.append(
                f"{path}:{node.lineno} {node.name}.{missing} missing in Python"
            )
        if seen != list(declared) and sorted(seen) == sorted(declared):
            issues.append(
                f"{location} field order: Lean {list(declared)}, Python {seen}"
            )
    for queue in remaining.values():
        for decl in queue:
            issues.append(f"{path} {decl[0]} missing in Python")
    return issues


def schema_behavior(tree: ast.Module) -> dict[str, tuple[int, str]]:
    """Identify host behavior outside the generated list of direct fields."""
    aliases = {
        alias.asname or alias.name: alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }

    def symbol(expr: ast.expr) -> str:
        if isinstance(expr, ast.Call):
            expr = expr.func
        if isinstance(expr, ast.Name):
            return aliases.get(expr.id, expr.id)
        return expr.attr if isinstance(expr, ast.Attribute) else ""

    result: dict[str, tuple[int, str]] = {}

    def record(label: str, stmt: ast.stmt) -> None:
        key = label
        index = 1
        while key in result:
            index += 1
            key = f"{label} ({index})"
        result[key] = (stmt.lineno, ast.dump(stmt))

    factories = {"create_model", "make_dataclass", "TypedDict", "NamedTuple"}
    hooks = {
        "model_validator",
        "field_validator",
        "computed_field",
        "model_serializer",
        "field_serializer",
        "validator",
        "root_validator",
    }
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            if isinstance(node.value, ast.Call) and symbol(node.value) in factories:
                target = (
                    node.targets[0] if isinstance(node, ast.Assign) else node.target
                )
                record(f"dynamic schema {ast.unparse(target)}", node)
        if not isinstance(node, ast.ClassDef):
            continue
        # Mirroring fields into Library.lean can satisfy the linker while the
        # meaning of a changed field still needs a reviewer. Ignore method bodies.
        header = ast.ClassDef(
            name=node.name,
            bases=node.bases,
            keywords=node.keywords,
            decorator_list=node.decorator_list,
            type_params=node.type_params,
            body=[stmt for stmt in node.body if isinstance(stmt, ast.AnnAssign)],
        )
        record(f"{node.name} declaration", ast.copy_location(header, node))
        for stmt in node.body:
            if _model_config(stmt):
                record(f"{node.name}.model_config", stmt)
            elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if any(
                    symbol(d) in hooks for d in stmt.decorator_list
                ) or stmt.name in {
                    "__get_pydantic_core_schema__",
                    "model_post_init",
                    "__post_init__",
                }:
                    record(f"{node.name}.{stmt.name}", stmt)
            elif isinstance(stmt, (ast.If, ast.Try, ast.For, ast.With)):
                if any(isinstance(n, ast.AnnAssign) for n in ast.walk(stmt)):
                    record(f"{node.name} conditional fields", stmt)
    return result


def review_behavior(base: str) -> None:
    """Report changed host behavior against an explicit local Git revision."""

    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True)

    revision = git(
        "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}"
    ).strip()
    paths = git(
        "diff", "--no-renames", "--name-only", "-z", revision, "--", "src/viper", "lean"
    ).split("\0")
    lean = {p for p in paths if p.startswith("lean/") and p.endswith(".lean")}
    context = ""
    if not lean:
        context = " No Lean source changed."
    elif lean == {"lean/Ontology/Library.lean"}:
        context = " Only the Lean inventory changed."
    prefix = "::warning::" if os.environ.get("GITHUB_ACTIONS") == "true" else ""
    tracked = set(
        git("ls-tree", "-r", "--name-only", "-z", revision, "--", "src/viper").split(
            "\0"
        )
    )
    for path in sorted(paths):
        if not path.endswith(".py"):
            continue
        before = git("show", f"{revision}:{path}") if path in tracked else ""
        after = (ROOT / path).read_text() if (ROOT / path).is_file() else ""
        old = schema_behavior(ast.parse(before))
        new = schema_behavior(ast.parse(after))
        for key in sorted(old.keys() | new.keys()):
            if old.get(key, (0, ""))[1] == new.get(key, (0, ""))[1]:
                continue
            line = new.get(key, (1, ""))[0]
            change = (
                "removed"
                if key not in new
                else "added"
                if key not in old
                else "changed"
            )
            print(
                f"{prefix}{path}:{line} [schema review] {key} {change}.{context} "
                "Link Lean rule or host-only test."
            )


def link(module: Module, source: str, bindings: Bindings) -> str:
    """Replace the complete class field lists and bases with Lean's declarations."""
    path, functions, declarations = module
    tree = ast.parse(source, filename=path)
    expected = {name: value for (file, name), value in bindings.items() if file == path}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in expected:
                node.value = ast.parse(expected.pop(target.id), mode="eval").body
    if expected:
        raise ValueError(f"{path}: absent specialization {sorted(expected)}")
    if _functions(tree) != functions:
        raise ValueError(f"{path}: different host functions")
    classes = sorted(
        (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)),
        key=lambda n: n.lineno,
    )
    if [n.name for n in classes] != [d[0] for d in declarations]:
        raise ValueError(f"{path}: different class inventory")
    for node, (name, _, bases, methods, fields) in zip(
        classes, declarations, strict=True
    ):
        if _functions(node) != methods or node.keywords:
            raise ValueError(f"{path}.{name}: different host operations")
        # Keep the insertion point relative to the docstring and model config.
        old = [i for i, x in enumerate(node.body) if isinstance(x, ast.AnnAssign)]
        if old and old != list(range(old[0], old[-1] + 1)):
            raise ValueError(f"{path}.{name}: interleaved attributes")
        first = old[0] if old else int(isinstance(node.body[0], ast.Expr))
        if not old and first < len(node.body) and _model_config(node.body[first]):
            first += 1
        node.bases = [ast.parse(b, mode="eval").body for b in bases]
        node.body[first : first + len(old)] = [_field(k, t, v) for k, _, t, v in fields]
        if not node.body:
            node.body.append(ast.Pass())
    out = ast.unparse(ast.fix_missing_locations(tree)) + "\n"
    compile(out, path, "exec")
    return out


def materialize(
    source: str,
    emitted: str,
    owners: set[str],
    aliases: set[str],
) -> str:
    """Install only Lean-owned data bodies and specializations.

    Leave native validators, methods, decorators and module imports in place.
    A difference outside this boundary must be reconciled by its author.
    """
    before, after = ast.parse(source), ast.parse(emitted)
    lines = source.splitlines(keepends=True)
    edits: list[tuple[int, int, str]] = []

    def replace(old: ast.stmt, new: ast.stmt) -> None:
        if old.end_lineno is None:
            raise ValueError("missing source span")
        indent = " " * old.col_offset
        text = textwrap.indent(ast.unparse(new), indent)
        edits.append((old.lineno - 1, old.end_lineno, text + "\n"))

    def classes(tree: ast.Module) -> list[ast.ClassDef]:
        return sorted(
            (item for item in ast.walk(tree) if isinstance(item, ast.ClassDef)),
            key=lambda c: c.lineno,
        )

    for left, right in zip(classes(before), classes(after), strict=True):
        if left.name not in owners or ast.dump(left) == ast.dump(right):
            continue

        # An audited data carrier can now also implement operations. The
        # linker may restore its fields but may never alter a method body.
        def host(cls: ast.ClassDef) -> list[str]:
            return [
                ast.dump(item)
                for item in cls.body
                if not isinstance(item, ast.AnnAssign)
            ]

        if left.name != right.name or left.keywords or host(left) != host(right):
            raise ValueError(f"unexpected host behavior in {left.name}")
        if any(
            not (
                isinstance(member, (ast.AnnAssign, ast.Pass, ast.FunctionDef))
                or _model_config(member)
                or (
                    i == 0
                    and isinstance(member, ast.Expr)
                    and isinstance(member.value, ast.Constant)
                    and isinstance(member.value.value, str)
                )
            )
            for i, member in enumerate(left.body)
        ):
            raise ValueError(f"unexpected host statements in {left.name}")
        # A decorator has a separate span in the original source.
        right.decorator_list = []
        replace(left, right)
    for original, generated in zip(before.body, after.body, strict=True):
        if (
            isinstance(original, ast.Assign)
            and len(original.targets) == 1
            and isinstance(original.targets[0], ast.Name)
            and original.targets[0].id in aliases
            and ast.dump(original) != ast.dump(generated)
        ):
            replace(original, generated)
    for start, end, change in sorted(edits, reverse=True):
        lines[start:end] = [change]
    result = "".join(lines)
    if ast.dump(ast.parse(result)) != ast.dump(ast.parse(emitted)):
        raise ValueError(
            "review changes outside passive declarations before installation"
        )
    return result


def verify_generation(
    module: Module,
    emitted: str,
    bindings: Bindings,
    owners: set[str],
) -> None:
    """Erase the audited data and regenerate it from Lean in memory.

    A matching snapshot alone could conceal a generator that simply copied
    the input. Leave imports, docstrings, decorators and host code in place.
    Erase every audited base and field as well as every registered alias.
    """
    path = module[0]
    aliases = {name for file, name in bindings if file == path}
    if not owners and not aliases:
        return
    tree = ast.parse(emitted)
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name in owners:
            if node.name in found or ast.get_docstring(node) is None:
                raise ValueError(
                    f"{path}.{node.name}: ambiguous or undocumented carrier"
                )
            found.add(node.name)
            node.bases = []
            node.body = [
                item for item in node.body if not isinstance(item, ast.AnnAssign)
            ]
    if found != owners:
        raise ValueError(f"{path}: missing audited carriers {owners - found}")
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            name = statement.targets[0]
            if isinstance(name, ast.Name) and name.id in aliases:
                statement.value = ast.Constant(None)
    empty = ast.unparse(tree) + "\n"
    regenerated = link(module, empty, bindings)
    if ast.dump(ast.parse(regenerated)) != ast.dump(ast.parse(emitted)):
        raise ValueError(f"{path}: generation depends on handwritten fields")
    # Also exercise the source writer, whose edit boundary is narrower.
    materialize(empty, regenerated, owners, aliases)


def review(
    modules: list[Module], evidence: Evidence, changes: list[Reduction]
) -> tuple[str, str, str]:
    """Require a consumer decision for every emitted declaration."""
    (
        trials,
        tests,
        routes,
        products,
        _,
        _,
        views,
        runtime,
        surfaces,
        witnesses,
        lifecycle,
        behavior,
    ) = evidence
    roles = {role for role, _ in trials}
    if len(roles) != 19 or len(trials) != len(roles):
        raise ValueError("missing or repeated core concept")
    expected = [
        (name, role)
        for path, _, ds in modules
        if path == "_ontology.py"
        for name, role, *_ in ds
    ]
    if [(t[0], t[1]) for t in tests] != expected:
        raise ValueError("unwitnessed wire type")
    if len(dict(routes)) != len(routes) or len(routes) != 5:
        raise ValueError("incomplete publication routing")
    buf = io.StringIO()
    rows = csv.writer(buf, lineterminator="\n")
    rows.writerow(("scope", "name", "role", "consumer", "case", "answer A", "answer B"))
    for role, (trial, (left, right)) in trials:
        if left == right:
            raise ValueError("consumer did not distinguish the alternatives")
        rows.writerow(
            (
                "role",
                role,
                role,
                trial["question"],
                trial["fixed"] + " / " + trial["first"] + " / " + trial["second"],
                left,
                right,
            )
        )
    for name, role, question, example, a, b in tests:
        if a == b or role not in roles:
            raise ValueError("invalid wire example")
        rows.writerow(("wire", name, role, question, example, a, b))
    redirects = {tuple(old): tuple(new) for old, new, *_ in changes}
    redirects["api.py", "SearchResult"] = ("api.py", "Response")
    redirects["api.py", "Search"] = ("_ontology.py", "Application")
    owners: dict[tuple[str, ...], list[str]] = collections.defaultdict(list)
    for r in audited():
        old = (r["module"], r["source"])
        owners[redirects.get(old, old)].append(old[1])
    if len(products) != len(owners) or {tuple(p) for p in products} != set(owners):
        raise ValueError("different Lean and Python product inventories")
    inventory = io.StringIO()
    audit = csv.writer(inventory, lineterminator="\n")
    audit.writerow(
        (
            "module",
            "current",
            "concept",
            "passive sources",
            "decision",
            "question or next obligation",
        )
    )
    consumers = {row["view"]: row for row in views}
    for view, item in consumers.items():
        rows.writerow(
            (
                "api",
                view,
                item["field"],
                item["consumer"],
                "vary " + item["field"],
                item["first"],
                item["second"],
            )
        )
    interfaces = io.StringIO()
    variants = csv.writer(interfaces, lineterminator="\n")
    variants.writerow(
        ("module", "record", "fields", "slot", "consumer", "first", "second")
    )
    layouts = {tuple(key): " ".join(fields) for key, fields in surfaces}
    if len(layouts) != len(surfaces):
        raise ValueError("a runtime interface has multiple definitions")
    decisions = {}
    for path, name, slot, consumer, first, second, a, b in runtime:
        if a == b or first == second or (path, name) in decisions:
            raise ValueError(f"invalid runtime counterexample for {path}.{name}")
        decisions[path, name] = f"{consumer} via {slot}"
        variants.writerow(
            (path, name, layouts.pop((path, name)), slot, consumer, first, second)
        )
        rows.writerow(("runtime", name, slot, consumer, f"{first} / {second}", a, b))
    extra = {(path, name) for path, name, *_ in behavior}
    latest = {(path, name) for path, name, *_ in lifecycle}
    for path, name, slot, consumer, first, second, a, b in (
        witnesses + lifecycle + behavior
    ):
        if a == b or first == second or (path, name) in decisions:
            raise ValueError(f"invalid consumer counterexample for {path}.{name}")
        decisions[path, name] = f"{consumer} via {slot}"
        family = "storage"
        if (path, name) in extra:
            family = "behavior"
            name = f"{Path(path).with_suffix('').as_posix().replace('/', '.')}.{name}"
        elif (path, name) in latest:
            family = "lifecycle"
            name = f"{Path(path).with_suffix('').as_posix().replace('/', '.')}.{name}"
        elif path in {
            "_portable_tree.py",
            "_portable_sharing.py",
            "_portable_scalar_inputs.py",
        }:
            family = "expression"
        elif path.startswith("_portable_"):
            family = "computation"
            name = f"{Path(path).stem}.{name}"
        rows.writerow((family, name, slot, consumer, f"{first} / {second}", a, b))
    questions = {name: question for name, _, question, *_ in tests}
    for path, _, declarations in modules:
        for name, role, _, methods, fields in declarations:
            if role not in roles:
                raise ValueError(f"unwitnessed concept for {path}.{name}")
            prior = owners.pop((path, name), [])
            if path == "_ontology.py":
                decision, reason = "wire distinction witnessed", questions[name]
            elif path == "api.py" and name in consumers:
                example = consumers[name]
                decision, reason = (
                    "projection witnessed",
                    example["consumer"] + " via " + example["field"],
                )
            elif (path, name) in decisions:
                decision = "independent observation"
                reason = decisions.pop((path, name))
            elif prior:
                raise ValueError(f"unwitnessed audited source {path}.{name}: {prior}")
            else:
                raise ValueError(f"unreviewed library declaration {path}.{name}")
            audit.writerow((path, name, role, " ".join(prior), decision, reason))
    # The reviewed keys are frozen independently of regenerated CSVs.
    # Lean proves that the final group follows Reduction.compiler exactly.
    # Pin both inventories so compiler additions cannot hide an original omission.
    specification_keys = {
        ("_metric_call.py", "SpecificationObservation"),
        ("_metric_numpy.py", "_RationalCall"),
        ("_metric_numpy.py", "_RationalReply"),
        ("_metric_signature.py", "SpecificationBinding"),
        ("_rate_compiler.py", "RatePlan"),
        ("_rational_spec.py", "RationalPlan"),
        ("publication.py", "_Claim"),
        ("publication.py", "Paper"),
        ("specifications.py", "BooleanRates"),
        ("specifications.py", "_Contract"),
        ("specifications.py", "RationalSpec"),
        ("_methods.py", "Computation"),
        ("_result.py", "Clustering"),
        ("_result.py", "Bounded"),
        ("_result.py", "Selected"),
        ("_metric_numpy.py", "_RegisteredCall"),
        ("_metric_numpy.py", "_RegisteredReply"),
        ("_registered.py", "RegisteredPlan"),
    }
    storage_keys = {
        ("_gcp_hf_migration.py", "Rate"),
        ("_gcp_hf_migration.py", "Generation"),
        ("_gcp_hf_migration.py", "Scope"),
        ("_gcp_hf_migration.py", "Graph"),
        ("_gcp_hf_migration.py", "Plan"),
        ("_gcp_hf_migration.py", "ParityRun"),
        ("_gcp_hf_migration.py", "Rollout"),
        ("_gcp_hf_migration.py", "_LocalReader"),
        ("_benchmark_store.py", "PromotionDurabilityError"),
        ("_benchmark_store.py", "Settings"),
        ("_benchmark_store.py", "Store"),
        ("benchmarks.py", "Member"),
        ("benchmarks.py", "Result"),
        ("benchmarks.py", "Promotion"),
        ("benchmarks.py", "_Audit"),
        ("_cloud.py", "MissingGcsPayload"),
        ("_generation_cache.py", "GenerationProof"),
        ("_ontology_cloud.py", "Coverage"),
        ("_ontology_pack.py", "PackIndex"),
        ("_workspace_save.py", "SaveResult"),
        ("_workspace_save.py", "WorkspaceStatus"),
        ("_workspace_save.py", "_SavePlan"),
    }
    if {(p, n) for p, n, *_ in behavior[-len(storage_keys) :]} != storage_keys:
        raise ValueError("changed storage decision coverage")
    behavior = behavior[: -len(storage_keys)]
    previous = behavior[: -len(specification_keys)]
    if {(p, n) for p, n, *_ in behavior[len(previous) :]} != specification_keys:
        raise ValueError("changed specification decision coverage")
    publication_keys = {
        ("_cli_render.py", "CliFormatter"),
        ("publication.py", "MetricCitation"),
        ("publication.py", "ResultCitation"),
        ("runs.py", "ExternalRun"),
        ("catalog.py", "CatalogScanResult"),
        ("catalog.py", "CatalogResult"),
    }
    publication = previous[:-56][-len(publication_keys) :]
    if {(p, n) for p, n, *_ in publication} != publication_keys:
        raise ValueError("changed catalog and publication decision coverage")
    factor_keys = {
        ("authoring.py", "_Resolved"),
        ("authoring.py", "Draft"),
        ("authoring.py", "Factor"),
        ("authoring.py", "_ParamSchema"),
        ("authoring.py", "Param"),
        ("authoring.py", "FactorConfig"),
    }
    before_publication = previous[:-56][: -len(publication_keys)]
    if {(p, n) for p, n, *_ in before_publication[-len(factor_keys) :]} != factor_keys:
        raise ValueError("changed typed factor decision coverage")
    compiler = {(p, n) for p, n, *_ in previous[-56:]}
    additions = "\n".join(f"{p}:{n}" for p, n in sorted(compiler))
    if hashlib.sha256(additions.encode()).hexdigest() != (
        "fd0d422b839b68cbb8729e6b34b8347593de255a6e3a0d8236a73f5eb4d28631"
    ):
        raise ValueError("changed compiler decision coverage")
    benchmark_view = ("_verification/metrics.py", "_BenchmarkMeasurement")
    if benchmark_view not in extra:
        raise ValueError("missing benchmark measurement decision")
    # Keep the original saved input in place. Its read view, completed-run
    # output lookup and captured input snapshot each have separate witnesses.
    artifact_keys = {
        ("_verification/attempt.py", "_StageSnapshot"),
        ("benchmark.py", "_SavedInput"),
        ("artifact_values.py", "Artifact"),
        ("execution/results.py", "_RunOutputs"),
    }
    historical = ("benchmark.py", "RunArtifactDraft")
    if not artifact_keys <= extra or historical in extra:
        raise ValueError("changed artifact decision coverage")
    original = (
        extra
        - compiler
        - specification_keys
        - artifact_keys
        - {benchmark_view}
        - storage_keys
        - publication_keys
        - factor_keys
    ) | {historical}
    reviewed = "\n".join(f"{p}:{n}" for p, n in sorted(original))
    expected = "6cc327c4a8ba915a57c28848a55dcfa299e0d1ef88d500226b634a91bf78eb64"
    if hashlib.sha256(reviewed.encode()).hexdigest() != expected:
        raise ValueError("changed library decision coverage")
    if decisions:
        raise ValueError(f"unassigned observations {decisions}")
    if owners:
        raise ValueError(f"unassigned original source rows {owners}")
    if layouts:
        raise ValueError(f"missing runtime consumers {layouts}")
    return buf.getvalue(), inventory.getvalue(), interfaces.getvalue()


def index(modules: list[Module], schema: Schema, evidence: Evidence) -> str:
    """Generate the runtime projection vocabulary without importing host modules."""
    products = {tuple(p) for p in evidence[3]}
    wire_names = {}
    for endpoint in evidence[5]:
        names_by_argument = {
            arg["name"]: wire
            for arg, wire in zip(
                endpoint["inputs"], endpoint["wire_names"], strict=True
            )
            if arg["name"] != wire
        }
        if names_by_argument:
            wire_names[endpoint["operation"]] = names_by_argument
    names = tuple(k for k, _ in evidence[4])
    nullable = tuple(k for k, optional in evidence[4] if optional)
    if not names or len(set(names)) != len(names):
        raise ValueError("invalid Lean aggregate signature")
    lines = [
        '"""Generated from the Lean library and relation declarations."""',
        "",
        "from typing import Literal",
        "",
        "# fmt: off",
        f"SummaryField = Literal[{', '.join(map(repr, names))}]  # noqa: E501",
        f"SUMMARY_FIELDS = {names!r}  # noqa: E501",
        f"SUMMARY_NULLABLE = {nullable!r}  # noqa: E501",
        f"OUTPUT_KIND: dict[str, str] = {dict(evidence[2])!r}  # noqa: E501",
        f"WIRE_NAMES: dict[str, dict[str, str]] = {wire_names!r}  # noqa: E501",
        "WIRE_SHAPES: dict[str, str] = "
        f"{ {t[0]: t[1] for t in evidence[1]}!r}  # noqa: E501",
        *(f"{name} = {tuple(sql)!r}  # noqa: E501" for name, sql in schema.items()),
        "",
        "PROJECTIONS: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {",
    ]
    for path, _, classes in modules:
        for name, concept, _, _, fields in classes:
            key = "viper." + path[:-3].replace("/", ".") + "." + name
            pairs = tuple((part, k) for k, part, _, _ in fields)
            lines.append(f"    {key!r}: ({concept!r}, {pairs!r}),  # noqa: E501")
    lines += ["}", "", "PRODUCTS = frozenset(("]
    for path, name in sorted(products):
        key = "viper." + path[:-3].replace("/", ".") + "." + name
        lines.append(f"    {key!r},")
    return "\n".join([*lines, "))", "# fmt: on", ""])


def emit(output: Path, generated: dict[str, str]) -> None:
    """Install an import tree with type stubs, paper assets and kernel sources."""
    destination = output / "viper"
    if destination.exists():
        raise ValueError("choose a fresh output directory")
    destination.mkdir(parents=True)
    for path, content in generated.items():
        target = destination / path
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_text(content)
    for p in [
        PACKAGE / "py.typed",
        PACKAGE / "_viper_coil.pdf",
        *PACKAGE.glob("*.c"),
        *PACKAGE.glob("*.cu"),
    ]:
        shutil.copyfile(p, destination / p.name)
    for stub in PACKAGE.rglob("*.pyi"):
        target = destination / stub.relative_to(PACKAGE)
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(stub, target)


def _stage_sources(root: Path) -> None:
    """Copy tracked distribution inputs, excluding every checked-in package file."""
    files = subprocess.check_output(
        [
            "git",
            "ls-files",
            "-z",
            "--",
            ".github/workflows",
            "docs",
            "tests",
            "examples",
            "lean",
            "tools",
            "MANIFEST.in",
            "llms.txt",
            "AGENTS.md",
            "CHANGELOG.md",
            "CONTRIBUTING.md",
            "Makefile",
            "uv.lock",
        ],
        cwd=ROOT,
    )
    for name in files.decode().split("\0"):
        if name:
            source = ROOT / name
            if source.is_symlink() or not source.is_file():
                raise ValueError(f"unexpected distribution input: {name}")
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, root / name)


def _validate_archive(archive: Path, expected: dict[str, bytes]) -> None:
    """Require a complete emitted package and the Lean sources in the sdist."""
    with tarfile.open(archive) as bundle:
        files = {
            member.name.split("/", 1)[1]: member for member in bundle if member.isfile()
        }
        names = {p.removeprefix("src/") for p in files if p.startswith("src/viper/")}
        if names != expected.keys() or "lean/Ontology/Library.lean" not in files:
            raise ValueError("incomplete generated source archive")
        for name, data in expected.items():
            stream = bundle.extractfile(files["src/" + name])
            if stream is None or stream.read() != data:
                raise ValueError(f"source archive differs at {name}")


def _proof_assets(lean: Path) -> set[str]:
    """Derive the wheel's local proof imports independently of the build output."""
    pending = {"Portable.Certification.Specification"}
    assets: set[str] = set()
    while pending:
        module = pending.pop()
        path = Path(*module.split("."))
        source = lean / path.with_suffix(".lean")
        member = "viper/_native/lean/" + path.with_suffix(".olean").as_posix()
        if member in assets or not source.is_file():
            continue
        assets.add(member)
        for line in source.read_text().splitlines():
            if line.startswith(("import ", "public import ")):
                pending.add(line.removeprefix("public ").split()[1])
    return assets


def build(wheel: Path, generated: dict[str, str], *, sdist: bool = False) -> None:
    """Build in isolation from the emitted package and compare all shipped bytes."""
    with TemporaryDirectory() as staging:
        root = Path(staging)
        emit(root / "src", generated)
        for file in ("setup.py", "pyproject.toml", "LICENSE", "README.md"):
            shutil.copyfile(ROOT / file, root / file)
        # Wheel-only builds also compile the two Lean entry points.
        _stage_sources(root)
        # Without a target flag, build creates a source distribution and then
        # builds its wheel from the unpacked archive, like the release job.
        flags = [] if sdist else ["--wheel"]
        subprocess.run(
            [sys.executable, "-m", "build", *flags, "--no-isolation"],
            cwd=root,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        (distribution,) = (root / "dist").glob("*.whl")
        expected = {
            p.relative_to(root / "src").as_posix(): p.read_bytes()
            for p in (root / "src/viper").rglob("*")
            if p.is_file()
        }
        native = {
            "viper/_native/" + name
            for name in (
                "energy.so",
                "radix.so",
                "stage_reuse.so",
                "verifyPortableOutput",
                "verifyScreen",
                "LICENSE",
                "LICENSES",
            )
        }
        sources = ("VerifyModules.lean", "Methods/KMeans.lean", "Methods/Metrics.lean")
        native.update(_proof_assets(root / "lean"))
        native.update("viper/_native/" + name for name in sources)
        if distribution.name.endswith("-any.whl"):
            raise ValueError("native wheel lacks a platform tag")
        with ZipFile(distribution) as package:
            members = [n for n in package.namelist() if n.startswith("viper/")]
            if set(members) != expected.keys() | native or len(members) != len(
                set(members)
            ):
                raise ValueError("unexpected wheel inventory")
            for name in sources:
                if (
                    package.read("viper/_native/" + name)
                    != (root / "lean" / name).read_bytes()
                ):
                    raise ValueError(f"wheel differs from the Lean source at {name}")
            for name in native:
                info = package.getinfo(name)
                if not info.file_size or (
                    "/verify" in name and not (info.external_attr >> 16) & 0o111
                ):
                    raise ValueError(f"invalid native asset: {name}")
            for name, data in expected.items():
                if package.read(name) != data:
                    raise ValueError(f"wheel differs from the emitted tree at {name}")
        products = [distribution]
        if sdist:
            (archive,) = (root / "dist").glob("*.tar.gz")
            _validate_archive(archive, expected)
            products.append(archive)
        wheel.mkdir(parents=True, exist_ok=True)
        for file in products:
            if (wheel / file.name).exists():
                raise FileExistsError(wheel / file.name)
        for file in products:
            with file.open("rb") as source, (wheel / file.name).open("xb") as target:
                shutil.copyfileobj(source, target)
            print(wheel / file.name)


def generate(
    modules: list[Module],
    schema: Schema,
    bindings: Bindings,
    changes: list[Reduction],
    evidence: Evidence,
    output: Path | None,
    write: bool,
    wheel: Path | None,
    dist: Path | None,
) -> None:
    """Check every Python module, including modules without classes."""
    actual = {p.relative_to(PACKAGE).as_posix() for p in PACKAGE.rglob("*.py")} - {
        INDEX
    }
    paths = {m[0] for m in modules}
    if actual != paths or len(modules) != len(paths):
        raise ValueError(
            f"module inventory: Python only {sorted(actual - paths)}, "
            f"Lean only {sorted(paths - actual)}, "
            f"duplicate Lean paths {len(modules) - len(paths)}"
        )
    if not write and output is None:
        problems = [
            problem
            for module in modules
            for problem in schema_drift(
                module, ast.parse((PACKAGE / module[0]).read_text(), filename=module[0])
            )
        ]
        if problems:
            raise ValueError("Lean/Python schema drift:\n" + "\n".join(problems))
    if {p for p, _ in bindings} - paths:
        raise ValueError("unlinked specialization")
    table = crosswalk(modules, changes)
    if not write and (not CROSSWALK.exists() or CROSSWALK.read_text() != table):
        raise ValueError("stale ontology reduction table")
    checked, reopened, surfaces = review(modules, evidence, changes)
    if not write and INTERFACES.read_text() != surfaces:
        raise ValueError("stale runtime interfaces")
    if not write and (GATE.read_text() != checked or REVIEW.read_text() != reopened):
        raise ValueError("stale erasure audit")
    generated = {INDEX: index(modules, schema, evidence)}
    stale = []
    owners: dict[str, set[str]] = collections.defaultdict(set)
    for row in audited():
        key = (row["module"], row["source"])
        if key == ("api.py", "Search"):
            owners["_ontology.py"].add("Application")
            continue
        target = next(
            (tuple(new) for old, new, *_ in changes if tuple(old) == key), None
        )
        if target is None:
            owners[row["module"]].add(row["owner"])
        else:
            owners[target[0]].add(target[1])
    refresh: dict[str, str] = {}
    for m in modules:
        path = m[0]
        source = (PACKAGE / path).read_text()
        original = source
        if path == "api.py":
            source = signatures(source, evidence[5])
        out = link(m, source, bindings)
        verify_generation(m, out, bindings, owners[path])
        if ast.dump(ast.parse(out)) != ast.dump(ast.parse(original)):
            stale.append(path)
            if write:
                refresh[path] = materialize(
                    source, out, owners[path], {n for p, n in bindings if p == path}
                )
        generated[path] = out
    if (
        not (PACKAGE / INDEX).exists()
        or (PACKAGE / INDEX).read_text() != generated[INDEX]
    ):
        stale.append(INDEX)
    if output:
        emit(output, generated)
    if write:
        # All modules have passed their structural checks before the first write.
        for path, text in refresh.items():
            (PACKAGE / path).write_text(text)
        (PACKAGE / INDEX).write_text(generated[INDEX])
        CROSSWALK.write_text(table)
        GATE.write_text(checked)
        REVIEW.write_text(reopened)
        INTERFACES.write_text(surfaces)
    elif stale and output is None:
        raise ValueError(f"stale Python declarations: {stale}")
    if wheel:
        build(wheel, generated)
    if dist:
        build(dist, generated, sdist=True)
    counts = collections.Counter(c[1] for m in modules for c in m[2])
    print(
        json.dumps(
            dict(
                audited_declarations=len(audited()),
                regenerated_carriers=sum(map(len, owners.values())),
                regenerated_aliases=len(bindings),
                modules=len(paths),
                classes=sum(counts.values()),
                fields=sum(len(c[4]) for m in modules for c in m[2]),
                functions=sum(len(m[1]) for m in modules),
                methods=sum(len(c[3]) for m in modules for c in m[2]),
                concepts=counts,
            ),
            sort_keys=True,
        )
    )


def main() -> None:
    """Check generated declarations and optionally emit a complete Python package."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emit", type=Path)
    parser.add_argument("--write", action="store_true")
    distribution = parser.add_mutually_exclusive_group()
    distribution.add_argument(
        "--dist",
        type=Path,
        help="Check source and wheel distributions from the emitted package.",
    )
    distribution.add_argument(
        "--wheel", type=Path, help="Build and verify a wheel in this directory."
    )
    parser.add_argument(
        "--review-base",
        help="Only review changes to host schema behavior since this Git revision.",
    )
    args = parser.parse_args()
    if args.review_base:
        if args.write or args.emit or args.dist or args.wheel:
            parser.error("--review-base runs separately from generation")
        review_behavior(args.review_base)
        return
    generate(*library(), args.emit, args.write, args.wheel, args.dist)


if __name__ == "__main__":
    main()
