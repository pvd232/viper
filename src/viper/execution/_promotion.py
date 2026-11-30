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
from .._discovery import register_discovery
from .._git_proof import proof_member_path
from .._graph import PromotionInventory, RunGraphReader, SourceSnapshot
from .._source import RunFetcher
from .._terminal import resolve_run_reference
from ..benchmark import BenchmarkResult
from ..cloud import PublicationTarget, ViperCloud
from ..evidence import VerificationPolicy
from ..references import (
    GitFileRef,
    GitSource,
    LocalStageResultSnapshotRef,
    ResolvedBenchmarkResultRef,
    ResolvedFileRef,
    ResolvedGitFileRef,
    RunResultRef,
    SnapshotFileRef,
    StageResultSnapshotRef,
    StorageModel,
    resolve_snapshot_file_ref,
    snapshot_for,
)
from ..repository import RootError, read_source
from ..runs import RunResult
from ..serialization import (
    document_digest,
    parse_yaml_bytes,
)
from ..storage import (
    ArtifactStore,
    ViperCloudDestination,
    import_publication_copies,
    load_storage_settings,
    snapshot_file,
)
from ..verification import verify_benchmark_result, verify_run_result
from ._promotion_journal import PublicationJournal, publish_captured_snapshot
from .errors import RunPromotionError


class _ImportedReader:
    """Verify the imported graph using its registered copy evidence."""

    def __init__(
        self, store: ArtifactStore, source_reader: RunFetcher | None = None
    ) -> None:
        self.store = store
        self.source_reader = source_reader

    def _reference(self, location: StorageModel) -> ResolvedFileRef:
        """Require an exact imported Git proof or original snapshot member."""
        if isinstance(location, GitFileRef):
            proof = self.store.registry.git_file_proof(location)
            if proof is not None:
                return proof.reference
        else:
            snapshot = snapshot_for(location)
            record = self.store.registry.snapshot(snapshot)
            if record is not None:
                for member in record.inventory.source_files:
                    if member.path == location.path:
                        return resolve_snapshot_file_ref(snapshot, member)
        raise RunPromotionError("publication omits an original file binding")

    def path(self, reference: ResolvedFileRef) -> Path:
        """Return a checked payload exclusively from the imported store."""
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

    def read_executable_source(
        self, location: GitFileRef, policy: VerificationPolicy
    ) -> bytes:
        """Check imported source bytes against the original Git reader."""
        if self.source_reader is None:
            raise RunPromotionError("executable source requires a Git reader")
        raw = self(location)
        if raw != self.source_reader.read_executable_source(location, policy):
            raise RunPromotionError("imported source differs from Git")
        return raw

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
) -> tuple[tuple[SnapshotCopy, ...], tuple[RunResultRef, ...], int]:
    """Copy complete snapshots and independently verify the unchanged graph."""
    root = fetcher.repository_root
    store = fetcher.store
    cloud = journal.cloud
    space = journal.space
    if verify_only and (
        not journal.progress.copies
        or any(copy.published is None for copy in journal.progress.copies.values())
    ):
        raise RunPromotionError("publication is incomplete")
    reader = RunGraphReader(fetcher=fetcher, error_type=RunPromotionError)
    reader._read_budget = space
    if space is not None:
        space.prepare_reader(fetcher)
        space.configure_cloud(cloud)

    trusted = set(trusted_source_repositories)
    try:
        repository = str(read_source(root).repository)
        trusted.add(repository)
        fetcher.source_repository = repository
    except RootError:
        pass
    records = []
    try:
        for reference in inventory.roots:
            record = RunResult.model_validate(
                parse_yaml_bytes(reader.read_document(reference))
            )
            records.append(record)
        order = reader.discover_inventory(inventory)
        policy = VerificationPolicy(trusted_source_repositories=frozenset(trusted))
        if space is not None:
            # Preserve the bounded worker's preflight before loading artifacts.
            unique = {
                (digest, size): size for size, digest in reader.source_files.values()
            }
            space.check(sum(unique.values()))
        for record in records:
            verify_run_result(record, policy=policy, fetcher=fetcher)
        benchmarks = tuple(
            (location, document)
            for location in reader.source_files
            if isinstance(
                document := reader.documents.get(snapshot_for(location), {}).get(
                    location.path
                ),
                BenchmarkResult,
            )
        )
        for _, benchmark in benchmarks:
            verify_benchmark_result(benchmark, policy=policy, fetcher=fetcher)
        for reference in inventory.supporting_roots:
            if isinstance(reference, RunResultRef):
                record = RunResult.model_validate(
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
            source = snapshot_for(location)
            git_groups.setdefault(source, []).append(location)
        else:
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
            size, digest = reader.source_files[location]
            identity = SnapshotFileRef(path=location.path, bytes=size, sha256=digest)
            reference = ResolvedGitFileRef(
                stored_at=location, sha256=identity.sha256, bytes=identity.bytes
            )
            path = fetcher.path(reference)
            proof = store.registry.git_file_proof(location)
            if proof is None or proof.reference != reference:
                raise RunPromotionError("Git source has no verified membership proof")
            metadata_path = proof_member_path(reference)
            if location.path in files or metadata_path in files:
                raise RunPromotionError(
                    "Git proof snapshot contains a conflicting path"
                )
            files[location.path] = path
            proof_bytes = canonical_json_bytes(proof)
            files[metadata_path] = proof_bytes
            members.extend((identity, snapshot_file(metadata_path, proof_bytes)))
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

    refs = tuple(
        used[key] for key in sorted(used, key=lambda key: key.model_dump_json())
    )
    verified = tuple(copies.values())
    if set(journal.progress.copies) != {
        document_digest(copy.source) for copy in verified
    }:
        raise RunPromotionError("publication journal contains unexpected copies")
    _verify_imported_graph(
        verified,
        refs,
        inventory,
        benchmarks,
        policy=policy,
        journal=journal,
        source_reader=fetcher,
    )
    for copy in verified:
        _register_verified_copy(store, copy)
    published = tuple(
        RunResultRef.model_validate(_copied_file(reference, copies).model_dump())
        for reference in inventory.roots
    )
    terminals = (
        *inventory.roots,
        *(
            reference
            for reference in inventory.supporting_roots
            if isinstance(reference, (RunResultRef, ResolvedBenchmarkResultRef))
        ),
        *(
            ResolvedBenchmarkResultRef.model_validate(used[location].model_dump())
            for location, _ in benchmarks
        ),
    )
    register_discovery(
        cloud,
        journal.destination,
        store.registry,
        refs,
        verified,
        terminals,
        verify_only=verify_only,
    )
    return verified, published, len(refs)


def _copy_snapshot(
    journal: PublicationJournal,
    store: ArtifactStore,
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
    if saved is not None and saved.published is not None:
        return publish_captured_snapshot(journal, inventory, {})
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


def _register_verified_copy(store: ArtifactStore, copy: SnapshotCopy) -> None:
    """Persist a binding only after independent verification of the remote bytes."""
    proof_path = f".viper/promotion/proofs/{document_digest(copy)}.json"
    store.registry.persist_backing(copy, proof_path)


def _copied_file(
    reference: ResolvedFileRef, copies: Mapping[SourceSnapshot, SnapshotCopy]
) -> ResolvedFileRef:
    """Locate a verified copy of the original content identity."""
    copy = copies[snapshot_for(reference.stored_at)]
    assert copy.published is not None
    member = next(
        file for file in copy.source_files if file.path == reference.stored_at.path
    )
    if (member.sha256, member.bytes) != (reference.sha256, reference.bytes):
        raise RunPromotionError("published root identity differs")
    return resolve_snapshot_file_ref(copy.published, member)


def _verify_imported_graph(
    copies: tuple[SnapshotCopy, ...],
    refs: tuple[ResolvedFileRef, ...],
    inventory: PromotionInventory,
    benchmarks: tuple[tuple[StorageModel, BenchmarkResult], ...],
    *,
    policy: VerificationPolicy,
    journal: PublicationJournal,
    source_reader: RunFetcher,
) -> None:
    """Import verified copies into an isolated store and recheck their science."""
    space = journal.space
    directory = space.cache if space is not None else journal.path.parent
    directory.mkdir(parents=True, exist_ok=True)
    if space is not None:
        unique = {
            (member.sha256, member.bytes): member.bytes
            for copy in copies
            for member in copy.source_files
        }
        space.check(sum(unique.values()), max(unique.values(), default=0))
    with tempfile.TemporaryDirectory(dir=directory, prefix="verify-") as temporary:
        verification_root = Path(temporary)
        # Both native restoration and promotion use this exact-copy importer.
        import_publication_copies(
            verification_root,
            copies,
            check_space=None if space is None else space.check,
            prepare_cloud=None if space is None else space.configure_cloud,
        )
        restored = _ImportedReader(ArtifactStore(verification_root), source_reader)
        for reference in (*inventory.roots, *inventory.supporting_roots):
            if isinstance(reference, RunResultRef):
                record = RunResult.model_validate(
                    parse_yaml_bytes(restored.read(reference))
                )
                verify_run_result(record, policy=policy, fetcher=restored)
        for location, _ in benchmarks:
            benchmark = BenchmarkResult.model_validate(
                parse_yaml_bytes(restored(location))
            )
            verify_benchmark_result(benchmark, policy=policy, fetcher=restored)
        for reference in refs:
            original = restored._reference(reference.stored_at)
            if (original.sha256, original.bytes) != (reference.sha256, reference.bytes):
                raise RunPromotionError(
                    "publication contains a conflicting source identity"
                )
        for reference in inventory.required_files.values():
            restored.path(reference)
        if space is not None:
            space.check()
            space.release(source_reader)


def promote_run_to_cloud(
    repository_root: Path,
    source: Path | RunResultRef,
    destination: ViperCloudDestination,
) -> RunResultRef:
    """Copy a completed run and preserve its original provenance bytes."""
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
        RunFetcher(root, ArtifactStore(root), "") as fetcher,
        PublicationJournal(
            directory / "progress.json", operation, cloud, destination
        ) as journal,
    ):
        _, published, _ = publish_exact_graph(
            inventory, fetcher=fetcher, journal=journal
        )
    return published[0]


__all__ = ["promote_run_to_cloud"]
