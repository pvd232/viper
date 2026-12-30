"""Verify public documentation against the executable package."""

from __future__ import annotations

import ast
import itertools
import json
import re
import shlex
import sys
import tomllib
from pathlib import Path

import pytest

from tests._documentation import (
    ROOT,
    code_blocks,
    decoded_local_link,
    dotted_name,
    github_anchors,
    invocation_errors,
    local_links,
    python_blocks,
)
from tests.fixtures import catalog_artifact
from viper import _subprocess as subprocess
from viper.api import (
    OPERATIONS,
    REQUEST_REGISTRY,
    SCHEMA_REGISTRY,
    OperationName,
    operation_success_model,
)
from viper.cli import (
    _CATALOG_COLLECTIONS,
    _COMMAND_PATHS,
    CLI_OPERATION_REGISTRY,
    CliParseError,
    build_parser,
    main,
)
from viper.diagnostics import Invocation

API_REFERENCE = ROOT / "docs/reference/api.md"

PUBLIC_MARKDOWN = (
    ROOT / "README.md",
    ROOT / "CHANGELOG.md",
    ROOT / "CONTRIBUTING.md",
    *sorted((ROOT / "docs").rglob("*.md")),
    *sorted((ROOT / "examples").rglob("*.md")),
    ROOT / "tests/README.md",
)


def test_public_python_examples_are_syntactically_valid() -> None:
    """Require every published Python fence to parse with supported syntax."""
    for document in PUBLIC_MARKDOWN:
        for block in python_blocks(document.read_text()):
            ast.parse(block, filename=str(document), feature_version=(3, 12))


@pytest.mark.parametrize("opening", ("```python", "``` python", "```python "))
def test_fence_spacing_preserves_the_executed_program(opening: str) -> None:
    """Execute the same documented program across valid language-label spacing."""
    programs = python_blocks(f"{opening}\nanswer = 6 * 7\n```\n")
    assert len(programs) == 1
    namespace: dict[str, object] = {}
    exec(compile(programs[0], "<documented program>", "exec"), namespace)
    assert namespace["answer"] == 42


def test_current_documentation_imports_and_calls_match_the_live_api() -> None:
    """Reject retired imports, missing arguments, and misspelled model fields."""
    documents = (
        ROOT / "README.md",
        *sorted((ROOT / "docs/tutorials").glob("*.md")),
        *sorted((ROOT / "docs/how-to").glob("*.md")),
        *sorted((ROOT / "docs/reference").glob("*.md")),
        *sorted((ROOT / "docs/explanation").glob("*.md")),
    )
    failures = []
    for document in documents:
        program = "\n\n".join(python_blocks(document.read_text()))
        failures.extend(
            f"{document.relative_to(ROOT)}: {error}"
            for error in invocation_errors(program)
        )
    for example in sorted((ROOT / "examples").glob("*.py")):
        failures.extend(
            f"{example.relative_to(ROOT)}: {error}"
            for error in invocation_errors(example.read_text())
        )
    assert failures == []


@pytest.mark.parametrize(
    "program",
    (
        "from viper.authoring import retired_stage",
        "from viper.authoring import stage\nstage()",
        "from viper.knowledge import AssertionQuery\n"
        'AssertionQuery(assertion_ids=("missing",))',
        "from viper.metrics import FloatComparator\n"
        'FloatComparator(mode="exact", tolerence=0)',
        "from viper import execution\nexecution.retired_run()",
    ),
)
def test_invocation_checker_rejects_stale_or_incomplete_examples(program: str) -> None:
    """Prove the checker detects import, signature, model-key, and module-call drift."""
    assert invocation_errors(program)


def _documented_cli_commands(markdown: str) -> tuple[str, ...]:
    """Collect shell-block and inline VIPER invocations from current Markdown."""
    commands = []
    for language in ("bash", "sh", "shell", "zsh"):
        for block in code_blocks(markdown, language):
            for line in block.replace("\\\n", " ").splitlines():
                command = line.strip().removeprefix("$ ").removeprefix("uv run ")
                if command.startswith("viper "):
                    commands.append(command)
    prose = re.sub(r"^```[^\n]*\n.*?^```[ \t]*$", "", markdown, flags=re.M | re.S)
    commands.extend(re.findall(r"(?<!`)`(viper [^`\n]+)`(?!`)", prose))
    return tuple(commands)


def _check_documented_cli(command: str) -> None:
    """Validate syntax without executing a workspace operation."""
    arguments = shlex.split(command.partition(" > ")[0], comments=True)[1:]
    arguments = ["{}" if arg == "$(cat attempt-1.json)" else arg for arg in arguments]
    # These prose references name command groups rather than complete invocations.
    if arguments in (["catalog", "retention"], ["run", "finalize"]):
        arguments = ["help", *arguments]
    if arguments == ["help", "COMMAND"]:
        arguments = ["help", "catalog"]
    if arguments[:1] == ["help"] or arguments == ["catalog", "help"]:
        assert main(arguments) == 0, command
    elif "--help" in arguments or "--version" in arguments:
        with pytest.raises(SystemExit) as exited:
            build_parser().parse_args(arguments)
        assert exited.value.code == 0, command
    else:
        build_parser().parse_args(arguments)


@pytest.mark.documentation(
    ("docs/how-to/catalog-knowledge-mcp.md", "bash", (1,)),
    ("docs/reference/cli.md", "bash", (0, 2, 3)),
)
def test_current_documented_cli_invocations_match_the_parser() -> None:
    """Parse displayed commands without executing workspace mutations."""
    documents = (
        ROOT / "README.md",
        ROOT / "docs/README.md",
        *sorted((ROOT / "docs/tutorials").glob("*.md")),
        *sorted((ROOT / "docs/how-to").glob("*.md")),
        *sorted((ROOT / "docs/reference").glob("*.md")),
        *sorted((ROOT / "docs/explanation").glob("*.md")),
    )
    failures = []
    for document in documents:
        for command in _documented_cli_commands(document.read_text()):
            try:
                _check_documented_cli(command)
            except (CliParseError, AssertionError) as error:
                failures.append(f"{document.relative_to(ROOT)}: {command}: {error}")
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize(
    "markdown",
    (
        "Use `viper save --dry-run`.",
        "```bash\nviper save --dry-run\n```",
        "``` sh\n  $ uv run viper save --dry-run\n```",
    ),
)
def test_documented_cli_checker_rejects_retired_flags(markdown: str) -> None:
    """Catch the same stale command in prose, Bash, and prompt-style shell blocks."""
    commands = _documented_cli_commands(markdown)
    assert commands == ("viper save --dry-run",)
    with pytest.raises(CliParseError):
        _check_documented_cli(commands[0])


@pytest.mark.parametrize(
    ("operation", "block"), (("search_knowledge", 0), ("search_knowledge", 1))
)
def test_documented_mcp_knowledge_queries_match_live_requests(
    operation: OperationName, block: int
) -> None:
    """Validate copied JSON filters against the server's typed request owners."""
    document = ROOT / "docs/how-to/catalog-knowledge-mcp.md"
    programs = re.findall(r"```json\n(.*?)\n```", document.read_text(), re.DOTALL)
    arguments = json.loads(programs[block])
    request = REQUEST_REGISTRY[operation].validate_python({"root": ROOT, **arguments})
    assert request["query"].limit == 20


def test_component_index_covers_tracked_sources() -> None:
    """Require one primary responsibility per tracked Python or Lean file."""
    index = ROOT / "docs/reference/component-index.md"
    tracked = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.py", "*.lean"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    expected = set(tracked.stdout.rstrip("\0").split("\0"))
    entries = re.findall(
        r"^\| \[[^]]+\]\(\.\./\.\./([^)]+\.(?:py|lean))\) \| \S.+ \|$",
        index.read_text(),
        re.MULTILINE,
    )
    assert set(entries) == expected
    assert len(entries) == len(expected), "A file has more than one primary role"


def test_public_markdown_links_resolve() -> None:
    """Require every repository-relative documentation link to resolve."""
    failures: list[str] = []
    for document in PUBLIC_MARKDOWN:
        text = document.read_text()
        for raw_target in local_links(text):
            target = raw_target.strip().strip("<>")
            if target.startswith(("https://", "http://", "mailto:")):
                continue

            path_text, anchor = decoded_local_link(target)
            linked_path = document if not path_text else document.parent / path_text
            linked_path = linked_path.resolve()
            if not linked_path.exists():
                failures.append(
                    f"{document.relative_to(ROOT)} -> {target}: missing file"
                )
                continue
            if anchor is not None and linked_path.suffix == ".md":
                anchors = github_anchors(linked_path.read_text())
                if anchor not in anchors:
                    failures.append(
                        f"{document.relative_to(ROOT)} -> {target}: missing anchor"
                    )

    assert failures == []


def test_api_operation_table_matches_python_and_cli_surfaces() -> None:
    """Keep every typed API operation beside its exact CLI command."""
    rows = re.findall(
        r"^\| `([a-z_]+)` \| `([^`]+)` \| `([^`]+)` \| `([a-z_ -]+)` \|$",
        API_REFERENCE.read_text(),
        flags=re.MULTILINE,
    )
    for operation, request, success, _ in rows:
        assert SCHEMA_REGISTRY[request] is REQUEST_REGISTRY[operation]
        assert SCHEMA_REGISTRY[success] is operation_success_model(operation)
    documented = {op: cli for op, _, _, cli in rows}

    paths = {target[0]: " ".join(path) for path, target in _COMMAND_PATHS.items()}
    paths.update({f"search-{name}": f"catalog {name}" for name in _CATALOG_COLLECTIONS})
    expected = {
        operation: paths.get(command, command)
        for command, operation in CLI_OPERATION_REGISTRY.items()
    }
    for operation in expected:
        if operation == "env_doctor":
            expected[operation] = "env check"
        elif operation in {"build_paper", "verify_paper"}:
            expected[operation] = f"paper {operation.removesuffix('_paper')}"
        elif operation == "knowledge_refresh":
            expected[operation] = "knowledge rebuild"
        elif operation == "publish_run_journal":
            expected[operation] = "knowledge journal"
        elif operation == "publish_knowledge":
            expected[operation] = "knowledge publish"
        elif operation == "search_knowledge":
            expected[operation] = "knowledge search"
    assert tuple(documented) == OPERATIONS
    assert documented == expected

    parser = build_parser()
    for command in documented.values():
        with pytest.raises(SystemExit) as exited:
            parser.parse_args([*command.split(), "--help"])
        assert exited.value.code == 0, command


def test_changelog_names_the_package_version_after_unreleased() -> None:
    """Keep active work above the current released package entry."""
    metadata = tomllib.loads((ROOT / "pyproject.toml").read_text())
    package_version = metadata["project"]["version"]
    headings = re.findall(r"^## ([^\n]+)", (ROOT / "CHANGELOG.md").read_text(), re.M)

    assert headings[0] == "Unreleased"
    assert headings[1].startswith(package_version)


@pytest.mark.parametrize(
    ("document", "program", "blocks"),
    (
        ("README.md", "examples/cpu_quickstart.py", None),
        ("docs/tutorials/getting-started.md", "examples/cpu_quickstart.py", None),
        ("docs/tutorials/inspect-results.md", "examples/inspect_results.py", (0,)),
        ("docs/tutorials/stages.md", "examples/stages.py", (0,)),
        ("docs/tutorials/knowledge-search.md", "examples/knowledge_search.py", (0,)),
        ("docs/how-to/variants-and-replicates.md", "examples/variants.py", (0,)),
    ),
)
def test_complete_documented_programs_match_executed_sources(
    document: str, program: str, blocks: tuple[int, ...] | None
) -> None:
    """Prevent a runnable document and its shipped source from drifting apart."""
    snippets = python_blocks((ROOT / document).read_text())
    selected = (
        snippets if blocks is None else tuple(snippets[index] for index in blocks)
    )
    documented = ast.parse("\n\n".join(selected))
    source = ast.parse((ROOT / program).read_text())
    assert ast.dump(documented) == ast.dump(source), document


@pytest.mark.documentation(("docs/explanation/architecture.md", "python", (0,)))
def test_documented_vector_lookup() -> None:
    """Keep the example's two vector IDs in the requested argument order."""
    document = ROOT / "docs/explanation/architecture.md"
    program = python_blocks(document.read_text())[0]
    namespace: dict[str, object] = {}
    exec(compile(program, str(document), "exec"), namespace)
    call = namespace["call"]
    assert isinstance(call, Invocation)
    assert call.field == "pair_15"
    assert call.request == (("left", 13), ("right", 15))


def test_documented_dot_constructor() -> None:
    """Match the quoted declaration fragment to the Lean source."""
    document = ROOT / "docs/reference/lean-python.md"
    excerpt = code_blocks(document.read_text(), "text")[0]
    source = ROOT / "lean/Portable/Expression.lean"
    assert " ".join(excerpt.split()) in " ".join(source.read_text().split())


@pytest.mark.documentation(("docs/how-to/test-selection.md", "python", (0,)))
def test_documented_test_selection_executes() -> None:
    """Check the printed graph selects its observer and reports an unknown owner."""
    document = ROOT / "docs/how-to/test-selection.md"
    program = python_blocks(document.read_text())[0]
    exec(compile(program, str(document), "exec"), {})


@pytest.mark.documentation(
    ("docs/how-to/catalog-knowledge-mcp.md", "bash", (2,)),
    ("docs/how-to/catalog-knowledge-mcp.md", "python", (3,)),
    ("docs/reference/cli.md", "bash", (4,)),
)
@pytest.mark.parametrize(
    "document_path,heading",
    (
        ("docs/how-to/catalog-knowledge-mcp.md", "Inspect artifact storage"),
        ("docs/reference/cli.md", "Artifact discovery and storage"),
    ),
)
def test_documented_artifact_inspection_executes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    document_path: str,
    heading: str,
) -> None:
    """Run the printed CLI and Python observations against a real tiny catalog."""
    artifact = catalog_artifact(tmp_path)
    monkeypatch.chdir(tmp_path)
    document = (ROOT / document_path).read_text()
    section = document.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]
    commands = re.findall(r"```bash\n(.*?)\n```", section, re.DOTALL)
    assert commands
    for block in commands:
        for command in block.splitlines():
            assert main(shlex.split(command)[1:]) == 0
            output = capsys.readouterr().out
            assert artifact.run_id in output
            assert artifact.artifact_name in output
            assert artifact.stage_id in output
            if "--json" in command:
                observed = json.loads(output)["result"]["items"][0]
                assert observed["preference"] == "inherit"
                assert observed["artifact"]["run_id"] == artifact.run_id
    programs = python_blocks(section)
    for program in programs:
        exec(compile(program, str(ROOT / document_path), "exec"), {})
    assert capsys.readouterr().out.strip() == ("inherit" if programs else "")


def test_every_executable_document_fence_has_an_execution_test() -> None:
    """Require an execution-test owner for every executable document fence."""
    expected: set[tuple[str, str, int]] = set()
    for document in PUBLIC_MARKDOWN:
        text = document.read_text()
        fence_lines = re.findall(r"^([ \t]*)(`{3,}|~{3,})([^\n]*)$", text, re.MULTILINE)
        assert all(
            indent == "" and fence == "```" for indent, fence, _ in fence_lines
        ), (
            f"{document}: use column-zero triple-backtick fences "
            "so every example is indexed"
        )
        fences = re.findall(
            r"^```([^\n]*)\n(.*?)^```[ \t]*$", text, re.MULTILINE | re.DOTALL
        )
        assert len(fence_lines) == 2 * len(fences), f"{document}: unmatched code fence"
        languages = {language.strip() for language, _ in fences}
        assert "" not in languages, f"{document}: name each fence language"
        for language in languages - {"text", "mermaid"}:
            expected.update(
                (document.relative_to(ROOT).as_posix(), language, index)
                for index, _ in enumerate(code_blocks(text, language))
            )
    covered: set[tuple[str, str, int]] = set()
    for test_file in sorted((ROOT / "tests").glob("test_*.py")):
        tree = ast.parse(test_file.read_text(), filename=str(test_file))
        functions = [
            node
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                methods = [
                    member
                    for member in node.body
                    if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
                ]
                if all(method.name != "__init__" for method in methods):
                    functions.extend(methods)
        for node in functions:
            for decorator in node.decorator_list:
                if (
                    isinstance(decorator, ast.Call)
                    and dotted_name(decorator.func) == "pytest.mark.documentation"
                ):
                    assert node.name.startswith("test_"), test_file
                    for argument in decorator.args:
                        document, language, indices = ast.literal_eval(argument)
                        assert isinstance(document, str), test_file
                        assert isinstance(language, str), test_file
                        assert isinstance(indices, tuple) and indices, test_file
                        assert all(isinstance(index, int) for index in indices)
                        covered.update((document, language, index) for index in indices)
    missing = sorted(expected - covered)
    stale = sorted(covered - expected)
    assert not missing and not stale, {
        "fences_missing_execution_tests": missing,
        "test_markers_for_missing_fences": stale,
    }


def test_gpu_checklist_preserves_contract_headings() -> None:
    """Keep the approved headings and their links together in contract order."""
    contract = (ROOT / "contracts/portable-gpu.md").read_text()
    checklist = (ROOT / "checklists/portable-gpu.md").read_text()
    headings = re.findall(r"^## (GPU-\d+ .+)$", contract, re.MULTILINE)
    links = re.findall(r"\[(GPU-\d+ [^\]]+)\]\(([^)]+)\)", checklist)
    assert headings
    assert links == [
        (title, "../contracts/portable-gpu.md#" + title.lower().replace(" ", "-"))
        for title in headings
    ]


@pytest.mark.documentation(
    ("docs/engineering/packed-diagnostics.md", "sh", (0, 1)),
    ("docs/engineering/packed-diagnostics.md", "python", (0,)),
    ("docs/engineering/radix.md", "bash", (0,)),
    ("docs/engineering/radix.md", "python", (0, 1)),
    ("docs/engineering/radix.md", "math", (0,)),
)
def test_portable_build_examples() -> None:
    """Run the documented native builds, arithmetic examples and proof checks."""
    packed = (ROOT / "docs/engineering/packed-diagnostics.md").read_text()
    radix = (ROOT / "docs/engineering/radix.md").read_text()
    build, checks = code_blocks(packed, "sh")
    # Check the printed pytest invocations without rerunning these suites inside
    # a contract test. The integration gate owns execution of each collected ID.
    targets: set[str] = set()
    for script in (build, *code_blocks(radix, "bash"), checks):
        commands = []
        for line in script.splitlines():
            if line.startswith("python -m pytest "):
                assert line.startswith("python -m pytest -q tests/")
                targets.update(shlex.split(line)[4:])
            else:
                commands.append(line)
        subprocess.run(["bash", "-ec", "\n".join(commands)], cwd=ROOT, check=True)
    assert targets == {
        "tests/test_packed_diagnostics.py",
        "tests/test_portable_radix.py",
    }
    subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--collect-only", *sorted(targets)],
        cwd=ROOT,
        check=True,
    )
    examples = python_blocks(radix)
    # Prepare a real authorized call and two opposite signed projections in a
    # fresh interpreter so the newly built native library is visible.
    setup = """
from tests.test_packed_diagnostics import bank
from tests.test_portable_gram import _bank
import numpy as np
request = _bank(np.array([[1, 2], [2, 3]], dtype="<f4"), [(0, 1), (1, 0)])
inclusion_mask = np.array([[True, False]], dtype=bool)
admitted_batch = bank([-4, 3], 1)
indices = np.array([[0], [1]], dtype=np.int64)
coefficients, divisor, field = [[1]], 1, 0
"""
    verify = """
assert signs.tolist() == [-1, 1]
assert counts.tolist() == [[2, 1, 0], [1, 1, 0]]
assert ordered is not None
assert tuple(value for _, value in results) == (8, 8)
"""
    source = "\n".join([setup, *python_blocks(packed), *examples, verify])
    subprocess.run([sys.executable, "-c", source], cwd=ROOT, check=True)
    (formula,) = code_blocks(radix, "math")
    assert formula.strip() == "(x_i+x_j)(y_i+y_j)-x_i y_i-x_j y_j."
    for a, b, c, d in itertools.product((-2, 0, 1), repeat=4):
        assert (a + b) * (c + d) - a * c - b * d == a * d + b * c


@pytest.mark.documentation(
    ("docs/explanation/portable-compiler-decisions.md", "python", (0,)),
)
def test_documented_restart_separation() -> None:
    """Check the published expression against the bilinear difference identity."""
    guide = ROOT / "docs/explanation/portable-compiler-decisions.md"
    (example,) = python_blocks(guide.read_text())
    namespace = {}
    exec(compile(example, str(guide), "exec"), namespace)
    torch = namespace["torch"]
    a, b, c, d = torch.tensor([[1.0, 2], [2, 1], [3, 1], [1, -1]])
    gap = namespace["restart_separation"]
    assert gap(a, b, c, d) == torch.dot(a - b, c - d) / 2
    assert gap(a, b, c, a) == -gap(b, a, c, a) != 0


@pytest.mark.documentation(
    ("docs/engineering/numpy-capture.md", "python", (0,)),
    ("docs/engineering/numpy-capture.md", "bash", (0,)),
)
def test_array_capture_example(tmp_path: Path) -> None:
    """Give source inspection a real file and execute the documented assertion."""
    guide = (ROOT / "docs/engineering/numpy-capture.md").read_text()
    example = tmp_path / "distance.py"
    example.write_text(python_blocks(guide)[0])
    build, evaluate = code_blocks(guide, "bash")[0].strip().splitlines()
    subprocess.run(["bash", "-ec", build], cwd=ROOT, check=True)
    assert shlex.split(evaluate) == ["python", example.name]
    subprocess.run([sys.executable, str(example)], cwd=ROOT, check=True)
