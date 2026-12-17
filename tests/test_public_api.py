"""Check public operation resolution and installed type metadata."""

from importlib import resources

import viper
import viper.api as api


def test_api_exports_and_registries_are_complete() -> None:
    """Resolve every exported name and every declared API operation."""
    for name in api.__all__:
        assert name.isidentifier()
        assert getattr(api, name) is not None
    assert all(name.isidentifier() for name in api.SCHEMA_REGISTRY)
    assert tuple(api.REQUEST_REGISTRY) == api.OPERATIONS
    assert tuple(api.HANDLER_REGISTRY) == api.OPERATIONS
    assert {"APIModel", "EnvDoctorSuccess", "env_doctor"} <= set(api.__all__)


def test_installed_package_declares_inline_type_information() -> None:
    """Ship the PEP 561 marker beside VIPER's inline type annotations."""
    assert resources.files(viper).joinpath("py.typed").is_file()
