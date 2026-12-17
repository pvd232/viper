"""Link Lean declarations with Python operations and check the checked-in package.

Use --emit DIR to build an importable tree, --wheel DIR to package it,
or --write to refresh the checked-in projection and SQL vocabulary.
Functions, validators, decorators and native kernels are host implementations.
Their bodies are outside the declaration proof.
"""

from __future__ import annotations

import argparse
import ast
import collections
import csv
import io
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src/viper"
INDEX = "_projections.py"
Field = tuple[str, str, str, str | None]
Declaration = tuple[str, str, list[str], list[str], list[Field]]
Module = tuple[str, list[str], list[Declaration]]


Schema = dict[str, list[str]]
Rename = tuple[tuple[str, str], tuple[str, str]]


def library() -> tuple[list[Module], Schema, list[Rename]]:
    """Evaluate the checked Lean inventory and reject drift before linking."""
    cwd = ROOT / "lean"
    subprocess.run(
        [
            "lake",
            "-q",
            "build",
            "Ontology.Inventory",
            "Ontology.Relations",
            "Ontology.Migration",
            "Ontology.Correspondence",
        ],
        cwd=cwd,
        check=True,
    )
    stream = subprocess.check_output(
        ["lake", "env", "lean", "--run", "GenerateLibrary.lean"], cwd=cwd
    )
    header, renames, *modules = stream.splitlines()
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
    return [json.loads(line) for line in modules], schema, json.loads(renames)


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


def link(module: Module, source: str) -> str:
    """Replace the complete class field lists and bases with Lean's declarations."""
    path, functions, declarations = module
    tree = ast.parse(source, filename=path)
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
        node.bases = [ast.parse(b, mode="eval").body for b in bases]
        node.body[first : first + len(old)] = [_field(k, t, v) for k, _, t, v in fields]
        if not node.body:
            node.body.append(ast.Pass())
    out = ast.unparse(ast.fix_missing_locations(tree)) + "\n"
    compile(out, path, "exec")
    return out


def index(modules: list[Module], schema: Schema) -> str:
    """Generate the runtime projection vocabulary without importing host modules."""
    lines = [
        '"""Generated from the Lean library and relation declarations."""',
        "",
        "# fmt: off",
        *(f"{name} = {tuple(sql)!r}  # noqa: E501" for name, sql in schema.items()),
        "",
        "PROJECTIONS: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {",
    ]
    for path, _, classes in modules:
        for name, concept, _, _, fields in classes:
            key = "viper." + path[:-3].replace("/", ".") + "." + name
            pairs = tuple((part, k) for k, part, _, _ in fields)
            lines.append(f"    {key!r}: ({concept!r}, {pairs!r}),  # noqa: E501")
    return "\n".join([*lines, "}", "# fmt: on", ""])


def _consolidations() -> dict[
    tuple[str, str], tuple[list[str], tuple[str, str], list[str]]
]:
    """Load the exact source and destination names and columns checked in Lean."""
    payload = subprocess.check_output(
        ["lake", "env", "lean", "--run", "GenerateLibrary.lean", "--consolidations"],
        cwd=ROOT / "lean",
    )
    routes = {}
    for (source, columns), (target, fields) in json.loads(payload):
        key = tuple(source)
        if key in routes:
            raise ValueError(f"ambiguous owner: {key}")
        routes[key] = (columns, tuple(target), fields)
    return routes


def _positions(name: str, names: list[str], destination: list[str]) -> str:
    """Explain how to reach each original fact from its new owner.

    Paths beginning at digest refer to the producer evidence for the sealed
    artifact. A digest alone cannot reconstruct the original physical path.
    """
    paths = {
        "BoundMeasurement": {
            "origin": "measurement.origin",
            "field": "measurement.observations[i]",
            "measurement": "measurement.observations[i]",
            "verification": "verification.observations[i]",
            "verifier": "verification.execution",
            "metric": "plan.metric",
            "source": "plan.source",
            "policy": "plan.policy",
            "citation": "citation.select(i).select(field)",
        },
        "FieldValue": {
            "field": "measurement.observations[i].field",
            "execution": "measurement.execution",
            "ordinal": "measurement.observations[i].ordinal",
            "outcome": "measurement.observations[i].outcome",
        },
        "MeasurementAddress": {
            "run_id": "digest->producer.run",
            "attempt_id": "digest->producer.attempt",
            "stage_id": "digest->producer.stage",
            "file": "digest->producer.file",
            "ordinal": "selector[0]",
        },
    }
    result = []
    for key in names:
        path = paths.get(name, {}).get(key, key)
        root = re.split(r"\.|\[|->", path, maxsplit=1)[0]
        if root not in destination:
            raise ValueError(f"missing field path: {name}.{key}")
        result.append(f"{key}={path}")
    return " ".join(result)


def crosswalk(
    baseline: str, modules: list[Module], renames: list[Rename], table: Path | None
) -> None:
    """Map each source once and permit only declared many-to-one ownership."""
    source = subprocess.check_output(
        ["git", "archive", baseline, "src/viper"], cwd=ROOT
    )
    targets = {
        (path, c[0]): [f[0] for f in c[4]] for path, _, cs in modules for c in cs
    }
    routes = _consolidations()
    seen: set[tuple[str, str]] = set()
    owners: dict[tuple[str, str], list[tuple[str, str, list[str]]]] = {}
    original: list[tuple[tuple[str, str], list[str]]] = []
    classes: list[ast.ClassDef] = []
    count = 0
    with tarfile.open(fileobj=io.BytesIO(source)) as archive:
        for item in archive:
            if not item.isfile() or not item.name.endswith(".py"):
                continue
            file = archive.extractfile(item)
            if file is None:
                raise ValueError(item.name)
            tree = ast.parse(file.read())
            path = item.name.removeprefix("src/viper/")
            for node in ast.walk(tree):
                if not isinstance(node, ast.ClassDef):
                    continue
                key = (path, node.name)
                if key in seen:
                    raise ValueError(f"ambiguous origin: {key}")
                seen.add(key)
                fields = [
                    ast.unparse(f.target)
                    for f in node.body
                    if isinstance(f, ast.AnnAssign)
                ]
                if key in routes:
                    prior, target, expected = routes[key]
                    if fields != prior or targets.get(target) != expected:
                        raise ValueError(f"stale consolidation: {key}")
                else:
                    target = key
                    for a, b in renames:
                        if target == tuple(a):
                            target = tuple(b)
                        elif target == tuple(b):
                            target = tuple(a)
                    if target not in targets or fields != [
                        k for k in targets[target] if k in fields
                    ]:
                        raise ValueError(f"missing or reordered fields: {key}")
                _positions(node.name, fields, targets[target])
                owners.setdefault(target, []).append((path, node.name, fields))
                original.append((key, fields))
                classes.append(node)
                count += len(fields)
    # Lean receives the original declarations directly, before any target selection.
    subprocess.run(
        ["lake", "env", "lean", "--run", "GenerateLibrary.lean", "--check-migration"],
        cwd=ROOT / "lean",
        input=json.dumps(original).encode(),
        check=True,
    )
    if table:
        _write_table(table, modules, owners)
    print(
        json.dumps(
            {
                "baseline": baseline,
                "mapped_classes": len(seen),
                "mapped_fields": count,
                "owners": len(owners),
                "consolidations": len(seen.intersection(routes)),
                **model_counts(classes),
            }
        )
    )


def _write_table(
    table: Path,
    modules: list[Module],
    owners: dict[tuple[str, str], list[tuple[str, str, list[str]]]],
) -> None:
    """Retain a row for every source, including shared destinations."""
    with table.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            [
                "module",
                "original",
                "current",
                "concept",
                "original fields",
                "ordered field roles",
                "host methods",
                "target module",
                "field paths",
            ]
        )
        for path, _, cs in modules:
            for name, concept, _, methods, attributes in cs:
                sources = owners.get((path, name), [(path, "", [])])
                for old_module, previous, names in sorted(sources):
                    writer.writerow(
                        [
                            old_module,
                            previous,
                            name,
                            concept,
                            " ".join(names),
                            " ".join(f"{key}={role}" for key, role, _, _ in attributes),
                            " ".join(methods),
                            path,
                            _positions(previous, names, [f[0] for f in attributes]),
                        ]
                    )


def model_counts(classes: list[ast.ClassDef]) -> dict[str, int]:
    """Count nominal model declarations without executing the legacy checkout."""
    bases = {"BaseModel", "RootModel", "BaseSettings"}

    def model(node: ast.ClassDef) -> bool:
        return any(
            ast.unparse(b).split("[", 1)[0].rsplit(".", 1)[-1] in bases
            for b in node.bases
        )

    while True:
        added = {n.name for n in classes if model(n)} - bases
        if not added:
            break
        bases.update(added)
    models = [n for n in classes if model(n)]
    return {
        "model_classes": len(models),
        "model_annotations": sum(
            isinstance(f, ast.AnnAssign) for n in models for f in n.body
        ),
    }


def _definitions(
    revision: str,
) -> tuple[dict[tuple[str, str], str], dict[str, tuple[str, str]]]:
    """Read immutable source, including private structures and both SQLite stores."""
    raw = subprocess.check_output(
        [
            "git",
            "archive",
            revision,
            "lean",
            "src/viper/_storage_registry.py",
            "src/viper/catalog.py",
        ],
        cwd=ROOT,
    )
    declarations: dict[tuple[str, str], str] = {}
    tables: dict[str, tuple[str, str]] = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for entry in archive:
            if not entry.isfile() or not entry.name.endswith((".lean", ".py")):
                continue
            stream = archive.extractfile(entry)
            if stream is None:
                raise ValueError(entry.name)
            source = stream.read()
            if entry.name.endswith(".lean"):
                names = re.findall(
                    r"^((?:private )?(?:structure|inductive)) (\w+)",
                    source.decode(),
                    re.MULTILINE,
                )
                if names and source != (ROOT / entry.name).read_bytes():
                    raise ValueError(
                        f"review changed formal definitions in {entry.name}"
                    )
                for kind, key in names:
                    identifier = (entry.name.removeprefix("lean/"), key)
                    if identifier in declarations:
                        raise ValueError(f"ambiguous formal declaration {identifier}")
                    declarations[identifier] = kind
            else:
                for node in ast.walk(ast.parse(source)):
                    if not isinstance(node, ast.Constant) or not isinstance(
                        node.value, str
                    ):
                        continue
                    for part in node.value.split(";"):
                        sql = " ".join(part.split())
                        match = re.match(r"CREATE TABLE (?:IF NOT EXISTS )?(\w+)", sql)
                        if match:
                            key = match[1]
                            if key in tables:
                                raise ValueError(f"ambiguous table {key}")
                            tables[key] = (entry.name, sql)
    return declarations, tables


def correspondence(path: Path) -> None:
    """Match each original formal type and SQL definition to its Lean role."""
    definitions, sql = json.loads(
        subprocess.check_output(
            [
                "lake",
                "env",
                "lean",
                "--run",
                "GenerateLibrary.lean",
                "--correspondence",
            ],
            cwd=ROOT / "lean",
        )
    )
    prior, before = _definitions("e3ac9674addf6a70675d52e8ed03535e7d7dad20")
    current, after = _definitions("1b7d8c064ba88cdeff22fee61791e48c4dc4737b")
    if not prior.items() <= current.items() or before != after:
        raise ValueError("the two migration baselines disagree")
    if {tuple(k) for k, _ in definitions} != current.keys():
        raise ValueError("different Lean declaration set")
    if {k for k, _ in sql} != set(before) | {"records", "bindings"}:
        raise ValueError("different SQL table set")
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            (
                "kind",
                "declaration",
                "concept",
                "definition",
                "introduced",
                "disposition",
            )
        )
        for (module, name), role in definitions:
            key = (module, name)
            writer.writerow(
                (
                    current[key],
                    name,
                    role,
                    "lean/" + module,
                    "legacy" if key in prior else "compiler",
                    "preserved",
                )
            )
        for name, (role, ddl) in sql:
            legacy = name in before
            if legacy and before[name][1] != ddl:
                raise ValueError(f"SQL definition changed: {name}")
            writer.writerow(
                (
                    "SQL table",
                    name,
                    role,
                    "lean/Ontology/Relations.lean",
                    "legacy" if legacy else "ontology",
                    f"preserves DDL in {before[name][0]}"
                    if legacy
                    else "new binding store",
                )
            )
    print(
        json.dumps(
            {
                "formal": len(current),
                "legacy": collections.Counter(
                    x.removeprefix("private ") for x in prior.values()
                ),
                "original_tables": len(before),
                "generated_tables": len(sql),
            }
        )
    )


def emit(output: Path, generated: dict[str, str]) -> None:
    """Install a fresh import tree including every native kernel source."""
    destination = output / "viper"
    if destination.exists():
        raise ValueError("choose a fresh output directory")
    destination.mkdir(parents=True)
    for path, content in generated.items():
        target = destination / path
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_text(content)
    for p in [PACKAGE / "py.typed", *PACKAGE.glob("*.c")]:
        shutil.copyfile(p, destination / p.name)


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


def build(wheel: Path, generated: dict[str, str], *, sdist: bool = False) -> None:
    """Build in isolation from the emitted package and compare all shipped bytes."""
    with TemporaryDirectory() as staging:
        root = Path(staging)
        emit(root / "src", generated)
        for file in ("setup.py", "pyproject.toml", "LICENSE", "README.md"):
            shutil.copyfile(ROOT / file, root / file)
        if sdist:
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
        with ZipFile(distribution) as package:
            installed = {
                n: package.read(n) for n in package.namelist() if n.startswith("viper/")
            }
        if installed != expected:
            raise ValueError("wheel contents differ from the emitted tree")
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
    renames: list[Rename],
    output: Path | None,
    write: bool,
    baseline: str | None,
    table: Path | None,
    wheel: Path | None,
    dist: Path | None,
    verify_history: bool,
) -> None:
    """Check every Python module, including modules without classes."""
    actual = {p.relative_to(PACKAGE).as_posix() for p in PACKAGE.rglob("*.py")} - {
        INDEX
    }
    paths = {m[0] for m in modules}
    if actual != paths or len(modules) != len(paths):
        raise ValueError(f"module inventory: {actual ^ paths}")
    if baseline:
        crosswalk(baseline, modules, renames, table)
    if verify_history:
        with TemporaryDirectory() as temp:
            formal = Path(temp) / "ontology-schema.csv"
            correspondence(formal)
            if (
                formal.read_bytes()
                != (ROOT / "docs/reference" / formal.name).read_bytes()
            ):
                raise ValueError("stale formal and SQL correspondence")
        for ref, filename in (
            ("e3ac9674addf6a70675d52e8ed03535e7d7dad20", "ontology-legacy.csv"),
            ("1b7d8c064ba88cdeff22fee61791e48c4dc4737b", "ontology-map.csv"),
        ):
            with TemporaryDirectory() as temp:
                export = Path(temp) / filename
                crosswalk(ref, modules, renames, export)
                if (
                    export.read_bytes()
                    != (ROOT / "docs/reference" / filename).read_bytes()
                ):
                    raise ValueError(f"stale migration table: {filename}")
    generated = {INDEX: index(modules, schema)}
    stale = []
    for m in modules:
        path = m[0]
        source = (PACKAGE / path).read_text()
        out = link(m, source)
        if ast.dump(ast.parse(out)) != ast.dump(ast.parse(source)):
            stale.append(path)
        generated[path] = out
    if (
        not (PACKAGE / INDEX).exists()
        or (PACKAGE / INDEX).read_text() != generated[INDEX]
    ):
        stale.append(INDEX)
    if output:
        emit(output, generated)
    if write:
        for path in stale:
            if path != INDEX:
                raise ValueError(
                    f"{path}: review the emitted declaration diff before installation"
                )
        (PACKAGE / INDEX).write_text(generated[INDEX])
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
    parser.add_argument(
        "--baseline", help="Compare every class and field against a Git revision."
    )
    distribution = parser.add_mutually_exclusive_group()
    distribution.add_argument(
        "--dist",
        type=Path,
        help="Check source and wheel distributions from the emitted package.",
    )
    distribution.add_argument(
        "--wheel", type=Path, help="Build and verify a wheel in this directory."
    )
    parser.add_argument("--table", type=Path, help="Export the class crosswalk as CSV.")
    parser.add_argument(
        "--verify-history",
        action="store_true",
        help="Check both committed crosswalks against their Git trees.",
    )
    parser.add_argument(
        "--schema", type=Path, help="Export Lean and SQL correspondence."
    )
    args = parser.parse_args()
    if args.table and not args.baseline:
        parser.error("--table requires --baseline")
    declarations = library()
    if args.schema:
        correspondence(args.schema)
    generate(
        *declarations,
        args.emit,
        args.write,
        args.baseline,
        args.table,
        args.wheel,
        args.dist,
        args.verify_history,
    )


if __name__ == "__main__":
    main()
