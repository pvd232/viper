"""Verify public documentation against the executable package."""

from __future__ import annotations

import ast
import json
import re
import shlex
import tomllib
from pathlib import Path

import pytest

from tests._documentation import (
    ROOT,
    decoded_local_link,
    github_anchors,
    invocation_errors,
    local_links,
    python_blocks,
)
from tests.fixtures import catalog_artifact
from viper.api import OPERATIONS, REQUEST_REGISTRY, OperationName
from viper.cli import CLI_OPERATION_REGISTRY, build_parser, main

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
            ast.parse(block, filename=str(document), feature_version=(3, 11))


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


def test_current_documented_cli_invocations_match_the_parser() -> None:
    """Parse displayed commands without executing workspace mutations."""
    documents = (
        ROOT / "README.md",
        *sorted((ROOT / "docs/tutorials").glob("*.md")),
        *sorted((ROOT / "docs/how-to").glob("*.md")),
        *sorted((ROOT / "docs/reference").glob("*.md")),
    )
    parser = build_parser()
    for document in documents:
        blocks = re.findall(r"```bash\n(.*?)\n```", document.read_text(), re.DOTALL)
        for block in blocks:
            for line in block.replace("\\\n", " ").splitlines():
                if not line.startswith("viper "):
                    continue
                arguments = shlex.split(line)[1:]
                if "--help" in arguments:
                    with pytest.raises(SystemExit) as exited:
                        parser.parse_args(arguments)
                    assert exited.value.code == 0, (document, line)
                else:
                    parser.parse_args(arguments)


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
    request = REQUEST_REGISTRY[operation].model_validate({"root": ROOT, **arguments})
    assert request.model_dump(mode="json")["query"]["limit"] == 20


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
        r"^\| `([a-z_]+)` \| `[^`]+` \| `[^`]+` \| `([a-z_ -]+)` \|$",
        API_REFERENCE.read_text(),
        flags=re.MULTILINE,
    )
    documented = dict(rows)

    expected = {
        operation: command for command, operation in CLI_OPERATION_REGISTRY.items()
    }
    for operation in expected:
        if operation == "env_doctor":
            expected[operation] = "env doctor"
        elif operation == "knowledge_refresh":
            expected[operation] = "knowledge refresh"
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


def test_documented_test_selection_executes() -> None:
    """Check the printed graph selects its observer and reports an unknown owner."""
    document = ROOT / "docs/how-to/test-selection.md"
    program = python_blocks(document.read_text())[0]
    exec(compile(program, str(document), "exec"), {})


def test_documented_artifact_inspection_executes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Run the printed CLI and Python observations against a real tiny catalog."""
    artifact = catalog_artifact(tmp_path)
    monkeypatch.chdir(tmp_path)
    document = (ROOT / "docs/how-to/catalog-knowledge-mcp.md").read_text()
    section = document.split("## Inspect artifact storage\n", 1)[1].split("\n## ", 1)[0]
    commands = re.findall(r"```bash\n(.*?)\n```", section, re.DOTALL)
    for command in commands[0].splitlines():
        assert main(shlex.split(command)[1:]) == 0
        output = capsys.readouterr().out
        assert artifact.run_id in output
        assert artifact.artifact_name in output
        if "--json" in command:
            observed = json.loads(output)["result"]
            assert observed["preference"] == "inherit"
            assert observed["artifact"]["run_id"] == artifact.run_id
    for program in python_blocks(section):
        exec(
            compile(
                program, str(ROOT / "docs/how-to/catalog-knowledge-mcp.md"), "exec"
            ),
            {},
        )
    assert capsys.readouterr().out.strip() == "inherit"
