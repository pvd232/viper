"""Compare source bits, trees and exact answers across three libraries."""

from __future__ import annotations

from dataclasses import replace
from fractions import Fraction
from io import BytesIO

import jax.numpy as jnp
import numpy as np
import pytest
import torch
from pydantic import ValidationError

from tests import _compiler as portable
from tests import test_portable_jax_frontend as jx
from tests import test_portable_torch_frontend as fx
from tests.test_portable_metric_api import _numpy_groups
from tests.test_portable_numpy_frontend import NAMES, _reference, _restart
from viper._metric_call import PortableObservation
from viper.artifact_values import _FileObject
from viper.evidence import VerificationError
from viper.references import _FileIdentity


def _vector(x, y):
    return {"dist": np.sum((x - y) ** 2), "var": np.var(x, ddof=0), "q": x[1] / x[0]}


def _vectors():
    data = np.array([[3, 1], [1, 2]], dtype="<f4")
    raw = data.tobytes()
    file = _FileObject(_FileIdentity._from_bytes(raw), lambda: BytesIO(raw))
    return [portable.Group(file, ("p", "q"), (i,), row) for i, row in enumerate(data)]


@pytest.mark.parametrize("case", ["report", "vector"])
def test_three_frontends_same_math(case):
    """Compare a lost half and a one-third quotient before any binary64 rounding."""
    if case == "report":
        groups = _numpy_groups()
        names = "abcd"
        labels = NAMES
        reference = _reference(tuple(g.value for g in groups))
        assert reference[-1] == Fraction(1, 2)
        metrics = (_restart, fx.report, jx.report)
    else:
        groups = _vectors()
        names = "xy"
        labels = ("dist", "var", "q")
        reference = (Fraction(5), Fraction(1), Fraction(1, 3))
        metrics = (_vector, fx.vector, jx.vector)
    traces = []
    runtimes = set()
    for fn, convert, framework in zip(
        metrics,
        (np.asarray, torch.as_tensor, jnp.asarray),
        ("NumPy", "PyTorch", "JAX"),
        strict=True,
    ):
        args = {
            k: replace(g, value=convert(g.value))
            for k, g in zip(names, groups, strict=True)
        }
        preview = portable.compile(fn, **args)
        assert preview.route == "portable" and preview.expression is not None
        traces.append(preview.expression.trace)
        result = portable.evaluate(preview)
        assert isinstance(result.evidence, PortableObservation)
        saved = PortableObservation.model_validate_json(
            result.evidence.model_dump_json()
        )
        assert saved.framework == framework and saved.frontend_version
        assert saved.exact == tuple(zip(labels, reference, strict=True))
        assert result.fields == tuple(zip(labels, map(float, reference), strict=True))
        runtimes.add(saved.framework)
    assert len(runtimes) == 3
    assert traces[0].fields == traces[1].fields == traces[2].fields
    assert traces[0].outputs == traces[1].outputs == traces[2].outputs
    assert len({t.source_sha256 for t in traces}) == 3


def test_conflate_semantics():
    """Native reductions retain each framework's real variance correction."""

    def sample(x):
        return torch.var(x)

    def corrected(x):
        return jnp.var(x, ddof=1)

    x = _vectors()[0]
    for fn, conv in ((sample, torch.as_tensor), (corrected, jnp.asarray)):
        result = portable.evaluate(fn, x=replace(x, value=conv(x.value)))
        assert result.status == "native" and result.value == 2
    with pytest.raises(VerificationError, match="feature order"):
        portable.compile(_vector, x=x, y=replace(x, columns=("q", "p")))


def test_fabricate_frontend():
    """Changing runtime identity invalidates a stored numerical receipt."""
    x, y = _vectors()
    result = portable.evaluate(_vector, x=x, y=y)
    data = result.evidence.model_dump(mode="json")
    data["framework"] = "JAX"
    with pytest.raises(ValidationError, match="inconsistent portable evidence"):
        PortableObservation.model_validate(data)


def test_missing_framework():
    """A mixed pair cannot count as a successful single-frontend result."""
    x, y = _vectors()

    def metric(x, y):
        return x.sum() + y.sum()

    plan = portable.compile(metric, x=x, y=replace(y, value=torch.as_tensor(y.value)))
    assert (
        plan.route == "native"
        and plan.reason == "mixed_frameworks"
        and plan.expression is None
    )


def _ratio(s, t):
    return s / t


@pytest.mark.parametrize("convert", [np.asarray, torch.as_tensor, jnp.asarray])
def test_scalar_quotient(convert):
    """Read actual zero-dimensional operands and reject a denominator of zero."""
    raw = np.array([1, 3, 0], dtype="<f4").tobytes()
    source = _FileObject(_FileIdentity._from_bytes(raw), lambda: BytesIO(raw))

    def scalar(i):
        """Bind a scalar to one physical coordinate on a singleton axis."""
        value = np.frombuffer(raw, dtype="<f4")[i : i + 1].copy().reshape(())
        return portable.Group(source, ("reading",), (i,), convert(value))

    result = portable.evaluate(_ratio, s=scalar(0), t=scalar(1))
    assert isinstance(result.evidence, PortableObservation)
    assert result.evidence.exact == (("value", Fraction(1, 3)),)
    with pytest.raises(VerificationError):
        portable.evaluate(_ratio, s=scalar(0), t=scalar(2))
