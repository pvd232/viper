# W1-PB-05 · Exact rational expressions

[Review commit e151ff5](https://github.com/pvd232/viper/commit/e151ff5045dfd4569d0ffb354eae310d078e73bd) has Git tree `4825367cc0aa9423bcf2bef355697feb40f4addd`. Its 56 paths match the before and after manifests in the [original receipt](../../../receipts/portable-compiler/W1-PB-05/20261217T042713Z.json). The [review plan](../../../plans/portable-compiler/W1-PB-05/plan.toml) starts at PB-04. The [summary](summary.json) ties the retry to the same revision.

## Results by test

| Check | Observed outcome |
|---|---|
| [Linux required](cpu/contract/tests.xml) and [Mac required](mac-required.xml) | All 12 registered cases passed on each system. |
| [Linux regression](cpu/regression/tests.xml) | 254 passed, including the registered cases. |
| [Original Mac attempt](../../../receipts/portable-compiler/W1-PB-05/20261217T042713Z.json) | 143 passed in the broader group. The process running CheckCoordinates.lean reached its 30-second limit. |
| [Isolated retry](coordinate.xml) | The single test passed in 4.39 seconds with the original timeout and assertions. The [command](coordinate.log) names the source tree. |
| [Mac quality checks](quality-mac.log) | Documentation, lint and formatting passed for the 13 Python files. |

The review branch uses individual results as requested by the owner. The original controller receipt stays failed. The [second full run](stopped-plan.toml) was [stopped](stopped.txt) before publication. The separate review branch carries no automatic acceptance. Main remains unchanged.

## Proof scope

RAT-01 uses `versioned_scalar_semantics` for v1 interpretation, saved results and canonical v2 scalar arithmetic. RAT-02 uses `collection_expansions` to replace named operations in the shared decoder and preserve the ordered projection. Python authenticates the plan and supplies the projection. The theorem assumes that boundary and does not independently prove the Python implementation.

The [Linux build](cpu/lean.log) replayed 72 modules. The [Mac](mac-lean.sha256) and [Linux](cpu/lean.sha256) proof object digests agree. The supplemental [scalar signature check](cpu/scalar-type.inc) detected the [weakened domain](cpu/weakened.log). The [CPU archive](cpu.tgz) retains logs, reports, checksums and the snapshot patch. Four VM coordination files stay outside the implementation branch.

The controller uses the existing [PB-01 through PB-04 history](../../../receipts/portable-compiler/history/owner-accepted-w1.json). The original PB-01 receipt remains in the earlier evidence commit. The compatible controller at `1847f25` verified the original state at `094929f` with digest `44a1124b383803fa46992ea4f625b1917a1a7035584d56a0d1d9fbb76435c20a`.

## Startup diagnostic

The [published branch](publication.log) points to the reviewed tree. The [timing probe](timing/probe.py) ran a small, separate two-coordinate input through a [copy with timing markers](timing/TimedCoordinates.lean) and then through the original executable command. It used the same Python environment and Lean toolchain on the Mac for both launch paths. It added shell markers after the Python bridge and Lake startup. The original timeout has no phase markers.

| Launch path | Python bridge marker | Lake marker | Entry into Lean main | Unmodified command afterward |
|---|---:|---:|---:|---:|
| [Mac shell 1](timing/local-timing.txt) | 0.041 s | 0.410 s | 1.939 s | 0.266 s |
| [Mac shell 2](timing/second-local.txt) | 0.034 s | 0.411 s | 1.536 s | 0.340 s |
| [Mac controller launch path](timing/controller-timing.txt) | 0.373 s | 1.414 s | 31.280 s | 6.042 s |

Markers are cumulative elapsed times observed by the Python parent. The instrumented controller-path run crossed 30 seconds before the first Lean marker. Lean measured 0.182 ms for input and 6.135 ms for parsing, calculation and output. The later unmodified command ran faster. These timings isolate a startup delay on this input. They do not identify a single operating-system cause or reconstruct the first attempt. The probes left the test timeout unchanged.
