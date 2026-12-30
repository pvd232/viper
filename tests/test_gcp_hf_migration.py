"""Exercise generation selection, bounded exact copies and cutover without cloud I/O."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock, Mock

import pytest
from huggingface_hub.utils import httpx

from tests.fixtures import MemoryHub
from viper import _gcp_hf_migration as migration
from viper import _graph, _offload, huggingface
from viper import _hf_publication as auth
from viper._cloud import (
    HuggingFaceRepository,
    RevisionManifest,
    SnapshotCopy,
    ViperCloudDestination,
    ViperCloudError,
    gcs_file_key,
    manifest_revision,
)
from viper._storage_registry import StorageRegistry
from viper.cloud import ViperCloud
from viper.execution._promotion import VerificationSession
from viper.execution._promotion_worker import publication_id
from viper.references import (
    GcsStageResultSnapshotRef,
    HuggingFaceStageResultSnapshotRef,
    RunFile,
    snapshot_for,
)
from viper.serialization import document_digest
from viper.storage import ArtifactStore, TransferLimits, workflow


class _Bucket:
    name = "source"
    location = "ASIA-EAST1"
    soft_delete_policy = SimpleNamespace(retention_duration_seconds=3600)

    def __init__(self):
        self.live = {"vp/recovery/key": 8, "unknown": 1}

    def list_blobs(self, *, versions=False, soft_deleted=False):
        if soft_deleted:
            return [SimpleNamespace(name="deleted", generation=3, size=1)]
        result = [
            SimpleNamespace(name=name, generation=2, size=size)
            for name, size in self.live.items()
        ]
        if versions:
            result.append(SimpleNamespace(name="unknown", generation=1, size=9))
        return result


class _Hub(MemoryHub):
    private = False

    def repo_info(self, *args, **kwargs):
        """Supply the managed provider's independent public visibility checks."""
        return SimpleNamespace(
            id="owner/public",
            author="owner",
            private=self.private,
            sha=self.head,
            siblings=[SimpleNamespace(rfilename=p) for p in self.commits[self.head]],
        )


@pytest.fixture
def case(tmp_path, monkeypatch):
    """Exercise the graph walker with a minimal terminal schema."""
    metadata = Mock()
    metadata.status = 200
    metadata.getheader.return_value = "Google"
    metadata.read.return_value = b"projects/123/zones/asia-east1-b"
    connection = Mock()
    connection.getresponse.return_value = metadata
    monkeypatch.setattr(migration, "HTTPConnection", Mock(return_value=connection))
    observer = MagicMock()
    denied = observer.get.return_value
    denied.status_code = 403
    denied.json.return_value = {
        "error": {
            "code": 403,
            "message": "Permission storage.objects.get denied",
            "errors": [{"reason": "forbidden"}],
        }
    }
    observer.__enter__.return_value = observer
    monkeypatch.setattr(migration.gcs, "attached_session", lambda: observer)
    root = tmp_path / "authority"
    root.mkdir()
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version=2\n[storage]\ndestination="local"\n'
    )
    monkeypatch.setenv("VIPER_HF_REPOSITORY", "owner/public")
    monkeypatch.setattr(_offload, "start_publication_worker", lambda root: None)
    monkeypatch.setattr(
        _graph, "RunResult", SimpleNamespace(model_validate=lambda value: value)
    )
    monkeypatch.setattr(VerificationSession, "verify_run_reference", lambda *args: None)
    bucket = _Bucket()
    store = ArtifactStore(root)
    runs = []
    for index in (1, 2):
        with workflow(root, targets=()) as session:
            path = f"experiments/demo/runs/train/{index:026}/resolved.yaml"
            refs = store.resolved_files(
                {path: f'{{"index":{index}}}'.encode(), "payload": b"shared"}
            )
            run = RunFile.from_file(next(r for r in refs if r.stored_at.path == path))
            session.record_terminal(run)
            runs.append(run)
    for item in store.registry.inventories():
        files = item.source_files
        revision = manifest_revision(files)
        snapshot = GcsStageResultSnapshotRef(
            bucket=bucket.name,
            prefix="p",
            owner="owner",
            workspace="models",
            revision=revision,
        )
        copy = SnapshotCopy(
            source=item.source,
            source_files=files,
            expected=RevisionManifest(
                owner="owner", workspace="models", revision=revision, files=files
            ),
            previous_head=None,
            published=snapshot,
            dependencies_sha256="0" * 64,
        )
        store.registry.persist_backing(copy, f".viper/proofs/{revision}.json")
        for file in files:
            bucket.live[gcs_file_key("p", "owner", "models", file.sha256)] = file.bytes
        bucket.live[f"p/owner/models/{revision}/manifest.json"] = 100
    rate = migration.Rate(
        as_of=datetime.now(UTC),
        citation="https://cloud.google.com/storage/pricing",
        sku="synthetic transfer SKU",
        assumptions="fixture rates only, single transfer",
        low_per_gib=Decimal("0.1"),
        high_per_gib=Decimal("0.2"),
        high_per_object=Decimal("0.01"),
    )
    scope = migration.Scope(
        projects={"project": ("source",)},
        workspaces=(root, root),
        public_runs=(*runs, runs[0]),
        exclusions={"gs://source/unknown#2": "outside the public graph"},
        repository=HuggingFaceRepository(
            repository="owner/public", repo_type="dataset"
        ),
        destination=ViperCloudDestination(owner="owner", workspace="models"),
        rates={bucket.location: rate},
        parity_runs=2,
        limits=TransferLimits(
            staging_bytes=2_000_000, cache_bytes=1_000_000, connections=1
        ),
    )
    client = Mock()
    client.list_buckets.return_value = [bucket]
    hub = _Hub(tmp_path / "hub")

    def provider(self, repository):
        assert repository == scope.repository, "GCS access forbidden"
        return huggingface.HuggingFaceProvider(
            self.root,
            "owner/public",
            "dataset",
            api=cast(Any, hub),
            token="fake",
            approved_repository="owner/public",
        )

    monkeypatch.setattr(ViperCloud, "_create_provider", provider)
    monkeypatch.setattr(
        huggingface.HuggingFaceProvider,
        "_download",
        lambda self, loc: hub.download(loc),
    )
    monkeypatch.setattr(
        huggingface, "_configure_transfer_network", lambda connections: None
    )
    with httpx.Client(transport=httpx.MockTransport(hub.response)) as http:
        monkeypatch.setattr(huggingface, "get_session", lambda: http)
        yield SimpleNamespace(
            client=client,
            scope=scope,
            hub=hub,
            bucket=bucket,
            root=root,
            metadata=metadata,
            observer=observer,
        )


def test_plan(case, tmp_path: Path):
    """Deduplicate graph roots and physical generations independently of budgets."""
    plan = migration.plan(case.client, case.scope)
    assert len(plan.graphs) == 2 and plan.objects == 5
    assert plan.bytes == sum(case.bucket.live.values()) - 9
    assert len(plan.generations) == 9 and len(plan.excluded) == 4
    assert plan.created.tzinfo and 0 < plan.usd_low < plan.usd_high
    assert plan.excluded["gs://source/unknown#1"] == "noncurrent"
    assert plan.excluded["gs://source/deleted#3"] == "soft-deleted"
    assert plan.excluded["gs://source/vp/recovery/key#2"] == "private"
    assert migration.Plan.model_validate_json(plan.model_dump_json()) == plan
    request = plan.graphs[0].request
    trusted = request.model_copy(
        update={"trusted_source_repositories": frozenset(["a", "b"])}
    )
    moved = trusted.model_copy(
        update={
            "repository_root": tmp_path,
            "limits": TransferLimits(staging_bytes=10, cache_bytes=8, connections=3),
            "trusted_source_repositories": frozenset(["b", "a"]),
        }
    )
    assert publication_id(moved) == publication_id(trusted)
    assert publication_id(moved) != publication_id(request)
    assert publication_id(request) != publication_id(plan.graphs[1].request)
    assert case.hub.head == "0" * 40


@pytest.mark.parametrize(
    "fault", ["model", "owner", "unknown", "missing", "root", "rates", "workspace"]
)
def test_plan_rejects(case, fault):
    """Fail before touching any publication provider or unregistered sibling."""
    scope = case.scope
    if fault in ("model", "owner"):
        host = HuggingFaceRepository(
            repository="other/data" if fault == "owner" else "owner/public",
            repo_type="model" if fault == "model" else "dataset",
        )
        scope = scope.model_copy(update={"repository": host})
    elif fault == "unknown":
        scope = scope.model_copy(update={"exclusions": {}})
    elif fault == "missing":
        case.bucket.live.pop(
            next(name for name in case.bucket.live if "/blobs/" in name)
        )
    elif fault == "root":
        bad = scope.public_runs[0].model_copy(update={"sha256": "0" * 64})
        scope = scope.model_copy(update={"public_runs": (*scope.public_runs, bad)})
    elif fault == "rates":
        scope = scope.model_copy(update={"rates": {}})
    else:
        scope = scope.model_copy(update={"workspaces": (case.root.parent,)})
    with pytest.raises((ValueError, ViperCloudError)):
        migration.plan(case.client, scope)
    assert case.hub.head == "0" * 40


def _migrate(case, plan, root):
    return migration.migrate(
        case.client,
        plan,
        approved_digest=document_digest(plan),
        restore_root=root,
    )


def test_restore(case, tmp_path):
    """Use real copy journals and HF verification with in-memory Hub responses."""
    frozen = migration.plan(case.client, case.scope)
    cold = tmp_path / "asia"
    rollout = _migrate(case, frozen, cold)
    assert len(rollout.mappings) == 2
    for graph in frozen.graphs:
        root = cold / publication_id(graph.request)
        store = ArtifactStore(root, allow_foreign_local=False)
        (run,) = graph.request.inventory.roots
        assert store.read_local(run)[0] == ArtifactStore(case.root).read_local(run)[0]
        for item in graph.snapshots:
            (copy,) = StorageRegistry(root).backings(item.source)
            assert isinstance(copy.published, HuggingFaceStageResultSnapshotRef)
            assert copy.published.commit in case.hub.commits
            assert copy in StorageRegistry(case.root).backings(item.source)
    head = case.hub.head
    observations = migration.check_cutover(case.client, frozen, rollout)
    assert len({r.run_id for r in observations}) == frozen.scope.parity_runs
    assert tuple(r.mapping for r in observations) == rollout.mappings
    assert all(
        r.zone == "asia-east1-b"
        and r.rollout == document_digest(rollout)
        and r.observed >= rollout.completed
        for r in observations
    )
    assert case.observer.get.call_count == 3 * frozen.objects
    for call in case.observer.get.call_args_list:
        assert "unknown" not in call.args[0] and "recovery" not in call.args[0]
        assert call.kwargs["params"] == {"generation": "2", "fields": "generation"}
        assert call.kwargs["allow_redirects"] is False
    assert case.hub.head == head and case.bucket.live["unknown"] == 1


@pytest.mark.parametrize(
    "fault",
    [
        "short",
        "mapping",
        "region",
        "readable",
        "corrupt",
        "rollout",
        "invented",
        "relocated",
    ],
)
def test_cutover_rejects(case, tmp_path, fault):
    """Require independent cold reads again after a completed rollout."""
    plan = migration.plan(case.client, case.scope)
    rollout = _migrate(case, plan, tmp_path / "cold")
    if fault == "short":
        rollout = rollout.model_copy(update={"mappings": rollout.mappings[:1]})
    elif fault == "mapping":
        rollout = rollout.model_copy(update={"mappings": rollout.mappings[::-1]})
    elif fault == "rollout":
        rollout = rollout.model_copy(update={"plan_digest": "0" * 64})
    elif fault == "region":
        case.metadata.read.return_value = b"projects/123/zones/us-east1-b"
    elif fault == "relocated":
        case.metadata.read.side_effect = [
            b"projects/123/zones/asia-east1-b",
            b"projects/123/zones/asia-east1-a",
        ]
    elif fault == "readable":
        case.observer.get.return_value.status_code = 200
    elif fault == "corrupt":
        for files in case.hub.commits.values():
            if "files/payload" in files:
                files["files/payload"] = b"tamper"
    else:
        with pytest.raises(TypeError):
            getattr(migration, "check_cutover")(
                case.client, plan, rollout, ({"gcs_reads": 0, "mismatches": 0},)
            )
        return
    with pytest.raises((ValueError, ViperCloudError)):
        migration.check_cutover(case.client, plan, rollout)


@pytest.mark.parametrize(
    "fault",
    [
        "short",
        "metadata",
        "redirect",
        "flavor",
        "readable",
        "unrelated",
        "missing",
        "unauthenticated",
    ],
)
def test_recovery_evidence_required(case, tmp_path, fault):
    """No self-declared location, missing generation or ambiguous denial."""
    if fault == "short":
        case.scope = case.scope.model_copy(update={"parity_runs": 3})
    elif fault == "metadata":
        case.metadata.status = 404
    elif fault == "redirect":
        case.metadata.status = 302
    elif fault == "flavor":
        case.metadata.getheader.return_value = None
    elif fault == "unrelated":
        case.observer.get.return_value.json.return_value["error"]["message"] = (
            "billing disabled"
        )
    else:
        case.observer.get.return_value.status_code = {
            "readable": 200,
            "missing": 404,
            "unauthenticated": 401,
        }[fault]
    with pytest.raises(ValueError):
        _migrate(case, migration.plan(case.client, case.scope), tmp_path / "cold")
    assert case.hub.head == "0" * 40


@pytest.mark.parametrize("fault", ["private", "replacement", "unapproved", "region"])
def test_migration_rejects_before_publication(case, tmp_path, fault, monkeypatch):
    """A changed generation, approval, visibility or placement stops the canary."""
    frozen = migration.plan(case.client, case.scope)
    if fault == "region":
        case.metadata.read.return_value = b"projects/123/zones/us-central1-a"
    elif fault == "private":
        case.hub.private = True
    elif fault == "replacement":
        original = case.bucket.list_blobs

        def replace(**flags):
            rows = original(**flags)
            for row in rows:
                if "/blobs/" in row.name:
                    row.generation = 7
            return rows

        monkeypatch.setattr(case.bucket, "list_blobs", replace)
    elif fault == "unapproved":
        monkeypatch.delenv("VIPER_HF_REPOSITORY")
    with pytest.raises((ValueError, ViperCloudError)):
        migration.migrate(
            case.client,
            frozen,
            approved_digest=document_digest(frozen),
            restore_root=tmp_path / "clean",
        )
    assert case.hub.head == "0" * 40


def test_failed_canary_stops_batch(case, tmp_path, monkeypatch):
    """A corrupt cold download prevents a second graph from being submitted."""
    frozen = migration.plan(case.client, case.scope)
    original = migration.copy_graphs
    submitted = []

    def corrupt(request):
        submitted.append(publication_id(request))
        report = original(request)
        destination = report["publications"][0]["destination_roots"][0]
        pin = snapshot_for(RunFile.model_validate(destination).stored_at)
        assert isinstance(pin, HuggingFaceStageResultSnapshotRef)
        case.hub.commits[pin.commit]["files/payload"] = b"broken"
        return report

    monkeypatch.setattr(migration, "copy_graphs", corrupt)
    with pytest.raises(ViperCloudError):
        _migrate(case, frozen, tmp_path / "clean")
    assert submitted == [publication_id(frozen.graphs[0].request)]


def test_scoped_credential(monkeypatch):
    """Resolve one version with attached credentials and reject substitution."""
    session = Mock()
    context = Mock()
    context.__enter__ = Mock(return_value=session)
    context.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(auth.gcs, "attached_session", lambda: context)
    resource = "projects/canary/secrets/publisher/versions/1"
    with pytest.raises(ViperCloudError):
        auth.repository_token(resource + "?redirect=unexpected")
    session.get.assert_not_called()
    response = session.get.return_value
    response.status_code = 200
    response.json.return_value = {"payload": {"data": "Zml4dHVyZQ=="}}
    assert auth.repository_token(resource) == "fixture"
    session.get.assert_called_once_with(
        f"https://secretmanager.googleapis.com/v1/{resource}:access",
        timeout=20,
        allow_redirects=False,
    )
    response.status_code = 403
    with pytest.raises(ViperCloudError, match="Cannot access"):
        auth.repository_token(resource)


@pytest.mark.parametrize(
    "name",
    [
        "credentials.json",
        "a/application_default_credentials.json",
        "vp/recovery/run.tar.gz",
        "vp/source/v1/code.bundle",
        "logs/train.txt",
        "train.LOG.1",
        "config/.env.local",
        ".netrc",
        "model.key",
        "tmp/job",
        "temp/data",
        "journal/private",
        "a/.ssh/config",
        ".viper/publications/x/job.json",
        "service-account.json",
        "secrets/token",
    ],
)
def test_private_paths_share_publication_policy(case, name):
    """Migration and managed live publication agree on every protected path."""
    case.bucket.live[name] = 1
    plan = migration.plan(case.client, case.scope)
    assert plan.excluded[f"gs://source/{name}#2"] == "private"
    item = plan.graphs[0].snapshots[0].source_files[0].model_copy(update={"path": name})
    with pytest.raises(ViperCloudError, match="Private path"):
        auth.check_inventory((item,))
    assert case.hub.head == "0" * 40
