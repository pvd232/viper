"""Promote a verified local run graph to configured cloud storage."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path

from .._cloud import (
    PublicationSource,
    SnapshotCopy,
    SnapshotInventory,
    canonical_json_bytes,
    manifest_revision,
)
from .._git_proof import proof_member_path
from .._graph import PromotionInventory, RunGraphReader, SourceSnapshot
from .._source import RunFetcher
from ..benchmark import BenchmarkResult
from ..cloud import PublicationReceipt, PublicationTarget, ViperCloud
from ..evidence import VerificationPolicy
from ..references import (
    GitFileRef,
    GitSource,
    LocalStageResultSnapshotRef,
    ResolvedFileRef,
    ResolvedGitFileRef,
    ResolvedRunRef,
    SnapshotFileRef,
    StageResultSnapshotRef,
    StorageModel,
    resolve_snapshot_file_ref,
)
from ..runs import ResolvedRun, RunSpec
from ..serialization import (
    document_digest,
    parse_yaml_bytes,
    write_synchronized,
)
from ..storage import (
    LocalArtifactStore,
    ViperCloudDestination,
    _import_publication_copies,
    load_storage_settings,
)
from ..verification import verify_benchmark_result, verify_run_result
from ._promotion_journal import PublicationJournal, publish_captured_snapshot
from ._restore import resolve_run_reference
from .errors import RunPromotionError


class _ImportedReader:
    """Verify the imported graph without retrieving any original address."""

    def __init__(self, store: LocalArtifactStore) -> None:
        self.store = store

    def _reference(self, location: StorageModel) -> ResolvedFileRef:
        """Require an exact imported Git proof or original snapshot member."""
        if isinstance(location, GitFileRef):
            proof = self.store.registry.git_file_proof(location)
            if proof is not None:
                return proof.reference
        else:
            snapshot = RunGraphReader.snapshot_for(location)
            record = self.store.registry.snapshot(snapshot)
            if record is not None:
                for member in record.inventory.source_files:
                    if member.path == location.path:
                        return resolve_snapshot_file_ref(snapshot, member)
        raise RunPromotionError("publication omits an original file binding")

    def path(self, reference: ResolvedFileRef) -> Path:
        """Return a checked imported payload, never a fallback source path."""
        original = self._reference(reference.stored_at)
        if (original.sha256, original.bytes) != (reference.sha256, reference.bytes):
            raise RunPromotionError(
                "publication contains a conflicting source identity"
            )
        path = self.store._objects.verified_path(reference)
        if path is None:
            raise RunPromotionError("publication omits a verified payload")
        return path

    def read(self, reference: ResolvedFileRef) -> bytes:
        """Read the exact imported bytes."""
        return self.path(reference).read_bytes()

    def __call__(self, location: StorageModel) -> bytes:
        """Resolve an original address from imported evidence only."""
        return self.read(self._reference(location))

    def list_snapshot_files(self, snapshot: StageResultSnapshotRef) -> tuple[str, ...]:
        """Return the original immutable inventory carried by the publication."""
        record = self.store.registry.snapshot(snapshot)
        if record is None:
            raise RunPromotionError("publication omits an original snapshot inventory")
        return tuple(member.path for member in record.inventory.source_files)


def publish_exact_graph(
    inventory: PromotionInventory,
    *,
    fetcher: RunFetcher,
    journal: PublicationJournal,
    trusted_source_repositories: frozenset[str] = frozenset(),
    verify_only: bool = False,
) -> tuple[PublicationReceipt, tuple[ResolvedRunRef, ...], ResolvedFileRef]:
    """Copy complete snapshots and independently verify the unchanged graph."""
    root = fetcher.repository_root
    store = fetcher.store
    cloud = journal.cloud
    space = journal.space
    target = PublicationTarget(
        repository=cloud.repository, destination=journal.destination
    )
    receipt_path = journal.path.parent / "receipt.json"
    receipt_ref_path = receipt_path.with_suffix(".ref.json")
    if verify_only and (
        not receipt_path.is_file()
        or not receipt_ref_path.is_file()
        or not journal.progress.copies
        or any(copy.published is None for copy in journal.progress.copies.values())
    ):
        raise RunPromotionError("publication is incomplete")
    reader = RunGraphReader(root, fetcher=fetcher, error_type=RunPromotionError)
    reader._read_budget = space
    if space is not None:
        space.prepare_reader(fetcher)
        space.configure_cloud(cloud)

    trusted = set(trusted_source_repositories)
    records = []
    try:
        for reference in inventory.roots:
            record = ResolvedRun.model_validate(
                parse_yaml_bytes(reader.read_document(reference))
            )
            run = RunSpec.model_validate(
                parse_yaml_bytes(reader.read_document(record.spec))
            )
            trusted.add(str(run.source.repository))
            if not fetcher.source_repository:
                fetcher.source_repository = str(run.source.repository)
            records.append(record)
        order = reader.discover_inventory(inventory)
        policy = VerificationPolicy(trusted_source_repositories=frozenset(trusted))
        if space is not None:
            # Preserve the bounded worker's preflight before loading artifacts.
            unique = {
                (digest, size): size
                for size, digest in reader.source_files.values()
                if digest is not None
            }
            space.check(sum(unique.values()))
        for record in records:
            verify_run_result(record, policy=policy, fetcher=fetcher)
        benchmarks = tuple(
            (location, document)
            for location in reader.source_files
            if isinstance(
                document := reader.documents.get(reader.snapshot_for(location), {}).get(
                    location.path
                ),
                BenchmarkResult,
            )
        )
        for _, benchmark in benchmarks:
            verify_benchmark_result(benchmark, policy=policy, fetcher=fetcher)
        for reference in inventory.supporting_roots:
            if isinstance(reference, ResolvedRunRef):
                record = ResolvedRun.model_validate(
                    parse_yaml_bytes(fetcher.read(reference))
                )
                verify_run_result(record, policy=policy, fetcher=fetcher)
                records.append(record)
    except RunPromotionError:
        raise
    except Exception as error:
        raise RunPromotionError("source run graph is unavailable") from error

    # Bare pinned Git references read by verification also need portable proofs.
    for reference in tuple(fetcher._verified_paths):
        if isinstance(reference.stored_at, GitFileRef):
            reader._record_file(reference.stored_at, reference.bytes, reference.sha256)
    if space is not None:
        space.check()
        space.release(fetcher)

    copies: dict[SourceSnapshot, SnapshotCopy] = {}
    used: dict[StorageModel, ResolvedFileRef] = {}
    git_groups: dict[GitSource, list[GitFileRef]] = {}
    for location, (size, digest) in sorted(
        reader.source_files.items(), key=lambda item: item[0].model_dump_json()
    ):
        if isinstance(location, GitFileRef):
            source = GitSource.model_validate(location.model_dump(exclude={"path"}))
            git_groups.setdefault(source, []).append(location)
        else:
            if digest is None:
                raise RunPromotionError("source file hash is missing")
            used[location] = ResolvedFileRef(
                stored_at=location, bytes=size, sha256=digest
            )

    for snapshot in order:
        if isinstance(snapshot, GitSource):
            continue
        members = fetcher.snapshot_files(snapshot)
        original = SnapshotInventory(source=snapshot, source_files=members)
        if space is not None:
            space.check(
                sum(member.bytes for member in members),
                max(member.bytes for member in members),
            )
        sources: dict[str, PublicationSource] = {}
        for member in members:
            reference = resolve_snapshot_file_ref(snapshot, member)
            reader._record_file(reference.stored_at, member.bytes, member.sha256)
            sources[member.path] = fetcher.path(reference)
        copies[snapshot] = _copy_snapshot(
            journal, store, original, sources, verify_only=verify_only
        )
        if space is not None:
            space.check()
            space.release(fetcher)

    for source, locations in git_groups.items():
        files: dict[str, PublicationSource] = {}
        members = []
        for location in locations:
            raw = fetcher(location)
            identity = SnapshotFileRef(
                path=location.path,
                bytes=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
            )
            reader._record_file(location, identity.bytes, identity.sha256)
            reference = ResolvedGitFileRef(
                stored_at=location, sha256=identity.sha256, bytes=identity.bytes
            )
            proof = store.registry.git_file_proof(location)
            if proof is None or proof.reference != reference:
                raise RunPromotionError("Git source has no verified membership proof")
            metadata_path = proof_member_path(reference)
            if location.path in files or metadata_path in files:
                raise RunPromotionError(
                    "Git proof snapshot contains a conflicting path"
                )
            files[location.path] = fetcher.path(reference)
            files[metadata_path] = canonical_json_bytes(proof)
            members.extend(
                (identity, reader.source_identity(metadata_path, files[metadata_path]))
            )
            used[location] = reference
            if space is not None:
                space.check()
        # Proof metadata is not a Git tree member; use the same content-addressed
        # local envelope that native publication uses for pinned source evidence.
        ordered = tuple(sorted(members, key=lambda member: member.path))
        original = SnapshotInventory(
            source=LocalStageResultSnapshotRef(
                workspace=root, store=store.store, commit=manifest_revision(ordered)
            ),
            source_files=ordered,
        )
        copies[source] = _copy_snapshot(
            journal, store, original, files, verify_only=verify_only
        )
        if space is not None:
            space.check()
            space.release(fetcher)

    receipt = PublicationReceipt(
        operation_id=journal.progress.operation_sha256,
        targets=(target,),
        science_succeeded=all(record.status == "succeeded" for record in records)
        and all(benchmark.status != "failed" for _, benchmark in benchmarks),
        used=tuple(
            used[key] for key in sorted(used, key=lambda key: key.model_dump_json())
        ),
        copies=tuple(copies.values()),
    )
    _verify_imported_graph(
        receipt, inventory, benchmarks, policy=policy, journal=journal
    )
    for copy in receipt.copies:
        _register_verified_copy(store, copy)
    published = tuple(
        ResolvedRunRef.model_validate(_copied_file(reference, copies).model_dump())
        for reference in inventory.roots
    )

    receipt_raw = canonical_json_bytes(receipt)
    if verify_only and receipt_path.read_bytes() != receipt_raw:
        raise RunPromotionError("saved publication receipt differs")
    write_synchronized(receipt_path, receipt_raw)
    relative = receipt_path.relative_to(root).as_posix()
    member = reader.source_identity(relative, receipt_raw)
    receipt_source = LocalStageResultSnapshotRef(
        workspace=root, store=store.store, commit=manifest_revision((member,))
    )
    expected_keys = {document_digest(copy.source) for copy in receipt.copies}
    expected_keys.add(document_digest(receipt_source))
    if set(journal.progress.copies) - expected_keys:
        raise RunPromotionError("publication journal contains unexpected copies")
    final = _copy_snapshot(
        journal,
        store,
        SnapshotInventory(source=receipt_source, source_files=(member,)),
        {relative: receipt_path},
        verify_only=verify_only,
    )
    assert final.published is not None
    # A resumed publication must recheck the receipt payload too, not just its manifest.
    journal._verify(final.published, final.expected)
    _register_verified_copy(store, final)
    receipt_reference = resolve_snapshot_file_ref(final.published, member)
    if (
        verify_only
        and ResolvedFileRef.model_validate_json(receipt_ref_path.read_bytes())
        != receipt_reference
    ):
        raise RunPromotionError("saved publication receipt reference differs")
    write_synchronized(receipt_ref_path, canonical_json_bytes(receipt_reference))
    return receipt, published, receipt_reference


def _copy_snapshot(
    journal: PublicationJournal,
    store: LocalArtifactStore,
    inventory: SnapshotInventory,
    sources: dict[str, PublicationSource],
    *,
    verify_only: bool = False,
) -> SnapshotCopy:
    """Publish exact bytes with confined staging."""
    root = store.repository_root
    space = journal.space
    saved = journal.progress.copies.get(document_digest(inventory.source))
    if verify_only and (saved is None or saved.published is None):
        raise RunPromotionError("publication is incomplete")
    staging_root = (
        space.root / "staging" if space is not None else journal.path.parent / "staging"
    )
    staging_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=staging_root) as temporary:
        confined: dict[str, PublicationSource] = {}
        for path, source in sources.items():
            if isinstance(source, bytes) or source.is_relative_to(root):
                confined[path] = source
                continue
            if space is not None:
                space.check(largest_file=source.stat().st_size)
            staged = Path(temporary) / str(len(confined))
            try:
                os.link(source, staged)
            except OSError:
                shutil.copyfile(source, staged)
            confined[path] = staged
            if space is not None:
                space.check()
        return publish_captured_snapshot(journal, inventory, confined)


def _register_verified_copy(store: LocalArtifactStore, copy: SnapshotCopy) -> None:
    """Persist a binding only after independent verification of the remote bytes."""
    proof_path = f".viper/promotion/proofs/{document_digest(copy)}.json"
    write_synchronized(store.repository_root / proof_path, canonical_json_bytes(copy))
    store.registry.register_backing(copy, proof_path)


def _copied_file(
    reference: ResolvedFileRef, copies: Mapping[SourceSnapshot, SnapshotCopy]
) -> ResolvedFileRef:
    """Locate a copy without changing the original content identity."""
    copy = copies[RunGraphReader.snapshot_for(reference.stored_at)]
    assert copy.published is not None
    member = next(
        file for file in copy.source_files if file.path == reference.stored_at.path
    )
    if (member.sha256, member.bytes) != (reference.sha256, reference.bytes):
        raise RunPromotionError("published root identity differs")
    return resolve_snapshot_file_ref(copy.published, member)


def _verify_imported_graph(
    receipt: PublicationReceipt,
    inventory: PromotionInventory,
    benchmarks: tuple[tuple[StorageModel, BenchmarkResult], ...],
    *,
    policy: VerificationPolicy,
    journal: PublicationJournal,
) -> None:
    """Import verified copies into an isolated store and recheck their science."""
    space = journal.space
    directory = space.cache if space is not None else journal.path.parent
    directory.mkdir(parents=True, exist_ok=True)
    if space is not None:
        unique = {
            (member.sha256, member.bytes): member.bytes
            for copy in receipt.copies
            for member in copy.source_files
        }
        space.check(sum(unique.values()), max(unique.values(), default=0))
    with tempfile.TemporaryDirectory(dir=directory, prefix="verify-") as temporary:
        verification_root = Path(temporary)
        # Both native restoration and promotion use this exact-copy importer.
        _import_publication_copies(
            verification_root,
            receipt.copies,
            check_space=None if space is None else space.check,
            prepare_cloud=None if space is None else space.configure_cloud,
        )
        restored = _ImportedReader(LocalArtifactStore(verification_root))
        for reference in (*inventory.roots, *inventory.supporting_roots):
            if isinstance(reference, ResolvedRunRef):
                record = ResolvedRun.model_validate(
                    parse_yaml_bytes(restored.read(reference))
                )
                verify_run_result(record, policy=policy, fetcher=restored)
        for location, _ in benchmarks:
            benchmark = BenchmarkResult.model_validate(
                parse_yaml_bytes(restored(location))
            )
            verify_benchmark_result(benchmark, policy=policy, fetcher=restored)
        for reference in receipt.used:
            original = restored._reference(reference.stored_at)
            if (original.sha256, original.bytes) != (reference.sha256, reference.bytes):
                raise RunPromotionError(
                    "publication contains a conflicting source identity"
                )
        for reference in inventory.required_files.values():
            restored.path(reference)
        if space is not None:
            space.check()


def promote_run_to_cloud(
    repository_root: Path,
    source: Path | ResolvedRunRef,
    destination: ViperCloudDestination,
) -> ResolvedRunRef:
    """Copy a completed run without rewriting or rerunning its provenance."""
    root = repository_root.resolve(strict=True)
    reference = resolve_run_reference(root, source)
    settings = load_storage_settings(root)
    if settings.repository is None:
        raise RunPromotionError("cloud destination is not configured")
    cloud = ViperCloud(root, settings.repository)
    inventory = PromotionInventory(roots=(reference,), required_files={})
    target = PublicationTarget(repository=settings.repository, destination=destination)
    operation = hashlib.sha256(
        b"exact-graph-v2:"
        + canonical_json_bytes(inventory)
        + canonical_json_bytes(target)
    ).hexdigest()
    directory = root / ".viper/promotion" / operation
    with (
        RunFetcher(root, LocalArtifactStore(root), "") as fetcher,
        PublicationJournal(
            directory / "progress.json", operation, cloud, destination
        ) as journal,
    ):
        _, published, _ = publish_exact_graph(
            inventory, fetcher=fetcher, journal=journal
        )
    return published[0]


__all__ = ["promote_run_to_cloud"]
