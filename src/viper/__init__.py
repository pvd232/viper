"""VIPER package."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .artifact_values import Artifact
    from .artifacts import artifact

__all__ = ["Artifact", "artifact"]


def __getattr__(name: str) -> object:
    """Load saved-output access only when requested by a caller."""
    if name in __all__:
        from .artifact_values import Artifact  # noqa: PLC0415
        from .artifacts import artifact  # noqa: PLC0415

        globals().update(Artifact=Artifact, artifact=artifact)
        return globals()[name]
    raise AttributeError(f"module 'viper' has no attribute {name!r}")
