"""Exercise actual FX dispatch without using numerical metric tensors for tracing."""

from __future__ import annotations

import numpy as np
import pytest
import torch
from torch.utils._python_dispatch import TorchDispatchMode

from tests.test_portable_metric_api import restart_separation
from viper import _portable_numpy as frontend
from viper.evidence import VerificationError


def report(a, b, c, d):
    """Expose all seven roots in user order."""
    a, b, c, d = a.mean(dim=0), torch.mean(b, dim=0), c.mean(0), d.mean(0)
    ac, bd, ad, bc = torch.dot(a, c), b @ d, torch.dot(a, d), b @ c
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
    """Use population variance, a distance and a partial quotient."""
    return {
        "dist": torch.sum((x - y) ** 2),
        "var": torch.var(x, correction=0),
        "q": x[1] / x[0],
    }


def _trace(fn=restart_separation):
    arrays = {
        k: np.ones((i + 1, 2), "<f4")
        for i, k in enumerate(("a_r", "b_r", "a_s", "b_s"))
    }
    return frontend.capture(fn, arrays, axis=("p", "q"), framework="PyTorch")


class _Observe(TorchDispatchMode):
    """Count real numerical operators independently of FX node inspection."""

    def __init__(self):
        """Start one fresh observation."""
        super().__init__()
        self.ops = []

    def __torch_dispatch__(self, func, types, args=(), kwargs=None):
        """Forward operations so a direct call is an independent positive control."""
        self.ops.append(func)
        return func(*args, **(kwargs or {}))


def _observed(mode):
    inputs = [torch.ones((i + 1, 2), requires_grad=True) for i in range(4)]
    with mode:
        score = restart_separation(*inputs)
    if not mode.ops:
        raise AssertionError("blind observer")
    score.backward()
    assert all(x.grad is not None for x in inputs)
    before = len(mode.ops)
    with mode:
        trace = _trace()
    assert len(mode.ops) == before
    return trace


def test_restart_and_distance_fx(monkeypatch):
    """Check raw graph edges, real arguments, operation counts and backward."""
    original = torch.fx.symbolic_trace
    graphs = []

    def inspect_graph(fn):
        """Retain the graph immediately after the real FX trace."""
        graph = original(fn)
        graphs.append(graph)
        return graph

    monkeypatch.setattr(torch.fx, "symbolic_trace", inspect_graph)
    trace = _observed(_Observe())
    nodes = list(graphs[0].graph.nodes)
    assert [n.target for n in nodes[:4]] == ["a_r", "b_r", "a_s", "b_s"]
    assert [n.target for n in nodes[4:8]] == ["mean"] * 4
    assert [
        tuple(nodes.index(x) for x in n.args) for n in nodes if n.target is torch.dot
    ] == [(4, 6), (5, 7), (4, 7), (5, 6)]
    assert [c.op for c in trace.operations] == [".mean"] * 4 + [
        "@dot",
        "@dot",
        "add",
        "@dot",
        "@dot",
        "add",
        "subtract",
        "divide",
    ]
    assert nodes[-2].args[-1] == 2
    data = np.array([2, 5], dtype="<f4")
    other = frontend.capture(
        vector, dict(x=data, y=data[::-1]), axis=("a", "b"), framework="PyTorch"
    )
    assert [n.op for _, n in other.fields] == [
        "squaredDistance",
        "populationVariance",
        "div",
    ]


def test_wrong_dim():
    """Decline a different dimension even on a square input."""

    def wrong(x):
        return x.mean(dim=1).sum()

    with pytest.raises(frontend.Unsupported):
        frontend.capture(
            wrong, {"x": np.ones((2, 2), "f")}, axis=("a", "b"), framework="PyTorch"
        )


def test_ignored_correction():
    """Sample variance cannot reuse the population lowering."""

    def sample(x):
        return x.var()

    def corrected(x):
        return torch.var(x, correction=1)

    for fn in (sample, corrected):
        with pytest.raises(frontend.Unsupported):
            frontend.capture(
                fn, {"x": np.ones(2, "f")}, axis=("a", "b"), framework="PyTorch"
            )


def test_proxy_type_branch(monkeypatch):
    """Branching on tensor identity is outside the admitted language."""

    def branch(x):
        return x.sum() if isinstance(x, torch.Tensor) else x.mean()

    monkeypatch.setattr(
        torch.fx, "symbolic_trace", lambda *_: pytest.fail("unsafe capture")
    )
    with pytest.raises(frontend.Unsupported):
        frontend.capture(
            branch, {"x": np.ones(2, "f")}, axis=("a", "b"), framework="PyTorch"
        )


def test_eager_probe_then_capture(monkeypatch):
    """A thrown-away tensor operation still invalidates capture."""
    original = torch.fx.symbolic_trace
    x = torch.ones(2)

    def eager(fn):
        x.sum()
        return original(fn)

    monkeypatch.setattr(torch.fx, "symbolic_trace", eager)
    with pytest.raises(VerificationError, match="eager"):
        _trace()


def test_run_graph_during_capture(monkeypatch):
    """Running the graph on actual tensors must also be caught."""
    original = torch.fx.symbolic_trace
    x = torch.ones((1, 2))

    def eager(fn):
        graph = original(fn)
        graph(x, x, x, x)
        return graph

    monkeypatch.setattr(torch.fx, "symbolic_trace", eager)
    with pytest.raises(VerificationError, match="eager"):
        _trace()


def test_matched_counts_wrong_operand(monkeypatch):
    """Swap one dot edge without changing the count or the sample value."""
    original = torch.fx.symbolic_trace

    def corrupt(fn):
        graph = original(fn)
        dot = next(n for n in graph.graph.nodes if n.target is torch.dot)
        dot.args = dot.args[::-1]
        return graph

    monkeypatch.setattr(torch.fx, "symbolic_trace", corrupt)
    with pytest.raises(VerificationError, match="differs"):
        _trace()


def test_blind_capture_observer():
    """Require an observer to detect direct numerical work before trusting silence."""

    class Blind(_Observe):
        def __torch_dispatch__(self, func, types, args=(), kwargs=None):
            """Hide all operations from the count."""
            return func(*args, **(kwargs or {}))

    with pytest.raises(AssertionError, match="blind"):
        _observed(Blind())
