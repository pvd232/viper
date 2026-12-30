# Public-HF Continuation Failure Analysis

**Reviewed revisions:** Viper `79e927914fe398801fe6da59fa851316ed89cfef`;
VP `a5b3e1fa0d83be0798f50e6d0837cb6624426d01`.

**Scope:** current Viper promotion/HF/retention code and VP save/release code.
This record includes only failures with a source-level counterexample and a
focused test.

## Verdict

The most likely missed boundary is **identity and atomic release**, followed by
**remote side effects whose acknowledgement is lost or raced**. The request
currently mixes artifact identity with execution settings, while release has a
read-only final check followed later by VM deletion. Networking failures are
next: the current HF path can hold billed compute through long rate-limit sleeps
and does not use the provider's parent-commit concurrency precondition.

## Demonstrable failure modes

| ID | Severity | Current evidence and smallest failure | Required observer | Smallest repair |
| --- | --- | --- | --- | --- |
| FM-01 | P1 | Migration `CopyRequest` contains `repository_root` and `TransferLimits`; `copy_graphs()` keys its journal by `document_digest(request)`. The same migration at a new path or connection limit creates a new journal and HF commit. | In `test_plan`, change only root/limits and require one publication ID. | Exclude runtime settings from the private migration publication ID. |
| FM-02 | P1 | VP's final `publications(... require_complete=True)` is read-only; `manage()` deletes later. Registering an artifact between those events passes the check but loses the new artifact. | `test_release_race` attempts registration after closure and requires rejection through GPU deletion. | Quiesce writers; one `save(handoff=True)` call closes the registration epoch, verifies GCS and admits its HF Operation. |
| FM-03 | P1 | Automatic/emergency saves skip the final completeness pass. A pointer created during backup can enter recovery after the initial publication scan without reaching staging. | `test_rescue_rechecks` creates a late pointer; rescue must report incomplete. | Run one bounded final check for emergency saves. |
| FM-04 | P1 | `PublicationJournal` records `previous_head`, but `publish_revision()` cannot receive it and HF `create_commit()` omits `parent_commit`. Same-repo jobs can race; a zero-match 409/412 can then retry forever against a stale parent, while multiple matching commits are ambiguous. | Parameterized `test_publish_recovers` covers lost acknowledgement, one match, no match and ambiguous matches. | Serialize payload and discovery writes per repository. Pass the saved parent; accept one match, advance a zero-match parent before retry and fail on ambiguity. |
| FM-05 | P1 | Migration `configure_transfer()` leaves `wait_for_rate_limit=True`; a 429 without `Retry-After` sleeps 3,601 seconds and can repeat three times. | `test_rate_limit` requires a stored retry time and no sleep. | Store `ready_at` and release the worker. |
| FM-06 | P1 | `HuggingFaceRepository` permits model/dataset/space; `create_repo()` omits explicit public visibility and owner checks; `HfApi()` may use an ambient token. | `test_token` and `test_target_rejects` fail before provider writes. | Require an approved public dataset and inject the scoped token. |
| FM-07 | P1 | `GcsRepository` stores bucket/prefix only and VP compares target strings, not bucket location. A Taiwan worker can accept a US or multi-region bucket, and a CPU in another zone cannot mount a zonal disk. | Parameterized `test_stage_rejects` supplies mismatched bucket and disk metadata. | Match bucket region and disk placement, disable disk auto-delete and enforce one-writer attachment before handoff. |
| FM-08 | P1 | GCS refs omit generation. `verify_file()` stores generations in the GCS operation journal, but the new HF job otherwise has no durable link to that source copy. Replacing generation 1 with byte-identical generation 2 makes path-based cleanup unsafe. | `test_cleanup_rejects` follows the recorded copy digest and requires generation 2 to survive. | Record the supplying GCS SnapshotCopy digest on the HF job, resolve its version map and call `delete(reference, generation)`. |
| FM-09 | P2 | `Operation.cleaned` exists but publication status ignores it, so published data can report complete while staging still costs money. | `test_cleanup` checks `cleaned` before and after staging deletion. | Expose `cleaned` on `PublicationStatus`; keep the status enum unchanged. |
| FM-10 | P2 | HF publication places every payload under `files/`; a flat graph can exceed the Hub's 10,000 entries-per-folder limit or recommended commit size after transferring substantial data. | `test_target_rejects` rejects an over-limit inventory before network I/O. | Check layout and commit bounds before upload; never silently repack an exact artifact. |

HF documents `parent_commit` as the concurrency precondition for
`create_commit()` and a maximum of 10,000 entries per folder:

- <https://huggingface.co/docs/huggingface_hub/en/package_reference/hf_api>
- <https://huggingface.co/docs/hub/storage-limits>

## Minimal implementation delta

1. Extend `save` with `handoff`; admit an ordinary HF `Operation` after verified
   GCS save. Keep `CopyRequest` for migration only.
2. Scope `_plan` enrollment by target and let registered GCS backing supply the
   HF operation.
3. Run the existing publication worker from one persistent disk on regional CPU.
4. Extend `HuggingFaceProvider` directly with explicit token/public-dataset
   validation, parent-commit concurrency, no-sleep managed rate limiting and
   preflight bounds.
5. Reuse `progress.versions` and `publication_sources`; add
   `delete(reference, generation)` and expose existing `cleaned` state.
