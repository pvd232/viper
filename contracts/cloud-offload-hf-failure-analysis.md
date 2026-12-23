# Public-HF Continuation Failure Analysis

**Reviewed revisions:** Viper `79e927914fe398801fe6da59fa851316ed89cfef`;
VP `a5b3e1fa0d83be0798f50e6d0837cb6624426d01`.

**Scope:** current Viper promotion/HF/retention code and VP save/release code.
This record includes only failures with a source-level counterexample and a
focused observer. It does not treat a hypothetical controller design as an
implemented bug.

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
| FM-01 | P1 | `CopyRequest` contains `repository_root` and `TransferLimits`; `copy_graphs()` keys its journal by `document_digest(request)`. The same inventory/target at a new mount path or connection limit creates a new journal and HF commit. | Clone one request, change only root/limits, and require one semantic publication ID and commit. | Derive identity from inventory, host, logical destination and verification policy; keep execution settings outside it. |
| FM-02 | P1 | VP's final `publications(... require_complete=True)` is read-only; `manage()` deletes later. Registering an artifact between those events passes the check but loses the new artifact. | Inject registration immediately after the final check and require release refusal. | One Viper `seal_and_admit_continuation()` transaction binds the final selected inventory and authorizes release. |
| FM-03 | P1 | Automatic/emergency saves skip the final completeness pass. A pointer created during backup can enter recovery after the initial publication scan without reaching staging. | Create a pointer during backup after initial publication returns; emergency output must say continuation incomplete. | Run one bounded final observer for emergency saves; never claim handoff on timeout. |
| FM-04 | P1 | `PublicationJournal` locks a local operation file; HF `create_commit()` omits `parent_commit`. Two same-repo requests can race, and two matching commits make `recover_publication()` unresolved. | Barrier two requests against one fake repo and require serialized parent-head advancement and one canonical result. | Repository-scoped serialization plus `parent_commit`; route 409/412 and lost acknowledgement through existing recovery. |
| FM-05 | P1 | Managed `configure_transfer()` leaves `wait_for_rate_limit=True`; a 429 without `Retry-After` sleeps 3,601 seconds and can repeat three times while compute and journal lock remain live. | Fake 429, patch sleep, and require a persisted retry deadline with no process sleep. | Managed mode sets no-wait and lets the durable reconciler retry at `ready_at`. |
| FM-06 | P1 | `HuggingFaceRepository` permits model/dataset/space; `create_repo()` omits explicit public visibility and owner checks; `HfApi()` may use an ambient token. | Existing private/wrong-owner/model repo and unrelated `HF_TOKEN` must fail before any provider write. | Admit only allowlisted public dataset targets and inject the scoped Secret Manager token explicitly. |
| FM-07 | P1 | `GcsRepository` stores bucket/prefix only and VP compares target strings, not bucket location. A Taiwan worker can accept a US or multi-region staging bucket. | Supply mismatched bucket metadata and require pre-admission rejection. | VP records and compares exact worker, bucket and controller regions. |
| FM-08 | P1 | GCS refs omit generation. `verify_file()` obtains generations and `PublicationJournal.progress.versions` already persists them. Replacing an object with byte-identical generation 2 after admitting generation 1 makes path-based cleanup unsafe. | Admit generation 1, replace with identical generation 2, and require generation 2 to survive cleanup. | Reuse the admitted version map and add `delete_if_generation_matches`; do not alter scientific refs. |
| FM-09 | P1 | Current locks are `flock`, the registry is SQLite, and result files use atomic local replacement. Two copied/GCS-FUSE workspaces can each acquire local locks and diverge. | Attach two writable roots or a non-locking filesystem and require admission rejection. | Write Stage A directly to one exclusive durable POSIX volume; avoid a post-hoc multi-file workspace copier. |
| FM-10 | P2 | `Operation.cleaned` exists but publication status ignores it, so published data can report complete while staging continues to accrue cost. | `published=True, cleaned=False` must expose cleanup pending. | Add `cleanup_pending` to the existing status result; no new enum/state machine. |
| FM-11 | P2 | HF publication places every payload under `files/`; a flat graph can exceed the Hub's 10,000 entries-per-folder limit or recommended commit size after transferring substantial data. | Preflight an over-limit inventory and require rejection before network I/O. | Enforce deterministic layout/commit bounds in the migration plan; do not silently repack an exact artifact. |

HF documents `parent_commit` as the concurrency precondition for
`create_commit()` and a maximum of 10,000 entries per folder:

- <https://huggingface.co/docs/huggingface_hub/en/package_reference/hf_api>
- <https://huggingface.co/docs/hub/storage-limits>

## Minimal implementation delta

1. One semantic publication-key function; reuse `CopyRequest` and
   `PublicationJournal`.
2. One Viper seal-and-admit transaction called by VP after its final selected
   inventory; no separate readiness/custody APIs.
3. One exclusive durable POSIX Viper volume mounted before Stage A; no registry
   copier.
4. Extend `HuggingFaceProvider` directly with explicit token/public-dataset
   validation, parent-commit concurrency, no-sleep managed rate limiting and
   preflight bounds; no provider wrapper.
5. Reuse `progress.versions` and `publication_sources`; add only
   `delete_if_generation_matches` and `cleanup_pending`.
6. Keep the existing `Operation`/`PublicationJob`, `CopyRequest`/
   `PublicationJournal`, registry/discovery, resolver and retention owners.

## Hypotheses removed from the contract

- Exact repeated `vp save` in one unchanged workspace is already journal
  idempotent. The actual bug is semantic identity changing with root/limits.
- A new closed-registry-generation model is unnecessary; seal the exact final
  selected inventory.
- Xet/partial-byte resume is not promised: current transfer explicitly requires
  `HF_HUB_DISABLE_XET=1`. Recovery is operation/snapshot level.
- A second continuation status machine is unnecessary; use existing publication
  status plus `cleanup_pending`.
