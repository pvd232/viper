# NumPy metrics on the exact CPU path

VIPER recognizes the supported subset of ordinary NumPy functions in
[portable.compile and portable.evaluate](../../src/viper/portable.py)
and [managed metric recording](../../src/viper/metrics.py). A normal Python
call continues to use NumPy. A managed call requires each operand to come from
a checked `portable.Group`. Live arrays without file references remain native.

## Example

The file below contains two rows of little-endian binary32 values. Each group
binds an ordered feature axis, the original row numbers and the NumPy value.
Use a vector for one row or a matrix for a set of rows. The file must match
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
rows and checker before use. The [translator](../../src/viper/_portable_numpy.py)
compares the source with symbolic NumPy dispatch, including explicit options,
argument identities and field order.

## Scope of certification

The [CPU evaluator](../../src/viper/_metric_numpy.py) runs the checked tree
twice in separate processes with independent execution IDs. One shares equal
subexpressions. The other retains each occurrence. The parent compares both
sets of rational values. Lean independently checks each original field, its
exact fraction, sign and binary64 encoding. The guarantee
`exact-expression-v2` covers this arithmetic on the selected source bits.
Source translation is checked at runtime. The general FE-03 Lean theorem
remains open.

A [declared stage](../../src/viper/_workers/stages.py) starts a fixed evaluator
before the file observer activates. It accepts typed requests over a pipe.
Stage code remains subject to the usual file and child-process restrictions.
Only scalar results can enter a measurement sink. The standalone call also
accepts an ordered dictionary. Each saved observation identifies the plan,
sources, worker executions, checker, NumPy version, exact values and bits.
The receipt checksum detects inconsistent records. Trust in a stored
measurement comes from the enclosing run and its file identity. A full replay
of the original Python translation from a saved metric ID remains open.

## What is exact

The expression describes arithmetic over the values stored in finite binary32
arrays. Each integer literal denotes its integer value. A Python float literal
denotes its stored binary fraction, so `0.1` differs from the rational 1/10.
The exact evaluator keeps intermediates rational. A native NumPy calculation
can round after each operation. The [restart test](../../tests/test_portable_numpy_frontend.py)
shows a native tie where the exact difference is 1/2.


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
python -m pytest -q tests/test_portable_metric_api.py tests/test_portable_numpy_frontend.py tests/test_portable_routing.py
```
