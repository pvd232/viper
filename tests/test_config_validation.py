"""Test project-defined configuration classes and their accepted values."""

import hashlib
import sys
from pathlib import Path
from types import ModuleType

import pytest
from pydantic import ValidationError

from tests.fixtures import artifact_loader_ref
from viper import config
from viper._config.validation import (
    ConfigValidationError,
    instantiate_config,
    load_config_type,
    verify_config_type_bytes,
)
from viper.config import ConfigTypeRef
from viper.execution._stage import StageProcessInterrupted
from viper.outputs import OutputSpec


def test_output_spec_rejects_a_storage_path_outside_its_declared_path() -> None:
    """Bind the retained path to the run-owned output path."""
    with pytest.raises(ValidationError, match="differs from its declared path"):
        OutputSpec(
            path="experiments/example/runs/baseline/"
            "01JABCDEFGHJKMNPQRSTVWXYZ0/artifacts/train/model/result.bin",
            relative_path="parameters.bin",
            loader=artifact_loader_ref("project/loaders/parameters.py"),
            data_role="train",
        )


def _model_file(tmp_path: Path) -> tuple[Path, bytes]:
    """Write one constrained training-config class for focused tests."""
    raw = (
        b"from pydantic import Field\n"
        b"from viper import config\n\n"
        b"class TinyTrainConfig(config.TrainConfig):\n"
        b"    epochs: int = Field(gt=0)\n"
        b"    learning_rate: float = Field(gt=0)\n"
    )
    path = tmp_path / "tiny_train_config.py"
    path.write_bytes(raw)
    return path, raw


def _reference(raw: bytes) -> ConfigTypeRef:
    """Identify the exact config-type bytes written by the test."""
    return ConfigTypeRef(
        owner="workspace",
        path="project/config/tiny_train.py",
        symbol="TinyTrainConfig",
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
    )


def test_config_type_validates_project_fields(tmp_path: Path) -> None:
    """Validate supplied values through the selected training category."""
    path, raw = _model_file(tmp_path)

    validated = instantiate_config(
        path,
        _reference(raw),
        config.TrainConfig.model_validate({"epochs": 2, "learning_rate": 0.1}),
        config.TrainConfig,
    )

    assert validated.model_dump()["epochs"] == 2
    assert validated.model_dump()["learning_rate"] == 0.1


def test_config_type_rejects_invalid_project_values(tmp_path: Path) -> None:
    """Propagate project Pydantic constraints for an invalid config value."""
    path, raw = _model_file(tmp_path)

    with pytest.raises(ValidationError, match="greater than 0"):
        instantiate_config(
            path,
            _reference(raw),
            config.TrainConfig.model_validate({"epochs": 0, "learning_rate": 0.1}),
            config.TrainConfig,
        )


def test_config_type_rejects_implicit_defaults(tmp_path: Path) -> None:
    """Require every effective project-model value in the frozen mapping."""
    raw = (
        b"from viper import config\n\n"
        b"class DefaultedTrainConfig(config.TrainConfig):\n"
        b"    epochs: int\n"
        b"    dropout: float = 0.1\n"
    )
    path = tmp_path / "defaulted.py"
    path.write_bytes(raw)
    reference = ConfigTypeRef(
        owner="workspace",
        path="project/config/defaulted.py",
        symbol="DefaultedTrainConfig",
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
    )

    with pytest.raises(ConfigValidationError, match="every effective"):
        instantiate_config(
            path,
            reference,
            config.TrainConfig.model_validate({"epochs": 2}),
            config.TrainConfig,
        )


def test_config_type_rejects_type_coercion(tmp_path: Path) -> None:
    """Keep project field types identical to the frozen JSON value types."""
    path, raw = _model_file(tmp_path)

    with pytest.raises(ValidationError):
        instantiate_config(
            path,
            _reference(raw),
            config.TrainConfig.model_validate({"epochs": "2", "learning_rate": 0.1}),
            config.TrainConfig,
        )


def test_config_type_round_trips_json_arrays_as_tuples(tmp_path: Path) -> None:
    """Validate immutable tuple fields from their persisted JSON-array form."""
    raw = (
        b"from viper import config\n\n"
        b"class TupleTrainConfig(config.TrainConfig):\n"
        b"    splits: tuple[str, ...]\n"
    )
    path = tmp_path / "tuple_config.py"
    path.write_bytes(raw)
    reference = ConfigTypeRef(
        owner="workspace",
        path="project/config/tuple_config.py",
        symbol="TupleTrainConfig",
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
    )
    frozen = config.TrainConfig.model_validate({"splits": ["fit", "tune"]})

    instantiated = instantiate_config(
        path,
        reference,
        frozen,
        config.TrainConfig,
    )

    assert instantiated.model_dump(mode="json")["splits"] == ["fit", "tune"]
    assert getattr(instantiated, "splits") == ("fit", "tune")


def test_config_type_requires_the_stage_specific_base(tmp_path: Path) -> None:
    """Reject a selected class outside the training config category."""
    path = tmp_path / "wrong.py"
    path.write_text(
        'class WrongConfig:\n    """Uses no VIPER config category."""\n',
        encoding="utf-8",
    )

    with pytest.raises(ConfigValidationError, match="subclass TrainConfig"):
        with load_config_type(path, "WrongConfig", config.TrainConfig):
            pass


def test_config_type_reports_import_failure(tmp_path: Path) -> None:
    """Report an exception raised while importing the selected project file."""
    path = tmp_path / "broken.py"
    path.write_text(
        'raise RuntimeError("broken import")\n',
        encoding="utf-8",
    )

    with pytest.raises(ConfigValidationError, match="raised during import"):
        with load_config_type(path, "BrokenConfig", config.TrainConfig):
            pass


def test_config_type_loads_modules_that_define_dataclasses(tmp_path: Path) -> None:
    """Register the temporary module while standard decorators inspect it."""
    path = tmp_path / "dataclass_config.py"
    path.write_text(
        "from dataclasses import dataclass\n"
        "from viper import config\n\n"
        "@dataclass(frozen=True)\n"
        "class Helper:\n"
        "    label: str\n\n"
        "class DataclassTrainConfig(config.TrainConfig):\n"
        "    epochs: int\n",
        encoding="utf-8",
    )

    with load_config_type(path, "DataclassTrainConfig", config.TrainConfig) as model:
        assert model.model_validate({"epochs": 2}).model_dump()["epochs"] == 2


def test_config_type_rejects_tampered_bytes(tmp_path: Path) -> None:
    """Reject implementation bytes that differ from the frozen reference."""
    _, raw = _model_file(tmp_path)
    reference = _reference(raw)

    with pytest.raises(ConfigValidationError, match="byte count"):
        verify_config_type_bytes(reference, raw + b"# changed\n")


def test_config_validation_preserves_cwd_and_workspace_import_scope(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Validate in the caller's cwd, temporarily resolving the selected workspace."""
    root = tmp_path / "workspace"
    caller = tmp_path / "caller"
    root.mkdir()
    caller.mkdir()
    monkeypatch.chdir(caller)
    (root / "config_helpers.py").write_text(
        "def positive(value):\n    assert value > 0\n    return value\n"
    )
    raw = (
        "from pathlib import Path\n"
        "import sys\n"
        "import config_helpers\n"
        "from pydantic import field_validator\n"
        "from viper import config\n"
        "class TinyTrainConfig(config.TrainConfig):\n"
        "    epochs: int\n"
        "    @field_validator('epochs')\n"
        "    @classmethod\n"
        "    def check(cls, value):\n"
        "        assert sys.modules['config_helpers'] is config_helpers\n"
        f"        assert Path.cwd() == Path({str(caller)!r})\n"
        "        return config_helpers.positive(value)\n"
    ).encode()
    path = root / "config_type.py"
    path.write_bytes(raw)
    previous = ModuleType("config_helpers")
    monkeypatch.setitem(sys.modules, "config_helpers", previous)
    original_path = list(sys.path)

    result = instantiate_config(
        path,
        _reference(raw),
        config.TrainConfig.model_validate({"epochs": 2}),
        config.TrainConfig,
        import_root=root,
    )

    assert result.model_dump()["epochs"] == 2
    assert Path.cwd() == caller
    assert sys.path == original_path
    assert sys.modules["config_helpers"] is previous


@pytest.mark.parametrize("status", ["cancelled", "preempted"])
def test_config_validation_propagates_interruption(tmp_path: Path, status: str) -> None:
    """Preserve coordinator interruption instead of reporting invalid config."""
    raw = (
        "from pydantic import model_validator\n"
        "from viper import config\n"
        "from viper.execution._stage import StageProcessInterrupted\n"
        "class TinyTrainConfig(config.TrainConfig):\n"
        "    @model_validator(mode='after')\n"
        "    def interrupt(self):\n"
        f"        raise StageProcessInterrupted({status!r})\n"
    ).encode()
    path = tmp_path / "interrupt.py"
    path.write_bytes(raw)

    with pytest.raises(StageProcessInterrupted) as caught:
        instantiate_config(
            path, _reference(raw), config.TrainConfig(), config.TrainConfig
        )
    assert caught.value.outcome == status
