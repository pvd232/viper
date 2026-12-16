# How two requests share a mean

Suppose one field asks for the dot product of a vector and a mean. Another
field uses the same mean as its left operand. The two fields can refer to one
mean node if both roles select exactly the same authenticated members in the
same order. Each field keeps its own role, address and operand path.

## Resolve every use

The caller supplies one authorized workload for one worker invocation. Keep
the [projected calls](../../src/viper/_portable_batch.py), original file bytes,
bound pins, role assignments, field order and logical batch IDs independently
of the proposed graph. The scope identifies the owner, workload, authorization,
purpose and execution. The caller establishes permission to combine the calls.

[Authentication](../../src/viper/_portable_sharing.py) replays every
[source projection](portable-batch-projection.md) before discovery. A mean
consumes every local position in source order. Each position retains its
restart, original column, label and binary32 words. A vector consumes one
member. A missing role or a different selection prevents reuse even if the
resulting numbers happen to agree.

Within a call, list each role once in first-use order across all fields.
The [batch adapter](../../src/viper/_portable_batch.py) distinguishes a
vector from a collection with position 0. For example, using `a` as both
the input and the singleton mean in a dot product fails with `VR-MAP`.
Missing, extra, duplicate or reordered bindings and incorrect projected
member positions also fail with `VR-MAP` before the first hash lookup.
These checks cover every call before field names, axes or use records are
checked. A missing role therefore takes precedence over duplicate field names.
Different calls can declare the same name independently.

Once the request passes these checks, a missing, moved or substituted
occurrence in the graph fails with `VR-USE`. For example, substituting
an equal-valued row in the recorded reads fails with `VR-USE`. Substituting
it in the supplied projection fails earlier with `VR-MAP`.

Traversal visits each field in caller order and each parent before its
children. The root path is empty. The first child appends 0 and the second
appends 1. For a dot product of a difference with itself, the two difference
paths are 0 and 1. Both have two leaves, giving seven uses in all.
The [occurrence tests](../../tests/test_portable_uses.py) check the original
positions along both paths.

## Check the graph

Within one discovery call, a hash selects a bucket. Full equality compares
the operator, ordered axis, schema, numeric policy, exact coefficient,
source pin, selection, ordered members, positions and ordered child IDs as
applicable. The v1 tag determines the result type. Child IDs refer to earlier
nodes in the same table. Reversing a dot product produces a different key.

Expansion replays the original request, checks each use against its node and
restores the role from that use. It rejects omitted, extra or moved roots,
unused nodes, forward edges, cycles and inconsistent sharing. With sharing
disabled every occurrence has its own node. Evaluation returns all addressed
scalar fractions together, before rounding. The [graph tests](../../tests/test_portable_sharing.py)
exercise both modes under a constant hash.

## Proof and replay boundaries

[Sharing.lean](../../lean/Portable/Certification/Sharing.lean) checks source
membership against decoded tables. It proves ordered traversal, scoped key
equality and reconstruction from a topological table plus the original roles.
The discovery proof constructs its own table from the subtrees at every
ordered path. It checks all declarations and bindings before assigning
IDs. Under a constant hash, the Lean model numbers classes by first use
and Python numbers children before parents. The replay compares the two
after renumbering Python IDs by first use.

The audit checks every field against a scalar result shape. Its typing rules
require a role on each input or mean and forbid roles on arithmetic operations.
Only scaling takes one operand. A dot product or vector difference requires
both vectors to match the operator’s ordered axis. Addition, subtraction and
scaling take scalar operands. The proof checks these rules independently of
evaluation, so matching a malformed field to equally malformed code fails.

The exact interpretation covers input, mean, vector subtraction, dot product,
addition, subtraction and rational scaling. An undefined field prevents a
complete result. The graph audit models sharing enabled.

The [reference tests](../../tests/test_portable_sharing_reference.py) replay
a concrete graph and corruptions in Lean. They also compare seven ordered
fields with the compiled batch evaluator. These examples check the Python
mapping on those inputs. The audit starts at decoded data and untyped trees. The lowering proof
starts at typed expressions. File identity, authorization and the mapping from Python records
to Lean values require separate checks.
