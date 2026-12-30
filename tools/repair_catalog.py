"""Recover a selected set of original terminal references into one local catalog.

A source catalog supplies locators, never verification authority. Read only
locally available artifact bytes; preserve original coordinates and report
unavailable references instead of downloading remote checkpoints.
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from collections import Counter
from pathlib import Path
from tempfile import mkdtemp
from typing import Any

from viper._offload import session_scope, terminals
from viper.catalog import Catalog
from viper.references import LocalStageResultSnapshotRef, RunFile, snapshot_for
from viper.serialization import document_digest
from viper.storage import ArtifactStore, LocalStoreError


class LocalEvidenceStore(ArtifactStore):
    """Reuse the ordinary storage resolver with cloud retrieval disabled."""

    def discovery_clients(self) -> tuple:
        """Do not open configured cloud discovery targets during repair."""
        return ()

    def _cloud(self, *args: Any, **kwargs: Any) -> Any:
        """Prevent remote manifest and payload retrieval."""
        raise LocalStoreError("remote evidence unavailable in local catalog repair")

    def _download(self, *args: Any, **kwargs: Any) -> Any:
        """Prevent downloading missing payloads during repair."""
        raise LocalStoreError("remote payload unavailable in local catalog repair")

    def _resolve(self, reference, *, as_bytes, cloud, local_only=False):
        """Recover exact foreign inventories, then use the local-only reader."""
        source = snapshot_for(reference.stored_at)
        if (
            isinstance(source, LocalStageResultSnapshotRef)
            and self.registry.snapshot(source) is None
        ):
            self._local_snapshot(source)
        return super()._resolve(
            reference, as_bytes=as_bytes, cloud=cloud, local_only=True
        )


def selected_references(root: Path) -> dict[str, RunFile]:
    """Collect exact terminal locators from journals and the existing catalog."""
    references = {
        document_digest(ref): ref for ref in terminals(root) if isinstance(ref, RunFile)
    }
    database = Catalog(root).path
    if database.is_file():
        with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
            for key, raw in connection.execute(
                "SELECT source_key, reference_json FROM sources WHERE accepted = 1"
            ):
                value = json.loads(raw)
                if value.get("kind") != "resolved_run":
                    continue
                ref = RunFile.model_validate(value)
                if document_digest(ref) != key:
                    raise ValueError("source catalog reference digest differs")
                references.setdefault(key, ref)
    return references


def backup_database(path: Path, directory: Path) -> None:
    """Create a consistent SQLite backup before changing the target."""
    if path.is_file():
        with (
            sqlite3.connect(f"file:{path}?mode=ro", uri=True) as source,
            sqlite3.connect(directory / path.name) as destination,
        ):
            source.backup(destination)


def journal_imports(root: Path, refs: tuple[RunFile, ...]) -> int:
    """Record verified imports as local publication operations, retaining IDs."""
    known = {document_digest(ref) for ref in terminals(root)}
    pending = {document_digest(ref): ref for ref in refs}
    pending = {key: ref for key, ref in pending.items() if key not in known}
    count = len(pending)
    while pending:
        # A journal owns at most one terminal reference at each logical path.
        selected: dict[str, str] = {}
        for key, ref in pending.items():
            selected.setdefault(ref.stored_at.path, key)
        with session_scope(root, targets=()) as session:
            for key in selected.values():
                session.record_terminal(pending.pop(key))
    return count


def repair(root: Path, ledger: Path, report: Path) -> dict[str, Any]:
    """Reverify each selected original reference and retain explicit blockers."""
    index = Catalog(root)
    store = LocalEvidenceStore(root)
    backup = Path(mkdtemp(prefix="viper-catalog-repair-"))
    backup_database(index.path, backup)
    backup_database(store.registry.path, backup)
    print(f"Catalog and registry backups: {backup}", flush=True)

    with ledger.open(newline="") as stream:
        selections = list(csv.DictReader(stream))
    by_workspace: dict[Path, dict[str, RunFile]] = {}
    outcomes = []
    imported = []
    counts: Counter[str] = Counter()
    for row in selections:
        workspace = Path(row["workspace"])
        key = row["source_key"]
        run_id = row["run_id"]
        try:
            workspace = workspace.resolve(strict=True)
            if workspace not in by_workspace:
                by_workspace[workspace] = selected_references(workspace)
            reference = by_workspace[workspace][key]
            if (
                reference.stored_at.path != row["terminal_path"]
                or Path(reference.stored_at.path).parent.name != run_id
            ):
                raise ValueError("ledger terminal differs from its original reference")
            result = index._index(
                (reference,), store=store, trusted_source_repositories=frozenset()
            )
            state = "indexed" if result.accepted else "already_indexed"
            imported.append(reference)
            detail = ""
        except (KeyError, OSError, ValueError, RuntimeError) as error:
            state = "blocked"
            causes = []
            cause: BaseException | None = error
            while cause is not None:
                causes.append(f"{type(cause).__name__}: {cause}")
                cause = cause.__cause__
            detail = " | ".join(causes)
        counts[state] += 1
        outcomes.append(
            {
                "run_id": run_id,
                "source_key": key,
                "workspace": str(workspace),
                "state": state,
                "detail": detail,
            }
        )
        print(f"{state:15} {run_id} {detail}", flush=True)

    journaled = journal_imports(root, tuple(imported))
    print(f"Journaled verified imports: {journaled}", flush=True)
    result = {
        "workspace": str(root),
        "journaled": journaled,
        "backup": str(backup),
        "counts": dict(counts),
        "outcomes": outcomes,
    }
    report.write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> int:
    """Select an explicit target and an existing run ledger."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    result = repair(args.root.resolve(strict=True), args.ledger, args.report)
    print(json.dumps(result["counts"], sort_keys=True))
    return int(bool(result["counts"].get("blocked")))


if __name__ == "__main__":
    raise SystemExit(main())
