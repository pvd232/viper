"""Publish only the deterministic synthetic result for the VP handoff test."""
from pathlib import Path

from viper.storage import ArtifactStore

ArtifactStore(Path.cwd()).write(
    {"benchmarks/rc06/verified.json": b'{"synthetic":true,"sum":55}\n'},
    destination="local",
)
