# VIPER and BAMI metric developer preview

December 18, 2026 · dev/metric-api-1217 · CPU

**34 of 34 original findings addressed.** The
[0.7.6b5 wheels](https://github.com/pvd232/viper/releases/tag/preview-0.7.6b5)
include the VIPER runtime. BAMI’s independent study reference remains a
separate build. Earlier metric traces require their writing version.

The follow-up checks include 1,978 comparisons, 13,846 exact fields and 64
summaries. Publication and replay matched the exact reference. Timings below
come from the initial preview. The follow-up also covers three issues from
the public API review.

- HTTP and diagnostic authors supply ordinary inputs. VIPER computes the
  file fingerprints internally. A regression test follows declared argument
  and result types through one level of public methods and fields.
- Run bundles carry the evidence for their metric streams. The recipient
  supplies the trusted manifest digest and Git source history. Validation
  reconstructs the necessary records in an isolated registry.
- The Lean generator now links 163 Python modules, 522 classes and 1,834
  fields. The 259 original passive declarations remain in the audit.

For an existing run, use `artifact(result.path)` or `artifact(result.run_id)`.
An ID requires one indexed publication. If several match, use its
`resolved.yaml` path. Both forms return an `Artifact` you can open or pass
directly to a later stage.

## Write a metric

```python
from viper import metrics

@metrics.metric
def pair_score(x, y):
    a, b = x.mean(axis=0), y.mean(axis=0)
    return {"dot": a @ b, "distance2": ((a - b) ** 2).sum()}
```

Pass `metrics=(metrics.measure(pair_score),)` when declaring the stage. Inside the stage, use the same function object. Here `groups` contains the authenticated x and y selections from the data adapter.

```python
result = context.metrics[pair_score].evaluate(**groups, epoch=1, step=2)
print(result.metric_id, result.epoch, result.step)
print(result.status, result["dot"])
ref = result.ref
```

The callable determines its lifecycle. A function takes direct inputs and can request keyword-only config. Subclass StatefulMetric for an accumulator. String keys, the MetricContext import and mode arguments fail. StageContext remains the stage interface. The optional metric_id controls the persisted ID. The new API intentionally breaks older authoring code.

## Inspect and evaluate the saved BAMI fit

Run inside a VIPER workspace with the BAMI preview launcher. The selection uses the original one-based program and restart IDs.

```python
from pathlib import Path
import os
from bami.diagnostics.compiled_restart import restart_metric
from bami.diagnostics.restart_panel import recover_panel
from viper import metrics

fit = recover_panel(Path(os.environ["BAMI_PORTABLE_INPUTS"]))
groups = fit.restart_groups(programs=(13, 15), restarts=(5, 6))
preview = metrics.compile(restart_metric, **groups)
if not preview.eligible:
    raise ValueError((preview.reason, preview.operation, preview.line))
ref = metrics.evaluate(preview)
result = metrics.load(ref)
print(result.exact("same_minus_swapped"))
check = metrics.audit(ref)
assert check.subject == ref and check.fields.decision == "passed"
```

Each standalone evaluation issues a new occurrence. Scalar, stateful and named stage evaluations return a `MetricResult` with an immutable `.ref`. Use `log(value)` for an existing native scalar. Native results expose reason, operation and line when available. A native result carries no exact certificate. Missing verification, stale bindings and disagreement fail closed. Opaque options fail during reusable inspection. One-shot native evaluation remains available for valid unsupported calls.

The expression builder and NumPy, PyTorch and JAX adapters share aligned vector addition, subtraction, multiplication, division, powers and coordinate selection. The supported operations include dot products, sum, product, mean, population variance and count within the typed language. Each frontend retains its own accepted syntax. The checker enforces strict partial division. The domain excludes implicit broadcasting and arbitrary framework operations. The batch kernel specializes whole-group means, products and rational combinations with nonzero constant divisors. The checked BAMI path validates each output against Lean and the pinned reference. This preview adds no theorem for the entire Python batch implementation.

## How a callable selects a plan

The [planner](../../src/viper/_portable_rational_graph.py) shares identical
subexpressions across outputs. It compares up to 12 legal combinations of
rational, scaled integer and column execution. The estimated work counts
visits, materialization and arithmetic, charging eight units for rational
work, one for integer or column work and 256 per column launch. The first
minimum wins. These weights estimate work rather than elapsed time. The
independent worker keeps the rational implementation. The saved trace
records the alternatives, costs and selected index for replay.

## Results and cost

Darwin arm64, CPython 3.14.6, NumPy 2.5.5. Timings are local observations. Each standalone median uses three calls with the original two keys. The report run includes 1,978 comparisons, 64 checked summaries and four saved views. The checked panel is a component of full publication.

| Path | Before | Last preview run |
|---|---:|---:|
| One comparison, end to end | 2.005 s | 1.722 s |
| Full arithmetic kernel, median of three | 7.10 ms | 17.38 ms |
| Panel with independent Lean evaluation | 5.313 s | 5.542 s |
| Full publication | 8.607 s | 10.041 s |
| Complete replay, two reads | 343–352 ms | 417–471 ms |
| Open four saved views with summary computation disabled | unavailable | 45.3 ms |

The additional publication and replay cost remains measurable. Timing variability and the additional evidence preclude attributing the change to one component. The shared worker now evaluates four means and four dots for the seven-field probe. The original per-output graph used 20 means and 12 dots. The independent path still evaluates 24 means and 12 dots.

All 13,846 checked fields matched the independent exact reference. The older decimal CSV differs in 12,407 binary64 encodings, with a maximum absolute difference of 3.89 × 10⁻¹⁵ and zero sign changes. The study has 41 reversals, zero ties, 51 program pairs and 12 leave-one-restart-out groups. Use the exact reference for bit comparisons.

## Review status

Fixed means the preview addresses the reported behavior. It conveys development status only. Historical contract sign-off and release remain separate.

| ID | Priority | Original finding | Status | Implementation or remaining work |
|---:|---|---|---|---|
| 1 | P1 | The managed recorder rejects the seven outputs | Fixed | Named stages publish a reference for all seven outputs. Catalog lookup preserves the producing occurrence. |
| 2 | P1 | Valid NumPy type hints break managed authoring | Fixed | Signature freezing accepts NumPy NDArray annotations. A declared-access stage passed through execution.run. |
| 3 | P1 | A certified standalone result cannot enter the saved workflow | Fixed | metrics.evaluate publishes a MetricResult reference. The standalone loader and checked summary path consume it. |
| 4 | P1 | The public reader rejects results written by the BAMI publisher | Fixed | The public readers resolve the saved BAMI metric, diagnostic and report and reject the wrong result kind. |
| 5 | P1 | The displayed certification and durable verdict are disconnected | Fixed | The issued application, worker identities, fields and exact evidence bind to a persistent check on the metric. |
| 6 | P1 | BAMI reconstructs a file instead of selecting the saved fit | Fixed | BAMI selects the original verified fit buffers. VIPER hashes the immutable rows and copies only requested positions. The adapter constructs zero storage objects. |
| 7 | P1 | The call loses the original producer and comparison key | Fixed | The comparison key, original producer inventory, ordered axis, rows and role bindings travel with the request. |
| 8 | P1 | The full report uses a separate computation path | Fixed | One restart_metric function drives individual and batched execution. The independent Lean and archive calculations remain separate. |
| 9 | P1 | The two scientific questions are combined in the published report | Fixed | The report cites program-pair and omitted-restart diagnostics independently. It retains the combined inventory as well. |
| 10 | P1 | Published group summaries lack individual metric results | Fixed | All 64 summaries have verified results with eligibility, reversals, ties, rate, mean and population variance. |
| 11 | P1 | The public report cannot express the existing BAMI views | Fixed | visualization.save_views publishes all four ordered views with the source diagnostics in one transaction. visualization.views reads them without summary recomputation. |
| 12 | P1 | An audit returns the original subject and hides its verdict | Fixed | metrics.audit returns a new verdict with its original subject. Missing checkers record an inconclusive attempt and stop replay. |
| 13 | P1 | The two advertised evaluation forms disagree | Fixed | Reusable inspection rejects opaque options up front. A direct native call still accepts the original object. |
| 14 | P2 | The shared worker shares only within a single output | Fixed | All seven roots share one graph. Four means and four dot products replace 20 and 12. The reference worker stays independent. |
| 15 | P2 | The public callable misses the shared planning and trace path | Fixed | The shared CPU worker prices admissible plans over all outputs. Dispatch and reload validate the plan, costs and visit counts. The reference worker uses independent rational arithmetic. |
| 16 | P2 | Positional-only signatures have no standalone call form | Fixed | compile and evaluate accept positional and keyword arguments with the original function signature. |
| 17 | P2 | Capability reasons can point at the wrong input | Fixed | The adapter identifies explicit unsupported options separately from missing source bindings. |
| 18 | P2 | Repeated source reads and a complete panel scan per key | Fixed | The recovered immutable panel indexes original keys once. Groups share an authenticated read per phase. A changed copy revalidates. |
| 19 | P2 | Inspecting a plan prints source data and compiler internals | Fixed | The preview exposes field names, eligibility, frontend, reason, operation and line. Buffers and compiler internals stay behind private attributes. |
| 20 | P2 | Independent workers launch serially for every callable evaluation | Fixed | The CPU worker processes launch concurrently with independent execution identities. |
| 21 | P2 | A clean installation requires manual checker placement | Fixed | Each platform wheel supplies verifyPortableOutput, verifyScreen and the native CPU kernels. The installation test evaluates, reloads and independently audits a metric. |
| 22 | P2 | Three result layouts expose different representations | Fixed | Each recording returns an ArtifactRef. metrics.load resolves a MetricResult. Verified catalog rows preserve position, epoch and step across repeated values. |
| 23 | P2 | The standard recipe requires execution infrastructure as input | Fixed | The ordinary saved-fit path needs a fit and comparison key. The launcher supplies the checkout and checker builds. |
| 24 | P2 | An application has to use private storage and projection machinery | Fixed | VIPER issues the batch before dispatch and commits dependent results atomically. BAMI supplies study policy, independent verification and report content. |
| 25 | P2 | Selection policy is supplied separately from its enforcement | Fixed | The BAMI producer checks the pinned panel and membership. Its audit independently compares every ordered subject, policy and exclusion. Generic diagnostic metadata alone carries no study-wide coverage claim. |
| 26 | P2 | Multiple stores and lookup conventions obstruct reuse | Fixed | Standalone report directories now own a workspace marker. One ArtifactRef resolves in the selected workspace, including through storage.workflow. The CLI receipt stores its digest. |
| 27 | P2 | A default or legacy signature can pick the wrong convention | Fixed | Direct binding uses the function signature. String lookup, mode arguments and injected context have been removed. |
| 28 | P2 | Native status lacks a single user-facing explanation | Fixed | Native results expose status, reason, operation and source line when known. An invalid certificate stops evaluation. |
| 29 | P2 | Stage inputs expose file objects even without the compiler | Fixed | Stage and loader inputs provide scoped read operations without an identity attribute. Storage implementations remain importable in their defining Python modules. |
| 30 | P2 | New workspaces regenerate the storage dependency | Fixed | Workspace templates and examples use reader operations and callable metric keys. |
| 31 | P2 | A generic output declaration defaults to a single study format | Fixed | The control-fit profile is explicit at the BAMI declaration. Other loaders can still supply conventional files. |
| 32 | P2 | The existing plotter expects a different diagnostic type | Fixed | diagnostic_svg accepts a saved diagnostic reference and a named field. The holdout SVG retains 12 rows and its source reference. |
| 33 | P2 | A previous diagnostic definition gets a generic replay failure | Fixed | Replay identifies incompatible diagnostic definitions explicitly. Old catalogs remain untouched. |
| 34 | P3 | One module conflates guarantees, authoring, execution and reporting | Fixed | The public viper.portable module is gone. Operations live in metrics, diagnostics, visualization and compiler. A low-level test fixture stays outside the installed package. |

## Verification scope

Focused runs included 162 VIPER tests, a subsequent 77-test API run, 15 checks after the final row selection change, and 31 BAMI tests on the final catalog. These runs overlap. The three frontend suites and the application-specific exact replay ran on CPU. Lean rebuilt the runtime checker and the affected entry and routing modules. The direct entry theorem guard passed. These earlier runs excluded the full axiom audit, repository suites and GPU execution. The [wheel check](../../tests/wheel_smoke.py) separately covers installed CPU execution and replay.

The pre-change HTML review captures the initial diagnosis. This document supersedes its proposed API examples.

## Deferred work

**Certified gradients for training.** Define the forward arithmetic and backward
rule for each admitted differentiable primitive, including rounding, domains
and points where the derivative is undefined. Link the Lean statements to
the framework backward pass and test both a matching and a substituted
gradient before exposing a certified training loss with `.backward()`.
Today PyTorch owns differentiation. Logging captures an observed scalar.
A certified evaluation covers the admitted expression on its captured inputs.
