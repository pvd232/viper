# Protocol Consolidation — Work Queue

Original baseline: `4f402f91d62e6c388f2d9de199e963aac7b63e79`.
Separate baseline type-check repair: `75e2e239aed71558c2d00b6d4b357023ce632e1f`.

PC-PB-01 through PC-PB-06 have reconstructed implementation commits. These
commits recover review boundaries from accumulated changes; they are not
historical acceptance receipts. Formal gate and implementation-review
records remain pending. PC-PB-07 has its own implementation commit and
[focused validation record](PC-PB-07/README.md). PC-PB-08 unifies exact publication; PC-PB-09 variant configuration, reference-only results and unified producer bindings are implemented; PC-PB-10 retires transitional readers and prepares release validation; formal acceptance is pending.

| Block | Work | Implementation commit | Status |
| --- | --- | --- | --- |
| PC-PB-01 | Single worker implementation | `48f65ed235e121d6c67f2f98c3990323a8b13401` | Reconstructed; review pending |
| PC-PB-02 | Snapshot member reference construction | `5319d2f90f1d75ece6b2afad2ef648d1e11d479e` | Reconstructed; review pending |
| PC-PB-03 | Retire legacy artifact declarations | `88a171388d70e06709ca6d0346c86a544f31eed1` | Reconstructed; review pending |
| PC-PB-04 | Canonical content and callable identity | `1fb88f064a67b80b29c0ae8338f610988c82b380` | Reconstructed; review pending |
| PC-PB-05 | Verification consolidation and cost | `cd65b244e32df5dade4c800b77a554d827a12d3a` | Reconstructed; review pending |
| PC-PB-06 | Bound computation identity | `425d890ef98ab501711b5c72ff08a490c0eb719f` | Reconstructed; review pending |
| PC-PB-07 | Completion and provenance | `8aa3e49`, `8605145` | Implemented; focused checks passed; review pending |
| PC-PB-08 | Storage-independent scientific identity | `e839f0a`, `af635c4` | Implemented; focused checks passed; review pending |
| PC-PB-09 | Canonical graph compilation | 09a: through `822b056`; 09b: `710b910`; 09c: `34cc5e1`; 09d: `0c32ead` | Focused checks passed; independent review and full gates pending |
| [PC-PB-11](PC-PB-11/README.md) | Scoped immutable artifact access | `df88a5a` | Focused 97 tests, Pyrefly and Ruff passed; formal review pending |
| [PC-PB-12](PC-PB-12/README.md) | Scientific object interface and identity | `dc917fb` | Focused and real-workflow checks passed; formal review pending |
| [PC-PB-13](PC-PB-13/README.md) | On-demand stage materialization | `2807113`; 13a: parsimony | Focused checks passed; formal review pending |
| [PC-PB-14](PC-PB-14/README.md) | Benchmark proof consolidation | `db7b465` | Focused and explicit regression checks passed; formal review pending |
| PC-PB-10 | End-to-end reduction and parity | Cleanup and candidate preparation | Final acceptance depends on 13 and 14; rerun integrated gates |
