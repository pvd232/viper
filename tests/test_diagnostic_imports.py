"""Keep parent-only dependencies out of diagnostic worker startup."""

import sys

from viper import _subprocess as subprocess


def test_fresh_diagnostic_worker_imports() -> None:
    """Check a valid loader and import a metric exception without stage machinery."""
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
from typing import get_type_hints

before = set(sys.modules)
from viper._modules import verify_artifact_loader_bytes
from viper._workers import diagnostic
from viper.diagnostics import ZeroNorm, plan, source
from viper.references import CallableRef, _FileIdentity

raw = b"def load(file): return file"
identity = _FileIdentity._from_bytes(raw)
loader = CallableRef(path="loader.py", symbol="load", **identity.model_dump())
verify_artifact_loader_bytes(loader, raw)

assert ZeroNorm is diagnostic.ZeroNorm
assert get_type_hints(plan) and get_type_hints(source)
parent = {
    "viper.authoring", "viper.evidence", "viper.catalog", "httpx",
    "viper.artifact_loaders", "viper.reuse", "viper.runs", "viper.runtime",
}
unexpected = parent.intersection(set(sys.modules) - before)
assert not unexpected, unexpected
""",
        ],
        check=True,
    )
