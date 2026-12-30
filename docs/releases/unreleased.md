# Unreleased

The current release is [0.7.5](0.7.5.md).

## Verification API changes

Direct callers of `verify_download_source_closure()` now pass
`run_id=run.run_id` and `declared_inputs=stage.inputs` in place of the
run plan and positional stage. Use the identifiers from the verified plan.
See [stage configuration and input roots](../reference/api.md#stage-configuration-and-input-roots).

A custom fetcher that verifies artifact payloads now needs
`path(reference: ResolvedFileRef) -> Path`. It must check the file's digest
and byte count and keep the path readable while the result is in use.
A callable that only returns bytes can still read metadata. The default
reader used by `viper.api.verify_run()` already provides verified paths.
Read verified files through `VerifiedSnapshotFile.local_path`. The optional
`content` field has been removed.

## Verified diagnostics

Preview candidate 0.7.6b5 adds [portable cosine](../reference/api.md#portable-cosine).
Plan digests and observations use schema-order JSON in this version.

Preview candidate 0.7.6b4 adds [optional worker reuse](../reference/api.md#keep-workers-for-successive-requests)
with `diagnostics.session(reuse_workers=True)`. Each bitwise session binds
its diagnostic references to the first sweep for replay.

VIPER groups repeated executions of a frozen plan with
`execute_many` and `reload_many`. Every owner keeps separate execution IDs.
Fields are projections of the original observations. Use the writing
release to read older files. Catalog measurement rows include attempt and
original ordinal. Rebuild the local index with `catalog-refresh`.

Each worker certifies a complete control fit once, checks the frozen
assignments together and records each invocation. Reload and plot the
[verified fields](../reference/api.md#verified-diagnostic-calls) without
rescoring. The checker uses bounded POSIX pipes. Metric records missing
their explicit signature and diagnostic plans missing the producer library
version now fail validation. The [Lean design](../explanation/lean-provenance.md)
separates current proofs from the proposed wider implementation.

## Shared implementation owners

This maintenance pass removes 1,016 net production Python lines, reducing
`src/viper` from 38,161 to 37,145 lines. Additions and moved code count toward
the net total; tests and documentation are measured separately.

Preflight now uses the existing immutable-plan verifier. Runtime and metric
verification share their consistency checks, and downstream proof traversal
consumes relationships already checked by the plan and attempt validators.
Execution calls its attempt coordinator directly. Stage workers own their
launch-time byte and input-binding checks. Scientific journaling, knowledge
capture and search, independent benchmark confirmation, recovery, portable
export and verified artifact access remain available.

Cloud publication has one resumable journal path, and GCS has one complete
upload-and-manifest assembly path. The standalone `GcsProvider.copy()`,
`upload()` and `seal()` helpers are retired. Use complete publication through
`ViperCloud` or `GcsProvider.publish_revision()`. The copy-only progress phases
and `source_key` field are also retired. The forwarding Python verification helper
`verify_artifact_in_run()` is also retired; its callers use the existing
`verify_producer_artifact()` implementation.

### Diagnostic and formatting changes

- Invalid storage settings return an `invalid_document` application error through
  the typed API, including catalog synchronization.
- Preflight reports its first structural failure under `plan.records`; it
  continues independent host checks for readable stages. Report fields and
  the saved check-code vocabulary remain stable.
- API JSON follows the model's existing serialization rules. Datetime offsets
  are preserved, sets use model ordering, and binary values inside arbitrary
  details use URL-safe base64. The final newline remains; the later maintenance pass below retires key sorting.
- Authored output paths use the shared repository path resolver, including its
  rejection of symlinks within an output path.
- Private publication progress files use the canonical JSON format written by
  the journal. The retired private full-recheck entry point is replaced by the
  same resumable inventory publication used by native workflows.

## Cloud verification and interface consolidation

This follow-up removes 78 net production Python lines, reducing `src/viper`
from 37,145 to 37,067 lines. Test Python falls separately by 24 lines.

The publication journal and saved-copy rechecks share `ViperCloud.verify_copy()`
for complete destination and payload validation. `manifest_matches()` owns the
destination identity and inventory comparison. `verify_file()` retains the
separate integrity-only operation for one exact file. Complete verification
failures now use the cloud verifier's exception classes; completed journal
resumes retain their existing metadata-only admission and promotion error.

The forwarding `ViperCloud.resolved_files()`, `for_snapshot()` and `file_ref()`
methods, plus the provider `file_ref()` method, are retired. Use `publish()` with
`references.resolve_snapshot_file_ref()`, `for_reference()`, and
`references.snapshot_location()` respectively. The [API reference](../reference/api.md#vipercloud)
records these replacement paths.

## Lean catalog, execution, and verification

This maintenance pass and its targeted repairs remove 923 net production Python
lines, reducing `src/viper` from 37,067 to 36,144 lines. Test Python falls
separately by 176 lines.
Catalog writes, stage invocation verification, HTTP integrity checks, authoring
validation, and source-record decoding now share their existing owners.

SQLite transactions now own both catalog rebuilds and incremental registration.
Knowledge publication uses the existing OS file lock. HTTP bodies use the shared
streaming identity reader and saved-artifact verifier. The unused download copy
publisher, Git enrollment branch, draft-only validation copies, and CLI MCP
forwarding process are removed. Inspection reads reuse evidence from its verified
run result. Hugging Face publication passes native byte and path sources to the
SDK.

### Behavior and migration

- Start catalog pagination with `cursor=None` after upgrading, and retain the
  same query kind and filters while advancing. Cursors bind those fields; page
  size can change. Malformed and negative offsets are rejected.
- Catalog writers wait up to five seconds for SQLite locks. A persistently held
  lock can still make an update roll back. Explicit full refresh recreates a
  corrupt database or unsupported catalog schema. Incremental registration and
  knowledge-only refresh preserve their existing index boundaries.
- Identical logical rebuilds may produce different SQLite bytes. The refresh
  hash observes physical bytes after commit; concurrent writers can affect it.
- Stored-record verification preserves specific retrieval and integrity errors.
  YAML and model-validation failures retain their record-specific context.
- API JSON uses the model serializer, including its field order. Canonical
  identity hashing retains its dedicated serializer.
- Concrete frozen schemas own stage/download kind rules, factor uniqueness,
  and estimator membership. Invalid declarations fail when frozen; decorated
  implementation and config-class authority still validate during declaration.
- Verification accepts exact evidence files that share a storage snapshot.
  File identities, canonical paths, per-attempt invocation bindings, and
  independent benchmark computation remain the acceptance criteria. Exact
  launcher spelling and cross-stage wall-clock ordering are informational.
- Portable export permits extra manifest-listed objects. Required graph,
  payload identities, snapshot membership, path confinement, and executable
  Git authority are verified.
- Inspection uses `VerifiedRunResult.reuse`; its separate reuse override
  arguments are retired. Supply the verified run to `lineage()` and
  `compare_runs()`.
