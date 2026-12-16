# VIPER component index

This appendix to the [architecture specification](../explanation/architecture.md)
assigns each tracked Python and Lean file one primary responsibility.
Follow a filename to its implementation. A test exercises the behavior in
its row. A proof concerns the definitions and hypotheses in its source.

| To follow | Start with |
| --- | --- |
| A diagnostic call | [Workers and records](#typed-diagnostics-and-portable-metrics), [admission](#inputs-and-function-entry) and [checker modes](#messages-and-runtime-decisions) |
| A mathematical expression | [Numerical semantics](#numerical-semantics-and-verification) and [generation](#build-generation-and-test-selection) |
| A saved experiment | [Authoring](#interfaces-and-declarations), [execution](#execution-and-workers) and [verification](#measurement-and-verification) |
| A concrete example | [Programs](#worked-examples) and [diagnostic tests](#tests-for-measurements-diagnostics-and-analysis) |

## Lean

Paths in these tables are relative to the [Lean project](../../lean/). The top-level Batch checks executions. Artifact/Batch checks bindings within a request.

### Inputs and function entry

| File | Responsibility |
| --- | --- |
| [Resolution.lean](../../lean/Resolution.lean) | Relate a partial lookup to soundness, completeness and uniqueness. Prove the index and projection obligations. |
| [Artifact.lean](../../lean/Artifact.lean) | Re-export the generic checker, batches, coverage and two example interpretations. |
| [Artifact/Core.lean](../../lean/Artifact/Core.lean) | Define a certificate checker, including positive evidence and justified absence. |
| [Artifact/Keyed.lean](../../lean/Artifact/Keyed.lean) | Use a proposed row position to verify a key, shared axis and payload. |
| [Artifact/Window.lean](../../lean/Artifact/Window.lean) | Verify a stream slice against a pointwise specification, including a present but empty slice. |
| [Artifact/Batch.lean](../../lean/Artifact/Batch.lean) | Bind an ordered list of roles and witnesses to one request and scope. |
| [Artifact/Coverage.lean](../../lean/Artifact/Coverage.lean) | Prove when a lookup built from checked observations covers the complete source domain. |
| [Profiles/ControlFit.lean](../../lean/Profiles/ControlFit.lean) | Admit a finite binary32 row for each distinct cluster key and preserve the gene order. |
| [Delivery.lean](../../lean/Delivery.lean) | Define which checked observations, joint conditions and argument projections permit a call. |
| [CertifiedEntry.lean](../../lean/CertifiedEntry.lean) | Prove that selecting prepared slots from a fixed certified bank preserves entry and rejection. |
| [Bridge.lean](../../lean/Bridge.lean) | List the correspondence assumptions needed to turn a wire decision into a typed entry decision. |
| [MetricSignature.lean](../../lean/MetricSignature.lean) | Decide whether an ordered argument assignment meets the declared signature and key rule. |

### Messages and runtime decisions

| File | Responsibility |
| --- | --- |
| [Main.lean](../../lean/Main.lean) | Start the production probe in single-request or session mode. |
| [Probe.lean](../../lean/Probe.lean) | Bound frame sizes, dispatch by mode and associate acceptance with a nonce. |
| [Wire.lean](../../lean/Wire.lean) | Parse the restricted text grammar and dispatch typed source, request and observation channels. |
| [WireProof.lean](../../lean/WireProof.lean) | Derive the typed obligations that follow from a successful text verdict. |
| [PackedFit.lean](../../lean/PackedFit.lean) | Decode packed evidence, check rows and establish the connection to the original table. |
| [FrameCodec.lean](../../lean/FrameCodec.lean) | Prove a left inverse for the packed body encoder and preservation of the checker decision. |
| [Diagnostic.lean](../../lean/Diagnostic.lean) | Relate prepared calls to the source, define comparison policies and bind paired receipts. |
| [Occurrence.lean](../../lean/Occurrence.lean) | Define the generated observation record and justify selecting a measured field by ordinal. |
| [Batch.lean](../../lean/Batch.lean) | Authorize groups of diagnostic executions and show which repeated checks may be reused. |
| [MetricAddress.lean](../../lean/MetricAddress.lean) | Preserve each original owner and ordinal through selection, reordering and projection. |
| [StageProvenance.lean](../../lean/StageProvenance.lean) | Check same-attempt dependency order and the invocation receipts required by a completed prefix. |

### Numerical semantics and verification

| File | Responsibility |
| --- | --- |
| [Portable/Binary32.lean](../../lean/Portable/Binary32.lean) | Convert a finite word to signed integer units and decode exact rational inputs. |
| [Portable/Rounding.lean](../../lean/Portable/Rounding.lean) | Define the common squared midpoint comparison and prove existence and uniqueness on a monotone grid. |
| [Portable/Cosine.lean](../../lean/Portable/Cosine.lean) | Bound cosine, verify signed results or zero norms and prove the loop equivalent to the reference dot product. |
| [Portable.lean](../../lean/Portable.lean) | Tie cosine certification to an admitted bank and ordered keys. Prove the split range checker agrees with the sequential check. |
| [Portable/Expression.lean](../../lean/Portable/Expression.lean) | Index the seven expression constructors by shape and define the two example metrics. |
| [Portable/Collection.lean](../../lean/Portable/Collection.lean) | Check ordered occurrence membership, defer the mean and prove its coordinate formula. |
| [Portable/Evaluation.lean](../../lean/Portable/Evaluation.lean) | Decode bindings, prepare only well-formed expressions and evaluate them over exact rationals. |
| [Portable/Correctness.lean](../../lean/Portable/Correctness.lean) | Define the independent mathematical interpretation and prove evaluator agreement by structural induction. |
| [Portable/Optimization.lean](../../lean/Portable/Optimization.lean) | Define ordered requests and certified plans. Prove the four-dot rewrite and both restart plans. |
| [Portable/Binary64.lean](../../lean/Portable/Binary64.lean) | Verify a candidate rational result against its nearest-even magnitude, sign and finite range. |
| [Portable/Encoder.lean](../../lean/Portable/Encoder.lean) | Find a binary64 code by bounded search and prove agreement with acceptance, including overflow. |
| [Portable/Output.lean](../../lean/Portable/Output.lean) | Check ordered named reports, prove uniqueness and compare two proposals. Supply the fixed restart example. |

### Development and evidence

| File | Responsibility |
| --- | --- |
| [GenerateSchema.lean](../../lean/GenerateSchema.lean) | Reflect observation fields and indexed expression constructors into one JSON description. |
| [VerifyAxioms.lean](../../lean/VerifyAxioms.lean) | Audit the transitive axiom dependencies of named certification theorems. |
| [VerifyPortableOutput.lean](../../lean/VerifyPortableOutput.lean) | Run the fixed example, verify its report, then output the input bits and results for host comparison. |

## Python package

Package paths are relative to [src/viper](../../src/viper/). A leading underscore marks a private implementation boundary.

### Interfaces and declarations

| File | Responsibility |
| --- | --- |
| [__init__.py](../../src/viper/__init__.py) | Mark the package root. Public definitions live in their domain modules. |
| [api.py](../../src/viper/api.py) | Map typed operation requests to handlers and public success or failure records. |
| [cli.py](../../src/viper/cli.py) | Expose VIPER API operations through the installed command. |
| [_cli_render.py](../../src/viper/_cli_render.py) | Format execution receipts and artifact observations without performing I/O. |
| [mcp.py](../../src/viper/mcp.py) | Expose VIPER's typed API through a local MCP server. |
| [_local_scope.py](../../src/viper/_local_scope.py) | Confine framework local-storage access during an MCP request. |
| [authoring.py](../../src/viper/authoring.py) | Compile Python declarations to frozen experiment and stage specifications. Metric expression plans live in Lean. |
| [experiments.py](../../src/viper/experiments.py) | Define experiments, variants, factors, and replicate selections. |
| [stages.py](../../src/viper/stages.py) | Define the workspace-facing stage callable and its live invocation context. |
| [inputs.py](../../src/viper/inputs.py) | Represent local, stored, downloaded and earlier-stage inputs and their producer references. |
| [outputs.py](../../src/viper/outputs.py) | Declare the outputs a stage promises to write. |
| [keys.py](../../src/viper/keys.py) | Define the standard input and output names used by built-in stages. |
| [roles.py](../../src/viper/roles.py) | Define the scientific data-use roles. |
| [config.py](../../src/viper/config.py) | Define built-in and workspace-owned stage config types. |
| [_config/__init__.py](../../src/viper/_config/__init__.py) | Group the private configuration checks used by the public configuration API. |
| [_config/validation.py](../../src/viper/_config/validation.py) | Verify workspace config classes and validate frozen config values. |
| [runs.py](../../src/viper/runs.py) | Describe run plans, resolved attempts and terminal results. |
| [benchmark.py](../../src/viper/benchmark.py) | Define benchmark specifications, criteria, comparisons, and results. |
| [inspection.py](../../src/viper/inspection.py) | Inspect and compare frozen VIPER plan records. |
| [preflight.py](../../src/viper/preflight.py) | Inspect a complete run plan on its selected execution host. |

### Protocol identity and source

| File | Responsibility |
| --- | --- |
| [_schema.py](../../src/viper/_schema.py) | Define shared protocol scalars, validators, and the frozen model base. |
| [ids.py](../../src/viper/ids.py) | Validated identifier types shared by VIPER provenance records. |
| [serialization.py](../../src/viper/serialization.py) | Serialize VIPER records and parse YAML and JSON with unique field names. |
| [references.py](../../src/viper/references.py) | Define immutable storage and exact-file references. |
| [evidence.py](../../src/viper/evidence.py) | Describe checked experiment records and which repositories may supply code. |
| [repository.py](../../src/viper/repository.py) | Discover and validate the root of a Git-backed VIPER workspace. |
| [_git_proof.py](../../src/viper/_git_proof.py) | Check whether file contents correspond to a path in a specific Git commit. |
| [_modules.py](../../src/viper/_modules.py) | Load workspace Python files without leaking their import state. |
| [_source.py](../../src/viper/_source.py) | Read the source and saved output files needed to execute a run. |
| [_source_closure.py](../../src/viper/_source_closure.py) | Freeze the workspace modules reached by one stage callable. |
| [_file_identity.py](../../src/viper/_file_identity.py) | Share stable file identities within one workflow or publication attempt. |
| [_graph.py](../../src/viper/_graph.py) | Read saved run dependencies through their original references. |
| [_terminal.py](../../src/viper/_terminal.py) | Recover original run and benchmark terminal references. |

### Execution and workers

| File | Responsibility |
| --- | --- |
| [execution/__init__.py](../../src/viper/execution/__init__.py) | Expose entry points for run execution, retries and benchmark confirmation. |
| [execution/_batch.py](../../src/viper/execution/_batch.py) | Execute batches of authored or Git-committed plans in input order. |
| [execution/_attempt.py](../../src/viper/execution/_attempt.py) | Check, execute and record one attempt at running an experiment. |
| [execution/_stage.py](../../src/viper/execution/_stage.py) | Invoke one frozen stage command and identify every produced artifact file. |
| [execution/_resolution.py](../../src/viper/execution/_resolution.py) | Construct resolved environments and stage documents after execution. |
| [execution/_publication.py](../../src/viper/execution/_publication.py) | Save run status and attempt records and publish them to configured storage. |
| [execution/_recovery.py](../../src/viper/execution/_recovery.py) | Record a failure and close the workspace of an abandoned run attempt. |
| [journal.py](../../src/viper/journal.py) | Persist ordered run-attempt transitions in an append-only journal. |
| [execution/_benchmark.py](../../src/viper/execution/_benchmark.py) | Execute and publish one independent benchmark confirmation. |
| [execution/errors.py](../../src/viper/execution/errors.py) | Define errors raised by run and benchmark execution. |
| [execution/results.py](../../src/viper/execution/results.py) | Define the public results returned by complete run execution. |
| [workspace.py](../../src/viper/workspace.py) | Create bounded local workspaces for VIPER run attempts. |
| [worker.py](../../src/viper/worker.py) | Execute workspace commands through one bounded worker interface. |
| [_subprocess.py](../../src/viper/_subprocess.py) | Launch macOS child processes through posix_spawn. |
| [_workers/__init__.py](../../src/viper/_workers/__init__.py) | Mark the package containing the isolated Python worker implementations. |
| [_workers/stages.py](../../src/viper/_workers/stages.py) | Construct one typed stage context and invoke its frozen callable once. |
| [_workers/file_access.py](../../src/viper/_workers/file_access.py) | Observe CPython file-open events during one governed stage invocation. |
| [_workers/objects.py](../../src/viper/_workers/objects.py) | Expose already verified local payloads as read-only scientific values. |
| [_progress.py](../../src/viper/_progress.py) | Present sparse, elapsed-time updates on stderr without polling storage. |

### Runtime and reproducibility

| File | Responsibility |
| --- | --- |
| [_framework.py](../../src/viper/_framework.py) | Select a numerical framework only when an operation requires it. |
| [runtime.py](../../src/viper/runtime.py) | Apply run-wide reproducibility controls and observe the active Python runtime. |
| [_torch_runtime.py](../../src/viper/_torch_runtime.py) | PyTorch-specific execution controls, evidence and checkpoint operations. |
| [_jax_runtime.py](../../src/viper/_jax_runtime.py) | JAX-specific startup controls and hardware observations. |
| [randomness.py](../../src/viper/randomness.py) | Capture and restore Python, NumPy, PyTorch, and optional JAX randomness. |
| [resume.py](../../src/viper/resume.py) | Capture and restore the state required to resume training exactly. |

### Artifacts, storage and transfer

| File | Responsibility |
| --- | --- |
| [artifact_loaders.py](../../src/viper/artifact_loaders.py) | Validate verified artifact representations through workspace-owned loaders. |
| [_workers/artifacts.py](../../src/viper/_workers/artifacts.py) | Run one workspace-owned artifact loader and write its validation result. |
| [artifact_values.py](../../src/viper/artifact_values.py) | Describe expected outputs, saved output files, and references to those files. |
| [artifacts.py](../../src/viper/artifacts.py) | Select and read artifacts from saved runs. |
| [_artifact_selection.py](../../src/viper/_artifact_selection.py) | Find a selected output and verify the run that produced it. |
| [storage.py](../../src/viper/storage.py) | Save and read files through the local Viper store or cloud storage. |
| [_storage_locks.py](../../src/viper/_storage_locks.py) | Prevent Viper from deleting files while workflows still need them. |
| [_storage_registry.py](../../src/viper/_storage_registry.py) | Save snapshot file lists and track their known local copies. |
| [_verified_cache.py](../../src/viper/_verified_cache.py) | Check file bytes and save checked files in the local cache. |
| [retention.py](../../src/viper/retention.py) | Keep artifact preferences and remove eligible managed local copies. |
| [restoration.py](../../src/viper/restoration.py) | Select and report files restored from a verified run. |
| [execution/_restore.py](../../src/viper/execution/_restore.py) | Restore selected immutable artifacts into a local workspace. |
| [execution/_materialization.py](../../src/viper/execution/_materialization.py) | Restore verified input files where the stage can read them. |
| [execution/_export.py](../../src/viper/execution/_export.py) | Export a verified run and its supporting files into a directory. |
| [http.py](../../src/viper/http.py) | Execute frozen HTTP retrievals through verified HTTP implementations. |
| [cloud.py](../../src/viper/cloud.py) | Expose provider-neutral ViperCloud publication and retrieval. |
| [_cloud.py](../../src/viper/_cloud.py) | Define the cloud storage interface and shared upload and download logic. |
| [_discovery.py](../../src/viper/_discovery.py) | Read and write the cloud discovery index. |
| [_gcs_progress.py](../../src/viper/_gcs_progress.py) | Describe and report GCS transfer progress without loading its SDK. |
| [gcs.py](../../src/viper/gcs.py) | Store sealed VIPER revisions in Google Cloud Storage. |
| [huggingface.py](../../src/viper/huggingface.py) | Store sealed VIPER revisions in Hugging Face repositories. |
| [_offload.py](../../src/viper/_offload.py) | Queue immutable snapshots and keep their local files safe until work ends. |
| [execution/_offload_worker.py](../../src/viper/execution/_offload_worker.py) | Process queued file uploads in the background publication worker. |
| [execution/_promotion.py](../../src/viper/execution/_promotion.py) | Promote a verified local run graph to configured cloud storage. |
| [execution/_promotion_journal.py](../../src/viper/execution/_promotion_journal.py) | Save publication progress so an interrupted copy can resume. |
| [execution/_promotion_transfer.py](../../src/viper/execution/_promotion_transfer.py) | Check disk space before copying saved experiment files. |
| [execution/_promotion_worker.py](../../src/viper/execution/_promotion_worker.py) | Copy selected run graphs in a process with its own caches and HTTP pool. |

### Measurement and verification

| File | Responsibility |
| --- | --- |
| [metrics.py](../../src/viper/metrics.py) | Declare callable metrics, freeze their signatures, invoke them and record or compare measurements. |
| [execution/_metric.py](../../src/viper/execution/_metric.py) | Launch one recomputed metric in a controlled child process. |
| [_workers/metrics.py](../../src/viper/_workers/metrics.py) | Invoke a frozen metric in its restricted context and return the recomputed measurement. |
| [verification.py](../../src/viper/verification.py) | Verify source, stage and artifact references across a connected graph of saved results. |
| [_verification/__init__.py](../../src/viper/_verification/__init__.py) | Group private verifiers for saved records and the bytes they refer to. |
| [_verification/paths.py](../../src/viper/_verification/paths.py) | Build the paths where VIPER stores experiment records. |
| [_verification/plan.py](../../src/viper/_verification/plan.py) | Check a saved run plan and its stage specifications against their source files. |
| [_verification/attempt.py](../../src/viper/_verification/attempt.py) | Check what ran during an experiment attempt and the files it produced. |
| [_verification/runtime.py](../../src/viper/_verification/runtime.py) | Compare worker control readings with the saved run settings. |
| [_verification/storage.py](../../src/viper/_verification/storage.py) | Read stored files and check their sizes and hashes. |
| [_verification/metrics.py](../../src/viper/_verification/metrics.py) | Check records of metrics recomputed from completed stages. |
| [reuse.py](../../src/viper/reuse.py) | Describe when a previous stage result can be reused and how to verify it. |
| [execution/_reuse.py](../../src/viper/execution/_reuse.py) | Remap an eligible earlier stage’s artifacts and measurements for reuse in a later run. |

### Typed diagnostics and portable metrics

| File | Responsibility |
| --- | --- |
| [diagnostics.py](../../src/viper/diagnostics.py) | Plan and execute authorized diagnostic groups, verify them before publication and reload stored observations. |
| [_diagnostic.py](../../src/viper/_diagnostic.py) | Bind a plan, authorization, ordered observations, execution IDs and measurement addresses into diagnostic records. |
| [_metric_signature.py](../../src/viper/_metric_signature.py) | Derive an ordered signature from a Python declaration, compare it with pinned source and submit assignments to Lean. |
| [_entity_resolution.py](../../src/viper/_entity_resolution.py) | Admit the source, certify the indexed bank and resolve entity keys in the requested role order. |
| [_entity_probe.py](../../src/viper/_entity_probe.py) | Send text or packed evidence to a pinned probe, check the reply nonce and enforce process boundaries. |
| [_workers/diagnostic.py](../../src/viper/_workers/diagnostic.py) | Certify the input bank, prepare each distinct call and record every authorized metric invocation. |
| [_diagnostic_session.py](../../src/viper/_diagnostic_session.py) | Manage the two worker processes, enforce authorization identity and compare predicted replies with actual bytes. |
| [_verification/diagnostic.py](../../src/viper/_verification/diagnostic.py) | Reconstruct bindings from source keys and check both workers’ outcomes before publication or independent reload. |
| [_occurrence.py](../../src/viper/_occurrence.py) | Represent Lean’s observation fields as a generated Python model with a parameter for the outcome type. |
| [_portable_expression.py](../../src/viper/_portable_expression.py) | Expose generated vector and scalar node unions. Validate shared axes on subtraction and dot products. |
| [_portable_types.py](../../src/viper/_portable_types.py) | Validate reduced rationals and distinct natural positions. Prevent symbolic nodes from acting as booleans. |
| [visualization.py](../../src/viper/visualization.py) | Render a diagnostic SVG from already recorded measurement occurrences. |

### Catalog and scientific records

| File | Responsibility |
| --- | --- |
| [catalog.py](../../src/viper/catalog.py) | Build and query the local provenance catalog. |
| [knowledge.py](../../src/viper/knowledge.py) | Define and save experiment findings, measurements and related knowledge records. |
| [journals.py](../../src/viper/journals.py) | Parse scientific journals and publish exact-source learned search vectors. |
| [_journal_encoder.py](../../src/viper/_journal_encoder.py) | Run a learned text encoder for journal search in a separate process. This model does no binary64 rounding. |

## Tools and examples

The examples run separately from the library. Their paths are relative to the [examples directory](../../examples/).

### Build, generation and test selection

| File | Responsibility |
| --- | --- |
| [setup.py](../../setup.py) | Prepare versioned package-description links and installation instructions for distribution. |
| [tools/generate_lean_models.py](../../tools/generate_lean_models.py) | Render the Lean inventory as private Python models. Compare regenerated files by default and write only on request. |
| [tools/verify_lean.py](../../tools/verify_lean.py) | Build library and executable targets, replay proofs, audit named axioms and check generated files. |
| [tools/verify_portable_output.py](../../tools/verify_portable_output.py) | Run the native restart example and record source, input, checker and result hashes. |
| [test_impact.py](../../src/viper/test_impact.py) | Select tests from repository-neutral declaration relationships. |
| [tools/build_test_impact_graph.py](../../tools/build_test_impact_graph.py) | Build the declaration graph with VIPER's retained CodeQL/AST analyzer. |
| [tools/select_impacted_tests.py](../../tools/select_impacted_tests.py) | Select declaration-linked pytest checks from a CodeQL source graph. |
| [tools/select_unittest_tests.py](../../tools/select_unittest_tests.py) | Select unittest test names from a current VIPER source graph. |

### Worked examples

| File | Responsibility |
| --- | --- |
| [cpu_quickstart.py](../../examples/cpu_quickstart.py) | Run one complete VIPER training plan on the local CPU. |
| [download_training.py](../../examples/download_training.py) | Download a pinned CSV and train a linear model from its verified bytes. |
| [evaluation.py](../../examples/evaluation.py) | Publish held-out data, train a model, and confirm its evaluation benchmark. |
| [execution_policies.py](../../examples/execution_policies.py) | Run the complete CPU example with a selected execution policy. |
| [export_run.py](../../examples/export_run.py) | Run training once, export its evidence, and verify the portable bundle. |
| [inspect_results.py](../../examples/inspect_results.py) | Run, verify, compare, restore, and query experiments through Python APIs. |
| [jax_training.py](../../examples/jax_training.py) | Verify JAX checkpoint continuation through ordinary VIPER training stages. |
| [journal_search.py](../../examples/journal_search.py) | Run a documented journal workflow and retrieve its learned vectors. |
| [knowledge_search.py](../../examples/knowledge_search.py) | Publish measured diagnostics, query their vectors, and retain journal claims. |
| [recovery.py](../../examples/recovery.py) | Retry a controlled failure, then reuse its verified training result. |
| [reuse.py](../../examples/reuse.py) | Compare default verified reuse with forced computation using real training. |
| [stages.py](../../examples/stages.py) | Prepare data, compute features, train a model, and write a diagnostic report. |
| [variants.py](../../examples/variants.py) | Compare training on two or three rows across two replicate seeds. |
| [workflow_functions.py](../../examples/workflow_functions.py) | CSV preparation and evaluation functions used by the extended examples. |

## Verification suites

Paths here are relative to the [tests directory](../../tests/). The source inventory check is part of the documentation tests.

### Test infrastructure

| File | Responsibility |
| --- | --- |
| [__init__.py](../../tests/__init__.py) | Mark the test package so fixtures and helpers can be imported consistently. |
| [conftest.py](../../tests/conftest.py) | Classify every test module by validation cost and owned domain. |
| [fixtures.py](../../tests/fixtures.py) | Shared protocol objects used by independent test modules. |
| [git_repository.py](../../tests/git_repository.py) | Provide Git repository operations shared by execution acceptance tests. |
| [sharding.py](../../tests/sharding.py) | Partition a selected pytest collection and audit its complete coverage. |
| [_documentation.py](../../tests/_documentation.py) | Parse documentation structures shared by the documentation test modules. |
| [jax_acceptance.py](../../tests/jax_acceptance.py) | Exercise compiled JAX updates and exact continuation in fresh processes. |
| [release_index.py](../../tests/release_index.py) | Verify that one package index contains the exact local release files. |
| [test_validation_architecture.py](../../tests/test_validation_architecture.py) | Tests for validation tiers and Python access boundaries. |

### Tests for interfaces, documentation and distribution

| File | Responsibility |
| --- | --- |
| [test_api.py](../../tests/test_api.py) | Exercise dispatch and validation of typed Python operations. |
| [test_api_json.py](../../tests/test_api_json.py) | Golden payload tests for the stable API JSON result families. |
| [test_cli.py](../../tests/test_cli.py) | Check command-line parsing and execution through the public CLI. |
| [test_cli_render.py](../../tests/test_cli_render.py) | Render complete recorded artifact addresses without accessing their storage. |
| [test_config_validation.py](../../tests/test_config_validation.py) | Test project-defined configuration classes and their accepted values. |
| [test_distribution_contents.py](../../tests/test_distribution_contents.py) | Build release archives and verify their public file boundary. |
| [test_documentation.py](../../tests/test_documentation.py) | Verify public documentation against the executable package. |
| [test_documentation_commands.py](../../tests/test_documentation_commands.py) | Execute documented CLI, configuration, journal, and MCP examples. |
| [test_documentation_reference.py](../../tests/test_documentation_reference.py) | Execute reference and explanation snippets against real local VIPER objects. |
| [test_documentation_shell.py](../../tests/test_documentation_shell.py) | Exercise documented shell requests at isolated external-process boundaries. |
| [test_documentation_workflows.py](../../tests/test_documentation_workflows.py) | Execute the shorter documentation examples in complete isolated workflows. |
| [test_generated_project_acceptance.py](../../tests/test_generated_project_acceptance.py) | Acceptance test for the complete project generated by `viper init`. |
| [test_mcp_transport.py](../../tests/test_mcp_transport.py) | Exercise discovery and tool calls through the installed MCP stdio client. |
| [test_project_init.py](../../tests/test_project_init.py) | Acceptance tests for the installed project scaffold operation. |
| [test_protocol.py](../../tests/test_protocol.py) | Check validation of local protocol records and their YAML representation. |
| [test_public_api.py](../../tests/test_public_api.py) | Check public operation resolution and installed type metadata. |
| [test_readme_workflow.py](../../tests/test_readme_workflow.py) | Execute the public CPU quickstart shown in the repository README. |
| [test_release_tools.py](../../tests/test_release_tools.py) | Tests for package metadata and deterministic index verification. |
| [test_workflow_documentation.py](../../tests/test_workflow_documentation.py) | Verify documented release and continuous-integration workflows. |

### Tests for plans, execution and provenance

| File | Responsibility |
| --- | --- |
| [test_authoring.py](../../tests/test_authoring.py) | Test writing experiment specifications and saving run plans. |
| [test_autocast_weight_updates.py](../../tests/test_autocast_weight_updates.py) | Keep updated weights visible throughout worker precision contexts. |
| [test_benchmark_execution.py](../../tests/test_benchmark_execution.py) | Tests for benchmark execution models and the typed API operation. |
| [test_cloud_execution.py](../../tests/test_cloud_execution.py) | Test recorded Python and Google Compute Engine execution settings. |
| [test_execution_acceptance.py](../../tests/test_execution_acceptance.py) | Test whether the runner saves and publishes execution attempt records. |
| [test_execution_policy_acceptance.py](../../tests/test_execution_policy_acceptance.py) | Exercise execution policies in fresh CPU and optional CUDA processes. |
| [test_execution_policy_controls.py](../../tests/test_execution_policy_controls.py) | Check observed policy controls and reject altered worker readings. |
| [test_execution_signals.py](../../tests/test_execution_signals.py) | Test how the runner records cancellation and preemption after signals. |
| [test_git_proof.py](../../tests/test_git_proof.py) | Test Git file verification without the original repository or file copies. |
| [test_inspection.py](../../tests/test_inspection.py) | Tests for deterministic inspection of complete frozen run plans. |
| [test_live_process_startup.py](../../tests/test_live_process_startup.py) | Live hardware acceptance for the process-startup contract. |
| [test_pb10_runtime_regressions.py](../../tests/test_pb10_runtime_regressions.py) | Check lock cleanup, worker environment propagation, grade checks and invocation addresses. |
| [test_preflight.py](../../tests/test_preflight.py) | Tests for complete local-plan preflight and same-run input paths. |
| [test_prior_run_inputs.py](../../tests/test_prior_run_inputs.py) | Verify prior-run artifact pointers created during plan compilation. |
| [test_process_startup.py](../../tests/test_process_startup.py) | Test process startup settings and the recorded random generator state. |
| [test_resume.py](../../tests/test_resume.py) | Runtime tests for exact training-resume state. |
| [test_run_execution.py](../../tests/test_run_execution.py) | Acceptance test for a complete two-stage trusted-local VIPER run. |
| [test_runtime.py](../../tests/test_runtime.py) | Tests for active Python-environment observation and diagnosis. |
| [test_runtime_boundary.py](../../tests/test_runtime_boundary.py) | Check measurement persistence and runtime policy defaults, validation and overrides. |
| [test_stage_file_access.py](../../tests/test_stage_file_access.py) | Tests for declared stage file-access enforcement and evidence. |
| [test_stage_invocation.py](../../tests/test_stage_invocation.py) | Tests for frozen stage-callable identity and live typed contexts. |
| [test_stage_provenance.py](../../tests/test_stage_provenance.py) | Compare Python and Lean decisions on stage dependencies and invocation history. |
| [test_verification.py](../../tests/test_verification.py) | Exercise cross-record, file-identity and lineage checks. |
| [test_verification_acceptance.py](../../tests/test_verification_acceptance.py) | End-to-end tests for complete VIPER provenance chains. |
| [test_worker.py](../../tests/test_worker.py) | Tests for bounded attempt workspaces, journals, and local workers. |

### Tests for storage, transfers and recovery

| File | Responsibility |
| --- | --- |
| [test_artifact_retention.py](../../tests/test_artifact_retention.py) | Verify artifact overrides, shared subscribers and explicit keep completion. |
| [test_artifact_storage.py](../../tests/test_artifact_storage.py) | Observe artifact policies and recorded storage without accessing payloads. |
| [test_artifact_validation.py](../../tests/test_artifact_validation.py) | Tests for artifact-loader identities and typed validation outcomes. |
| [test_background_publication.py](../../tests/test_background_publication.py) | Test background publication using saved verification records. |
| [test_cloud_discovery.py](../../tests/test_cloud_discovery.py) | Observe discovery using independent stores and a shared cloud provider. |
| [test_cloud_service.py](../../tests/test_cloud_service.py) | Acceptance tests for provider-neutral ViperCloud dispatch. |
| [test_export.py](../../tests/test_export.py) | Test exporting completed runs and verifying their files offline. |
| [test_gcs_storage.py](../../tests/test_gcs_storage.py) | Verify the production GCS adapter without contacting Google Cloud. |
| [test_http_retrieval.py](../../tests/test_http_retrieval.py) | Test saved HTTP requests, download implementations, and download records. |
| [test_managed_file_access.py](../../tests/test_managed_file_access.py) | Check managed paths, child reader protection and durable control-file writes. |
| [test_offload.py](../../tests/test_offload.py) | Test that uploading snapshots preserves their original file references. |
| [test_offload_cleanup.py](../../tests/test_offload_cleanup.py) | Exercise deferred cleanup against real storage, publication proofs and locks. |
| [test_offload_recovery.py](../../tests/test_offload_recovery.py) | Check portable restoration, exact Git fallback and synchronous publication. |
| [test_offload_workflow.py](../../tests/test_offload_workflow.py) | Check native workflow ownership, queued authoring and physical artifact access. |
| [test_output_contract.py](../../tests/test_output_contract.py) | Check named output declarations, loader requirements and draft references. |
| [test_output_paths.py](../../tests/test_output_paths.py) | Check output identity and path confinement, including repeated output and symlink handling. |
| [test_shared_storage.py](../../tests/test_shared_storage.py) | Observe shared resolution, immutable listing, and bounded transfer staging. |
| [test_storage.py](../../tests/test_storage.py) | Tests for repository-local immutable output publication. |
| [test_storage_inventory.py](../../tests/test_storage_inventory.py) | Observe immutable local inventory independently of resident payload files. |
| [test_storage_readers.py](../../tests/test_storage_readers.py) | Exercise native reader lifetimes and process-exit cleanup protection. |
| [test_storage_registry.py](../../tests/test_storage_registry.py) | Observe inventory persistence and shared physical binding behavior. |

### Tests for measurements, diagnostics and analysis

| File | Responsibility |
| --- | --- |
| [test_bound_measurement.py](../../tests/test_bound_measurement.py) | Exercise the actual pinned function, compiled checker and observation identity. |
| [test_bound_verification.py](../../tests/test_bound_verification.py) | Distinguish matching evidence, numerical parity and undefined outcomes. |
| [test_diagnostic_imports.py](../../tests/test_diagnostic_imports.py) | Keep parent-only dependencies out of diagnostic worker startup. |
| [test_diagnostic_stage.py](../../tests/test_diagnostic_stage.py) | Exercise a diagnostic as the terminal stage of a run. |
| [test_diagnostic_visualization.py](../../tests/test_diagnostic_visualization.py) | Inspect the SVG projection of real observations and synthetic scale limits. |
| [test_entity_resolution.py](../../tests/test_entity_resolution.py) | Exercise entity lookup, exact key bindings and packed checker decisions with real NPZ source bytes. |
| [test_journals.py](../../tests/test_journals.py) | Check journal source identity, publication and learned-vector records. |
| [test_metric_interface.py](../../tests/test_metric_interface.py) | Check metric declaration, invocation and output contracts. |
| [test_metric_provenance.py](../../tests/test_metric_provenance.py) | Reject changed measurement values or owners, mismatched configuration and invalid dependency evidence. |
| [test_metric_signature.py](../../tests/test_metric_signature.py) | Compare a frozen signature with source and test ordered assignments against the compiled Lean predicate. |
| [test_portable_cosine.py](../../tests/test_portable_cosine.py) | Test source-bound portable cosine with real worker and checker processes. |
| [test_portable_expression.py](../../tests/test_portable_expression.py) | Round-trip both example trees and reject mismatched axes, unsupported tags, bad positions and inexact factors. |
| [test_probe_session.py](../../tests/test_probe_session.py) | Check the process boundary independently of the Lean decision procedure. |

### Tests for test selection

| File | Responsibility |
| --- | --- |
| [test_impact_graph_build.py](../../tests/test_impact_graph_build.py) | Guard the pinned CodeQL/AST graph-builder boundary. |
| [test_impacted_test_selection.py](../../tests/test_impacted_test_selection.py) | Verify declaration-linked test selection from CodeQL/AST source graphs. |
| [test_test_impact.py](../../tests/test_test_impact.py) | Verify test selection from declaration relationships. |
| [test_unittest_test_selection.py](../../tests/test_unittest_test_selection.py) | Verify the unittest adapter for repository-neutral impact selection. |

## Other tracked source

### Historical plan files and maintenance scripts

The files under [plans](../../plans/) belong to individual change proposals. Their presence does not make them installed runtime modules.

| File | Responsibility |
| --- | --- |
| [plans/cloud-offload/CFO-PB-01/add/tests/test_offload.py](../../plans/cloud-offload/CFO-PB-01/add/tests/test_offload.py) | Verify exact original snapshot bindings without changing their identities. |
| [plans/cloud-offload/CFO-PB-01/replace/src/viper/_cloud.py](../../plans/cloud-offload/CFO-PB-01/replace/src/viper/_cloud.py) | Define provider-neutral cloud publication contracts and shared behavior. |
| [plans/cloud-offload/CFO-PB-01/replace/src/viper/_verification/storage.py](../../plans/cloud-offload/CFO-PB-01/replace/src/viper/_verification/storage.py) | Read stored files and check their byte counts and hashes. |
| [plans/cloud-offload/CFO-PB-01/replace/src/viper/execution/_promotion_compare.py](../../plans/cloud-offload/CFO-PB-01/replace/src/viper/execution/_promotion_compare.py) | Compare the original graph with its additional cloud publication. |
| [plans/cloud-offload/CFO-PB-01/replace/src/viper/execution/_promotion_journal.py](../../plans/cloud-offload/CFO-PB-01/replace/src/viper/execution/_promotion_journal.py) | Save publication progress so an interrupted copy can resume. |
| [plans/cloud-offload/CFO-PB-01/replace/src/viper/storage.py](../../plans/cloud-offload/CFO-PB-01/replace/src/viper/storage.py) | Save and read files through the local Viper store or cloud storage. |
| [plans/cloud-offload/CFO-PB-01/replace/tests/conftest.py](../../plans/cloud-offload/CFO-PB-01/replace/tests/conftest.py) | Classify every test module by validation cost and owned domain. |
| [plans/protocol-consolidation/PC-PB-05/measure_preflight.py](../../plans/protocol-consolidation/PC-PB-05/measure_preflight.py) | Measure a fixed local preflight workload before and after consolidation. |
| [test_script.py](../../test_script.py) | One-off source rewrite. Running this file edits the output model in place. It is outside the test suite. |
