"""Link Lean declarations with Python operations and check the checked-in package.

Use --emit DIR to build an importable package or --write to refresh changed
declarations. Functions, validators, decorators and native kernels are host
implementations. Their bodies are deliberately outside the declaration proof.
"""

from __future__ import annotations

import argparse
import ast
import collections
import json
import shutil
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src/viper"
INDEX = "_projections.py"
Field = tuple[str, str, str, str | None]
Declaration = tuple[str, str, list[str], list[str], list[Field]]
Module = tuple[str, list[str], list[Declaration]]


Schema = dict[str, list[str]]


def library() -> tuple[list[Module], Schema]:
    """Evaluate the checked Lean inventory and reject drift before linking."""
    cwd = ROOT / "lean"
    subprocess.run(
        ["lake", "-q", "build", "Ontology.Inventory", "Ontology.Relations"],
        cwd=cwd,
        check=True,
    )
    stream = subprocess.check_output(
        ["lake", "env", "lean", "--run", "GenerateLibrary.lean"], cwd=cwd
    )
    header, *modules = stream.splitlines()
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
    return [json.loads(line) for line in modules], schema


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


def generate(
    modules: list[Module], schema: Schema, output: Path | None, write: bool
) -> None:
    """Check every Python module, including modules without classes."""
    actual = {p.relative_to(PACKAGE).as_posix() for p in PACKAGE.rglob("*.py")} - {
        INDEX
    }
    paths = {m[0] for m in modules}
    if actual != paths or len(modules) != len(paths):
        raise ValueError(f"module inventory: {actual ^ paths}")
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
    if write:
        for path in stale:
            if path != INDEX:
                raise ValueError(
                    f"{path}: review the emitted declaration diff before installation"
                )
        (PACKAGE / INDEX).write_text(generated[INDEX])
    elif stale and output is None:
        raise ValueError(f"stale Python declarations: {stale}")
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
    args = parser.parse_args()
    generate(*library(), args.emit, args.write)


if __name__ == "__main__":
    main()
