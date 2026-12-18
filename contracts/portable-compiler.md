# Portable metric compiler

> **December 17 developer preview amendment to VR-ENTRY.** The current authoring
> API uses direct function parameters and callable stage keys. VIPER infers
> lifecycle from a function or a StatefulMetric subclass. Explicit mode, string
> lookup and injected metric context are rejected. This supersedes the legacy
> context clause below for this preview. Existing acceptance evidence describes
> the revision that produced it. The new entry path has its own test results.


## 1. Status

The owner approved compiler revision `e5bc4457`. [Commit evidence](../evidence/portable-compiler/owner-acceptance/README.md) records the original PB-01 acceptance and the owner’s override for PB-02 through PB-04. Work resumes at PB-05.

`execution_mode = "formal"`

[Typed requirements](portable-compiler.toml) · [Checklist](../checklists/portable-compiler.md) · [GPU headings and baseline obligations](portable-gpu.md) · [Existing metric contract](portable-metrics.md)

| ID | Implementation obligation | Lean target | Verifiers |
|---|---|---|---|
| <a id="gpu-01"></a><nobr><code>GPU-01</code></nobr> | Define the batch result | [`Portable.Certification.Batch.batch_acceptance_iff`](#lean-certification) | VR-BATCH |
| <a id="proj-01"></a><nobr><code>PROJ-01</code></nobr> | Authenticate source selections | [`Portable.Certification.Projection.projection_preserves_occurrences`](#lean-certification) | VR-MAP |
| <a id="cse-01"></a><nobr><code>CSE-01</code></nobr> | Keep every original use | [`Portable.Certification.Sharing.uses_preserved`](#lean-certification) | VR-USE |
| <a id="cse-02"></a><nobr><code>CSE-02</code></nobr> | Share across argument roles | [`Portable.Certification.Sharing.interning_iff`](#lean-certification) | VR-KEY |
| <a id="cse-03"></a><nobr><code>CSE-03</code></nobr> | Recover the original requests | [`Portable.Certification.Sharing.expansion_preserves_request`](#lean-certification) | VR-GRAPH |
| <a id="cse-04"></a><nobr><code>CSE-04</code></nobr> | Find shared work before batching | [`Portable.Certification.Sharing.discovery_precedes_partition`](#lean-certification) | VR-ORDER |
| <a id="gpu-02"></a><nobr><code>GPU-02</code></nobr> | Preserve meaning under scheduling and reuse | [`Portable.Certification.Batch.schedule_preserves_batch`](#lean-certification) | VR-TILE |
| <a id="gpu-03"></a><nobr><code>GPU-03</code></nobr> | Derive legal plans from typed expressions and select by cost | [`Portable.Certification.Planning.selected_plan_correct`](#lean-certification) | VR-PLAN |
| <a id="cse-05"></a><nobr><code>CSE-05</code></nobr> | Isolate workers, authenticate loads and audit results | [`Portable.Certification.Sharing.isolated_replay`](#lean-certification) | VR-REPLAY |
| <a id="rat-01"></a><nobr><code>RAT-01</code></nobr> | Extend exact scalar arithmetic | [`Portable.Certification.Rational.versioned_scalar_semantics`](#lean-certification) | VR-SCALAR |
| <a id="rat-02"></a><nobr><code>RAT-02</code></nobr> | Define collections and derived operations | [`Portable.Certification.Rational.collection_expansions`](#lean-certification) | VR-DERIVE |
| <a id="rat-03"></a><nobr><code>RAT-03</code></nobr> | Verify the extension end to end | [`Portable.Certification.Rational.version_two_replay`](#lean-certification) | VR-V2 |
| <a id="gpu-04"></a><nobr><code>GPU-04</code></nobr> | Execute and reconstruct GPU proposals | [`Portable.Certification.Device.optimization_controls`](#lean-certification) | VR-PACK, VR-FUSE, VR-MEM, VR-GRAM |
| <a id="gpu-05"></a><nobr><code>GPU-05</code></nobr> | Certify accelerated arithmetic | [`Portable.Certification.Arithmetic.accelerated_arithmetic_correct`](#lean-certification) | VR-WIDE, VR-FAST |
| <a id="gpu-06"></a><nobr><code>GPU-06</code></nobr> | Establish parity and measure cost | [`Portable.Certification.Device.parity_cost_complete`](#lean-certification) | VR-COST |
| <a id="api-01"></a><nobr><code>API-01</code></nobr> | Keep the managed workflow | [`Portable.Certification.Interface.ordinary_entry_preserved`](#lean-certification) | VR-ENTRY |
| <a id="api-02"></a><nobr><code>API-02</code></nobr> | Offer optional standalone inspection and evaluation | [`Portable.Certification.Interface.standalone_matches_managed`](#lean-certification) | VR-TOOLS |
| <a id="fe-01"></a><nobr><code>FE-01</code></nobr> | Bind capture to the source | [`Portable.Certification.Translation.admission_before_capture`](#lean-certification) | VR-CAPTURE |
| <a id="fe-02"></a><nobr><code>FE-02</code></nobr> | Capture PyTorch | [`Portable.Certification.Translation.fx_translation_correct`](#lean-certification) | VR-TORCH |
| <a id="fe-03"></a><nobr><code>FE-03</code></nobr> | Capture NumPy | [`Portable.Certification.Translation.numpy_translation_correct`](#lean-certification) | VR-NUMPY |
| <a id="fe-04"></a><nobr><code>FE-04</code></nobr> | Capture JAX | [`Portable.Certification.Translation.jax_translation_correct`](#lean-certification) | VR-JAX |
| <a id="fe-05"></a><nobr><code>FE-05</code></nobr> | Prove and test common meaning | [`Portable.Certification.Translation.frontend_agreement`](#lean-certification) | VR-PARITY |
| <a id="route-01"></a><nobr><code>ROUTE-01</code></nobr> | Run unsupported formulas natively | [`Portable.Certification.Routing.native_once`](#lean-certification) | VR-NATIVE |
| <a id="route-02"></a><nobr><code>ROUTE-02</code></nobr> | Separate unsupported code from failed checks | [`Portable.Certification.Routing.no_downgrade`](#lean-certification) | VR-STOP |
| <a id="route-03"></a><nobr><code>ROUTE-03</code></nobr> | Expose the numerical guarantee | [`Portable.Certification.Routing.observation_history_preserved`](#lean-certification) | VR-STATUS |
| <a id="be-01"></a><nobr><code>BE-01</code></nobr> | Use one backend contract | [`Portable.Certification.Planning.backend_reconstructs_request`](#lean-certification) | VR-DEVICE |
| <a id="api-03"></a><nobr><code>API-03</code></nobr> | Close the end-to-end authoring contract | [`Portable.Certification.Interface.measured_execution_boundary`](#lean-certification) | VR-ADOPTION |
| <a id="fe-06"></a><nobr><code>FE-06</code></nobr> | Check each translation against the bound source | [`Portable.Certification.Translation.source_equivalence`](#lean-certification) | VR-SOURCE |
| <a id="be-02"></a><nobr><code>BE-02</code></nobr> | Identify and test the executed CUDA binaries | [`Portable.Certification.Device.dispatch_identified`](#lean-certification) | VR-BINARY |
| <a id="cert-01"></a><nobr><code>CERT-01</code></nobr> | Verify the shared calculation independently | [`Portable.Certification.Arithmetic.independent_acceptance_iff`](#lean-certification) | VR-INDEPENDENT |
| <a id="perf-01"></a><nobr><code>PERF-01</code></nobr> | Freeze the correct first build and every comparator | [`Portable.Certification.Performance.matrix_frozen`](#lean-certification) | VR-MATRIX |
| <a id="opt-01"></a><nobr><code>OPT-01</code></nobr> | Profile startup and orchestration | [`Portable.Certification.Performance.host_round_valid`](#lean-certification) | VR-HOST |
| <a id="opt-02"></a><nobr><code>OPT-02</code></nobr> | Measure sharing and scheduling | [`Portable.Certification.Performance.sharing_round_valid`](#lean-certification) | VR-GRAPH-COST |
| <a id="opt-03"></a><nobr><code>OPT-03</code></nobr> | Profile the CUDA implementation | [`Portable.Certification.Performance.device_round_valid`](#lean-certification) | VR-TUNE-DEVICE |
| <a id="opt-04"></a><nobr><code>OPT-04</code></nobr> | Optimize independent verification and reprofile the study | [`Portable.Certification.Performance.verification_round_valid`](#lean-certification) | VR-VERIFY-COST |
| <a id="perf-02"></a><nobr><code>PERF-02</code></nobr> | Beat the verified cosine service and the full checker | [`Portable.Certification.Performance.incumbent_win_iff`](#lean-certification) | VR-INCUMBENT |
| <a id="perf-03"></a><nobr><code>PERF-03</code></nobr> | Beat each applicable native library independently | [`Portable.Certification.Performance.native_wins_iff`](#lean-certification) | VR-LIBRARIES |

This package extends the six GPU headings at VIPER revision `41198de`.
It preserves the baseline obligations while making the five optimizations
independently observable. The original relaxed records remain historical
references. Only this new package and its scope use the formal checklist.
The implementation blocks and their test symbols below describe future
work. No implementation plan, gate receipt or approval is implied.

The [compiler decisions and speed requirements](../docs/explanation/portable-compiler-decisions.md) govern source admission, device binaries, independent checking and measured performance. Their gates apply to the existing six GPU obligations. Review these additions before freeze.

## 2. Claim

### The promise to the author

The [measurement boundary](../docs/explanation/portable-compiler-api.md#does-viper-run-my-code-twice) is mandatory. VR-TORCH distinguishes symbolic execution from tensor arithmetic. VR-ADOPTION checks real measurements and ordinary training on the same decorated function. A verified measurement must never evaluate the original metric eagerly on real tensors as a hidden reference. Track graph execution outside capture as well. Each numerical operation must belong to the authorized execution, verification or recovery plan.

Keep ordinary PyTorch, NumPy and JAX metric bodies. Use `@metric`, `measure`, the existing stage and `execution.run`. Offer `portable.compile` for optional inspection and `portable.evaluate` for standalone execution. Direct Python calls retain the original behavior. The [API specification](../docs/explanation/portable-compiler-api.md) defines the normative examples, allowed routes, adapters, records and backend behavior for API-01–03, FE-01–05, ROUTE-01–03 and BE-01.

For a managed call, check the declaration and every asserted binding. If the complete function is supported and authenticated, certify it automatically. Every accepted implementation must produce identical binary64 fields for the same expression, inputs and numerical policy. If valid code exceeds the supported language or lacks optional input evidence, run the entire original function under its original lifecycle. Return the native value and reason. A failed check stays a failure. Never silently lower the guarantee during execution.

### The promise for certified calls

The graph, exact arithmetic, dual-worker and device requirements below govern the portable route. Native calls preserve the existing lifecycle, validation and provenance. They carry no verified arithmetic claim.

VIPER may calculate a repeated expression once inside an authorized worker
only when it can verify every original use and return exactly the results
that separate evaluation of the original requests would produce.

For a workload W, retain its requests, their caller order and the declared
boundaries at which a failure rejects a group. A worker builds a graph G
and a map U relating original occurrences to nodes. Require both identities.

1. Before algebraic rewriting, expanding G through U must reconstruct every
   bound expression in W, including its repeated operands, roles and fields.
2. Every permitted execution of G, including subsequent proved rewrites,
   must produce the same exact named results or failures as W. After encoding,
   each field must have the same binary64 bits, owner, position and address.

The first identity prevents a swapped input from passing when its value
happens to match. The second prevents a result from changing when the
hardware or schedule changes.

## Current gap

An equivalent output establishes the value of a calculation. It leaves the source of the plan unknown. A hand-written request dispatcher could satisfy the previous examples without learning to factor a single subexpression. The missing link is a checked derivation from the original graph to the executed roots.

### Current v4.1 guarantee

The existing [one-dot and multi-output examples](../lean/Portable/Optimization.lean) prove particular implementations against explicit requests. A direct template match could pass the earlier rule. This diagram illustrates the gap in the guarantee.

![A specialized implementation and an independent reference can agree without a derivation](../docs/explanation/automatic-derivation/baseline.svg)

### Proposed change

Derive alternatives from the typed graph. Check the proof for every step and include the reference. The optimizer ranks only legal candidates.

![General rules generate alternatives that pass a proof check before ranking](../docs/explanation/automatic-derivation/proposed.svg)

### Integrated design

Each worker runs the same rules independently within its own scope. The parent and the fresh reader reconstruct the original semantics independently. Only immutable rule definitions cross worker boundaries.

![Two isolated worker traces checked against authenticated original uses](../docs/explanation/automatic-derivation/combined.svg)

## 3. Models

### Automatic derivation

VIPER owns typed expressions, general rules, the search and selection policy, execution and checking. Applications own metric definitions, named diagnostic requests and interpretation. The acceptance suite supplies the example expressions. A whole-metric template, an identifier lookup or a catalog of expected outputs cannot grant a rewrite.

| Proposed element | Meaning | Owner |
|---|---|---|
| Original request | Typed operator DAG with immutable bindings, all ordered roots, occurrence paths and validation obligations | CSE-01 through CSE-04 |
| Rule | A typed pattern over arbitrary subexpressions, independently proved preconditions and a semantics-preserving replacement | GPU-03 |
| Candidate | A complete derivation and output mapping for the original request, including a zero-step reference | GPU-03 |
| Selection | A legal candidate, its cost and a recorded tie decision or forced choice | GPU-03 |
| Checked trace | Actual worker operations, their node mapping and verdicts tied to the original scope | CSE-05, GPU-03 and RAT-03 |

### The frontend and backend boundary

A frontend checks admissible source against operations captured through PyTorch FX, NumPy dispatch or JAX Jaxpr. The backend receives one typed request and verified bindings. Each frontend must preserve data types, options, constants, shape guards, every use and ordered result names. The planner derives legal alternatives before pricing them. The backend executes the selected alternative under its checked guards. Execution traces are evidence for checking a result. They cannot establish the meaning of arbitrary Python.

### The request

Retain the [portable plan](../src/viper/_portable_plan.py), including its
version, rounding policy, trusted source, inventory, checker, ordered fields
and argument assignments. Keep the caller's original authorization and
record the full ordered list of calls separately. A workload is the finite
list authorized together for one owner. Existing single-plan authorization
permits sharing only within that plan. Combining independently authorized
requests into a new workload requires explicit authorization covering them all. An execution belongs to one worker
purpose. A device batch is a compatible subset of calls selected later. Preserve the
original logical batch ID for failure propagation across physical partitions.

### The computation graph

A node describes a value that one or more operations depend on. For example,
let M be the mean of two verified rows. In the first request, M is the
right input to a dot product. In the second, it is the left input.

```mermaid
flowchart TD
    A["Vector u"] --> P["dot(u, M)"]
    M["Mean M"] -->|right| P
    M -->|left| Q["dot(M, v)"]
    B["Vector v"] --> Q
```

Within a single worker and authorization, compare the following data.

| Object | Required identity or contents |
|---|---|
| Source value | Producer, inventory and artifact identities, interpretation version, source key, original ordered coordinates and member locations, type and authenticated input bits. Include the assignment identity for a tensor selection. |
| Constant | Type and canonical exact value under the declared language version. |
| Operation | Operation, type, dimensions and ordered labels, schema and numeric policy, exact parameters and ordered child identities, including repeated children. Resolve bound variables in their own environment. |
| Original use | Owner, workload, execution and purpose, caller position and ordinal, field name and position, operand path, requested role and member position, verified source reference and node ID. |
| Requested result | Original address, field occurrence, root node and any proof connecting that root to an alternative calculation. |

A digest can locate candidates. Compare their complete structures after a hit.
Keep a consuming role on each use. If the role determines a selection, unit,
transformation or other meaning, resolve that effect into the node identity
first. Two rows with identical bytes and different keys remain distinct.
Swapping the children of a dot product requires a proof of equivalence.
Reusing the same child twice in `dot(d,d)` requires two ordered edges.

## 4. Execution

Finalize the route when the arguments are bound. Never probe an effectful function by executing it twice. For native calls invoke the original function with the original arguments, record the reason and preserve ordinary errors. For portable calls follow the steps below.

1. Check the trusted request and every binding, including a second role
   that resolves to a previously seen row. Validate membership against the
   source. A name or a local row number alone cannot establish identity.
2. In each worker, walk every field and operand occurrence. Build a directed
   acyclic graph across the whole authorized workload. Give structurally
   identical pure calculations one logical node and attach every use.
3. Verify reconstruction. For any rewrite, retain the original use map
   and a checked derivation of all replacement roots. Enumerate alternatives
   under a declared rule set and finite search budget. Include the original
   reference, rediscover shared nodes across roots and verify each alternative
   before ranking. Match the complete request when binding a chosen plan.
   Discover sharing before any partition.
4. Schedule compatible calls. Preserve GPU-01's matching formula, constants,
   column order, fields and within-call member positions. A remapped input
   needs a checked proof that every local position retrieves its original
   occurrence. Equal group sizes alone never establish this. Keep different
   calls in separate batches when that proof is unavailable.
5. Execute one copy of each shared calculation in the resident test.
   Record evictions, retries and any additional executions. Every use must
   receive the exact value or a separately certified result under the same
   numerical rules. A rounded output cannot stand in for an exact intermediate.
6. Restore caller order independently of the device schedule. Reject the
   whole affected batch if a required call fails. Propagate a failed shared
   dependency to every consuming batch. Never use a failed node as a number.
   Neither scheduling nor retries may weaken an existing atomicity guarantee.
7. The two [diagnostic processes](../src/viper/_portable_execution.py)
   authenticate, plan and execute independently. Neither may consume the
   other's graph, cached numerical values, device buffers or certificates.
   The parent checks both accounts against the original request. Reload in
   a fresh process must repeat the independent check.

### Two separate controls

| Question | Decision | Required control |
|---|---|---|
| Can a result be reused? | Compare the full calculation and its authenticated operands. | Force CSE on and off across the same two batches. Count actual work. |
| Can calls run together? | Check batch compatibility and the mapping back to each call. | Force compatible calls together and apart while retaining independent answers. |

Expose automatic, forced and disabled modes for sharing, batching, fusion,
device memory reuse and dense multiplication. Hold all other applicable
choices fixed for a single-factor comparison. A forced mode fails its test
when the trace shows that it did not run. A hardware limitation must remain
visible even if a correct CPU answer is available.

### Rewrite and selection obligations

1. Validate original inputs first. Keep source identities, ordered axes, shapes, versions, numeric domains, occurrence multiplicities and batch boundaries. Preserve the prescribed first failure even when arithmetic disappears.
2. Apply independently proved rules for structural sharing, factoring by distributivity, bilinearity in either dot operand, exact constant folding and elimination of unused arithmetic. Prove sharing across several requested roots. A removed calculation still owes its domain checks. For example, zero times a quotient still requires a valid denominator.
3. Compose the proofs from the original graph to every replacement root. Each proof covers exact values and signs, rejection, and one final rounding per output. Prove that consistent renaming preserves the set of legal arithmetic plans up to correspondingly renamed output maps. This equivalence never authorizes reuse across scopes.
4. Compute each candidate's cost for the complete graph. Count shared work once per materialization and price any recomputation. Fix the candidate set before consulting costs. Choose a minimum over the finite legal set with a documented deterministic tie rule. Changing hardware prices can change the winner. It must preserve legality. Make legal alternatives forceable for verification.
5. A changed role, constant, column, field or order invalidates the previous request binding. Authenticate and derive again. A valid request always has the exact reference route. Reject an invalid request, forged trace or invalid forced plan. A verification failure stays a failure.

## 5. Persisted evidence

For each optimized execution retain the original request digest, ordered output map, rule and theorem identities, substitutions, discharged guards, before and after nodes, search bounds, candidate costs, tie policy, selected identifier and actual worker operations. Bind these to each worker's trace. The parent and fresh reader replay the derivation against original evidence, recompute the cost decision and compare with canonical outputs. A shared answer or a digest alone cannot establish correctness. Keep older evidence readable under its original version and label its scope.

For every route retain the plan, reason, actual implementation, numerical policy and result status specified in the [API record table](../docs/explanation/portable-compiler-api.md#4-what-survives-a-saved-run). Reject status upgrades on replay.

For portable calls keep the trusted plan and the existing [execution record](../src/viper/_portable_execution.py)
readable. For the new record version, each worker writes an ordered trace.
The parent binds the trace's digest to the worker's execution, owner, purpose,
plan, checker and original source identities before publication. Retain the
trace with the owning diagnostic record or as a digest-addressed sidecar in
the same authorized store. No mutable path alone establishes identity.

| Proposed trace entry | Required data | Reader |
|---|---|---|
| Logical graph | Version, ordered typed node table, ordered child IDs and source references, roots, complete use mapping and rewrite evidence | Parent and reload checker independently reconstruct the expected uses. |
| Schedule | Ordered original call IDs, batch and tile assignments, local-to-source index maps, padding and output permutation | Checker verifies complete coverage and original order. |
| Execution | Worker identity, forced or automatic choices, actual node executions, transfers, residency, evictions, kernel launches, certificates, fallbacks and errors | Verifier checks each result. Benchmarks compare observed paths with controls. |

Use nonnegative integer offsets and IDs within a trace, nonempty names for
fields, ordered lists for occurrences and immutable file identities for
external objects. Logical node IDs are local to a graph. Check equivalence
by reconstruction even if workers number their nodes differently. Protect
source rows and private traces in the application store.

Keep a small run manifest in `evidence/portable-compiler/<step>/<run-id>/`
with the tested commits, toolchain and checker digests, exact commands,
environment, device, input identities, statuses and references to outputs.
Give each attempt its own identity. Keep large outputs in versioned storage.

## 6. Verification

The [declarations](portable-compiler.toml) identify one success case and
one or more counterexamples per rule. All named new test functions are
planned. A test name, a matching worker pair or an unexecuted theorem cannot
close a requirement. Audit the Lean theorems, exercise the compiled boundary
and verify each original record on reload.

| Boundary | Required observation |
|---|---|
| API and routing | Observe real calls from every framework. Check mixed runs through reload. Require original native execution for unsupported metrics and zero native retries after a failed verification. |
| Source selection | Reject untrusted projections before graph construction. |
| Graph | Expand all field roots into the original ordered expressions. Compare every member, operand role and use. |
| Optimization | Prove exact equality including rejection, then compare encoded results. |
| Runtime | Observe actual executions and enforce the selected route. Distinguish insufficient hardware, invalid evidence and recoverable numerical ambiguity. |
| Release of a record | Reject a malformed or falsified worker record with `VerificationError` before publication or on reload, even when both reports agree. |

For each rejection use the earliest failing boundary. Check the authorization
and source projection first, then use records, then node and graph integrity,
then scheduling, dispatch, numerical evidence and reload. If later records
also differ, report the first violated rule.

The proposed verification boundary raises `VerificationError` containing
the relevant rule ID when a tampered record violates that rule. Each planned
negative test must check its expected rule and verify that no result was
published. Type-invalid user expressions can fail earlier at decode. A forced
device path that did not execute fails the evidence check for that path.

<a id="lean-certification"></a>

### Lean certification for every requirement

The table in section 1 links each requirement to its Lean 4.37.0 target. Find the same name under **Verification rules** in section 11. Its last acceptance condition gives the proposition, the production check and the premise categories. All targets are open until proved and replayed. The targets describe work to implement. This amendment grants no implementation credit.

#### What must be proved

For each ID, prove the complete English claim over its entire stated domain together with every condition of every listed rule. The short proposition identifies the central result. Include all original quantifiers, alternatives, exceptions, permissions, failures, ordering and required outcomes. Preserve the original checks. If an encoding narrows the claim, repair the encoding. Show the exact Lean type and definitions in review. Shared lemmas may support several targets. One rule alone cannot close a multi-rule ID.

For each admissible input prove the specified outcome or rejection. Prove soundness of acceptance and all required completeness, including rejection of invalid evidence. Specify validity independently of the checker. Prove joint satisfiability for each required reachable case, with concrete witnesses for successes, boundaries and reachable failures. Show coverage of the entire domain. Put malformed inputs in the domain of the rejection proof. A precondition cannot exclude a required case or assume the conclusion.

For external behavior, prove what follows from independently established facts. For empirical rules, formalize the complete decision on raw observations. Prove acceptance **if and only if** the independent protocol is satisfied, including the full inventory, admissible exclusions, order, attribution, calculations, thresholds and rejection of missing or conflicting records. For timing, include the frozen comparators, session pairing, individual samples, tail, completed work, multiplicity correction and budgets as applicable. Recompute from the authenticated observations and require the actual result specified by each rule. Proving the scoring algorithm cannot establish that an experiment happened or that a candidate won.

#### Assumptions and actual execution

Core applies to all targets. The other entries flag the external facts to examine for that ID.

| Category | Evidence to establish independently |
|---|---|
| Core | Pin Lean 4.37.0, imports, definitions, theorem type and executable identity. Check transitive axioms. Only `propext`, `Classical.choice` and `Quot.sound` are permitted. Reject `sorry`, admitted proofs, opaque substitutes for the claim and any other axiom. |
| Source | Bind original bytes, source identities, authorized selection and record completeness to independently checked digests and inventories. |
| Runtime | Identify the exact callable, parser, library, guards and dispatch events with independent observation of the running environment. |
| Execution | Account for process boundaries, event coverage, persistence and ordering from independent records. |
| Device | Establish hardware, loaded binary, actual launches, configuration, synchronization and trace coverage separately from arithmetic. |
| Timing | Bind raw samples to calibrated clocks, workloads, budgets and an independent schedule including failed runs and holdout identity. |

Categories confer no trust. Enumerate every premise actually used, including any outside the listed categories. For each unproved trusted premise, retain an independent justification, scope, validation and explicit owner approval tied to the revision. Never assume that the implementation, observer, data, checker or result is correct. Reject a circular premise or a missing approval.

Run the certified procedure directly where possible. Otherwise prove the required correspondence from the real inputs through decoding, computation and encoding to the consumed outputs. Bind each observation to the actual executable and compare the production decision to the formal decision, including negative cases. Label empirical checks separately. A sample cannot establish universal correspondence. For explicitly finite implementation checks such as device traces, retain the exact boundary tested and do not imply a proof of the binary.

#### Replay and retained results

W1 and W2 put each target in `lean/Portable/Certification/<Module>.lean` under its assigned block. From the VIPER root run `make check-lean`. Register every declaration in the existing Lean axiom audit. Check exact coverage against the declared targets and replay the compiled modules with the repository's independent kernel check. Fail on an absent target, a changed type, skipped module or incomplete audit.

Substitute the module between `Certification` and the theorem name. Run `lean --version` in the project environment. Run `python -m pytest <path>::<symbol>` from the corresponding repository for **every** success and rejection case listed under each verifier, together with the existing integration, device, dataset and benchmark checks as applicable. Repeat at the exact candidate revision. Independently check the correspondence and try a weaker premise, bad evidence or a mismatched output.

Use section 5's evidence paths. Within the existing receipt for each rule, bind the requirement and verifier IDs to the reviewed proposition, theorem and proof dependencies, commands, toolchain, trusted premises and approvals, witnesses, axiom audit, production mapping, raw observations, case results and retained output digests. Record failed and skipped checks. Recheck affected proofs, premises, correspondence, tests and downstream evidence on change. Missing, failed or stale evidence leaves the ID open or blocked. Preserve earlier decisions with their original revision.

## 7. Propagation

| Current surface | Required change or protection |
|---|---|
| [Metrics](../src/viper/metrics.py), [signatures](../src/viper/_metric_signature.py) and [portable helpers](../src/viper/portable.py) | Preserve existing signatures and ordinary calls. Add stateless array binding, lazy capture, the shared planner and guarantee status. Preserve it through export, objectives and charts. |
| [Expression](../lean/Portable/Expression.lean), [collection](../lean/Portable/Collection.lean) and [evaluation](../lean/Portable/Evaluation.lean) | Preserve v1. Prove checked projections and the partial arithmetic of v2. |
| [Lean decoder](../lean/Portable/Decoder.lean) and [Python constructors](../src/viper/portable.py) | Keep the versioned grammar and generated descriptions in agreement. |
| [Optimization](../lean/Portable/Optimization.lean) and [output](../lean/Portable/Output.lean) | Retain existing identities as lemmas and example plans as fixtures. Derive one-dot and multi-root plans through general rules. Check dispatch, reconstruction and parity separately. |
| [Python plan](../src/viper/_portable_plan.py) and [workers](../src/viper/_portable_execution.py) | Retain all v1 fields. Extend the occurrence record for batched use. Verify both reports against the trusted source. |
| GPU implementation | Preserve both checked arithmetic paths and independent optimization controls. Verify every claimed speedup against executed controls. |

## 8. Acceptance case

For a two-coordinate example, rows 4 and 9 contain (2, 4) and (4, 8).
Their mean M is (3, 6). Call 9 requests dot((1, 0), M). Call 4 requests
dot(M, (0, 1)). The two requests use different argument positions. They
can remain in different batches. Each role must authenticate rows 4 and 9.

With sharing enabled and sufficient memory, each process computes M once,
retains the right-hand use and the left-hand use, and returns 3 then 6 in
the original order. With sharing disabled, each process computes M twice.
Both modes publish the same named values, addresses and original input uses.
The parent reloads the record, re-derives the selection and checks both uses.

Now let row 12 contain the same bits as row 9. Substitute row 12 in the
second use of a saved trace without changing the approved plan. The scores
still match. The reload checker must raise `VerificationError` containing
`VR-USE` at the occurrence comparison. If the substituted row instead
appears in the input projection, `VR-MAP` rejects it before sharing.

### Automatic discovery for an unfamiliar metric

Run the same compiler on a paired sensor contrast and on a difference between portfolio exposures. Use four aligned vectors a, b, c and d. The first request returns half the difference between the sums of matched and crossed dot products. The second uses unrelated labels and subtracts the two averages. Under an exact, resident profile that favors fewer dots, both scalar requests must derive half the dot of (a − b) and (c − d). Verify that the trace actually executes one dot per worker. Also place the expression inside an unseen larger expression, vary the coefficient and change the subset of demanded products. Check legality and cost for each new request.

For the same inputs ask for the four individual products as well. The five-field and seven-field fixtures must retain the products, share them across roots and execute four dots under the resident control. Use a = (2⁵³, 1), b = (2⁵³, 0), c = (1, 1), d = (0, 0). Both displayed averages round to 2⁵². The exact gap is 1/2. Reject a zero gap computed from the rounded averages. Reject a stale output map even if its numbers coincide.

| Planned rejection test in `tests/test_portable_planning.py` | Observable failure under VR-PLAN |
|---|---|
| `test_template_only_dispatch` | Disable template lookups. Reject missing derivations, label-sensitive eligibility or a fallback masquerading as the required optimized trace. |
| `test_hidden_domain_failure_in_dead_code` | Drop the arithmetic in zero times a quotient with a zero divisor. Require the original domain failure and batch rejection. |
| `test_forged_rewrite_derivation` | Alter a guard, substitution or root in the saved derivation. Both readers must reject the changed proof even if all answers agree. |
| `test_cost_changes_legality` | Reprice a fixed candidate inventory. Reject promotion of an illegal plan, removal of a legal candidate or an automatic winner above the minimum. |

The test harness flags incorrect behavior by assertion. At plan admission and replay the checker rejects invalid derivations with `VerificationError` identifying `VR-PLAN`. Source and domain failures retain their original precedence and identifiers.

### Persistent result reuse under CSE-05

Publish a versioned MetricResult through ArtifactStore after numerical verification and independent graph replay. Retain the exact output in the producing attempt and stage artifacts. Keep the input and checker recoverable by immutable reference. Use the existing artifact inventory for standalone recovery. A result ID binds the ordered values, authorized plan and both execution traces to the saved bytes. The plan identifies the producer, source, inventory, formulas, selections, rounding and checker. An ordinary load describes the original calculation. Use an audit for fresh numerical verification.

The numerical argument extends `Portable.reuse_iff` to whole metric results through `Portable.Output.accepted_unique`. The proof assumes the owning run supplies the authentic identity and that matching identities bind this publication. The storage checks must enforce those assumptions at the Python boundary. Never derive trust from the proposed answer or its neighboring digest.

In existing acceptance rules, a fresh reload, replay from original inputs or measurement of reload verification cost requires an explicit audit. Ordinary consumption uses an authenticated load. Keep the original audit obligations and benchmarks. Report load costs separately. Earlier evidence remains scoped to its original revision.

The [workspace retention checks](../tests/test_portable_retention.py) exercise publication and recovery after process exit, the public read API, missing and substituted evidence, conflicting ownership and failed publication. The [artifact tests](../tests/test_portable_result_artifact.py) exercise attempt ownership, stage membership, dependency discovery and rejection before publication. The [graph tests](../tests/test_portable_graph_trace.py) check reconstructed operations, uses, execution scope and visits. W1-PB-04 owns storage and recovery. W1-PB-07 connects the same private implementation to the stage and standalone interfaces under API-01 and API-02.

## 9. Implementation order

1. W1-PB-04 verifies the reference calculation before publication, authenticates ordinary loads and independently audits from original evidence. Reject coordinated corruption and measure retrieval separately.
2. W1-PB-05 completes RAT-01 and RAT-02 in order. Preserve v1 and the approved v2 domains.
3. W1-PB-06 proves the general rules and their composition under GPU-03.
4. The same block implements automatic derivation and minimum-cost selection over legal candidates.
5. Complete GPU-03 through independent dispatch, replay, negative controls and unrelated applications. Retain the one-, five- and seven-field workloads as acceptance fixtures.
6. Complete RAT-03 on v2 through optimized execution and fresh replay. W2-PB-01 depends on this block for device work. Keep frontend, parity and clean-study obligations.

Require FE-06 before backend acceptance and BE-02 and CERT-01 before GPU-06. Seal the stable reference after the clean study and application replay. Then run four sequential experiments and a separate final evaluation. Preserve a correct candidate even if the speed requirements stay open.

## 10. Master checklist

The [workspace](../checklists/portable-compiler.toml) assigns each requirement
to one phase. Dependencies control acceptance. The phase list alone does
not serialize unrelated work. Exact worker assignments follow the W1 and W2
prefixes in the typed block IDs. Application acceptance stays in the private
application repository.

## 11. Contract-owned PairBlocks

The controller marks the two independent starting blocks W1-PB-01 and W1-PB-07 as drafting. Their requirements appear as in progress even before plans exist. The generated prompt applies only after a real candidate plan exists. The generated baseline describes this revision only. New test links are proposed destinations.

<!-- contract-protocol:generated:start -->
**In progress.** [Jump to current PairBlock](#w1-pb-06)

**Checklist:** [Portable metric compiler verification](../checklists/portable-compiler.md)

### PairBlocks

<a id="w1-pb-01"></a>

#### <nobr><code>W1-PB-01</code></nobr>

**Status:** bootstrap-complete

**Requirement contribution:** W1 defines the batch result and proves the mapping from original rows to typed operands.

**Review handoff**

**What changed**

- GPU-01 and PROJ-01 candidate tree 3ca210c2c0732c1f60ed82558931b0a1750d9c1f.
- Verify complete ordered batch replies against separate exact calls.
- Authenticate matrix and tensor occurrences and replay each projection in Lean.
- Preserve v1 positional axes and reject contradictory projected roles with a VR-MAP verification error.
- Check declared theorem types before implicit insertion. Preserve binder modes recursively and audit every named target exactly once.

**Plan deviations:** Source authorization and toolchain premises remain subject to review.

**Start work:** [Open current plan](../plans/portable-compiler/W1-PB-01/plan.toml)

**Review these files**

- [Complete diff](../plans/portable-compiler/W1-PB-01/patches/change.patch)
- [Inspect Batch.lean](../lean/Portable/Certification/Batch.lean)
- [Inspect Projection.lean](../lean/Portable/Certification/Projection.lean)
- [Inspect VerifyAxioms.lean](../lean/VerifyAxioms.lean)
- [Inspect VerifyPortableOutput.lean](../lean/VerifyPortableOutput.lean)
- [Inspect _portable_checker.py](../src/viper/_portable_checker.py)
- [Inspect _portable_batch.py](../src/viper/_portable_batch.py)
- [Inspect _portable_projection.py](../src/viper/_portable_projection.py)
- [Inspect test_portable_batch.py](../tests/test_portable_batch.py)
- [Inspect test_portable_projection.py](../tests/test_portable_projection.py)
- [Inspect conftest.py](../tests/conftest.py)

**Evidence:** No passing gate receipt.

**Decision:** No lifecycle action is required for accepted bootstrap history.

<details>
<summary>Implementation details</summary>

**Plan:** [plan.toml](../plans/portable-compiler/W1-PB-01/plan.toml)

**Retained patch:** [patches/change.patch](../plans/portable-compiler/W1-PB-01/patches/change.patch)

**Implementation roots:** [src](../src) · [lean](../lean) · [pyproject.toml](../pyproject.toml) · [uv.lock](../uv.lock) · [README.md](../README.md) · [setup.py](../setup.py) · [tools](../tools) · [Makefile](../Makefile) · [docs](../docs) · [examples](../examples)

**Test roots:** [tests](../tests)

**Dependencies:** None

**Gate steps:**

```bash
# build
(cd lean && lean --version)
# build
(cd . && env LEAN_NUM_THREADS=2 make check-lean)
# typecheck
(cd . && pyrefly check --python-interpreter-path /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python src/viper/_portable_checker.py src/viper/_portable_batch.py src/viper/_portable_projection.py tests/test_portable_batch.py tests/test_portable_projection.py tests/conftest.py)
# test
(cd . && env PYTHONPATH=src /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portable_batch.py::test_preserve_selection_9_4 tests/test_portable_batch.py::test_invalid_batch tests/test_portable_batch.py::test_swapped_equal_replies tests/test_portable_batch.py::test_changed_bit tests/test_portable_batch.py::test_incompatible_valid_calls tests/test_portable_projection.py::test_matrix_and_tensor_agree tests/test_portable_projection.py::test_substitute_equal_row tests/test_portable_projection.py::test_truncate_group tests/test_portable_projection.py::test_change_alignment)
# test
(cd . && env PYTHONPATH=src /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portable_batch.py tests/test_portable_projection.py tests/test_portable_expression.py tests/test_portable_plan.py tests/test_portable_verification.py)
# test
(cd . && env PYTHONPATH=src /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_process_startup.py::test_repository_launch_sites_use_spawn_safe_subprocess)
# documentation
(cd . && ruff check --select D --ignore D203,D213,D105,D107 src/viper/_portable_checker.py src/viper/_portable_batch.py src/viper/_portable_projection.py tests/test_portable_batch.py tests/test_portable_projection.py tests/conftest.py)
# lint
(cd . && ruff check src/viper/_portable_checker.py src/viper/_portable_batch.py src/viper/_portable_projection.py tests/test_portable_batch.py tests/test_portable_projection.py tests/conftest.py)
# lint
(cd . && ruff format --check src/viper/_portable_checker.py src/viper/_portable_batch.py src/viper/_portable_projection.py tests/test_portable_batch.py tests/test_portable_projection.py tests/conftest.py)
```

</details>

<a id="w1-pb-02"></a>

#### <nobr><code>W1-PB-02</code></nobr>

**Status:** bootstrap-complete

**Requirement contribution:** W1 builds the graph and proves reconstruction and exact evaluation.

**Review handoff**

**What changed**

- CSE-01, CSE-02, CSE-03 candidate tree 3d3c38eb94824b47e583f62296be88089854f99a.
- Preserve every original authenticated use before interning. Check full structural keys even under collisions.
- Verify the shared graph against independent traversal, role restoration and exact typed evaluation.

**Plan deviations:** Scheduling, resident execution and independent worker replays remain separate.

**Start work:** [Open current plan](../plans/portable-compiler/W1-PB-02/plan.toml)

**Review these files**

- [Full changes from the accepted PB-01 baseline](../plans/portable-compiler/W1-PB-02/patches/change.patch)

**Evidence:** No passing gate receipt.

**Decision:** No lifecycle action is required for accepted bootstrap history.

<details>
<summary>Implementation details</summary>

**Plan:** [plan.toml](../plans/portable-compiler/W1-PB-02/plan.toml)

**Retained patch:** [patches/change.patch](../plans/portable-compiler/W1-PB-02/patches/change.patch)

**Implementation roots:** [src](../src) · [lean](../lean) · [pyproject.toml](../pyproject.toml) · [uv.lock](../uv.lock) · [README.md](../README.md) · [setup.py](../setup.py) · [tools](../tools) · [Makefile](../Makefile) · [docs](../docs) · [examples](../examples)

**Test roots:** [tests](../tests)

**Dependencies:** <nobr><code>W1-PB-01</code></nobr>

**Gate steps:**

```bash
# build
(cd lean && lean --version)
# build
(cd . && env LEAN_NUM_THREADS=2 make check-lean)
# typecheck
(cd . && pyrefly check --python-interpreter-path /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python src/viper/_portable_sharing.py tests/_sharing_cases.py tests/conftest.py tests/test_portable_sharing.py tests/test_portable_sharing_reference.py tests/test_portable_uses.py)
# test
(cd . && env PYTHONPATH=src /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portable_uses.py::test_trace_both_paths tests/test_portable_uses.py::test_invalid_second_role tests/test_portable_uses.py::test_dropped_repeated_use tests/test_portable_sharing.py::test_one_mean_two_roles tests/test_portable_sharing.py::test_collision tests/test_portable_sharing.py::test_unequal_source tests/test_portable_sharing.py::test_ordered_children tests/test_portable_sharing.py::test_expand_every_root tests/test_portable_sharing.py::test_cycle tests/test_portable_sharing.py::test_wrong_edge tests/test_portable_sharing.py::test_forged_output_map)
# test
(cd . && env PYTHONPATH=src /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portable_uses.py tests/test_portable_sharing.py tests/test_portable_sharing_reference.py tests/test_portable_batch.py tests/test_portable_projection.py)
# test
(cd . && env PYTHONPATH=src /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_process_startup.py::test_repository_launch_sites_use_spawn_safe_subprocess)
# documentation
(cd . && ruff check --select D --ignore D203,D213,D105,D107 src/viper/_portable_sharing.py tests/_sharing_cases.py tests/conftest.py tests/test_portable_sharing.py tests/test_portable_sharing_reference.py tests/test_portable_uses.py)
# lint
(cd . && ruff check src/viper/_portable_sharing.py tests/_sharing_cases.py tests/conftest.py tests/test_portable_sharing.py tests/test_portable_sharing_reference.py tests/test_portable_uses.py)
# lint
(cd . && ruff format --check src/viper/_portable_sharing.py tests/_sharing_cases.py tests/conftest.py tests/test_portable_sharing.py tests/test_portable_sharing_reference.py tests/test_portable_uses.py)
```

</details>

<a id="w1-pb-03"></a>

#### <nobr><code>W1-PB-03</code></nobr>

**Status:** bootstrap-complete

**Requirement contribution:** W1 discovers reuse before batching and proves scheduling preserves the original results.

**Review handoff**

**What changed**

- [W1-PB-03] Preserve authenticated node assignments and propagate batch failures through scatter

**Plan deviations:** Retrospective plan for 46ad7775fe54d37c980ac5b9192c91e32bf689d6. The owner accepted the recorded checks and waived additional gates and independent review.

**Start work:** [Open current plan](../plans/portable-compiler/W1-PB-03/plan.toml)

**Review these files**

- [Full changes from the previous PairBlock](../plans/portable-compiler/W1-PB-03/patches/change.patch)

**Evidence:** No passing gate receipt.

**Decision:** No lifecycle action is required for accepted bootstrap history.

<details>
<summary>Implementation details</summary>

**Plan:** [plan.toml](../plans/portable-compiler/W1-PB-03/plan.toml)

**Retained patch:** [patches/change.patch](../plans/portable-compiler/W1-PB-03/patches/change.patch)

**Implementation roots:** [src](../src) · [lean](../lean) · [pyproject.toml](../pyproject.toml) · [uv.lock](../uv.lock) · [README.md](../README.md) · [setup.py](../setup.py) · [tools](../tools) · [Makefile](../Makefile) · [docs](../docs) · [examples](../examples)

**Test roots:** [tests](../tests)

**Dependencies:** <nobr><code>W1-PB-02</code></nobr>

**Gate steps:**

```bash
# build
(cd . && lean --version)
# build
(cd . && env LEAN_NUM_THREADS=4 make check-lean)
# typecheck
(cd . && pyrefly check --python-interpreter-path /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python src/viper/_portable_scheduling.py tests/conftest.py tests/test_portable_scheduling.py)
# test
(cd . && env PYTHONPATH=src /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portable_scheduling.py::test_cross_batch_sharing tests/test_portable_scheduling.py::test_batch_local_only tests/test_portable_scheduling.py::test_equal_shape_alias tests/test_portable_scheduling.py::test_split_65_calls tests/test_portable_scheduling.py::test_failed_tile tests/test_portable_scheduling.py::test_padding_as_result tests/test_portable_scheduling.py::test_duplicate_call)
# test
(cd . && env PYTHONPATH=src /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portable_scheduling.py)
# test
(cd . && env PYTHONPATH=src /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_process_startup.py::test_repository_launch_sites_use_spawn_safe_subprocess)
# documentation
(cd . && ruff check --select D --ignore D203,D213,D105,D107 src/viper/_portable_scheduling.py tests/conftest.py tests/test_portable_scheduling.py)
# lint
(cd . && ruff check src/viper/_portable_scheduling.py tests/conftest.py tests/test_portable_scheduling.py)
# lint
(cd . && ruff format --check src/viper/_portable_scheduling.py tests/conftest.py tests/test_portable_scheduling.py)
```

</details>

<a id="w1-pb-04"></a>

#### <nobr><code>W1-PB-04</code></nobr>

**Status:** bootstrap-complete

**Requirement contribution:** W1 verifies independent construction, execution and fresh replay from original evidence using the canonical evaluator first. Reuse this boundary for every derived plan.

**Review handoff**

**What changed**

- [W1-PB-04] Check both CPU graphs and retain verified metric results as native artifacts

**Plan deviations:** Retrospective plan for a4252f8566c70682c2839feb6822430af5114933. The owner accepted the recorded checks and waived additional gates and independent review.

**Start work:** [Open current plan](../plans/portable-compiler/W1-PB-04/plan.toml)

**Review these files**

- [API document with original Markdown line breaks](../plans/portable-compiler/W1-PB-04/add/api.md)
- [Code changes from the previous PairBlock](../plans/portable-compiler/W1-PB-04/patches/change.patch)

**Evidence:** No passing gate receipt.

**Decision:** No lifecycle action is required for accepted bootstrap history.

<details>
<summary>Implementation details</summary>

**Plan:** [plan.toml](../plans/portable-compiler/W1-PB-04/plan.toml)

**Candidate files:** [patches/change.patch](../plans/portable-compiler/W1-PB-04/patches/change.patch) · [docs/explanation/portable-compiler-api.md](../plans/portable-compiler/W1-PB-04/add/api.md)

**Implementation roots:** [src](../src) · [lean](../lean) · [pyproject.toml](../pyproject.toml) · [uv.lock](../uv.lock) · [README.md](../README.md) · [setup.py](../setup.py) · [tools](../tools) · [Makefile](../Makefile) · [docs](../docs) · [examples](../examples)

**Test roots:** [tests](../tests)

**Dependencies:** <nobr><code>W1-PB-03</code></nobr>

**Gate steps:**

```bash
# build
(cd . && lean --version)
# build
(cd . && env LEAN_NUM_THREADS=4 make check-lean)
# typecheck
(cd . && pyrefly check --python-interpreter-path /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python src/viper/_graph.py src/viper/_portable_batch.py src/viper/_portable_execution.py src/viper/_portable_plan.py src/viper/_portable_run.py src/viper/_portable_scheduling.py src/viper/_portable_sharing.py src/viper/_portable_trace.py src/viper/_portable_types.py src/viper/_verification/metrics.py src/viper/portable.py tests/conftest.py tests/test_portable_graph_trace.py tests/test_portable_metric_reuse.py tests/test_portable_plan.py tests/test_portable_result_artifact.py tests/test_portable_retention.py tests/test_portable_sharing_replay.py)
# test
(cd . && env PYTHONPATH=src /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portable_sharing_replay.py::test_rebuild_in_fresh_process tests/test_portable_sharing_replay.py::test_stale_scope tests/test_portable_sharing_replay.py::test_shared_worker_buffer tests/test_portable_sharing_replay.py::test_both_workers_wrong tests/test_portable_sharing_replay.py::test_swapped_occurrences tests/test_portable_sharing_replay.py::test_load_without_recomputation tests/test_portable_sharing_replay.py::test_untrusted_receipt tests/test_portable_sharing_replay.py::test_changed_inputs_require_audit)
# test
(cd . && env PYTHONPATH=src /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portable_graph_trace.py tests/test_portable_metric_reuse.py tests/test_portable_plan.py tests/test_portable_result_artifact.py tests/test_portable_retention.py tests/test_portable_sharing_replay.py)
# test
(cd . && env PYTHONPATH=src /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_process_startup.py::test_repository_launch_sites_use_spawn_safe_subprocess)
# documentation
(cd . && ruff check --select D --ignore D203,D213,D105,D107 src/viper/_graph.py src/viper/_portable_batch.py src/viper/_portable_execution.py src/viper/_portable_plan.py src/viper/_portable_run.py src/viper/_portable_scheduling.py src/viper/_portable_sharing.py src/viper/_portable_trace.py src/viper/_portable_types.py src/viper/_verification/metrics.py src/viper/portable.py tests/conftest.py tests/test_portable_graph_trace.py tests/test_portable_metric_reuse.py tests/test_portable_plan.py tests/test_portable_result_artifact.py tests/test_portable_retention.py tests/test_portable_sharing_replay.py)
# lint
(cd . && ruff check src/viper/_graph.py src/viper/_portable_batch.py src/viper/_portable_execution.py src/viper/_portable_plan.py src/viper/_portable_run.py src/viper/_portable_scheduling.py src/viper/_portable_sharing.py src/viper/_portable_trace.py src/viper/_portable_types.py src/viper/_verification/metrics.py src/viper/portable.py tests/conftest.py tests/test_portable_graph_trace.py tests/test_portable_metric_reuse.py tests/test_portable_plan.py tests/test_portable_result_artifact.py tests/test_portable_retention.py tests/test_portable_sharing_replay.py)
# lint
(cd . && ruff format --check src/viper/_graph.py src/viper/_portable_batch.py src/viper/_portable_execution.py src/viper/_portable_plan.py src/viper/_portable_run.py src/viper/_portable_scheduling.py src/viper/_portable_sharing.py src/viper/_portable_trace.py src/viper/_portable_types.py src/viper/_verification/metrics.py src/viper/portable.py tests/conftest.py tests/test_portable_graph_trace.py tests/test_portable_metric_reuse.py tests/test_portable_plan.py tests/test_portable_result_artifact.py tests/test_portable_retention.py tests/test_portable_sharing_replay.py)
```

</details>

<a id="w1-pb-05"></a>

#### <nobr><code>W1-PB-05</code></nobr>

**Status:** bootstrap-complete

**Requirement contribution:** W1 extends the typed language under the approved v2 domain rules. Preserve the v1 reader.

**Review handoff**

**What changed**

- Preserve v1 interpretation and saved results while adding exact v2 arithmetic and authenticated scalar inputs.
- Decode typed collections and prove correspondence with strict mathematical expansions including empty and invalid inputs.

**Plan deviations:** Keep controller declarations and generated views in the coordination branch. The implementation contains the 56 program, test and documentation files from the CPU preview.

**Start work:** [Open current plan](../plans/portable-compiler/W1-PB-05/plan.toml)

**Review these files**

- [Review change.patch](../plans/portable-compiler/W1-PB-05/patches/change.patch)
- [Review portable-compiler-decisions.md](../plans/portable-compiler/W1-PB-05/add/portable-compiler-decisions.md)
- [Review CheckRational.lean](../plans/portable-compiler/W1-PB-05/add/CheckRational.lean)

**Evidence:** No passing gate receipt.

**Decision:** No lifecycle action is required for accepted bootstrap history.

<details>
<summary>Implementation details</summary>

**Plan:** [plan.toml](../plans/portable-compiler/W1-PB-05/plan.toml)

**Candidate files:** [patches/change.patch](../plans/portable-compiler/W1-PB-05/patches/change.patch) · [docs/explanation/portable-compiler-decisions.md](../plans/portable-compiler/W1-PB-05/add/portable-compiler-decisions.md) · [lean/CheckRational.lean](../plans/portable-compiler/W1-PB-05/add/CheckRational.lean)

**Implementation roots:** [src](../src) · [lean](../lean) · [pyproject.toml](../pyproject.toml) · [uv.lock](../uv.lock) · [README.md](../README.md) · [setup.py](../setup.py) · [tools](../tools) · [Makefile](../Makefile) · [docs](../docs) · [examples](../examples)

**Test roots:** [tests](../tests)

**Dependencies:** <nobr><code>W1-PB-01</code></nobr>, <nobr><code>W1-PB-04</code></nobr>

**Gate steps:**

```bash
# build
(cd . && lean --version)
# build
(cd . && env LEAN_NUM_THREADS=6 make check-lean)
# typecheck
(cd . && pyrefly check --python-interpreter-path /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python src/viper/_portable_checker.py src/viper/_portable_scalar.py src/viper/_portable_scalar_inputs.py src/viper/_portable_tree.py src/viper/_portable_types.py tests/conftest.py tests/test_portable_coordinates.py tests/test_portable_rational.py tests/test_portable_reductions.py tests/test_portable_scalar_inputs.py tests/test_portable_selection.py tests/test_portable_tree.py tools/generate_lean_models.py)
# test
(cd . && env PYTHONPATH=src /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portable_rational.py::test_read_v1_and_v2 tests/test_portable_rational.py::test_wrong_version tests/test_portable_rational.py::test_invalid_fraction tests/test_portable_rational.py::test_zero_divisor tests/test_portable_reductions.py::test_agreement_with_expansions tests/test_portable_reductions.py::test_bad_member tests/test_portable_reductions.py::test_bad_domain tests/test_portable_reductions.py::test_unsafe_simplification tests/test_portable_reductions.py::test_ambiguous_literal_coordinate tests/test_portable_reductions.py::test_empty_map_invented_failure tests/test_portable_reductions.py::test_empty_map_unbound_capture tests/test_portable_reductions.py::test_ignored_applied_failure)
# test
(cd . && env PYTHONPATH=src /Users/machina/Documents/ChatGPT/Bami/overnight-4425aefe7f88/viper-w1/.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_portable_coordinates.py tests/test_portable_rational.py tests/test_portable_reductions.py tests/test_portable_scalar_inputs.py tests/test_portable_selection.py tests/test_portable_tree.py tests/test_portable_expression.py tests/test_portable_projection.py tests/test_portable_verification.py tests/test_process_startup.py::test_repository_launch_sites_use_spawn_safe_subprocess)
# documentation
(cd . && ruff check --select D100,D101,D102,D103,D104,D105,D106,D107 src/viper/_portable_checker.py src/viper/_portable_scalar.py src/viper/_portable_scalar_inputs.py src/viper/_portable_tree.py src/viper/_portable_types.py tests/conftest.py tests/test_portable_coordinates.py tests/test_portable_rational.py tests/test_portable_reductions.py tests/test_portable_scalar_inputs.py tests/test_portable_selection.py tests/test_portable_tree.py tools/generate_lean_models.py)
# lint
(cd . && ruff check src/viper/_portable_checker.py src/viper/_portable_scalar.py src/viper/_portable_scalar_inputs.py src/viper/_portable_tree.py src/viper/_portable_types.py tests/conftest.py tests/test_portable_coordinates.py tests/test_portable_rational.py tests/test_portable_reductions.py tests/test_portable_scalar_inputs.py tests/test_portable_selection.py tests/test_portable_tree.py tools/generate_lean_models.py)
# lint
(cd . && ruff format --check src/viper/_portable_checker.py src/viper/_portable_scalar.py src/viper/_portable_scalar_inputs.py src/viper/_portable_tree.py src/viper/_portable_types.py tests/conftest.py tests/test_portable_coordinates.py tests/test_portable_rational.py tests/test_portable_reductions.py tests/test_portable_scalar_inputs.py tests/test_portable_selection.py tests/test_portable_tree.py tools/generate_lean_models.py)
```

</details>

<a id="w1-pb-06"></a>

#### <nobr><code>W1-PB-06</code></nobr>

**Status:** review

**Requirement contribution:** W1 proves general rewrites, derives and prices candidates, demonstrates actual plan execution in both workers, then certifies v2 through fresh replay.

**Review handoff**

**What changed**

- Rebuild the entire bounded CPU inventory from original typed formulas and row keys.
- Reconstruct v2 occurrences, edges and local visits before publication and on fresh audit.

**Plan deviations:** This plan checks the final verification changes on the consolidated compiler baseline. It exercises both original contract verifier suites with the corrected host inventory, direct kernel replay and spawn-safe screen processes.

**Start work:** [Open current plan](../plans/portable-compiler/W1-PB-06/plan.toml)

**Review these files**

- [Review CPU correspondence and formal checks](../plans/portable-compiler/W1-PB-06/patches/change.patch)

**Evidence:** [Passing gate receipt](../receipts/portable-compiler/W1-PB-06/20261218T001735Z.json)

**Decision:** Approve <nobr><code>W1-PB-06</code></nobr>, or return it with findings.

<details>
<summary>Implementation details</summary>

**Plan:** [plan.toml](../plans/portable-compiler/W1-PB-06/plan.toml)

**Retained patch:** [patches/change.patch](../plans/portable-compiler/W1-PB-06/patches/change.patch)

**Implementation roots:** [src](../src) · [lean](../lean) · [pyproject.toml](../pyproject.toml) · [uv.lock](../uv.lock) · [README.md](../README.md) · [setup.py](../setup.py) · [tools](../tools) · [Makefile](../Makefile) · [docs](../docs) · [examples](../examples) · [CONTRIBUTING.md](../CONTRIBUTING.md)

**Test roots:** [tests](../tests)

**Dependencies:** <nobr><code>W1-PB-04</code></nobr>, <nobr><code>W1-PB-05</code></nobr>

**Gate steps:**

```bash
# build
(cd . && lean --version)
# build
(cd . && sh -c 'if [ -d "$1" ]; then /bin/cp -cR "$1" lean/.lake; fi' cache '/Users/machina/Documents/ChatGPT/Bami 2/viper-certified-cpu/lean/.lake')
# build
(cd . && env LEAN_NUM_THREADS=4 make check-lean)
# build
(cd . && sh -c '/usr/bin/shasum -a 256 lean/.lake/build/bin/verifyPortableOutput')
# build
(cd . && env PATH=/usr/bin:/bin PYTHONPATH=src OPENBLAS_NUM_THREADS=1 '/Users/machina/Documents/ChatGPT/Bami 2/viper-certified-cpu/.venv/bin/python' -m viper._portable_radix)
# typecheck
(cd . && pyrefly check --python-interpreter-path '/Users/machina/Documents/ChatGPT/Bami 2/viper-certified-cpu/.venv/bin/python' src/viper/_portable_checker.py src/viper/_portable_execution.py src/viper/_portable_rational_replay.py src/viper/_portable_screen.py src/viper/_portable_trace.py tests/conftest.py tests/test_lean_replay.py tests/test_portable_columns.py tests/test_portable_independent_verification.py tests/test_portable_rational_replay.py tools/verify_lean.py)
# test
(cd . && env PYTHONPATH=src OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 '/Users/machina/Documents/ChatGPT/Bami 2/viper-certified-cpu/.venv/bin/python' -m pytest -v -p no:cacheprovider --tb=short tests/test_portable_planning.py tests/test_portable_graph_trace.py tests/test_portable_rational_replay.py tests/test_portable_independent_verification.py tests/test_portable_sharing_replay.py)
# test
(cd . && env PYTHONPATH=src OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 '/Users/machina/Documents/ChatGPT/Bami 2/viper-certified-cpu/.venv/bin/python' -m pytest -v -p no:cacheprovider --tb=short tests/test_process_startup.py::test_repository_launch_sites_use_spawn_safe_subprocess tests/test_lean_replay.py tests/test_portable_columns.py)
# documentation
(cd . && ruff check --select D100,D101,D102,D103,D104,D105,D106,D107 src/viper/_portable_checker.py src/viper/_portable_execution.py src/viper/_portable_rational_replay.py src/viper/_portable_screen.py src/viper/_portable_trace.py tests/conftest.py tests/test_lean_replay.py tests/test_portable_columns.py tests/test_portable_independent_verification.py tests/test_portable_rational_replay.py tools/verify_lean.py)
# lint
(cd . && ruff check src/viper/_portable_checker.py src/viper/_portable_execution.py src/viper/_portable_rational_replay.py src/viper/_portable_screen.py src/viper/_portable_trace.py tests/conftest.py tests/test_lean_replay.py tests/test_portable_columns.py tests/test_portable_independent_verification.py tests/test_portable_rational_replay.py tools/verify_lean.py)
# lint
(cd . && ruff format --check src/viper/_portable_checker.py src/viper/_portable_execution.py src/viper/_portable_rational_replay.py src/viper/_portable_screen.py src/viper/_portable_trace.py tests/conftest.py tests/test_lean_replay.py tests/test_portable_columns.py tests/test_portable_independent_verification.py tests/test_portable_rational_replay.py tools/verify_lean.py)
```

</details>

<a id="w1-pb-07"></a>

#### <nobr><code>W1-PB-07</code></nobr>

**Status:** drafting

**Requirement contribution:** W1 freezes the public call shapes and preserves native invocation, including unsupported metrics.

**Plan:** None

**Current receipt:** None

**Dependencies:** None

**Next action:** Run the current PairBlock plan.

<a id="w1-pb-08"></a>

#### <nobr><code>W1-PB-08</code></nobr>

**Status:** waiting

**Requirement contribution:** W1 verifies extraction, separates failures from capability decisions and preserves status through reload.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W1-PB-07</code></nobr>, <nobr><code>W1-PB-01</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w1-pb-09"></a>

#### <nobr><code>W1-PB-09</code></nobr>

**Status:** waiting

**Requirement contribution:** W1 connects the PyTorch frontend to the original request.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W1-PB-08</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w1-pb-10"></a>

#### <nobr><code>W1-PB-10</code></nobr>

**Status:** waiting

**Requirement contribution:** W1 connects the NumPy frontend to the same language.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W1-PB-08</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w1-pb-11"></a>

#### <nobr><code>W1-PB-11</code></nobr>

**Status:** waiting

**Requirement contribution:** W1 connects the JAX frontend with checked constants and output ordering.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W1-PB-08</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w1-pb-12"></a>

#### <nobr><code>W1-PB-12</code></nobr>

**Status:** waiting

**Requirement contribution:** W1 demonstrates equivalent meaning and distinguishes incompatible semantics.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W1-PB-09</code></nobr>, <nobr><code>W1-PB-10</code></nobr>, <nobr><code>W1-PB-11</code></nobr>, <nobr><code>W1-PB-06</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w1-pb-13"></a>

#### <nobr><code>W1-PB-13</code></nobr>

**Status:** waiting

**Requirement contribution:** W1 runs the documented applications and validates fresh reload. Independent review belongs to the controller.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W2-PB-04</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w1-pb-14"></a>

#### <nobr><code>W1-PB-14</code></nobr>

**Status:** waiting

**Requirement contribution:** W1 proves and exercises the parent and fresh-reader decision on device and host records.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W2-PB-05</code></nobr>, <nobr><code>W1-PB-06</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w1-pb-15"></a>

#### <nobr><code>W1-PB-15</code></nobr>

**Status:** waiting

**Requirement contribution:** W1 proves translation under explicit source and binding assumptions and checks actual adapters.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W1-PB-12</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w1-pb-16"></a>

#### <nobr><code>W1-PB-16</code></nobr>

**Status:** waiting

**Requirement contribution:** W1 freezes a correct integrated reference and all comparisons with controller and private application attestations.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W1-PB-13</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w1-pb-17"></a>

#### <nobr><code>W1-PB-17</code></nobr>

**Status:** waiting

**Requirement contribution:** W1 conducts round 1 and preserves the experiment and rollback record.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W1-PB-16</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w1-pb-18"></a>

#### <nobr><code>W1-PB-18</code></nobr>

**Status:** waiting

**Requirement contribution:** W1 conducts round 2 and preserves the experiment and rollback record.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W1-PB-17</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w1-pb-19"></a>

#### <nobr><code>W1-PB-19</code></nobr>

**Status:** waiting

**Requirement contribution:** W1 conducts round 4 and preserves the experiment and rollback record.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W2-PB-06</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w1-pb-20"></a>

#### <nobr><code>W1-PB-20</code></nobr>

**Status:** waiting

**Requirement contribution:** W1 scores the frozen comparisons and retains each holdout result including failures.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W1-PB-19</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w1-pb-21"></a>

#### <nobr><code>W1-PB-21</code></nobr>

**Status:** drafting

**Requirement contribution:** Amendment A adds exact decision evidence, saved diagnostics, checked summaries and report projections to PB-04. Revalidate against the integrated compiler after PB-06.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W1-PB-04</code></nobr>

**Next action:** Run the current PairBlock plan.

<a id="w2-pb-01"></a>

#### <nobr><code>W2-PB-01</code></nobr>

**Status:** waiting

**Requirement contribution:** W2 executes and traces all five optimizations against published interface fixtures.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W1-PB-06</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w2-pb-02"></a>

#### <nobr><code>W2-PB-02</code></nobr>

**Status:** waiting

**Requirement contribution:** W2 proves the arithmetic, checks correspondence and demonstrates both GPU paths.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W2-PB-01</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w2-pb-03"></a>

#### <nobr><code>W2-PB-03</code></nobr>

**Status:** waiting

**Requirement contribution:** W2 verifies device parity and reports measured cost, including fallbacks.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W2-PB-02</code></nobr>, <nobr><code>W1-PB-06</code></nobr>, <nobr><code>W1-PB-14</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w2-pb-04"></a>

#### <nobr><code>W2-PB-04</code></nobr>

**Status:** waiting

**Requirement contribution:** W2 exercises all three frontend paths on both real backend classes.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W2-PB-03</code></nobr>, <nobr><code>W1-PB-12</code></nobr>, <nobr><code>W1-PB-15</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w2-pb-05"></a>

#### <nobr><code>W2-PB-05</code></nobr>

**Status:** waiting

**Requirement contribution:** W2 binds reviewed CUDA builds and vendor dispatches to hardware observations.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W2-PB-02</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w2-pb-06"></a>

#### <nobr><code>W2-PB-06</code></nobr>

**Status:** waiting

**Requirement contribution:** W2 conducts round 3 and preserves the experiment and rollback record.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W1-PB-18</code></nobr>

**Next action:** Wait for the declared dependencies.

<a id="w2-pb-07"></a>

#### <nobr><code>W2-PB-07</code></nobr>

**Status:** waiting

**Requirement contribution:** W2 scores the frozen comparisons and retains each holdout result including failures.

**Plan:** None

**Current receipt:** None

**Dependencies:** <nobr><code>W1-PB-19</code></nobr>

**Next action:** Wait for the declared dependencies.


### Requirements

| Requirement | Claim | Progress | Verifiers | PairBlocks |
|---|---|---|---|---|
| <nobr><code>API-01</code></nobr> | Preserve @metric, measure, stage metrics, record, plan and execution.run. Detect eligible stateless array functions automatically. Require no portability, frontend, device or optimization switches. | in_progress | <nobr><code>VR-ENTRY</code></nobr> | <nobr><code>W1-PB-07</code></nobr> |
| <nobr><code>API-02</code></nobr> | Expose portable.compile and portable.evaluate as thin calls into the managed planner and evaluator. Preserve the lower-level expression, plan and verification API. Keep worker dispatch and receipt management private. Let users retrieve and audit a saved metric by its ID. | in_progress | <nobr><code>VR-TOOLS</code></nobr> | <nobr><code>W1-PB-07</code></nobr> |
| <nobr><code>API-03</code></nobr> | Run the documented examples in a clean checkout through the managed and standalone APIs. Cover direct use, pass-through, authentication, cross-library parity, old records and reported status. | planned | <nobr><code>VR-ADOPTION</code></nobr> | <nobr><code>W1-PB-13</code></nobr> |
| <nobr><code>BE-01</code></nobr> | Consume one checked, typed request independently of the authoring library. Select a proved plan and reconstruct every requested output with verified provenance on CPU or GPU. | planned | <nobr><code>VR-DEVICE</code></nobr> | <nobr><code>W2-PB-04</code></nobr> |
| <nobr><code>BE-02</code></nobr> | Use one CUDA C++ backend built by nvcc for custom kernels and cuBLAS for dense proposals. Bind device evidence to the compiled implementation and checked model. | planned | <nobr><code>VR-BINARY</code></nobr> | <nobr><code>W2-PB-05</code></nobr> |
| <nobr><code>CERT-01</code></nobr> | Rebuild ordered uses and certify every requested field in the parent and at fresh reload from authenticated operands without trusting device intervals or worker agreement. | planned | <nobr><code>VR-INDEPENDENT</code></nobr> | <nobr><code>W1-PB-14</code></nobr> |
| <nobr><code>CSE-01</code></nobr> | Retain each immutable request and its complete ordered occurrence list. Resolve and authenticate every binding independently before permitting sharing. | complete | <nobr><code>VR-USE</code></nobr> | <nobr><code>W1-PB-02</code></nobr> |
| <nobr><code>CSE-02</code></nobr> | Within one authorized workload and worker, give each structurally identical pure calculation one logical node, regardless of its consuming argument role. Require exact structural comparison on every hash hit. | complete | <nobr><code>VR-KEY</code></nobr> | <nobr><code>W1-PB-02</code></nobr> |
| <nobr><code>CSE-03</code></nobr> | Prove that expanding the shared graph with the use map recovers each bound request before algebraic rewrites. Prove equal exact results and rejections for every admitted operator. | complete | <nobr><code>VR-GRAPH</code></nobr> | <nobr><code>W1-PB-02</code></nobr> |
| <nobr><code>CSE-04</code></nobr> | Discover identical calculations across the full authorized workload before any split by shape, batch, tile or device. A batching decision may neither create equality nor limit discovery. | complete | <nobr><code>VR-ORDER</code></nobr> | <nobr><code>W1-PB-03</code></nobr> |
| <nobr><code>CSE-05</code></nobr> | Each authorized worker must build and check its own graph. Before publication, verify both traces and every result against the original plan and inputs. Ordinary loads must authenticate the previously verified publication against an independently retained identity without reading the source or evaluating the metric. Explicit audits must reconstruct the calculation from original evidence and independently verify every ordered use and result. | complete | <nobr><code>VR-REPLAY</code></nobr> | <nobr><code>W1-PB-04</code></nobr> |
| <nobr><code>DIAG-01</code></nobr> | Save independent questions, selection policies, group membership, exclusions, decisions and verified summary IDs over reusable measurements. | in_progress | <nobr><code>VR-FINDING</code></nobr> | <nobr><code>W1-PB-21</code></nobr> |
| <nobr><code>DIAG-02</code></nobr> | Persist the exact mean and reversal fraction as a verified metric result. Keep the denominator, ties, contributing addresses and exclusion reasons. Return undefined for empty eligible groups. | in_progress | <nobr><code>VR-AGGREGATE</code></nobr> | <nobr><code>W1-PB-21</code></nobr> |
| <nobr><code>FE-01</code></nobr> | Select a frontend from the actual callable and bound types. Check a complete, pure, statically admitted expression against the original source, resolved operations and frozen inputs before portable optimization. | planned | <nobr><code>VR-CAPTURE</code></nobr> | <nobr><code>W1-PB-08</code></nobr> |
| <nobr><code>FE-02</code></nobr> | Translate the agreed PyTorch subset through torch.fx symbolic capture, preserving operator overloads, options, shapes, bindings and requested outputs. | planned | <nobr><code>VR-TORCH</code></nobr> | <nobr><code>W1-PB-09</code></nobr> |
| <nobr><code>FE-03</code></nobr> | Translate the agreed NumPy subset using symbolic arrays with validated ufunc, array-function and method dispatch. Preserve NumPy arguments and options. | planned | <nobr><code>VR-NUMPY</code></nobr> | <nobr><code>W1-PB-10</code></nobr> |
| <nobr><code>FE-04</code></nobr> | Read a closed JAX expression using jax.make_jaxpr with abstract shape and dtype inputs. Preserve parameters, constants, transformations and user output order. | planned | <nobr><code>VR-JAX</code></nobr> | <nobr><code>W1-PB-11</code></nobr> |
| <nobr><code>FE-05</code></nobr> | Require the same typed mathematical expression for equivalent admitted inputs across the three frontends. Preserve separate source and extraction evidence. | planned | <nobr><code>VR-PARITY</code></nobr> | <nobr><code>W1-PB-12</code></nobr> |
| <nobr><code>FE-06</code></nobr> | For every admitted binding, prove equivalence of the checked typed request and the restricted source semantics, including ordered outputs and rejection. | planned | <nobr><code>VR-SOURCE</code></nobr> | <nobr><code>W1-PB-15</code></nobr> |
| <nobr><code>GPU-01</code></nobr> | Use the original ordered, nonempty list of calls and each complete exact report as the specification. Reject an invalid batch as a unit. | complete | <nobr><code>VR-BATCH</code></nobr> | <nobr><code>W1-PB-01</code></nobr> |
| <nobr><code>GPU-02</code></nobr> | Prove that regrouping, tiling, padding removal, remapping and shared evaluation preserve every ordered call result, all original uses and the specified failure boundary. | complete | <nobr><code>VR-TILE</code></nobr> | <nobr><code>W1-PB-03</code></nobr> |
| <nobr><code>GPU-03</code></nobr> | Choose among semantically proved plans for the original request. Integrate plan selection into both workers and retain the exact reference path for unmatched valid formulas. Derive optimized plans automatically from typed expressions, requested outputs and independently proved general transformations. Eligibility must be invariant under application changes and consistent renaming of metrics, roles and output labels that preserve all bindings. Demonstrate equivalent requests from unrelated applications. Select a minimum-cost legal candidate under the declared cost model. | in_progress | <nobr><code>VR-PLAN</code></nobr> | <nobr><code>W1-PB-06</code></nobr> |
| <nobr><code>GPU-04</code></nobr> | Force, disable and automatically select each supported optimization independently. Require real device traces, correct reconstruction and comparison against the reference for every enabled combination under test. | planned | <nobr><code>VR-PACK</code></nobr>, <nobr><code>VR-FUSE</code></nobr>, <nobr><code>VR-MEM</code></nobr>, <nobr><code>VR-GRAM</code></nobr> | <nobr><code>W2-PB-01</code></nobr> |
| <nobr><code>GPU-05</code></nobr> | Require both a custom exact multiword GPU implementation and a certified floating-point GPU path with independently verified bounds and exact fallback. | planned | <nobr><code>VR-WIDE</code></nobr>, <nobr><code>VR-FAST</code></nobr> | <nobr><code>W2-PB-02</code></nobr> |
| <nobr><code>GPU-06</code></nobr> | Require bitwise parity on supported execution paths, exact failure and identity parity, fresh reload and measured device and end-to-end costs. | planned | <nobr><code>VR-COST</code></nobr> | <nobr><code>W2-PB-03</code></nobr> |
| <nobr><code>MR-01</code></nobr> | Preserve ordered names, exact operands, rounded bits and distinct authorized field addresses. Require a name for multi-field scalar use. | in_progress | <nobr><code>VR-MEASUREMENT</code></nobr> | <nobr><code>W1-PB-21</code></nobr> |
| <nobr><code>OPT-01</code></nobr> | Run controlled optimization round 1. Require first-call and warm measurements of imports, initialization, authoring, transport, serialization and publication. Require the private reference receipt before tuning. | planned | <nobr><code>VR-HOST</code></nobr> | <nobr><code>W1-PB-17</code></nobr> |
| <nobr><code>OPT-02</code></nobr> | Run controlled optimization round 2. Count every occurrence, distinct node, recomputation, copy and batch. Compare sharing on and off independently of batching with matched work. | planned | <nobr><code>VR-GRAPH-COST</code></nobr> | <nobr><code>W1-PB-18</code></nobr> |
| <nobr><code>OPT-03</code></nobr> | Run controlled optimization round 3. Capture launches, transfers, allocation and eviction, widths, fusion, GEMM, actual accepted intervals and retry counts. Compare forceable paths and final automatic routing on the device. | planned | <nobr><code>VR-TUNE-DEVICE</code></nobr> | <nobr><code>W2-PB-06</code></nobr> |
| <nobr><code>OPT-04</code></nobr> | Run controlled optimization round 4. Compare parent verification and fresh reload separately with full canonical checking on the same repeated workloads and proposals. Include rejected shortcuts and exact retries. Reprofile the complete request. Include checker comparisons in the final holdout. | planned | <nobr><code>VR-VERIFY-COST</code></nobr> | <nobr><code>W1-PB-19</code></nobr> |
| <nobr><code>PERF-01</code></nobr> | After correctness, preserve an unchanged working reference and preregister the comparison matrix, raw measurements, timing boundaries, holdout and budgets before optimizing. | planned | <nobr><code>VR-MATRIX</code></nobr> | <nobr><code>W1-PB-16</code></nobr> |
| <nobr><code>PERF-02</code></nobr> | Rerun the fastest eligible historical verified cosine implementations with matched inputs and publication, independent reload and rendering. Beat first call, repeated service and grouped throughput separately. Check the individual warm p95 too. Beat canonical parent and reload verification independently on the repeated workload. No reuse across unauthorized scopes. | planned | <nobr><code>VR-INCUMBENT</code></nobr> | <nobr><code>W1-PB-20</code></nobr> |
| <nobr><code>PERF-03</code></nobr> | Require independent wins against all mandatory NumPy, PyTorch and JAX contenders. Measure synchronized arithmetic and user-visible time separately, then same-deliverable studies where applicable. Keep raw native opponents even when answers differ, report bit and decision differences and distinguish timing from equivalence. No framework or workload can offset another loss. | planned | <nobr><code>VR-LIBRARIES</code></nobr> | <nobr><code>W2-PB-07</code></nobr> |
| <nobr><code>PROJ-01</code></nobr> | Map a keyed matrix or a candidate tensor with a matching assignment matrix to typed values. Preserve each authenticated source occurrence independently of its local position. | complete | <nobr><code>VR-MAP</code></nobr> | <nobr><code>W1-PB-01</code></nobr> |
| <nobr><code>RAT-01</code></nobr> | Extend the versioned language with rational literals, authenticated scalar inputs, multiplication and partial division. Preserve all seven v1 constructors, decoder behavior and saved results. | complete | <nobr><code>VR-SCALAR</code></nobr> | <nobr><code>W1-PB-05</code></nobr> |
| <nobr><code>RAT-02</code></nobr> | Provide typed selection, indexing, aligned coordinate operations, exact sum, product and count. Derive mean, dot product, integer powers, population variance and squared distance compositionally. | complete | <nobr><code>VR-DERIVE</code></nobr> | <nobr><code>W1-PB-05</code></nobr> |
| <nobr><code>RAT-03</code></nobr> | Run the new formulas through the same worker, sharing, optimization and replay checks as v1. Preserve the exact domain of definition, all input uses and the final rounding rule. | in_progress | <nobr><code>VR-V2</code></nobr> | <nobr><code>W1-PB-06</code></nobr> |
| <nobr><code>ROUTE-01</code></nobr> | Before certification, classify each complete metric call as portable or native. For valid unsupported code, run the whole original callable on its original framework under the existing lifecycle and disclose the reason. | in_progress | <nobr><code>VR-NATIVE</code></nobr> | <nobr><code>W1-PB-07</code></nobr> |
| <nobr><code>ROUTE-02</code></nobr> | Keep admitted calculations on verified paths. An explicit capability miss can select an exact CPU implementation. Invalid inputs, failed verification or a broken compiler can never authorize native fallback. | planned | <nobr><code>VR-STOP</code></nobr> | <nobr><code>W1-PB-08</code></nobr> |
| <nobr><code>ROUTE-03</code></nobr> | Save and surface the actual route, guarantee, reason, runtime, revision and measured outputs in the measurement, report and exported evidence. Keep native provenance without claiming portable bits. | planned | <nobr><code>VR-STATUS</code></nobr> | <nobr><code>W1-PB-08</code></nobr> |
| <nobr><code>RPT-01</code></nobr> | Compose tables and figures from saved diagnostic results. Preserve the diagnostic, group, verified field, summary and contributing addresses of each ordered cell or mark. | in_progress | <nobr><code>VR-VIEW</code></nobr> | <nobr><code>W1-PB-21</code></nobr> |

### Verification rules

| Rule | Requirements | Acceptance conditions | Success case | Rejection cases |
|---|---|---|---|---|
| <nobr><code>VR-ADOPTION</code></nobr> | <nobr><code>API-03</code></nobr> | Run the exact documented source from installation through plan, real execution.run, a mixed report and fresh reload. Include an authenticated group selection and an ordinary native calculation. Check a plain notebook function and a saved plan. Keep optional framework imports lazy.<br>Fail on required flags, special tensor classes in a metric body, handwritten expression trees, a missing supported adapter or a displayed guarantee different from the stored one. Repeat with each framework installed alone for its own direct and supported cases.<br>VIPER controls only managed measurements and explicit standalone requests. In a real PyTorch stage exercise unrecorded calls before and after a managed call. Require the original callable, gradients, devices, exceptions and training step to match the direct control. No global redirection, implicit measurement, retraining or repeated forward pass. Compare parameter updates and invocation counts. Record no observations for unrecorded direct calls.<br>For a certified restart score, observe zero calls of the original metric on real tensors across planning, managed execution, standalone evaluation and fresh replay. Require two isolated checked executions with independent evidence and parent validation. Check both an initial capture and reuse under unchanged guards. Revalidate on changed source or bindings. No hidden eager reference, even when discarded.<br>Count actual invocations independently of the production log. A valid unsupported stateless measurement runs the original once per scheduled invocation with native status and no symbolic attempt on effectful code. An inconsistent capture, failed claimed authentication or rejected certificate must fail without replay through native Python. Prove the route and invocation invariants over the modeled event sequence and test that the production event record matches independent instrumentation.<br>Independently observe data-bearing numerical dispatch for the whole managed and standalone request, including the gap after capture, specialization hits and fresh reload. Reconcile each operation to the approved plan, purpose, process and authorized checking or recovery step. Test tracing and real dispatch across all participating threads, child processes and asynchronous device work through completion. Reject missing observer coverage. Inject an extra FX GraphModule run on real groups and discard its output, first after capture and then on cache reuse. Reject both even with zero eager calls to the original function and identical reports.<br>Lean 4.37.0 · API-03 · Portable.Certification.Interface.measured_execution_boundary · VR-ADOPTION. Prove the complete claim under section 6. Every accepted study and standalone trace satisfies the documented workflow. Direct training is unaffected. All data-bearing operations belong to the authorized plan, checking or recovery. No shadow evaluation, extra forward pass, unobserved work or invalid certification is permitted. Premises include Runtime Execution Device. Production check — Use independent observers across threads, processes, caches and devices through completion. Inject discarded FX executions. Compare gradient and parameter updates, mixed reports and replay from a clean checkout. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_fresh_checkout_mixed_study](../tests/test_portable_metric_api.py) | [test_manual_ir_required](../tests/test_portable_metric_api.py)<br>[test_stale_documentation](../tests/test_portable_metric_api.py)<br>[test_invented_portability](../tests/test_portable_metric_api.py)<br>[test_eager_shadow_score](../tests/test_portable_metric_api.py)<br>[test_intercept_training_call](../tests/test_portable_metric_api.py)<br>[test_rerun_forward_for_evidence](../tests/test_portable_metric_api.py)<br>[test_native_after_certificate_failure](../tests/test_portable_metric_api.py)<br>[test_discarded_graph_after_capture](../tests/test_portable_metric_api.py)<br>[test_discarded_graph_on_cache_hit](../tests/test_portable_metric_api.py)<br>[test_unobserved_dispatch_thread](../tests/test_portable_metric_api.py) |
| <nobr><code>VR-AGGREGATE</code></nobr> | <nobr><code>DIAG-02</code></nobr> | Compare the exact mean and strictly negative count against Lean before rounding once. Exercise negative underflow, a true tie, double rounding, wholly excluded groups, mismatched decisions and changed denominators.<br>Lean 4.37.0 · DIAG-02 · Portable.Certification.Scientific.exact_summary · VR-AGGREGATE. Prove the complete claim under section 6. Production check — Compare the exact mean and strictly negative count against Lean before rounding once. Exercise negative underflow, a true tie, double rounding, wholly excluded groups, mismatched decisions and changed denominators. Retain the production mapping, kernel replay, axiom audit and both case outcomes. | [test_summary_evidence](../tests/test_portable_scientific.py) | [test_bad_denominator](../tests/test_portable_scientific.py) |
| <nobr><code>VR-BATCH</code></nobr> | <nobr><code>GPU-01</code></nobr> | Prove that acceptance is equivalent to evaluating each call separately in caller order, including rejection. Replay the audited Lean theorem against serialized worker replies.<br>Preserve \[9, 4\] with equal values. Reject empty input, duplicate ordinals, mismatched formula, constants, positions, column order or fields, an invalid last call, overflow, omitted or extra replies and reordered IDs.<br>Define batch validity first. Prove acceptance iff the batch is structurally well formed and compatible and separate evaluation gives the proposed complete ordered reports for every call. Prove rejection of malformed batches independently. Two individually valid calls with different constants must fail as one forced batch and can be dispatched as two valid batches.<br>Lean 4.37.0 · GPU-01 · Portable.Certification.Batch.batch_acceptance_iff · VR-BATCH. Prove the complete claim under section 6. A batch succeeds exactly when it is nonempty, structurally valid and compatible and each individual evaluation succeeds with its requested report in caller order. Any failure rejects the batch. Premises include Core. Production check — Decode worker messages independently, compare to ordered single calls, including incompatible successes, duplicate ordinals and a bad final field. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_preserve_selection_9_4](../tests/test_portable_batch.py) | [test_invalid_batch](../tests/test_portable_batch.py)<br>[test_swapped_equal_replies](../tests/test_portable_batch.py)<br>[test_changed_bit](../tests/test_portable_batch.py)<br>[test_incompatible_valid_calls](../tests/test_portable_batch.py) |
| <nobr><code>VR-BINARY</code></nobr> | <nobr><code>BE-02</code></nobr> | Pin kernel source, compiler, flags, loaded image, hardware, runtime, library build, selected algorithm, precision, buffers and launch shape. Require actual CUDA launches for all five optimization controls wherever applicable. Exercise exact multiword and certified fast paths with forced fallbacks.<br>Check compiled results and intermediate carries against the audited Lean arithmetic and schedule model across layouts, boundary cases and reduction trees. Reject missing correspondence or unmodeled rounding. Keep independent per-answer verification for every dispatch. State separately what is proved and what is tested.<br>Lean 4.37.0 · BE-02 · Portable.Certification.Device.dispatch_identified · VR-BINARY. Prove the complete claim under section 6. Every accepted dispatch binds the actual reviewed CUDA image or vendor invocation, configuration, algorithm, memory ranges and permitted operations to the inspected variant. Missing or conflicting identity rejects. Arithmetic certification remains an independent obligation. Premises include Device. Production check — Observe the loaded image and launches independently of the requested plan. Compare intermediate traces, flags and vendor configuration against pinned builds and the model. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_match_executed_kernel_and_spec](../tests/test_portable_cuda_binary.py) | [test_wrong_binary](../tests/test_portable_cuda_binary.py)<br>[test_stale_driver](../tests/test_portable_cuda_binary.py)<br>[test_unsupported_math_mode](../tests/test_portable_cuda_binary.py)<br>[test_missing_launch](../tests/test_portable_cuda_binary.py)<br>[test_unsafe_intermediate](../tests/test_portable_cuda_binary.py) |
| <nobr><code>VR-CAPTURE</code></nobr> | <nobr><code>FE-01</code></nobr> | Pin source and helper identities, frontend and library versions, input dtypes, shapes, labels, exact constants, argument order, defaults, output names, original use paths and arithmetic version. Permit tracing only after conservative eligibility checks. Route unknown effects, data-dependent Python branches and ambiguous mixed frameworks natively before speculative execution.<br>Use an independent source-to-operation correspondence check and audited Lean decoding and lowering rules. Compare both against approved typed golden trees, including repeated children, specialized shape guards, closures and signed constants. Reject conflicting evidence, modified constants or dropped uses. A trace, equal sample outputs or a framework name alone gives no proof of correspondence.<br>Lean 4.37.0 · FE-01 · Portable.Certification.Translation.admission_before_capture · VR-CAPTURE. Prove the complete claim under section 6. Admission requires resolved identity and guarded, pure, supported source and bindings before capture. Unsupported valid cases take the native route before unsafe execution. Every admitted operation and use is accounted for and conflicts reject. Premises include Runtime Source. Production check — Observe classification and actual capture order, callable resolution, defaults and guards. Inject hidden effects, ambiguous libraries and a forged trace. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_source_trace_and_typed_tree](../tests/test_portable_capture.py) | [test_lost_operand](../tests/test_portable_capture.py)<br>[test_hidden_constant](../tests/test_portable_capture.py)<br>[test_effects_during_probe](../tests/test_portable_capture.py)<br>[test_unsupported_branch_frozen](../tests/test_portable_capture.py) |
| <nobr><code>VR-COST</code></nobr> | <nobr><code>GPU-06</code></nobr> | Use identical inputs for canonical CPU, optimized CPU, exact GPU, certified GPU and automatic runs on applicable formulas. Include isolated on and off controls. Require zero discrepancies in verified outputs, owners, ordered uses or rejections.<br>Retain repetitions, cold and warm distributions, transfers, peak memory, synchronized device time and end-to-end time through both workers, verification, persistence and fresh reload. Include slowdowns, hardware identity, skips and fallback counts. A skipped, unsupported or CPU-only run leaves the corresponding device claim open.<br>Lean 4.37.0 · GPU-06 · Portable.Certification.Device.parity_cost_complete · VR-COST. Prove the complete claim under section 6. All required supported paths agree on ordered bits, failures, bindings and fresh verification. Accepted cost reports account for every specified path, repetition and timing boundary including work on recovery. A missing device case cannot pass. Premises include Device Timing. Production check — Reconcile paired CPU and device outputs, events, memory and complete wall times through publication and reload. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_cold_warm_and_reload](../tests/test_portable_gpu_parity.py) | [test_cpu_only](../tests/test_portable_gpu_parity.py)<br>[test_false_parity](../tests/test_portable_gpu_parity.py) |
| <nobr><code>VR-DERIVE</code></nobr> | <nobr><code>RAT-02</code></nobr> | Prove named operations agree with their expansions including domain checks. Compare reductions at several lengths including zero under the approved policy. Empty sum and count give zero and empty product gives one with declared shape. Singleton population variance is zero. A valid base to power zero gives one, even for zero. Validate all arguments before simplifying or counting. Test a literal-only v2 request and preserve v1 input rules. Test negatives, zero and positive integer exponents. Check scalar and coordinatewise reductions on a metric other than restart separation.<br>Reject mismatched labels, an invalid index, duplicate selection positions, empty mean or variance and zero raised to a negative power. Preserve every original use, including both operands of a quotient. Reject any rewrite that hides an undefined argument.<br>In v2 require distinct coordinate names at construction, wire decoding and binding for every named vector, including literal-only tabulations. Reject two coordinates named x even when values agree. This rule concerns coordinate names, independently of authorized repetitions of values or members. Preserve the v1 format.<br>Validate the structure, types, labels, effects and authenticated external bindings of map and zipWith bodies even for empty sequences. Evaluate arithmetic in the body exactly once logically per applied element, never for a missing element. In the typed language count(map(empty, x => 1/0)) is zero for a well-typed body. On a singleton the same calculation fails. An unbound or malformed body always fails. Preserve failures from strict external arguments even when a mapped sequence is empty. This rule concerns an IR body, not arbitrary Python evaluation.<br>Lean 4.37.0 · RAT-02 · Portable.Certification.Rational.collection_expansions · VR-DERIVE. Prove the complete claim under section 6. Every well-typed selection, index, aligned map, zip, count, reduction and derived operation equals its specified expansion with the same domain. Validate all bindings and strict arguments. Apply bodies only to actual members. Reject ambiguous names and invalid applications. Premises include Source. Production check — Exercise the decoded operations and expansions on empty and singleton inputs, powers, repeated uses, invalid labels and divisions. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_agreement_with_expansions](../tests/test_portable_reductions.py) | [test_bad_member](../tests/test_portable_reductions.py)<br>[test_bad_domain](../tests/test_portable_reductions.py)<br>[test_unsafe_simplification](../tests/test_portable_reductions.py)<br>[test_ambiguous_literal_coordinate](../tests/test_portable_reductions.py)<br>[test_empty_map_invented_failure](../tests/test_portable_reductions.py)<br>[test_empty_map_unbound_capture](../tests/test_portable_reductions.py)<br>[test_ignored_applied_failure](../tests/test_portable_reductions.py) |
| <nobr><code>VR-DEVICE</code></nobr> | <nobr><code>BE-01</code></nobr> | Exercise all three frontends on verified CPU and actual GPU paths for the common eligible fixtures. Include NumPy-authored GPU execution. Compare exact answers and field ordering, proof references, complete bindings and reload. Preserve independent worker records. Log requested and actual backend separately.<br>Separate native execution from exact CPU recovery. Reject raw Python re-evaluation as a certificate, a missing dispatch trace, a native field misrepresented as verified or an unauthorized device. Triple support needs all three installed frontend runs and device evidence.<br>Lean 4.37.0 · BE-01 · Portable.Certification.Planning.backend_reconstructs_request · VR-DEVICE. Prove the complete claim under section 6. Every approved backend choice implements the same authenticated request, reconstructs all ordered fields and preserves proof and route identities, failures and exact recovery independently of frontend. All required library and device combinations have real executions. Premises include Execution Device. Production check — Join adapter, plan, worker, device and fresh replay evidence and validate the requested and observed paths independently. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_three_by_two_device_matrix](../tests/test_portable_frontend_backend.py) | [test_backend_retrace](../tests/test_portable_frontend_backend.py)<br>[test_wrong_device_label](../tests/test_portable_frontend_backend.py)<br>[test_ignored_native_status](../tests/test_portable_frontend_backend.py) |
| <nobr><code>VR-ENTRY</code></nobr> | <nobr><code>API-01</code></nobr> | Run the documented restart metric with native tensors and through a real stage using authenticated groups. Preserve direct-call return type, device, dtype, exceptions and gradients. Require the unchanged decorator to return the original callable. Inspect persisted results from execution.run, including their route.<br>Add a versioned array signature without injecting a context. Preserve legacy context, stateful and entity signatures, config, joint rules, epoch and step. Exercise measure, signature freeze, loaded plans and record. Reject an altered signature or binding. A direct call or synthetic stub alone cannot close this rule.<br>Lean 4.37.0 · API-01 · Portable.Certification.Interface.ordinary_entry_preserved · VR-ENTRY. Prove the complete claim under section 6. The documented decorator preserves the callable. Valid direct and managed declarations have the specified signatures, behavior, gradients, errors and recording lifecycle. Eligible stateless functions need no user switches or injected context. Invalid declarations reject. Premises include Runtime. Production check — Exercise actual registration, signature resolution, stage binding, record and reload alongside direct controls for native tensors and legacy metrics. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_ordinary_stage_and_direct_calls](../tests/test_portable_metric_api.py) | [test_decorator_wraps_function](../tests/test_portable_metric_api.py)<br>[test_injected_context](../tests/test_portable_metric_api.py)<br>[test_signature_substitution](../tests/test_portable_metric_api.py) |
| <nobr><code>VR-FAST</code></nobr> | <nobr><code>GPU-05</code></nobr> | Validate the enclosure against the device operations, conversions, reduction tree, rounding and fusion. Prove acceptance only when the entire interval rounds to one binary64 encoding. Check signed zero and exact ties. Establish the exact sign separately where used.<br>Demonstrate real GPU fast acceptances and forced ambiguous intervals that retry exactly. Reject false certificates and wrong accepted bits. Record exact retries, invalid bounds and fast acceptances separately. Zero fast acceptances cannot pass.<br>Lean 4.37.0 · GPU-05 · Portable.Certification.Arithmetic.accelerated_arithmetic_correct · VR-WIDE, VR-FAST. Prove the complete claim under section 6. Both arithmetic paths implement the same exact result and rejection policy. Prove safe widths and carries for every intermediate and schedule, enclosure containment and unique rounding with exact signs. Ambiguity requires exact retry. False evidence rejects. Premises include Device. Production check — Match compiled integer intermediates and floating operations to proved variants. Require distinct observed fast acceptances and exact retries, including extreme exponents and odd reductions. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_certify_and_retry](../tests/test_portable_arithmetic.py) | [test_false_bound](../tests/test_portable_arithmetic.py)<br>[test_wrong_sign](../tests/test_portable_arithmetic.py) |
| <nobr><code>VR-FINDING</code></nobr> | <nobr><code>DIAG-01</code></nobr> | Bind every subject to its original address in group order. Reopen two policies independently. Reject duplicate subjects, duplicate measurements in one group and equal-valued substitutions.<br>Lean 4.37.0 · DIAG-01 · Portable.Certification.Scientific.group_spec · VR-FINDING. Prove the complete claim under section 6. Production check — Bind every subject to its original address in group order. Reopen two policies independently. Reject duplicate subjects, duplicate measurements in one group and equal-valued substitutions. Retain the production mapping, kernel replay, axiom audit and both case outcomes. | [test_recursive_report](../tests/test_portable_scientific.py) | [test_reject_substitution](../tests/test_portable_scientific.py) |
| <nobr><code>VR-FUSE</code></nobr> | <nobr><code>GPU-04</code></nobr> | Compare a real fused kernel against the same unfused operations. Require fewer launches for the designated fixture. Retain kernel names, launch counts, intermediate bytes, synchronized timings and identical verified outputs.<br>Fail a forced fusion test when only the unfused sequence ran, even if the rounded result agrees.<br>Lean 4.37.0 · GPU-04 · Portable.Certification.Device.optimization_controls · VR-PACK, VR-FUSE, VR-MEM, VR-GRAM. Prove the complete claim under section 6. For every required control combination the accepted trace realizes the selected sharing, batching, fusion, residency and dense execution modes with exact reconstruction. Every forced path runs or fails its control. Each required observation in all four rules must hold. Premises include Device. Production check — Correlate physical work and buffers with plan IDs, paired controls, launch and transfer logs. Bind one logical Gram multiplication per forced worker to its 361 raw entries and 171 recovered pairs. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_fewer_kernel_launches](../tests/test_portable_gpu.py) | [test_false_fusion](../tests/test_portable_gpu.py) |
| <nobr><code>VR-GRAM</code></nobr> | <nobr><code>GPU-04</code></nobr> | From ordinary pair requests recognize a dense 19 by 2000 matrix X and execute one GPU matrix multiplication X times its transpose. Trace the actual multiplication. Check all 361 entries against exact references after certification or logged correction, including diagonals and symmetry. Extract the 171 unique unordered pairs in caller order and compare sparse execution.<br>Verify cosine separately with both exact squared norms, zero-norm policy and the existing checker. Reject reordered pairs, direct dot products substituted for cosine, or a CPU loop presented as GPU matrix multiplication.<br>Count exactly one logical dense multiplication per independent worker per forced dense panel, with distinct input authentication and output buffers. Distinguish internal vendor launches and exact retries from logical GEMMs. Bind every raw entry and position to its independent decision or correction. Unmodeled reduction order cannot justify a tree-dependent bound. A GEMM trace alone earns neither certified-fast nor fusion credit. Reject cross-worker result reuse.<br>Lean 4.37.0 · GPU-04 · Portable.Certification.Device.optimization_controls · VR-PACK, VR-FUSE, VR-MEM, VR-GRAM. Prove the complete claim under section 6. For every required control combination the accepted trace realizes the selected sharing, batching, fusion, residency and dense execution modes with exact reconstruction. Every forced path runs or fails its control. Each required observation in all four rules must hold. Premises include Device. Production check — Correlate physical work and buffers with plan IDs, paired controls, launch and transfer logs. Bind one logical Gram multiplication per forced worker to its 361 raw entries and 171 recovered pairs. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_recognize_dense_pairs](../tests/test_portable_gpu.py) | [test_substitute_pair](../tests/test_portable_gpu.py)<br>[test_unit_norm_assumption](../tests/test_portable_gpu.py)<br>[test_shared_gram_output](../tests/test_portable_gpu.py)<br>[test_unbound_raw_gram_entry](../tests/test_portable_gpu.py) |
| <nobr><code>VR-GRAPH</code></nobr> | <nobr><code>CSE-03</code></nobr> | Check acyclicity, ordered children, node types, exact field roots and one use per original path. Audit structural reconstruction and evaluation theorems in Lean. Reject cycles, forward references in the serialized topological order, missing edges or extra roots.<br>Exercise repeated means, vector differences and nested scalar expressions. Compare values before rounding. Structural sharing alone never cancels a check or rewrites an operator.<br>Lean 4.37.0 · CSE-03 · Portable.Certification.Sharing.expansion_preserves_request · VR-GRAPH. Prove the complete claim under section 6. Expanding the checked acyclic graph along its use map reconstructs every original field tree before rewrites. For every admitted operator graph evaluation and tree evaluation agree exactly, including undefined inputs and rejection. Premises include Core. Production check — Compare decoded graphs, expanded trees and exact evaluator results before rounding. Corrupt edges, multiplicity and roots. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_expand_every_root](../tests/test_portable_sharing.py) | [test_cycle](../tests/test_portable_sharing.py)<br>[test_wrong_edge](../tests/test_portable_sharing.py)<br>[test_forged_output_map](../tests/test_portable_sharing.py) |
| <nobr><code>VR-GRAPH-COST</code></nobr> | <nobr><code>OPT-02</code></nobr> | Count every occurrence, distinct node, recomputation, copy and batch. Compare sharing on and off independently of batching with matched work.<br>Start from the previous best correct commit. Profile, change one attributable cause, record the diff and rerun proofs, negative controls, resource checks and paired comparisons against the previous best and the original baselines. Keep raw losses and a retention or rollback decision. A documented shift of focus needs profile evidence. Preserve untouched final inputs and sessions.<br>Lean 4.37.0 · OPT-02 · Portable.Certification.Performance.sharing_round_valid · VR-GRAPH-COST. Prove the complete claim under section 6. Round two follows round one and accounts for all original uses, unique nodes, copies, recomputations and batches. Its independent controls compare matched workloads and preserve the correct incumbent or record a justified replacement. Premises include Timing Execution. Production check — Recompute counts from matched traces with sharing and batching separately toggled. Check the candidate diff and rollback record. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_round_2_evidence](../tests/test_portable_optimization_rounds.py) | [test_silently_skipped_uses](../tests/test_portable_optimization_rounds.py)<br>[test_stale_round_2](../tests/test_portable_optimization_rounds.py)<br>[test_discarded_loss_2](../tests/test_portable_optimization_rounds.py) |
| <nobr><code>VR-HOST</code></nobr> | <nobr><code>OPT-01</code></nobr> | Require first-call and warm measurements of imports, initialization, authoring, transport, serialization and publication. Require the private reference receipt before tuning.<br>Start from the previous best correct commit. Profile, change one attributable cause, record the diff and rerun proofs, negative controls, resource checks and paired comparisons against the previous best and the original baselines. Keep raw losses and a retention or rollback decision. A documented shift of focus needs profile evidence. Preserve untouched final inputs and sessions.<br>Lean 4.37.0 · OPT-01 · Portable.Certification.Performance.host_round_valid · VR-HOST. Prove the complete claim under section 6. Round one follows the private and public baseline receipts and accounts for every mandated cold and warm host interval. Its change and retention or rollback decision meet the controlled experiment policy. Premises include Timing Execution. Production check — Reconcile import, worker startup, transport and publication profiles to the actual diff, reference runs and retained revision. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_round_1_evidence](../tests/test_portable_optimization_rounds.py) | [test_unrecorded_warmup](../tests/test_portable_optimization_rounds.py)<br>[test_stale_round_1](../tests/test_portable_optimization_rounds.py)<br>[test_discarded_loss_1](../tests/test_portable_optimization_rounds.py) |
| <nobr><code>VR-INCUMBENT</code></nobr> | <nobr><code>PERF-02</code></nobr> | Rerun the fastest eligible historical verified cosine implementations with matched inputs and publication, independent reload and rendering. Beat first call, repeated service and grouped throughput separately. Check the individual warm p95 too. Beat canonical parent and reload verification independently on the repeated workload. No reuse across unauthorized scopes.<br>Use the fixed holdout after tuning, at least 32 independent randomized paired sessions per required comparison and fixed sample sizes sufficient for the frozen family. For each row require lower candidate median, one-sided paired sign test p at most 0.05 divided by total required comparisons with ties as non-wins, no p95 increase and respected resource limits. Include cold and warm cases. Preserve per-case observations, tails, budgets, skips and misses. Any mandatory loss, tie, uncertainty or missing evidence leaves the claim open.<br>On warm latency rows also require a lower pooled individual-request median with equal sample counts across paired sessions. Keep independent sessions as the units for inference. For throughput use separate paired measurements of completed wall time for the same fixed amount of work, including synchronization. Require lower aggregate elapsed time as well as the paired session tests. Do not derive throughput from median latency.<br>Lean 4.37.0 · PERF-02 · Portable.Certification.Performance.incumbent_win_iff · VR-INCUMBENT. Prove the complete claim under section 6. The incumbent gate passes exactly when all required matched historical service and canonical verification comparisons satisfy every registered speed, correctness, tail and budget rule. No single missed comparison can pass. Premises include Timing Execution. Production check — Recompute each session, request, group and fixed-work statistic from the authenticated records on matched hosts, including publication, independent reload and rendering. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_all_incumbent_wins](../tests/test_portable_performance_acceptance.py) | [test_skipped_worker](../tests/test_portable_performance_acceptance.py)<br>[test_historical_number_only](../tests/test_portable_performance_acceptance.py)<br>[test_wrong_boundary](../tests/test_portable_performance_acceptance.py)<br>[test_slower_verification](../tests/test_portable_performance_acceptance.py)<br>[test_tied_incumbent](../tests/test_portable_performance_acceptance.py)<br>[test_changed_holdout_incumbent](../tests/test_portable_performance_acceptance.py)<br>[test_aggregate_regression_incumbent](../tests/test_portable_performance_acceptance.py) |
| <nobr><code>VR-INDEPENDENT</code></nobr> | <nobr><code>CERT-01</code></nobr> | Independently derive the checked graph from the original request. Verify each distinct group sum, denominator, norm and required dot once per checking scope apart from recorded refinement, eviction and retry. Preserve both isolated executions and separate fresh replay. No cached computation across authorization boundaries.<br>Prove in Lean that every accepted report equals canonical fields and decisions or matches specified failure. Verify outward bounds from input bits, signed products, every denominator, ties, zero, overflow and exact sign. On ambiguity check the affected dependencies exactly. Reject conflicting proof or final bits. Include the independent cosine checker.<br>Compare production parent and fresh reader with the full canonical oracle. Require real bounded accepts and exact retries. Record unique work, fallbacks and costs. A copied worker interval, digest or second matching reply alone cannot certify a field.<br>Require a natural number shift k including zero in the block enclosure. Prove endpoint order, containment for signed coordinates with floor division and exact singleton intervals at k = 0. Reject negative k. Check a negative exact value at the half-minimum-subnormal boundary, including the separate mathematical sign even when the rounded magnitude is zero.<br>Lean 4.37.0 · CERT-01 · Portable.Certification.Arithmetic.independent_acceptance_iff · VR-INDEPENDENT. Prove the complete claim under section 6. The independent decision on valid evidence agrees with the canonical report and exact classifications. Invalid proofs or changed results reject. Independently derived intervals enclose the exact result for all legal shifts. Every ambiguous sign or rounding decision requires exact recovery. Premises include Source Execution. Production check — Rebuild from authenticated bytes in the parent and fresh reader. Check signed endpoints, ties, retry counts and independent work against the full oracle, including colluding workers. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_prove_checked_bounds_and_exact_retry](../tests/test_portable_independent_verification.py) | [test_forged_narrow_interval](../tests/test_portable_independent_verification.py)<br>[test_identical_bad_workers](../tests/test_portable_independent_verification.py)<br>[test_midpoint_tie](../tests/test_portable_independent_verification.py)<br>[test_changed_sign](../tests/test_portable_independent_verification.py)<br>[test_stale_group](../tests/test_portable_independent_verification.py)<br>[test_dropped_use](../tests/test_portable_independent_verification.py)<br>[test_unguarded_denominator](../tests/test_portable_independent_verification.py)<br>[test_negative_block_shift](../tests/test_portable_independent_verification.py)<br>[test_negative_tie_sign_lost](../tests/test_portable_independent_verification.py) |
| <nobr><code>VR-JAX</code></nobr> | <nobr><code>FE-04</code></nobr> | Exercise real make_jaxpr. Check input shape, dtype, weak types, configuration, closed constants, sub, integer_pow, reduce_sum, division and dot_general contraction and batch dimensions. Reconcile transformed means with original source cardinality. Restore declared field order from the source and verify output structure.<br>Unsupported effects, unmodeled nested calls, conversions and control flow must take the native route before unsafe capture. Reject stale specializations, altered constants, reordered fields and dimension substitution. Preserve direct jit and grad behavior.<br>Lean 4.37.0 · FE-04 · Portable.Certification.Translation.jax_translation_correct · VR-JAX. Prove the complete claim under section 6. For every admitted closed Jaxpr, interpreting the checked lowering agrees with the source under its guards, including constants, weak types, reduction and contraction dimensions and output order. Reject changed specializations. Premises include Runtime. Production check — Compare actual abstract traces, original parameter bindings, configurations and output structures. Check direct gradients and compilation independently. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_distance_and_restart_jaxpr](../tests/test_portable_jax_frontend.py) | [test_stale_specialization](../tests/test_portable_jax_frontend.py)<br>[test_lost_contracting_dimensions](../tests/test_portable_jax_frontend.py)<br>[test_shuffled_pytree](../tests/test_portable_jax_frontend.py) |
| <nobr><code>VR-KEY</code></nobr> | <nobr><code>CSE-02</code></nobr> | Compare resolved source identities and ordered children recursively, including operation, type, dimensions, exact parameters, interpretation, arithmetic policy and schema. Retain semantic selectors. Ignore a role name only after it has resolved.<br>Force a hash collision. Distinct keys, memberships, coordinate order, constants, policies or child order must remain distinct. A reversed dot product requires a separate equivalence proof to share. Reject a forged merge.<br>Lean 4.37.0 · CSE-02 · Portable.Certification.Sharing.interning_iff · VR-KEY. Prove the complete claim under section 6. Within one authorized process with sharing enabled, two pure subterms intern to the same logical node iff their fully resolved ordered structures agree. Consumer role alone is irrelevant. No interning crosses scopes or relies on a hash hit alone. Premises include Source. Production check — Trace key comparisons, inject collisions and compare structural classes and scope boundaries with a separate traversal. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_one_mean_two_roles](../tests/test_portable_sharing.py) | [test_collision](../tests/test_portable_sharing.py)<br>[test_unequal_source](../tests/test_portable_sharing.py)<br>[test_ordered_children](../tests/test_portable_sharing.py) |
| <nobr><code>VR-LIBRARIES</code></nobr> | <nobr><code>PERF-03</code></nobr> | Require independent wins against all mandatory NumPy, PyTorch and JAX contenders. Measure synchronized arithmetic and user-visible time separately, then same-deliverable studies where applicable. Keep raw native opponents even when answers differ, report bit and decision differences and distinguish timing from equivalence. No framework or workload can offset another loss.<br>Use the fixed holdout after tuning, at least 32 independent randomized paired sessions per required comparison and fixed sample sizes sufficient for the frozen family. For each row require lower candidate median, one-sided paired sign test p at most 0.05 divided by total required comparisons with ties as non-wins, no p95 increase and respected resource limits. Include cold and warm cases. Preserve per-case observations, tails, budgets, skips and misses. Any mandatory loss, tie, uncertainty or missing evidence leaves the claim open.<br>On warm latency rows also require a lower pooled individual-request median with equal sample counts across paired sessions. Keep independent sessions as the units for inference. For throughput use separate paired measurements of completed wall time for the same fixed amount of work, including synchronization. Require lower aggregate elapsed time as well as the paired session tests. Do not derive throughput from median latency.<br>Lean 4.37.0 · PERF-03 · Portable.Certification.Performance.native_wins_iff · VR-LIBRARIES. Prove the complete claim under section 6. The library gate passes exactly when every applicable frozen comparison independently meets the mandated timing, resource and correctness rules. Unequal native answers remain timed and explicitly distinguished. No missing arm, tie or pooled win suffices. Premises include Timing Runtime Device. Production check — Recompute each CPU and device result from synchronized samples, independently check eligibility and completed work and report numerical differences beside each comparison. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_all_libraries_wins](../tests/test_portable_performance_acceptance.py) | [test_missing_library](../tests/test_portable_performance_acceptance.py)<br>[test_pooled_win](../tests/test_portable_performance_acceptance.py)<br>[test_slow_native_cell](../tests/test_portable_performance_acceptance.py)<br>[test_mismatched_dtype](../tests/test_portable_performance_acceptance.py)<br>[test_missing_sync](../tests/test_portable_performance_acceptance.py)<br>[test_tied_libraries](../tests/test_portable_performance_acceptance.py)<br>[test_changed_holdout_libraries](../tests/test_portable_performance_acceptance.py)<br>[test_aggregate_regression_libraries](../tests/test_portable_performance_acceptance.py) |
| <nobr><code>VR-MAP</code></nobr> | <nobr><code>PROJ-01</code></nobr> | Check the original producer, artifact and inventory, versioned interpretation, element format, dimensions, keys, labels and exact input bits. For tensor \[R,C,D\], require assignment shape \[R,C\]. Derive every selected (r,c) from the original assignments in source order.<br>Prove that each checked local index reads the declared occurrence. Preserve repeated references across uses. Reject a missing, extra, duplicate or reordered member, a swapped label, an aliased equal-valued key or a stale assignment digest before reuse.<br>Lean 4.37.0 · PROJ-01 · Portable.Certification.Projection.projection_preserves_occurrences · VR-MAP. Prove the complete claim under section 6. For each supported matrix or tensor and assignment pair, accepted projections enumerate exactly the requested original occurrences in source order with their identities, labels and bits. Each valid local index selects its specified occurrence. Reject invalid sources and selections. Premises include Source. Production check — Reconstruct source membership and bits from pinned bytes and compare every projected index, including equal values at distinct keys. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_matrix_and_tensor_agree](../tests/test_portable_projection.py) | [test_substitute_equal_row](../tests/test_portable_projection.py)<br>[test_truncate_group](../tests/test_portable_projection.py)<br>[test_change_alignment](../tests/test_portable_projection.py) |
| <nobr><code>VR-MATRIX</code></nobr> | <nobr><code>PERF-01</code></nobr> | Cover cosine, distance, restart score, seven fields, population variance and quotient. Include single, small, repeated, disjoint, dense, cancellation and forced retry inputs where defined. Pair CPU NumPy, PyTorch and JAX and applicable GPU frameworks on identical resources. Include native eager, prepared, vectorized, dense and compiled contenders, including optimized BLAS, torch.compile and jax.jit. Test NumPy-authored GPU execution separately.<br>Freeze applicable cases and structural exclusions before measurements. Pin code, inputs, run order seed, precision, devices, environments, warm-up, cache, transfer and completion rules, samples, memory and cost budgets, output checks and family size. Use the decisions document as the required timing protocol. Include cold and warm baselines, optimized verified cosine, synchronized native timing, end-to-end requests and full studies. Never replace a missing required case with a skip.<br>Freeze a timing kind per comparison before execution. Cold rows admit exactly the first invocation from each fresh process with required compilation and synchronization. Reject mixed cold and warm samples even if their session median wins. Warm latency rows use fixed-length sequences after warm-up. Group latency uses one completed group duration per session. Throughput uses independent fixed-work sessions. Authenticate group size, counts and intervals in the original evidence.<br>Lean 4.37.0 · PERF-01 · Portable.Certification.Performance.matrix_frozen · VR-MATRIX. Prove the complete claim under section 6. An accepted preregistration precedes tuning and contains the unchanged correct reference and every required comparison exactly as specified, with admissible exclusions and fixed budgets, designs, holdout, boundaries and competitors. Reject omissions and later substitution. Premises include Timing Execution. Production check — Compare independently enumerated workloads and earliest recorded build, schedule, resource policy and holdout digests to the sealed manifest. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_freeze_complete_reference](../tests/test_portable_benchmark_manifest.py) | [test_missing_prepared_numpy](../tests/test_portable_benchmark_manifest.py)<br>[test_omitted_jit](../tests/test_portable_benchmark_manifest.py)<br>[test_asynchronous_timer](../tests/test_portable_benchmark_manifest.py)<br>[test_computed_cache](../tests/test_portable_benchmark_manifest.py)<br>[test_asymmetric_transfer](../tests/test_portable_benchmark_manifest.py)<br>[test_changed_manifest](../tests/test_portable_benchmark_manifest.py)<br>[test_cold_median_hides_first_call](../tests/test_portable_benchmark_manifest.py)<br>[test_mislabeled_group_timing](../tests/test_portable_benchmark_manifest.py) |
| <nobr><code>VR-MEASUREMENT</code></nobr> | <nobr><code>MR-01</code></nobr> | Compare the seven requested outputs with original rows and reject ambiguous or unknown selection. Preserve two equal results at different addresses. Reject a substituted exact value even when both workers agree on identical rounded bits.<br>Lean 4.37.0 · MR-01 · Portable.Certification.Scientific.certified_iff · VR-MEASUREMENT. Prove the complete claim under section 6. Production check — Compare the seven requested outputs with original rows and reject ambiguous or unknown selection. Preserve two equal results at different addresses. Reject a substituted exact value even when both workers agree on identical rounded bits. Retain the production mapping, kernel replay, axiom audit and both case outcomes. | [test_order_and_decisions](../tests/test_portable_scientific.py) | [test_wrong_exact_same_bits](../tests/test_portable_scientific.py) |
| <nobr><code>VR-MEM</code></nobr> | <nobr><code>GPU-04</code></nobr> | Trace allocations, host transfers, residency, last uses, evictions and recomputations for repeated vectors and means. Force one eviction. Check a different input on a reused allocation.<br>A stale buffer or unverified cache hit must fail. Require observed reuse and reduced transfers on a resident control case separately from arithmetic sharing.<br>Lean 4.37.0 · GPU-04 · Portable.Certification.Device.optimization_controls · VR-PACK, VR-FUSE, VR-MEM, VR-GRAM. Prove the complete claim under section 6. For every required control combination the accepted trace realizes the selected sharing, batching, fusion, residency and dense execution modes with exact reconstruction. Every forced path runs or fails its control. Each required observation in all four rules must hold. Premises include Device. Production check — Correlate physical work and buffers with plan IDs, paired controls, launch and transfer logs. Bind one logical Gram multiplication per forced worker to its 361 raw entries and 171 recovered pairs. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_reuse_resident_vectors](../tests/test_portable_gpu.py) | [test_stale_allocation](../tests/test_portable_gpu.py) |
| <nobr><code>VR-NATIVE</code></nobr> | <nobr><code>ROUTE-01</code></nobr> | Use the documented entropy function on positive p. Call the original implementation with its original inputs and options. Compare to a direct call under the same runtime. Assert native status, framework and unsupported_operation reason naming torch.log. A planning message alone is insufficient.<br>Exercise an unmodeled Python branch, a lawful stateful or mutating metric, live inputs without evidence and a mixed-output function. Preserve existing output validation, errors and scheduled repetitions. No speculative calls with effects, extra invocations, partial certification or invented result. An unsupported metric must leave another eligible metric portable.<br>Lean 4.37.0 · ROUTE-01 · Portable.Certification.Routing.native_once · VR-NATIVE. Prove the complete claim under section 6. Each valid unsupported invocation executes the complete original callable exactly once per scheduled invocation under the original lifecycle with the actual arguments, result or error and disclosed reason. Other eligible metrics remain independent. Premises include Runtime. Production check — Count invocations and effects outside production logs. Exercise entropy, stateful code, unbound live inputs, branches and a mixed-output call. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_log_and_control_flow_run](../tests/test_portable_routing.py) | [test_double_invocation](../tests/test_portable_routing.py)<br>[test_partial_certification](../tests/test_portable_routing.py)<br>[test_swallow_exception](../tests/test_portable_routing.py) |
| <nobr><code>VR-NUMPY</code></nobr> | <nobr><code>FE-03</code></nobr> | Exercise actual __array_ufunc__, __array_function__ and supported method calls. Reconstruct distance and restart formulas and ordered outputs. Check axis, dtype, keepdims, ddof, broadcasting, rank and index order.<br>Default an unmodeled mask, output buffer, cast, broadcasting, subclass override or forced ndarray conversion to the native route. A conflicting capture must fail verification. Reject loss of an option even when the fixture happens to give the same number.<br>Lean 4.37.0 · FE-03 · Portable.Certification.Translation.numpy_translation_correct · VR-NUMPY. Prove the complete claim under section 6. For every admitted NumPy expression, array dispatch preserves functions, methods, arguments, options, shapes and use order. Unsupported options route natively and contradictory captured evidence rejects. Premises include Runtime. Production check — Intercept real ufunc, array-function and method dispatch and compare arguments independently, including equal-valued axis changes and lost options. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_distance_and_restart_dispatch](../tests/test_portable_numpy_frontend.py) | [test_lost_axis](../tests/test_portable_numpy_frontend.py)<br>[test_out_write](../tests/test_portable_numpy_frontend.py)<br>[test_coerced_proxy](../tests/test_portable_numpy_frontend.py) |
| <nobr><code>VR-ORDER</code></nobr> | <nobr><code>CSE-04</code></nobr> | Place identical means in two calls that must use different batches. Force sharing on and off independently of batching. With sufficient memory, observe one mean evaluation per worker for the two uses with sharing on and two with it off.<br>Trace the common logical graph before scheduling. Verify the same nodes under different partitions modulo renumbering. Count physical executions separately. Compatible but distinct inputs in one batch require distinct logical results.<br>Lean 4.37.0 · CSE-04 · Portable.Certification.Sharing.discovery_precedes_partition · VR-ORDER. Prove the complete claim under section 6. Global structural classes are built before scheduling and invariant up to renaming under every valid partition. Batching alone never equates distinct operands. The specified resident control realizes the required physical counts. Premises include Execution. Production check — Bind prepartition snapshots to operation traces from both workers. Vary grouping and sharing independently and reconcile spills. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_cross_batch_sharing](../tests/test_portable_scheduling.py) | [test_batch_local_only](../tests/test_portable_scheduling.py)<br>[test_equal_shape_alias](../tests/test_portable_scheduling.py) |
| <nobr><code>VR-PACK</code></nobr> | <nobr><code>GPU-04</code></nobr> | Submit ordinary compatible and incompatible calls. Inspect automatic groups, checked input mappings, scatter order and CSE counts for mean, difference, scalar and dot operations. Compare sharing enabled and disabled on a GPU.<br>Verify the requested path actually ran. Reject invalid messages, device failure, substituted rows and forced paths silently bypassed. Log a numerical miss separately and use exact recovery only where permitted.<br>Lean 4.37.0 · GPU-04 · Portable.Certification.Device.optimization_controls · VR-PACK, VR-FUSE, VR-MEM, VR-GRAM. Prove the complete claim under section 6. For every required control combination the accepted trace realizes the selected sharing, batching, fusion, residency and dense execution modes with exact reconstruction. Every forced path runs or fails its control. Each required observation in all four rules must hold. Premises include Device. Production check — Correlate physical work and buffers with plan IDs, paired controls, launch and transfer logs. Bind one logical Gram multiplication per forced worker to its 361 raw entries and 171 recovered pairs. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_automatic_batches_and_cse](../tests/test_portable_gpu.py) | [test_skip_eligible_node](../tests/test_portable_gpu.py)<br>[test_substitute_row](../tests/test_portable_gpu.py) |
| <nobr><code>VR-PARITY</code></nobr> | <nobr><code>FE-05</code></nobr> | Compare independent exact references, source occurrence maps, typed trees after proved normalization, final binary64 fields, failures and reload across actual PyTorch, NumPy and JAX. Cover squared distance, restart score, the seven-field report, population variance with explicit correction zero and a rational quotient. Use both one-third and cancellation fixtures.<br>Distinguish sample from population variance, reductions on different axes, a scalar constant versus a rounded host expression, changed column order, broadcast rules and precision conversions. Preserve all frontend identities. One missing framework leaves that claim open.<br>Lean 4.37.0 · FE-05 · Portable.Certification.Translation.frontend_agreement · VR-PARITY. Prove the complete claim under section 6. For all admitted equivalent formulas with corresponding typed operands, each of the three adapters yields the same proved normal form, exact ordered results, words and failures with distinct source evidence. All agreed common cases must be covered. Premises include Runtime Source. Production check — Use all three installed frameworks and independent golden trees, exact references, occurrence maps and reload. Compare cancellation, conversion and variance cases. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_three_frontends_same_math](../tests/test_portable_frontend_parity.py) | [test_conflate_semantics](../tests/test_portable_frontend_parity.py)<br>[test_fabricate_frontend](../tests/test_portable_frontend_parity.py)<br>[test_missing_framework](../tests/test_portable_frontend_parity.py) |
| <nobr><code>VR-PLAN</code></nobr> | <nobr><code>GPU-03</code></nobr> | Demonstrate actual dispatch for the reference, one-dot score, five-field and seven-field plans. Keep the four individual products in the seven-field result. Validate exact score sign independently of display rounding. Include squared distance.<br>Vary costs without changing the set of legal plans. Match the full formula. Changing a role, output, order, column or constant must invalidate that match. A valid nonmatch uses a proved alternative or the canonical evaluator. Reject malformed input.<br>Prove equal exact results and failure behavior for each plan, then equal encoded reports. Reject a gap formed by subtracting separately rounded scores whenever the exact gap rounds differently.<br>Use only authenticated typed structure, semantic operands, guards, numeric policy and ordered output demand to derive legal plans. Application IDs, metric names, field spellings, fixture keys and catalogs of complete formulas cannot confer eligibility. Keep labels, role bindings and order in the immutable request and replay identity. Revalidate every changed request from scratch.<br>Prove general structural sharing, distributivity, dot bilinearity, exact constant folding, dead arithmetic elimination with all checks retained, and reuse across multiple roots. Check each rule instance and compose its Lean proof. Preserve original occurrences, partial domains, rejection order, batch atomicity, exact signs and once-rounded binary64 outputs. Every admitted expression has a reference path.<br>Before cost selection record the rule set, search limits, checked alternatives including the reference, guard evidence and root mapping. Require minimum modeled cost over that set and a reproducible tie rule for automatic selection. A forced legal plan may cost more. Repricing never changes eligibility. Reject invalid forced choices and corrupt derivations.<br>Using one unchanged optimizer with application templates disabled, derive one dot for the scalar and four shared dots for the five- and seven-field examples under the specified resident cost profile. Count executed operations per worker. Also require an unrelated application, fresh labels, a reassociated expression, a changed output subset and a new typed context around a strict subexpression. Retain the original squared-distance and fallback controls.<br>Reject a catalog-only selector, an unchecked cancellation of a partial expression, a forged proof edge and any cost table that changes legality. Check each mutation against the independent original evaluator and actual dispatch. Require a specific failed assertion or VerificationError at the relevant boundary.<br>Lean 4.37.0 · GPU-03 · Portable.Certification.Planning.selected_plan_correct · VR-PLAN. Prove the complete claim under section 6. Every selected plan is legal for the entire request independently of hardware. Reference, one-dot, five-field and seven-field plans preserve exact results, signs, encoded words and rejection. Valid nonmatches keep a proved alternative or the reference. Prove name-invariant eligibility, each general rule on its guarded domain, compositional derivation soundness, total reference coverage and minimum modeled cost for automatic selection among the declared legal candidates. Premises include Execution. Production check — Instrument both workers, comparing actual dispatch, field order and pre-rounding decisions with canonical evaluation after changing individual match keys. Replay the derivation independently and reject template-only dispatch, suppressed failures, illegal repricing and unbound roots. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_force_all_legal_plans](../tests/test_portable_planning.py) | [test_wrong_multiplier](../tests/test_portable_planning.py)<br>[test_wrong_field_order](../tests/test_portable_planning.py)<br>[test_premature_rounding](../tests/test_portable_planning.py)<br>[test_template_only_dispatch](../tests/test_portable_planning.py)<br>[test_hidden_domain_failure_in_dead_code](../tests/test_portable_planning.py)<br>[test_forged_rewrite_derivation](../tests/test_portable_planning.py)<br>[test_cost_changes_legality](../tests/test_portable_planning.py) |
| <nobr><code>VR-REPLAY</code></nobr> | <nobr><code>CSE-05</code></nobr> | Forbid sharing across authorizations, owners, worker purposes or executions. With the same inputs, record one independent shared evaluation per worker. After forced eviction record all recomputations. No value survives the authorization.<br>Rebuild from the trusted plan in the process that launched both calculations before publication and in portable.audit in a fresh process. Reject a missing role, wrong plan, detached trace, stale execution, reused buffer or identical one-ULP errors from both workers. Compare every field and use against the original request.<br>Exercise canonical evaluation first with the trusted original request. Each worker reconstructs its graph independently. The process publishing the metric and a separate process running portable.audit rebuild expectations from original evidence. At GPU-03 repeat with every derived route and check the derivation, dispatch and root map. A missing optional optimizer cannot weaken canonical replay.<br>VIPER must automatically retain a trusted verification identity for the owning run outside the editable result store. Issue a saved metric ID only after that write commits. An occupied output cannot be reassigned. After restart recover the metric from its authorized output. Public load and audit must require only the saved metric ID. Bind the input bytes, inventory, metric definition, ordered selections, checker, owner, both execution IDs, traces and exact saved result bytes. A record and a digest supplied together by editable storage cannot authorize a load. Publish a versioned MetricResult through ArtifactStore after numerical verification and independent graph replay. Retain the exact output in the producing attempt and stage artifacts. Keep the input and checker recoverable by immutable reference. Use the existing artifact inventory for standalone recovery.<br>In a new process, load the same verified result ten times with the source offline. Require the original ordered bits, zero original input reads, zero worker launches and zero metric evaluations. Reject an absent or mismatched trusted identity, a substituted plan, a changed authorization and modified bytes even if the stored digest was also replaced. Never silently retry a load as an audit.<br>Require an explicit audit for fresh numerical verification. Authenticate the original inputs and checker, rebuild the ordered uses and recompute the exact result. Reject changed original evidence and coordinated false replies. Measure loads separately from audits. A load carries the original verification and cannot attest to the current source or count as a new audit.<br>Lean 4.37.0 · CSE-05 · Portable.Certification.Sharing.isolated_replay · VR-REPLAY. Prove the complete claim under section 6. Each authorized worker constructs its own graph. Every accepted execution, load and audit has the original owner, use paths and answers. Cross-scope reuse, changed evidence or coordinated numerical corruption cannot pass independent checking. Establish the same replay invariant for reference execution without assuming an optimizer. Use Portable.Output.accepted_unique to prove metric_result_reuse_iff. Prove retained_metric_reuse and load_preserves_verified_result under the explicit premises of a trusted publication identity and binding of the checked bytes to that publication. Keep those premises separate from numerical uniqueness. Premises include Execution. Production check — Trace process-local construction, caches and eviction. Audit from original evidence and inject the same wrong bit into both replies. Repeat the original controls for canonical execution and for every later optimized route. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_rebuild_in_fresh_process](../tests/test_portable_sharing_replay.py) | [test_stale_scope](../tests/test_portable_sharing_replay.py)<br>[test_shared_worker_buffer](../tests/test_portable_sharing_replay.py)<br>[test_both_workers_wrong](../tests/test_portable_sharing_replay.py)<br>[test_swapped_occurrences](../tests/test_portable_sharing_replay.py)<br>[test_load_without_recomputation](../tests/test_portable_sharing_replay.py)<br>[test_untrusted_receipt](../tests/test_portable_sharing_replay.py)<br>[test_changed_inputs_require_audit](../tests/test_portable_sharing_replay.py) |
| <nobr><code>VR-SCALAR</code></nobr> | <nobr><code>RAT-01</code></nobr> | Generate the operation description from Lean. Check Python serialization, typed Lean decoding, exact denotation, interpreter agreement and existing v1 golden fixtures and reload. Admit a constant-only v2 formula.<br>Check signed inputs, rational factors and the exact result (1/3 + 1/6) * 2 = 1. Reject wrong shapes, noncanonical wire fractions, a zero divisor, out-of-policy inputs and unknown tags. Never synthesize a value for an invalid expression.<br>Lean 4.37.0 · RAT-01 · Portable.Certification.Rational.versioned_scalar_semantics · VR-SCALAR. Prove the complete claim under section 6. For each admitted version, decoding and evaluation implement its exact partial scalar semantics. All seven v1 forms and saved results retain their interpretation. Valid v2 canonical encodings round trip and malformed or undefined expressions reject. Premises include Core. Production check — Cross-check generated Python wire models and Lean with old records, exact constants, authenticated scalar inputs and malformed fractions. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_read_v1_and_v2](../tests/test_portable_rational.py) | [test_wrong_version](../tests/test_portable_rational.py)<br>[test_invalid_fraction](../tests/test_portable_rational.py)<br>[test_zero_divisor](../tests/test_portable_rational.py) |
| <nobr><code>VR-SOURCE</code></nobr> | <nobr><code>FE-06</code></nobr> | Independently parse and resolve the pure subset before capture. Match loaded code, helper functions, version, explicit operands, defaults, guarded shapes, dtype options, constants and named outputs. Require an occurrence witness for every source use and every captured operation, including proved expansions. Recheck at invocation. No arbitrary execution during inspection.<br>Prove the translation checker sound in Lean for the restricted source language. Audit axioms and exercise the actual decoder on all three adapters with mutated witnesses, including changes that preserve sampled values. Record the trusted Python binding boundary. Preserve native direct calls, exact once-only pass-through for unsupported valid code and hard failure on inconsistent evidence.<br>For the admitted rational subset, interpret authenticated finite input bits, supported bound floating constants and already evaluated host constants by their exact represented values. Treat integer literals as exact integers. Interpret tensor arithmetic over rationals with the declared domain checks. Ordinary implicit eager rounding is outside this denotation. Only a separately modeled and proved conversion may insert a rounding operation before final binary64 encoding. Send valid unsupported conversions to native execution before capture. Reject a dropped conversion or any conflict in a purported translation. At x = 16777216 in binary32 require exact (x + 1) - x = 1 even when eager execution gives zero.<br>Lean 4.37.0 · FE-06 · Portable.Certification.Translation.source_equivalence · VR-SOURCE. Prove the complete claim under section 6. For every admitted source and every binding satisfying its guards, translation validation implies equality of ordered results or the specified failure under the exact restricted semantics, including explicit rounding boundaries. Unaccounted operations and contradictory witnesses reject. Premises include Runtime Source. Production check — Check the loaded callable and independently interpreted source against captured nodes and production decoding. Mutate constants, dimensions, uses and conversions, including the binary32 cancellation case. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_prove_all_three_translations](../tests/test_portable_source_validation.py) | [test_stale_callable](../tests/test_portable_source_validation.py)<br>[test_same_value_wrong_axis](../tests/test_portable_source_validation.py)<br>[test_missing_occurrence](../tests/test_portable_source_validation.py)<br>[test_wrong_closed_constant](../tests/test_portable_source_validation.py)<br>[test_hidden_effect](../tests/test_portable_source_validation.py)<br>[test_lost_rounding_boundary](../tests/test_portable_source_validation.py)<br>[test_eager_as_mathematical_semantics](../tests/test_portable_source_validation.py) |
| <nobr><code>VR-STATUS</code></nobr> | <nobr><code>ROUTE-03</code></nobr> | Independently reopen a mixed run. Preserve native, certified and historical status on each field through record, reload, catalog, objective, benchmark, export and chart. Display the native cause once per distinct reason. Separate recorded lineage from bitwise certification. Preserve native objectives under their existing comparison policy.<br>Reject a tampered status, removed reason, reused certificate or changed source, environment or policy. Never silently reinterpret a prior plan under a newer compiler. Preserve old readers and avoid a run-wide claim for mixed inputs.<br>Create the expected ordered inventory from the trusted invocation schedule. Reconcile every result field or failed attempt by owner, run, stage, invocation ID, attempt, epoch, step, ordinal and field address. Compare the inventory at reload and check the exact expected subset and multiplicities for each downstream selection or aggregate. Only explanatory messages may be deduplicated. Exercise equal native scores at two steps and a certified score. Reject deletion, duplication or swapped step IDs even if every value and reason agrees.<br>Lean 4.37.0 · ROUTE-03 · Portable.Certification.Routing.observation_history_preserved · VR-STATUS. Prove the complete claim under section 6. For every accepted run the ordered invocation and field inventory, status, evidence, policy and reasons survive every required read and export, respecting selection multiplicities and historical semantics. Only explanations may be deduplicated. Premises include Execution. Production check — Compare fresh reader, catalog, benchmark, objective and displayed/exported values to the trusted schedule. Swap identical native values at two steps. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_mixed_run_survives_reload](../tests/test_portable_routing.py) | [test_status_upgrade](../tests/test_portable_routing.py)<br>[test_stripped_reason](../tests/test_portable_routing.py)<br>[test_historical_relabel](../tests/test_portable_routing.py)<br>[test_stale_cache_hit](../tests/test_portable_routing.py)<br>[test_native_observation_collapsed](../tests/test_portable_routing.py)<br>[test_equal_native_steps_swapped](../tests/test_portable_routing.py) |
| <nobr><code>VR-STOP</code></nobr> | <nobr><code>ROUTE-02</code></nobr> | A validated unsupported capability decision precedes the portable commitment. Fail closed on malformed declarations, authentication failures, bad signatures, stale plan guards, conflicting traces, overflow, an invalid exact domain, runtime faults and failed verification. Demonstrate zero native calls in every such case.<br>Test absent GPU capability on a valid formula, certified interval ambiguity, a failed launched device and a malformed device response separately. Use the exact path only for specified recoverable cases. A frozen portable request or mandatory certified workload can never complete with a native result.<br>Lean 4.37.0 · ROUTE-02 · Portable.Certification.Routing.no_downgrade · VR-STOP. Prove the complete claim under section 6. Every reachable transition after admission stays within the authorized checked plans or fails. A validated capability miss may select an authorized exact CPU plan before dispatch. Separately, a valid but inconclusive rounding or sign bound requires exact retry on an authorized path, including CPU where permitted, even with full device capability. Authentication failures, conflicting evidence, execution faults and failed verification must reject with zero native re-entry. Premises include Runtime Execution. Production check — With a capable GPU, force an interval spanning two rounding cells and independently check exact recovery. Contrast it with missing capability, false bounds and a failed launch. Reconcile attempts, retry identities, statuses and zero native calls. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_gpu_miss_uses_verified_cpu](../tests/test_portable_routing.py) | [test_zero_divisor_downgrade](../tests/test_portable_routing.py)<br>[test_altered_binding_downgrade](../tests/test_portable_routing.py)<br>[test_failed_checker_downgrade](../tests/test_portable_routing.py)<br>[test_internal_error_downgrade](../tests/test_portable_routing.py) |
| <nobr><code>VR-TILE</code></nobr> | <nobr><code>GPU-02</code></nobr> | Prove exact coverage with order restoration. Compare unsplit and 32, 32, 1 schedules, including a padded final tile. Test sizes 1, 31, 32 and 33.<br>Reject missing, repeated or wrong calls, padded replies and any failed tile in a batch. Preserve every consumer of a failed shared dependency. Never report a partial success for its affected batch.<br>Lean 4.37.0 · GPU-02 · Portable.Certification.Batch.schedule_preserves_batch · VR-TILE. Prove the complete claim under section 6. Every accepted schedule covers each live call once, discards exactly the padding, restores original uses and results and propagates every shared failure to all affected batches. Invalid schedules reject. Premises include Execution. Production check — Check actual gather, remap, tile, padding and scatter indices against the original calls, including a failed last tile. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_split_65_calls](../tests/test_portable_scheduling.py) | [test_failed_tile](../tests/test_portable_scheduling.py)<br>[test_padding_as_result](../tests/test_portable_scheduling.py)<br>[test_duplicate_call](../tests/test_portable_scheduling.py) |
| <nobr><code>VR-TOOLS</code></nobr> | <nobr><code>API-02</code></nobr> | compile(fn, **inputs) returns an inspectable bound plan with route, frontend, reason and typed expression when available. Produce no measurement. Accept decorated or plain stateless functions. Keep evaluate(fn, **inputs) equivalent to evaluate(compile(fn, **inputs)). Revalidate every binding before use.<br>Compare field order, verified bits, use paths and status across standalone and managed execution for identical inputs. Use fresh owners and independent executions. Reject rebinding a frozen plan, stale inputs or source changes. Exercise a native plan without running arbitrary Python during inspection.<br>Lean 4.37.0 · API-02 · Portable.Certification.Interface.standalone_matches_managed · VR-TOOLS. Prove the complete claim under section 6. Compilation yields only a bound plan. Evaluation of a still-valid compiled plan agrees with direct managed planning and evaluation on route, fields, status and evidence modulo fresh ownership. Stale bindings reject. Premises include Runtime. Production check — Compare direct and compiled evaluation to the managed calls for the same bound inputs. Trace inspection side effects, source changes and owner separation. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_standalone_and_managed_agree](../tests/test_portable_metric_api.py) | [test_stale_compilation](../tests/test_portable_metric_api.py)<br>[test_changed_bindings](../tests/test_portable_metric_api.py)<br>[test_compile_runs_native](../tests/test_portable_metric_api.py) |
| <nobr><code>VR-TORCH</code></nobr> | <nobr><code>FE-02</code></nobr> | Exercise real torch.fx.symbolic_trace on four group means, four dot products, add, subtract and division by two. Check squared distance and the ordered seven-field diagnostic. Preserve repeated operands and exact means with unequal row counts.<br>Distinguish dim, keepdim, scalar constants, dtype, tensor methods, explicit casts and variance correction. Route unsupported combinations natively. Prevent proxy-dependent branching, item extraction and mutation from being certified. Verify ordinary backward still works.<br>For the documented restart score, observe the actual Python arguments, raw FX graph before rewrites and tensor dispatch independently. On a fresh pure capture observe four symbolic inputs, four mean calls over dimension zero, four ordered dot products, two additions, a subtraction and division by two with the exact operand edges. Observe zero numerical tensor operations on the metric data during capture. A matched final value or operator count alone is insufficient.<br>Use a direct call with real tensors as the positive control for the same instrumentation. Force failure on an eager probe even when its value is discarded, on graph execution during capture, on a changed operand edge with unchanged counts and on a blind observer. Distinguish capture from downstream numerical work.<br>Lean 4.37.0 · FE-02 · Portable.Certification.Translation.fx_translation_correct · VR-TORCH. Prove the complete claim under section 6. For the admitted PyTorch subset, validated FX capture preserves the source operators, options, dimensions, operands and output order. The screened restart trace uses proxies and the specified edges with no numerical work on the inputs. Inconsistent translations reject. Premises include Runtime. Production check — Independently observe the Python arguments, raw FX edges and actual dispatch with direct positive and blind-observer negative controls. Check four means and four ordered dots before rewriting. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_restart_and_distance_fx](../tests/test_portable_torch_frontend.py) | [test_wrong_dim](../tests/test_portable_torch_frontend.py)<br>[test_ignored_correction](../tests/test_portable_torch_frontend.py)<br>[test_proxy_type_branch](../tests/test_portable_torch_frontend.py)<br>[test_eager_probe_then_capture](../tests/test_portable_torch_frontend.py)<br>[test_run_graph_during_capture](../tests/test_portable_torch_frontend.py)<br>[test_matched_counts_wrong_operand](../tests/test_portable_torch_frontend.py)<br>[test_blind_capture_observer](../tests/test_portable_torch_frontend.py) |
| <nobr><code>VR-TUNE-DEVICE</code></nobr> | <nobr><code>OPT-03</code></nobr> | Capture launches, transfers, allocation and eviction, widths, fusion, GEMM, actual accepted intervals and retry counts. Compare forceable paths and final automatic routing on the device.<br>Start from the previous best correct commit. Profile, change one attributable cause, record the diff and rerun proofs, negative controls, resource checks and paired comparisons against the previous best and the original baselines. Keep raw losses and a retention or rollback decision. A documented shift of focus needs profile evidence. Preserve untouched final inputs and sessions.<br>Lean 4.37.0 · OPT-03 · Portable.Certification.Performance.device_round_valid · VR-TUNE-DEVICE. Prove the complete claim under section 6. Round three follows round two and accounts for every required device path, transfer, launch, allocation, width and retry. Its decision uses actual forceable and automatic runs under the controlled experiment policy. Premises include Device Timing. Production check — Join device profiles and counters to paired workloads and released or reverted builds. Verify automatic routing independently. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_round_3_evidence](../tests/test_portable_optimization_rounds.py) | [test_missing_device_control](../tests/test_portable_optimization_rounds.py)<br>[test_stale_round_3](../tests/test_portable_optimization_rounds.py)<br>[test_discarded_loss_3](../tests/test_portable_optimization_rounds.py) |
| <nobr><code>VR-USE</code></nobr> | <nobr><code>CSE-01</code></nobr> | Rebuild the use list directly from the request and original sources. Compare the owner, authorization, execution purpose and ID, ordinal, field position and name, ordered operand path, role, member position and source occurrence.<br>For dot(d,d) require both child edges and both traversals of the leaves in d. Reject lost, invented or moved uses even when every numerical value agrees.<br>Lean 4.37.0 · CSE-01 · Portable.Certification.Sharing.uses_preserved · VR-USE. Prove the complete claim under section 6. Traversal before any sharing gives every original operand path exactly once in order, including repeated edges. Each binding has independent authentication. A missing or invalid binding prevents its use. Premises include Source. Production check — Compare recorded paths to a separate traversal and authentication log by role, ordinal and member. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_trace_both_paths](../tests/test_portable_uses.py) | [test_invalid_second_role](../tests/test_portable_uses.py)<br>[test_dropped_repeated_use](../tests/test_portable_uses.py) |
| <nobr><code>VR-V2</code></nobr> | <nobr><code>RAT-03</code></nobr> | Force exact and optimized CPU evaluation of a non-BAMI expression with repeated scalar quotients and vector means. Rebuild its v2 expression and graph on fresh reload. Require an audited theorem for any enabled factoring, distribution or cancellation.<br>Exercise zero, a missing input, valid cancellation and invalid cancellation in x/x and 0*(1/x). Preserve the exact answer or original rejection. Correctly identify unsupported GPU operations and keep explicit host fallback distinct from device execution.<br>Lean 4.37.0 · RAT-03 · Portable.Certification.Rational.version_two_replay · VR-V2. Prove the complete claim under section 6. For every v2 request the checked workflow preserves definedness, every original occurrence, exact field values and once-rounded output through optimization, independent execution and fresh replay. Premises include Execution. Production check — Compare both workers and reloaded reports to the independent interpreter, including a non-restart expression and a domain failure. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_nested_formula_shares](../tests/test_portable_rational_replay.py) | [test_hidden_failure](../tests/test_portable_rational_replay.py)<br>[test_stale_v2_binding](../tests/test_portable_rational_replay.py) |
| <nobr><code>VR-VERIFY-COST</code></nobr> | <nobr><code>OPT-04</code></nobr> | Compare parent verification and fresh reload separately with full canonical checking on the same repeated workloads and proposals. Include rejected shortcuts and exact retries. Reprofile the complete request. Include checker comparisons in the final holdout.<br>Start from the previous best correct commit. Profile, change one attributable cause, record the diff and rerun proofs, negative controls, resource checks and paired comparisons against the previous best and the original baselines. Keep raw losses and a retention or rollback decision. A documented shift of focus needs profile evidence. Preserve untouched final inputs and sessions.<br>Lean 4.37.0 · OPT-04 · Portable.Certification.Performance.verification_round_valid · VR-VERIFY-COST. Prove the complete claim under section 6. Round four follows round three, includes failed shortcuts and exact retries, compares both verification scopes against canonical checking and remeasures total cost. Its decision preserves the independent final holdout. Premises include Timing Execution. Production check — Compare original proposals, parent and fresh-reader times, exact recoveries, end-to-end work and holdout identities independently. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_round_4_evidence](../tests/test_portable_optimization_rounds.py) | [test_hidden_canonical_replay](../tests/test_portable_optimization_rounds.py)<br>[test_stale_round_4](../tests/test_portable_optimization_rounds.py)<br>[test_discarded_loss_4](../tests/test_portable_optimization_rounds.py) |
| <nobr><code>VR-VIEW</code></nobr> | <nobr><code>RPT-01</code></nobr> | Load a saved finding into two views with execution disabled in a fresh process. Replay the complete tree through ArtifactStore with a trusted checker. Reject a substituted source, changed value, unverified statistic or unavailable dependency.<br>Lean 4.37.0 · RPT-01 · Portable.Certification.Scientific.projection_iff · VR-VIEW. Prove the complete claim under section 6. Production check — Load a saved finding into two views with execution disabled in a fresh process. Replay the complete tree through ArtifactStore with a trusted checker. Reject a substituted source, changed value, unverified statistic or unavailable dependency. Retain the production mapping, kernel replay, axiom audit and both case outcomes. | [test_saved_workflow_in_guide](../tests/test_portable_scientific.py) | [test_reject_substitution](../tests/test_portable_scientific.py) |
| <nobr><code>VR-WIDE</code></nobr> | <nobr><code>GPU-05</code></nobr> | For 2000 unrestricted finite binary32 products, prove a 566-bit signed raw bound. Start with 18 native 32-bit limbs. Prove separate safe bounds for signed products, partial sums, carries, differences, rational factors and collection denominators. Widen or divert before unchecked work.<br>Run the custom exact kernel across threads, warps and blocks on one GPU. Prove safe reordering and equivalence in Lean. Compare compiled device results against the model across schedules, extreme exponents, subnormals, cancellation, odd counts and carry chains. Retain word-layout timings, memory and correspondence evidence. Continue independent per-answer checking where correspondence remains empirical.<br>Lean 4.37.0 · GPU-05 · Portable.Certification.Arithmetic.accelerated_arithmetic_correct · VR-WIDE, VR-FAST. Prove the complete claim under section 6. Both arithmetic paths implement the same exact result and rejection policy. Prove safe widths and carries for every intermediate and schedule, enclosure containment and unique rounding with exact signs. Ambiguity requires exact retry. False evidence rejects. Premises include Device. Production check — Match compiled integer intermediates and floating operations to proved variants. Require distinct observed fast acceptances and exact retries, including extreme exponents and odd reductions. Require replay, audit and retained evidence under section 6 (SHA-256 683ce8083c6be3dd1cd7b6492fa84db0406cf3a86f4794eeead239b3f99c5409). | [test_reorder_exact_integer_reduction](../tests/test_portable_arithmetic.py) | [test_short_accumulator](../tests/test_portable_arithmetic.py)<br>[test_corrupt_carry](../tests/test_portable_arithmetic.py)<br>[test_wrong_denominator](../tests/test_portable_arithmetic.py) |
<!-- contract-protocol:generated:end -->

## 12. ContractTarget

| Owner | Target and proof obligations | Observing rules |
|---|---|---|
| W1 compiler | Source interpretation, reference batch, request traversal, checked graph, scheduling, independent replay, general rewrites and automatic dispatch | VR-MAP, VR-BATCH, VR-USE, VR-KEY, VR-GRAPH, VR-ORDER, VR-TILE, VR-PLAN, VR-REPLAY |
| W1 language | Typed rational extension, Python correspondence, checked reductions and full replay | VR-SCALAR, VR-DERIVE, VR-V2 |
| W1 user interface | Managed calls, standalone tools, native execution, route integrity, persistence, user acceptance | VR-ENTRY, VR-TOOLS, VR-NATIVE, VR-STOP, VR-STATUS, VR-ADOPTION |
| W1 capture | Complete source correspondence, PyTorch, NumPy, JAX and common mathematical meaning | VR-CAPTURE, VR-TORCH, VR-NUMPY, VR-JAX, VR-PARITY |
| W2 backend | Cross all three adapters with real device and CPU implementations | VR-DEVICE |
| W2 device | Actual device execution, arithmetic proofs and measured parity | VR-PACK, VR-FUSE, VR-MEM, VR-GRAM, VR-WIDE, VR-FAST, VR-COST |
| W1 translation and verification | Admitted syntax, translation witness, independent integer and interval checking | VR-SOURCE, VR-INDEPENDENT |
| W2 GPU implementation | CUDA kernels, build and launch correspondence | VR-BINARY |
| W1 benchmark design and host work | Immutable reference, startup, graph and independent checker timing | VR-MATRIX, VR-HOST, VR-GRAPH-COST, VR-VERIFY-COST |
| W2 device tuning | Controlled execution and comparative traces | VR-TUNE-DEVICE |
| W1 and W2 performance | Prior service and native comparisons, including raw losses | VR-INCUMBENT, VR-LIBRARIES |

The controller owns the shared interface decisions, review record, integration
and resource allocation. W3 owns private input selection, independent numerical
reference, application acceptance and reporting. Neither review population
can certify an implementation it has not inspected.

## Amendment A · Scientific results

This branch adds W1-PB-21 on top of PB-04. PB-06 integration, independent review and formal acceptance remain open. The approved historical compiler evidence retains its original scope.

| Requirement | Verifier | Observable guarantee |
|---|---|---|
| MR-01 | VR-MEASUREMENT | One authorized call preserves its ordered fields, exact values, rounded bits, source and checker. Multi-field scalar selection requires a name. |
| DIAG-01 | VR-FINDING | Each question independently binds subjects, groups, ordered measurements, field addresses and exclusion reasons. A stored result retains its selections and summary IDs. |
| DIAG-02 | VR-AGGREGATE | Each group has a two-field metric result. Count strictly negative exact gaps, include ties, divide by the eligible count and round once. Keep both fields undefined at zero eligible count. |
| RPT-01 | VR-VIEW | A table or figure projects a saved diagnostic. Every cell identifies the diagnostic, group, summary and field. Reopen offline and replay recursively against original inputs on request. |

The trusted roots are the caller's approved result ID, producing inventory, authorized comparison map and installed checker. A load authenticates the requested record. An audit also reconstructs the evidence beneath it. The application checks the subject-to-measurement assignments and interpretation against its independent selection. Shared inputs are checked once per audit call. Different authorized calls retain distinct addresses even when their values coincide.

The [Lean results](../lean/Portable/Certification/Scientific.lean) cover ordered exact operands and encodings, selection, group membership, empty summaries and ordered projection. The [production cases](../tests/test_portable_scientific.py) exercise storage, worker identity and cross-process replay. Formal correspondence for the integrated compiler remains a release obligation.
