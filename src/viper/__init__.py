"""VIPER package."""

from . import _deferred

__all__ = ["Artifact", "artifact"]


def __getattr__(name: str) -> object:
    """Load saved-output access only when requested by a caller."""
    if name == "Artifact":
        return _deferred.artifact_values.Artifact
    if name == "artifact":
        return _deferred.artifacts.artifact
    raise AttributeError(f"module 'viper' has no attribute {name!r}")
