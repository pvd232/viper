# Unreleased

The current release target is [0.5.0](0.5.0.md).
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

- Preflight reports its first structural failure under `plan.records`; it
  continues independent host checks for readable stages. Report fields and
  the saved check-code vocabulary remain stable.
- API JSON follows the model's existing serialization rules. Datetime offsets
  are preserved, sets use model ordering, and binary values inside arbitrary
  details use URL-safe base64. Sorted object keys and the final newline remain.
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
