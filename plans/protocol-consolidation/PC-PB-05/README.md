# PC-PB-05 measured preflight change

The candidate shares byte-length and SHA-256 checks while preserving error
types/messages, Git source membership checks, and independent worker execution.
Preflight checks the metric source once against the frozen identity and against
the bytes retrieved from the pinned Git commit before importing the metric.

Measured on Python 3.14.6 using measure_preflight.py and its fixed synthetic
local plan. preflight-before.json has three timing trials; the source-read
counter in those trials missed the macOS temporary-directory alias.
preflight-before-counts.json records a corrected baseline trial with a resolved
root. preflight-after.json records three trials with the corrected counter.

Source reads 6 -> 5; full hashes of the shared source 9 -> 8; Git file reads
4 -> 4; config worker calls 1 -> 1. Median of the original three timings
7.702 s -> 7.504 s; this is not evidence of a statistically reliable speedup.
All metric implementation checks passed. This benchmark does not count every
possible filesystem traversal or establish whole-workflow performance parity.
No cache trust, source membership, or independent worker boundary was relaxed.

The formal PairBlock implementation review and final whole-refactor gate remain
pending. These records are working-tree measurements, not acceptance receipts.

The recorded JSON measurements above describe the earlier implementation. The
measurement script now instruments `instantiate_config` as `config_validations`;
the later pruning pass removed the separate preflight configuration worker. Saved
historical timings and worker counts remain unchanged.
