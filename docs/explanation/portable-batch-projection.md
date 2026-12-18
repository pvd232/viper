# How a source row becomes a batch result

A call can select rows 0 and 2 of a table and expose them to a mean as local
positions 0 and 1. The second vector still belongs to source row 2. If row 1
happens to contain the same numbers, substituting it must fail before arithmetic.

## Establish the source

The caller supplies a trusted producer, the identity of its checked publication
inventory, an approved interpretation, the original file bytes and an authorized
sequence of selections. Keep these inputs separate from any worker reply.
[Pin.from_producer](../../src/viper/_portable_projection.py) records the run,
attempt, stage, output, declaration digest, artifact, inventory and checker
identities. It also records the interpretation version, three archive field
names, ordered coordinate names, shape, integer dtype and array hashes.
Supply the approved executable identity as `expected_checker` when restoring a
pin. Creating a new pin from an unknown executable cannot authorize it.

The application must verify the producer record and its inventory against
independent evidence before constructing a bound pin. A standalone `Pin`
also requires the raw inventory bytes and checker path at replay. The
adapter hashes the artifact before opening the archive. It reads each named
NPY member once with pickle disabled. Array hashes cover the logical C-order
bytes in the original element format. The enclosing artifact hash covers
headers, layout and the remaining archive contents.

| Interpretation | Source | Selection |
| --- | --- | --- |
| `matrix-v1` | Binary32 rows with unique nonnegative integer keys | `Selection(restart=0, keys=(4, 12))` requires both keys in source order. |
| `tensor-v1` | Binary32 values of shape [R, C, D] and integer assignments of shape [R, C] | `Selection.tensor(restart=2, label=13)` selects every column with label 13 at source index 1. |

Both formats use little-endian binary32 and an ordered Unicode axis of length
D. The tensor constructor takes one-based restart numbers. Wire indices are
zero-based. Requesting an absent group fails. An application that distinguishes
absence from a malformed group should establish eligibility from authenticated
assignments before requesting groups.

Call `project(pin, artifact, selection)` with a tuple of selections. Save
`result.to_bytes()` and keep the trusted pin and request separately.
`verify_projection(pin, artifact, selection, reply)` reconstructs all groups
and checks the canonical JSON bytes. The identity in the reply is the SHA-256
of the canonical pin. Each use retains its own ordered group of source indices,
labels and raw words, including signed zeros. `result.read(use, index)` rejects
negative and out-of-bounds indices.

[Projection.lean](../../lean/Portable/Certification/Projection.lean) checks
the complete tables and scans the original assignments. The theorem
`projection_preserves_occurrences` covers equality of the full ordered result
and every local lookup. The lemmas `original_index`, `complete_index` and
`source_order` establish membership in both directions and strictly increasing
columns. `binding_correct` relates a checked local read to the axis and words
of a typed evaluator binding. The proof starts at the decoded source tables.
Archive interpretation, the original authorization, SHA-256 and executable
identity remain external evidence obligations.

## Evaluate and replay

[The batch adapter](../../src/viper/_portable_batch.py) accepts a tuple of
caller-authorized calls. A `Call` retains the original v1 plan and artifact
path. A `ProjectedCall` retains the bound pin, source bytes, ordered formulas,
role selections and serialized projection. It rechecks the projection before
using any vector. Each input needs one vector. Each projected mean uses all
local positions in source order. Existing v1 plans retain their original
position semantics.

`evaluate_batch(calls, checker=path)` returns JSON bytes only after complete
replay. Each entry is an ordinal followed by the ordered list of field names
and unsigned binary64 words. `verify_batch(calls, reply, checker=path)`
reconstructs the trusted requests and checks the untrusted bytes. Neither
entry point returns a successful prefix. A failed projection raises
`VerificationError` with `VR-MAP`. Batch failures carry `VR-BATCH`.

[Batch.lean](../../lean/Portable/Certification/Batch.lean) compares the
typed formula trees, including reduced rational constants, positions, axes
and field order. It requires a nonempty list and unique ordinals. The
[executable](../../lean/VerifyPortableOutput.lean) runs `evaluateBatch` for
production and `replay` for checking. The first computes each
[canonical report](../../lean/Portable/Output.lean). The second decodes the
proposed reports and independently calls `Output.verify`.
`batch_acceptance_iff` and `evaluateBatch_iff` connect both decisions to
separate evaluation in caller order. A change to the last bit, an overflow
or a missing reply rejects the entire list.

The [batch cases](../../tests/test_portable_batch.py) include equal results in
order 9, 4 and two valid singleton calls that cannot share a batch. The
[projection cases](../../tests/test_portable_projection.py) exercise the
producer adapter, a noncontiguous group, a typed mean and replay of altered
source records. These checks cover the reference path. Device execution and
independent worker isolation have separate verification requirements.

## Which axis rule applies?

A v1 batch compares axis names in their original order, just as each separate
v1 request does. For example, a v1 source with columns `("x", "x")` retains
both positions. A projected table must pass its own decoding checks first.
The v2 language requires unique coordinate names. A projected role declared
as both a single vector and a collection fails with `VR-MAP` before arithmetic.
