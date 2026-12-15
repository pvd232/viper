# Versioning policy

VIPER uses package versions of the form `major.minor.patch`. For stable releases
(1.0 and later):

- Increase `major` when a released Python API or serialized protocol contract
  changes incompatibly.
- Increase `minor` when a backward-compatible document, verifier operation,
  loader, metric, or command is added.
- Increase `patch` for backward-compatible corrections that preserve the
  existing public contract.

The package version and each document's `schema_version` serve different roles. The
package version identifies a software release. A document's `schema_version` selects its
parser and validation contract.

Alpha releases use PEP 440 pre-release versions such as `0.1.0a1`. During the `0.x`
series, each release note must identify every incompatible change.

The [0.4.0 release notes](../releases/0.4.0.md) describe the published protocol.
[Unreleased](../releases/unreleased.md) records the current source changes,
including the artifact namespace and canonical data-role vocabulary.

The [0.3.0 release notes](../releases/0.3.0.md) describe background publication
and its completion boundary. The [0.2.0 release notes](../releases/0.2.0.md)
retain the earlier Python import and local-reference migration details.

## Verified diagnostics

A typed diagnostic pins the installed VIPER version in its runtime and the
checker digest in its plan. Execution and reload require that version.
Keep the original environment to replay an earlier diagnostic. Metric
records require an explicit signature. This policy applies to the
[verified diagnostic path](api.md#verified-diagnostic-calls). Existing run
and stage documents retain their own schema checks.

## Execution and journal defaults

Workspace stages now default to `reuse="verified"` in Python authoring and
parsed stage specifications. A specification that explicitly records
`reuse="never"` still forces computation. An older stage document that omitted
`reuse` now receives the verified default when parsed; save `reuse="never"`
explicitly when fresh computation is required. Benchmark confirmation remains
independent. See [verified reuse](../how-to/stages.md#reuse-a-verified-stage-result).

Journal capture is also default-on when an experiment has `JOURNAL.md`.
`[journals].enabled = false` opts out. Parsed assertions retain exact source
spans; learned vectors pin Qwen3-Embedding-0.6B and its numerical runtime.
See [the complete journal workflow](../how-to/journals.md).

## Current 0.4.0 record versions

Stage documents use schema version 2. Regenerate version-1 stage documents with the
current authoring API; the parser rejects retired schema versions. Other record
types have their own schema versions. Query the installed schema before constructing a
record directly.

Stage results use version 4 and refer to their frozen applications. Variants use
version 3, invocation contexts use version 3, and bound reuse keys use version 5.

## Historical local references

Release 0.1.0a4 introduced required `workspace` and `store_id` fields on local
references. The [0.2.0 format](../releases/0.2.0.md#compatibility)
retires `store_id`; migrate active local records before using that format.
Original archived records retain their release's schema.

Use `viper.serialization.serialize_document()` to encode a validated record. The
`serialize_record()` alias has been removed.

The current protocol accepts only `materialization: attempt_workspace` for
`StoredInputRef`; omission selects that same value. `declared_path` is rejected.
Inspect historical plans and invocation receipts with their producing release
and preserve the original records.

The [0.1.0a4 release report](../releases/0.1.0a4.md) records its historical API
and protocol changes.
