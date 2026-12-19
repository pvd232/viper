# Changelog

## Unreleased

- Simplify the CLI with positional collection names and exact retention operands, explicit progress and location commands, readable offset pagination, and relative experiment paths in catalog tables. Retired command spellings have no aliases; Python API operations and typed JSON cursors remain unchanged.

## 0.7.6b5 — December 18, 2026

- Select NumPy, JAX or PyTorch with `framework=` in `plan()` and `expand()`.
  Choose a preset with `reproducibility=` or pass custom settings to `runtime=`.
- Choose a shared CPU execution plan by estimated cost. The reference worker
  evaluates independently. Replay checks the candidates, prices and selection.
- Install both Lean verifiers and the exact CPU kernels in the Linux x86-64
  and macOS Apple silicon wheels.
- Recover stage measurements, their original references and their checks from
  newly published attempt snapshots in a fresh workspace.
- Use `artifact(run, name)` for reading and stage inputs. Use
  `context.metrics[fn].log(value)` for observations and `.evaluate(...)`
  to compute and record a metric. Python API calls return domain objects.
- The metric trace and authoring interfaces have changed. Read earlier
  measurement evidence with its writing version and rebuild derived indexes.
- Generate document and result specializations from Lean. Check the
  [full class reduction](docs/reference/ontology-reduction.csv) at build time.
- Add independent CPU certification of cosine results and shared exact
  calculations across named outputs.

## 0.7.6b4 — Development candidate

- Keep two workers alive for one stateless plan with
  `diagnostics.session(reuse_workers=True)`. New diagnostic references
  retain the first bitwise measurement identity and outcome digest for replay
  when workers persist. Use the writing version to read earlier records.

## 0.7.6b3 — Development candidate

- Share diagnostic initialization across a finite
  group, derive fields from the original measurement, and expose a common
  measurement address. Rebuild existing local catalogs with `catalog-refresh`.
  Use the original library release to replay earlier diagnostics.

## 0.7.6b2 — Development preview

- Follow downloads, stage transitions and publication on interactive stderr. Set
  `VIPER_PROGRESS=1` for redirected logs or `VIPER_PROGRESS=0` for quiet runs.
- Reuse a file's SHA-256 within a workflow while the opened file and path stay
  unchanged. GCS verification uses the standard generation-pinned stream.
- Allow up to eight aria2 connections and refresh an expired redirect once
  within the original deadline. Resuming a partial file requires a pinned SHA-256
  or matching source validators.
- **Migration from 0.7.6b1** — use `output(relative_path=...)` in place of
  `output(path=...)`. Single files default to byte count and SHA-256 checks.
  Bundles and resume state still require an explicit loader.

## 0.7.6b1 — Development preview

- Reuse verified cloud copies when all publication targets already have the snapshot.
- Remember verified GCS generations within a provider to avoid duplicate downloads.
- Record immutable file versions for GCS and Hugging Face publications.
- Commit the generated files under `.viper/pointers/versions/` with the run records.
  A fresh clone can use them to check current cloud versions without reading artifact
  payloads. VIPER still verifies the bytes when restoring a file.

## 0.7.5

- Select compute when inferring an environment in `plan()` and `expand()`.
- Recover original run and benchmark terminal references from cloud discovery in fresh checkouts.
- Apply native thread limits before PyTorch stage and independent metric worker startup.
- Record CUDA backend preferences and TF32 environment overrides in version 2 numerical evidence; retain version 1 evidence compatibility.
- See the [release notes](docs/releases/0.7.5.md).

## 0.7.4

- Explain every CLI argument, including defaults, effects, combinations, and conflicts.
- Connect artifact discovery, storage inspection, and policy changes with runnable help examples.
- Distinguish saved preferences, each artifact's resolved policy, and shared-byte protection.
- Explain synchronous restoration and verification alongside background publication and cleanup.
- Execute printed help examples through the existing documentation fixture.
- See the [release notes](docs/releases/0.7.4.md).

## 0.7.3 — 2026-12-12

- Show readable artifact search results with repeatable filters and complete run IDs.
- Inspect artifact batches in a compact table; expand canonical storage locations
  with `--paths` as absolute local paths and full remote URIs.
- Inspect saved retention preferences, workspace defaults, shared-file policy,
  local copies, and recorded backing through the CLI, typed API, and read-mode MCP.
- Select an artifact for inspection or retention through one catalog lookup by
  full run ID and artifact name; preserve path-based retention and producer checks.
- Keep artifact observation free of SQLite sidecar writes while preserving
  ordinary retention against WAL registries.
- Execute documentation examples through their unit, integration, and release
  tests; require a test owner for every executable fence.
- Use inferred source and environment settings in local examples and generated
  starters; keep experiment declarations at module scope and read selected
  estimators through the artifact accessor.
- Bind generated-project acceptance to the actual candidate wheel before
  publication, preserving the resolved dependency fixture.
- See the [release notes](docs/releases/0.7.3.md).

## 0.7.2 — 2026-12-11

- Infer workspace roots across public execution, inspection, restoration, publication, catalog, and journal operations.
- Add artifact retention through `viper retain` and restore missing payloads for `--keep`.
- Verify pinned workspace source before payload admission and reuse checked file observations across execution and loaders.
- Supply read-only file values and immutable member mappings to artifact loaders, with typed stage input accessors.
- Default `NumPyReproducibilitySpec` to the NumPy framework.
- Validate shared source history once per source gate while checking every pinned and live file.
- Consolidate API workspace verification and infer omitted roots through both MCP entry points.
- See the [release notes and loader migration](docs/releases/0.7.2.md).

## 0.7.2b4 — beta

- Authenticate shared source history once per source gate while checking every pinned and live file.
- Share document verification and workspace resolution across inspection and run comparison.
- Share workspace inference across both MCP entry points.
- Reuse the shared verified-file cache type across execution and offload.

## 0.7.2b3 — beta

- Infer workspace roots across execution, inspection, restoration, publication, catalog, and journal APIs.
- Add `viper retain` with `--keep`, `--offload`, and `--inherit` for a selected artifact.
- Restore missing artifact payloads when selecting `keep`, while preserving the workspace offload policy for other artifacts.

## 0.7.2b2 — beta

- Verify frozen workspace source dependencies before admitting artifact payloads.
- Reuse descriptor-checked file observations across the coordinator and stage workers.
- Replace path-based artifact loaders with read-only file values and immutable directory mappings, eliminating full temporary payload copies.
- Retain the typed input accessors and NumPy default introduced in 0.7.2b1.

## 0.7.2b1 — beta

- Add typed file and directory accessors to stage contexts.
- Default the NumPy reproducibility framework to NumPy.

## 0.7.1 — 2026-12-04

- Seal the current training corpus independently of the starter's fixed holdout.
- Reject uncertified mixed-framework numerical controls and unrestorable Python RNG states.
- Correct installation instructions and enforce version parity in distribution tests.
- See the [release notes](docs/releases/0.7.1.md).

## 0.7.0 — 2026-12-04

- Seal HTTP acquisitions using independently optional expected size and digest;
  enforce the established identity across retries.
- Admit benchmarks only with previously sealed external inputs, deterministic
  numerical controls, and declared file access; exclude all live acquisition.
- Require probe-scoped HTTP policies for opt-in aria2 retrievals.
- Replace output container classes with typed dictionaries. Serialized mappings
  remain unchanged.
- Support exact CPU NumPy checkpoint continuation without Torch or JAX.
- See the [release notes](docs/releases/0.7.0.md).

## 0.6.1 — 2026-12-04

- Independent JAX CPU and single-device CUDA execution, verified startup controls, and application-owned checkpoint continuation.
- Scientific HTTP retrieval defaults allow public HTTPS cross-origin redirects, six-hour transfer deadlines, and 60-second inactivity timeouts.
- See the [release notes](docs/releases/0.6.1.md).

## 0.6.0 — 2026-12-04

- Normalize conventional hosted SSH remotes to HTTPS source identities.
- Infer Git source and local CPU environment during plan authoring.
- Isolate optional runtime and cloud integrations from the base installation.
- Rename the validation data role to `tune` while preserving its restrictions.
- Infer frozen HTTP retrieval policies from single-origin requests.
- Pool HTTPX connections across downloads and offer pinned aria2 for trusted files.
- See the [release notes](docs/releases/0.6.0.md).

## 0.5.0 — 2026-11-30

- Discover the storage workspace from its marker or active workflow. Use
  `workflow()` and `ArtifactStore().write(files)` with
  the configured destination. Select overrides when opening a workflow.
- Read standalone publications by their exact logical key or saved reference
  document; preserve ambiguity checks and immutable verification.
- Standardize the public execution, authoring, storage, artifact and retention
  workspace argument on `root`. Pass the root to artifact path and reference
  helpers as an optional keyword.

- Execute a saved stage as a complete independent run through the shared
  execution coordinator. Bind former same-run dependencies to exact prior-run
  artifact pointers; never modify the parent run.
- Infer the workspace from saved execution paths. Use path-first Python
  execution, retry and batch calls, the `viper stage` command, and the
  corresponding typed stage operation.

- Resolve original immutable artifacts from verified cloud inventories and
  copies in a fresh workspace. Keep catalog synchronization separate from
  local queries. Require sealed membership before accepting file bytes.
- Use Git at the frozen commit as the authority for executable source.
- Generate a runnable starter with a held-out benchmark, declarative
  experiments, and direct saved-run artifact access. Use the canonical
  train, validation, test, and benchmark roles.
- See the [release and compatibility notes](docs/releases/0.5.0.md).

## 0.5.0b5 — beta

- Generate an executable numerical starter with prepared benchmark data,
  training, evaluation, diagnostics, journal notes, and independent confirmation.
- Discover the registered canonical benchmark result when opening a benchmarked
  estimator from its saved run.

- Give experiment, variant, and benchmark specifications one canonical
  directory-owned `spec.yaml` convention. Benchmark results belong to the
  candidate run; the catalog supplies cross-experiment discovery.
- Execute the benchmark selected by a saved run without supplying a separate
  benchmark specification path.

## 0.5.0b4 — beta

- Generate declarative stage, variant, and experiment objects in `run.py` and
  execute the plan only at the script entry point.
- Read the estimator directly from a saved-run path argument.

## 0.5.0b3 — beta

- Initialize the current directory by default and preserve existing project
  files while adding the starter scaffold.

## 0.5.0b2 — beta

- Infer the starter import package from the workspace directory; make the
  explicit package override optional.

## 0.5.0b1 — beta

- Generate a runnable starter workspace with a sample dataset, matching VIPER
  dependency, training driver, and saved-run artifact reader.
- Select saved artifacts through `viper.artifacts.artifact()`, including the
  frozen estimator of a saved run and a catalog artifact selection.
- Declare scientific data roles with `viper.roles.DataRole`: `train`,
  `validation`, `test`, and `benchmark`. Older role names are invalid.
- Import immutable artifact value types from `viper.artifact_values`.

## 0.4.0 — 2026-11-29

- Make frozen stage applications authoritative for configuration and dependencies.
  Bind completed results to their exact application and producing occurrences.
- Share callable identities, byte verification, producer traversal and recursive
  verification state. Keep computation identity distinct from execution lineage.
- Preserve original records and snapshot membership during exact-copy publication.
- Retire transitional reuse identities, invocation contexts, provider-neutral
  cloud references and shared materialization. See the
  [release and compatibility notes](docs/releases/0.4.0.md).

## 0.3.0 — 2026-11-25

- Publish completed original outputs through a durable background worker. Retry
  publication without rerunning computation and preserve original references.
- Resolve local originals, shared store payloads and verified cloud restoration
  through one storage API. Keep complete inventory after payload eviction.
- Add optional automatic offload, per-artifact keep/offload preferences and
  workflow-wide reader protection. Cleanup follows verified publication and
  successful workflow completion. See the [workflow and compatibility notes](docs/releases/0.3.0.md).

## 0.2.0 — 2026-10-21

- Publish complete run graphs with restart recovery and bounded staging and
  verification caches. Reuse prepared identities and completed checks, and
  stream metric dependency hashes.
- Rename the snapshot-reference union to `StageResultSnapshotRef` and remove
  `store_id` from local references. Existing local records require migration;
  the retired import aliases and legacy parser are absent.
- Refresh autocast weight copies across optimizer updates and select the
  declared metric backend. Add CPU and CUDA regressions for weight updates
  and repeated backward passes.
- Use Pyrefly as the sole Python type checker. See the
  [release notes](docs/releases/0.2.0.md) for compatibility and validation.

## 0.1.2 — 2026-10-10

- Raise the default journal encoder budget from 120 to 600 seconds for the
  complete download, model-loading, and CPU-encoding batch. Preserve explicit
  timeout overrides, the pinned encoder, exact source text, and vector bytes.
- Verify semantic retrieval through live MCP using three paraphrased questions,
  exact retained vectors, review filters, and encoder/runtime separation.
- Document complete semantic-search usage and MCP client timeouts. Render
  package-index README file links against the signed version tag while keeping
  repository README links relative.

## 0.1.1 — 2026-10-10

- Declare Google Cloud Storage as a base dependency because the public API
  imports its provider. Preserve the `gcs` extra for existing installation commands.
- Ship the features below in the first stable PyPI release. The 0.1.0 candidate
  reached TestPyPI only; its default-install check exposed the missing dependency.

## 0.1.0 candidate — 2026-10-10

- Capture scientific `JOURNAL.md` files after successful runs by default, with
  an explicit opt-out. Preserve Markdown revisions, exact passage spans,
  scientific fields, and saved measurement references.
- Encode exact journal text with pinned Qwen3-Embedding-0.6B, retain model-file
  and runtime identities, and expose explicit historical/edit publication in
  Python, CLI, and MCP. Add a real learned-encoder exact-source MCP regression.
- Restore reused quickstart/policy artifacts instead of assuming copied outputs.
  Detach read-only or hard-linked output copies before independent attempts so
  benchmark confirmation can write without changing immutable stored artifacts.
- Save and reconstruct real checkpoint bytes in generated workspaces instead of
  returning fabricated RNG state from a placeholder file.

- Default workspace stages to verified reuse, automatically index successful
  runs, and keep `reuse="never"` as the explicit fresh-computation policy.
- Preserve run, measurement, benchmark, and reuse indexes during knowledge refresh.
- Add executable examples for default reuse, forced computation, measured vector
  search, and portable evidence export. Exercise download-root enforcement and
  declared Python file access in the existing complete pipelines.
- Check current documentation imports, callable arguments, and model field names
  against the live public API. Document automatic journal capture separately from
  manual knowledge publication and projection-only refresh.

- Add a production Google Cloud Storage client that preserves workspace-relative
  artifact paths, exposes only sealed content revisions, and verifies restored bytes.
- Add a publish-and-restore probe receipt for checking durable storage before an
  ephemeral worker starts.

## 0.1.0a5 — 2026-09-14

- Define one public `FileIdentity` base for exact byte count and SHA-256
  validation across resolved, snapshot, and stage-reuse file references.
- Reuse VIPER's declaration graph to select tests for Python repositories that
  use pytest or unittest, with a declared fallback when graph coverage ends.

## 0.1.0a4 — 2026-09-13

- Let one local workspace consume a stored run produced by another local
  workspace on the same machine.
- Bind every local file and stage-snapshot reference to the producer
  workspace's absolute path and durable store identity.
- Reject local references whose producer store is absent, has a different
  identity, or no longer contains the recorded bytes.
- Materialize newly authored prior-run inputs inside the consuming run attempt.
- Reuse verified remote files and external Git checkouts across executions;
  recheck content, repository, and commit identities before each use.
- Restore several selected artifacts in one call using their declared output
  paths, and expose public resolution of a local terminal run reference.
- Enforce opt-in stage file-access declarations and retain observed access in
  the invocation receipt.

## 0.1.0a3 — 2026-09-11

- Rename the stage function's `Context` class to `StageContext`. Its fields and
  behavior are unchanged; import it from `viper.stages`.
- Accept upstream artifacts directly in stage input tuples; use
  `input(name, source=artifact)` to rename one for the receiving function.
- Accept named factors and factor-level selections as tuples. Reject duplicate
  factor names, repeated selections, and levels absent from their factor.
- Name local inputs with `input("dataset", path=..., data_role=...)` and pass
  them to `stage(inputs=(dataset,))`. Duplicate or conflicting names are rejected.
- Rename `MetricDependency.required_data_role` to `data_role` in Python and
  serialized metric declarations. Selected files must still match that role.
- Add agent discovery documentation and a stdio MCP acceptance test for both access modes.
- Bind MCP paths to the startup workspace, expose operation-specific knowledge
  query schemas, and return structured request failures with matching output schemas.
- Replace unresolved resource templates and generic prompts with supported
  references, an agent guide, and task-specific review instructions.
- Filter catalog measurements by run ID.
- Check committed plan records against their plan commit during preflight;
  source code remains bound to its separately recorded source commit.

- Generate batch run IDs in `expand()` when callers omit `run_ids`.
- Accept tuples of named stages and variants, derive replicate names from seeds,
  and reject duplicate or conflicting declaration names.
- Use the sole variant and replicate when plan selections are omitted; require
  explicit selections when several choices exist. Use decorated config defaults
  when stage config is omitted.
- Fix Python verification of mixed Git/local references and catalog indexing of
  multiple measurements from one JSONL file.
- Add complete Python inspection, stage-pipeline, HTTP-training, and recovery
  examples, with execution and documentation/source agreement checks.

- Explain stage and metric contexts before use, and provide complete batch and
  benchmark examples with their data and function definitions.
- Accept Python drafts in `execution.run_many()` and retain stored plan
  references for retries and benchmark confirmation.
- Preserve custom config fields when saving stages, variants, metrics, and
  HTTP implementations. Serialize concurrent stage imports during batch checks.
- Replace incomplete documentation examples with working implementations and
  execute the README and tutorial code blocks in acceptance tests.
- Name example metrics for their quantities: `mean_squared_error` and
  `mean_absolute_error`. Separate metric identity from its use as a training loss.
- Make the introductory metric compute mean squared error from predictions and
  targets, and show how training reads the measurement returned by `record()`.
- Give Python run and benchmark results direct `status` and `path` access, with
  the stored `record` and immutable `reference` available for inspection.
- Add guides for stage composition, execution outcomes, checkpoint resumption,
  stored inputs, and verified stage reuse.
- Correct the public API, CLI, batch, compatibility, and recovery guides; add
  configuration and metric examples and clarify verification limits.
- Fix benchmark compilation to select the evaluation stage's `test` input.
- Stop scheduling new batch runs after a failure when `stop_on_failure=True`,
  including while other runs are still active.

- Remove the experimental System Impact, graph-localization, CodeQL,
  scheduling, contract-plan, fixture, and research-work surfaces from the
  public package and source distribution.
- Retain the execution, verification, storage, restoration, catalog,
  knowledge, and MCP behavior added after `0.1.0a2`.
- Keep scientific knowledge publication and exact filtered similarity search
  in the base installation, implemented by exhaustive cosine distance.
- Reject candidate wheel and source-distribution archives that contain any
  removed experimental path.
- Repair generated-project benchmark lookup so execution and verification read
  the benchmark specification from the immutable run plan.
- Align stage, artifact, parameter, resume-state, and prediction terminology
  across the retained public workflow.

- Rename metric modes to `stateful` and `stateless`. Stateful metrics accumulate
  observations through `update()` and `compute()`; stateless metrics compute
  directly from their current arguments or declared files.

## 0.1.0a2 — 2026-08-27

- Export run and benchmark results and errors from `viper.execution`.
- Normalize internal parameter, execution, verification, and application import
  paths.
- Split the public protocol into domain-owned modules and remove the retired
  `viper.protocol`, `viper.runner`, and `viper.verifier` import paths.
- Expose complete-plan operations as `viper.execution.run()`,
  `viper.execution.retry()`, and `viper.execution.benchmark()`.
- Keep the package root focused on stage decorators, runtime contexts, project
  parameter categories, and Python-entrypoint execution.
- Add `viper init` with one complete synthetic project and an installed-wheel
  acceptance test.
- Add typed stage invocation, controlled HTTP retrieval, metric recomputation,
  durable attempt files, benchmark execution, and local CPU or CUDA runtime
  evidence.
- Validate the public package on Python 3.11 through 3.14 and Pydantic 2.12.
- Publish a focused public repository with task-based documentation and one
  executable example.

## 0.1.0a1 — 2026-08-25

- Define the v3 run-plan, stage, artifact, attempt, evaluation, benchmark, and
  resolved-record contracts.
- Verify immutable file identity and cross-record provenance relationships.
- Capture and restore main-process, optimizer, and stateful DataLoader
  resume state.
- Add role-specific metric examples and repository-relative metric and loader
  bindings.
- Add extensible versioned parameter mappings for project-defined stages and
  metrics.
- Publish the `viper-provenance` distribution with the `viper` package and
  command.
- Reserve `parameters`, `resume_state`, and `predictions` while leaving user
  source layout and prediction representation project-defined.
- Separate the installed runtime package from repository documentation,
  historical designs, and examples.
- Consolidate record encoding and YAML parsing in `serialization.py`.
- Expose run, retry, and benchmark operations through `viper.execution`.
