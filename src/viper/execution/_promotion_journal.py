"""Save publication progress so an interrupted copy can resume."""

from __future__ import annotations

import hashlib
from contextlib import ExitStack
from pathlib import Path
from types import TracebackType
from typing import Literal, Self

from pydantic import Field

from viper._cloud import copy_version_digest
from viper._discovery import copy_version_path
from viper.repository import resolve_path

from .._cloud import (
    MissingGcsPayload,
    PublicationSource,
    RevisionManifest,
    SnapshotCopy,
    SnapshotInventory,
    canonical_json_bytes,
    manifest_revision,
    source_file,
)
from .._file_identity import verification_scope
from .._schema import SHA256, NonEmptyStr, ProtocolModel, RelPath
from .._storage_locks import file_lock
from ..cloud import ViperCloud, _hub_type
from ..references import (
    CloudStageResultSnapshotRef,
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
    versions: dict[SHA256, dict[RelPath, NonEmptyStr]] = Field(
        default_factory=dict,
        description="Verified file versions keyed by completed snapshot copy digest",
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
            ownership.enter_context(verification_scope({}))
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
                try:
                    return self.cloud.verify_copy(saved)
                except MissingGcsPayload:
                    if not sources:
                        raise
                    saved = saved.model_copy(update={"published": None})

        files = tuple(
            source_file(self.cloud.root, name, data)
            for name, data in sorted(sources.items())
        )
        if files != original_files:
            raise RunPromotionError(
                "cloud copy inventory differs from the original snapshot"
            )

        provider = self.cloud.provider
        managed = getattr(provider, "_approved", None)
        if isinstance(managed, str):
            if not isinstance(provider, _hub_type()):
                raise RunPromotionError("Expected managed Hugging Face publication")
            provider.preflight(files)
            # Freeze the upper end of the scan before recovery. A concurrent
            # write after that point will fail the Hub's conditional commit.
            head = provider.publication_head()
            if saved is not None:
                published = provider.recover_publication(
                    expected, saved.previous_head, head=head
                )
            if published is None:
                saved = candidate.model_copy(update={"previous_head": head})
                self.progress.copies[key] = saved
                self._save()
                try:
                    published = provider.publish_revision(
                        destination=self.destination,
                        revision=expected.revision,
                        sources=sources,
                        files=files,
                        parent_commit=head,
                    )
                except Exception as error:
                    raise RunPromotionError(
                        "remote publication outcome is unresolved"
                    ) from error
        elif saved is not None:
            published = saved.published
            if published is None:
                published = self.cloud.provider.recover_publication(
                    expected, saved.previous_head
                )
        else:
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

        if saved is None:
            raise RunPromotionError("Missing publication journal entry")
        completed, versions = self.cloud.verify_copy_with_versions(
            saved.model_copy(update={"published": published})
        )
        self.progress.copies[key] = completed
        if versions is not None:
            self.progress.versions[document_digest(completed)] = versions

            if (self.cloud.root / ".git").exists():
                path = resolve_path(
                    self.cloud.root, copy_version_path(completed), operation="write"
                )
                digest = copy_version_digest(completed, versions)
                replace_synchronized(path, f"{digest}\n".encode("ascii"))

        self._save()
        return completed
