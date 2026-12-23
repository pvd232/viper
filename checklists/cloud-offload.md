# Cloud Offload Checklist

**Owner decision, 2026-11-25:** The user accepted the measured code-size increase and authorized the PyPI release. The net-reduction objective is waived as a release gate; the measured counts and historical verifier findings remain intact. [Approval record](../evidence/revisions/cloud-offload-size-override-20261125.json).

The [typed workspace](cloud-offload.toml) owns package registration, repository checkouts and requirement placement. The [contract](../contracts/cloud-offload.md) owns the guarantee. The [current work summary](../plans/cloud-offload/QUEUE.md) reports implementation and validation state.

The 2026-12-23 amendment proposes Viper and VP work for a one-time GCS-to-public-HF migration and ongoing continuation through the shared `save_project` lifecycle. CFO-REQ-11–CFO-REQ-17 are proposed; prior evidence does not complete them, and formal loader registration remains open. The amendment extends the existing Viper publication, promotion, verification, discovery, resolver and retention owners. Its [impact analysis](../contracts/cloud-offload-hf-continuation-impact.md) rejects a parallel uploader, artifact queue, manifest, receipt or cleanup controller.

The [failure analysis](../contracts/cloud-offload-hf-failure-analysis.md) limits
implementation work to reproducible source-level failures and records the
smallest observer and repair for each.

Native publication, resolution, recovery and cleanup are implemented. The final fast gate passes at `df10a3e`: Ruff checks and formatting, Pyrefly with zero errors, and 805 tests plus 11 subtests, with 4 skips. All 227 selected integration cases pass across retained bounded runs, including all 27 README cases; [the coverage record](../evidence/cloud-offload-integration-20261125/coverage.json) maps each selected case to retained evidence. All seven hosted Viper CI jobs passed at runtime commit `df10a3e`, including integration and Python 3.11–3.13 compatibility. No formal acceptance or completion receipt is asserted.

| Phase | Requirements | Work |
| --- | --- | --- |
| 1 | CFO-REQ-01, CFO-REQ-02 | Original identities and durable complete inventories. |
| 2 | CFO-REQ-03, CFO-REQ-04, CFO-REQ-05 | Shared resolution, preferences and managed readers. |
| 3 | CFO-REQ-06, CFO-REQ-07 | Native workflow lifetime and background publication. |
| 4 | CFO-REQ-08, CFO-REQ-09, CFO-REQ-10 | Cleanup, recovery and cross-repository consolidation. |
| 5 | CFO-REQ-11, CFO-REQ-12, CFO-REQ-13 | Frozen migration inventory, verified regional persistence and `vp save` continuation admission. |
| 6 | CFO-REQ-14, CFO-REQ-15, CFO-REQ-16, CFO-REQ-17 | Managed public-HF publication, canonical cleanup, migration cutover and single-owner enforcement. |

PB01–PB05 foundations were user-applied at checkpoints `7e7d981` and `1345473`. Later work is autonomous under the user's updated instruction. Source implementations and meaningful tests are active for the native publication/resolution path; PB07 cleanup and its worker observers are active. The final fast gate and all 227 selected integration cases pass. All seven hosted Viper CI jobs passed at runtime commit `df10a3e`.

**The original CFO-REQ-10 size target is unmet and waived as a release gate.** Current maintained Viper/JEP totals do not satisfy net reduction. Removing obsolete full-file planning mirrors is recorded separately and cannot satisfy that runtime/test condition.

The actual JEP checkout is `jep-native-offload`, bound in the typed workspace. Its final commit `d44073e296a638944a83684e9635d9b7fffc104f` pins Viper `df10a3e2258a28d7eb276d5a35a5621c0384a694`. Drafts [Viper PR 24](https://github.com/pvd232/viper/pull/24) and [JEP PR 26](https://github.com/pvd232/JEP/pull/26) carry the changes. [PB09 retained evidence](../plans/cloud-offload/CFO-PB-09/jep/proposal.json) records its exact candidate and source/test counts. [The observer amendment](../evidence/revisions/cloud-offload-observer-bindings-20261125/README.md) preserves the prior contract and corrects planned test names without changing requirements or acceptance conditions.

The [maintained-code report](../evidence/cloud-offload-implementation-20261125/review-10/README.md) records combined runtime 72,524 to 77,510 (+4,986) and tests 43,920 to 49,697 (+5,777), including the frozen Viper source at `df10a3e`. These figures exclude planning copies, documentation and evidence. They supersede the earlier +9,937 snapshot and leave CFO-REQ-10 unmet.

The final source-membership repair preserves Git commit/path verification after offload. Its private proofs use the existing registry and auxiliary snapshot transport. The identity/recovery observer bindings include the ordinary queue/evict/import path and reject unrelated cached source even when its declared SHA matches. No requirement, acceptance condition or block dependency changes.

Retained final logs: [Viper fast gate](../evidence/cloud-offload-implementation-20261125/validation/make-check.log), [JEP CPU suite](../evidence/cloud-offload-implementation-20261125/validation/jep-tests.log), and [JEP Pyrefly](../evidence/cloud-offload-implementation-20261125/validation/jep-pyrefly.log). Viper reports 805 passing tests, 11 passing subtests and 4 skips; JEP reports 47 passing tests and 4 subtests. These results establish behavior; the owner exception separately accepts the measured size increase.
