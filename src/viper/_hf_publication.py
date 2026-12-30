"""Validate a managed public dataset before the Hub receives artifact bytes."""

from __future__ import annotations

import base64
import re
from collections import defaultdict
from collections.abc import Iterable

from huggingface_hub.utils import validate_repo_id

from ._cloud import ViperCloudError, validate_snapshot_inventory
from ._deferred import gcs
from .references import SnapshotFileRef

# Conservative single-commit policy, including the seal. Never split a snapshot.
# https://huggingface.co/docs/hub/storage-limits
_MAX_OPERATIONS = 100
_MAX_FILE_BYTES = 200_000_000_000
_MAX_FOLDER = 10_000
_MAX_FILES = 100_000


# Apply the same exclusions to graph members, Git source paths and GCS keys.
# Allow VIPER's proof members, which are needed for cold Git source recovery.
_PRIVATE = re.compile(
    r"(^|/)(?:vp/(?:recovery|source)|\.git|\.ssh|\.aws|\.config|\.gnupg|"
    r"\.env(?:\.[^/]*)?|\.netrc|\.git-credentials|\.npmrc|\.pypirc|"
    r"id_(?:rsa|dsa|ed25519|ecdsa)(?:\.[^/]*)?|"
    r"logs?|tmp|temp|journals?|redacted-[0-9a-f]{64}|"
    r"\.viper/(?:publications|promotion|cache|store))(/|$)|"
    r"(?:^|[/_.-])(?:credentials?|secrets?|passwords?|api[_-]?keys?|"
    r"access[_-]?tokens?|service[_-]?account)(?:[/_.-]|$)|"
    r"\.(?:log|tmp)(?:\.[^/]*)?$|\.(?:pem|key|p12|pfx)$|"
    r"(?:signature|credential|token)=|https?://",
    re.IGNORECASE,
)


def private_path(path: str) -> bool:
    """Identify private, temporary and recovery files before any public write."""
    return _PRIVATE.search(path.replace("\\", "/")) is not None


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
        if private_path(item.path):
            raise ViperCloudError("Private path in public Hugging Face inventory")
    check_layout(item.path for item in files)


def repository_token(resource: str) -> str:
    """Read the approved secret version with the CPU's attached identity."""
    if not re.fullmatch(
        r"projects/[a-z0-9-]+/secrets/[A-Za-z0-9_-]+/versions/(latest|[1-9][0-9]*)",
        resource,
    ):
        raise ViperCloudError("Expected a Secret Manager version resource")
    url = f"https://secretmanager.googleapis.com/v1/{resource}:access"
    with gcs.attached_session() as session:
        response = session.get(url, timeout=20, allow_redirects=False)
        if response.status_code != 200:
            raise ViperCloudError("Cannot access the approved dataset credential")
        try:
            token = base64.b64decode(
                response.json()["payload"]["data"], validate=True
            ).decode("ascii")
        except (ValueError, TypeError, KeyError):
            raise ViperCloudError("Invalid dataset credential") from None
    if not token or not token.isprintable() or any(c.isspace() for c in token):
        raise ViperCloudError("Invalid dataset credential")
    return token
