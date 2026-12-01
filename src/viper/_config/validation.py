"""Verify workspace config classes and validate frozen config values."""

from __future__ import annotations

import inspect
import json
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path
from typing import cast

from pydantic import JsonValue

from .._modules import load_module
from ..config import (
    BuildConfig,
    Config,
    ConfigTypeRef,
    DiagnosticConfig,
    EmbedConfig,
    EvalConfig,
    HttpConfig,
    MetricConfig,
    TrainConfig,
)
from ..references import mismatch

BUILTIN_CONFIG_TYPES = {
    model.__name__: model
    for model in (
        Config,
        BuildConfig,
        EmbedConfig,
        TrainConfig,
        EvalConfig,
        MetricConfig,
        HttpConfig,
        DiagnosticConfig,
    )
}


class ConfigValidationError(RuntimeError):
    """Report an invalid config identity, class, or value."""


def verify_config_type_bytes(
    reference: ConfigTypeRef,
    raw: bytes,
) -> None:
    """Compare retrieved config-type bytes with their frozen identity."""
    if reference.owner == "viper":
        return
    if difference := mismatch(raw, reference.bytes, reference.sha256):
        raise ConfigValidationError(
            f"config type {difference[0]} differs from its reference"
        )


@contextmanager
def load_config_type(
    path: Path,
    symbol: str,
    expected_base: type[Config],
    *,
    import_root: Path | None = None,
) -> Iterator[type[Config]]:
    """Load a selected config class while retaining its workspace import scope."""
    with ExitStack() as imports:
        try:
            module, _ = imports.enter_context(load_module(path, root=import_root))
        except Exception as exc:
            raise ConfigValidationError(
                "config type module raised during import"
            ) from exc
        value = getattr(module, symbol, None)
        if not isinstance(value, type) or not issubclass(value, expected_base):
            raise ConfigValidationError(
                f"config type must subclass {expected_base.__name__}"
            )
        yield cast(type[Config], value)


def instantiate_config(
    path: Path,
    reference: ConfigTypeRef,
    config: Config,
    expected_base: type[Config],
    *,
    import_root: Path | None = None,
) -> Config:
    """Validate exact frozen values through their config class in the caller process."""
    verify_config_type_bytes(reference, path.read_bytes())
    with (
        load_config_type(path, reference.symbol, expected_base, import_root=import_root)
        if reference.owner == "workspace"
        else nullcontext(_installed_config_type(reference.symbol, expected_base))
    ) as model:
        frozen = cast(dict[str, JsonValue], config.model_dump(mode="json"))
        validated = model.model_validate_json(json.dumps(frozen), strict=True)
        effective = cast(dict[str, JsonValue], validated.model_dump(mode="json"))
        if effective != frozen:
            raise ConfigValidationError(
                "frozen config must contain every effective workspace-model value"
            )
        return validated


def config_type_path(
    repository_root: Path,
    reference: ConfigTypeRef,
) -> Path:
    """Resolve a config-type path against its declared source owner."""
    base = (
        repository_root.resolve()
        if reference.owner == "workspace"
        else Path(inspect.getfile(Config)).resolve().parent
    )
    path = (base / reference.path).resolve()
    if not path.is_relative_to(base):
        raise ConfigValidationError("config type escapes its source root")
    return path


def _installed_config_type(
    symbol: str,
    expected_base: type[Config],
) -> type[Config]:
    """Resolve a built-in config type from the installed VIPER package."""
    value = BUILTIN_CONFIG_TYPES.get(symbol)
    if not isinstance(value, type) or not issubclass(value, expected_base):
        raise ConfigValidationError(
            f"config type must subclass {expected_base.__name__}"
        )
    return cast(type[Config], value)
