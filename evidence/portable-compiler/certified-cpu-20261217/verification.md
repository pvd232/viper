# CPU integration verification · December 17, 2026

The [implementation](https://github.com/pvd232/viper/commit/c0fbdbb92e555ecb25d5b7aab3ef6261cb0bd9b3)
descends from the [merge](https://github.com/pvd232/viper/commit/c06ccc14a34e4a2ec1ffbb9573547aabf58154c4)
of the reduced schema at `759a41ec` and compiler branch at `a3319df7`.
The latter includes the optimized compiler at `5eb7db1a` and the frontend
proofs at `ea233e7c`. See the [verification boundary](../../../docs/engineering/cpu-correspondence.md).

The local machine ran macOS on arm64, Python 3.14.10 and Lean 4.37.0.
The tested executable had SHA-256
`ce37cd723f4023b2bebb2480069dde9da95386e1dcd3dddcbb4c0df709eebdf0`.
A new build on a different machine can have a different digest.

## Results

| Check | Observed outcome |
| --- | --- |
| [Lean build and kernel replay](lean-replay.log) | 339 build jobs completed. The kernel replayed 118 modules. The axiom audit and generation checks passed. |
| Schema linkage | 153 Python modules, 604 classes and 2,109 direct fields. The original 624 declarations remain pinned. |
| [Final integration run](integration.log) | 156 passed |
| [Independent verification](independent.log) | 20 passed, including corrupted output after the first 64 rows, signed underflow, overflow, changed discovery, stale identities and altered intervals |
| [Stable checker reruns](checker-retries.log) | 2 passed |
| Static checks | Pyrefly reported zero errors with 15 suppressions. Ruff lint and formatting passed. |
| [Collected test population](collection.log) | 1,112 distinct tests, including 976 portable tests. Every case passed across the shards and targeted reruns. |

The run totals overlap. The collection lists test identities only. The broader
runs included fixes and reruns during integration. The 1,112 cases did not run
as one clean invocation at the final revision.

The first native energy run lacked the compiled library. Building it fixed the
failure. Rebuilding the pinned checker during initial parallel testing invalidated
in-flight reads. Separate later runs encountered two file-change rejections
during hashing. Both passed with a stable executable. No identity check was
disabled. The signature test now checks that an unannotated ordinary parameter
named `context` cannot acquire context injection. Additional fixes restored
the v1 checker identity diagnostic and the exact-field rejection message.
The documentation suite now owns both executable array-guide examples.

## Reproduction

Run from the project root in the activated development environment. Complete
the builds before launching tests. Each command below uses the same project
interpreter and source checkout. The broader collection can run as one suite
or in disjoint file groups.

```bash
export PYTHONPATH="$PWD/src"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
python -m viper._portable_radix
python -m viper._portable_energy
python tools/verify_lean.py
python tools/generate_library.py
python tools/generate_lean_models.py
pyrefly check
ruff check src/viper tests tools
ruff format --check src/viper tests tools
python -m pytest -q -p no:cacheprovider --tb=short tests/test_portable_{plan,graph_trace,rational_replay,independent_verification,scientific,sharing_replay,ontology_routing}.py tests/test_metric_signature.py
python -m pytest -q --tb=short -p no:cacheprovider tests/test_portable_independent_verification.py
python -m pytest -q -p no:cacheprovider --tb=short 'tests/test_portable_planning.py::test_executed_products[7]' 'tests/test_portable_scheduling.py::test_split_65_calls[33]'
python -m pytest -q --collect-only -p no:cacheprovider tests/test_portable*.py tests/test_{runtime_boundary,metric_interface,metric_signature,metric_provenance,documentation}.py
```

## Scope

This CPU check leaves formal project acceptance to the project controller.
It includes no new GPU execution, cross-host replay, performance measurements
or BAMI dataset run. Kernel replay covers the Lean claims, including the
checked CPU release relation. Host capture, authorization, graph construction,
file identity and persistent storage retain explicit trust boundaries.
