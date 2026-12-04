# What VIPER guarantees

A successful run has passed VIPER's checks against its saved plan. Those checks
cover the recorded execution and the files it produced. Assessing whether the
experiment answers your research question requires scientific review.

## Checks on a successful run

VIPER follows the references in the saved result and checks that:

- the attempt belongs to the selected run and follows the allowed state changes;
- required stages have completion records and the declared outputs;
- source, config, inputs, and runtime records agree with the plan;
- retrieved files match their recorded byte counts and SHA-256 digests;
- measurements name metrics declared by the stage;
- metrics configured for recomputation agree with the saved values under their
  declared comparators.

## Reproducibility

The reproducible policy selects deterministic execution settings. The relaxed
policy permits nondeterministic algorithms. Both policies record the controls
read from the workers, and verification compares those readings with the plan.

Use [benchmark comparisons](../how-to/metrics-and-benchmarks.md) to check
whether repeated runs produced identical files. Device and library differences
can affect the results.

A recorded measurement is the value returned by its metric function. Metrics
configured with file dependencies and a comparator are also recomputed from
the saved files and checked against their recorded values.

VIPER keeps reusable files under `.viper/store/objects/`, named by their SHA-256
hashes. A later execution checks each file's size and hash before using it.
Cloud-backed files can be downloaded again if their cached copies fail
verification. The stored references continue to identify the expected bytes.
External Git commits use locked checkouts beneath `.viper/cache/git-checkouts/`.
VIPER checks the checkout's repository and commit before reading a file.

## Network enforcement and future isolation

### Acquisition

Credential-free HTTPS acquisition permits cross-origin HTTPS redirects by
default. VIPER freezes the resolved retrieval policy into the acquisition
specification. HTTPX enforces its supported request, redirect, response and
transfer constraints.

aria2 is an explicitly selected, trusted-source transport. VIPER checks
HTTP-level constraints on its preliminary probe, but does not fully control
subsequent redirects made by aria2. The frozen policy records this limitation
with `request_scope="probe"`. A transport must not claim enforcement of
constraints it cannot enforce. VIPER rejects incompatible restrictive
policies rather than silently weakening them.

All transports share mandatory content-identity verification and immutable
artifact publication. VIPER records the observed SHA-256 and byte count,
enforces every supplied expectation, and seals the acquired bytes.
Content identity does not independently establish source authenticity.

### Benchmark execution

Live source acquisition is prohibited in benchmark plans, including
hash-pinned downloads. Previously established external artifacts are
materialized and verified before computation, including artifacts stored in
the cloud. Same-run intermediate artifacts remain permitted.

Deterministic numerical controls and declared file-access evidence are
current benchmark admission requirements. Declared JAX keys require the JAX
runtime; these checks do not establish hermetic isolation. Future hermetic execution will enforce filesystem isolation and
prohibit network access during benchmark computation.

### Future network-constrained acquisition

Design the hermetic execution infrastructure so its underlying isolation
mechanisms can also support network-enabled acquisition with restricted
outbound access. Extend that shared infrastructure to constrain external
transports, including aria2, rather than implementing separate network
security mechanisms for each transport.

OS-level outbound network restrictions constrain which connections a process
can establish. Application-level HTTP enforcement checks individual requests,
redirect targets, redirect counts and response status against the frozen
policy. Neither mechanism implies the other's guarantees. Do not claim
equivalent enforcement without verification.

Hermetic computation and network-constrained acquisition are explicit future
extensions and outstanding enforcement limitations. Neither is implemented
in the current release.

## Trust and scientific interpretation

Verification depends on the recorded evidence and the source repositories you trust to
supply executable code and loaders. Assessing the truth of external observations, the
representativeness of a dataset, and the meaning of a metric requires separate review.

A causal interpretation of a comparison requires experimental controls and an assessment
of uncertainty beyond verification of the two runs.

## Restoring and searching

[Restore](../how-to/retry-restore-compare.md) checks file identities before writing
missing artifacts. It refuses to overwrite an existing file with different bytes.

The [catalog](../how-to/catalog-knowledge-mcp.md) indexes verified run evidence.
Knowledge records add author-supplied interpretations, such as an effect estimate or an
assertion. Their publication records identify what was written; the interpretation still
requires scientific review.

Automatic [journal capture](../how-to/journals.md) preserves original Markdown
bytes and exact passage spans. Its encoder records the pinned model files and
preprocessing/runtime settings. The hook's MCP regression checks exact vector
parity with the same source and encoder. These checks establish text/encoding
lineage. Hypothesis evaluation and causal validity require separate scientific
evidence.
Manual vector publication trusts the caller's supplied numerical values.

See the [protocol reference](../reference/protocol.md) for record types and [How VIPER
works](how-viper-works.md) for the execution sequence.
