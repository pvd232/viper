# Lean ontology acceptance, 17 December 2026

The [original crosswalk](../../docs/reference/ontology-legacy.csv) targets
`e3ac9674`. The [expanded crosswalk](../../docs/reference/ontology-map.csv)
covers `1b7d8c06`. [Formal types and SQL](../../docs/reference/ontology-schema.csv)
account for the two private Lean structures as well as the public declarations.

This evidence describes the baseline at `02ffe779`. See the [current reduction](../../docs/reference/ontology-reduction.csv) for the replacement schema.

## Static scope

[Class uses](class-uses.csv) records the nominal owner and destination of each
expanded declaration. Original annotations come from the source AST. The
purpose column uses the first line of the source docstring, with summaries
from the implementation for the two undocumented packed diagnostic classes.
Constructor sites identify direct calls in library modules. Symbol uses
include names, imports and references through module aliases. The final column
records direct spellings in tests and examples. The scan resolves relative
imports and direct re-exports. A dynamic dispatch or local name shadow can
change actual reachability. This table aids review and makes no coverage claim.

## Verification scope

The release candidate is `1b811a4c`. Its Python and C sources are identical to
the BAMI dependency pin `1d0c968f`. The [ontology guide](../../docs/explanation/lean-ontology.md)
identifies the trust boundaries and generation procedure.

| Check | Observed result |
| --- | --- |
| `python tools/verify_lean.py` with Lean 4.37.0 | 99 modules replayed, axiom checks and both generator checks passed |
| `python tools/generate_library.py --verify-history` | 574 and 612 classes mapped with all original annotated fields in order |
| [Migration check](https://github.com/pvd232/viper/blob/02ffe779/lean/Ontology/Migration.lean) on altered inputs | Accepted the receipt rename. Rejected a missing class, duplicate class, extra source field and reordered fields |
| `python tools/generate_library.py --verify-history --dist ../candidate` | Both distributions built, each package file verified. All 149 package files matched the separately installed BAMI wheel |
| `python -m twine check ../candidate/*` | Source archive and wheel passed |
| Installed candidate with `python -m pytest -q -o pythonpath= tests/test_public_api.py tests/test_portable_routing.py` | 9 passed. Capability discovery and help for init, status and compare-runs also passed |
| `ruff check src tests tools` and `ruff format --check setup.py src/viper tests` | Clean, 269 formatted files |
| `pyrefly check` | Zero errors, 15 suppressions |
| `python -m pytest -q -m 'unit or contract' tests` | 1,181 passed, 4 CUDA skips, 18 subtests passed |

## CPU regression coverage

[CPU tests](cpu-tests.csv) lists the final outcome and source run of every
test in `python -m pytest -q --collect-only -m 'not live_cuda'` on macOS
arm64, CPython 3.14.10. The set of collected names exactly matched the union
of recorded JUnit cases. Of 2,215 cases, 2,211 passed and 4 require CUDA.
Nine additional live-CUDA cases were excluded. Subtests are counted under
their parent.

These are aggregate results across runs. The initial broad run
`python -m pytest -q -m 'not live_cuda' --ignore=tests/test_documentation.py`
started during development and returned 33 failures and 22 errors. The
follow-up runs covered the following conditions.

- Fresh processes reloaded the updated declarations, worker order checks and
  compiled numerical kernels. A focused run covering 20 test modules passed
  344 cases. The evaluation example passed in a fresh process.
- The isolated environment acquired a hidden editable-install path file
  during the run. Python skipped that file in subprocesses. A local link
  from the environment to the same package source restored imports. The
  four routing, documentation, visualization and measurement modules passed
  all 78 cases. Of 30 process retries, 29 passed inside the sandbox.
- The native Mac test process ran the remaining recovery case, which
  requires its own macOS sandbox, and all 17 resume tests, including 8
  subtests. This allowed PyTorch to use shared memory with two workers.
- The final unit and contract run supersedes earlier outcomes for those
  tests. The registry checks include conflicting writes, early publication,
  equal observations at distinct positions, replay and independent evidence.

No public distribution or merge was performed.
