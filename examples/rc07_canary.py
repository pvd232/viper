"""Publish only a small deterministic synthetic result from a fresh worker."""
import sys
from pathlib import Path

from viper.storage import ArtifactStore

run = sys.argv[1]
assert run in {"cold", "warm"}
assert Path("lean/.lake").is_symlink() and Path("lean/.lake").is_dir()
assert sum(range(11)) == 55
payload = b'{"synthetic":true,"sum":55}\n'

ArtifactStore(Path.cwd()).write(
    {f"benchmarks/rc07/cpu/{run}.json": payload},
    destination="local",
)
