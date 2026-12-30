"""Plan a one-time exact graph migration and verify cold public-dataset recovery."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import UTC, datetime
from decimal import Decimal
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal
from urllib.parse import quote

from pydantic import AwareDatetime, Field

from ._cloud import (
    HuggingFaceRepository,
    SnapshotCopy,
    SnapshotInventory,
    ViperCloudDestination,
    gcs_file_key,
    manifest_revision,
)
from ._deferred import gcs
from ._discovery import terminal_type
from ._git_proof import GIT_PROOF_PREFIX, proof_member_path
from ._graph import PromotionInventory, RunGraphReader
from ._hf_publication import check_inventory, check_target
from ._offload import terminals
from ._schema import SHA256, NonEmptyStr, ProtocolModel
from ._source import RunFetcher
from ._storage_registry import StorageRegistry
from .cloud import PublicationTarget, ViperCloud
from .execution._promotion import CopyRequest
from .execution._promotion_journal import PublicationJournal
from .execution._promotion_worker import copy_graphs, publication_id
from .huggingface import HuggingFaceProvider
from .references import (
    GcsStageResultSnapshotRef,
    GitFileRef,
    HuggingFaceStageResultSnapshotRef,
    ResolvedFileRef,
    RunFile,
    SnapshotFileRef,
    StageResultSnapshotRef,
    StorageRef,
    resolve_snapshot_file_ref,
    snapshot_for,
)
from .repository import resolve_path
from .serialization import document_digest
from .storage import ArtifactStore, TransferLimits, import_publication_copies


class Rate(ProtocolModel):
    """Supply dated, location-specific USD bounds including request overhead."""

    as_of: AwareDatetime
    citation: str = Field(pattern=r"^https://cloud\.google\.com/[^\s]+$")
    sku: NonEmptyStr
    assumptions: NonEmptyStr
    low_per_gib: Decimal = Field(ge=0)
    high_per_gib: Decimal = Field(gt=0)
    high_per_object: Decimal = Field(ge=0)


class Generation(ProtocolModel):
    """One physical object version, including noncurrent and deleted versions."""

    project: NonEmptyStr
    bucket: NonEmptyStr
    location: NonEmptyStr
    name: NonEmptyStr
    generation: int = Field(gt=0, strict=True)
    size: int = Field(ge=0, strict=True)
    state: Literal["live", "noncurrent", "soft-deleted"]

    @property
    def address(self) -> str:
        """Name an exclusion without granting authority over a future replacement."""
        return f"gs://{self.bucket}/{self.name}#{self.generation}"


class Scope(ProtocolModel):
    """Specify the reviewed boundaries and parity window before any copy."""

    projects: dict[str, tuple[str, ...]] = Field(min_length=1)
    workspaces: tuple[Path, ...] = Field(min_length=1)
    public_runs: tuple[RunFile, ...] = Field(min_length=1)
    exclusions: dict[str, NonEmptyStr]
    repository: HuggingFaceRepository
    destination: ViperCloudDestination
    rates: dict[str, Rate]
    parity_runs: int = Field(gt=0, strict=True)
    limits: TransferLimits


class Graph(ProtocolModel):
    """Bind one bounded publication to its exact registered snapshots."""

    request: CopyRequest
    snapshots: tuple[SnapshotInventory, ...]


class Plan(ProtocolModel):
    """Report every generation, its disposition and the bounded transfer estimate."""

    created: AwareDatetime
    scope: Scope
    graphs: tuple[Graph, ...]
    generations: tuple[Generation, ...]
    excluded: dict[str, str]
    objects: int
    bytes: int
    usd_low: Decimal
    usd_high: Decimal


class ParityRun(ProtocolModel):
    """Record one completed cold replay against a pinned graph."""

    run_id: NonEmptyStr
    rollout: SHA256
    observed: AwareDatetime
    zone: NonEmptyStr
    mapping: SHA256


class Rollout(ProtocolModel):
    """Identify all pinned copies after the last successful cold verification."""

    plan_digest: SHA256
    completed: AwareDatetime
    mappings: tuple[SHA256, ...]


def _approve(scope: Scope) -> None:
    host = scope.repository
    check_target(host.repository, host.repo_type, os.environ.get("VIPER_HF_REPOSITORY"))


def inventory(
    client: Any, projects: dict[str, tuple[str, ...]]
) -> tuple[Generation, ...]:
    """List each selected bucket through its project, without a prefix filter."""
    rows: dict[str, Generation] = {}
    seen: set[str] = set()
    for project, names in projects.items():
        if (
            not project
            or not names
            or len(set(names)) != len(names)
            or seen.intersection(names)
        ):
            raise ValueError("missing or ambiguous bucket scope")
        buckets = {
            b.name: b for b in client.list_buckets(project=project) if b.name in names
        }
        if set(buckets) != set(names):
            raise ValueError("incomplete project bucket listing")
        seen.update(names)
        for name, bucket in buckets.items():
            live = {item.name: int(item.generation) for item in bucket.list_blobs()}
            for deleted in (False, True):
                if (
                    deleted
                    and bucket.soft_delete_policy.retention_duration_seconds == 0
                ):
                    continue
                flags = {"soft_deleted": True} if deleted else {"versions": True}
                for item in bucket.list_blobs(**flags):
                    version = int(item.generation)
                    current = not deleted and live.get(item.name) == version
                    if current:
                        del live[item.name]
                    row = Generation(
                        project=project,
                        bucket=name,
                        location=bucket.location,
                        name=(
                            "redacted-" + hashlib.sha256(item.name.encode()).hexdigest()
                            if _SECRET.search(item.name)
                            else item.name
                        ),
                        generation=version,
                        size=item.size,
                        state="soft-deleted"
                        if deleted
                        else "live"
                        if current
                        else "noncurrent",
                    )
                    if row.address in rows:
                        raise ValueError("duplicate generation")
                    rows[row.address] = row
            if live:
                raise ValueError("inconsistent live generation listing")
    return tuple(rows[key] for key in sorted(rows))


_SECRET = re.compile(r"(?:signature|credential|token)=|https?://", re.I)
_PRIVATE = re.compile(
    r"(^|/)(?:vp/recovery|\.git|\.ssh|\.aws|\.config|\.env(?:\.[^/]*)?|"
    r"logs?|tmp|temp|journals?|credentials?(?:\.json)?|secrets?|redacted-[0-9a-f]{64}|"
    r"\.viper/(?:publications|promotion|cache|store))"
    r"(/|$)|\.(?:log|pem|key|tmp)$|(?:signature|credential|token)=|https?://",
    re.I,
)


class _LocalReader(RunFetcher):
    """Traverse only registry inventories and locally authenticated document bytes."""

    def snapshot_files(
        self, snapshot: StageResultSnapshotRef
    ) -> tuple[SnapshotFileRef, ...]:
        """Disallow discovery or fallback to a producer checkout."""
        record = self.store.registry.snapshot(snapshot)
        if record is None:
            raise ValueError("unregistered graph snapshot")
        files = record.inventory.source_files
        check_inventory(files)
        if any(_PRIVATE.search(file.path) for file in files):
            raise ValueError("private member in selected graph")
        return files

    def read(self, reference: ResolvedFileRef) -> bytes:
        """Never fetch a missing document during preflight or restore verification."""
        return self.store.read_local(reference)[0]

    def __call__(self, location: StorageRef) -> bytes:
        """Require locally verified Git membership for plan companions."""
        if not isinstance(location, GitFileRef):
            raise ValueError("unexpected graph companion")
        proof = self.store.registry.git_file_proof(location)
        if proof is None:
            raise ValueError("missing Git membership")
        return self.read(proof.reference)


def _graph(root: Path, request: CopyRequest) -> tuple[SnapshotInventory, ...]:
    store = ArtifactStore(root, allow_foreign_local=False)
    with _LocalReader(root, store, "") as fetcher:
        reader = RunGraphReader(fetcher=fetcher)
        order = reader.discover_inventory(request.inventory)
        snapshots = [
            SnapshotInventory(source=s, source_files=fetcher.snapshot_files(s))
            for s in order
        ]
        required = set()
        registered = None
        for location in reader.source_files:
            if not isinstance(location, GitFileRef):
                continue
            proof = store.registry.git_file_proof(location)
            if proof is None or _PRIVATE.search(location.path):
                raise ValueError("missing or private Git source")
            member = proof_member_path(proof.reference)
            required.add(member)
            if registered is None:
                registered = store.registry.inventories()
            matches = [
                item
                for item in registered
                if any(file.path == member for file in item.source_files)
                and proof.reference.snapshot_member() in item.source_files
            ]
            if len(matches) != 1:
                raise ValueError("missing or ambiguous registered Git proof")
            if matches[0] not in snapshots:
                snapshots.append(matches[0])
        for item in snapshots:
            check_inventory(item.source_files)
            if any(
                _PRIVATE.search(m.path)
                or (m.path.startswith(GIT_PROOF_PREFIX) and m.path not in required)
                for m in item.source_files
            ):
                raise ValueError("unrelated private graph member")
    return tuple(sorted(snapshots, key=document_digest))


def _graphs(scope: Scope) -> tuple[Graph, ...]:
    approved = {document_digest(run): run for run in scope.public_runs}
    selected: dict[str, Graph] = {}
    for root in sorted(set(scope.workspaces)):
        registry = StorageRegistry(root, observation_only=True)
        registered = {item.source: item for item in registry.inventories()}
        if not registered or not root.is_absolute():
            raise ValueError("missing authoritative workspace")
        # Verified imports may have a registered terminal but no local workflow.
        candidates = {document_digest(run): run for run in terminals(root)}
        for item in registered.values():
            for member in item.source_files:
                model = terminal_type(member.path)
                if model is not None:
                    ref = model.from_file(
                        resolve_snapshot_file_ref(item.source, member)
                    )
                    candidates[document_digest(ref)] = ref
        for key, run in candidates.items():
            if key not in approved:
                if not scope.exclusions.get(key, "").strip():
                    raise ValueError("unadjudicated workspace terminal")
                continue
            if key in scope.exclusions:
                raise ValueError("excluded public root")
            item = registered.get(snapshot_for(run.stored_at))
            if item is None or run.snapshot_member() not in item.source_files:
                raise ValueError("unregistered public root")
            request = CopyRequest(
                repository_root=root,
                hosts=(scope.repository,),
                inventory=PromotionInventory(roots=(approved[key],), required_files={}),
                destination=scope.destination,
                limits=scope.limits,
            )
            graph = Graph(request=request, snapshots=_graph(root, request))
            if selected.setdefault(key, graph).snapshots != graph.snapshots:
                raise ValueError("conflicting authoritative inventories")
    if selected.keys() != approved.keys():
        raise ValueError("unregistered public root")
    return tuple(selected[key] for key in sorted(selected))


def _objects(graphs: tuple[Graph, ...]) -> dict[tuple[str, str], int | None]:
    objects: dict[tuple[str, str], int | None] = {}
    for graph in graphs:
        registry = StorageRegistry(graph.request.repository_root, observation_only=True)
        for item in graph.snapshots:
            source = item.source
            if not isinstance(source, GcsStageResultSnapshotRef):
                matches = {
                    copy.published
                    for copy in registry.backings(source)
                    if copy.source_files == item.source_files
                    and isinstance(copy.published, GcsStageResultSnapshotRef)
                }
                if len(matches) != 1:
                    raise ValueError("expected one registered GCS backing")
                source = matches.pop()
            if source.revision != manifest_revision(item.source_files):
                raise ValueError("GCS revision differs from registered membership")
            prefix = f"{source.prefix}/{source.owner}/{source.workspace}"
            objects[source.bucket, f"{prefix}/{source.revision}/manifest.json"] = None
            for member in item.source_files:
                key = gcs_file_key(
                    source.prefix, source.owner, source.workspace, member.sha256
                )
                if (
                    objects.setdefault((source.bucket, key), member.bytes)
                    != member.bytes
                ):
                    raise ValueError("conflicting physical object size")
    return objects


def plan(client: Any, scope: Scope) -> Plan:
    """Freeze public graphs and all physical generations without provider writes."""
    scope = Scope.model_validate(scope.model_dump())
    _approve(scope)
    graphs = _graphs(scope)
    if (
        len({g.request.inventory.roots[0].stored_at.path for g in graphs})
        < scope.parity_runs
    ):
        raise ValueError("insufficient distinct registered runs for parity")
    required = _objects(graphs)
    rows = inventory(client, scope.projects)
    excluded = dict(scope.exclusions)
    count = size = 0
    low = high = Decimal(0)
    now = datetime.now(UTC)
    for row in rows:
        key = (row.bucket, row.name)
        if row.state != "live" or _PRIVATE.search(row.name):
            excluded[row.address] = row.state if row.state != "live" else "private"
        elif key not in required:
            if not excluded.get(row.address, "").strip():
                raise ValueError(
                    "unregistered object needs import or explicit exclusion"
                )
        else:
            expected = required.pop(key)
            if row.address in excluded or (
                expected is not None and row.size != expected
            ):
                raise ValueError("excluded or inconsistent registered generation")
            rate = scope.rates.get(row.location)
            if not rate or rate.as_of > now or rate.high_per_gib < rate.low_per_gib:
                raise ValueError("missing or invalid location rate")
            count += 1
            size += row.size
            gib = Decimal(row.size) / (1 << 30)
            low += gib * rate.low_per_gib
            high += gib * rate.high_per_gib + rate.high_per_object
    if required:
        raise ValueError("missing live registered GCS generation")
    return Plan(
        created=now,
        scope=scope,
        graphs=graphs,
        generations=rows,
        excluded=excluded,
        objects=count,
        bytes=size,
        usd_low=low,
        usd_high=high,
    )


def _public_cloud(graph: Graph) -> ViperCloud:
    """Require an existing managed public dataset even on a journal hit."""
    (host,) = graph.request.hosts
    cloud = ViperCloud(graph.request.repository_root, host)
    provider = cloud.provider
    if (
        not isinstance(host, HuggingFaceRepository)
        or not isinstance(provider, HuggingFaceProvider)
        or provider._approved != host.repository
    ):
        raise ValueError("migration requires a managed public target")
    provider._head()  # Read-only visibility and owner check, without repo creation.
    return cloud


def _published(
    graph: Graph, result: dict, cloud: ViperCloud
) -> tuple[tuple[SnapshotCopy, ...], str]:
    """Bind worker success to the precise immutable journal and registered proofs."""
    request = graph.request
    operation = publication_id(request)
    (host,) = request.hosts
    (report,) = result["publications"]
    if (
        result["operation_sha256"] != operation
        or report["operation_sha256"] != operation
        or report["passed"] is not True
        or report["host"] != host.model_dump(mode="json")
        or report["inventory_sha256"] != document_digest(request.inventory)
        or report["source_roots"] != request.inventory.model_dump(mode="json")["roots"]
    ):
        raise ValueError("incomplete or mismatched migration publication")
    root = request.repository_root
    path = resolve_path(
        root,
        f".viper/promotion/{operation}/{document_digest(host)}/progress.json",
        operation="read",
    )
    with PublicationJournal(path, operation, cloud, request.destination) as journal:
        digest = document_digest(journal.progress)
        copies = journal.progress.copies
        if digest != report["mapping_sha256"] or copies.keys() != {
            document_digest(item.source) for item in graph.snapshots
        }:
            raise ValueError("migration journal differs from frozen graph")
        registry = StorageRegistry(root)
        for item in graph.snapshots:
            copy = copies[document_digest(item.source)]
            if (
                copy.source_files != item.source_files
                or copy.source != item.source
                or not isinstance(copy.published, HuggingFaceStageResultSnapshotRef)
                or ViperCloud._repository_for(copy.published) != host
                or copy.expected.owner != request.destination.owner
                or copy.expected.workspace != request.destination.workspace
                or copy not in registry.backings(item.source)
            ):
                raise ValueError("missing pinned HF backing")
        (run,) = request.inventory.roots
        destination = copies[document_digest(snapshot_for(run.stored_at))].published
        (published,) = report["destination_roots"]
        restored = RunFile.model_validate(published)
        if (
            snapshot_for(restored.stored_at) != destination
            or restored.snapshot_member() != run.snapshot_member()
        ):
            raise ValueError("published run identity changed")
        return tuple(copies.values()), digest


def _asia_zone() -> str:
    """Observe the executing VM directly, without a supplied region or proxy."""
    connection = HTTPConnection("169.254.169.254", timeout=5)
    try:
        connection.request(
            "GET",
            "/computeMetadata/v1/instance/zone",
            headers={"Metadata-Flavor": "Google"},
        )
        response = connection.getresponse()
        if response.status != 200 or response.getheader("Metadata-Flavor") != "Google":
            raise ValueError("missing GCE placement evidence")
        value = response.read(256).decode("ascii")
    finally:
        connection.close()
    match = re.fullmatch(
        r"projects/[0-9]+/zones/(asia-(?:east|northeast|south|southeast)[1-9][0-9]*-[a-z])",
        value,
    )
    if not match:
        raise ValueError("cold recovery requires an Asia GCE zone")
    return match[1]


def _recovery_host(frozen: Plan) -> str:
    """Require an explicit object-read denial for the attached restore identity.

    The separate inventory client may list generations. Never pass that client
    to recovery or treat a missing object, transport error or 401 as denial.
    """
    zone = _asia_zone()
    with gcs.attached_session() as session:
        session.trust_env = False
        for row in frozen.generations:
            if row.address in frozen.excluded:
                continue
            url = (
                "https://storage.googleapis.com/storage/v1/b/"
                f"{quote(row.bucket, safe='')}/o/{quote(row.name, safe='')}"
            )
            response = session.get(
                url,
                params={"generation": str(row.generation), "fields": "generation"},
                allow_redirects=False,
                timeout=20,
            )
            if response.status_code != 403:
                raise ValueError("GCS object read denial required for cold recovery")
            error = response.json()["error"]
            if (
                error["code"] != 403
                or "storage.objects.get" not in error["message"]
                or not any(e["reason"] == "forbidden" for e in error["errors"])
            ):
                raise ValueError("unconfirmed GCS object read denial")
    return zone


def _restore(graph: Graph, copies: tuple[SnapshotCopy, ...], root: Path) -> None:
    """Import only the pinned HF copies, then traverse original addresses locally."""
    root.mkdir(parents=True, exist_ok=False)
    request = graph.request
    target = PublicationTarget(
        repository=request.hosts[0], destination=request.destination
    )

    def cold(cloud: ViperCloud) -> None:
        provider = cloud.provider
        if (
            not isinstance(provider, HuggingFaceProvider)
            or not isinstance(target.repository, HuggingFaceRepository)
            or provider._approved != target.repository.repository
        ):
            raise ValueError("cold recovery requires the approved HF provider")
        provider.configure_fetch(cache_dir=root / ".hub", stream=True)

    import_publication_copies(copies, root=root, targets=(target,), prepare_cloud=cold)

    if _graph(root, request) != graph.snapshots:
        raise ValueError("cold restore differs from frozen graph")


def _recheck(client: Any, frozen: Plan) -> None:
    current = plan(client, frozen.scope)
    if current.model_copy(update={"created": frozen.created}) != frozen:
        raise ValueError("frozen inventory changed")


def migrate(
    client: Any,
    frozen: Plan,
    *,
    approved_digest: SHA256,
    restore_root: Path,
) -> Rollout:
    """Copy one graph at a time, requiring cold canary success before bulk work."""
    if document_digest(frozen) != approved_digest:
        raise ValueError("migration plan was not approved")
    if restore_root.exists() or restore_root.is_symlink():
        raise ValueError("expected a new clean recovery workspace")
    _recheck(client, frozen)
    _recovery_host(frozen)
    mappings = []
    for graph in frozen.graphs:
        _approve(frozen.scope)
        cloud = _public_cloud(graph)
        result = copy_graphs(graph.request)
        copies, digest = _published(graph, result, cloud)
        _restore(graph, copies, restore_root / publication_id(graph.request))
        mappings.append(digest)
    _recheck(client, frozen)
    return Rollout(
        plan_digest=approved_digest,
        completed=datetime.now(UTC),
        mappings=tuple(mappings),
    )


def check_cutover(
    client: Any,
    frozen: Plan,
    rollout: Rollout,
) -> tuple[ParityRun, ...]:
    """Replay the entire approved run set after rollout, returning measured evidence.

    Count distinct registered runs, never caller reports or repeated restores of
    the same run. Any failed replay invalidates this whole window.
    """
    if (
        rollout.plan_digest != document_digest(frozen)
        or not frozen.created <= rollout.completed <= datetime.now(UTC)
        or len(rollout.mappings) != len(frozen.graphs)
    ):
        raise ValueError("incomplete or divergent migration parity")
    identity = document_digest(rollout)
    observations = []
    _recheck(client, frozen)
    zone = _recovery_host(frozen)
    for graph, mapping in zip(frozen.graphs, rollout.mappings, strict=True):
        request = graph.request
        # A source-side verify_only replay may fetch GCS. Check the pinned
        # destination and its journal without consulting original payloads.
        path = resolve_path(
            request.repository_root,
            f".viper/promotion/{publication_id(request)}/result.json",
            operation="read",
        )
        cloud = _public_cloud(graph)
        copies, current = _published(graph, json.loads(path.read_bytes()), cloud)
        if current != mapping:
            raise ValueError("publication changed during parity")
        with TemporaryDirectory() as directory:
            _restore(graph, copies, Path(directory).resolve() / "cold")
        observations.append(
            ParityRun(
                run_id=request.inventory.roots[0].stored_at.path,
                rollout=identity,
                observed=datetime.now(UTC),
                zone=zone,
                mapping=current,
            )
        )
    if (
        len({item.run_id for item in observations}) < frozen.scope.parity_runs
        or _recovery_host(frozen) != zone
    ):
        raise ValueError("incomplete or relocated parity window")
    _recheck(client, frozen)
    return tuple(observations)
