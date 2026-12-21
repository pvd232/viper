# VIPER future work

This register tracks proposals. Recording one leaves implementation and
certification open. Use relaxed Markdown (`execution_mode = "relaxed"`).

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

## Earlier notes

- [Certified training gradients](../docs/engineering/metric-api-preview.md#deferred-work)
- [Execution IDs, cross-run references and call order](../docs/explanation/lean-provenance.md#which-work-belongs-to-the-host)
- [Completed run graph follow-ups](run-graph-republication.md#approved-follow-ups)
