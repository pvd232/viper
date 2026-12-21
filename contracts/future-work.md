# VIPER future work

This register indexes proposals and open reviews. Recording a proposal leaves
implementation and certification open. New proposals use relaxed Markdown
(`execution_mode = "relaxed"`). Existing contracts retain their own approval rules.

Give each proposal a stable ID, status, owner, expected behavior and a check
that would catch a violation. On adoption, link the specific contract and
[checklist](../checklists/). On closure, link the revision and evidence.

## FW-001 · Keep Lean behavior independent of Python names

**Proposed** · 2026-12-21 · Lean ontology and Python verification maintainers

[Publication waiting](https://github.com/pvd232/viper/pull/65) exposed the
coupling. The [Lean example](../lean/Ontology/Behavior.lean) distinguishes
time 9 from time 10 at a deadline of 10. It also names the private Python
class, method and file. Those names can change while the rule stays the same.

**Guarantee.** A private Python rename or move preserves the Lean statement,
proof and examples for the same behavior. Keep a separately checked mapping
from each stable behavior ID to its Python implementation. Preserve the
[structural inventory](../lean/Ontology/Library.lean) and its coverage checks.

**First acceptance case.** Start with the [publication deadline](../src/viper/_offload.py).

1. Prove in Lean that a finite deadline permits another pause exactly when
   the observed time is earlier than the deadline. Replay and audit the proof.
2. In the [Python tests](../tests/test_offload_workflow.py), exercise times
   9, 10 and 11 against deadline 10. At or after expiry, require a timeout
   before any worker wake or sleep. Changing the comparison to allow equality
   must fail the test.
3. Rename or move the helper in a fixture. The [generator](../tools/generate_library.py)
   must reject a stale or missing mapping and pass after updating the mapping
   and inventory alone. Verify that the Lean behavior and proof are unchanged.

Retain the proof replay, mapping checks and Python results at the same
revision. These examples test correspondence at the boundary. They do not
prove the Python polling loop. Review the pilot before extending it.

## Metrics and provenance

### FW-002 · Certify training gradients

**Deferred · Metrics maintainers.** [PyTorch owns differentiation today](../docs/engineering/metric-api-preview.md#deferred-work).
For each supported primitive, specify the forward value, backward rule,
rounding and domain. Before advertising certified gradients, prove the
rule in Lean, check the framework result against it, reject a substituted
gradient and exercise an undefined derivative.

### FW-003 · Generate execution records

**Proposed · Ontology maintainers.** Extend [record generation](../docs/explanation/lean-provenance.md#which-work-belongs-to-the-host)
to the records that assign execution IDs. Preserve the [worker ownership checks](../src/viper/_portable_execution.py).
Repeat a measurement in the same processes. Require fresh, distinct IDs for
both workers and reject a reused ID or exchanged roles.

### FW-004 · Check references to earlier runs in Lean

**Proposed · Provenance maintainers.** Extend the [same-attempt check](../lean/StageProvenance.lean)
to authenticated earlier runs. State which facts the [host supplies](../docs/explanation/lean-provenance.md#which-work-belongs-to-the-host).
Accept a reference to the selected producer and output. Reject a different
run or output even when its bytes match. Compare Lean and Python verdicts.

### FW-005 · Preserve call numbers when combining scores

**Proposed · Benchmark maintainers.** Retain each score's [original call number](../docs/explanation/lean-provenance.md#which-work-belongs-to-the-host)
and execution identity through aggregation and reload. Combine equal-valued
scores from distinct calls in reverse order. Verify both source positions
and reject a substituted occurrence.

### FW-006 · Replay the original metric translation

**Proposed · Compiler maintainers.** Starting from a saved metric ID, recover
the original callable, bindings and framework observations and check the
[translation to the exact expression](../docs/engineering/numpy-capture.md#scope-of-certification).
Extend [numerical replay](../src/viper/_portable_results.py) to detect a
changed source operation even when the saved value still agrees. Report
missing source evidence explicitly.

## Execution and storage

### FW-007 · Recover a history containing only failed attempts

**Deferred · Execution maintainers.** The [recovery contract](attempt-recovery-and-export.md#terminal-recovery-extension)
covers persisted success. Define when a failed history is final and how
retry eligibility survives recovery. Verify idempotent recovery without
stage execution. Reject incomplete evidence and active owners. Preserve
the [successful recovery path](../src/viper/execution/_recovery.py).

### FW-008 · Isolate benchmark computation

**Proposed · Execution maintainers.** Enforce the [benchmark boundary](../docs/explanation/guarantees.md#benchmark-execution)
at the operating system level. Run a benchmark from staged inputs, then
verify that undeclared filesystem access and outbound network access fail
during computation.

### FW-009 · Restrict acquisition to approved destinations

**Proposed · Transport maintainers.** Reuse FW-008's isolation mechanism for
[network-enabled acquisition](../docs/explanation/guarantees.md#future-network-constrained-acquisition).
Exercise an allowed download and a blocked destination for each transport,
including aria2. Check HTTP redirects, counts and status separately. Reject
a policy the selected transport cannot enforce.

## Existing contracts and reviews

The linked contracts own the requirements and evidence. Verify current
coverage before scheduling implementation from older checklist entries.

| ID and status | Owner and scope | What closes the item |
| --- | --- | --- |
| FW-010 · Draft | Storage · [Producer discovery and pointer reuse](../checklists/execution-storage-protocol.md#implemented-reuse-paths) | Check [SRPF-REQ-01 through 05](../checklists/execution-storage-protocol.md). Discover a matching producer with an empty catalog, reject a changed reuse key and distinguish reference consumers from stages requiring verified files. |
| FW-011 · Proofs open | Scientific verification · [Field provenance](../checklists/field-provenance.md#remaining-evidence) | Address chronological ordering, general host correspondence and the silhouette interval proof. Replay positive and substituted cases against the [same revision](../checklists/field-provenance.md). |
| FW-012 · Review open | Compiler · [Translation, routing and proof coverage](../checklists/portable-compiler.md#implemented-and-tested) | Reconcile the CPU evidence with the current schema. Check admitted translations and rejected routes against the [compiler contract](portable-compiler.md) before acceptance. |
| FW-013 · Review open | GPU execution · [Device arithmetic and parity](../checklists/portable-gpu.md#evidence) | Verify managed metric dispatch and saved-run replay. For GPU-04 through GPU-06, retain device traces, rounding proofs, exact retries and bitwise parity. Distinguish live device measurements from CPU fallback. |
| FW-014 · Deferred | Performance · [Further compiler optimization](../docs/explanation/portable-compiler-decisions.md) | Resume when a workload warrants it. Preserve exact results and compare cold, warm and end-to-end costs against matched baselines under the existing OPT and PERF requirements. |
| FW-015 · Review open | Execution and storage · [Protocol consolidation](../plans/protocol-consolidation/QUEUE.md) | Review the completed implementation blocks and run the final PB-10 parity and reduction checks. Record acceptance in the [existing checklist](../checklists/protocol-consolidation.md). |
| FW-016 · External review | Run graph · [RICO integration](../checklists/run-graph-republication.md) | Record the disposition of [RICO #26](https://github.com/pvd232/rico-rebuild/pull/26) and [#27](https://github.com/pvd232/rico-rebuild/pull/27) in order. The [VIPER follow-ups](run-graph-republication.md#approved-follow-ups) are complete. |

## Related reviews

Check these proposals for overlap before starting another implementation.

- [Local test scheduling by available resources](https://github.com/pvd232/viper/pull/39)
- [Numerical runtime settings and evidence](https://github.com/pvd232/viper/pull/49)
- [Lean translation of restricted scalar expressions](https://github.com/pvd232/viper/pull/64) relates to FW-006 and FW-012.
- [Asynchronous publication and workspace save](https://github.com/pvd232/viper/pull/65) supplies the first case for FW-001.
