"""Save publication progress so an interrupted copy can resume."""

from __future__ import annotations

import hashlib
import tempfile
from contextlib import ExitStack
from pathlib import Path
from types import TracebackType
from typing import Literal, Self

from pydantic import Field

from .._cloud import (
    GcsRepository,
    PublicationSource,
    RevisionManifest,
    SnapshotCopy,
    SnapshotInventory,
    canonical_json_bytes,
    manifest_revision,
    source_file,
)
from .._schema import SHA256, ProtocolModel
from .._storage_locks import file_lock
from ..cloud import ViperCloud
from ..huggingface import HuggingFaceProvider
from ..references import (
    CloudStageResultSnapshotRef,
    GcsStageResultSnapshotRef,
    resolve_snapshot_file_ref,
)
from ..serialization import document_digest, replace_synchronized
from ..storage import ViperCloudDestination
from ._promotion_transfer import TransferSpace
from .errors import RunPromotionError


class _Progress(ProtocolModel):
    """Bind saved copies to one publication request."""

    schema_version: Literal[1] = Field(default=1, description="Progress file format.")
    operation_sha256: SHA256 = Field(
        description="Hash of the inventory, policy, and destination."
    )
    copies: dict[str, SnapshotCopy] = Field(
        default_factory=dict,
        description="Expected and completed copies, keyed by source snapshot.",
    )


class PublicationJournal:
    """Keep one writer and reuse verified copies after a restart."""

    def __init__(
        self,
        path: Path,
        operation_sha256: SHA256,
        cloud: ViperCloud,
        destination: ViperCloudDestination,
    ) -> None:
        """Select the progress file and publication destination."""
        self.path = path
        self.cloud = cloud
        self.destination = destination
        self.progress = _Progress(operation_sha256=operation_sha256)
        self._lock: ExitStack | None = None
        self.space: TransferSpace | None = None

    def __enter__(self) -> Self:
        """Lock the progress file and check the request it describes."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with ExitStack() as ownership:
            if not ownership.enter_context(
                file_lock(self.path.with_suffix(".lock"), blocking=False)
            ):
                raise RunPromotionError("publication journal is locked")
            try:
                if self.path.is_symlink():
                    raise ValueError("progress file is a symlink")
                if self.path.exists():
                    saved = _Progress.model_validate_json(self.path.read_bytes())
                    if saved.operation_sha256 != self.progress.operation_sha256:
                        raise ValueError("publication request changed")
                    if any(
                        key != document_digest(copy.source)
                        for key, copy in saved.copies.items()
                    ):
                        raise ValueError("source key changed")
                    self.progress = saved
            except (OSError, ValueError) as error:
                raise RunPromotionError("publication journal differs") from error
            self._lock = ownership.pop_all()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Release the writer lock and keep the saved progress."""
        if self._lock is not None:
            self._lock.close()
            self._lock = None

    def _save(self) -> None:
        """Replace the progress file while holding its writer lock."""
        if self._lock is None:
            raise RunPromotionError("publication journal is not locked")
        replace_synchronized(self.path, canonical_json_bytes(self.progress))

    def publish(
        self,
        inventory: SnapshotInventory,
        sources: dict[str, PublicationSource],
    ) -> SnapshotCopy:
        """Publish exact inventory bytes and resume previously verified copies."""
        if self._lock is None:
            raise RunPromotionError("publication journal is not locked")
        source, original_files = inventory.source, inventory.source_files
        expected = RevisionManifest(
            owner=self.destination.owner,
            workspace=self.destination.workspace,
            revision=manifest_revision(original_files),
            files=original_files,
        )
        candidate = SnapshotCopy(
            source=source,
            source_files=original_files,
            expected=expected,
            dependencies_sha256=hashlib.sha256(b"[]").hexdigest(),
            previous_head=None,
        )

        key = document_digest(source)
        saved = self.progress.copies.get(key)
        published: CloudStageResultSnapshotRef | None = None

        if saved is not None:
            if (
                saved.model_copy(update={"published": None, "previous_head": None})
                != candidate
            ):
                raise RunPromotionError("publication journal differs")
            if saved.published is not None:
                self.verify_destination(saved.published, expected)
                return saved

        files = tuple(
            source_file(self.cloud.root, name, data)
            for name, data in sorted(sources.items())
        )
        if files != original_files:
            raise RunPromotionError(
                "cloud copy inventory differs from the original snapshot"
            )

        if saved is not None:
            published = saved.published
            if published is None:
                if isinstance(self.cloud.provider, HuggingFaceProvider):
                    if saved.previous_head is None:
                        raise RunPromotionError("publication journal differs")
                    published = self.cloud.provider.find_publication(
                        expected, saved.previous_head
                    )
                elif not isinstance(self.cloud.repository, GcsRepository):
                    raise RunPromotionError("publication provider cannot resume")
        else:
            previous = None
            if isinstance(self.cloud.provider, HuggingFaceProvider):
                previous = self.cloud.provider.publication_head()
            saved = candidate.model_copy(update={"previous_head": previous})
            self.progress.copies[key] = saved
            self._save()

        if published is None:
            try:
                published = self.cloud.provider.publish_revision(
                    destination=self.destination,
                    revision=expected.revision,
                    sources=sources,
                    files=files,
                )
            except Exception as error:
                raise RunPromotionError(
                    "remote publication outcome is unresolved"
                ) from error

        self._verify(published, expected)
        self.progress.copies[key] = saved.model_copy(update={"published": published})
        self._save()
        return self.progress.copies[key]

    def verify_destination(
        self,
        snapshot: CloudStageResultSnapshotRef,
        expected: RevisionManifest,
    ) -> None:
        """Check the cloud location and recorded file list."""
        if ViperCloud._repository_for(snapshot) != self.cloud.repository:
            raise RunPromotionError("destination repository differs")
        if isinstance(snapshot, GcsStageResultSnapshotRef) and (
            snapshot.owner != expected.owner
            or snapshot.workspace != expected.workspace
            or snapshot.revision != expected.revision
        ):
            raise RunPromotionError("destination snapshot differs")
        if not self.cloud.manifest_matches(snapshot, expected):
            raise RunPromotionError("destination snapshot differs")

    def _verify(
        self,
        snapshot: CloudStageResultSnapshotRef,
        expected: RevisionManifest,
    ) -> None:
        """Download and verify every file in the cloud snapshot."""
        self.verify_destination(snapshot, expected)
        if self.space is not None:
            self.space.check(
                largest_file=max((file.bytes for file in expected.files), default=0)
            )
            directory = self.space.root / "verification"
        else:
            directory = self.cloud.root / ".viper/promotion/verification"
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as scratch:
            for member in expected.files:
                target = Path(scratch) / "file"
                self.cloud.fetch_to_path(
                    resolve_snapshot_file_ref(snapshot, member), target
                )
                if self.space is not None:
                    self.space.check()
                target.unlink()
