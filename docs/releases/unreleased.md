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
and `source_key` field are also retired. Existing JEP callers of
`ViperCloud.verify_copy()`, `resolved_files()`, `verify_file()` and publication
observers remain supported. The forwarding Python verification helper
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
