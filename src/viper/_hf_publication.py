"""Validate a managed public dataset before the Hub receives artifact bytes."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from huggingface_hub.utils import validate_repo_id

from ._cloud import ViperCloudError, validate_snapshot_inventory
from .references import SnapshotFileRef

# Conservative single-commit policy, including the seal. Never split a snapshot.
# https://huggingface.co/docs/hub/storage-limits
_MAX_OPERATIONS = 100
_MAX_FILE_BYTES = 200_000_000_000
_MAX_FOLDER = 10_000
_MAX_FILES = 100_000


def check_target(repository: str, repo_type: str, approved: str | None) -> None:
    """Match the independent owner/repository approval exactly."""
    if repo_type != "dataset" or repository != approved or repository.count("/") != 1:
        raise ViperCloudError("Expected the approved public Hugging Face dataset")
    validate_repo_id(repository)


def check_layout(paths: Iterable[str]) -> None:
    """Count distinct immediate children, including inherited files and folders."""
    children: dict[str, set[str]] = defaultdict(set)
    files = set(paths)
    if len(files) > _MAX_FILES:
        raise ViperCloudError("Hugging Face repository file limit exceeded")
    for path in files:
        parent = ""
        for part in path.split("/"):
            if parent in files:
                raise ViperCloudError("Hugging Face file conflicts with a directory")
            children[parent].add(part)
            if len(children[parent]) > _MAX_FOLDER:
                raise ViperCloudError("Hugging Face folder entry limit exceeded")
            parent = f"{parent}/{part}" if parent else part


def check_inventory(files: tuple[SnapshotFileRef, ...]) -> None:
    """Reject unsafe paths and oversized commits locally, before repository creation."""
    if not files or len(files) + 1 > _MAX_OPERATIONS:
        raise ViperCloudError("Hugging Face commit requires 1 to 99 payload files")
    validate_snapshot_inventory(files)
    for item in files:
        if item.bytes > _MAX_FILE_BYTES:
            raise ViperCloudError("Hugging Face file size limit exceeded")
        if any(
            part in {".git", ".env", ".ssh", ".aws"} for part in item.path.split("/")
        ):
            raise ViperCloudError("Private path in public Hugging Face inventory")
    check_layout(item.path for item in files)
