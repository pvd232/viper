# Scheduling shared calculations

A logical batch determines which results can appear together. A physical
tile gives the worker a portion of that batch to compute. An error in one
tile can invalidate earlier results.

## Keep the request, graph and schedule separate

The [request](../../src/viper/_portable_sharing.py) supplies the original
calls in caller order and assigns a batch ID to each. The compiler
authenticates the complete workload for one worker before discovering
shared calculations. See [how two requests share a mean](portable-sharing.md).

The [CPU scheduler](../../src/viper/_portable_scheduling.py) uses the
resulting graph. Each logical batch requires matching typed formulas,
field order and checker identity. The worker retains each call's original
role assignments and source reads. Equal shapes and even equal values
can come from different sources.

1. Call `schedule(request, width=32, pad=True)` to split a 65-call batch into
   three tiles with 32, 32 and 1 live calls. The final 31 slots hold padding.
   An optional `order` lists caller positions in gather order. Grouping
   preserves the order within each batch and visits batches by first appearance.
2. Pass the original request and schedule to `execute`. The worker checks
   the graph against the request, verifies every live slot exactly once
   and checks each ordinal. Padding belongs at the end of a tile.
3. For each live slot, the worker follows the original roots. A cache local
   to this execution holds computed values. Each evaluation records its
   physical location and logical node. The optional `flush_after` control
   releases resident values after the specified zero-based tiles.
4. Read the returned `fields` in caller order. The `failed` tuple names
   every rejected batch in order of first appearance in the request.
   `check_replies` replays the CPU calculation and requires an identical
   result and trace. A transient failure can lead to a replay mismatch.

## A late failure

Suppose batches A and B share a mean. C uses different inputs. A finishes
first, and the worker releases the mean to free memory. Recomputing that
mean for B raises an arithmetic error. Both A and B lose every field,
including any independent fields in those same batches. C retains its
full result.

The worker indexes every consumer before arithmetic and keeps results
private until the final pass. An invalid graph, unknown call or malformed
schedule rejects the request before arithmetic. During execution, failure
of a shared node reaches all its consumers. Failure to represent a final
scalar in binary64 affects the requesting batch. Unexpected runtime
exceptions abort the invocation.

## Verification boundary

The [tests](../../tests/test_portable_scheduling.py) check discovery,
reordered tiles, failures and altered replies. The
[Lean model](../../lean/Portable/Certification/Scheduling.lean) proves
the scoped class relation for permutations of uses and verifies coverage,
scatter order and atomic failure for supplied uses, exact reports and
failure observations. The [audit](../../lean/VerifyAxioms.lean) checks the
declaration types and allowed axioms.

The model takes runtime observations as inputs. Mapping actual worker and
device traces into those inputs, proving correspondence and checking a fresh
reload are separate obligations. This module exposes a private CPU reference
path. It leaves the public execution API and GPU dispatch unchanged.
