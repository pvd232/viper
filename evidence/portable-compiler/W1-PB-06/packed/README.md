# W1-PB-06 · Exact packed output from compiled fields

The compact compiler can bind a rational linear map over ordered dot products directly to the prepared native bank. It verifies its scope before and after evaluation. It remaps symmetric or repeated logical outputs to their physical slots. Arbitrary precision and composite cases retain the shared-fraction path. The two-word projection uses unsigned modular arithmetic under the existing output envelope. The order comparison uses the signed leading word when it settles every comparison, then falls back to all limbs on any tie.

The Mac experiment used four paired seeds with eight independent processes. Each reissued and opened the same source bank and ran a shuffled warm-up and ten shuffled rounds. Each method recalculated every product. Median milliseconds for 1,978 comparisons, 13,846 fields and 64 summaries appear below. Storage includes synchronization, replacement, reload and checking the summaries. Each process also checked every field against the retained record. The separate integer oracle ran outside timing. The independent benchmark processes are distinct from the production measurement and verification workers.

| Method | Products and projection | Through storage and checking |
| --- | ---: | ---: |
| Previous tuple conversion | 5.137 | 7.188 |
| Compiled direct projection | 1.003 | 2.476 |
| Packed direct using eight lanes | 1.100 | 2.550 |
| Scalar NumPy binary64 | 3.602 | 5.054 |
| NumPy binary64 Gram | 0.432 | 1.739 |

First use of the compiled path took 898 ms including declaration, authentication, preparation and a complete sweep. All eight fresh processes agreed on the source commitment, exact table and summary hashes. The scalar and Gram controls agreed on signs, ties and rank. Execution times apply to this host and this workload. The strongest approximate Gram control retains a 1.42× advantage. A separate sweep of 20 tilings and task counts found that four simultaneous edges with 32 tasks took 981 µs against the production median of 1,003 µs for the entire bound calculation. The measurements come from separate runs. This small difference falls inside observed noise, so the production path retains the simpler existing native loop. No global optimum is claimed.

Reproduction uses the original project inputs and three reference artifacts in references.sha256. The external scientific inputs stay outside this repository. In the extracted packed archive use the project package first on PYTHONPATH, import the package copy of _packed_diagnostics in pipeline.py, build the native compiler backends and checker, and supply the original DATA, MAIN and ROOT variables. Run the retained matched.py and paired.py via python paired.py. The profile probe emits local operands for tile.py, which uses tile.c compiled as sandbox/tile.so on macOS. Run python audit.py in the archive for the independent source-to-table check. The tests ran via python -m pytest -p no:cacheprovider -q tests/test_packed_diagnostics.py tests/test_portable_{compact,resident,radix}.py. A second build used Clang undefined behavior checks for the packed-word suite.

This is a CPU implementation checkpoint on the existing feature branch. GPU dispatch, final block verification, independent acceptance and release remain open. The kernel replay covers the mathematical abstractions including the signed leading-word rule. The binary ABI, file handling and Python dispatch rely on implementation tests.
