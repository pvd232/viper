# Contributing to VIPER

VIPER changes must preserve agreement among the public API, formal protocol,
execution evidence, verifier, and tests.

## Set up the repository

Install the locked development environment with uv, then activate it:

```bash
uv sync --locked --extra test --extra release --extra mcp
source .venv/bin/activate
```

On Windows, activate the environment with `.venv\Scripts\activate`.

The sync command installs the current checkout in editable mode and the
`test`, `release`, and `mcp` extras from the committed `uv.lock`. Source changes
are available immediately. The quickstart uses this lockfile when `plan()`
infers the local environment. Install [uv](https://docs.astral.sh/uv/getting-started/installation/)
first if the command is unavailable.

Confirm that Python resolves from `.venv` before running project commands:

```bash
python -c 'import sys; print(sys.executable)'
```

### Keeping the architecture current

The [architecture guide](docs/explanation/architecture.md) follows one
cosine score from a saved file to a chart. If you change how information
passes between Python and Lean, update the example and diagram that show
the change. The [component index](docs/reference/component-index.md)
lists each tracked Python and Lean file once. Add or revise its row when
a file moves or takes on a different job.

### Lean and entity resolution tests

**Entity resolution** means finding the saved data that a caller asked
for. In the [cosine test](tests/test_portable_cosine.py), program 9 sits
at row 5. The metric needs the gene names and weights from that row.
The [lookup tests](tests/test_entity_resolution.py) check what happens
if the loader supplies the wrong row or changes one of its values.

Install GNU Make for the repository targets. On Ubuntu use
`apt-get install make` as an administrator after refreshing the package index.

Install [Elan](https://lean-lang.org/install/) for the compiled checker tests.
The [toolchain file](lean/lean-toolchain) selects the Lean release.
Run `make stage-reuse` from the repository root after setup or after changing
`StageProvenance.lean`. This builds the native decision used by stages that
share certified results. Installed wheels already contain the library.
Run these checks from the repository root with the environment active.

| When | Command | What it does |
| --- | --- | --- |
| After changing how VIPER reads a row | `python -m pytest -q tests/test_entity_resolution.py` | Builds the Lean checker before the first lookup and exercises it from Python. |
| After changing a definition or proof | `make check-lean` | Builds the checkers, replays the proofs, audits their assumptions and compares generated files with the checked-in copies. |
| After reviewing a change to the schema | `python tools/generate_lean_models.py --write` | Rewrites the generated files. Inspect the diff and rerun `make check-lean`. |

[The verification script](tools/verify_lean.py) uses the same source-derived
module list for the Lake build and [kernel replay](lean/VerifyModules.lean).
The runner checks each compiled path under the local Lake build and calls
Lean's `replayFromImports` once per target. It allows up to four concurrent
module replays. For focused checks, pass all requested
modules in one command, for example
`make check-lean MODULES="Portable.Certification.Specification Portable.RationalDecoder"`.
The same executor verifies project modules used by proof-bound metrics.
The check fails if the completed module names differ from the build list,
including multiplicity. Standalone entry points have separate build or
execution steps.

Add new theorems that justify a check to `claims` in the
[axiom audit](lean/VerifyAxioms.lean). To run just the audit after a build,
use `lake -q lean VerifyAxioms.lean` from the [Lean directory](lean/).
Success is silent. The audit follows each proof's dependencies and permits
only `propext`, `Classical.choice` and `Quot.sound` as axioms.

For a saved table, [`EntitySpec`](src/viper/outputs.py) tells the worker
where to find the program IDs, gene names and weights. Each worker asks
its own Lean process to check that the selected rows match the original
file, down to the bits of every weight. A worker can reuse its lookup
table while the inputs remain unchanged. Each new call still needs its
own record. Supply the expected checker identity independently. The tests
use their local build.

See [the Python and Lean reference](docs/reference/lean-python.md) for
the changes required when adding an operation or changing a shared type.

## Make a change

Put each public type or operation in the module that defines it. Use a short
name for an operation when the module and arguments already explain what
it acts on. For example, `references.mismatch()` compares file identities.
Give each module, class, function, method and test a docstring. Use comments
to explain why a check matters, which fields link two records or when a
value must remain unchanged.

Keep checks that prevent a specific failure or preserve a useful feature.
If two implementations establish the same guarantee, consolidate them.
Record any guarantee you retire and test the behavior you keep.

VIPER is an independent library. Evaluate interfaces by their distinct library
capability and maintenance cost. Treat downstream usage as migration evidence;
consolidate redundant interfaces and document their replacement paths.

Protocol changes require synchronized updates to the formal protocol,
implementation, verifier rule, and acceptance test.

### Review a framework tradeoff

Before accepting a change to VIPER's public authoring or execution behavior,
record one fixed workflow and compare the current and proposed paths. The review
must state:

- the guarantee gained and the evidence that verifies it;
- each new user action, restriction, and failure message;
- the runtime operations added to the fixed workflow;
- a focused benchmark when the change can affect model runtime;
- unsupported execution paths and the behavior selected for them; and
- whether the behavior is required, enabled by default, or opt-in.

When a change relies on a runtime observation hook, distinguish cooperative
evidence from a security boundary. State which operations the hook sees, which
runtime-owned operations it excludes, and how callers test native-library
behavior.

Keep the implementation in one reviewable commit with its observing tests and
documentation. Record broader release tests separately when the changed path
ends before the release boundary.

## Validate the change

Run the smallest test that covers the edited behavior locally. Broad gates
default to the 16 GB Columbia-VM, using available CPU cores with concurrency
bounded by available RAM. Use one frozen revision, isolated temporary directories
and workspaces, and aggregate all selected tests and shard exit statuses. Keep
host-specific macOS checks on the Mac.

The fast gate is required before committing:

```bash
make check
```

Changes to process execution, attempt handling, metrics, resume behavior, or the
CLI also require:

```bash
make check-integration
```

Release changes require the full host-independent gate:

```bash
make check-release
```

The [testing guide](docs/development/testing.md) describes parallel scheduling
with the existing shard tooling and defines each test tier, domain marker, CI
job, and live CUDA gate.

## Submit the change

Open a pull request from a focused branch. Describe the contract or behavior
that changed and include the exact validation results. A release commit must
pass the built-distribution, clean-installation, generated-project, and live
hardware gates described in the [testing guide](https://github.com/pvd232/viper/blob/main/docs/development/testing.md).
