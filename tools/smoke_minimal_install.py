"""Exercise an installed VIPER distribution outside its source tree."""

import importlib.metadata
import importlib.util
import tempfile
import tomllib
from pathlib import Path


def main() -> None:
    """Check absent optional dependencies and verified local artifact access."""
    project = tomllib.loads(
        (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text()
    )["project"]
    mandatory = {
        requirement.split(">=")[0].split("==")[0]
        for requirement in project["dependencies"]
    }
    for distribution, module in (
        ("google-cloud-storage", "google"),
        ("huggingface_hub", "huggingface_hub"),
        ("transformers", "transformers"),
        ("torchdata", "torchdata"),
        ("torch", "torch"),
    ):
        if distribution not in mandatory and not (
            distribution == "huggingface_hub" and "transformers" in mandatory
        ):
            assert importlib.util.find_spec(module) is None, module

    from viper import api, execution  # noqa: PLC0415
    from viper.storage import ArtifactStore  # noqa: PLC0415

    assert api.OPERATIONS and execution.run
    with tempfile.TemporaryDirectory() as directory:
        store = ArtifactStore(Path(directory))
        reference = store.write({"evidence.bin": b"evidence"})["evidence.bin"]
        assert store.read(reference) == b"evidence"
    print(f"Installed distributions: {len(list(importlib.metadata.distributions()))}")


if __name__ == "__main__":
    main()
