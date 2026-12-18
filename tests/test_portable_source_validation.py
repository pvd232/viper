"""Falsify source-to-V2 correspondence before either CPU worker runs."""

from dataclasses import replace
from fractions import Fraction

import jax.numpy as jnp
import numpy as np
import pytest
import torch

from tests import _compiler as portable
from tests.test_portable_metric_api import _numpy_groups
from viper import _metric_numpy as runtime
from viper import _portable_numpy as frontend
from viper import _portable_tree as tree
from viper._metric_call import PortableObservation
from viper.evidence import VerificationError


def _vector(convert=np.asarray):
    x = _numpy_groups()[0]
    return replace(x, value=convert(x.value[0]))


def _cancellation(x):
    return (x[0] + 1) - x[0]


def _repeat(x):
    a = x[1]
    return a + a


def _signed(x):
    return x[1] * -0.1


def _sum(x):
    return x.sum(axis=0, keepdims=False)


def _validate(admission, trace):
    runtime._validate_source(
        runtime._program(trace), admission.trace.framework, admission.request
    )


@pytest.mark.parametrize("convert", [np.asarray, torch.as_tensor, jnp.asarray])
def test_prove_all_three_translations(convert):
    """The checker must see each library and every occurrence of the scalar."""
    x = _vector(convert)
    admission = portable.compile(_cancellation, x=x).expression
    assert admission is not None
    trace = admission.trace
    _validate(admission, trace)
    # The other occurrence has the same coordinate, so arithmetic cannot see
    # this substitution. Replacing it leaves one original slot unconsumed.
    last = trace.operations[-1]
    forged = last._replace(args=(last.args[0], frontend.Ref(1)))
    with pytest.raises(VerificationError, match="VR-SOURCE"):
        _validate(
            admission, replace(trace, operations=(*trace.operations[:-1], forged))
        )


@pytest.mark.parametrize("convert", [np.asarray, torch.as_tensor, jnp.asarray])
def test_eager_as_mathematical_semantics(convert):
    """At 2**24 the eager binary32 increment disappears. The exact increment is 1."""
    x = _vector(convert)
    assert float(_cancellation(x.value)) == 0
    result = portable.evaluate(_cancellation, x=x)
    assert result.status == "certified"
    assert isinstance(result.evidence, PortableObservation)
    assert result.evidence.exact == (("value", Fraction(1)),)
    assert result.evidence.words == (("value", 0x3FF0000000000000),)


def test_stale_callable(monkeypatch):
    """Refuse a new function body even when its output happens to match."""

    def metric(x):
        return x[1] + 1

    def changed(x):
        return x[1] * 2

    plan = portable.compile(metric, x=_vector())
    assert plan.route == "portable"
    monkeypatch.setattr(metric, "__code__", changed.__code__)
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)


def test_same_value_wrong_axis():
    """Switching axes on this square matrix would preserve the final sum."""
    x = _numpy_groups()[1]
    assert np.array_equal(x.value[0], x.value[1])

    def metric(x):
        return x.mean(axis=0).sum()

    admission = portable.compile(metric, x=x).expression
    assert admission is not None
    trace = admission.trace
    _validate(admission, trace)
    first, last = trace.operations
    for options in ((("axis", 1),), (("axis", False),), ()):
        forged = first._replace(options=options)
        with pytest.raises(VerificationError, match="VR-SOURCE"):
            _validate(admission, replace(trace, operations=(forged, last)))


def test_missing_occurrence(monkeypatch):
    """Break the Python builder consistently on preview and invocation."""
    original = frontend._lower

    def omit(call, values, axis):
        result = original(call, values, axis)
        if call.op == "add":
            assert isinstance(result[1], tree.Binary)
            return 0, result[1].left
        return result

    def forbidden(*args):
        pytest.fail("an inconsistent expression reached a worker")

    monkeypatch.setattr(runtime, "_dispatch", forbidden)
    monkeypatch.setattr(frontend, "_lower", omit)
    # x[1] = 0, so dropping the second use preserves this numerical answer.
    x = _numpy_groups()[1]
    with pytest.raises(VerificationError, match="VR-SOURCE"):
        portable.evaluate(_repeat, x=replace(x, rows=(1,), value=x.value[0]))


def test_wrong_closed_constant():
    """Keep the exact binary ratio and the sign of the original literal."""
    admission = portable.compile(_signed, x=_vector()).expression
    assert admission is not None
    trace = admission.trace
    _validate(admission, trace)
    term = trace.fields[0][1]
    assert isinstance(term, tree.Binary)
    assert isinstance(term.right, tree.Constant)
    q = Fraction(-0.1)
    assert (
        term.right.value.numerator,
        term.right.value.denominator,
    ) == q.as_integer_ratio()
    last = trace.operations[-1]
    bad = last._replace(args=(last.args[0], 0.1))
    with pytest.raises(VerificationError, match="VR-SOURCE"):
        _validate(admission, replace(trace, operations=(*trace.operations[:-1], bad)))


def test_hidden_effect():
    """A hidden write must happen once, only on native execution."""
    calls = []

    def metric(x):
        calls.append(1)
        return x.sum()

    plan = portable.compile(metric, x=_vector())
    assert plan.route == "native" and calls == []
    assert portable.evaluate(plan).status == "native"
    assert calls == [1]


def test_lost_rounding_boundary():
    """An explicit cast has no admitted operation. Decline it before capture."""

    def convert(x):
        return x.astype(np.float64).sum()

    x = _vector()
    assert portable.evaluate(convert, x=x).status == "native"
    admission = portable.compile(_sum, x=x).expression
    assert admission is not None
    trace = admission.trace
    _validate(admission, trace)
    forged = trace.operations[0]._replace(op="astype")
    with pytest.raises(VerificationError, match="VR-SOURCE"):
        _validate(admission, replace(trace, operations=(forged,)))


def test_ordered_roots_and_repeated_uses():
    """Reject reordered, missing and extra results even with valid arithmetic."""

    def pair(x):
        return {"second": x[1], "first": x[0]}

    admission = portable.compile(pair, x=_vector()).expression
    assert admission is not None
    trace = admission.trace
    _validate(admission, trace)
    for outputs in (trace.outputs[::-1], trace.outputs[:-1], trace.outputs * 2):
        with pytest.raises(VerificationError, match="VR-SOURCE"):
            _validate(admission, replace(trace, outputs=outputs))


def test_source_power_and_negative_divisor():
    """Exercise strict negative powers and signed integer constants."""

    def metric(x):
        return ((x[1] ** -2) - 3) / -2

    result = portable.evaluate(metric, x=_vector())
    assert result.status == "certified" and result.value == 1


def test_reject_forward_edge():
    """Reject a self-reference even if all slots appear in the consumer list."""
    admission = portable.compile(_repeat, x=_vector()).expression
    assert admission is not None
    trace = admission.trace
    _validate(admission, trace)
    first, last = trace.operations
    loop = last._replace(args=(frontend.Ref(1), frontend.Ref(2)))
    with pytest.raises(VerificationError, match="VR-SOURCE"):
        _validate(admission, replace(trace, operations=(first, loop)))


def test_reject_missing_variance_correction():
    """Torch defaults to sample variance. Losing correction changes the domain."""

    def metric(x):
        return torch.var(x, correction=0)

    admission = portable.compile(metric, x=_vector(torch.as_tensor)).expression
    assert admission is not None
    trace = admission.trace
    _validate(admission, trace)
    lost = trace.operations[0]._replace(options=())
    with pytest.raises(VerificationError, match="VR-SOURCE"):
        _validate(admission, replace(trace, operations=(lost,)))


def test_reject_changed_selection():
    """Swapping equal rows preserves the mean but violates the original selection."""

    def metric(x):
        return x.mean(axis=0).sum()

    admission = portable.compile(metric, x=_numpy_groups()[1]).expression
    assert admission is not None
    req = admission.request
    (group,) = req.inputs.groups
    (selection,) = req.inputs.selection
    swapped = req.inputs.model_copy(
        update=dict(
            groups=(group[::-1],),
            selection=(selection.model_copy(update=dict(keys=selection.keys[::-1])),),
        )
    )
    with pytest.raises(VerificationError, match="VR-SOURCE"):
        runtime._validate_source(
            runtime._program(admission.trace),
            "NumPy",
            req.model_copy(update=dict(inputs=swapped)),
        )
