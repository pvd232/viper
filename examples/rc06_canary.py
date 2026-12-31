"""Publish only the deterministic synthetic result for the VP handoff test."""
import subprocess
from pathlib import Path

from viper.storage import ArtifactStore

assert Path("lean/.lake").is_symlink()
assert Path("lean/.lake").is_dir()
assert not subprocess.check_output(
    ["git", "ls-files", "--others", "--exclude-standard", "--", "lean/.lake", ".venv"]
)
ArtifactStore(Path.cwd()).write(
    {"benchmarks/ignore01/verified.json": b'{"synthetic":true,"sum":55}\n'},
    destination="local",
)
