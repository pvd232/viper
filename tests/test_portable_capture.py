"""Observe the order of source resolution, typing and symbolic dispatch."""

from dataclasses import replace

import pytest
import torch

from tests import _compiler as portable
from tests.test_portable_source_validation import _vector
from viper import _metric_numpy as runtime
from viper import _portable_numpy as frontend
from viper import _portable_tree as tree
from viper._portable_types import Rational
from viper.evidence import VerificationError


def _score(x):
    v = x[1]
    return v * v + -0.25


def test_source_trace_and_typed_tree(monkeypatch):
    """Compare the actual event order and all repeated edges with a golden tree."""
    order = []

    def observe(fn):
        def call(*args, **kw):
            order.append(fn.__name__)
            return fn(*args, **kw)

        return call

    for name in ("_source", "_lower", "_check_numpy"):
        monkeypatch.setattr(frontend, name, observe(getattr(frontend, name)))
    a = portable.compile(_score, x=_vector()).expression
    assert a is not None
    assert order == ["_source", "_lower", "_lower", "_lower", "_check_numpy"]
    v = tree.Coordinate(vector=tree.VectorInput(binding="x", axis=("p", "q")), name="q")
    square = tree.Binary(op="mul", left=v, right=v)
    expected = tree.Binary(
        op="add",
        left=square,
        right=tree.Constant(value=Rational(numerator=-1, denominator=4)),
    )
    assert a.request.fields == (("value", expected),)
    assert a.trace.operations[1].args == (frontend.Ref(1), frontend.Ref(1))
    assert tuple(e.kind for e in a.trace.observed.events) == ("index", "ufunc", "ufunc")


def test_lost_operand():
    """Losing a repeated operand must reject even when it equals one."""
    a = portable.compile(_score, x=_vector()).expression
    assert a is not None
    t = a.trace.observed
    first, product, last = t.events
    missing = product._replace(call=product.call._replace(args=product.call.args[:1]))
    altered = replace(a.trace, observed=t._replace(events=(first, missing, last)))
    with pytest.raises(VerificationError, match="VR-SOURCE"):
        runtime._validate_source(
            runtime._program(altered), a.trace.framework, a.request
        )


def test_hidden_constant(monkeypatch):
    """Reject a replaced literal in resolved source before starting NumPy capture."""
    original = frontend.inspect.getsource

    def altered(fn):
        return original(fn).replace("-0.25", "-0.5")

    monkeypatch.setattr(frontend.inspect, "getsource", altered)
    monkeypatch.setattr(
        frontend, "_check_numpy", lambda *a: pytest.fail("unexpected probe")
    )
    with pytest.raises(VerificationError, match="differs from source"):
        portable.compile(_score, x=_vector())


def test_effects_during_probe(monkeypatch):
    """Effects, omitted defaults and mixed libraries cannot authorize a probe."""
    calls = []

    def unsafe(x):
        calls.append(1)
        return x.sum()

    def default(x, k=1):
        return x[0] + k

    def mixed(x, y):
        return x.sum() + y.sum()

    monkeypatch.setattr(
        frontend, "_check_numpy", lambda *a: pytest.fail("unexpected probe")
    )
    x = _vector()
    plan = portable.compile(unsafe, x=x)
    assert plan.route == "native" and calls == []
    assert portable.compile(default, x=x).route == "native"
    assert (
        portable.compile(mixed, x=x, y=_vector(torch.as_tensor)).reason
        == "mixed_frameworks"
    )
    assert portable.evaluate(plan).status == "native" and calls == [1]


def test_unsupported_branch_frozen(monkeypatch):
    """A changed plan cannot re-enter the original callable on the native route."""
    x = _vector()
    plan = portable.compile(_score, x=x)
    assert plan.route == "portable"

    def branch(x):
        return x[0] if x[1] else x[1]

    monkeypatch.setattr(_score, "__code__", branch.__code__)
    monkeypatch.setattr(
        frontend, "_check_numpy", lambda *a: pytest.fail("unsafe trace")
    )
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)
