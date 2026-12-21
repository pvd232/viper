"""The array frontends must agree on strict aligned arithmetic."""

import json
from dataclasses import replace
from fractions import Fraction
from io import BytesIO
from typing import Any, cast

import jax.numpy as jnp
import numpy as np
import pytest
import torch

from tests import _compiler as legacy
from viper import _metric_call, _metric_numpy, _portable_numpy, compiler, metrics
from viper import _portable_tree as tree
from viper.artifact_values import _FileObject
from viper.config import MetricConfig
from viper.evidence import VerificationError
from viper.references import _FileIdentity


def _groups(convert, data=((3, 4), (2, 1))):
    matrix = np.asarray(data, dtype="<f4")
    raw = matrix.tobytes()
    file = _FileObject(_FileIdentity._from_bytes(raw), lambda: BytesIO(raw))
    return tuple(
        legacy.Group(file, ("p", "q"), (i,), convert(row))
        for i, row in enumerate(matrix)
    )


def _mixed(x, y):
    u = x + y
    v = x - y
    return {
        "a": u.sum(),
        "b": v.mean(),
        "c": (u * v).sum(),
        "d": (x / y)[0],
        "e": (u**2).sum(),
        "f": u @ v,
        "g": (x * y).prod(),
        "h": (u / v).sum(),
    }


@pytest.mark.parametrize("convert", [np.asarray, torch.as_tensor, jnp.asarray])
def test_aligned_arithmetic(convert):
    """Check all three checked frontends against independent rational values."""
    x, y = _groups(convert)
    result = legacy.evaluate(_mixed, x=x, y=y)
    assert result.status == "certified"
    assert isinstance(result.evidence, _metric_call.PortableObservation)
    assert result.evidence.exact == tuple(
        zip(
            "abcdefgh",
            (10, 2, 20, Fraction(3, 2), 50, 20, 24, Fraction(20, 3)),
            strict=True,
        )
    )


def test_strict_projection():
    """Fail before selecting a safe cell from a partially defined quotient."""

    def first(a, b):
        return (a / b)[0]

    a, b = _groups(np.asarray, ((3, 4), (2, 0)))
    with pytest.raises(VerificationError, match="VR-SOURCE rejected by Lean"):
        legacy.evaluate(first, a=a, b=b)


def test_external_bindings_outside_zip_and_map():
    """Shadow x and y only inside the bodies that bind them."""
    x = tree.ScalarInput(binding="x")
    y = tree.ScalarInput(binding="y")
    lhs = tree.Coordinates(vector=tree.VectorInput(binding="a", axis=("p", "q")))
    rhs = tree.Coordinates(vector=tree.VectorInput(binding="y", axis=("p", "q")))
    zipped = tree.ZipWith(
        left=lhs, right=rhs, body=tree.Binary(op="add", left=x, right=y)
    )
    mapped = tree.Map(source=zipped, body=tree.Power(base=x, exponent=2))
    total = tree.Binary(op="sub", left=tree.Reduce(op="sum", source=mapped), right=x)
    assert tuple(_metric_numpy._uses(total)) == ("a", "y", "x")


def test_group_reductions():
    """Reduce selected columns before applying a negative vector power."""

    def columns(a):
        total = a.sum(axis=0)
        products = a.prod(axis=0)
        return ((total + products) ** -1).sum()

    x, y = _groups(np.asarray)
    a = replace(x, value=np.stack([x.value, y.value]), rows=(0, 1))
    answer = legacy.evaluate(columns, a=a)
    assert isinstance(answer.evidence, _metric_call.PortableObservation)
    assert answer.evidence.exact == (("value", Fraction(1, 11) + Fraction(1, 9)),)


def test_builders_match_frontend():
    """Require identical V2 formulas for explicit and captured arithmetic."""
    axis = ("p", "q")
    x, y = (compiler.input(name, axis) for name in ("x", "y"))

    def compare(fn, expressions):
        sample = np.array([3, 4], dtype="<f4")
        trace = _portable_numpy.capture(fn, {"x": sample, "y": sample}, axis=axis)
        assert {
            k: json.loads(value.to_bytes()) for k, value in expressions.items()
        } == {
            k: {"version": 2, "expression": node.model_dump(mode="json")}
            for k, node in trace.fields
        }

    compare(_mixed, _mixed(x, y))


def test_mean_distance_and_strict_axes():
    """Reject accidental broadcasting, duplicate rows and swapped axes."""
    axis = ("p", "q")
    a = compiler.rows("A", axis, (4, 9, 12)).mean(axis=0)
    b = compiler.input("b", axis)
    distance = ((a - b) ** 2).sum()
    assert json.loads(distance.to_bytes())["expression"] == {
        "op": "squaredDistance",
        "left": {
            "op": "mean",
            "source": {"op": "select", "binding": "A", "positions": [4, 9, 12]},
        },
        "right": {"op": "vectorInput", "axis": ["p", "q"], "binding": "b"},
    }
    with pytest.raises(ValueError, match="ordered coordinates"):
        a + compiler.input("bad", tuple(reversed(axis)))
    with pytest.raises(ValueError, match="duplicate source position"):
        compiler.rows("A", axis, (1, 1))
    with pytest.raises(ValueError, match="shape"):
        b + 1
    with pytest.raises(TypeError, match="truth value"):
        bool(a + b)


def test_exact_scalar_operators():
    """Preserve literal fractions, reflected operands and negative exponents."""
    x = compiler.scalar("x")
    half = compiler.literal(Fraction(1, 2))
    formula = (1 - x) ** -2 + half * x / (x + 3)
    root = json.loads(formula.to_bytes())["expression"]
    assert root["left"]["exponent"] == -2
    assert root["right"]["left"]["left"]["value"] == {"numerator": 1, "denominator": 2}
    with pytest.raises(TypeError, match="Fraction"):
        compiler.literal(cast(Any, 0.5))


def test_public_metric_round_trip(tmp_path, monkeypatch):
    """Recheck a certified arithmetic result after registry reload."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").touch()

    def score(x, y):
        a = x.mean(axis=0)
        b = y.mean(axis=0)
        return {"ratio": ((a + b) / (a - b)).sum()}

    data = np.asarray(((3, 4), (2, 1)), dtype="<f4")
    groups = metrics.select_rows(
        tuple(row.tobytes() for row in data),
        columns=("p", "q"),
        selections={"x": (0,), "y": (1,)},
        source="array-primitives",
    )
    result = metrics.evaluate(score, **groups)
    assert isinstance(result, metrics.Result)
    assert result.exact("ratio") == Fraction(20, 3)
    assert metrics.load(result.ref).exact("ratio") == Fraction(20, 3)


def _positional(*values):
    return values[0].sum()


def _keywords(**values):
    return values["x"].sum()


@pytest.mark.parametrize("fn", [_positional, _keywords])
def test_variadic_reuse(fn, tmp_path, monkeypatch):
    """Guard each caller operand, without hashing temporary bind containers."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").touch()
    value = np.asarray([3, 4], dtype="<f4")
    args, kwargs = ((value,), {}) if fn is _positional else ((), {"x": value})
    preview = metrics.compile(fn, *args, **kwargs)
    assert isinstance(preview, _metric_call._Preview)
    assert not preview.eligible
    direct = metrics.evaluate(fn, *args, **kwargs)
    repeated = metrics.evaluate(preview)
    assert isinstance(direct, metrics.Result) and isinstance(repeated, metrics.Result)
    assert direct.status == repeated.status == "native"
    assert direct.value == repeated.value == 7.0
    assert direct.ref != repeated.ref
    assert metrics.load(direct.ref).value == direct.value
    value[0] = 2
    with pytest.raises(VerificationError, match="stale compilation"):
        metrics.evaluate(preview)


def _numpy_ops(x, y):
    return np.matmul(x, y) + np.power(x, 2).sum() + np.true_divide(x, y).sum()


def _torch_ops(x, y):
    return torch.matmul(x, y) + torch.pow(x, 2).sum() + torch.true_divide(x, y).sum()


def _jax_ops(x, y):
    return jnp.matmul(x, y) + jnp.power(x, 2).sum() + jnp.true_divide(x, y).sum()


@pytest.mark.parametrize(
    "backend,fn", [("numpy", _numpy_ops), ("torch", _torch_ops), ("jax", _jax_ops)]
)
def test_public_vector_backend(backend, fn, tmp_path, monkeypatch):
    """Run equivalent framework functions on source-bound vectors end to end."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").touch()
    data = np.asarray(((3, 4), (2, 1)), dtype="<f4")
    selected = metrics.select_rows(
        tuple(map(bytes, data)),
        columns=("p", "q"),
        selections={"x": (0,), "y": (1,)},
        source="vector",
        backend=backend,
        shape="vector",
    )
    preview = metrics.compile(fn, **selected)
    assert isinstance(preview, _metric_call._Preview)
    assert preview.eligible
    assert metrics.evaluate(preview).exact("value") == Fraction(81, 2)


def test_public_scalar_shape(tmp_path, monkeypatch):
    """Only explicitly requested single-cell selections become scalars."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").touch()

    def ratio(x, y):
        return x / y

    data = np.asarray(((3,), (2,)), dtype="<f4")
    selected = metrics.select_rows(
        tuple(map(bytes, data)),
        columns=("p",),
        selections={"x": (0,), "y": (1,)},
        source="scalar",
        shape="scalar",
    )
    assert metrics.evaluate(ratio, **selected).exact("value") == Fraction(3, 2)


@pytest.mark.parametrize(
    "options",
    [
        {"shape": "vector"},
        {"shape": "scalar"},
        {"backend": "unknown"},
        {"shape": "unknown"},
    ],
)
def test_invalid_selections(options):
    """Reject invalid backend names, shape names and incompatible ranks."""
    data = np.asarray(((3, 4), (2, 1)), dtype="<f4")
    with pytest.raises(VerificationError):
        metrics.select_rows(
            tuple(map(bytes, data)),
            columns=("p", "q"),
            selections={"x": (0, 1)},
            source="invalid",
            **options,
        )


@pytest.mark.parametrize("group", [(0, 0, 1), (1, 0)])
def test_distinct_mean_members(group):
    """Require the same ordered, unique selections at both public kernels."""
    data = np.asarray(((3, 4), (2, 1)), dtype="<f4")
    with pytest.raises(ValueError, match="strictly increasing"):
        compiler.mean_products(data, [(group, (0,))])


def _mse(predictions, targets):
    return ((predictions - targets) ** 2).mean()


def _stage_handle(path, fn=_mse):
    sink = metrics.MeasurementSink(
        path,
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ0",
        attempt_id=1,
        stage_id="train",
        metric_id="loss",
    )
    return metrics.MetricHandle(fn, sink, metrics._MetricInputs(MetricConfig()))


@pytest.mark.usefixtures("metric_workspace")
@pytest.mark.parametrize("convert", [np.asarray, torch.as_tensor, jnp.asarray])
def test_certified_live_vectors(convert, tmp_path):
    """Compute MSE on actual binary32 words and retain them across mutations."""
    data = np.array([[0.1, 0.2, 0.7], [0.0, 0.3, 0.9]], dtype="<f4")
    expected = sum((Fraction(float(x)) - Fraction(float(y))) ** 2 for x, y in data.T)
    predictions, targets = map(convert, data)
    if convert is torch.as_tensor:
        predictions.requires_grad_(True)
    result = _stage_handle(tmp_path / "loss").evaluate(
        predictions, targets=targets, require_certified=True, step=7
    )
    data.fill(0)
    for saved in (result, metrics.load(result.ref)):
        assert saved.status == "certified"
        assert saved.exact("value") == expected / 3
        assert saved.step == 7


def test_live_snapshot_bindings():
    """Honor repeated object identity and detect even a signed zero change."""
    x = torch.zeros(2)
    (first,), kwargs = _metric_call.snapshot_inputs((x,), {"other": x})
    assert first is kwargs["other"]
    x[0] = -0.0
    with pytest.raises(VerificationError, match="differs from source"):
        first.check()


@pytest.mark.usefixtures("metric_workspace")
def test_certified_live_rejections(tmp_path):
    """Reject unaligned or inexact inputs before any native call or recording."""
    path = tmp_path / "loss"
    handle = _stage_handle(path)
    x = torch.ones(2)
    for y in (
        x.double(),
        x.reshape(1, 2),
        x[:1],
        torch.tensor([1.0, float("nan")]),
        x.numpy(),
    ):
        with pytest.raises(VerificationError):
            handle.evaluate(x, y, require_certified=True)
    calls = []

    def unsupported(value):
        calls.append(value)
        return value.sum()

    with pytest.raises(metrics.MetricError, match="certification required"):
        _stage_handle(path, unsupported).evaluate(x, require_certified=True)
    assert not calls and not path.exists()
