# Reusing validated vector parameters within a field pass

The [validator](../../../src/viper/_portable_sharing.py) validates each distinct immutable input or mean once per ordered pass in a call. Reuse requires the same object, type, record keys and field identities. A new pass starts empty. The [resident evaluator](../../../src/viper/_portable_resident.py) follows the same rule. Compound operators retain strict validation. Every direct dot checks that its two axes agree, including a new pair of individually checked operands.

## CPU measurements on December 17, 2026

I compared the VIPER base 34d4ad464df912ba933866127fd9799d3135a7bb with this candidate on Apple silicon using BAMI 4f78889af5d0dacd35a8c4cef5dd5446565e8be8, CPython 3.14.10 and NumPy 2.5.5. These are medians of four fresh processes per revision on the same pinned panel after imports. The baseline measurements preceded the final candidate measurements. The [additional replay](final-graph.json) checks equivalence and stays outside the medians.

| Stage | Base (s) | Candidate (s) |
| --- | ---: | ---: |
| Validate 13,846 fields | 7.803 | 0.356 |
| Prepare graph including validation | 9.133 | 1.659 |
| Lower the requested gaps | 0.334 | 0.310 |
| Prepare and lower, median of per-run sums | 9.453 | 1.968 |

The instrumented run times recovery, bank issuance and verification, graph construction and lowering. Timers overlap within setup. The numerical computation and reference checks follow the timing window. The 4.80× ratio applies to setup plus lowering on this input. End-to-end startup, persistence, two-worker orchestration and performance on other workloads remain separate questions.

Each process checked all 1,978 signs, stable ordering and comparison keys against the pinned rational reference. Across all nine runs, the ordered field and use signature, integer operands, scale and invocation counts matched. The signature includes field ordinal, name, path, role, operator tag and node index. Each process issued and verified a bank once. The experiment establishes agreement on this panel. The separate output-selection and floating-point experiments remain outside this candidate.

## Verification

With the candidate checkout in V and the base checkout in MAIN, I ran the following commands in an activated project environment. The [test script](check_viper.sh) records the exact lint, format, type, native build and pytest selections. The [test log](verified.log) records 36 targeted and 294 related tests passing with both native libraries enabled. The optional energy library also has a pre-existing test dependency. [Simulating its absence](absent_check.sh) reproduced the same missing reduction costs at line 417 of [the Gram test](../../../tests/test_portable_gram.py) on both revisions, as shown in [the comparison](absent.log).

```sh
bash check_viper.sh
bash absent_check.sh
```

The private replay requires the original pinned inputs, checker, rational reference and the numerical harness distributed separately in VIPER-compiler-experiment.zip. The SHA-256 digest of the benchmark script is `9c9e86ec097c776fb89f564c5d1558d884b6743988d313a14375047a41adbbd6`. With the harness environment active, the commands for each fresh process were as follows. The shell variable i runs from 1 through 4. The last command ran once.

```sh
PYTHONPATH="$MAIN/src:$PYTHONPATH" python graph_trial.py "baseline-$i"
python graph_trial.py "candidate-$i"
python graph_trial.py final-graph
```
