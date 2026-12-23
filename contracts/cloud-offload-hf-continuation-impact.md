# Cloud Offload: Managed Hugging Face Continuation Impact

**Status:** Proposed change against Viper `529134829cf78ec12aec22fea45511b6e290dce5`
and VP `0a1d3f2a0888aa31a25b0ba086e9f97a9751c715`.

## Decision

Extend the existing Viper cross-host publication path so `vp save` can durably
hand a verified regional GCS copy to a managed regional CPU execution of the
existing `CopyRequest`/`copy_graphs()` path before a disposable worker is
released. Do not create another artifact queue, manifest, provider, receipt,
resolver, retry algorithm, registry or deletion authority.

The companion [failure analysis](cloud-offload-hf-failure-analysis.md) narrows
the proposal to source-demonstrable identity, release, persistence, networking
and cleanup failures. It is authoritative over earlier speculative mechanisms.

## Fixed scenario

A Taiwan GPU run has completed and registered one immutable public-eligible Viper run graph.
The user invokes `vp save`, then releases the GPU. The exact run graph must be
durable in a dedicated disposable GCS bucket in the exact worker region before the GPU can be
deleted; publication must then continue to one public Hugging Face dataset
repository without the GPU, and regional staging can be removed only after the
existing exact-copy proof and discovery registration verify.

## Current DAG

```mermaid
flowchart LR
    VP["VP save lifecycle<br/>vp.lifecycle · vp.preempt"]
    SAVE["Viper api.save<br/>save_workspace"]
    QUEUE["Publication queue<br/>Operation · PublicationJob"]
    GCS[("Regional GCS copy<br/>SnapshotCopy · RevisionManifest")]
    RELEASE["VP release gate<br/>verified save required"]
    FOREGROUND["Foreground additional publication<br/>cloud.publish"]
    COPY["Exact graph copier<br/>CopyRequest · copy_graphs"]
    HF[("Hugging Face repository<br/>pinned commit")]

    VP -->|"expected launch target"| SAVE
    SAVE -->|"durable admission"| QUEUE
    QUEUE -->|"publish · verify · discover"| GCS
    GCS -->|"atomic seal/admit proof"| RELEASE
    FOREGROUND -->|"serialized request"| COPY
    COPY -->|"PublicationJournal · HuggingFaceProvider"| HF

    class VP,SAVE,QUEUE,RELEASE,FOREGROUND,COPY implementation
    class GCS,HF evidence
    classDef implementation fill:#115e59,stroke:#5eead4,color:#ffffff,stroke-width:2px
    classDef evidence fill:#1e3a8a,stroke:#60a5fa,color:#ffffff,stroke-width:2px
    linkStyle default stroke:#94a3b8,stroke-width:2px
```

The unsupported connector is between the verified GCS copy and a managed
execution of the already implemented additional-publication path. Today that
path runs as a foreground child process rooted in the source workspace.

## Proposed-change DAG

```mermaid
flowchart LR
    VERIFIED[("Verified regional GCS copy<br/>existing SnapshotCopy")]
    WORKSPACE["Durable Viper POSIX volume (proposed)<br/>registry + portable CopyRequest + existing journal/result bytes"]
    ENVELOPE["Managed lease envelope (proposed)<br/>request identity + lease/fence/attempt only"]
    RUNNER["Regional CPU runner (proposed)<br/>lease · fence · invoke existing payload"]
    EXISTING["Existing copy payload<br/>copy_graphs · PublicationJournal"]
    RESULT[("Existing publication evidence<br/>progress.json · verified.json · result.json")]

    VERIFIED -->|"direct Stage-A writes"| WORKSPACE
    WORKSPACE -->|"immutable request identity"| ENVELOPE
    ENVELOPE -->|"durable acceptance before release"| RUNNER
    RUNNER -->|"exact request bytes"| EXISTING
    EXISTING -->|"existing exact-copy outputs"| RESULT

    class VERIFIED,RESULT evidence
    class WORKSPACE,ENVELOPE,RUNNER proposed
    class EXISTING implementation
    classDef implementation fill:#115e59,stroke:#5eead4,color:#ffffff,stroke-width:2px
    classDef evidence fill:#1e3a8a,stroke:#60a5fa,color:#ffffff,stroke-width:2px
    classDef proposed fill:#581c87,stroke:#d8b4fe,color:#ffffff,stroke-width:2px
    linkStyle default stroke:#94a3b8,stroke-width:2px
```

The persistent workspace materializes the existing Viper registry/run context
and canonical promotion evidence off the GPU. The envelope is orchestration
metadata only. It must not repeat file
membership, hashes, provider receipts or discovery records already owned by
`CopyRequest`, `RevisionManifest`, `SnapshotCopy`, `PublicationJournal` and
`StorageRegistry`.

## Integrated DAG

```mermaid
flowchart LR
    USER["vp save / vp release"]
    VPSAVE["VP lifecycle<br/>save_one · save_before_release"]
    VSAVE["Viper save<br/>existing admission + worker"]
    GCS[("Verified regional GCS backing")]
    JOB["Persistent Viper continuation (proposed)<br/>portable request + existing durable state"]
    RECONCILER["Regional reconciler (proposed)<br/>lease/fence + disposable CPU"]
    CONTROLLER["Regional CPU execution (proposed)<br/>existing copy_graphs payload"]
    HF[("Public HF dataset<br/>exact pinned commit")]
    REGISTRY[("Existing registry + discovery<br/>verified SnapshotCopy")]
    CLEAN["Existing cleanup authority<br/>retention + publication worker"]
    RESTORE["Existing ArtifactStore / RunFetcher<br/>pinned verified restore"]

    USER -->|"one entrypoint"| VPSAVE
    VPSAVE -->|"launch-recorded target"| VSAVE
    VSAVE -->|"publish · verify"| GCS
    GCS -->|"final inventory seal/admit"| JOB
    JOB -->|"durable acceptance permits VM release"| RECONCILER
    RECONCILER -->|"mount workspace"| CONTROLLER
    CONTROLLER -->|"PublicationJournal · HuggingFaceProvider"| HF
    HF -->|"full byte verification"| REGISTRY
    REGISTRY -->|"all-target proof"| CLEAN
    REGISTRY -->|"pinned reference"| RESTORE

    class USER actor
    class VPSAVE,VSAVE,CONTROLLER,CLEAN,RESTORE implementation
    class GCS,HF,REGISTRY evidence
    class JOB,RECONCILER proposed
    classDef actor fill:#713f12,stroke:#fbbf24,color:#ffffff,stroke-width:2px
    classDef implementation fill:#115e59,stroke:#5eead4,color:#ffffff,stroke-width:2px
    classDef evidence fill:#1e3a8a,stroke:#60a5fa,color:#ffffff,stroke-width:2px
    classDef proposed fill:#581c87,stroke:#d8b4fe,color:#ffffff,stroke-width:2px
    linkStyle default stroke:#94a3b8,stroke-width:2px
```

## Exact delta

| Surface | Current | Proposed | Effect |
| --- | --- | --- | --- |
| VP entrypoint | Manual and automatic paths share `save_project`; release rejects incomplete saves. | After its final selected inventory, VP calls one Viper atomic seal/admit operation. | The GPU can terminate without a check-to-delete race or claiming HF completion. |
| Copy execution | `cloud.publish(..., hosts=...)` runs `_promotion_worker` as a foreground child rooted in the workspace. | Make canonical `CopyRequest` portable or durably materialize its required workspace; a reconciled regional CPU invokes the same `copy_graphs()` payload. | Continuation survives source-VM deletion without a second request format. |
| New persisted state | Promotion journal/results and `repository_root` are local. | Existing state writes directly to one exclusive durable POSIX volume; one final commit marker admits the semantic publication key. | Avoids a new multi-file workspace-copy transaction. |
| HF visibility | `HuggingFaceProvider.create_repo()` does not require an explicit public flag. | Allowlisted owner, dataset type, explicit public visibility and full eligibility closure are checked before any provider call. | Prevents irreversible disclosure to an ambiguous target. |
| Publication evidence | Existing `progress.json`, `verified.json`, `result.json`, `SnapshotCopy` and discovery records. | Retained unchanged and authoritative. | No second receipt or manifest. |
| Cleanup | Current retention handles local managed payloads, not remote GCS deletion. | Extend the same Viper eligibility authority and provider with owned exact-generation deletion and cross-job pins; controller never deletes. | No duplicate cleanup owner or unsafe bucket/prefix deletion. |
| Migration | Foreground cross-host publication exists per selected graph. | Batch planner submits the same canonical request through the managed runner, then performs canary, cold restore, cutover and delayed source retirement. | One-time migration reuses production behavior. |

## Path dispositions

| Path or symbol | Disposition |
| --- | --- |
| `src/viper/_workspace_save.py::save_workspace` | Retain as Viper save authority; extend only its result/continuation handoff as required. |
| `src/viper/_offload.py::{Operation,PublicationJob,start_publication_worker}` | Retain as artifact admission and publication authority. |
| `src/viper/execution/_promotion.py::CopyRequest` | Retain as canonical; version it portably so identity binds durable source metadata rather than an execution-local root, or durably materialize the identical required path. |
| `src/viper/execution/_promotion_worker.py::copy_graphs` | Retain as the only GCS-to-HF payload. |
| `src/viper/execution/_promotion_journal.py::PublicationJournal` | Retain as interrupted-copy journal and copy-proof writer. |
| `src/viper/huggingface.py::HuggingFaceProvider` | Retain as the only HF uploader/verifier; make public dataset intent explicit. |
| `src/viper/_storage_registry.py::StorageRegistry` | Retain as the only inventory/backing authority. |
| `src/viper/retention.py`, `StorageRegistry`, GCS provider and `_offload_worker.py` | Extend the same eligibility authority with cloud custody, cross-job pins and conditional exact-generation delete. |
| `vp/lifecycle.py::{save,save_one,save_before_release,manage}` | Extend release gating to require durable continuation acceptance after GCS verification. |
| `vp/preempt.py::{save_project,publications,save_viper}` | Extend the existing bridge; do not add a second VP save path. |
| Durable Viper volume, reconciler and lease executor | Planned addition; volume persists existing state with local filesystem semantics; envelope/compute own orchestration only. |

## Invariants

- **Preserved:** immutable scientific references, exact source inventories,
  byte-count/SHA-256 verification, pinned destinations, recovery archives,
  publication retries, discovery and local retention rules.
- **Strengthened:** `vp release` requires both verified regional durability and
  durable off-machine continuation acceptance.
- **Introduced:** repository-scoped serialization plus provider preconditions or
  confirmed predecessor death handles stale claimants; lease fencing alone does
  not claim to cancel an in-flight HF API call.
- **Preserved:** HF completion is reported only from existing exact-copy
  verification; enqueue or controller acceptance never masquerades as
  publication.
- **Preserved:** VP recovery archives and Git state remain private recovery
  records and are excluded from public HF publication.

## Migration prelude

1. Inventory every object generation in selected projects/buckets and all
   authoritative Viper registries. Verified-import eligible unregistered public
   scientific data or record an explicit exclusion; never infer membership.
2. Produce a dry-run mapping to allowlisted public HF dataset owners/repos,
   with timestamped GCP locations, SKUs/rates, assumptions and a cost range.
3. Validate public-data policy before the first HF API write. The approved
   scope is registered scientific data; it does not include source archives,
   credentials, logs or arbitrary workspace directories.
4. Submit a canary batch through the same managed `CopyRequest` runner used by
   ongoing saves. Verify the resulting existing `SnapshotCopy`, discovery data,
   `verified.json` and `result.json`.
5. Restore the canary into a clean workspace using the existing
   `ArtifactStore`/`RunFetcher`; compare exact inventories and bytes.
6. Migrate remaining registered graphs in bounded batches. Repacking is a new
   artifact transformation and cannot be described as an exact copy.
7. Predeclare the parity window by duration or run count. Require every selected
   graph's full byte/inventory restore, zero mismatches and zero required GCS
   reads before selecting pinned HF backing.
8. Retire only separately adjudicated Viper-owned exact generations through the
   extended retention authority. Preserve siblings, legacy/external origins and
   original serialized identities; never delete a bucket/prefix.

## Verdict

Implement as an amendment to the existing Cloud Offload authority. The system
already owns exact GCS/HF publication, verification, retry, discovery and
restoration. The amendment adds portable durable continuation, reconciliation,
public-target/credential enforcement and remote exact-generation cleanup as
extensions of those owners—not duplicate implementations.
