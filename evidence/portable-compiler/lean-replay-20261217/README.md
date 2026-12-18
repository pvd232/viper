# Direct Lean module replay

The full verification command took **58.57 seconds on average**, down from
130.84 seconds with Lean's prefix search. The ratio of mean wall times was
**2.23×** on this Mac. Both implementations completed the build, replayed
all 120 library modules, audited the axioms and checked both generated schemas.

| Pair | Original | Direct | Speedup |
| --- | ---: | ---: | ---: |
| Checkout, original first | [138.22 s](original-1.log) | [65.14 s](direct-1.log) | 2.12× |
| Temporary copy, direct first | [123.47 s](original-2.log) | [52.00 s](direct-2.log) | 2.37× |

## Method

[Wall times and environment](runs.json) cover each complete invocation of
`LEAN_NUM_THREADS=4 make check-lean` in a fresh process using a warm Lake build.
An outer Python process used `time.perf_counter_ns()` around the command with
both output streams directed to the same file. The runs were sequential.
Pair two reused a copy of the same build and changed only the runner and
its Python caller between measurements. Four runs on one host characterize
this warm build. Machine load and filesystem caching can affect the timings.

The initial branch failed the library check after replay. Its Lean host list
still referred to `_output` and omitted `inventory_packet`. Both timed versions
include the same [two inventory corrections](../../../lean/Ontology/Library.lean).
The failed attempt is excluded.

## Coverage

The four logs match line for line after sorting. Each contains the 120 distinct
names independently derived from tracked library sources, including the two CPU
replay modules. The eight standalone programs in the new tree have their own
build or execution steps. The original runner had seven standalone programs.
The [new runner](../../../lean/VerifyModules.lean) imports LeanChecker and calls
its existing kernel replay function. The [Python driver](../../../tools/verify_lean.py)
rejects any discrepancy between the requested and completed module counts by name.

The [compiled module hashes](modules.sha256) matched the checkout after pair one
and the second copy before and after both measurements. To reproduce the name
digest from this directory, run the command below for each log.

```sh
for log in *.log
do
  awk '/^replaying / {print $2}' "$log" | LC_ALL=C sort | shasum -a 256
done
```

The expected digest is `1264e31e500a439c13570f6c9a41591bffbe9682a711d634bdbee3403a70ec33`. To repeat the timing comparison,
use the two revisions in [runs.json](runs.json) and warm each build before timing.

## Regression checks

The seven [runner tests](../../../tests/test_lean_replay.py) and two documentation
checks passed. Ruff lint, format checks and Pyrefly passed for the changed Python
files. A separate one-thread run replayed five representative modules.

```sh
python -m pytest -q -p no:cacheprovider tests/test_lean_replay.py \
  tests/test_documentation.py::test_component_index_covers_tracked_sources \
  tests/test_documentation.py::test_public_markdown_links_resolve
ruff check tools/verify_lean.py tests/conftest.py tests/test_lean_replay.py
ruff format --check tools/verify_lean.py tests/conftest.py tests/test_lean_replay.py
pyrefly check --python-interpreter-path "$(command -v python)" tools/verify_lean.py tests/conftest.py tests/test_lean_replay.py
```

One additional repository-wide check failed on both the initial revision
`e5226cae` and the updated tree. The
[process startup test](../../../tests/test_process_startup.py)
finds direct subprocess imports in the
[screening implementation](../../../src/viper/_portable_screen.py) and
[column tests](../../../tests/test_portable_columns.py).
Both files are unchanged in this work.
