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

Use the [architecture specification](docs/explanation/architecture.md)
to locate the boundary affected by a change. Add or move the corresponding
row in the [component index](docs/reference/component-index.md) when a
tracked Python or Lean file changes its path or responsibility. Update
the relevant diagram when changing a data flow or a proof assumption.

### Lean and entity resolution tests

Install GNU Make for the repository targets. On Ubuntu use
`apt-get install make` as an administrator after refreshing the package index.

Install [Elan](https://lean-lang.org/install/) for the compiled checker tests.
The [toolchain file](lean/lean-toolchain) selects the Lean release.
The [entity resolution suite](tests/test_entity_resolution.py) builds the
executable once before the first lookup. Run it with
`python -m pytest -q tests/test_entity_resolution.py`. Run `make check-lean`
from the repository root to build the checkers, replay library proofs, audit
axioms and check generated files. After a reviewed schema change, run
`python tools/generate_lean_models.py --write` and inspect the diff.
Follow the [Lean and Python interoperability reference](docs/reference/lean-python.md)
when adding an operation or changing a shared type.

In the [Lean project](lean/), run `lake -q lean VerifyAxioms.lean` to build the imports and
[audit the listed theorems](lean/VerifyAxioms.lean). The audit accepts only
`propext`, `Classical.choice` and `Quot.sound` as transitive axiom dependencies.
It exits silently on success. Add new certification theorems to `claims`.

Outputs can opt into a single-file interpretation with
[`EntitySpec`](src/viper/outputs.py). The worker checks the requested keys,
row positions, shared labels and exact binary32 words against the original
file through a fresh checker process. Index reuse applies to the same
immutable materialization within a worker. Each request still verifies its
own observations. The worker accepts an independently supplied checker
identity. The test fixture trusts its local build.

## Make a change

Keep each public type or operation in the module that owns its domain. Prefer
one clear functional word for an operation; add another only to distinguish
a role that its owner, arguments, or return value do not already express.
For example, use `references.mismatch()` instead of repeating "byte identity"
in the name. Add a docstring to every module, class, function, method, and test.
Use inline comments to explain a non-obvious invariant, state transition,
join, or safety boundary.

Retain guarantees that prevent a meaningful failure or support a useful
capability. Remove redundant checks and parallel implementations when a
single check establishes the same useful result. Record deliberately retired
guarantees and test the remaining behavior; historical implementation details
are not permanent requirements.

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
