"""Check disk space before copying saved experiment files."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from .._source import RunFetcher
from ..cloud import ViperCloud, gcs_provider, huggingface_provider
from ..storage import TransferLimits
from .errors import RunPromotionError


def directory_bytes(root: Path) -> int:
    """Count file bytes once per inode, including temporary downloads."""
    return _directory_totals(root)[0]


def _directory_totals(root: Path, cache: Path | None = None) -> tuple[int, int]:
    """Count staging and nested cache bytes in one walk with separate inode sets."""
    seen = set()
    cache_seen = set()
    size = cached = 0
    directories = [(root, root == cache)] if root.is_dir() else []
    while directories:
        directory, in_cache = directories.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                if entry.is_symlink():
                    path = Path(entry.path)
                    boundary = (
                        cache
                        if cache is not None and (in_cache or path == cache)
                        else root
                    )
                    if not path.resolve().is_relative_to(boundary):
                        raise RunPromotionError(
                            "cached file escapes the copy directory"
                        )
                elif entry.is_dir(follow_symlinks=False):
                    path = Path(entry.path)
                    directories.append((path, in_cache or path == cache))
                if entry.is_file():
                    stat = entry.stat()
                    identity = (stat.st_dev, stat.st_ino)
                    if identity not in seen:
                        seen.add(identity)
                        size += stat.st_size
                    if in_cache and identity not in cache_seen:
                        cache_seen.add(identity)
                        cached += stat.st_size
    return size, cached


class TransferSpace:
    """Bound the source staging files and caches used during publication."""

    def __init__(self, root: Path, limits: TransferLimits) -> None:
        """Use a new directory for this copy's temporary files."""
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=False)
        self.cache = self.root / "cache"
        self.limits = limits
        self.peak_bytes = 0
        self.peak_cache_bytes = 0
        self._configured: set[ViperCloud] = set()
        self._hub_configured = False

    def check(
        self,
        snapshot_bytes: int = 0,
        largest_file: int = 0,
        *,
        reclaim: RunFetcher | None = None,
    ) -> None:
        """Reserve space, releasing owned downloads only when a budget requires it."""
        current, cached = _directory_totals(self.root, self.cache)
        self.peak_bytes = max(self.peak_bytes, current)
        self.peak_cache_bytes = max(self.peak_cache_bytes, cached)
        required = snapshot_bytes + largest_file
        if current + required > self.limits.staging_bytes:
            failure = "staging budget is insufficient"
        elif cached + snapshot_bytes > self.limits.cache_bytes:
            failure = "cache budget is insufficient"
        elif required > shutil.disk_usage(self.root).free:
            failure = "available disk space is insufficient"
        else:
            return
        if reclaim is None:
            raise RunPromotionError(failure)
        self.release(reclaim)
        self.check(snapshot_bytes, largest_file)

    def configure_cloud(self, cloud: ViperCloud) -> None:
        """Use one upload worker and stream files into the copy directory."""
        if cloud in self._configured:
            return
        if (hub := huggingface_provider(cloud.provider)) is not None:
            if not self._hub_configured:
                self.configure_network()
                self._hub_configured = True
            hub.stream_files = True
            hub.upload_threads = 1
            hub.cache_dir = self.cache / "destination-hub"
        elif (gcs := gcs_provider(cloud.provider)) is not None:
            from requests.adapters import HTTPAdapter  # noqa: PLC0415

            gcs.max_workers = 1
            gcs.sliced_fetch_min_bytes = sys.maxsize
            gcs.client._http.mount(
                "https://",
                HTTPAdapter(
                    pool_connections=2,
                    pool_maxsize=self.limits.connections,
                    pool_block=True,
                ),
            )

        self._configured.add(cloud)

    def prepare_reader(self, fetcher: RunFetcher) -> None:
        """Configure the source clients used by the selected graph."""
        if not fetcher.cache_root.is_relative_to(self.cache):
            raise RunPromotionError("source reader must use the copy's cache")
        fetcher._prepare_cloud = self.configure_cloud
        for cloud in fetcher.store._clients.values():
            self.configure_cloud(cloud)

    def release(self, fetcher: RunFetcher) -> None:
        """Remove owned downloads after the caller checks peak usage and limits."""
        if not fetcher.cache_root.is_relative_to(self.cache):
            raise RunPromotionError("cleanup requires the copy's cache")
        cache = fetcher.store.downloads
        completed = {}
        for reference, path in fetcher._verified_paths.items():
            if path.is_relative_to(cache.root):
                if path != cache.path(reference) or path.is_symlink():
                    raise RunPromotionError("cached file path changed")
                completed[reference] = path
        for path in set(completed.values()):
            path.unlink(missing_ok=True)
        for reference in completed:
            del fetcher._verified_paths[reference]

    def configure_network(self) -> None:
        """Use a small shared HTTP pool in the dedicated copy process."""
        from huggingface_hub import constants  # noqa: PLC0415

        from ..huggingface import configure_hub_network  # noqa: PLC0415

        if not constants.HF_HUB_DISABLE_XET:
            raise RunPromotionError("copy process requires HF_HUB_DISABLE_XET=1")
        configure_hub_network(self.limits.connections)
