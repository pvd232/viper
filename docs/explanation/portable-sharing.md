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

After checking scope and request structure, authenticate every projection
and binding before validating call ordinals. A bad projection together with a
duplicate ordinal yields `VR-MAP`. With valid sources the duplicate yields
`VR-USE`. Both failures occur before the first graph lookup.

Within one field pass, the validator checks each distinct input or mean
against the strict vector schema and remembers its original field values.
Shared leaves can occur beneath subtraction, scale and other operators.
A replacement field, changed record layout or new leaf requires validation.
Direct dots check both parameter axes at each join. Composite expressions
retain the recursive scalar schema and depth checks. Every use retains
its role and path. The table expires at the end of the call or resident binding pass. The next pass
builds its own table after resolving the sources for its worker.

Within a worker scope, a call position and its ordinal identify each other.
All fields of one call keep its ordinal. Separate calls require distinct
ordinals even across batches. Lean checks this relation during discovery
and replay. Python checks the original calls before constructing field addresses.

Lean's `discoverProjected` checks each decoded projection against its source
and ordered selections. It derives the binding environment from those same
selections. A failed projection returns `VR-MAP` even when two calls share an
ordinal. Once the projection and binding checks pass, that collision returns
`VR-USE`. This model assumes trusted pins and decoded fields. Python checks
the original bytes and rejects negative ordinals before constructing addresses.

Field names are unique within a call. Separate calls may use the same field
name. Lean discovery checks the names and scalar expression shapes before
assigning graph nodes. The audit repeats these checks during replay.

Within a call, list each role once in first-use order across all fields.
The [batch adapter](../../src/viper/_portable_batch.py) distinguishes a
vector from a collection with position 0. For example, using `a` as both
the input and the singleton mean in a dot product fails with `VR-MAP`.
Missing, extra, duplicate or reordered bindings and incorrect projected
member positions also fail with `VR-MAP` before the first hash lookup.
These checks cover every call before field names, axes or use records are
checked. A missing role therefore takes precedence over duplicate field names.
With no fields, any retained binding is extra and fails with `VR-MAP`.
An authenticated empty binding table with no fields fails with `VR-USE`.
Different calls can declare the same name independently.

The checker validates nested Python records directly and compares their
types and values with the originals. This keeps exact integer coefficients
independent of decimal text limits. Each source keeps the caller’s pin and
selection after replay confirms the supplied projection. A missing reply
fails with `VR-MAP`.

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
