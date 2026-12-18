# Array metrics on the exact CPU path

VIPER recognizes the supported subset of ordinary NumPy, PyTorch and JAX functions in
[portable.compile and portable.evaluate](../../src/viper/portable.py)
and [managed metric recording](../../src/viper/metrics.py). A normal Python
call continues to use its original library. A managed call requires each operand to come from
a checked `portable.Group`. Live arrays without file references remain native.

## Example

The file below contains two rows of little-endian binary32 values. Each group
binds an ordered feature axis, the original row numbers and the framework value.
Use a matrix for a group, a vector for one row, or a scalar for a single cell on a one-column axis. The file must match
its declared identity. Save the example in a Python source file and build the
checker in the [Lean project](../../lean/lakefile.toml) with
`lake build verifyPortableOutput` before evaluation.

```python
from io import BytesIO

import numpy as np
from viper import portable
from viper.artifact_values import FileObject
from viper.references import FileIdentity


def distance(x, y):
    return np.sum((x - y) ** 2)


rows = np.array([[2, 5], [5, 2]], dtype="<f4")
raw = rows.tobytes()
source = FileObject(FileIdentity.from_bytes(raw), lambda: BytesIO(raw))
x = portable.Group(source, ("p", "q"), (0,), rows[0])
y = portable.Group(source, ("p", "q"), (1,), rows[1])
plan = portable.compile(distance, x=x, y=y)
assert plan.route == "portable"
result = portable.evaluate(plan)
assert result.value == 18 and result.status == "certified"
```

The [invocation code](../../src/viper/_metric_call.py) binds parameters in
declaration order and rechecks the callable, arguments, file bytes, selected
rows and checker before use. The [source reader](../../src/viper/_portable_numpy.py)
checks a closed, straight-line function before symbolic capture. It preserves
operation arguments, explicit options, repeated uses and return order.

## Framework checks

| Framework | Evidence checked before execution |
|---|---|
| NumPy | Ufunc, array-function and method dispatch on symbolic arrays |
| PyTorch | Ordered FX placeholders, operations, tensor methods, options, operand edges and returned nodes |
| JAX | Closed JAX primitives, abstract types and shapes, reduction lengths, contraction and batch axes, constants and output leaves |

The [tensor adapters](../../src/viper/_portable_tensors.py) use
`torch.fx.symbolic_trace` under a dispatch guard and `jax.make_jaxpr` with
abstract input descriptors. The FX guard rejects eager tensor arithmetic
during tracing. The JAX reader matches a mean to a sum followed by division
by the original axis length. It checks the flattened return leaves against
the source labels and restores source order.

Use `x.mean(dim=0)` and `torch.dot(x, y)` in PyTorch, or
`x.mean(axis=0)` and `jnp.dot(x, y)` in JAX. For population variance
use `torch.var(x, correction=0)` or `jnp.var(x, ddof=0)`. PyTorch's default
sample variance stays native. The exact path accepts finite binary32 operands.
Ordinary backward, differentiation and JIT remain available through direct calls.
Managed evaluation returns CPU measurements. It supplies no training gradient.

## How VIPER checks the translation

On evaluation, VIPER captures the callable again and checks the original
plan. The [entry theorem](../../lean/Portable/Certification/Admission.lean)
states which binding, identity, purity and specialization checks allow a
probe. An unsupported call can select native execution before capture.
A conflicting trace stops evaluation.

Before either CPU worker starts, VIPER invokes the pinned Lean checker
once with all ordered roots. It performs three checks.

1. [Frontend correspondence](../../lean/Portable/Certification/Frontends.lean)
   matches observed NumPy dispatch and PyTorch FX nodes to the resolved
   calls. For JAX, one call can expand to several primitives. The checker
   follows the resulting operand slots and checks the returned leaves.
   For distinct frameworks with the same normalized instructions,
   `frontend_agreement` proves that the ordered expressions agree while
   their traces remain distinct.
2. [Reconstruction](../../lean/Portable/Certification/Translation.lean)
   checks the actual V2 request against those calls, options and selected
   rows. The theorem `all_occurrences` requires every parameter and
   intermediate to reach an output. Dropping an operand or changing an
   axis can fail even on data where the result would be unchanged.
3. The [source interpreter](../../lean/Portable/Certification/Source.lean)
   evaluates the normalized instructions directly on the selected binary32
   words. The production decoder evaluates the requested V2 trees on the
   same inputs. For this binding, `source_equivalence` requires agreement
   on domain failure or the ordered rational results. The theorem
   `release_iff` permits a reply only for a successful, encodable result.

## Scope of certification

The [CPU evaluator](../../src/viper/_metric_numpy.py) runs the checked tree
twice in separate processes with independent execution IDs. One shares equal
subexpressions. The other retains each occurrence. The parent checks both
answers against each other and the Lean reply, including field order,
fractions, signs and binary64 encodings.

The guarantee `exact-expression-v2` applies to the restricted expression
on each checked binding. The proof assumes faithful observations. Python
resolves the callable, inspects purity, records the actual framework events
and configuration, authenticates the selected bytes and checker, and
transports the worker replies. The [capture tests](../../tests/test_portable_capture.py)
and [trace mutations](../../tests/test_portable_correspondence.py) exercise
this boundary. The proofs cover the supplied observations and the checked
translation. They leave Python and the installed libraries in the trusted base.

A [declared stage](../../src/viper/_workers/stages.py) starts a fixed evaluator
before the file observer activates. It accepts typed requests over a pipe.
Stage code remains subject to the usual file and child-process restrictions.
Only scalar results can enter a measurement sink. The standalone call also
accepts an ordered dictionary. Each saved observation identifies the plan,
sources, worker executions, checker, framework and version, exact values and bits.
The receipt checksum detects inconsistent records. Trust in a stored
measurement comes from the enclosing run and its file identity. A full replay
of the original Python translation from a saved metric ID remains open.

## What is exact

The expression describes arithmetic over the values stored in finite binary32
arrays. Each integer literal denotes its integer value. A Python float literal
denotes its stored binary fraction, so `0.1` differs from the rational 1/10.
The exact evaluator keeps intermediates rational. A native framework calculation
can round after each operation. The [restart test](../../tests/test_portable_numpy_frontend.py)
shows a native tie where the exact difference is 1/2.
The [translation tests](../../tests/test_portable_source_validation.py)
evaluate `(x + 1) - x` at 16,777,216. Eager binary32 gives zero in all three
libraries. VIPER retains the exact unit until final encoding.

## Other operations

A valid unsupported operation such as a square root selects native execution
for the whole function. VIPER records the reason. After admission the
[fallback theorem](../../lean/Portable/Certification/Fallback.lean) permits
only authorized checked execution or a stop. A capability miss before
launch may select an authorized exact CPU plan. A valid but inconclusive
rounding or sign bound requires an authorized exact retry or a stop.

A changed plan, stale binding, undefined quotient, malformed evidence,
failed launch, missing checker or verification failure stops evaluation.
The [routing tests](../../tests/test_portable_routing.py) count entries into
the original function. A failed portable call gets zero native retries.
The device transitions have a Lean model. The managed implementation here
executes on CPU.

## Reproduce

Use an activated checkout with Lean 4.37.0. The [CPU verification record](../../evidence/portable-compiler/W1-PB-15/20261217-b89460ee/verification.md)
includes the column tests, kernel replay and executable hashes. Save the
example above as `distance.py` and run these commands from the repository root.

```bash
(cd lean && lake build Portable.Certification.Admission Portable.Certification.Fallback verifyPortableOutput && lake -q lean VerifyAxioms.lean)
python distance.py
```

The broader frontend regression suite runs with
`python -m pytest -q tests/test_portable_{metric_api,numpy_frontend,torch_frontend,jax_frontend,frontend_parity,routing,source_validation,correspondence,capture}.py`.
