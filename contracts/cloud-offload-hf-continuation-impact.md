# Regional Hugging Face Handoff

**Status:** Proposed against Viper `529134829cf78ec12aec22fea45511b6e290dce5`
and VP `0a1d3f2a0888aa31a25b0ba086e9f97a9751c715`.

## Decision

After workload writers quiesce, one `save(handoff=True)` call closes the
registration epoch, verifies the current GCS save and admits a second ordinary Viper `Operation` for the approved public HF
dataset. A regional CPU worker runs the existing publication worker from a persistent disk. Keep
`CopyRequest` and `copy_graphs()` only for migrating existing data.

```mermaid
flowchart LR
    SAVE["vp save<br/>save(handoff=True)"]
    GCSOP["Viper GCS Operation"]
    GCS[("Regional GCS copy")]
    HFOP["Viper HF Operation"]
    RELEASE["Release GPU"]
    WORKER["Regional CPU worker"]
    HF[("Pinned public HF commit")]
    CLEAN["Viper retention"]

    SAVE --> GCSOP
    GCSOP -->|"publish and verify"| GCS
    GCS -->|"durable admission in same call"| HFOP
    HFOP --> RELEASE
    HFOP --> WORKER
    WORKER -->|"existing publication worker"| HF
    HF -->|"verified backing"| CLEAN
    CLEAN -->|"recorded generation only"| GCS

    class SAVE,RELEASE actor
    class GCSOP,HFOP,WORKER,CLEAN implementation
    class GCS,HF evidence
    classDef actor fill:#713f12,stroke:#fbbf24,color:#ffffff,stroke-width:2px
    classDef implementation fill:#115e59,stroke:#5eead4,color:#ffffff,stroke-width:2px
    classDef evidence fill:#1e3a8a,stroke:#60a5fa,color:#ffffff,stroke-width:2px
    linkStyle default stroke:#94a3b8,stroke-width:2px
```

## Changes

| Surface | Change |
| --- | --- |
| `viper.api.save` | Add `handoff`; close one registration epoch, verify GCS, record its copy digest and admit the same HF `Operation` on retry. |
| `_workspace_save._plan` | Scope enrollment and completion by target; allow verified GCS backings to feed the HF operation. |
| `_offload_worker` | Run unchanged publication machinery on regional CPU compute. |
| `HuggingFaceProvider` | Add public-dataset checks, explicit token injection, journaled `parent_commit`, stale-parent recovery and deferred 429 retry. |
| `GcsProvider` | Add `delete(reference, generation)`. |
| `PublicationStatus` | Expose existing `Operation.cleaned`. |
| `CopyRequest` | Retain for migration; exclude runtime-only root and transfer limits from its private publication ID. |
| VP `save_project` | Quiesce writers, make one handoff save, then transfer the surviving disk to regional CPU startup and permit normal release. |

## Ownership

Viper owns artifact state and every artifact effect. VP owns compute and storage
infrastructure. The CPU worker executes Viper operations; it has no artifact
queue, manifest, receipt, resolver or deletion policy of its own.

The [failure analysis](cloud-offload-hf-failure-analysis.md) supplies the
counterexample and focused test for each change.
