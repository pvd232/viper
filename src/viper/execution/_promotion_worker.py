"""Copy selected run graphs in a process with its own caches and HTTP pool."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import Field

from .._graph import PromotionInventory
from .._schema import AbsolutePath, ProtocolModel
from .._source import RunFetcher
from ..cloud import ViperCloud
from ..serialization import document_digest, replace_synchronized
from ..storage import (
    LocalArtifactStore,
    RunPromotionPolicy,
    TransferLimits,
    ViperCloudDestination,
)
from ._promotion import publish_exact_graph
from ._promotion_journal import PublicationJournal
from ._promotion_transfer import TransferSpace


class CopyRequest(ProtocolModel):
    """Describe one additional publication and its required source files."""

    schema_version: Literal[2] = Field(
        default=2, description="Exact-copy request format."
    )
    repository_root: AbsolutePath = Field(
        description="Workspace used to read the original run and source code."
    )
    inventory: PromotionInventory = Field(
        description="Selected runs and required file identities."
    )
    policy: RunPromotionPolicy = Field(
        description="Cloud hosts receiving the additional graph."
    )
    destination: ViperCloudDestination = Field(
        description="Owner and workspace used inside each target host."
    )
    limits: TransferLimits = Field(
        description="Disk and connection budgets for the copy process."
    )
    trusted_source_repositories: frozenset[str] = Field(
        default_factory=frozenset,
        description="Additional code repositories permitted during verification.",
    )


def copy_graphs(request: CopyRequest, *, verify_only: bool = False) -> dict:
    """Publish exact graphs per host using isolated, bounded transfer caches."""
    root = request.repository_root.resolve(strict=True)
    operation = document_digest(request)
    directory = root / ".viper/promotion" / operation
    directory.mkdir(parents=True, exist_ok=True)
    results = []
    with tempfile.TemporaryDirectory(dir=directory, prefix="work-") as work:
        space = TransferSpace(Path(work) / "files", request.limits)
        space.configure_network()
        for host in request.policy.hosts:
            target_directory = directory / document_digest(host)
            target_directory.mkdir(parents=True, exist_ok=True)
            cloud = ViperCloud(root, host)
            with (
                RunFetcher(
                    root,
                    LocalArtifactStore(root),
                    "",
                    cache_root=space.cache / "source",
                ) as fetcher,
                PublicationJournal(
                    target_directory / "progress.json",
                    operation,
                    cloud,
                    request.destination,
                ) as journal,
            ):
                journal.space = space
                receipt, published, receipt_reference = publish_exact_graph(
                    request.inventory,
                    fetcher=fetcher,
                    journal=journal,
                    trusted_source_repositories=request.trusted_source_repositories,
                    verify_only=verify_only,
                )
                space.check()
                space.release(fetcher)
                result = {
                    "schema_version": 2,
                    "passed": True,
                    "source_roots": [
                        root.model_dump(mode="json") for root in request.inventory.roots
                    ],
                    "destination_roots": [
                        ref.model_dump(mode="json") for ref in published
                    ],
                    "files_checked": len(receipt.used),
                    "required_files_checked": len(request.inventory.required_files),
                    "operation_sha256": operation,
                    "inventory_sha256": document_digest(request.inventory),
                    "policy_sha256": document_digest(request.policy),
                    "mapping_sha256": document_digest(journal.progress),
                    "host": host.model_dump(mode="json"),
                    "supporting_roots": [
                        {"source": item.model_dump(mode="json")}
                        for item in request.inventory.supporting_roots
                    ],
                    "publication_receipt": receipt_reference.model_dump(mode="json"),
                    "peak_staging_bytes": space.peak_bytes,
                    "peak_cache_bytes": space.peak_cache_bytes,
                    "connection_limit": request.limits.connections,
                    "source_settings_changed": False,
                }
                replace_synchronized(
                    target_directory / "verified.json",
                    (json.dumps(result, sort_keys=True, indent=2) + "\n").encode(),
                )
                results.append(result)
    result = {
        "schema_version": 2,
        "operation_sha256": operation,
        "publications": results,
    }
    replace_synchronized(
        directory / "result.json",
        (json.dumps(result, sort_keys=True, indent=2) + "\n").encode(),
    )
    return result


def main() -> None:
    """Read one copy request from stdin and report its verified publications."""
    request = CopyRequest.model_validate_json(sys.stdin.buffer.read())
    result = copy_graphs(request)
    sys.stdout.write(json.dumps(result, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
