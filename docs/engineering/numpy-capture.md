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
plan. Before either arithmetic worker starts, the
[Lean checker](../../lean/Portable/Certification/Translation.lean)
reconstructs the ordered expressions from the resolved source calls. It
reads the original argument slots and options, the shapes and the selected
rows. It checks the resulting trees against the actual request. A changed
axis, literal, operand or field order can fail even if the numerical answer
would stay the same. This check runs once per invocation, including in a
declared stage. It adds a checker process and leaves saved records unchanged.

The theorem `all_occurrences` proves that every parameter and intermediate
in an accepted program reaches an output through strictly later operations.
For example, an unused quotient could mask a division by zero. A source
with unused arithmetic stays native. A contradictory program presented for
verification fails before worker dispatch.

The theorem `checked_lowering` compares the reconstructed expressions under
the [expanded arithmetic](../../lean/Portable/Certification/Expansions.lean)
with the accepted V2 fields under the production operations. The two
interpretations agree in order for the same binding documents, including
domain failures, exact values, signs and binary64 encodings.

## Scope of certification

The [CPU evaluator](../../src/viper/_metric_numpy.py) runs the checked tree
twice in separate processes with independent execution IDs. One shares equal
subexpressions. The other retains each occurrence. The parent compares both
sets of rational values. Lean independently checks each original field, its
exact fraction, sign and binary64 encoding. The guarantee
`exact-expression-v2` covers this arithmetic on the selected source bits.
Python still owns callable resolution, the match between framework traces
and source occurrences, and the connection between bindings and file bytes.
The Lean proofs start with that resolved program. Proving the reconstruction
rules against independent source semantics and completing the frontend
correspondence proofs remain open under FE-01 through FE-06.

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

A valid unsupported operation, such as a square root, selects native execution
for the entire function. VIPER records the reason. A bad binding, undefined
quotient, changed plan, missing checker or failed verification stops evaluation.
These failures never retry the native function. The
[contract](../../contracts/portable-compiler.toml) tracks general frontend
correspondence and downstream status propagation separately.

## Reproduce

Run the [entry tests](../../tests/test_portable_metric_api.py) and dispatch
tests in the activated checkout with Lean 4.37.0.

```sh
(cd lean && lake build verifyPortableOutput && lake env leanchecker -v Portable.Certification.Translation VerifyPortableOutput)
python -m pytest -q tests/test_portable_{metric_api,numpy_frontend,torch_frontend,jax_frontend,frontend_parity,routing,source_validation}.py
```
