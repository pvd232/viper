# Testing VIPER

VIPER assigns every test module one cost tier and one implementation domain.
The tier selects when the test runs. The domain selects the test set affected by
one implementation area.

The [worker autocast incident](autocast-cache-incident.md) records the precision
regression, its reproducer and its CPU and CUDA checks.

## Activate the environment

Create the project environment once and install the development dependencies:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --editable ".[test,release]"
```

The final command installs the current checkout plus its optional testing and
release tools.

For later sessions, reactivate the existing environment and confirm its Python
interpreter:

```bash
source .venv/bin/activate
python -c 'import sys; print(sys.executable)'
```

The reported path must resolve beneath the repository's `.venv` directory.

## Run the validation gates

Run focused tests while editing. These targets define the required checks and
test selections; run broad gates with the Columbia sharding policy below.

The fast gate is:

```bash
make check
```

It runs Ruff, the Ruff formatter check, Pyrefly, and every unit or contract
test.

Run the integration gate after changing a process boundary or durable attempt:

```bash
make check-integration
```

Run the complete host-independent suite before building a release candidate:

```bash
make check-release
```

Run the live CUDA tests on the designated GPU host:

```bash
make check-live
```

## Parallel gates on Columbia

Run broad host-independent gates on the 16 GB Columbia-VM by default. Inspect
available CPU cores and RAM before choosing worker concurrency; use as many cores
as the current memory budget supports, allowing for test-launched child
processes. Keep host-specific macOS checks on the Mac and live CUDA checks on the
designated GPU host.

Use one frozen source revision and dependency environment for the entire gate.
Run Ruff, formatting and Pyrefly once, then distribute each gate's complete pytest
selection with the existing `--viper-shard` and `--viper-shard-manifest` options.
Save shard reports in a dedicated manifest-only tree, such as
`/tmp/viper-gate/manifests/shard-1/manifest.json`. Give concurrent shards separate
`--basetemp` directories and temporary workspaces under `/tmp/viper-gate/work`.
Keep logs and JUnit reports outside the manifest tree as well.

Queue enough shards to keep worker slots busy and start the next shard whenever
a slot finishes. Use recorded durations to choose shard count and scheduling
order when available. Reduce concurrency if memory pressure outweighs the
parallel speedup; reuse the existing executor and shard tooling.

Audit only the report tree with `python tests/sharding.py
/tmp/viper-gate/manifests --count <shard-count>`. The auditor recursively discovers
`manifest.json`, so passing the whole results or workspace root also collects
unrelated fixture manifests. A gate passes only when all shards report the same
selected collection, their assignments cover every selected test exactly once,
and every shard exits successfully. Retain aggregate coverage, exit statuses and slow-test
durations with the result. Parallel execution must cover the same marker-filtered
selection and checks as the make target.

## Documentation coverage

The [documentation review](documentation-review.md) maps public workflows to
executable examples and their tests. Printed programs are compared with their
source files; execution checks run them in temporary Git workspaces.

## Cost tiers

| Tier | Boundary |
| --- | --- |
| `unit` | One implementation boundary inside the current process |
| `contract` | One public or cross-document contract with bounded collaborators |
| `integration` | A child process, complete run, CLI, metric worker, resume path, or durable attempt |
| `release` | A generated project or installed distribution completing its published path |
| `live_cuda` | A real CUDA device and its persisted execution evidence |

`tests/conftest.py` assigns one cost tier and one domain to every test module.
Collection fails when either assignment is missing.

## Domain selection

Domain markers identify the implementation owner. Run one domain while editing
that subsystem:

```bash
python -m pytest tests -q -m domain_parameters
python -m pytest tests -q -m domain_verification
```

Direct file selection remains available:

```bash
python -m pytest tests/test_run_execution.py -q
```

## Declaration-impact selection

`viper.test_impact.select_tests()` owns repository-neutral test selection. It
combines dependency relationships, explicit observer links, and declarations
recognized as tests. It returns the selected test references and every
declaration that still needs fallback coverage. Repository-specific adapters
interpret paths, frameworks, marker expressions, and commands.

`tools/select_impacted_tests.py` adapts that engine to VIPER. It validates the
version-3 `SourceGraph` emitted by VIPER's CodeQL analyzer and AST-location
lowerer, converts graph test declarations into pytest node IDs, and reads test
tiers and fallback domains from VIPER's test configuration.

`tools/select_unittest_tests.py` adapts the same graph and selection engine to
repositories that use importable unittest names. The caller supplies the
analyzed top-level directories and one fallback module. The adapter returns
exact test names when the graph reaches tests and returns the fallback module
when any changed declaration remains unresolved.

The adapter starts from the changed `path:symbol` declarations and their direct
dependents. The selection engine follows further dependents until each path
reaches a pytest test. `tests/declaration_observers.toml` adds test relationships
that require explicit observer links. Selection includes both these links and
graph-reachable tests.

When neither source identifies a test for an affected declaration, the adapter
widens selection to its owning domain. An unmapped path widens selection to
every unit and contract test. Integration, release, and live-CUDA observers
remain visible as deferred tests and run at their declared closure gate.

The analyzer boundary is inherited from source revision
`4840ee9875b5382d547595b2bee62b8f16365611`: CodeQL locates dependency
operations, and the lowerer joins each CodeQL binding location to an exact
Python AST declaration and byte span. The selector preserves those AST binding
locations in its JSON result; the analyzer supplies the source relationships.
It recomputes the inherited Python-source manifest digest and rejects a cached
graph whose source identity differs from the current checkout.

Build the graph with the pinned analyzer, then select tests from declaration
IDs:

```bash
python tools/build_test_impact_graph.py \
  --codeql /path/to/codeql \
  --cache /path/outside/the/repository/cache \
  --output /path/outside/the/repository/source-graph.json \
  --analyzed-root src \
  --analyzed-root tests \
  --analyzed-root tools
python tools/select_impacted_tests.py \
  --graph /path/outside/the/repository/source-graph.json \
  --source-root . \
  --observers tests/declaration_observers.toml \
  --declaration src/viper/storage.py:ArtifactStore
```

To analyze another repository, keep the command in the VIPER checkout and pass
that repository plus its source roots. The builder uses VIPER's pinned analyzer
and query pack while CodeQL reads the supplied repository:

```bash
python tools/build_test_impact_graph.py \
  --repository /path/to/repository \
  --codeql /path/to/codeql \
  --cache /path/outside/both/repositories/cache \
  --output /path/outside/both/repositories/source-graph.json \
  --analyzed-root package \
  --analyzed-root tests
python -m tools.select_unittest_tests \
  --graph /path/outside/both/repositories/source-graph.json \
  --source-root /path/to/repository \
  --analyzed-root package \
  --analyzed-root tests \
  --fallback tests \
  --declaration package/module.py:changed_function
```

The compatibility patch defaults analysis to `src`, `tests`, and `tools`; an
external-repository command replaces those roots explicitly. It omits typing
overload stubs, applies the existing module/class scope rule to assignments,
and accepts a CodeQL name-column anchor only when the AST lowerer finds one
declaration of the same kind on that line. Ambiguous bindings still fail. The
builder removes its detached analyzer worktree after success or failure.

The marker declarations in `pyproject.toml` are authoritative.

## Continuous integration

GitHub Actions starts the fast gate, eight integration shards, release-candidate
acceptance, compatibility builds and minimum-Pydantic checks concurrently.
Each integration job selects its share of the same marker-filtered collection.
The coverage job requires all eight successful jobs, identical collected test
IDs and the exact disjoint assignment. JUnit reports and slow-test durations
are retained for measuring and improving shard balance. Columbia uses the same
shard options for broad interactive gates; choose its shard count and concurrency
from the available resources. For example, one of eight integration shards is:

```bash
python -m pytest tests -q -m "integration and not live_cuda" \
  --viper-shard=1/8 \
  --viper-shard-manifest=/tmp/viper-gate/manifests/shard-1/manifest.json \
  --basetemp=/tmp/viper-gate/work/shard-1 \
  --junitxml=/tmp/viper-gate/results/shard-1.xml --durations=25
```

Use all eight indices for the complete distributed integration gate. The coverage
job combines the eight successful shard manifests.

Every external action is pinned to a full commit SHA. The adjacent comment
records the corresponding release line. GitHub identifies a full commit SHA as
the immutable action reference in its [secure-use
guidance](https://docs.github.com/en/actions/reference/security/secure-use#using-third-party-actions).

| Job | Required evidence |
| --- | --- |
| Integration and coverage | Every integration test under Python 3.14, across eight disjoint shards |
| Release candidate | Generated-project execution, distribution build, and installed-wheel smoke test under Python 3.14 |
| Compatibility | Unit and contract tests plus build and wheel checks under Python 3.12 and 3.13 |
| Minimum Pydantic | Workspace-defined config subclasses under Pydantic 2.12.0 |
| Dependency minimums (`legacy-dependencies`) | Storage, checkpoint, protocol and journal tests on Python 3.12 with NumPy 1.26.4, Torch 2.6.0, Pydantic 2.12.0, JAX 0.4.36, Hub 2.0.0, Transformers 5.18.0 and GCS 2.19.0 |

The development group pins NumPy 1.26.4 on Python 3.12 and NumPy 2.4.6 on
Python 3.13 and 3.14. Both local uv environments and CI use this group.
The published library accepts compatible NumPy releases from 1.26.4 up to 3.

The release commit must pass every job. A live hardware report then identifies
the exact wheel installed on the designated CUDA host and records the resulting
stage evidence.

Include `CI-Run: <run-id>` in the signed release tag message. The publishing
workflow downloads that successful CI run's distributions. Use those same files
for GPU acceptance and retain their hashes in the release report.

## Protocol validation

Run the protocol and validation-architecture tests after changing a serialized
schema or verifier relationship:

```bash
python -m pytest \
  tests/test_documentation.py \
  tests/test_workflow_documentation.py \
  tests/test_protocol.py \
  tests/test_validation_architecture.py \
  -q
```

`test_documentation.py` checks local links, Python snippet syntax, API and CLI
operation names, release metadata, documentation navigation, and execution-test
ownership for every executable fence. The `documentation` marker selects the
tests that run the displayed examples. The protocol reference links to the
installed schemas.

## macOS child-process launching

Production code imports the private `viper._subprocess` facade. On macOS, the
facade starts a Python bridge through `posix_spawn`; the bridge applies the
requested process settings and replaces itself with the target executable.

`tests/test_process_startup.py` disables `_fork_exec` while running a real
command, verifies its output, and checks the previously crashing preflight Git
read. It replaces `platform.processor()` with a rejecting stub while observing
the local runtime, because that standard-library helper starts an unguarded
subprocess on macOS. It also scans `src/viper` and `tests` and rejects direct
standard-library subprocess imports outside the facade and that regression
module. Keep `OBJC_DISABLE_INITIALIZE_FORK_SAFETY` unset when running it after changing a
repository-owned process boundary.
