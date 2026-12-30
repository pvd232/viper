# VIPER component index

Use this index to locate the code behind a calculation. The
[cosine example](../explanation/architecture.md) compares two gene programs.
Each program assigns one weight to each gene. The program's ID serves as
the **key** for looking up its row in the saved file. For example, the
request `("right", 9)` asks for program 9. Python finds it at row 5 and
passes its three weights `(3, 4, 0)` and gene names to the parameter
named `right`.

| Question | Where to start |
| --- | --- |
| How does program 9 reach `right`? | [Python lookup and workers](#typed-diagnostics-and-portable-metrics), then [Lean checks on the arguments](#inputs-and-function-entry) |
| How does Lean check a score of 0.6? | [Messages from Python](#messages-and-runtime-decisions), then [cosine and rounding](#numerical-semantics-and-verification) |
| How does a formula written in Python get checked? | [Python builders](#typed-diagnostics-and-portable-metrics), [generated classes](#build-generation-and-test-selection) and [Lean evaluation](#numerical-semantics-and-verification) |
| Which files record a run? | [Plan declarations](#interfaces-and-declarations), [execution](#execution-and-workers) and [verification](#measurement-and-verification) |
| Where can I see a complete call? | [Example programs](#worked-examples) and [diagnostic tests](#tests-for-measurements-diagnostics-and-analysis) |

See [portable sharing](../../docs/explanation/portable-sharing.md) for a worked example.
See [portable scheduling](../explanation/portable-scheduling.md) for shared failures.

## Lean

Two modules in the [Lean project](../../lean/) share the name `Batch`.
[Artifact/Batch](../../lean/Artifact/Batch.lean) checks the arguments of a
call, such as `left` and `right`. [Batch](../../lean/Batch.lean) checks the
records from repeating that call, such as eight separate pairs of results.

### Inputs and function entry

| File | Responsibility |
| --- | --- |
| [Resolution.lean](../../lean/Resolution.lean) | Prove that a lookup returns the right value, finds every existing key and gives at most one answer per key. |
| [Artifact.lean](../../lean/Artifact.lean) | Collect the reusable checks for tables, stream windows and groups of lookups in one import. |
| [Artifact/Core.lean](../../lean/Artifact/Core.lean) | Define how a checker accepts a value for a key or confirms that the key is missing. |
| [Artifact/Keyed.lean](../../lean/Artifact/Keyed.lean) | Check the requested ID, column names and values against the original row. To confirm a missing ID, search the full ID list. |
| [Artifact/Window.lean](../../lean/Artifact/Window.lean) | Check the items in a requested slice of a stream. Distinguish an empty slice from a missing one. |
| [Artifact/Batch.lean](../../lean/Artifact/Batch.lean) | Match each argument to its requested key and check that every row comes from the same source. |
| [Artifact/Coverage.lean](../../lean/Artifact/Coverage.lean) | Prove when the checked rows cover all keys in the original file. |
| [Profiles/ControlFit.lean](../../lean/Profiles/ControlFit.lean) | Check the gene names, the IDs assigned to retained programs and the 32-bit weights. Reject duplicate IDs and invalid weights. |
| [Delivery.lean](../../lean/Delivery.lean) | Specify which checked values a worker may pass to each parameter and which combinations the function allows. |
| [CertifiedEntry.lean](../../lean/CertifiedEntry.lean) | Prove that reusing checked arguments from an unchanged table gives the same decision as checking each call again. |
| [Bridge.lean](../../lean/Bridge.lean) | State what the bytes sent to Lean must preserve about the requested arguments and the values Python passes to the function. |
| [Portable/Certification/Interface.lean](../../lean/Portable/Certification/Interface.lean) | Prove convention selection, rejection and agreement between two evaluations of a current plan under the same runtime observations. |
| [Portable/Certification/Admission.lean](../../lean/Portable/Certification/Admission.lean) | Prove when capture can start and when a conflicting trace stops the call. |
| [Portable/Certification/Fallback.lean](../../lean/Portable/Certification/Fallback.lean) | Prove that authorized retries preserve the portable route and that faults stop execution. |
| [Portable/Certification/Frontends.lean](../../lean/Portable/Certification/Frontends.lean) | Check NumPy dispatch, PyTorch FX and JAX primitives against resolved calls and prove agreement for common normalized instructions. |
| [Portable/Certification/Source.lean](../../lean/Portable/Certification/Source.lean) | Evaluate resolved instructions on selected words and reconcile ordered answers with the V2 decoder. |
| [Portable/Certification/Routing.lean](../../lean/Portable/Certification/Routing.lean) | Prove that the native event sequence preserves every scheduled unsupported call, including failures. |
| [MetricSignature.lean](../../lean/MetricSignature.lean) | Check parameter order and apply the function's rule for repeated, distinct or increasing IDs. |

### Messages and runtime decisions

| File | Responsibility |
| --- | --- |
| [Main.lean](../../lean/Main.lean) | Start the Lean checker for one message or a session of successive messages. |
| [Probe.lean](../../lean/Probe.lean) | Read the message length and operation number. Return the request ID only when the selected check passes. |
| [Wire.lean](../../lean/Wire.lean) | Read the source, arguments and reported values from text messages. |
| [WireProof.lean](../../lean/WireProof.lean) | Prove what a successful text message establishes about each decoded argument. |
| [PackedFit.lean](../../lean/PackedFit.lean) | Read the binary table and compare the reported rows with the original keys and weights. |
| [FrameCodec.lean](../../lean/FrameCodec.lean) | Prove that decoding a message written by the Lean encoder recovers its contents and preserves both acceptance and rejection. |
| [Diagnostic.lean](../../lean/Diagnostic.lean) | Define how to compare the workers’ answers after checking that each call used the requested rows. |
| [Occurrence.lean](../../lean/Occurrence.lean) | Define what one call records. Prove which measurement belongs to a selected output field. |
| [Batch.lean](../../lean/Batch.lean) | Check that each repetition has its own file and execution IDs. Prove when workers can reuse previous checks. |
| [BenchmarkSelection.lean](../../lean/BenchmarkSelection.lean) | Prove admission, exact aggregation and selection history properties for verified benchmark results. |
| [MetricAddress.lean](../../lean/MetricAddress.lean) | Keep the original file and call number when results are filtered or sorted. |
| [StageProvenance.lean](../../lean/StageProvenance.lean) | Check same-attempt dependencies and invocation records. Prove the native stage decision from frozen metric and input declarations, including renaming invariance. |

### Numerical semantics and verification

The cosine checker starts with two rows and two reported scores. The
formula checker starts with named calculations and a separate report.
Both need to decide which 64-bit number is closest to an exact answer.

| File | Responsibility |
| --- | --- |
| [CheckDependency.lean](../../lean/Methods/CheckDependency.lean) | Check dependencies between individual computation fields. |
| [CheckMetrics.lean](../../lean/Methods/CheckMetrics.lean) | Check registered metric evaluations. |
| [CheckResult.lean](../../lean/Methods/CheckResult.lean) | Check selected result fields. |
| [KMeans.lean](../../lean/Methods/KMeans.lean) | Define K-means updates and assignments. |
| [KMeansJSON.lean](../../lean/Methods/KMeansJSON.lean) | Decode K-means inputs and encode its results. |
| [Metrics.lean](../../lean/Methods/Metrics.lean) | Define the registered metric functions. |
| [MetricsJSON.lean](../../lean/Methods/MetricsJSON.lean) | Decode metric requests and encode checked answers. |
| [Specification.lean](../../lean/Portable/Certification/Specification.lean) | Certify the evaluation of project specifications. |
| [Portable/Binary32.lean](../../lean/Portable/Binary32.lean) | Convert a finite 32-bit number to an integer count of steps of size 2⁻¹⁴⁹ and recover its exact fraction. |
| [Portable/Rounding.lean](../../lean/Portable/Rounding.lean) | Decide which of two neighboring numbers is closer. Prove that the tie rule selects one answer. |
| [Portable/Cosine.lean](../../lean/Portable/Cosine.lean) | Check a cosine using integer dot products and squared lengths. Handle zero vectors and prove the loop agrees with the formula. |
| [Portable.lean](../../lean/Portable.lean) | Check each cosine against the two rows selected by ID. Prove that splitting the comparisons preserves the verdict. |
| [Portable/Expression.lean](../../lean/Portable/Expression.lean) | Define which operations return a vector and which return a number. Combine them to express squared distance and restart separation. |
| [Portable/Certification/ColumnPlans.lean](../../lean/Portable/Certification/ColumnPlans.lean) | Prove scoped column identities, bounded digit products and the interval selection rule. |
| [Portable/Certification/ColumnAudit.lean](../../lean/Portable/Certification/ColumnAudit.lean) | Verify signed binary32 results against exact source expressions in audit packets. |
| [Portable/Certification/DeviceBounds.lean](../../lean/Portable/Certification/DeviceBounds.lean) | Verify both endpoint casts and the enclosure before any device retry. |
| [Portable/Certification/Screen.lean](../../lean/Portable/Certification/Screen.lean) | Check binary32 moment packets and prove enclosure, global nearest-even rounding and stability. |
| [Portable/Certification/VectorPlanes.lean](../../lean/Portable/Certification/VectorPlanes.lean) | Prove split bounds, exact SIMD reduction and scaled reconstruction. |
| [Portable/Certification/ExactColumns.lean](../../lean/Portable/Certification/ExactColumns.lean) | Prove affine folding, exact reconstruction and the bounds on fused products. |
| [Portable/Certification/AdaptivePrecision.lean](../../lean/Portable/Certification/AdaptivePrecision.lean) | Prove conditional rounding certificates, product capacity, rational separation and quotient correction. |
| [Portable/Certification/Batch.lean](../../lean/Portable/Certification/Batch.lean) | Prove whole-batch acceptance and rejection against the ordered single-call reports. |
| [Portable/Certification/Scheduling.lean](../../lean/Portable/Certification/Scheduling.lean) | Prove global discovery, exact schedule coverage and atomic failure. |
| [Portable/Certification/Translation.lean](../../lean/Portable/Certification/Translation.lean) | Reconstruct expressions from resolved array calls and prove that every accepted operation reaches an output. |
| [Portable/Certification/Replay.lean](../../lean/Portable/Certification/Replay.lean) | Check worker graph reconstruction and the original ordered computations. |
| [Portable/Certification/Scientific.lean](../../lean/Portable/Certification/Scientific.lean) | Prove exact selection, exclusions, summary semantics and report provenance. |
| [Portable/Certification/Sharing.lean](../../lean/Portable/Certification/Sharing.lean) | Prove ordered use preservation, scoped interning and expansion of shared computations. |
| [Portable/Certification/Projection.lean](../../lean/Portable/Certification/Projection.lean) | Prove that selected groups retain each original source position and word. |
| [Portable/Decoder.lean](../../lean/Portable/Decoder.lean) | Prove that Lean preserves the operations and argument order in each formula. Check the report against the exact results. |
| [Portable/Collection.lean](../../lean/Portable/Collection.lean) | Require exactly the requested rows in order. Prove the mean for each column separately. |
| [Portable/Evaluation.lean](../../lean/Portable/Evaluation.lean) | Match each input to the name and columns in the formula, then calculate with exact fractions. |
| [Portable/Correctness.lean](../../lean/Portable/Correctness.lean) | Give each operation a mathematical definition and prove that evaluating any tree of operations gives the defined result. |
| [Portable/Optimization.lean](../../lean/Portable/Optimization.lean) | Prove that one dot product gives the same restart score as four. Return all four products when the caller asks for them. |
| [Portable/Binary64.lean](../../lean/Portable/Binary64.lean) | Check that the reported bits give the correctly rounded fraction, including its sign and the overflow limit. |
| [Portable/Encoder.lean](../../lean/Portable/Encoder.lean) | Find the nearest 64-bit number by binary search. Prove that the checker accepts exactly the encoder’s answer. |
| [Portable/Output.lean](../../lean/Portable/Output.lean) | Check result names, order and bits. Prove that at most one report can pass for a given request and inputs. Define the one-third example. |

### Development and evidence

| File | Responsibility |
| --- | --- |
| [GenerateSchema.lean](../../lean/GenerateSchema.lean) | Read the observation fields and the arguments of each expression operation and write their descriptions as JSON. |
| [VerifyAxioms.lean](../../lean/VerifyAxioms.lean) | Fail the build if a listed theorem depends on an unapproved axiom, even through another theorem. |
| [VerifyModules.lean](../../lean/VerifyModules.lean) | Resolve exact compiled modules and replay them with a bounded number of concurrent tasks. |
| [VerifyPortableOutput.lean](../../lean/VerifyPortableOutput.lean) | Run the fixed example, evaluate a worker’s request or verify a separate report. |
| [VerifyColumns32.lean](../../lean/VerifyColumns32.lean) | Audit complete signed binary32 column packets offline. |
| [VerifyScreen.lean](../../lean/VerifyScreen.lean) | Accept only a complete certified moment packet on standard input. |

## Python package

Package paths are relative to [src/viper](../../src/viper/). Names starting with an underscore identify private modules.

### Interfaces and declarations

| File | Responsibility |
| --- | --- |
| [__init__.py](../../src/viper/__init__.py) | Expose the saved artifact selector and its result type. |
| [api.py](../../src/viper/api.py) | Map typed operation requests to handlers and public success or failure records. |
| [publication.py](../../src/viper/publication.py) | Replay stage results and bind exact fields to published claims. |
| [_paper_build.py](../../src/viper/_paper_build.py) | Compile TeX with verified macros and check the resulting publication receipt. |
| [cli.py](../../src/viper/cli.py) | Expose VIPER API operations through the installed command. |
| [_benchmark_cli.py](../../src/viper/_benchmark_cli.py) | Register publication and selection commands and render their results. |
| [_cli_render.py](../../src/viper/_cli_render.py) | Format existing run and file records for the terminal. The caller reads the files. |
| [mcp.py](../../src/viper/mcp.py) | Expose VIPER's typed API through a local MCP server. |
| [_local_scope.py](../../src/viper/_local_scope.py) | Confine framework local-storage access during an MCP request. |
| [authoring.py](../../src/viper/authoring.py) | Turn an experiment declaration into a run plan and the specifications for each stage. |
| [experiments.py](../../src/viper/experiments.py) | Define experiments, variants, factors, and replicate selections. |
| [stages.py](../../src/viper/stages.py) | Define the function that runs a stage and the context that gives it access to inputs and outputs. |
| [inputs.py](../../src/viper/inputs.py) | Represent local, stored, downloaded and earlier-stage inputs and their producer references. |
| [outputs.py](../../src/viper/outputs.py) | Declare the outputs a stage promises to write. |
| [keys.py](../../src/viper/keys.py) | Define the standard input and output names used by built-in stages. |
| [roles.py](../../src/viper/roles.py) | Describe how an experiment uses data, such as training or evaluation. |
| [config.py](../../src/viper/config.py) | Define built-in and workspace-owned stage config types. |
| [_config/__init__.py](../../src/viper/_config/__init__.py) | Group the private configuration checks used by the public configuration API. |
| [_config/validation.py](../../src/viper/_config/validation.py) | Verify workspace config classes and validate frozen config values. |
| [runs.py](../../src/viper/runs.py) | Describe run plans, attempts and results, resolve saved runs and register them for publication. |
| [benchmark.py](../../src/viper/benchmark.py) | Define benchmark specifications, criteria, comparisons, and results. |
| [benchmarks.py](../../src/viper/benchmarks.py) | Recheck original confirmations, aggregate scores and maintain named selections. |
| [inspection.py](../../src/viper/inspection.py) | Inspect and compare frozen VIPER plan records. |
| [preflight.py](../../src/viper/preflight.py) | Inspect a complete run plan on its selected execution host. |

### Protocol identity and source

| File | Responsibility |
| --- | --- |
| [_schema.py](../../src/viper/_schema.py) | Define shared protocol scalars, validators, and the frozen model base. |
| [ids.py](../../src/viper/ids.py) | Validated identifier types shared by VIPER provenance records. |
| [serialization.py](../../src/viper/serialization.py) | Serialize VIPER records and parse YAML and JSON with unique field names. |
| [references.py](../../src/viper/references.py) | Define immutable storage and exact-file references. |
| [evidence.py](../../src/viper/evidence.py) | Describe checked experiment records, trusted code sources and dependencies on certified stage results. |
| [repository.py](../../src/viper/repository.py) | Discover and validate the root of a Git-backed VIPER workspace. |
| [_git_proof.py](../../src/viper/_git_proof.py) | Check whether file contents correspond to a path in a specific Git commit. |
| [_modules.py](../../src/viper/_modules.py) | Load a workspace module and restore the previous Python import state. |
| [_source.py](../../src/viper/_source.py) | Read the source and saved output files needed to execute a run. |
| [_source_closure.py](../../src/viper/_source_closure.py) | Freeze the workspace modules reached by one stage callable. |
| [_file_identity.py](../../src/viper/_file_identity.py) | Share stable file identities within one workflow or publication attempt. |
| [_graph.py](../../src/viper/_graph.py) | Read saved run dependencies through their original references. |
| [_terminal.py](../../src/viper/_terminal.py) | Recover original run and benchmark terminal references. |
| [_benchmark_store.py](../../src/viper/_benchmark_store.py) | Write immutable benchmark records and replace selection pointers atomically. |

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
| [_workers/stages.py](../../src/viper/_workers/stages.py) | Prepare a stage's inputs and settings and call its saved function once. |
| [_workers/file_access.py](../../src/viper/_workers/file_access.py) | Track which files Python opens while a stage runs. |
| [_workers/objects.py](../../src/viper/_workers/objects.py) | Expose already verified local payloads as read-only scientific values. |
| [_progress.py](../../src/viper/_progress.py) | Write occasional elapsed-time updates to standard error using a timer. |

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
| [artifact_loaders.py](../../src/viper/artifact_loaders.py) | Use the project's loader to check that a saved file can be read as its declared type. |
| [_workers/artifacts.py](../../src/viper/_workers/artifacts.py) | Run one workspace-owned artifact loader and write its validation result. |
| [artifact_values.py](../../src/viper/artifact_values.py) | Describe saved outputs and expose their identity, readable content and bundle members. |
| [artifacts.py](../../src/viper/artifacts.py) | Select saved artifacts for reading or reuse as stage inputs. |
| [_artifact_selection.py](../../src/viper/_artifact_selection.py) | Find a selected output and verify the run that produced it. |
| [storage.py](../../src/viper/storage.py) | Save and read files through the local Viper store or cloud storage. |
| [_storage_locks.py](../../src/viper/_storage_locks.py) | Prevent Viper from deleting files while workflows still need them. |
| [_workspace_save.py](../../src/viper/_workspace_save.py) | Inspect registered workspace snapshots and ontology records; resume or enroll missing cloud publications. |
| [_storage_registry.py](../../src/viper/_storage_registry.py) | Save snapshot file lists and track their known local copies. |
| [_tags.py](../../src/viper/_tags.py) | Store and edit workspace-local run tags and resolve matching run IDs. |
| [_verified_cache.py](../../src/viper/_verified_cache.py) | Check file bytes and save checked files in the local cache. |
| [retention.py](../../src/viper/retention.py) | Keep artifact preferences and remove eligible managed local copies. |
| [restoration.py](../../src/viper/restoration.py) | Select and report files restored from a verified run. |
| [execution/_restore.py](../../src/viper/execution/_restore.py) | Restore selected immutable artifacts into a local workspace. |
| [execution/_materialization.py](../../src/viper/execution/_materialization.py) | Restore verified input files where the stage can read them. |
| [execution/_export.py](../../src/viper/execution/_export.py) | Export a verified run and its supporting files into a directory. |
| [bundles.py](../../src/viper/bundles.py) | Verify exported run bundles and their supporting evidence. |
| [http.py](../../src/viper/http.py) | Execute frozen HTTP retrievals through verified HTTP implementations. |
| [cloud.py](../../src/viper/cloud.py) | Publish copies of saved runs and provide cloud storage and retrieval across providers. |
| [_cloud.py](../../src/viper/_cloud.py) | Define the cloud storage interface and shared upload and download logic. |
| [_discovery.py](../../src/viper/_discovery.py) | Read and write the cloud discovery index. |
| [_ontology_cloud.py](../../src/viper/_ontology_cloud.py) | Capture incremental ontology packs and merge authenticated cloud records. |
| [_ontology_pack.py](../../src/viper/_ontology_pack.py) | Define the canonical ontology payload and index carried by immutable snapshots. |
| [_gcs_progress.py](../../src/viper/_gcs_progress.py) | Report Google Cloud Storage transfer progress independently of the Google client library. |
| [_gcp_hf_migration.py](../../src/viper/_gcp_hf_migration.py) | Freeze GCS generations and verify public dataset migration and recovery. |
| [_hf_publication.py](../../src/viper/_hf_publication.py) | Validate public dataset limits, target and credential binding. |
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
| [_deferred.py](../../src/viper/_deferred.py) | Resolve modules used across import boundaries. |
| [_generation_cache.py](../../src/viper/_generation_cache.py) | Check cached evidence for a specific object generation. |
| [_lean_replay.py](../../src/viper/_lean_replay.py) | Build and replay project Lean checks. |
| [_methods.py](../../src/viper/_methods.py) | Dispatch requests to registered Lean evaluators. |
| [_mse.py](../../src/viper/_mse.py) | Evaluate mean squared error. |
| [_rate_compiler.py](../../src/viper/_rate_compiler.py) | Compile Boolean rates for evaluation. |
| [_rational_spec.py](../../src/viper/_rational_spec.py) | Evaluate project rational specifications. |
| [_registered.py](../../src/viper/_registered.py) | Bind compiled plans to registered evaluators. |
| [_result.py](../../src/viper/_result.py) | Preserve field selection on computation results. |
| [_spec_compiler.py](../../src/viper/_spec_compiler.py) | Compile project metric specifications. |
| [computations.py](../../src/viper/computations.py) | Declare computations for use in stages. |
| [markdown_math.py](../../src/viper/markdown_math.py) | Validate math delimiters in Markdown journals. |
| [methods.py](../../src/viper/methods.py) | Expose registered computation methods. |
| [specifications.py](../../src/viper/specifications.py) | Load project Boolean and rational Lean definitions. |
| [metrics.py](../../src/viper/metrics.py) | Declare a metric, record its argument types, run it and compare the resulting measurements. |
| [_metric_access.py](../../src/viper/_metric_access.py) | Read scientific values from saved result fields. |
| [_metric_records.py](../../src/viper/_metric_records.py) | Publish and replay one metric occurrence in the registry. |
| [execution/_metric.py](../../src/viper/execution/_metric.py) | Start a separate process to recompute one metric. |
| [_workers/metrics.py](../../src/viper/_workers/metrics.py) | Call the saved metric function with its allowed inputs and return the new measurement. |
| [verification.py](../../src/viper/verification.py) | Follow links between saved results to verify the source files, stages and outputs. |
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

Start with `diagnostics.py` to run an existing function on a saved file.
Start with `portable.py` to describe a formula such as squared distance
using operations that Lean can evaluate.

For an ordinary stateless function, [compile and evaluate](../../src/viper/metrics.py)
use the same [binding and invocation code](../../src/viper/_metric_call.py)
as [stage recording](../../src/viper/metrics.py). A preview is process-local.
Evaluation rechecks the callable, supplied arguments and selected rows.
The original Python body runs once for a native observation. The scalar
sink rejects dictionaries. Standalone reports preserve dictionary order.
For authenticated NumPy, PyTorch and JAX groups, the [CPU evaluator](../../src/viper/_metric_numpy.py)
compares two isolated calculations with Lean. See the
[array metric guide](../engineering/numpy-capture.md) for the scope of the guarantee.
A live array without a source reports `unbound_inputs` when no earlier limitation
applies. Unsupported calls retain native execution and report the capability
limit. Explicit typed plans retain the [verified execution path](../../src/viper/_portable_execution.py).

The [entry model](../../lean/Portable/Certification/Interface.lean) takes
the observed signature, binding outcomes and callable behavior as inputs.
The [routing model](../../lean/Portable/Certification/Routing.lean) takes
ordered capability limits and runtime transitions. The
[correspondence test](../../tests/test_portable_routing.py) compares all
twelve plain and context binding decisions and selected native outcomes
with Lean. It cannot establish that arbitrary Python code is pure or
that the runtime observer saw every event.

| File | Responsibility |
| --- | --- |
| [diagnostics.py](../../src/viper/diagnostics.py) | Plan the calls, start the workers, verify the results, save the records and check them again on reload. |
| [_diagnostic.py](../../src/viper/_diagnostic.py) | Define what VIPER saves for a diagnostic, from the requested arguments to the two workers’ reports. |
| [_metric_call.py](../../src/viper/_metric_call.py) | Bind native previews to code, arguments and available file rows. Check them again before invoking the original function once. |
| [_metric_signature.py](../../src/viper/_metric_signature.py) | Check the function's code and parameter types. Ask Lean whether the requested IDs can fill the parameters in that order. |
| [_entity_resolution.py](../../src/viper/_entity_resolution.py) | Look up a program by ID. Check its row, gene names and weights against a second reading of the file. |
| [_entity_probe.py](../../src/viper/_entity_probe.py) | Run the selected Lean executable. Send the data and check that a successful reply carries the current request ID. |
| [_workers/diagnostic.py](../../src/viper/_workers/diagnostic.py) | Check the input file, prepare each distinct set of arguments, call the metric for every repetition and record its answer. |
| [_diagnostic_session.py](../../src/viper/_diagnostic_session.py) | Keep two workers alive between calls. Check that each repetition has fresh IDs and compare incoming replies byte by byte. |
| [_verification/diagnostic.py](../../src/viper/_verification/diagnostic.py) | Read the file’s ID column again to find the expected rows. Compare both workers’ records before saving and on reload. |
| [_occurrence.py](../../src/viper/_occurrence.py) | Describe the Python record for one call using the fields generated from Lean. |
| [compiler.py](../../src/viper/compiler.py) | Build exact formulas and evaluate groups of aligned rows. |
| [_array_algebra.py](../../src/viper/_array_algebra.py) | Share exact arithmetic across formula construction and the three array frontends. |
| [_array_formula.py](../../src/viper/_array_formula.py) | Build scalar formulas using the aligned array operators. |
| [_plan_formulas.py](../../src/viper/_plan_formulas.py) | Construct restricted expressions for CPU execution plans. |
| [_metric_bank.py](../../src/viper/_metric_bank.py) | Lower a checked mean-product calculation over ordered selections. |
| [_metric_batch.py](../../src/viper/_metric_batch.py) | Bind checked values to the issued batch, application and occurrence order. |
| [_batch_publication.py](../../src/viper/_batch_publication.py) | Dispatch and atomically publish independently checked batches. |
| [_metric_numpy.py](../../src/viper/_metric_numpy.py) | Check array calls against the captured source and two isolated CPU executions. |
| [_portable_independent.py](../../src/viper/_portable_independent.py) | Bound original graph nodes once per audit and refine ambiguous dependencies. |
| [_portable_rational_graph.py](../../src/viper/_portable_rational_graph.py) | Evaluate scoped v2 expressions with explicit uses and visits. |
| [_portable_rational_replay.py](../../src/viper/_portable_rational_replay.py) | Bind both v2 worker replies and recheck the original source during audit. |
| [_portable_execution.py](../../src/viper/_portable_execution.py) | Run two independent calculations. Verify who ran them, which rows they used and every answer before saving and again on reload. |
| [_portable_columns.py](../../src/viper/_portable_columns.py) | Prepare immutable typed columns, preserve domain checks and select a numerical route. |
| [_portable_tensors.py](../../src/viper/_portable_tensors.py) | Verify FX nodes and closed JAX expressions against the admitted source before sharing the exact CPU evaluator. |
| [_portable_numpy.py](../../src/viper/_portable_numpy.py) | Check NumPy dispatch against admitted source and lower ordered fields to the existing expression language. |
| [_portable_moments.cu](../../src/viper/_portable_moments.cu) | Propose outward binary64 bounds and binary32 endpoint casts on CUDA. |
| [_portable_moments.py](../../src/viper/_portable_moments.py) | Evaluate digit reductions and refine ambiguous binary32 distances and variances. |
| [_portable_screen.py](../../src/viper/_portable_screen.py) | Bind screened and refined words to immutable sources and replay their exact trace through Lean. |
| [_portable_batch.py](../../src/viper/_portable_batch.py) | Authenticate each call and replay the complete ordered response before returning a batch. |
| [_portable_sharing.py](../../src/viper/_portable_sharing.py) | Build and check a shared graph while retaining the original authenticated uses. |
| [_portable_scheduling.py](../../src/viper/_portable_scheduling.py) | Schedule original calls and suppress every field of each failed batch. |
| [_binaries.py](../../src/viper/_binaries.py) | Locate native code and decode the pair of stage IDs returned by Lean. |
| [_portable_checker.py](../../src/viper/_portable_checker.py) | Bind a Lean executable to its expected file identity and check its response. |
| [_portable_projection.py](../../src/viper/_portable_projection.py) | Read keyed matrices and assigned tensors and verify the selected rows in Lean. |
| [_portable_run.py](../../src/viper/_portable_run.py) | Publish verified measurements and resolve authorized artifact addresses. |
| [_portable_trace.py](../../src/viper/_portable_trace.py) | Bind each worker's executed graph and visits to its ordered outputs. |
| [_portable_results.py](../../src/viper/_portable_results.py) | Save diagnostic and report projections and replay their dependencies. |
| [_portable_summary.py](../../src/viper/_portable_summary.py) | Check included operands, exact reversal rates and group means against Lean. |
| [_portable_plan.py](../../src/viper/_portable_plan.py) | Tie formulas to a producer and vector IDs. Rebuild the Lean request from that file and record each use of each row. |
| [_portable_expression.py](../../src/viper/_portable_expression.py) | Build vector and scalar expressions. Require the same column names in the same order for subtraction and dot products. |
| [_portable_types.py](../../src/viper/_portable_types.py) | Require fractions in lowest terms and distinct row numbers. Reject using an unevaluated formula as a Python condition. |
| [visualization.py](../../src/viper/visualization.py) | Draw an SVG from the measurements in a verified record. |

### Catalog and scientific records

| File | Responsibility |
| --- | --- |
| [catalog.py](../../src/viper/catalog.py) | Build and query the local provenance catalog. |
| [knowledge.py](../../src/viper/knowledge.py) | Define and save experiment findings, measurements and related knowledge records. |
| [journals.py](../../src/viper/journals.py) | Read scientific journals and link search vectors to the passages they describe. |
| [_journal_encoder.py](../../src/viper/_journal_encoder.py) | Run a text model in a separate process to turn journal passages into vectors for search. |

## Tools and examples

The examples run separately from the library. Their paths are relative to the [examples directory](../../examples/).

### Build, generation and test selection

| File | Responsibility |
| --- | --- |
| [benchmark_field_provenance.py](../../tools/benchmark_field_provenance.py) | Measure the overhead of tracing result fields. |
| [verify_field_provenance.py](../../tools/verify_field_provenance.py) | Check field dependencies against the declared provenance. |
| [repair_catalog.py](../../tools/repair_catalog.py) | Reconcile local terminal evidence with the catalog and record repair coverage. |
| [setup.py](../../setup.py) | Prepare versioned package-description links and installation instructions for distribution. |
| [tools/generate_lean_models.py](../../tools/generate_lean_models.py) | Turn the Lean description into Python classes and a list of operations. Compare them with existing files unless the user requests a rewrite. |
| [tools/verify_lean.py](../../tools/verify_lean.py) | Build Lean, replay proofs, check the axioms used by the listed theorems and compare the generated files. |
| [verify_benchmark_receipt.py](../../tools/verify_benchmark_receipt.py) | Exercise one real receipt and reject substitution. |
| [verify_benchmark_selection.py](../../tools/verify_benchmark_selection.py) | Audit proof assumptions and compare Python aggregation with Lean. |
| [tools/verify_device_bounds.py](../../tools/verify_device_bounds.py) | Exercise a live CUDA moment kernel and the invalid-launch control. |
| [tools/verify_portable_output.py](../../tools/verify_portable_output.py) | Run the restart calculation and record the hashes of the source, inputs, executable and results. |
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
| [typed_factors.py](../../examples/typed_factors.py) | Compile four experiment variants from two factors in a nested configuration. |
| [variants.py](../../examples/variants.py) | Compare training on two or three rows across two replicate seeds. |
| [workflow_functions.py](../../examples/workflow_functions.py) | CSV preparation and evaluation functions used by the extended examples. |

## Verification suites

Paths here are relative to the [tests directory](../../tests/). The source inventory check is part of the documentation tests.

### Test infrastructure

| File | Responsibility |
| --- | --- |
| [__init__.py](../../tests/__init__.py) | Mark the test package so fixtures and helpers can be imported consistently. |
| [__main__.py](../../tests/__main__.py) | Run a pytest selection on local workers and verify exact coverage. |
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
| [test_historical_metric_signature.py](../../tests/test_historical_metric_signature.py) | Verify historical metric signatures. |
| [test_markdown_math.py](../../tests/test_markdown_math.py) | Exercise the Markdown math rules. |
| [test_api.py](../../tests/test_api.py) | Exercise dispatch and validation of typed Python operations. |
| [test_api_json.py](../../tests/test_api_json.py) | Golden payload tests for the stable API JSON result families. |
| [test_cli.py](../../tests/test_cli.py) | Check command-line parsing and execution through the public CLI. |
| [test_cli_render.py](../../tests/test_cli_render.py) | Check that the CLI can print the address of a saved file from its record alone. |
| [test_config_validation.py](../../tests/test_config_validation.py) | Test project-defined configuration classes and their accepted values. |
| [wheel_smoke.py](../../tests/wheel_smoke.py) | Check both Lean executables, native kernels and certified metric replay in a clean wheel installation. |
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
| [test_lean_replay.py](../../tests/test_lean_replay.py) | Check exact replay coverage, invalid paths and task failures against Lean. |
| [test_workflow_documentation.py](../../tests/test_workflow_documentation.py) | Verify documented release and continuous-integration workflows. |

### Tests for plans, execution and provenance

| File | Responsibility |
| --- | --- |
| [test_authoring.py](../../tests/test_authoring.py) | Test writing experiment specifications and saving run plans. |
| [test_autocast_weight_updates.py](../../tests/test_autocast_weight_updates.py) | Keep updated weights visible throughout worker precision contexts. |
| [test_benchmark_execution.py](../../tests/test_benchmark_execution.py) | Tests for benchmark execution models and the typed API operation. |
| [test_benchmark_selection.py](../../tests/test_benchmark_selection.py) | Check benchmark publication, selection, CLI examples and failure recovery. |
| [test_cloud_execution.py](../../tests/test_cloud_execution.py) | Test recorded Python and Google Compute Engine execution settings. |
| [test_execution_acceptance.py](../../tests/test_execution_acceptance.py) | Test whether the runner saves and publishes execution attempt records. |
| [test_execution_policy_acceptance.py](../../tests/test_execution_policy_acceptance.py) | Exercise execution policies in fresh CPU and optional CUDA processes. |
| [test_execution_policy_controls.py](../../tests/test_execution_policy_controls.py) | Check observed policy controls and reject altered worker readings. |
| [test_execution_signals.py](../../tests/test_execution_signals.py) | Test how the runner records cancellation and preemption after signals. |
| [test_git_proof.py](../../tests/test_git_proof.py) | Check a saved Git proof when the original files and repository are unavailable. |
| [test_inspection.py](../../tests/test_inspection.py) | Tests for deterministic inspection of complete frozen run plans. |
| [test_live_process_startup.py](../../tests/test_live_process_startup.py) | Live hardware acceptance for the process-startup contract. |
| [test_pb10_runtime_regressions.py](../../tests/test_pb10_runtime_regressions.py) | Check lock cleanup, worker environment propagation, grade checks and invocation addresses. |
| [test_preflight.py](../../tests/test_preflight.py) | Tests for complete local-plan preflight and same-run input paths. |
| [test_prior_run_inputs.py](../../tests/test_prior_run_inputs.py) | Verify prior-run artifact pointers created during plan compilation. |
| [test_process_startup.py](../../tests/test_process_startup.py) | Test process startup settings and the recorded random generator state. |
| [test_resume.py](../../tests/test_resume.py) | Runtime tests for exact training-resume state. |
| [test_saved_artifacts.py](../../tests/test_saved_artifacts.py) | Verify artifact selection, reading and reuse across completed runs. |
| [test_run_execution.py](../../tests/test_run_execution.py) | Acceptance test for a complete two-stage trusted-local VIPER run. |
| [test_runtime.py](../../tests/test_runtime.py) | Check how VIPER identifies the active Python environment and reports problems. |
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
| [test_artifact_storage.py](../../tests/test_artifact_storage.py) | Check which files VIPER keeps locally using storage records alone. |
| [test_artifact_validation.py](../../tests/test_artifact_validation.py) | Tests for artifact-loader identities and typed validation outcomes. |
| [test_background_publication.py](../../tests/test_background_publication.py) | Test background publication using saved verification records. |
| [test_cloud_discovery.py](../../tests/test_cloud_discovery.py) | Observe discovery using independent stores and a shared cloud provider. |
| [test_cloud_service.py](../../tests/test_cloud_service.py) | Acceptance tests for provider-neutral ViperCloud dispatch. |
| [test_export.py](../../tests/test_export.py) | Test exporting completed runs and verifying their files offline. |
| [test_external_run.py](../../tests/test_external_run.py) | Check external execution records and their evidence. |
| [test_factor_configs.py](../../tests/test_factor_configs.py) | Verify typed factor validation and execution of the resulting variants. |
| [test_regional_handoff.py](../../tests/test_regional_handoff.py) | Test registration closure, staging proof, throttling and retention. |
| [test_gcp_hf_migration.py](../../tests/test_gcp_hf_migration.py) | Test bounded graph migration and cutover checks. |
| [test_gcs_storage.py](../../tests/test_gcs_storage.py) | Test the Google Cloud Storage adapter against a local substitute for the service. |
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
| [test_bound_measurement.py](../../tests/test_bound_measurement.py) | Run the actual function with the compiled checker and verify which calls produced each record. |
| [test_bound_verification.py](../../tests/test_bound_verification.py) | Test the rules for accepting two measurements, including different numbers and undefined results. |
| [test_diagnostic_imports.py](../../tests/test_diagnostic_imports.py) | Check that starting a worker avoids loading modules used only by its parent process. |
| [test_diagnostic_stage.py](../../tests/test_diagnostic_stage.py) | Run a diagnostic as the last stage of an experiment. |
| [test_diagnostic_visualization.py](../../tests/test_diagnostic_visualization.py) | Check how the SVG displays saved scores, including values at the edges of the scale. |
| [test_entity_resolution.py](../../tests/test_entity_resolution.py) | Read the file of gene programs and check that Lean catches a wrong program ID, row number or weight. |
| [test_journals.py](../../tests/test_journals.py) | Check journal source identity, publication and learned-vector records. |
| [_compiler.py](../../tests/_compiler.py) | Exercise planning, evidence and worker protocols in isolation. |
| [test_array_primitives.py](../../tests/test_array_primitives.py) | Check agreement on aligned arithmetic across array frontends. |
| [test_callable_metrics.py](../../tests/test_callable_metrics.py) | Check that stage metrics bind the declared callable and preserve saved IDs. |
| [test_direct_metric_inputs.py](../../tests/test_direct_metric_inputs.py) | Check direct inputs, file dependencies and frozen metric settings. |
| [test_metric_batch.py](../../tests/test_metric_batch.py) | Check occurrence order and exact values in verified batches. |
| [test_metric_stage_public.py](../../tests/test_metric_stage_public.py) | Run the public training metric workflow in a worker with declared file access. |
| [test_paper.py](../../tests/test_paper.py) | Check paper bindings, exact formatting, TeX inputs and receipt integrity. |
| [test_metric_interface.py](../../tests/test_metric_interface.py) | Check metric declaration, invocation and output contracts. |
| [test_store_records.py](../../tests/test_store_records.py) | Exercise registry access through the public workspace store. |
| [test_metric_provenance.py](../../tests/test_metric_provenance.py) | Reject changed measurement values or owners, mismatched configuration and invalid dependency evidence. |
| [test_portable_metric_api.py](../../tests/test_portable_metric_api.py) | Check gradients, stage entry, saved measurements and rejection of changed plans. |
| [test_portable_routing.py](../../tests/test_portable_routing.py) | Count native entries and effects, check independent typed execution and replay the convention table in Lean. |
| [test_metric_signature.py](../../tests/test_metric_signature.py) | Compare the function’s declared parameters with its saved source and check key order in Lean. |
| [test_portable_cosine.py](../../tests/test_portable_cosine.py) | Reject two identical wrong scores and a correct cosine calculated from the wrong row. |
| [test_portable_expression.py](../../tests/test_portable_expression.py) | Check the formulas that Python builds, saves and reads. Reject reversed columns, unknown operations, repeated positions and invalid fractions. |
| [PortableExamples.lean](../../tests/PortableExamples.lean) | Compare the six formulas from Python with the original Lean definitions. Detect swapped arguments even when the scores agree. |
| [test_portable_device_bounds.py](../../tests/test_portable_device_bounds.py) | Reject invalid device replies and check retry authorization, ownership and final bits. |
| [test_portable_parameters.py](../../tests/test_portable_parameters.py) | Exercise strict validation across repeated parameters. |
| [test_portable_rational_replay.py](../../tests/test_portable_rational_replay.py) | Test v2 worker dispatch, authenticated load and fresh reconstruction. |
| [test_portable_independent_verification.py](../../tests/test_portable_independent_verification.py) | Exercise rounded ties, changed operands, collusion and forged enclosures. |
| [test_portable_columns.py](../../tests/test_portable_columns.py) | Compare prepared arithmetic with exact answers and test strict domains, axes and reuse. |
| [test_portable_vector_planes.py](../../tests/test_portable_vector_planes.py) | Exercise binary64 grid guards, fused reductions and fallback. |
| [test_portable_exact_columns.py](../../tests/test_portable_exact_columns.py) | Check packed integer intermediate results and shifts against independent rational arithmetic. |
| [test_portable_adaptive_precision.py](../../tests/test_portable_adaptive_precision.py) | Check adaptive products, shifts, ratios, exact retries and immutable plans. |
| [test_portable_torch_frontend.py](../../tests/test_portable_torch_frontend.py) | Test symbolic FX capture, eager execution detection, variance and operator order. |
| [test_portable_jax_frontend.py](../../tests/test_portable_jax_frontend.py) | Check closed JAX graphs, reductions, specialization and returned field order. |
| [test_portable_capture.py](../../tests/test_portable_capture.py) | Check source identity, guard order, effect exclusion, repeated operands and changes after planning. |
| [test_portable_correspondence.py](../../tests/test_portable_correspondence.py) | Alter real framework traces after capture and require the Lean checker to reject them. |
| [test_portable_source_validation.py](../../tests/test_portable_source_validation.py) | Check exact cancellation and reject altered operands, options, constants and outputs before dispatch. |
| [test_portable_frontend_parity.py](../../tests/test_portable_frontend_parity.py) | Compare exact fractions, field order, source references and reloaded observations across all three libraries. |
| [test_portable_numpy_frontend.py](../../tests/test_portable_numpy_frontend.py) | Check dispatch, exact worker plans, rounding boundaries and rejection of changed NumPy operations. |
| [test_portable_batch.py](../../tests/test_portable_batch.py) | Check ordered batch replies, incompatible calls and atomic rejection. |
| [test_portable_uses.py](../../tests/test_portable_uses.py) | Rebuild use paths and exercise rejection of missing or moved occurrences. |
| [test_portable_sharing_reference.py](../../tests/test_portable_sharing_reference.py) | Compare shared execution with independently derived values and projections. |
| [test_portable_sharing.py](../../tests/test_portable_sharing.py) | Check collisions, scope boundaries and reconstruction of ordered field outputs. |
| [test_portable_scheduling.py](../../tests/test_portable_scheduling.py) | Check physical node counts, tiling, caller order and late failures. |
| [_sharing_cases.py](../../tests/_sharing_cases.py) | Provide small authenticated inputs for the sharing tests. |
| [test_portable_projection.py](../../tests/test_portable_projection.py) | Check source membership, equal-valued substitutions and projected batch inputs. |
| [test_portable_graph_trace.py](../../tests/test_portable_graph_trace.py) | Reject substituted graphs, visits and worker accounts. |
| [test_portable_metric_reuse.py](../../tests/test_portable_metric_reuse.py) | Read two different fields from one saved observation. |
| [test_portable_result_artifact.py](../../tests/test_portable_result_artifact.py) | Bind metric evidence to successful artifact producers. |
| [test_portable_retention.py](../../tests/test_portable_retention.py) | Check automatic retention, inventory authority and independent replay. |
| [test_portable_sharing_replay.py](../../tests/test_portable_sharing_replay.py) | Check replay of shared graphs against the authorized computation. |
| [test_portable_scientific.py](../../tests/test_portable_scientific.py) | Exercise exact classifications, saved findings and recursive report audits. |
| [test_portable_plan.py](../../tests/test_portable_plan.py) | Reload the plan and both executions in a fresh process. Reject swapped IDs, changed inputs and two matching wrong answers. |
| [test_portable_verification.py](../../tests/test_portable_verification.py) | Send restart separation and squared distance to Lean. Change one output bit at a time and check that Lean rejects each altered report. |
| [test_probe_session.py](../../tests/test_probe_session.py) | Test how Python starts the Lean checker, sends requests and handles bad replies. |

### Tests for test selection

| File | Responsibility |
| [test_impact_graph_build.py](../../tests/test_impact_graph_build.py) | Guard the pinned CodeQL/AST graph-builder boundary. |
| [test_impacted_test_selection.py](../../tests/test_impacted_test_selection.py) | Verify declaration-linked test selection from CodeQL/AST source graphs. |
| [test_test_impact.py](../../tests/test_test_impact.py) | Verify test selection from declaration relationships. |
| [test_unittest_test_selection.py](../../tests/test_unittest_test_selection.py) | Verify the unittest adapter for repository-neutral impact selection. |

## Other tracked source

### Historical plan files and maintenance scripts

The files under [plans](../../plans/) belong to individual change proposals. They preserve the proposed changes separately from the installed package.

| File | Responsibility |
| --- | --- |
| [plans/cloud-offload/CFO-PB-01/add/tests/test_offload.py](../../plans/cloud-offload/CFO-PB-01/add/tests/test_offload.py) | Confirm that uploading a snapshot preserves the identity of the original files. |
| [plans/cloud-offload/CFO-PB-01/replace/src/viper/_cloud.py](../../plans/cloud-offload/CFO-PB-01/replace/src/viper/_cloud.py) | Define provider-neutral cloud publication contracts and shared behavior. |
| [plans/cloud-offload/CFO-PB-01/replace/src/viper/_verification/storage.py](../../plans/cloud-offload/CFO-PB-01/replace/src/viper/_verification/storage.py) | Read stored files and check their byte counts and hashes. |
| [plans/cloud-offload/CFO-PB-01/replace/src/viper/execution/_promotion_compare.py](../../plans/cloud-offload/CFO-PB-01/replace/src/viper/execution/_promotion_compare.py) | Compare the original graph with its additional cloud publication. |
| [plans/cloud-offload/CFO-PB-01/replace/src/viper/execution/_promotion_journal.py](../../plans/cloud-offload/CFO-PB-01/replace/src/viper/execution/_promotion_journal.py) | Save publication progress so an interrupted copy can resume. |
| [plans/cloud-offload/CFO-PB-01/replace/src/viper/storage.py](../../plans/cloud-offload/CFO-PB-01/replace/src/viper/storage.py) | Save and read files through the local Viper store or cloud storage. |
| [plans/cloud-offload/CFO-PB-01/replace/tests/conftest.py](../../plans/cloud-offload/CFO-PB-01/replace/tests/conftest.py) | Classify every test module by validation cost and owned domain. |
| [plans/protocol-consolidation/PC-PB-05/measure_preflight.py](../../plans/protocol-consolidation/PC-PB-05/measure_preflight.py) | Measure a fixed local preflight workload before and after consolidation. |
| [test_script.py](../../test_script.py) | One-off source rewrite. Running this file edits the output model in place. It is outside the test suite. |

## Compiler, registry and ontology additions

| Source | Responsibility |
| --- | --- |
| [delayed_start.py](../../evidence/portable-compiler/W1-PB-05/reader-timeout/delayed_start.py) | Exercise a launch delay longer than the old deadline, using real Lean. |
| [TimedCoordinates.lean](../../evidence/portable-compiler/W1-PB-05/timing/TimedCoordinates.lean) | Define timed coordinates operations for portable evaluation. |
| [probe.py](../../evidence/portable-compiler/W1-PB-05/timing/probe.py) | Implement probe operations. |
| [AuditBilinear.lean](../../evidence/portable-compiler/W1-PB-06/bilinear/mac/AuditBilinear.lean) | Define audit bilinear operations for portable evaluation. |
| [differential.py](../../evidence/portable-compiler/W1-PB-06/compact/differential.py) | Differential checks for the signed product path in an isolated checkout. |
| [measure.py](../../evidence/portable-compiler/W1-PB-06/compact/measure.py) | Compare changing v1 expressions on the same authorized binary32 source. |
| [verify.py](../../evidence/portable-compiler/W1-PB-06/compact/verify.py) | Implement verify operations. |
| [matched.py](../../evidence/portable-compiler/W1-PB-06/packed/matched.py) | Exercise the compact compiler's live worker API with a real tensor and replay. |
| [paired.py](../../evidence/portable-compiler/W1-PB-06/packed/paired.py) | Pair independent compiler runs and verify equality before retaining measurements. |
| [profile_native.py](../../evidence/portable-compiler/W1-PB-06/packed/profile_native.py) | Implement profile native operations. |
| [tile.py](../../evidence/portable-compiler/W1-PB-06/packed/tile.py) | Measure the fixed-work choices, preserving every requested product. |
| [CheckCoordinates.lean](../../lean/CheckCoordinates.lean) | Run the coordinates conformance reader. |
| [CheckExpansions.lean](../../lean/CheckExpansions.lean) | Run the expansions conformance reader. |
| [CheckGeometry.lean](../../lean/CheckGeometry.lean) | Run the geometry conformance reader. |
| [CheckMapping.lean](../../lean/CheckMapping.lean) | Run the mapping conformance reader. |
| [CheckRational.lean](../../lean/CheckRational.lean) | Run the rational conformance reader. |
| [CheckReductions.lean](../../lean/CheckReductions.lean) | Run the reductions conformance reader. |
| [CheckSelection.lean](../../lean/CheckSelection.lean) | Run the selection conformance reader. |
| [CheckSeries.lean](../../lean/CheckSeries.lean) | Run the series conformance reader. |
| [CheckTreeSchema.lean](../../lean/CheckTreeSchema.lean) | Run the tree schema conformance reader. |
| [GenerateLibrary.lean](../../lean/GenerateLibrary.lean) | Export the library declarations for Python generation. |
| [Ontology.lean](../../lean/Ontology.lean) | Prove typed selection, publication, replay and observation laws. |
| [Correspondence.lean](../../lean/Ontology/Correspondence.lean) | Classify each original formal type and relate it to the generated storage schema. |
| [Derived.lean](../../lean/Ontology/Derived.lean) | Prove omission, environment recovery and ordered report resolution. |
| [Inventory.lean](../../lean/Ontology/Inventory.lean) | Check the distinct module, class and field names in the full library. |
| [Library.lean](../../lean/Ontology/Library.lean) | Specify the modules, class layouts, field roles and operations of the Python package. |
| [Mapping.lean](../../lean/Ontology/Mapping.lean) | Prove projection recovery and distinguish declarations across modules. |
| [Minimal.lean](../../lean/Ontology/Minimal.lean) | Derive minimum representations relative to observable queries and exhibit necessary distinctions. |
| [CheckCore.lean](../../lean/CheckCore.lean) | Check the axiom dependencies of the ontology proofs. |
| [Erasure.lean](../../lean/Ontology/Erasure.lean) | Prove that named operations preserve the required consumer observations. |
| [Basis.lean](../../lean/Ontology/Basis.lean) | Supply distinguishing examples for the ontology concepts. |
| [Publication.lean](../../lean/Ontology/Publication.lean) | Check the wire projections of published records. |
| [Operations.lean](../../lean/Ontology/Operations.lean) | Define API signatures and prove which input and result distinctions callers can observe. |
| [Behavior.lean](../../lean/Ontology/Behavior.lean) | Check consumer distinctions and reconstruction laws across the remaining library declarations. |
| [Lifecycle.lean](../../lean/Ontology/Lifecycle.lean) | Check the final 50 field-only sources, their consuming decisions and the data reconstructed after consolidation. |
| [Computation.lean](../../lean/Ontology/Computation.lean) | Recover plan selections, checked rewrites, padded placements, worker observations and kernel layouts. |
| [Expressions.lean](../../lean/Ontology/Expressions.lean) | Derive operator layouts and check ordered source binding, shared graph reconstruction and consumer evidence. |
| [Storage.lean](../../lean/Ontology/Storage.lean) | Check authenticated selection, exact relocation, substitution rejection and storage reductions. |
| [Runtime.lean](../../lean/Ontology/Runtime.lean) | Check which runtime decisions require independent information and which records can be erased. |
| [Passive.lean](../../lean/Ontology/Passive.lean) | Verify every audited layout against the Python declarations emitted by Lean. |
| [Reduction.lean](../../lean/Ontology/Reduction.lean) | Check total coverage, unique rules and removal of superseded classes. |
| [Relations.lean](../../lean/Ontology/Relations.lean) | Define registry and catalog relations and certify their names. |
| [Replay.lean](../../lean/Ontology/Replay.lean) | Bind an ordered binary64 result to its issued reference and verified worker traces. |
| [Wire.lean](../../lean/Ontology/Wire.lean) | Define the record vocabulary and check publication and field order. |
| [Accumulation.lean](../../lean/Portable/Certification/Accumulation.lean) | Prove the accumulation laws used in portable evaluation. |
| [Adaptive.lean](../../lean/Portable/Certification/Adaptive.lean) | Prove the adaptive laws used in portable evaluation. |
| [Bank.lean](../../lean/Portable/Certification/Bank.lean) | Prove the bank laws used in portable evaluation. |
| [Bilinear.lean](../../lean/Portable/Certification/Bilinear.lean) | Prove the bilinear laws used in portable evaluation. |
| [Compact.lean](../../lean/Portable/Certification/Compact.lean) | Prove the compact laws used in portable evaluation. |
| [Coordinates.lean](../../lean/Portable/Certification/Coordinates.lean) | Prove the coordinates laws used in portable evaluation. |
| [Arithmetic.lean](../../lean/Portable/Certification/Arithmetic.lean) | Bind signed enclosures, retry decisions and worker reports to the original v1 request. |
| [OutputCheck.lean](../../lean/Portable/Certification/OutputCheck.lean) | Check ordered v2 outputs against the expanded rational expression at either binary width. |
| [PlanReplay.lean](../../lean/Portable/Certification/PlanReplay.lean) | Rebuild the resident alternatives, operations, prices and first minimum from source nodes. |
| [WorkerReplay.lean](../../lean/Portable/Certification/WorkerReplay.lean) | Derive every v2 path, edge and scoped visit from the original expression before accepting a worker pair. |
| [Planning.lean](../../lean/Portable/Certification/Planning.lean) | Prove legal plan composition and deterministic minimum selection. |
| [RationalReplay.lean](../../lean/Portable/Certification/RationalReplay.lean) | Prove exact v2 replay and preservation of individual uses. |
| [Cost.lean](../../lean/Portable/Certification/Cost.lean) | Prove the cost laws used in portable evaluation. |
| [Direct.lean](../../lean/Portable/Certification/Direct.lean) | Prove the direct laws used in portable evaluation. |
| [Energy.lean](../../lean/Portable/Certification/Energy.lean) | Prove the energy laws used in portable evaluation. |
| [Expansions.lean](../../lean/Portable/Certification/Expansions.lean) | Prove the expansions laws used in portable evaluation. |
| [Geometry.lean](../../lean/Portable/Certification/Geometry.lean) | Prove the geometry laws used in portable evaluation. |
| [GeometryDecoder.lean](../../lean/Portable/Certification/GeometryDecoder.lean) | Prove the geometry decoder laws used in portable evaluation. |
| [Gram.lean](../../lean/Portable/Certification/Gram.lean) | Prove the gram laws used in portable evaluation. |
| [Mapping.lean](../../lean/Portable/Certification/Mapping.lean) | Prove the mapping laws used in portable evaluation. |
| [Moments.lean](../../lean/Portable/Certification/Moments.lean) | Prove the moments laws used in portable evaluation. |
| [PackedDiagnostic.lean](../../lean/Portable/Certification/PackedDiagnostic.lean) | Prove the packed diagnostic laws used in portable evaluation. |
| [Prepared.lean](../../lean/Portable/Certification/Prepared.lean) | Prove the prepared laws used in portable evaluation. |
| [Radix.lean](../../lean/Portable/Certification/Radix.lean) | Prove the radix laws used in portable evaluation. |
| [Rational.lean](../../lean/Portable/Certification/Rational.lean) | Prove the rational laws used in portable evaluation. |
| [Reductions.lean](../../lean/Portable/Certification/Reductions.lean) | Prove the reductions laws used in portable evaluation. |
| [Resident.lean](../../lean/Portable/Certification/Resident.lean) | Prove the resident laws used in portable evaluation. |
| [Reuse.lean](../../lean/Portable/Certification/Reuse.lean) | Prove the reuse laws used in portable evaluation. |
| [ScalarInputs.lean](../../lean/Portable/Certification/ScalarInputs.lean) | Prove the scalar inputs laws used in portable evaluation. |
| [Selection.lean](../../lean/Portable/Certification/Selection.lean) | Prove the selection laws used in portable evaluation. |
| [SeriesDecoder.lean](../../lean/Portable/Certification/SeriesDecoder.lean) | Prove the series decoder laws used in portable evaluation. |
| [SparseResidual.lean](../../lean/Portable/Certification/SparseResidual.lean) | Prove the sparse residual laws used in portable evaluation. |
| [Statistics.lean](../../lean/Portable/Certification/Statistics.lean) | Prove the statistics laws used in portable evaluation. |
| [Versioned.lean](../../lean/Portable/Certification/Versioned.lean) | Prove the versioned laws used in portable evaluation. |
| [Wide.lean](../../lean/Portable/Certification/Wide.lean) | Prove the wide laws used in portable evaluation. |
| [Coordinates.lean](../../lean/Portable/Coordinates.lean) | Define coordinates operations for portable evaluation. |
| [ExpressionTree.lean](../../lean/Portable/ExpressionTree.lean) | Define expression tree operations for portable evaluation. |
| [Geometry.lean](../../lean/Portable/Geometry.lean) | Define geometry operations for portable evaluation. |
| [GeometryDecoder.lean](../../lean/Portable/GeometryDecoder.lean) | Define geometry decoder operations for portable evaluation. |
| [Mapping.lean](../../lean/Portable/Mapping.lean) | Prove projection recovery and distinguish declarations across modules. |
| [Rational.lean](../../lean/Portable/Rational.lean) | Define rational operations for portable evaluation. |
| [RationalDecoder.lean](../../lean/Portable/RationalDecoder.lean) | Define rational decoder operations for portable evaluation. |
| [Reductions.lean](../../lean/Portable/Reductions.lean) | Define reductions operations for portable evaluation. |
| [Selection.lean](../../lean/Portable/Selection.lean) | Define selection operations for portable evaluation. |
| [SeriesDecoder.lean](../../lean/Portable/SeriesDecoder.lean) | Define series decoder operations for portable evaluation. |
| [Statistics.lean](../../lean/Portable/Statistics.lean) | Define statistics operations for portable evaluation. |
| [CheckRational.lean](../../plans/portable-compiler/W1-PB-05/add/CheckRational.lean) | Run the rational conformance reader. |
| [_diagnostic_history.py](../../src/viper/_diagnostic_history.py) | Project an authenticated diagnostic file onto one sealed, ordered history. |
| [_measurement.py](../../src/viper/_measurement.py) | Project a verified native stream once, before any consumer filters its rows. |
| [_ontology.py](../../src/viper/_ontology.py) | Generated by tools/generate_lean_models.py from Ontology.Wire. |
| [_packed_diagnostics.py](../../src/viper/_packed_diagnostics.py) | Packed exact diagnostic arithmetic and scoped reuse for admitted inputs. |
| [_portable_bank.py](../../src/viper/_portable_bank.py) | Authenticate complete groups from a checked source using a detached Merkle root. |
| [_portable_energy.py](../../src/viper/_portable_energy.py) | Prepare exact sums of squares for integer operands of any shape. |
| [_portable_gram.py](../../src/viper/_portable_gram.py) | Prepare exact CPU Gram evaluations for authenticated direct dot requests. |
| [_portable_planning.py](../../src/viper/_portable_planning.py) | Build one-dot alternatives inside an authenticated, shared v1 graph. |
| [_portable_prepared.py](../../src/viper/_portable_prepared.py) | Prepare one authenticated v1 scalar for repeated exact CPU arithmetic. |
| [_portable_radix.py](../../src/viper/_portable_radix.py) | Choose an exact ordered dot kernel after admission. |
| [_portable_resident.py](../../src/viper/_portable_resident.py) | Bind changing v1 fields to private exact rows for one worker authorization. |
| [_portable_reuse.py](../../src/viper/_portable_reuse.py) | Bind exact CPU work to the lifetime of one authenticated worker request. |
| [_portable_scalar_inputs.py](../../src/viper/_portable_scalar_inputs.py) | Resolve scalar inputs from the approved plan before any arithmetic. |
| [_portable_tree.py](../../src/viper/_portable_tree.py) | Generated by tools/generate_lean_models.py from Portable.Rational.Tree.Layer. |
| [_portable_wide.py](../../src/viper/_portable_wide.py) | Plan exact CPU dot products from integer operand bounds. |
| [_projections.py](../../src/viper/_projections.py) | Generated from the Lean library and relation declarations. |
| [ontology.py](../../src/viper/ontology.py) | Register immutable owners and resolve their ordered selections. |
| [test_packed_diagnostics.py](../../tests/test_packed_diagnostics.py) | Differential and lifetime tests for generic packed operations. |
| [test_portable_bank.py](../../tests/test_portable_bank.py) | Exercise detached complete-group proofs against the production source scan. |
| [test_portable_compact.py](../../tests/test_portable_compact.py) | Check compilation against exact Python operands and the authorized evaluator. |
| [test_portable_coordinates.py](../../tests/test_portable_coordinates.py) | Check strict named tabulation and exact coordinate reads. |
| [test_portable_gram.py](../../tests/test_portable_gram.py) | Check exact Gram lowering, strict admission, ordering and integer overflow. |
| [test_portable_planning.py](../../tests/test_portable_planning.py) | Check exact factor discovery on resolved graph nodes before cost selection. |
| [test_portable_prepared.py](../../tests/test_portable_prepared.py) | Compare prepared arithmetic with the original exact v1 evaluator. |
| [test_portable_radix.py](../../tests/test_portable_radix.py) | Independent oracle, eligibility, fallback, graph and native correspondence. |
| [test_portable_rational.py](../../tests/test_portable_rational.py) | Compare the generated scalar model with Lean and an independent Fraction oracle. |
| [test_portable_reductions.py](../../tests/test_portable_reductions.py) | Check exact reductions, mapping and statistics against Python fractions. |
| [test_portable_resident.py](../../tests/test_portable_resident.py) | Check exact field changes, isolation and source reuse inside a resident worker. |
| [test_portable_reuse.py](../../tests/test_portable_reuse.py) | Check scoped reuse, authenticating the complete request before any dispatch. |
| [test_portable_ontology_routing.py](../../tests/test_portable_ontology_routing.py) | Test bindings at issuance, start, publication and authenticated reload. |
| [test_portable_scalar_inputs.py](../../tests/test_portable_scalar_inputs.py) | Check the complete source-to-scalar path with real NPZ data and Lean. |
| [test_portable_selection.py](../../tests/test_portable_selection.py) | Compare ordered selection and local reads with exact Python observations. |
| [test_portable_tree.py](../../tests/test_portable_tree.py) | Exercise recursive v2 formulas against the compiled artifact checker. |
| [generate_library.py](../../tools/generate_library.py) | Link Lean declarations with Python operations and check the checked-in package. |

## Retained precision experiments

| File | Responsibility |
| --- | --- |
| [PackedFit.lean](../../benchmarks/packed-fit/PackedFit.lean) | Check the packed fit benchmark. |
| [benchmark.py](../../benchmarks/packed-fit/benchmark.py) | Run and measure packed fit evaluation. |
| [check.py](../../evidence/portable-compiler/array-precision-20261217/check.py) | Compare compiler hashes and bitwise results to retained runs. |
| [summarize.py](../../evidence/portable-compiler/array-precision-20261217/summarize.py) | Aggregate paired sessions and separate first and warm calls. |
| [audit.py](../../evidence/portable-compiler/array-precision-20261217/suite/audit.py) | Check results with the independent integer oracle. |
| [bench.py](../../evidence/portable-compiler/array-precision-20261217/suite/bench.py) | Time matched array operations. |
| [cases.py](../../evidence/portable-compiler/array-precision-20261217/suite/cases.py) | Generate expressions and matched-width NumPy controls. |
| [compare.py](../../evidence/portable-compiler/array-precision-20261217/suite/compare.py) | Compare two isolated compiler exports on a shared seed. |
| [replay.py](../../evidence/verified-fp32-20261217/replay.py) | Reproduce a paired binary32 comparison on two source exports. |
| [summarize.py](../../evidence/verified-fp32-20261217/summarize.py) | Verify retained binary32 timings and aggregate their medians. |
