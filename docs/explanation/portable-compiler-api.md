# Writing a metric once in PyTorch, NumPy or JAX

**Overnight contract · user interface and compiler boundaries**  
[Requirements](../../contracts/portable-compiler.md) · [Checklist](../../checklists/portable-compiler.md) · [Mathematical language](../../contracts/portable-compiler.md#the-request)

**Default workflow**

Keep the ordinary VIPER workflow. The author writes a function with the usual library operations. During a managed measurement VIPER checks whether it can certify the complete calculation. If it recognizes the mathematics and authenticates its inputs, it supplies portable results automatically. If an otherwise valid function uses an unsupported operation, VIPER runs the original function and labels its result **native**.

The [array adapters](../engineering/numpy-capture.md) support restricted NumPy,
PyTorch and JAX calls. The [CPU verification guide](../engineering/cpu-correspondence.md)
describes the separate guarantees for recorded calls, typed plans and column execution.

## 1. The code a researcher writes

Each input is a matrix of selected rows. The columns represent the same features in the same order. The four groups can have different row counts.

```text
import torch
from viper.metrics import measure, metric


@metric(metric_id="restart_separation", mode="stateless")
def restart_separation(a_r, b_r, a_s, b_s):
    a = a_r.mean(dim=0)
    b = b_r.mean(dim=0)
    c = a_s.mean(dim=0)
    d = b_s.mean(dim=0)

    same = torch.dot(a, c) + torch.dot(b, d)
    swapped = torch.dot(a, d) + torch.dot(b, c)
    return (same - swapped) / 2


separation = measure(restart_separation)
```

Calling `restart_separation(a_r, b_r, a_s, b_s)` directly on tensors always uses PyTorch. A researcher can still call `.backward()` on a differentiable result. The decorator attaches metadata and returns the original function.

**Managed experiment**

Attach the measured metric to the existing stage with `metrics=(separation,)`. Inside that stage, the following call records a scalar. Here `groups` maps the four parameter names to the corresponding groups supplied by the dataset adapter.

```text
from viper.metrics import recorded_observation, recorded_value

measurement = context.metrics["restart_separation"].record(**groups)
print(recorded_value(measurement))
observation = recorded_observation(measurement)
print(observation.status if observation else "legacy")
```

Launch the configured study as usual.

```text
from viper import execution
from viper.authoring import plan

draft = plan(experiment=study)
result = execution.run(draft)
```

These are excerpts from a study. Its stage owns `context`, and the application supplies `groups` and `study`. The [existing CPU example](../../examples/cpu_quickstart.py) shows study construction. The metric body needs no data-loading, proof, batch or device code.

**Where the inputs come from**

For a saved fit the application identifies a program and restart. Its adapter returns a reference to the producing file, selection and feature labels. VIPER verifies the reference before use. A native call receives the selected arrays in the original framework. A portable call reads the same source bits through the checked projection. Equal numbers alone cannot identify a source. A live array with no retained source can still be measured natively. A claimed source that fails authentication is an error.

### Does VIPER run my code twice?

The decorator registers the function. Direct calls still enter PyTorch, including calls inside a training loop. VIPER takes control when you ask it to measure a metric. It can also inspect a function when you explicitly ask it to compile one.

| Action | What happens to the Python body | Numerical work |
|---|---|---|
| Direct call | Receives the tensors you supplied | PyTorch computes normally and supports gradients |
| First eligible capture | FX enters the screened function with symbolic stand-ins called proxies | The proxies record operations. The metric consumes no real tensor data. |
| Verified measurement | The selected plan supplies both workers. The original function receives no real tensors. | Two independent executions, verification before publication, authenticated loads and explicit audits |
| Valid unsupported measurement | The original function receives the actual arguments once per scheduled invocation | The original library computes a native result |
| Conflicting evidence | The measurement fails | No native retry to bypass verification |

For example, when Python reaches `a_r.mean(dim=0)` with a proxy, it records which input to average and which dimension to reduce. The next instruction receives a proxy for that mean. The dispatch observer must also detect a second run of the captured graph on real tensors after tracing, including on a cache hit. The unoptimized restart graph therefore contains four means and four dot products even if the eventual plan can calculate the final score with one dot product.

The distinction matters for side effects. Ordinary Python statements can run during tracing. VIPER screens the source first and directs valid effectful code to native execution before any speculative call. A checked capture can be reused only while its recorded assumptions hold. Every new measurement must authenticate its own bindings.

Calling a metric directly and then asking VIPER to record it requests two separate calculations. Pass the inputs to `record` once when a measurement is all you need. Recording can take time or synchronize a device. The contract gives no guarantee of asynchronous or zero-cost execution.

### Which API does what?

| Action | User interface | Contract |
|---|---|---|
| Declare and configure | `@metric(...)` and `measure(fn)` | Keep the existing syntax. No portability switch. |
| Run a study | `execution.run(draft)` | Normal entry point. The same planner classifies each measurement. |
| Inspect one calculation | `portable.compile(fn, **groups)` | Optional. Return a bound plan with its intended route, framework, reason and typed expression if available. Produce no measurement. |
| Evaluate one calculation | `portable.evaluate(fn, **groups)` or `portable.evaluate(compiled)` | Optional. Use the same planner, execution and verification path. Return the result and its evidence reference. |
| Call the original function | `fn(**tensors)` | Ordinary framework behavior. No VIPER measurement. |

```text
# The two evaluation forms are alternatives.
from viper import portable

compiled = portable.compile(restart_separation, **groups)
print(compiled.route, compiled.reason)
result = portable.evaluate(compiled)

# A notebook can skip inspection and use this instead.
result = portable.evaluate(restart_separation, **groups)
```

The helpers accept a plain, stateless callable or the original decorated one. A compiled plan binds its inputs. Supplying replacements to a bound plan fails. A later evaluation rechecks the binding and receives a fresh execution identity. Raw live inputs selected for a native preview stay process-local. A saved native plan needs durable references or a new authorized binding. Inspection never supplies a certificate.

**One planner**

Both helpers share the managed planner and verification path. The [private execution code](../../src/viper/_portable_execution.py) runs the two calculations. The [workspace publisher](../../src/viper/_portable_run.py) records the verified metric for the owning run. Preserve the public expression, plan and independent verification tools. Individual measurements retain distinct authorizations. Submit a known collection through the existing diagnostic workload path for joint planning.

### Retrieve a saved metric

The design excerpts above describe the managed and callable interfaces. These executable examples use an existing plan and a trusted result ID.

Use the result ID retained by the producing run. Several diagnostics can reuse that reference. Each report selects the diagnostic results to present.

```python
from viper import portable

result = portable.load(result_id)
address = result_id.select("separation")
score = portable.value(address)
```

VIPER authenticates the saved bytes against the trusted reference and checks the result's internal bindings. The original input and Lean checker can stay offline. A failed load raises an error. Only an explicit audit requests fresh numerical verification.

### Audit the original calculation

```python
reproduced = portable.audit(result_id)
```

VIPER retrieves the pinned input and checker from the artifact store, reconstructs both workers' expected graphs and checks the ordered field values against the original formulas. Use a compatible runtime. The checker must match the trusted installation or an independently configured `VIPER_CHECKER_SHA256`.

### What VIPER retains

The publisher registers an assignment before starting the workers. A completed measurement yields an `ArtifactRef`. Its digest identifies the producer and the complete ordered field payload. Use `result_id.select("gap")` to cite a field. `portable.load` reads the two-field result and `portable.evidence` authenticates its versioned physical record, including the plan, authorizations, worker traces and dependencies. Each successful `portable.audit` records a separate verdict against the original result. Historical stage outputs require their verified run pointer.

A managed `ArtifactPointer` must identify the exact output listed in the successful attempt's `metric_verification_files` and the stage's artifacts. For standalone results, the native workspace inventory must independently list exactly the supplied `ResolvedFileRef` at the authorized output path. Managed reads require the producing run's pointer. Keep the workspace inventory and the run reference separate from editable result storage. W1-PB-07 will connect stage measurements and standalone evaluation to this publisher. Local retention lasts only as long as the artifact store keeps all three files.

### Compatibility that the implementation must provide

The [current stage worker](../../src/viper/metrics.py) supplies a context as the first argument. [Bound diagnostic roles](../../src/viper/_metric_signature.py) currently require one concrete entity type and a float return. A plain tensor signature needs a new, versioned calling convention. Use the existing frozen signature or explicit `MetricContext` annotation when available. Preserve existing unannotated context metrics under their recorded convention. For a new stateless declaration, bind the recorded arguments against the actual signature with and without an injected context. Choose the unique matching convention. When both could match, require disambiguation by an existing signature or annotation. Infer the ordinary array case without requiring annotations or an extra decorator flag. Keep existing context, stateful, entity and joint-key checks intact. Preserve reserved `epoch` and `step` recording arguments. Reject ambiguous or invalid declarations before changing how a function is called.

### Which result owns the numbers?

One call to a metric produces one `MetricResult`. A metric can return a single scalar or an ordered set of named scalars. Preserve the names and positions even if a framework sorts keys. A scalar objective selects one field explicitly. The existing scalar stage sink keeps its scalar contract.

| Object | Responsibility | Restart example |
|---|---|---|
| Metric function | Define the calculation and output order in the function. Use `@metric` and `measure(fn)` for a managed study. | Four products, two averages and their difference. |
| `MetricResult` | Bind one application to its inputs, ordered values and evidence. | One comparison of programs 13 and 9 across restarts r and s. |
| `diagnose` | Partition observations by their group and reduce the eligible exact values. | How often do the programs exchange identities across restarts? |
| `ReferenceResult` | Keep ordered summary references. Each summary resolves its selection and exact statistics. | Which comparisons reversed, with references to the mean separation and reversal fraction. |
| `Application` | Bind presentation parameters and diagnostic inputs once. | A heatmap and a table can use the same diagnostic result. |

Two diagnostics can select fields from the same stored metric result without another evaluation. Each reference keeps the producing measurement address. A diagnostic records its own grouping and selection separately. Multiple reports can in turn reuse one diagnostic result.

A mean or reversal fraction is a metric calculation. Save the resulting certified `MetricResult` with the ordered source references, selection policy and denominator. Multiple summaries can belong to one result when the metric requests them together. Record failed or excluded comparisons separately. A group with no valid comparisons has an undefined mean and reversal fraction.

A reversal uses the exact predicate `same_minus_swapped < 0`. A tie contributes zero reversals. Retain verified sign evidence for that decision because a negative rational can round to zero. For an exact mean across comparisons, retain the exact operands or compute the summary before rounding. An average of previously rounded fields is a different metric. A report can format stored numbers. Any new numerical claim needs its own metric definition and verification.

The [two-question regression](../../tests/test_portable_metric_reuse.py) exercises the existing storage boundary. Two consumers select fields from the same artifact with execution, audit and input resolution disabled. It covers metric reuse. The [scientific regression](../../tests/test_portable_scientific.py) follows those references into saved summaries and reports.

### Save a diagnostic and a report

Use `plan.measure(artifact=path, checker=checker)` to obtain a fresh standalone measurement ID. The example below uses an existing `separation` field. Each group supplies ordered pairs of `(subject, measurement)`. Add a third element for an exclusion reason. Use `(subject, None, reason)` for a failed measurement. Each exclusion applies only to its occurrence within that group.

```python
diagnostic_id = portable.diagnose(
    {"13/15": (("2/3", result_id),)},
    field="separation",
    metadata={
        "question": "How often does the ordering reverse?",
        "group_by": "program pair",
        "inclusion": "Use every eligible comparison once.",
        "interpretation": "A negative gap indicates a reversal.",
    },
)
field, metadata, groups = portable.selections(diagnostic_id)
table_id = portable.report(
    title="Reversals", kind="table", field="reversal_fraction",
    diagnostics=(diagnostic_id,),
)
table = portable.load(table_id)
rate = portable.exact(portable.project(table_id)[0][0])
replayed = portable.audit(table_id)
```

The caller constructs the observations and exclusion reasons. The metadata describes those choices. Each group becomes a metric application binding the ordered subjects, selected fields and reasons. A group with only failed measurements retains the requested field explicitly. The original measurement owns its exact values, so repeated groups can recover classifications offline. Audit compares the registered exact values with the original evidence and replays both workers.

`load` authenticates one artifact. A saved report is an `Application` with title, kind, field and ordered diagnostic references. Repeating the request returns the same reference. Only a renderer producing new artifacts needs an execution and result. Use `portable.selections(diagnostic_id, verify=True)` for a checked inventory of the original observations and exclusions. The first index in `project()` selects a diagnostic occurrence and the second selects a group. Repeated uses retain their original positions. `portable.exact` reads a rational value or `None` for an undefined statistic from the local catalog. Rendering belongs to the application. Use `audit` to follow every saved dependency, including excluded measurements, and replay the numerical checks. Each invocation checks shared inputs once. The caller supplies the authorized subject-to-ID map and the scientific grouping rule. The BAMI adapter independently compares that inventory against each saved selection.

Use `portable.evidence(result_id).scalar(name)` for exact comparisons. Lean defines four selectable metric fields. A group with zero eligible measurements has `denominator=0`, `ties=0`, `mean=None` and `reversal_fraction=None`. Scalar access to either undefined ratio raises an error. When all attempted measurements failed, retain a reason for every missing input. VIPER pins the installed checker for that diagnostic.

### Keeping all seven fields

This example is an acceptance fixture. The application defines the metric and its field names. VIPER derives the arithmetic from typed operands and requested roots using the [general rules](../../contracts/portable-compiler.md#rewrite-and-selection-obligations). Consistent relabeling preserves optimization eligibility and requires a fresh binding to the newly named result.

For a single score, VIPER may use one dot product, `dot(a - b, c - d) / 2`. If a researcher also asks for the individual products, those four numbers are part of the answer. The function can return them in a dictionary. Here is a plain callable for the proposed standalone interface.

```text
def restart_separation_fields(a_r, b_r, a_s, b_s):
    """Request the four products, two averages and the gap in that order."""
    a = a_r.mean(dim=0)
    b = b_r.mean(dim=0)
    c = a_s.mean(dim=0)
    d = b_s.mean(dim=0)

    ac = torch.dot(a, c)
    bd = torch.dot(b, d)
    ad = torch.dot(a, d)
    bc = torch.dot(b, c)

    same = (ac + bd) / 2
    swapped = (ad + bc) / 2
    return {
        "a_r_a_s": ac,
        "b_r_b_s": bd,
        "a_r_b_s": ad,
        "b_r_a_s": bc,
        "same": same,
        "swapped": swapped,
        "same_minus_swapped": same - swapped,
    }
```

The proposed standalone evaluator accepts the function and its bound inputs directly.

```text
result = portable.evaluate(restart_separation_fields, **groups)
```

For single-column groups containing `[1, 1, 0]`, `[0]`, `[1]` and `[0]`, the four dot products are 2/3, 0, 0 and 0. The two averages are 1/3 and 0. The gap is 1/3. A direct PyTorch float32 call gave `0.3333333432674408`. Rounding the exact gap once to binary64 gives `0.3333333333333333`.

```mermaid
flowchart TD
    A["Four checked group means"] --> R{"Requested fields"}
    R -->|Gap alone| D["Two vector differences"]
    D --> O["One dot product divided by two"]
    R -->|All seven| F["Four shared dot products"]
    F --> S["Same and swapped averages"]
    S --> G["Exact difference"]
    F --> H["Seven ordered fields"]
    S --> H
    G --> H
    H --> B["Round each requested field once"]
    O --> B
```

Sharing the four products avoids repeating them in the averages and gap. VIPER still records each use in the original request. A mean can also be shared across calls in the same authorized workload. Its named role in each request stays attached to that use. Two different groups with matching dimensions may execute in a batch without sharing a value.

## 2. What happens when an operation lacks support?

```text
@metric(metric_id="entropy", mode="stateless")
def entropy(p):
    return -(p * torch.log(p)).sum()
```

For positive probabilities `[0.25, 0.75]`, this example produced `0.5623351335525513` in PyTorch float32 on the CPU. Logarithms fall outside the rational language. The proposed plan explains that the entire invocation will run in PyTorch. The experiment continues.

| What the user sees | Value |
|---|---|
| Metric | entropy |
| Status | native |
| Framework | PyTorch |
| Reason | unsupported_operation |
| Operation | torch.log |
| Result | 0.5623351335525513 |
| Bitwise portability | No guarantee |

The exact reason codes for automatic native execution are `unsupported_operation`, `unsupported_option`, `unsupported_dtype`, `unsupported_shape`, `unsupported_control_flow`, `unsupported_effect`, `mixed_frameworks`, `unavailable_adapter`, `unavailable_source` and `unbound_inputs`. Missing source means VIPER cannot inspect an otherwise valid callable. A mismatch with supplied evidence is an error. Validate claims first. Report the first capability limit in source order, then any missing optional bindings. Preserve the relevant operation and location when available.

A compiler message is an explanation such as “Entropy will run in PyTorch because VIPER cannot yet certify torch.log.” Show it once per distinct reason. Preserve it with the result. It requires no user intervention.

```mermaid
flowchart TD
    A["Managed measurement"] --> B{"Valid declaration and bindings?"}
    B -->|No| X["Record failure"]
    B -->|Yes| C{"Complete supported expression and evidence?"}
    C -->|Known limitation| D["Run original function"]
    D -->|Success| N["Native observation with reason"]
    D -->|Error| X
    C -->|Yes| E["Execute checked plan"]
    E --> F{"Evidence accepted?"}
    F -->|Yes| G["Certified measurement"]
    F -->|No| X
    C -->|Inconsistent capture| X
```

| Condition | Required behavior |
|---|---|
| Unsupported operator, dtype, valid unmodeled option, control flow, mixed framework or stateful code | Execute the original callable under its original lifecycle. Keep framework defaults, arguments, return checks and side effects. |
| No durable source was supplied for live inputs | Record a native observation with reason `unbound_inputs`. Never fabricate a producing artifact. |
| A returned dictionary includes one unsupported expression | Run the entire function natively once per ordinary invocation. Every field inherits that status. Other metrics in the same experiment keep their own route. |
| GPU lacks a supported kernel or width | Use the verified CPU implementation where available. Retain the actual backend. |
| A valid floating-point error interval spans two answers | Retry using exact arithmetic and record the retry. |
| A selected formula divides by zero, or a required mean is empty | Preserve the approved domain rejection. |
| Bad source digest, changed request, stale plan, conflicting translation, crashed checker, false certificate or execution error | Preserve the failure. Never convert it to a native success. |
| Native library raises an error or yields an invalid result | Preserve the error and existing validation. Never supply a placeholder number. |

**Unsupported and invalid have different meanings**

Only a recognized capability limitation or absent optional evidence permits automatic native execution. A missing optional capture adapter may leave the original installed library usable. A missing original runtime cannot execute its own function. Unexpected compiler exceptions remain errors. An explicitly certified acceptance run can record an unsupported native calculation for investigation, but it cannot count that observation as a successful certified result.

Check the declaration and available capabilities at planning. If the actual dtype or shape first becomes known during a stage, finish classification at binding and before evaluating the metric. Freeze the decision per call. Once a call enters the portable path, an implementation error cannot trigger an ordinary native retry.

## 3. One mathematical language across three libraries

```text
import torch
import numpy as np
import jax.numpy as jnp


@metric(metric_id="distance_torch", mode="stateless")
def distance_torch(x, y):
    return torch.sum((x - y) ** 2)


@metric(metric_id="distance_numpy", mode="stateless")
def distance_numpy(x, y):
    return np.sum((x - y) ** 2)


@metric(metric_id="distance_jax", mode="stateless")
def distance_jax(x, y):
    return jnp.sum((x - y) ** 2)
```

For x = (4, 6) and y = (1, 2), the differences are (3, 4). The squares are (9, 16), so all three produce 25. The typed expression sums coordinatewise squares. A proved rewrite can compute the difference once and supply it twice to a dot product. Keep the two operand uses in the evidence.

```mermaid
flowchart TD
    T["PyTorch function"] --> F["FX capture"]
    N["NumPy function"] --> D["Array dispatch"]
    J["JAX function"] --> P["Closed Jaxpr"]
    F --> I["Checked typed expression"]
    D --> I
    P --> I
    S["Authenticated values"] --> I
    I --> L["Lean semantics and proofs"]
    I --> C["Shared computation graph"]
    L --> O["Choose a proved calculation"]
    C --> O
    O --> CPU["Exact CPU"]
    O --> GPU["GPU proposal"]
    CPU --> V["Independent verification"]
    GPU --> V
    V --> R["Certified measurement"]
```

The frontend reads a formula. The backend executes an accepted calculation. A NumPy author can therefore benefit from a GPU implementation without rewriting the metric. A verified CPU route remains available when a supported formula exceeds device capability.

### Frontend contract

1. Resolve the callable, original source and helpers, config, library and version, actual argument types, dimensions, labels and immutable inputs. Select a frontend by the operations and bindings. Import aliases or function names alone provide insufficient evidence. Load optional adapters lazily.
2. Before tracing, admit only pure, supported source constructs. Inspect the source and bindings to screen for Python type tests, hidden effects, mutation, random values, host escapes and input-dependent branches. If purity or a single interpretation cannot be established, preserve ordinary execution. Never run unknown user code speculatively and then run it again for fallback.
3. Capture operations using the framework-specific mechanism below. Retain resolved overloads, options, shape constraints, constants, operand paths, output order and mappings back to source. Compare against an independently derived interpretation of the admitted source. Reject inconsistent traces. Keep capture assumptions in the plan identity and recheck before reuse.
4. Translate the accepted operations into the versioned [rational language](../../contracts/portable-compiler.md#the-request). Require typed decoding, complete operation coverage, checked source correspondence and a proof for each mathematical lowering. Preserve original syntax and uses before rewriting. This confines the proof to the checked mathematical expression and its established bindings. A trace alone can miss Python behavior.
5. Compare equivalent inputs on every frontend to independent golden expressions and exact references. Preserve frontend provenance separately even when the mathematical expression is shared.

| Frontend | Capture and translation | A decisive check |
|---|---|---|
| PyTorch | Use [FX symbolic tracing](https://docs.pytorch.org/docs/stable/fx.html?highlight=fx) on eligible functions. Read placeholders, function and method calls, constants and outputs. Check dim, keepdim, dtype, correction and overloads. | Distinguish row means from column means. Send an unmodeled tensor branch or scalar escape to PyTorch. |
| NumPy | Pass symbolic operands implementing [array dispatch](https://numpy.org/doc/stable/user/basics.dispatch.html?highlight=array). Resolve operators through ufunc dispatch, high-level functions through array-function dispatch and supported methods explicitly. | Preserve axis, dtype, ddof and keepdims. A coercion, mask, output buffer or broadcasting rule outside the supported profile uses NumPy. |
| JAX | Use [make_jaxpr](https://docs.jax.dev/en/latest/_autosummary/jax.make_jaxpr.html) on abstract shape and dtype inputs. Read the closed program, constants, primitive parameters and output structure. Check effects, weak types, precision settings and shape assumptions. | Check contraction dimensions and reduction axes. Recover the original named output order. A changed captured constant invalidates reuse. |

All three must handle squared distance, restart separation, its seven-field metric result, explicit population variance and a rational quotient. Require finite binary32 source coordinates, matching feature order and supported shapes for these acceptance examples. Each frontend must separately demonstrate the mapping of supported syntax. Configure the identity of a scalar literal explicitly. True division by the integer literal 2 in the restart formula becomes scaling by 1/2. A host expression already rounded to a floating value cannot silently become a different rational literal.

| Mathematical request | PyTorch | NumPy | JAX |
|---|---|---|---|
| Mean over rows | `x.mean(dim=0)` | `np.mean(x, axis=0)` | `jnp.mean(x, axis=0)` |
| Dot of two vectors | `torch.dot(x, y)` | `np.dot(x, y)` | `jnp.dot(x, y)` |
| Squared distance | `torch.sum((x-y)**2)` | `np.sum((x-y)**2)` | `jnp.sum((x-y)**2)` |
| Population variance of a vector | `torch.var(x, correction=0)` | `np.var(x, ddof=0)` | `jnp.var(x, ddof=0)` |
| Scalar quotient | `s / t` | `s / t` | `s / t` |

Here `s` and `t` are authenticated scalars or results inside the admitted formula. The denominator must be nonzero. A higher-rank dot needs separate handling of the dimensions it combines.

The meaning of an operation takes precedence over spelling. For population variance use `correction=0` in PyTorch and `ddof=0` in NumPy and JAX. A different variance convention must retain its actual denominator or run natively. Preserve explicit casts and intermediate rounding when they are expressed by the author, or keep the invocation native.

### Backend contract

For example, a difference of two row means can run on the GPU without changing the author's code. With B calls and D coordinates, the data movement and the arithmetic have different obligations.

| Expression | Candidate device implementation | Result |
|---|---|---|
| Selected vector | Gather by checked source position | B × D |
| Group mean | Sum each group and retain its count | B × D |
| Vector subtraction | Subtract corresponding coordinates | B × D |
| Dot product | Multiply and reduce over coordinates | B scalars |
| Scalar addition, subtraction and scaling | Apply the operation to each call | B scalars |

The table describes execution choices for the original seven constructors. A kernel still has to establish the exact result or an interval that rounds to a single binary64 value. Additional rational operations can use verified CPU execution while device support grows.

The backend accepts a typed request, authenticated binding references, ordered outputs, exact numerical semantics and legal plan proofs. It cannot infer meaning by calling the user's Python again. It must provide the actual plan, node-to-use mapping, ordered field proposals, source identities, executed device, certificates, retries and errors for independent checking.

Build one graph per authorized worker before grouping calls. Then select legal transformations, batch compatible operations, fuse kernels, reuse buffers or recognize dense multiplication. Keep the original requests. Force each choice separately during tests. Both workers establish their own bindings and results. `portable.execute` verifies each answer and original use before publication. Ask for `portable.audit` to repeat that verification.

A score-only request may use one dot product after a proof. The seven-field metric needs all four dot products, both averages and the gap. Compute the gap from exact quantities. A test involving consecutive integers at the binary32 precision boundary illustrates the difference.

| Value | Ordinary float32 on the tested CPU | Exact calculation |
|---|---:|---:|
| First mathematical dot product | 16,777,216 | 16,777,217 |
| Second mathematical dot product | 16,777,216 | 16,777,216 |
| Half the difference | 0 | 0.5 |

To reproduce this example, use the vectors `a = [16777216, 1]`, `b = [16777216, 0]`, `c = [1, 1]` and `d = [0, 0]` as one-row groups. A direct call rounds both large products to the same number. The portable result retains the extra unit before dividing by two.

Both direct calls and portable evaluation have a purpose. The direct call follows the library's arithmetic. A certified field uses VIPER's recorded numerical contract, with one final rounding to binary64. Never advertise arbitrary eager execution or an entire training run as bitwise portable.

## 4. What survives a saved run

For the same accepted expression, output order, authenticated input bits, selection, labels and numerical policy version, every accepted backend must return identical binary64 bits. Framework defaults that change the formula, inputs calculated upstream and gradients from ordinary library calls fall outside this guarantee.

The plan records a requested route of `portable` or `native`. Certification is a result of verification. A successful measurement has status `certified` or `native`. Errors are attempt records with no successful measurement. Preserve historical records with their original schema and guarantee. Display `legacy` when an older record has no comparable status.

| Record | Minimum required fields |
|---|---|
| Plan | Metric identity, source and configuration digests, calling convention, framework and adapter versions, binding identities, specialization guards, route, reason, ordered fields and numerical policy version. Include the typed expression and correspondence evidence on the portable route. |
| Measurement | Existing owner and value fields, guarantee status, plan reference, actual framework and backend, input references, output ordering and verification reference when certified. Native results retain a reason code, relevant operation or condition and available lineage. |
| Replay and presentation | Preserve status, reason and verification references through catalog, export, benchmark, objective selection, report and chart. Validate the bindings. Show native status alongside any native value. A mixed run has no blanket portability claim. |

Native values remain usable for ordinary reporting and objectives under their existing comparator and validation rules. A digest can protect their recorded bytes without certifying the arithmetic. Detect a missing reason, changed route, reused certificate or attempted status upgrade. A new adapter may certify a future run. It cannot change the meaning of a prior result.

## 5. Growth beyond the first release

A new spelling of a known exact operation needs a checked mapping and positive and negative examples. A derived formula built from existing operations also needs a proof of its domain and equivalence. A genuinely new operation such as logarithm needs a mathematical definition, domain rules, a numerical error or rounding argument and backend evidence. Keep unsupported formulas useful through native execution while that work proceeds. Preserve the existing dedicated cosine checker.
