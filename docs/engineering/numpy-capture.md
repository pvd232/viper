# NumPy capture preview

This private [translator](../../src/viper/_portable_numpy.py) exercises FE-03 in
the [portable compiler contract](../../contracts/portable-compiler.toml). It runs
only when called explicitly. The standard metric API and persisted schema stay
unchanged.

## What is exact

The expression describes arithmetic over the values stored in finite binary32
arrays. Each integer literal denotes its integer value. A Python float literal
denotes its stored binary fraction, so `0.1` differs from the rational 1/10.
The exact evaluator keeps intermediates rational. A native NumPy calculation
can round after each operation. The [restart test](../../tests/test_portable_numpy_frontend.py)
shows a native tie where the exact difference is 1/2.

Define the metric in a source file so the translator can inspect it.

```python
import numpy as np
from viper import _portable_numpy as frontend


def distance(x, y):
    return np.sum((x - y) ** 2)


trace = frontend.capture(
    distance,
    {"x": np.array([2, 5], dtype="<f4"), "y": np.array([5, 2], dtype="<f4")},
    axis=("p", "q"),
)
```

`trace.fields` holds a named squared-distance expression. Evaluation in the
[column compiler](../../src/viper/_portable_columns.py) gives 18. The trace also
retains the source digest, NumPy version, input shapes, axis, ordered calls,
explicit options and output references in memory.

## How the check works

1. Inspect a straight-line function with positional inputs. Bind names in
   declaration order. Record operand references and explicit options. Check
   that the admitted body compiles to the callable's instructions and constants.
2. Check ranks, the common axis, row positions, dtype and finite values. Lower
   the admitted operations to the existing [tree](../../src/viper/_portable_tree.py).
3. Run the admitted body on symbolic arrays. Compare NumPy ufunc, array-function,
   method and index dispatch against the source, including operand order and
   keyword types. Check the ordered output labels and their references.
4. For row means, dots, squared distances and supported linear combinations,
   `frontend.plan` reads the identified producer file, resolves keys and returns
   the capture and a [portable plan](../../src/viper/_portable_plan.py).
   Pass that plan to [execute and audit](../../src/viper/_portable_execution.py).
   Scalar quotients, population variance and other general tree expressions
   remain available through the column evaluator.

## Limits and failures

- This cooperative check assumes trusted Python and NumPy installations. It
  observes dispatch on symbolic arrays. It does not trace machine instructions,
  library internals or arbitrary Python code.
- Masks, output buffers, casts, broadcasting, subclasses, data-dependent
  branches and unsupported operations such as square root decline the whole
  call with `Unsupported`. The caller may choose the native route for that
  capability miss. Automatic routing remains separate work.
- A different callable, contradictory dispatch or invalid evidence fails
  verification. A zero divisor remains a domain failure, even under a zero
  multiplier. Propagate these errors to the caller.
- The checker verifies the resulting plan and values. Persisting and replaying
  the translation evidence and proving the general correspondence in Lean
  remain open. This preview confers no FE-03 acceptance.

## Reproduce

From the activated repository environment with Lean 4.37.0 installed, run

```sh
python -m pytest -q tests/test_portable_numpy_frontend.py
```

The tests compare all seven original roots to a separately built plan, compare
exact values to a rational reference and audit the two worker records. They also
check the four-dot full result, the one-dot difference, an unrelated distance,
altered dispatch, a substituted checker and a false tie.
