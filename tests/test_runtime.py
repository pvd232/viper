"""Tests for active Python-environment observation and diagnosis."""

from __future__ import annotations

import csv
import inspect
import random
from dataclasses import fields, is_dataclass
from importlib import import_module
from pathlib import Path

import numpy as np
import pytest
from pydantic import TypeAdapter, ValidationError

import viper.runtime as runtime
from viper.randomness import (
    MainProcessRNGState,
    capture_main_process_rng,
    restore_main_process_rng,
)


def test_numpy_framework_defaults_without_changing_serialized_identity() -> None:
    """Default construction retains the explicit canonical framework discriminator."""
    implicit = runtime.NumPyReproducibilitySpec()
    explicit = runtime.NumPyReproducibilitySpec(framework="numpy")
    assert implicit == explicit
    assert implicit.model_dump_json() == explicit.model_dump_json()
    assert implicit.model_dump()["framework"] == "numpy"
    adapter = TypeAdapter(runtime.RuntimeSpec)
    assert isinstance(
        adapter.validate_json(implicit.model_dump_json()),
        runtime.NumPyReproducibilitySpec,
    )
    assert isinstance(
        adapter.validate_json(runtime.JaxReproducibilitySpec().model_dump_json()),
        runtime.JaxReproducibilitySpec,
    )
    with pytest.raises(ValidationError):
        runtime.NumPyReproducibilitySpec.model_validate({"framework": "jax"})


class _Distribution:
    """Supply the metadata interface used by importlib.metadata distributions."""

    def __init__(self, name: str, version: str, root: Path) -> None:
        self.metadata = {"Name": name}
        self.version = version
        self.root = root

    def locate_file(self, path: str) -> Path:
        """Resolve a package-relative path below the test installation root."""
        return self.root / path


def _install_conflict(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> tuple[Path, ...]:
    """Install two synthetic cffi versions at distinct search roots."""
    roots = (tmp_path / "first-site", tmp_path / "second-site")
    distributions = (
        _Distribution("cffi", "1.16.0", roots[0]),
        _Distribution("CFFI", "1.17.0", roots[1]),
    )
    monkeypatch.setattr(
        runtime.importlib.metadata,
        "distributions",
        lambda: distributions,
    )
    monkeypatch.setattr(runtime.sys, "executable", str(tmp_path / "bin/python"))
    monkeypatch.setattr(runtime.sys, "path", [str(root) for root in roots])
    return roots


def test_python_env_conflict_reports_actionable_locations(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Name every conflicting version, root, interpreter, and search path."""
    roots = _install_conflict(monkeypatch, tmp_path)

    with pytest.raises(runtime.PythonEnvironmentError) as caught:
        runtime.observe_python_env()

    message = str(caught.value)
    assert "1.16.0" in message
    assert "1.17.0" in message
    assert all(str(root) in message for root in roots)
    assert str(tmp_path / "bin/python") in message
    assert "sys.path" in message
    diagnosis = caught.value.diagnosis
    assert diagnosis.interpreter == tmp_path / "bin/python"
    assert diagnosis.search_paths == tuple(str(root) for root in roots)
    assert tuple(diagnosis.conflicts) == ("cffi",)
    assert diagnosis.violations == ("conflicting_versions",)


def test_python_env_rejects_an_empty_distribution_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Report the existing no-distributions rule through the shared diagnosis."""
    monkeypatch.setattr(runtime.importlib.metadata, "distributions", lambda: ())

    diagnosis = runtime.diagnose_python_env()

    assert diagnosis.healthy is False
    assert diagnosis.violations == ("no_distributions",)
    with pytest.raises(runtime.PythonEnvironmentError) as caught:
        runtime.observe_python_env()
    assert caught.value.diagnosis == diagnosis


def test_python_env_preserves_the_active_interpreter_symlink(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Report the active venv entrypoint rather than its base-runtime target."""
    target = tmp_path / "base/python"
    target.parent.mkdir()
    target.touch()
    executable = tmp_path / "venv/bin/python"
    executable.parent.mkdir(parents=True)
    executable.symlink_to(target)
    monkeypatch.setattr(runtime.sys, "executable", str(executable))
    monkeypatch.setattr(
        runtime.importlib.metadata,
        "distributions",
        lambda: (_Distribution("example", "1.0", tmp_path / "site-packages"),),
    )

    diagnosis = runtime.diagnose_python_env()

    assert diagnosis.interpreter == executable


def test_scalar_alternatives_reject_legacy_cpu_and_numpy_records() -> None:
    """A CPU request, a CPU observation and a NumPy reading have no payload."""
    for schema, tag, legacy in (
        (runtime.ComputeSpec, "cpu", {"kind": "cpu"}),
        (runtime.ComputeBackendContext, "cpu", {"kind": "cpu", "device": "cpu"}),
        (
            runtime.ObservedRuntimeControls,
            "numpy",
            {"framework": "numpy", "backend": "cpu"},
        ),
    ):
        adapter: TypeAdapter[object] = TypeAdapter(schema)
        assert adapter.validate_python(tag) == tag
        with pytest.raises(ValidationError):
            adapter.validate_python(legacy)
    with pytest.raises(ValidationError):
        invalid: dict[str, object] = {"model": "L4", "count": 0}
        runtime.CUDAComputeSpec.model_validate(invalid)


def test_diagnosis_is_derived_and_same_version_roots_are_unambiguous(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Changing roots preserves a pin, while changing a version prevents a pin."""
    entries = [
        _Distribution("package", "1", tmp_path / root) for root in ("one", "two")
    ]
    monkeypatch.setattr(
        runtime.importlib.metadata, "distributions", lambda: iter(entries)
    )
    diagnosis = runtime.diagnose_python_env()
    assert len(diagnosis.distributions) == 2
    assert diagnosis.healthy and not diagnosis.conflicts
    assert runtime.observe_python_env().distributions == (("package", "1"),)
    entries[1].version = "2"
    conflict = runtime.diagnose_python_env()
    assert not conflict.healthy
    assert conflict.conflicts["package"] == conflict.distributions
    with pytest.raises(ValidationError):
        runtime.PythonEnvironmentDiagnosis.model_validate(
            {**conflict.model_dump(), "healthy": True}
        )
    with pytest.raises(ValidationError, match="unique"):
        runtime.PythonEnvSpec(
            python_version="3.14", distributions=(("package", "1"), ("package", "2"))
        )


def test_checkpoint_restores_pending_uint32_and_legacy_gaussian() -> None:
    """Round-trip real partially consumed streams through the reduced wire schema."""
    python_state = random.getstate()
    numpy_state = np.random.get_state()
    try:
        generator = np.random.Generator(np.random.PCG64(7))
        generator.integers(0, 2**32, dtype=np.uint32)
        np.random.seed(7)
        np.random.standard_normal()
        random.seed(7)
        random.gauss(0, 1)
        saved = capture_main_process_rng(
            {"training": generator}, capture_legacy_global=True, capture_torch=False
        )
        assert saved.numpy_generators["training"].has_uint32 == 1
        assert saved.numpy_legacy is not None and saved.numpy_legacy.has_gaussian == 1
        assert saved.python.gaussian_cache is not None
        decoded = MainProcessRNGState.model_validate_json(saved.model_dump_json())
        assert decoded == saved

        def draw() -> tuple[bytes, bytes, float]:
            return (
                generator.integers(0, 2**32, 9, dtype=np.uint32).tobytes(),
                np.random.standard_normal(7).tobytes(),
                random.gauss(0, 1),
            )

        expected = draw()
        restore_main_process_rng(decoded, {"training": generator})
        assert draw() == expected
    finally:
        random.setstate(python_state)
        np.random.set_state(numpy_state)


def test_runtime_interfaces_match_lean() -> None:
    """Check live fields, inherited slots and failure constructors against Lean."""
    source = Path(__file__).parents[1] / "docs/reference/runtime-interfaces.csv"
    with source.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    observed: dict[frozenset[str], str] = {}
    for row in rows:
        module = import_module("viper." + row["module"][:-3].replace("/", "."))
        name = row["record"]
        record = getattr(module, name)
        if issubclass(record, BaseException):
            if record.__init__ is ValueError.__init__:
                names = ["args"]
            else:
                names = list(inspect.signature(record).parameters)
        elif is_dataclass(record):
            names = [field.name for field in fields(record)]
        else:
            names = list(record.model_fields)
        assert names == row["fields"].split(), name
        signature = frozenset(names)
        assert signature not in observed, (name, observed.get(signature))
        observed[signature] = name
    assert len(observed) == len(rows) > 0
