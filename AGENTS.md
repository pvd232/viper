# VIPER repository instructions

Use this file as the repository-wide entry point. Apply the global Codex
working agreements and load the user-scoped skills relevant to the active task.

For agents using VIPER to run or inspect experiments, start with the
[agent interface](docs/reference/agents.md). This file governs changes to VIPER itself.

## Repository orientation

- Record deferred proposals in [Future work](contracts/future-work.md). Reuse
  an existing entry when it covers the same decision. Link the implementation
  contract there when work begins.
- Read `README.md`, `pyproject.toml`, and the nearest relevant documentation and
  tests before changing implementation behavior.
- Treat package code, tests, examples, user documentation, and release evidence
  as distinct artifacts. Relocate an artifact only when its documented owner
  changes.
- Keep public entities in the domain modules listed in
  `docs/reference/api.md`.
- Keep `src/viper/__init__.py` limited to its docstring and the public
  `artifact` and `Artifact` exports. Import other objects from their defining
  modules.
- Keep serialized protocol fields and discriminators stable during Python
  module refactors.
- Mark the first private package or module boundary with a leading underscore.
  Give functions imported by another module normal names. Prefix functions
  confined to one module with one underscore.

## CLI design

Prefer the simplest sufficient complete command surface. Use short, ordinary
words and domain context, rather than hyphenated compound command names or
redundant options. Expose exactly one canonical grammar; migrate callers,
examples and tests instead of retaining compatibility aliases. Favor aligned,
readable terminal output, preserving complete identities and machine JSON.

## Runtime environment

- Read `README.md` and `pyproject.toml` before running repository Python,
  package, test, schema, or validation commands.
- Use the project-local `.venv` created by the setup procedure in
  `CONTRIBUTING.md`.
- Activate `.venv` before running repository commands and verify that the
  Python interpreter resolves beneath that directory.
- Reactivate `.venv` at the start of every new shell. Environment activation
  is session-scoped.
- Use Pyrefly as the sole Python type checker, as configured in `make check`
  and CI. Historical Pyright configuration and gate receipts do not define
  current validation commands.

## Evidence and documentation

- Use `source-grounding` for substantive technical, scientific, mathematical,
  empirical, historical, or implementation claims.
- Use `technical-white-paper` for concise technical concept papers,
  `latex-authoring` for mathematical Markdown, and `directory-readme` for a
  substantial directory README.
- Verify implementation claims against defining code, configuration, tests,
  callers, and outputs. Distinguish current implementation from proposals and
  exploratory evidence.
- Link repository files with paths relative to the document containing the
  link. Keep literal paths unlinked only in commands, code blocks, file trees,
  diagrams, and configuration examples.

## Changes and validation

- Keep edits within the requested scope and preserve unrelated working-tree
  changes.
- Reserve Git in PairBlock workflows for contract-protocol repository
  operations. A declared gate step must not invoke `git` directly.
- Change source files that own generated caches, package metadata, and compiled
  artifacts.
- Run targeted tests for changed behavior, followed by broader validation when
  the change crosses modules or protocol boundaries.
- Base every renderer, link, test, and empirical pass claim on an executed or
  inspected result. Report the exact command and result.

## Lean checks

- Run Lean module tests through the parallel executor in
  [VerifyModules.lean](lean/VerifyModules.lean). Use `make check-lean` for the
  full gate or `make check-lean MODULES="ModuleA ModuleB"` for a focused run.
  A focused run checks only the requested modules.
- Submit all independent modules together. Let the executor manage parallelism
  and wait for completion without a wall-clock deadline. Keep kernel checking,
  exact module coverage and proof search limits enabled.
