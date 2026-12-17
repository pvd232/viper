"""Count real invocations independently of VIPER's observation records."""

from __future__ import annotations

import sys
from pathlib import Path

import jax.numpy as jnp
import numpy as np
import pytest
import torch
from pydantic import ValidationError

from tests.test_portable_metric_api import sink
from tests.test_portable_plan import THIRD, _example
from viper import _portable_execution, diagnostics, portable
from viper import _subprocess as subprocess
from viper._metric_signature import select_call
from viper.config import MetricConfig
from viper.evidence import VerificationError
from viper.metrics import (
    Measurement,
    MetricContext,
    MetricHandle,
    StatefulMetric,
    metric,
)


@metric(metric_id="entropy", mode="stateless")
def entropy(p):
    """Use the original PyTorch logarithm on positive probabilities."""
    return -(p * torch.log(p)).sum()


def test_log_and_control_flow_run(tmp_path: Path) -> None:
    """Observe actual inputs at function entry and preserve framework exceptions."""
    p = torch.tensor([0.25, 0.75])
    expected = entropy(p).item()
    calls = []

    def observe(frame, event, arg):
        if event == "call" and frame.f_code is entropy.__code__:
            calls.append(frame.f_locals["p"])

    old = sys.getprofile()
    sys.setprofile(observe)
    try:
        plan = portable.compile(entropy, p=p)
        assert calls == []
        result = portable.evaluate(plan)
        assert len(calls) == 1 and calls[0] is p
        path = tmp_path / "entropy.jsonl"
        row = MetricHandle(entropy, sink(path), MetricContext(MetricConfig())).record(p)
    finally:
        sys.setprofile(old)
    assert len(calls) == 2 and calls[1] is p
    assert row.value == result.value == expected
    assert row.observation and Measurement.model_validate_json(path.read_bytes()) == row
    for obs in (row.observation, result.evidence):
        assert (obs.status, obs.framework, obs.reason, obs.operation) == (
            "native",
            "PyTorch",
            "unsupported_operation",
            "torch.log",
        )
        assert obs.line

    def branch(x, *, reverse=False):
        if x[0] > 0:
            return x.sum() if reverse else x.mean()
        return -x.sum()

    answer = portable.evaluate(branch, x=p, reverse=True)
    assert answer.value == branch(p, reverse=True).item()
    assert answer.evidence.reason == "unsupported_control_flow"

    def total(x):
        return x.sum()

    for x, framework in (
        (p, "PyTorch"),
        (np.array([1, 2], dtype=np.float32), "NumPy"),
        (jnp.array([1.0, 2.0]), "JAX"),
    ):
        live = portable.evaluate(total, x=x)
        assert live.evidence.framework == framework
        assert live.evidence.reason == "unbound_inputs"
        assert live.value == float(x.sum())


def test_double_invocation(tmp_path: Path) -> None:
    """Count updates and computes across scheduled repetitions, including effects."""
    events = []

    @metric(metric_id="running", mode="stateful")
    class Running(StatefulMetric):
        def __init__(self, context):
            events.append(("init", context))
            self.total = 0.0

        def update(self, value):
            events.append(("update", value))
            self.total += value

        def compute(self):
            events.append(("compute", self.total))
            return self.total

    context = MetricContext(MetricConfig())
    path = tmp_path / "rows"
    handle = MetricHandle(Running, sink(path), context)
    for step in (1, 2, 3):
        handle.update(step)
        assert handle.record(step=step).status == "native"
    assert events == [
        ("init", context),
        ("update", 1),
        ("compute", 1.0),
        ("update", 2),
        ("compute", 3.0),
        ("update", 3),
        ("compute", 6.0),
    ]
    rows = [Measurement.model_validate_json(s) for s in path.read_bytes().splitlines()]
    assert [r.value for r in rows] == [1.0, 3.0, 6.0]
    assert len({r.observation.owner for r in rows if r.observation}) == 3
    seen = []

    def effect(x):
        seen.append(x)
        return x.add_(1)

    x = torch.tensor(0.0)
    for n in (1, 2, 3):
        assert portable.evaluate(effect, x=x).value == n
        assert len(seen) == n and seen[-1] is x


def test_partial_certification(tmp_path: Path) -> None:
    """Keep all fields native and an independently verified typed request intact."""

    def mixed(p):
        return {"z": p.sum(), "a": torch.log(p).sum()}

    p = torch.tensor([0.25, 0.75])
    seen = []

    def observe(frame, event, arg):
        if event == "call" and frame.f_code is mixed.__code__:
            seen.append(frame.f_locals["p"])

    old = sys.getprofile()
    sys.setprofile(observe)
    try:
        result = portable.evaluate(mixed, p=p)
    finally:
        sys.setprofile(old)
    assert len(seen) == 1 and seen[0] is p
    assert result.fields == tuple((k, v.item()) for k, v in mixed(p).items())
    assert result.status == "native" and result.evidence.operation == "torch.log"
    with pytest.raises(ValidationError):
        type(result.evidence).model_validate(
            {**result.evidence.model_dump(), "status": "certified"}
        )
    path = tmp_path / "scalar"
    with pytest.raises(ValueError, match="VR-NATIVE"):
        MetricHandle(mixed, sink(path), MetricContext(MetricConfig())).record(p)
    assert not path.exists()
    project = Path(__file__).resolve().parents[1] / "lean"
    subprocess.run(["lake", "build", "verifyPortableOutput"], cwd=project, check=True)
    checker = project / ".lake/build/bin/verifyPortableOutput"
    artifact = tmp_path / "bank.npz"
    plan = _example(checker, artifact)
    ref = _portable_execution.execute(
        plan,
        artifact=artifact,
        checker=checker,
        origin=diagnostics.new_origin("portable"),
        store=tmp_path,
    )
    record = _portable_execution.audit(
        plan, ref, artifact=artifact, checker=checker, store=tmp_path
    )
    assert record.measurement.result[0] == ("separation", THIRD)
    assert record.measurement.uses == record.verification.uses
    assert record.measurement.execution != record.verification.execution


def test_swallow_exception(tmp_path: Path) -> None:
    """Propagate the identical error object and publish nothing on invalid output."""
    seen = []
    error = RuntimeError("native failed")

    def broken(x):
        seen.append(x)
        raise error

    path = tmp_path / "rows"
    context = MetricContext(MetricConfig())
    with pytest.raises(RuntimeError) as caught:
        MetricHandle(broken, sink(path), context).record(torch.tensor(1.0))
    assert caught.value is error and len(seen) == 1 and not path.exists()

    def invalid(x):
        return x

    for value in (torch.tensor(float("nan")), torch.tensor([1.0, 2.0])):
        with pytest.raises(ValueError, match="VR-NATIVE"):
            MetricHandle(invalid, sink(path), context).record(value)
        assert not path.exists()


def test_lean_entry_and_dispatch_correspondence() -> None:
    """Replay the Python selector table and independently observed native decisions."""
    project = Path(__file__).resolve().parents[1] / "lean"
    subprocess.run(
        ["lake", "build", "Portable.Certification.Routing"], cwd=project, check=True
    )
    program = [
        "import Portable.Certification.Routing",
        "open Portable.Certification.Interface Portable.Certification.Routing",
        "def entry (k : Option Convention) (p i : Bool) : Entry :=",
        "  let s := {exampleEntry.frozen with convention := k}",
        "  {exampleEntry with frozen := s, actual := s, plain := p, injected := i}",
    ]

    def option(name):
        return f"(some .{name})" if name else "none"

    for convention in (None, "array", "context"):
        for plain in (False, True):
            for injected in (False, True):
                selected = select_call(plain, injected, convention)
                program.append(
                    f"#guard selectCall (entry {option(convention)} "
                    f"{str(plain).lower()} {str(injected).lower()}) == "
                    f"{option(selected)}"
                )
    p = torch.tensor([0.25, 0.75])

    def live(p):
        return p.sum()

    def branch(p):
        if p[0] > 0:
            return p.mean()
        return p.sum()

    for fn, limits in (
        (entropy, '[(.unsupported_operation,"torch.log")]'),
        (live, "[]"),
        (branch, '[(.unsupported_control_flow,"If")]'),
    ):
        report = portable.evaluate(fn, p=p).evidence
        program.append(
            f"#guard classify {{entropy with limits := {limits}}} == "
            f'.native .{report.reason} "{report.operation or ""}"'
        )
    program.append("#guard classify {entropy with valid := false} == .reject")
    program.append('def run (_ : Plan) : Except String Evidence := .error "error"')
    program.append("def original := some examplePlan")
    plan = portable.compile(live, p=p)
    assert portable.evaluate(plan).value == 1.0
    program.append("#guard (evaluate run 1 original original false).isSome")
    p[0] = 0.5
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)
    program.append(
        "#guard (evaluate run 1 original "
        '(some {examplePlan with guards := ["changed"]}) false).isNone'
    )
    replay = subprocess.run(
        ["lake", "env", "lean", "--stdin"],
        cwd=project,
        input="\n".join(program) + "\n",
        capture_output=True,
        text=True,
    )
    assert replay.returncode == 0, replay.stdout + replay.stderr
