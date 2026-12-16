# How VIPER connects Python execution to Lean proofs

**Architecture specification · Portable metrics and diagnostic verification**

A metric can report the right number for the wrong pair of inputs. It can
also report the same wrong number twice. VIPER treats the origin of a value,
the identity of a call and the correctness of its arithmetic as separate
questions. This paper follows a score from the saved experiment plan to the
report and explains what evidence answers each question.

The [component index](../reference/component-index.md) maps every tracked
Python and Lean file to its responsibility. The [portable metric walkthrough](portable-metrics.md)
works through the arithmetic, including the rounding boundaries.

## 1. Which claims can a reader rely on?

Consider a comparison of vectors A and B. Their coordinates have ordered
identifiers. A different vector C might have exactly the same entries as B.
A comparison of A and C could then produce the expected bits for A and B.
To recover what was measured, the reader needs the ordered roles, source
keys and positions of the actual call. To establish what its value should
be, the reader also needs a mathematical definition.

| Path | What is implemented | What a successful check establishes |
| --- | --- | --- |
| Ordinary Python metric | [Metric declarations and invocation](../../src/viper/metrics.py) with [verification of recomputed measurements](../../src/viper/_verification/metrics.py) | The recorded calculation satisfies the applicable invocation and evidence checks. Its Python body still determines the formula. |
| Typed diagnostic | [Two worker executions](../../src/viper/_workers/diagnostic.py) and [record verification](../../src/viper/_verification/diagnostic.py) | The observations match the planned bindings and satisfy the selected comparison policy. |
| Portable cosine diagnostic | The typed diagnostic plus [a source-bound cosine checker](../../lean/Portable.lean) | The two reported outcomes satisfy the exact cosine rule for the selected rows, including the zero-norm case. |
| Portable expression | [Generated Python nodes](../../src/viper/_portable_expression.py) and a [typed Lean evaluator](../../lean/Portable/Evaluation.lean) with [certified plans](../../lean/Portable/Optimization.lean) | Given a typed Lean request and bindings, every certified plan preserves the complete requested result. The general Python request decoder and provenance integration remain open. |

The last row has a working [standalone executable](../../lean/VerifyPortableOutput.lean)
with a fixed example. The production checker currently exposes portable
cosine as its numerical specialization. A successful Python model round trip
does not send an arbitrary formula through that checker.

## 2. From a plan to a published observation

[Python authoring](../../src/viper/authoring.py) freezes an experiment into
stage and run records. A stage declares inputs, outputs and a callable.
[Execution](../../src/viper/execution/_attempt.py) resolves the plan on a host
and records what happened. A diagnostic can then refer to an identified
output. Its [plan](../../src/viper/_diagnostic.py) fixes the metric,
source, checker, ordered calls, runtime and policy. An authorization assigns
the owner and two separate execution identities.

```mermaid
flowchart TB
    P["Frozen diagnostic plan"] --> M["Measurement worker"]
    P --> V["Verification worker"]
    S["Identified source rows"] --> M
    S --> V
    M --> A["Ordered observations"]
    V --> B["Independent observations"]
    A --> C["Check owner, roles and positions"]
    B --> C
    S --> C
    C --> D{"Policy accepts?"}
    D -->|Yes| F["Publish verified records"]
    D -->|No| R["Reject the group"]
```

Each worker checks the input bank and prepares the permitted assignments.
It invokes the callable for each occurrence. The parent independently
reconstructs row positions from the source key column. If the plan says
`right → B` and a receipt says `right → C`, the parent rejects the group
before considering the numerical comparison. This holds even if B and C
are numerically identical. See [execution and reload](../../src/viper/diagnostics.py)
and the [binding tests](../../tests/test_bound_measurement.py).

Repeated calls can reuse previously checked immutable inputs. A new
authorization still needs its own execution identities and observations.
The [session proofs](../../lean/Batch.lean) state the conditions for reuse.
The [Python session](../../src/viper/_diagnostic_session.py) owns process
isolation and checks worker responses. Reordering owners can expose a
counter hidden in a metric. Passing that experiment cannot prove that
arbitrary Python code is stateless.

## 3. What “Python conforms to Lean” means

Three mechanisms answer different questions. There is no single procedure
that proves an arbitrary Python implementation equivalent to Lean.

### Does the Python representation describe the same operations?

At development time, **reflection** inspects the declarations known to Lean.
The [schema generator](../../lean/GenerateSchema.lean) enumerates the fields
of `Diagnostic.Observation` and the constructors of `Portable.Expr`. Its
[Python renderer](../../tools/generate_lean_models.py) emits the two private
model modules and a [versioned operation inventory](../../tests/golden/portable_expression_v1.json).
The build regenerates them in memory and checks their bytes against the
checked-in files.

For a dot product, both inputs must mention the same axis variable in Lean.
Reflection checks that identity. The generated Python validator compares
the two ordered axes at runtime. A caller cannot supply a third axis to
override the result. Python supplies its own validation rules for exact
fractions and collection positions. These are reviewed translations,
so the [model tests](../../tests/test_portable_expression.py) also try
invalid shapes, repeated positions and inexact constants.

### Does this particular call satisfy the specification?

At runtime, **certificate checking** evaluates a concrete claim. A witness
such as a row position lets the checker verify the proposed answer against
the source. This is a form of **certifying computation**. The implementation
that found the row can use a fast index. The checker only needs the original
source and enough evidence to verify the selection.

```mermaid
flowchart TB
    R["Python role and key"] --> I["Proposed row position"]
    I --> W["Encoded claim and witness"]
    S["Source and expected scope"] --> W
    W --> D["Lean frame decoder"]
    D --> K{"Checker accepts?"}
    K -->|Yes| A["Return this request's nonce"]
    K -->|No| F["No acceptance"]
    T["Soundness theorem"] -.->|explains a successful decision| K
```

For one hit, the [table checker](../../lean/Artifact/Keyed.lean) compares
the proposed position with the original row and its shared axis. For an
absence claim it must exclude every row with that key. To justify a lookup
for all keys, [coverage](../../lean/Artifact/Coverage.lean) additionally
accounts for the entire source domain. These are three different claims.

The [signature check](../../lean/MetricSignature.lean) concerns ordered
roles, homogeneous argument types and an allowed key rule. The
[Python source check](../../src/viper/_metric_signature.py) inspects the
pinned declaration. Two functions with identical annotations can compute
different numbers. Signature acceptance says nothing about that difference.

### Did Python supply the right evidence?

A **correspondence test** exercises the real boundary. For instance,
[stage provenance tests](../../tests/test_stage_provenance.py) compare
Python decisions with Lean for concrete stage histories. A proof such as
[entry_iff_wire](../../lean/Bridge.lean) states explicitly which decoded
scopes, keys and observations must correspond to a call. The host must
actually meet those premises.

The [packed codec proof](../../lean/FrameCodec.lean) establishes a round
trip for its Lean encoder and decoder on encodable frames. It also preserves
the decision for a false claim. Python has its own byte writer.
[Transport tests](../../tests/test_probe_session.py) and
[real source tests](../../tests/test_entity_resolution.py) exercise it.
A round-trip proof for the Lean encoder alone cannot cover the Python writer,
a swapped file or a changed executable.

### What the compiled checker receives

[The probe client](../../src/viper/_entity_probe.py) runs a pinned executable.
A session request begins with a four-byte body length and one operation byte.
[Lean dispatch](../../lean/Probe.lean) bounds the size, selects one decoder
and returns the nonce of an accepted request. The nonce ties the reply to
a pending exchange. Authentication of the source and executable is separate.

| Mode | Body | Decision |
| ---: | --- | --- |
| 0 | Packed rows and observations | Check the requested bindings. |
| 1 | Packed rows and observations | Also check coverage of the admitted keys. |
| 2 | Text signature and assignments | Check the permitted ordered role assignments. |
| 3 | Text outcome pairs | Compare each pair under the declared policy. |
| 4 | Text absence claim | Verify a single missing key. |
| 5 | Source rows and paired cosine claims | Check the selected rows and exact numerical outcomes together. |

## 4. Where the arithmetic guarantee comes from

An **expression** specifies mathematics. A **request** names the fields to
retain, in order. A **plan** computes them and supplies a proof of agreement
with the request. The **encoder** converts each exact result to binary64.
The **verifier** can check a proposed report against the original request
without trusting which plan produced it.

The word *compiler* has two uses here. Python compiles an experiment
declaration into a runnable plan. The metric work concerns a smaller
language of typed expressions and proved rewrites. Today the restart plans
are explicit Lean definitions. Automatic selection of a plan for a captured
Python expression remains future work.

```mermaid
flowchart TB
    B["Checked binary32 words"] --> U["Signed integer units"]
    U --> C["Cosine dot product and norms"]
    U --> Q["Exact rational coordinates"]
    Q --> P["Certified expression plan"]
    P --> E["Binary64 encoder"]
    E --> R["Proposed report"]
    C --> K["Check cosine magnitude and sign"]
    R --> V["Check named fields against request"]
    H["Nearest-even midpoint rule"] --> K
    H --> V
```

[Binary32 decoding](../../lean/Portable/Binary32.lean) counts steps of
size 2⁻¹⁴⁹. A positive half has 2¹⁴⁸ such steps. The cosine path cancels
the common scale in the ratio. The expression path keeps it as an exact
rational denominator. This difference matters because a cosine can involve
an irrational square root. Both paths can still compare a nonnegative
magnitude with a [binary64 midpoint](../../lean/Portable/Rounding.lean)
by squaring and clearing denominators.

| Request | Computation | What the proof protects |
| --- | --- | --- |
| Restart separation only | Subtract two pairs of vectors, take one dot product and divide by two. | The factored score agrees with the four-product expression, including missing inputs. |
| Separation and all four products | Compute the four products once and reuse their exact values in the score. | The score, the components, their names and their order all survive. |

For the [worked restart](portable-metrics.md#reproduce-the-restart-example-by-hand),
the exact score is one third. The [encoder](../../lean/Portable/Encoder.lean)
finds `0x3fd5555555555555` by binary search. A worker proposing the next
code fails the neighboring-boundary test. Two workers proposing that same
wrong code still fail. [Report verification](../../lean/Portable/Output.lean)
proves that checking the first report and comparing the second for exact
equality is sufficient for the same request and inputs.

That theorem applies to the rational report path. For ordinary diagnostics,
[comparison policies](../../lean/Diagnostic.lean) distinguish bitwise identity,
absolute tolerance and attribution alone. Attribution permits different
finite values. Portable cosine has a stronger [source-bound rule](../../lean/Portable.lean)
that checks the arithmetic and admits an undefined outcome for a zero norm.

## 5. What a report can safely display

An observation carries its ordinal, field, ordered bindings and outcome.
The execution supplies its identity. [Projection](../../lean/Occurrence.lean)
recovers the measured occurrence from the verified pair. An
[address](../../lean/MetricAddress.lean) keeps the original file owner
and row number when a reader filters or reorders the rows.
[Visualization](../../src/viper/visualization.py) uses reloaded observations.
The chart can therefore point back to the measured field. Interpreting
that field scientifically remains the reader's job.

## 6. Extending the system

A new metric that composes supported operations can use the existing
semantics and structural induction proof. A new primitive needs a meaning,
an implementation and a proof that they agree. A faster plan must preserve
the complete request. A new input format needs a source interpretation and
evidence that the delivered arguments match it. The
[interoperability reference](../reference/lean-python.md) gives the naming
rules, generated artifacts and maintenance steps.

The next missing link is a versioned Python request that a Lean decoder
can reconstruct and validate. The request must fix roles, constants, output
order and numerical policy. Provenance must then bind that request to the
authorized input source, owner and executable. The
[portable metrics checklist](../../checklists/portable-metrics.md) tracks
these separately so that adding an operation to the schema cannot be
mistaken for end-to-end verification.

## 7. Batched GPU execution (proposed)

Suppose two calls have the same vectors but different owners. A device can
return identical bits for both. Those bits cannot tell the host which
occurrence produced each reply. The host must check the assignment against
the authorized source rows and restore the requested order before publication.

The [GPU contract](../../contracts/portable-gpu.md) puts scheduling below
the expression language. One request can run on many sets of inputs.
A restart score alone can use the one-dot plan. A request for all five
fields must keep the four component products. This choice precedes any
decision about kernel fusion, memory layout or tile size.

```mermaid
flowchart TB
    A["Request and authorized calls"] --> B["Check bindings and assign work"]
    B --> C["GPU tiles"]
    B --> D["Expected positions and fields"]
    C --> E{"Replies match assignments?"}
    D --> E
    E -->|No| F["Reject attempt"]
    E -->|Yes| G{"Numerical check"}
    G -->|Certified| H["Restore original order"]
    G -->|Inconclusive| I["Evaluate exactly"]
    G -->|Invalid evidence| F
    I -->|Success| H
    I -->|Failure| F
    H --> J["Check complete group and owners"]
```

The current [verifier](../../lean/Portable/Output.lean) recomputes the exact
value. A GPU can propose a number, but verification may still dominate the
runtime. The [execution checklist](../../checklists/portable-gpu.md) therefore
separates device timing from the time to obtain a verified report.

Two candidate techniques could reduce that cost. An integer accumulator
must have enough bits for every permitted partial sum, including sums that
later cancel. A certified interval must fit entirely inside a single
rounding region. For example, if it straddles the boundary between two
adjacent binary64 values, recompute exactly. Neither path is qualified yet.
