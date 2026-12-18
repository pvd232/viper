"""Mutate physical observations after Python dispatch checks, before Lean replay."""

from dataclasses import replace
from fractions import Fraction

import jax.numpy as jnp
import numpy as np
import pytest
import torch

from tests import _compiler as portable
from tests import test_portable_jax_frontend as jax_cases
from tests import test_portable_torch_frontend as torch_cases
from tests.test_portable_metric_api import _numpy_groups
from tests.test_portable_numpy_frontend import _restart
from tests.test_portable_source_validation import _vector
from viper import _metric_numpy as runtime
from viper import _portable_numpy as frontend
from viper.evidence import VerificationError


def _check(admission, observed):
    trace = replace(admission.trace, observed=observed)
    return runtime._validate_source(
        runtime._program(trace), trace.framework, admission.request
    )


@pytest.mark.parametrize(
    "metric,convert",
    [
        (_restart, np.asarray),
        (torch_cases.report, torch.as_tensor),
        (jax_cases.report, jnp.asarray),
    ],
)
def test_physical_correspondence(metric, convert):
    """Change a physical edge without touching source, V2, arity or input values."""
    args = {
        k: replace(g, value=convert(g.value))
        for k, g in zip("abcd", _numpy_groups(), strict=True)
    }
    a = portable.compile(metric, **args).expression
    assert a is not None
    t = a.trace.observed
    answers = _check(a, t)
    assert len(answers) == 7 and answers[-1][2:] == (1, 2)
    i = next(
        i
        for i, e in enumerate(t.events)
        if e.call.op in ("dot", "@dot", "dot_general", "matmul")
    )
    event = t.events[i]
    altered = event._replace(call=event.call._replace(args=event.call.args[::-1]))
    for bad in (
        t._replace(events=(*t.events[:i], altered, *t.events[i + 1 :])),
        t._replace(events=t.events[:-1]),
        t._replace(outputs=t.outputs[::-1]),
        t._replace(inputs=t.inputs[::-1]),
        t._replace(specialization=t.specialization + "!"),
        t._replace(named=False),
        t._replace(eager=1),
    ):
        with pytest.raises(VerificationError, match="VR-SOURCE"):
            _check(a, bad)


@pytest.mark.parametrize(
    "metric,convert",
    [
        (_restart, np.asarray),
        (torch_cases.report, torch.as_tensor),
        (jax_cases.report, jnp.asarray),
    ],
)
def test_physical_reduction(metric, convert):
    """Reject changed dispatch kinds, physical axes and JAX cardinalities."""
    args = {
        k: replace(g, value=convert(g.value))
        for k, g in zip("abcd", _numpy_groups(), strict=True)
    }
    a = portable.compile(metric, **args).expression
    assert a is not None
    t = a.trace.observed
    first = t.events[0]
    key = first.call.options[0][0]
    changed = first._replace(call=first.call._replace(options=((key, 1),)))
    for event in (changed, first._replace(kind="other")):
        with pytest.raises(VerificationError, match="VR-SOURCE"):
            _check(a, t._replace(events=(event, *t.events[1:])))
    if convert is jnp.asarray:
        div = t.events[1]
        assert div.call.op == "div"
        wrong = div._replace(
            call=div.call._replace(args=(div.call.args[0], 0x40000000))
        )
        with pytest.raises(VerificationError, match="VR-SOURCE"):
            _check(a, t._replace(events=(first, wrong, *t.events[2:])))


def test_physical_literals():
    """Check JAX binary32 constants while retaining the original Python fraction."""

    def metric(x):
        return (x[1] + 0.1) + (-0.0)

    a = portable.compile(metric, x=_vector(jnp.asarray)).expression
    assert a is not None
    t = a.trace.observed
    assert _check(a, t)[0][2:] == (Fraction(1) + Fraction(0.1)).as_integer_ratio()
    assert t.events[-1].call.args[1] == 0x80000000
    event = t.events[-2]
    assert event.call.args[1] == 0x3DCCCCCD
    bad = event._replace(
        call=event.call._replace(args=(event.call.args[0], 0x3DCCCCCE))
    )
    with pytest.raises(VerificationError, match="VR-SOURCE"):
        _check(a, t._replace(events=(*t.events[:-2], bad, t.events[-1])))


def test_swallowed_tensor_probe(monkeypatch):
    """Even if the tracer swallows an eager fault, the dispatch counter must reject."""
    real = torch.fx.symbolic_trace

    def probe(fn):
        try:
            torch.ones(1)
        except VerificationError:
            pass
        return real(fn)

    monkeypatch.setattr(torch.fx, "symbolic_trace", probe)
    with pytest.raises(VerificationError, match="VR-TORCH"):
        frontend.capture(
            torch_cases.vector,
            {"x": np.ones(2, "f"), "y": np.ones(2, "f")},
            axis=("x", "y"),
            framework="PyTorch",
        )
