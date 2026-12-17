# VIPER portable compiler · PB-01 through PB-04

The [compiler checklist](../../../checklists/portable-compiler.md) resumes at W1-PB-05. The [original acceptance](../../../receipts/portable-compiler/W1-PB-01/lifecycle/accept-2ce37f8dbdb2.json) governs PB-01. The [owner decision](decision.json) accepts PB-02 through PB-04 as prior work and waives the remaining controller gates and independent reviews. The [controller import](../../../receipts/portable-compiler/history/owner-accepted-w1.json) includes PB-01 to preserve the dependency chain. Its original lifecycle record takes precedence. The later three blocks use the controller's historical completion field. Their ordinary lifecycle field remains at drafting.

| PairBlock | Requirements | Source commit | CPU tests | Results | Build and Lean replay |
|---|---|---|---:|---|---|
| W1-PB-01 | GPU-01, PROJ-01 | [15ccada](tests/15ccada/summary.json) | 15 | [JUnit](tests/15ccada/tests.xml) | [Log](tests/15ccada/results.log) |
| W1-PB-02 | CSE-01, CSE-02, CSE-03 | [d40ad36](tests/d40ad36/summary.json) | 30 | [JUnit](tests/d40ad36/tests.xml) | [Log](tests/d40ad36/results.log) |
| W1-PB-03 | CSE-04, GPU-02 | [46ad777](tests/46ad777/summary.json) | 14 | [JUnit](tests/46ad777/tests.xml) | [Log](tests/46ad777/results.log) |
| W1-PB-04 | CSE-05 | [a4252f8](tests/a4252f8/summary.json) | 53 | [JUnit](tests/a4252f8/tests.xml) | [Log](tests/a4252f8/results.log) |

All 112 cases passed on the CPU VM. Each run used its own Git archive and private copy of the Lake cache. [Commands](tests/verify.sh) cover the build, Lean 4.37.0 kernel replay, axiom audit and pytest selection. [Checksums](tests/SHA256SUMS) bind the retained evidence. The CPU checks leave device execution and release decisions open.

The controller verified the [declaration revision](../../../receipts/portable-compiler/revisions/e5bc4457.json). The older PB-02 review at `f45105f` differs in six files. Its gate applies only to that earlier candidate. The reconstructed plans for PB-02 through PB-04 reproduce the committed changes. Each target was compared against the original Git object. Their declared gate commands describe the verification procedure, and the table above lists the runs actually completed.
