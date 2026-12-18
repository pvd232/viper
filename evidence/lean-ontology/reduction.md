# VIPER ontology reduction, 17 December 2026

The isolated branch starts at `02ffe779`. The [inventory](../../docs/reference/ontology-reduction.csv) maps 624 declarations to 561 distinct primary destinations. The native measurement also supplies the producer context `Recording`. These account for all 562 emitted declarations. The branch removes 73 qualified names and introduces 11. Pydantic declarations fall from 451 to 390. The earlier inventory of 574 declarations preceded the compiler and report work.

## Derivation and scope

[Minimal.lean](../../lean/Ontology/Minimal.lean) takes a set of observations as the specification. A sufficient representation determines every observation. A minimal representation identifies exactly the indistinguishable cases. Equal numerical values can still have different producers or positions. The [reduction](../../lean/Ontology/Reduction.lean) applies this reasoning to citations, derived fields, shared arguments, document roles and recorded results.

The [generator](../../lean/GenerateLibrary.lean) checks coverage in both directions. The kernel proves the implications of the checks. The build evaluates them on the fixed source inventory and actual Lean declarations. An additional test using a measurement and an address accepted their three required layouts and rejected an extra wrapper, a missing recording context and a retired measurement class.

[The linker](../../tools/generate_library.py) emits 143 modules and packages native sources. The build checks 1,929 direct annotations, 1,006 functions and 600 methods against the declaration inventory. The model check also matched all 1,802 effective fields across the 390 Pydantic declarations after inheritance. The semantic choices in the inventory and the behavior of host implementations remain review obligations. These proofs establish properties of the specified observations. They leave the globally smallest number of Python classes open.

## Verification on the local CPU

| Command | Result |
| --- | --- |
| `python tools/verify_lean.py` | 276 build jobs, kernel replay, axiom audit and both generation checks passed |
| `python tools/generate_library.py --dist dist` and `python -m twine check dist/*` | Wheel and source distribution passed. All 154 wheel members matched the build used for the experiment |
| `ruff check src tests tools` and `ruff format --check src tests tools` | Passed |
| `pyrefly check` | Zero errors |
| `python -m pytest -q tests -m 'unit or contract' -rs --tb=short` | 1,183 passed, 18 subtests passed, four CUDA cases skipped, 1,043 outside selection |
| `python -m pytest -q tests/test_documentation.py::test_api_operation_table_matches_python_and_cli_surfaces tests/test_documentation.py::test_public_markdown_links_resolve tests/test_documentation.py::test_current_documentation_imports_and_calls_match_the_live_api tests/test_documentation.py::test_complete_documented_programs_match_executed_sources --tb=short` | Nine passed after updating the API reference |

Separate integration selections exercised actual training, reuse, catalog registration, inspection, offload, interruption, MCP and recomputation. The CPU run leaves the complete integration matrix and hardware-specific acceptance open.

## Reproduction

[BAMI's evidence](https://github.com/pvd232/bami/tree/f194a6e30f8b89626141eb3cccd5c35571fe2a83/reports/minimal-ontology-2026-12-17) records both executions. The pinned source commit is `1f2c2437`. The archived wheel comes from `2ac36ca1`. The intervening commit checks the inverse inventory without changing package contents. All 13,846 binary64 values matched both the packed evidence and the independent Lean calculation. The two reports also matched all ordered selections, 64 groups and four views, with distinct execution and publication identities.
