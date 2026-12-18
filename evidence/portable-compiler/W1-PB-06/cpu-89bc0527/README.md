# CPU plan selection and rational replay

The [W1-PB-06 gate](../../../../receipts/portable-compiler/W1-PB-06/20261218T001735Z.json) passed all 11 steps on macOS arm64 at
[`89bc0527`](https://github.com/pvd232/viper/commit/89bc05279897c3a7068584d842bfea7091f849cf).
The controller reconstructed the [patch](../../../../plans/portable-compiler/W1-PB-06/patches/change.patch)
from `9fb22644a7d1d7b955a06b90e28bfe0dfa924523`. All 20 target paths matched the installed
commit by file content and mode. The previous five owner decisions were
preserved. The [checklist](../../../../checklists/portable-compiler.md) records the
current review status.

| Check | Observed result |
| --- | --- |
| Lean 4.37.0 build, direct kernel replay and axiom audit | [120 modules](replayed.txt), both generators passed |
| VR-PLAN and VR-V2 | 11 required test functions, 16 cases |
| Two isolated test shards | [200 passed](tests.txt), zero skips and zero repeated test nodes |
| Pyrefly, docstrings, lint and formatting | Passed |

The required cases are part of the total. The controller records both a
parameterized function name and its case names. Counts here use only
individual pytest verdicts, reconciled with the controller's XML observations.

## GPU-03 and VR-PLAN

[Planning.selected_plan_correct](../../../../lean/Portable/Certification/Planning.lean)
proves strict result preservation for derivations and the first minimum in
the declared candidate set. [PlanReplay.original_iff](../../../../lean/Portable/Certification/PlanReplay.lean)
checks that inventory, costs and winner against the original typed request
and ordered row identities. The resident CPU search allows 32 trials.
It makes no global optimality claim beyond those trials.

The [parent](../../../../src/viper/_portable_trace.py) checks both workers against
the selected graph, signs, ordered roots and visits.
[Worker instrumentation](../../../../tests/test_portable_graph_trace.py) compares
actual one-, five- and seven-field dispatch. [Fault injection](../../../../tests/test_portable_independent_verification.py)
removes a cheaper candidate from both replies and the Python reconstruction.
Lean must reject the omission even if the retained answer is numerically correct.

## RAT-03 and VR-V2

[Rational.version_two_replay](../../../../lean/Portable/Certification/RationalReplay.lean)
relates two replies to the expanded rational semantics and final observation.
[WorkerReplay.acceptance_iff](../../../../lean/Portable/Certification/WorkerReplay.lean)
checks both replies against freshly reconstructed occurrences, slots and visits.
The [v2 runtime](../../../../src/viper/_portable_rational_replay.py) binds the expression,
projection and sharing mode. The [replay tests](../../../../tests/test_portable_rational_replay.py)
cover undefined division, stale inputs, nested applications, empty bodies
and shared omissions. Seven divided by seven has three occurrences even
when sharing reduces the number of visits to two.

## Execution assumptions and review scope

The [axiom audit](../../../../lean/VerifyAxioms.lean) pins the proof obligations.
The Lean kernel, toolchain and compiled checker are trusted to execute those
definitions. Kernel replay checks the declarations and the gate records the
checker hash. The [execution boundary](../../../../docs/engineering/cpu-correspondence.md)
also depends on the host preserving the identity of input files and row keys,
launching separate processes, observing their execution faithfully and
retaining ordered evidence. The [sharing controls](../../../../tests/test_portable_sharing_replay.py)
and the worker and v2 tests exercise these assumptions with real processes
and altered inputs and reports. These are empirical checks of the tested CPU
revision. Physical instruction execution, the operating system and storage
integrity lie outside the Lean proof. This run makes no hardware GPU claim.

## Required verifier cases

| Verifier | Test | Passed cases |
| --- | --- | ---: |
| VR-PLAN | [test_force_all_legal_plans](../../../../tests/test_portable_planning.py) | 3 |
| VR-PLAN | [test_wrong_multiplier](../../../../tests/test_portable_planning.py) | 1 |
| VR-PLAN | [test_wrong_field_order](../../../../tests/test_portable_planning.py) | 1 |
| VR-PLAN | [test_premature_rounding](../../../../tests/test_portable_planning.py) | 1 |
| VR-PLAN | [test_template_only_dispatch](../../../../tests/test_portable_planning.py) | 1 |
| VR-PLAN | [test_hidden_domain_failure_in_dead_code](../../../../tests/test_portable_planning.py) | 1 |
| VR-PLAN | [test_forged_rewrite_derivation](../../../../tests/test_portable_planning.py) | 1 |
| VR-PLAN | [test_cost_changes_legality](../../../../tests/test_portable_planning.py) | 1 |
| VR-V2 | [test_nested_formula_shares](../../../../tests/test_portable_rational_replay.py) | 1 |
| VR-V2 | [test_hidden_failure](../../../../tests/test_portable_rational_replay.py) | 4 |
| VR-V2 | [test_stale_v2_binding](../../../../tests/test_portable_rational_replay.py) | 1 |

## Reproduction

The [plan](../../../../plans/portable-compiler/W1-PB-06/plan.toml) supplies the exact commands and checkout paths.
The run used `PAIRBLOCK_TEST_JOBS=2`, a warm Lake build and
`LEAN_NUM_THREADS=4 make check-lean`. The receipt retains both output
streams for every step in Base64. The executable digest identifies this Mac
build. Rebuilding on another host can change that digest.

| Item | SHA-256 |
| --- | --- |
| Contract package | `8e9369f62940e1ec72b4701f063e619c7d37a2254538657bace24742351bb3a4` |
| Plan | `cfccfc6315cfe5dbfcb6f688c37f0ec08f8827ef8c3ce2b9f0d7a71a72647f95` |
| Candidate | `146e36c96f4314a41dbf89fe32f93bd59c27af285b568447aef1351fc05d1aaa` |
| verifyPortableOutput | `4c6b3372557c08a8521ae316d44da04a92168e1e1ddfc07d3a06deaee0470ab0` |
| Gate receipt | `b40938cc05ee1acfc5ff5270425f180a32b9d2661257d7f0d48cb10afc790407` |

## Earlier attempts

- [Invalidated at e5226cae](../../../../receipts/portable-compiler/W1-PB-06/20261218T000646Z.json). The generated host inventory still listed a replaced function. The checkout also advanced during this attempt.
- [Failed at f3548462](../../../../receipts/portable-compiler/W1-PB-06/20261218T001303Z.json). The bundled Clang could not find the macOS headers. The retry uses Apple Clang only for the native build.
