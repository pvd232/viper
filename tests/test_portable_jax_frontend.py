"""Check closed JAX expressions, including transformed reductions and output order."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import jax
import jax.numpy as jnp
import numpy as np
import pytest

from tests import _compiler as portable
from tests.test_portable_metric_api import _numpy_groups
from viper import _portable_numpy as frontend
from viper.evidence import VerificationError


def report(a, b, c, d):
    """Keep source field order even though JAX flattens by sorted key."""
    a, b, c, d = a.mean(axis=0), jnp.mean(b, axis=0), c.mean(0), d.mean(0)
    ac, bd, ad, bc = jnp.dot(a, c), b @ d, jnp.dot(a, d), b @ c
    same, swapped = (ac + bd) / 2, (ad + bc) / 2
    return {
        "a_r_a_s": ac,
        "b_r_b_s": bd,
        "a_r_b_s": ad,
        "b_r_a_s": bc,
        "same": same,
        "swapped": swapped,
        "same_minus_swapped": same - swapped,
    }


def vector(x, y):
    """Return three independently checked scalars in nonalphabetical order."""
    return {"dist": jnp.sum((x - y) ** 2), "var": jnp.var(x, ddof=0), "q": x[1] / x[0]}


def distance(x, y):
    """Exercise scalar differentiation and compilation directly."""
    return jnp.sum((x - y) ** 2)


def _capture():
    return frontend.capture(
        report,
        {k: np.ones((i + 1, 2), "f") for i, k in enumerate("abcd")},
        axis=("p", "q"),
        framework="JAX",
    )


def test_distance_and_restart_jaxpr():
    """Exercise real abstract capture alongside direct jit and grad controls."""
    trace = _capture()
    assert trace.outputs[-1][0] == "same_minus_swapped"
    x = jnp.array([1.0, 2.0])
    y = jnp.array([3.0, 4.0])
    assert jax.jit(distance)(x, y) == 8
    np.testing.assert_equal(np.asarray(jax.grad(distance)(x, y)), [-4, -4])
    assert (
        frontend.capture(
            distance,
            dict(x=np.asarray(x), y=np.asarray(y)),
            axis=("p", "q"),
            framework="JAX",
        )
        .fields[0][1]
        .op
        == "squaredDistance"
    )


def test_stale_specialization():
    """Recheck the JAX numerical configuration before use."""
    groups = {
        k: replace(g, value=jnp.asarray(g.value))
        for k, g in zip("abcd", _numpy_groups(), strict=True)
    }
    plan = portable.compile(report, **groups)
    assert plan.route == "portable"
    # The locked JAX versions expose different context managers for this flag.
    original = jax.config.read("jax_enable_x64")
    try:
        jax.config.update("jax_enable_x64", not original)
        with pytest.raises(VerificationError):
            portable.evaluate(plan)
    finally:
        jax.config.update("jax_enable_x64", original)


@pytest.mark.parametrize(
    "fault", ["axes", "operand", "batch", "cardinality", "weak", "extra"]
)
def test_lost_contracting_dimensions(monkeypatch, fault):
    """Change one piece of real JAX evidence with the metric source held fixed."""
    original = jax.make_jaxpr

    def changed(fn, **kwargs):
        def build(*args):
            closed, result = original(fn, **kwargs)(*args)
            g = closed.jaxpr
            eqns = list(g.eqns)
            i = next(i for i, e in enumerate(eqns) if e.primitive.name == "dot_general")
            dot = eqns[i]
            if fault in ("axes", "batch"):
                dims = (
                    (((1,), (1,)), ((), ()))
                    if fault == "axes"
                    else (((), ()), ((0,), (0,)))
                )
                eqns[i] = dot.replace(params={**dot.params, "dimension_numbers": dims})
            elif fault == "operand":
                eqns[i] = dot.replace(invars=list(reversed(dot.invars)))
            elif fault == "cardinality":
                eqns[1] = eqns[1].replace(invars=[eqns[1].invars[0], eqns[3].invars[1]])
            elif fault == "weak":
                result["same"] = jax.ShapeDtypeStruct((), np.float32, weak_type=True)
            else:
                eqns.append(dot)
            return closed.replace(jaxpr=g.replace(eqns=eqns)), result

        return build

    monkeypatch.setattr(jax, "make_jaxpr", changed)
    with pytest.raises(VerificationError, match="VR-JAX"):
        _capture()


def test_shuffled_pytree(monkeypatch):
    """A rotated leaf order must fail even if all four groups have identical means."""
    original = jax.make_jaxpr

    def changed(fn, **kwargs):
        def build(*args):
            closed, result = original(fn, **kwargs)(*args)
            g = closed.jaxpr
            graph = g.replace(outvars=list(reversed(g.outvars)))
            return SimpleNamespace(jaxpr=graph, consts=closed.consts), result

        return build

    monkeypatch.setattr(jax, "make_jaxpr", changed)
    with pytest.raises(VerificationError, match="VR-JAX"):
        _capture()


def test_variance_expansion(monkeypatch):
    """Reject a change inside the library reduction even with the same wrapper."""
    original = jax.make_jaxpr

    def changed(fn, **kwargs):
        if not kwargs.get("return_shape"):
            return original(fn, **kwargs)

        def build(*args):
            closed, result = original(fn, **kwargs)(*args)
            graph = closed.jaxpr
            eqns = list(graph.eqns)
            i = next(i for i, e in enumerate(eqns) if e.params.get("name") == "_var")
            wrapper = eqns[i]
            nested = wrapper.params["jaxpr"]
            inner = list(nested.jaxpr.eqns)
            j = next(j for j, e in enumerate(inner) if e.primitive.name == "sub")
            inner[j] = inner[j].replace(invars=list(reversed(inner[j].invars)))
            replacement = nested.replace(jaxpr=nested.jaxpr.replace(eqns=inner))
            eqns[i] = wrapper.replace(params={**wrapper.params, "jaxpr": replacement})
            return closed.replace(jaxpr=graph.replace(eqns=eqns)), result

        return build

    monkeypatch.setattr(jax, "make_jaxpr", changed)
    v = np.ones(2, "<f4")
    with pytest.raises(VerificationError, match="VR-JAX"):
        frontend.capture(vector, {"x": v, "y": v}, axis=("p", "q"), framework="JAX")
