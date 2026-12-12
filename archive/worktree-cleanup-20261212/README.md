# Worktree cleanup recovery

This branch preserves retired development histories and exact unfinished drafts from the requested workspace cleanup. The merge retains the production tree from main; archival parent commits retain the historical alternatives. This branch is a recovery record.

The manifest maps each former worktree and branch to the commit containing its complete source snapshot. Retrieve a file with `git show RETAINED_COMMIT:path/to/file`, or create a temporary checkout at that commit.

Twenty draft snapshots preserve 241 source, test, and documentation files. The 33 original linked checkout heads remain reachable from this branch. Local ignored research/validation evidence, original index patches, worktree patches, and environment-link targets have a separately checksum-verified archive.

## Reconciliation

PB10 wave 2 was integrated by `13204ac32abd32bfbb6e051a99f4e09d38526e4c`, consensus by `1737e833929fc1fdecd942a3495c54fddd90d1b8`, and lean refactoring by `c07ccac28a7f656f0a367d8584cc0585e488282d`. Residual worker variants overlap or precede those integrated implementations. Source-gate and optional-dependency drafts likewise precede the released implementation.

The resource-aware launcher at `caffba332f5a7da083ce2ec98b51dc514512ab57` remains archived. Current main already implements deterministic sharding, complete manifest coverage checks, an eight-job integration matrix, and resource-bounded Columbia scheduling. The alternative introduces direct subprocess imports incompatible with the current process-launch invariant.

Preservation checks compare every recorded dirty-source blob against its retained commit and require all original heads and snapshots to be reachable from this recovery branch. Runtime acceptance is outside the purpose of these historical preservation commits.
