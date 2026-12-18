"""Count real invocations independently of VIPER's observation records."""

from __future__ import annotations

import inspect
import sys
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path

import jax.numpy as jnp
import numpy as np
import pytest
import torch
from pydantic import ValidationError

from tests import _compiler as portable
from tests.test_portable_metric_api import sink
from tests.test_portable_plan import THIRD, _example
from tests.test_portable_source_validation import _vector
from viper import _metric_numpy as runtime
from viper import _portable_execution, diagnostics, metrics
from viper import _portable_radix as radix
from viper import _subprocess as subprocess
from viper._metric_call import PortableObservation
from viper.config import MetricConfig
from viper.evidence import VerificationError
from viper.metrics import (
    MetricHandle,
    RecordedMetric,
    StatefulMetric,
    _MetricInputs,
    observation,
    recorded_observation,
    recorded_value,
)


@observation(metric_id="entropy")
def entropy(p):
    """Use the original PyTorch logarithm on positive probabilities."""
    return -(p * torch.log(p)).sum()


@pytest.mark.usefixtures("metric_workspace")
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
        measured = MetricHandle(
            entropy, sink(path), _MetricInputs(MetricConfig())
        ).evaluate(p)
    finally:
        sys.setprofile(old)
    assert len(calls) == 2 and calls[1] is p
    row = RecordedMetric.model_validate_json(path.read_bytes())
    assert measured.value == metrics.load(measured.ref).value == recorded_value(row)
    assert measured.value == result.value == expected
    evidence = recorded_observation(row)
    assert evidence is not None
    assert evidence and RecordedMetric.model_validate_json(path.read_bytes()) == row
    for obs in (evidence, result.evidence):
        assert obs.route == "native"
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
        assert live.evidence.route == "native"
        assert live.evidence.framework == framework
        assert live.evidence.reason == "unbound_inputs"
        assert live.value == float(x.sum())


@pytest.mark.usefixtures("metric_workspace")
def test_double_invocation(tmp_path: Path) -> None:
    """Count updates and computes across scheduled repetitions, including effects."""
    events: list[tuple[str] | tuple[str, float]] = []

    @observation(metric_id="running")
    class Running(StatefulMetric):
        def __init__(self):
            events.append(("init",))
            self.total = 0.0

        def update(self, value):
            events.append(("update", value))
            self.total += value

        def compute(self):
            events.append(("compute", self.total))
            return self.total

    context = _MetricInputs(MetricConfig())
    path = tmp_path / "rows"
    measurement = metrics.MeasurementSink(
        path,
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ0",
        attempt_id=1,
        stage_id="measure",
        metric_id="running",
    )
    handle = MetricHandle(Running, measurement, context)
    for step in (1, 2, 3):
        handle.update(step)
        measured = handle.evaluate(step=step)
        row = RecordedMetric.model_validate_json(path.read_bytes().splitlines()[-1])
        saved = metrics.load(measured.ref)
        assert measured == saved
        assert saved.value == recorded_value(row)
        assert saved.bits == row.fields[0][1]
        assert (saved.metric_id, saved.epoch, saved.step) == ("running", None, step)
        obs = recorded_observation(row)
        assert obs is not None and obs.status == "native"
    assert events == [
        ("init",),
        ("update", 1),
        ("compute", 1.0),
        ("update", 2),
        ("compute", 3.0),
        ("update", 3),
        ("compute", 6.0),
    ]
    rows = [
        RecordedMetric.model_validate_json(s) for s in path.read_bytes().splitlines()
    ]
    assert [recorded_value(r) for r in rows] == [1.0, 3.0, 6.0]
    assert len({obs.owner for r in rows if (obs := recorded_observation(r))}) == 3
    seen = []

    def effect(x):
        seen.append(x)
        return x.add_(1)

    x = torch.tensor(0.0)
    for n in (1, 2, 3):
        assert portable.evaluate(effect, x=x).value == n
        assert len(seen) == n and seen[-1] is x


@pytest.mark.usefixtures("metric_workspace")
def test_partial_certification(tmp_path: Path, monkeypatch) -> None:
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

    with monkeypatch.context() as isolated:
        isolated.chdir(tmp_path)
        (tmp_path / "viper.toml").touch()
        path = tmp_path / "mixed"
        measured = MetricHandle(
            mixed, sink(path), _MetricInputs(MetricConfig())
        ).evaluate(p)
        saved = metrics.load(measured.ref)
        assert measured == saved
        assert saved.status == "native" and saved.reason == result.evidence.reason
        assert saved.operation == "torch.log" and saved.line == result.evidence.line
        assert (saved.metric_id, saved.epoch, saved.step) == (
            "restart_separation",
            None,
            None,
        )
        with pytest.raises(ValueError, match="named"):
            _ = saved.bits
        assert tuple((name, saved[name]) for name in ("z", "a")) == result.fields
        with pytest.raises(ValueError, match="verified numerical evidence"):
            saved.exact("z")
        record = RecordedMetric.model_validate_json(path.read_bytes())
        recording = metrics.stage_recording(record)
        assert recording is not None and recording.ref == measured.ref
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
    assert record.measurement.input_uses() == record.verification.input_uses()
    assert record.measurement.trace.execution != record.verification.trace.execution


@pytest.mark.usefixtures("metric_workspace")
def test_swallow_exception(tmp_path: Path) -> None:
    """Propagate the identical error object and publish nothing on invalid output."""
    seen = []
    error = RuntimeError("native failed")

    def broken(x):
        seen.append(x)
        raise error

    path = tmp_path / "rows"
    context = _MetricInputs(MetricConfig())
    with pytest.raises(RuntimeError) as caught:
        MetricHandle(broken, sink(path), context).evaluate(torch.tensor(1.0))
    assert caught.value is error and len(seen) == 1 and not path.exists()

    def invalid(x):
        return x

    for value in (torch.tensor(float("nan")), torch.tensor([1.0, 2.0])):
        with pytest.raises(ValueError, match="VR-NATIVE"):
            MetricHandle(invalid, sink(path), context).evaluate(value)
        assert not path.exists()


def test_lean_entry_and_dispatch_correspondence() -> None:
    """Check one direct Python binding and independently observed native decisions."""
    project = Path(__file__).resolve().parents[1] / "lean"
    subprocess.run(
        ["lake", "build", "Portable.Certification.Routing"], cwd=project, check=True
    )
    program = [
        "import Portable.Certification.Routing",
        "open Portable.Certification.Interface Portable.Certification.Routing",
        "def entry (a : Arguments) (ok : Bool) : Entry :=",
        "  {exampleEntry with arguments := a, binds := ok}",
    ]

    def required(context, /, p, *, scale=1):
        raise AssertionError("binding must not execute the callable")

    signature = inspect.signature(required, follow_wrapped=False)
    for args, kwargs, expected in (
        ((3, 7), {}, True),
        ((3,), {"p": 7, "scale": 2}, True),
        ((3,), {"p": 7}, True),
        ((7,), {}, False),
        ((), {"p": 7}, False),
        ((), {"context": 3, "p": 7}, False),
        ((3, 7, 2), {}, False),
        ((3, 7), {"p": 7}, False),
    ):
        try:
            signature.bind(*args, **kwargs)
        except TypeError:
            binds = False
        else:
            binds = True
        assert binds is expected
        pairs = ",".join(f'("{name}",{value})' for name, value in kwargs.items())
        selected = "(some .array)" if expected else "none"
        program.append(
            f"#guard selectCall (entry ⟨{list(args)},[{pairs}]⟩ "
            f"{str(binds).lower()}) == {selected}"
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


def _ratio(x):
    return x[1] / x[0]


@contextmanager
def _entered(fn):
    """Count entries into the actual callable, independently of the recorded route."""
    entries = []
    prior = sys.getprofile()

    def observe(frame, event, arg):
        if event == "call" and frame.f_code is fn.__code__:
            entries.append(frame.f_code)

    sys.setprofile(observe)
    try:
        yield entries
    finally:
        sys.setprofile(prior)


def test_gpu_miss_uses_verified_cpu():
    """Exercise the available CPU implementation on a host without CUDA."""
    if torch.cuda.is_available():
        pytest.skip("Requires a CPU-only runtime")
    with _entered(_ratio) as visits:
        reply = portable.evaluate(_ratio, x=_vector(torch.as_tensor))
    assert not visits and isinstance(reply.evidence, PortableObservation)
    assert reply.evidence.backend == "exact-cpu" and reply.value == 2**-24
    assert len(set(reply.evidence.executions)) == 2


def test_zero_divisor_downgrade():
    """Even multiplying by zero cannot mask an undefined quotient."""

    def invalid(x):
        return 0 * (x[1] / (x[0] - x[0]))

    with (
        _entered(invalid) as visits,
        pytest.raises(VerificationError, match="VR-SOURCE"),
    ):
        portable.evaluate(invalid, x=_vector())
    assert not visits


def test_altered_binding_downgrade():
    """Stale bytes must reject before the original function runs."""
    x = _vector()
    plan = portable.compile(_ratio, x=x)
    assert plan.route == "portable"
    x.value[0] = 2
    with _entered(_ratio) as visits, pytest.raises(VerificationError, match="VR-ENTRY"):
        portable.evaluate(plan)
    assert not visits


@pytest.mark.parametrize("reply", [b"false", b"[]", b"{}"])
def test_failed_checker_downgrade(monkeypatch, reply):
    """A malformed checker response cannot become a capability miss."""
    monkeypatch.setattr(runtime.checker, "evaluate_exact", lambda *a, **kw: reply)
    with (
        _entered(_ratio) as visits,
        pytest.raises(VerificationError, match="VR-SOURCE"),
    ):
        portable.evaluate(_ratio, x=_vector())
    assert not visits


@pytest.mark.parametrize(
    "fault", ["trace", "worker", "overflow", "admission", "mismatch"]
)
def test_internal_error_downgrade(monkeypatch, fault):
    """A fault during capture or after dispatch cannot schedule Python."""
    plan = portable.compile(_ratio, x=_vector())
    assert plan.route == "portable"
    errors = {"worker": RuntimeError, "overflow": OverflowError}

    def fail(*args, **kw):
        if fault == "trace":
            raise runtime.numpy.Unsupported("unsupported_operation")
        if fault == "admission":
            return None
        if fault == "mismatch":
            return (("value", Fraction(100)),)
        raise errors[fault]("execution fault")

    if fault == "trace":
        monkeypatch.setattr(runtime.numpy, "_check_numpy", fail)
    else:
        monkeypatch.setattr(
            runtime, "admit" if fault == "admission" else "_dispatch", fail
        )
    with (
        _entered(_ratio) as visits,
        pytest.raises(errors.get(fault, VerificationError)),
    ):
        portable.evaluate(plan)
    assert not visits


def test_missing_or_broken_binary(tmp_path, monkeypatch):
    """A missing build is optional. A corrupt selected library is a fault."""
    binary = tmp_path / "broken.so"
    monkeypatch.setattr(radix, "_target", lambda: (binary, []))
    assert radix._load() is None
    binary.write_bytes(b"invalid library")
    with pytest.raises(RuntimeError, match="VR-STOP"):
        radix._load()


def test_fallback_transitions():
    """Replay all authority combinations against an independent decision table."""
    project = Path(__file__).resolve().parents[1] / "lean"
    subprocess.run(
        ["lake", "build", "Portable.Certification.Fallback"], cwd=project, check=True
    )
    lines = [
        "import Portable.Certification.Fallback",
        "open Portable.Certification.Routing",
    ]
    for host in (False, True):
        for gpu in (False, True):
            for screen in (False, True):
                policy = f"(⟨{host},{gpu},{screen}⟩ : Authority)".replace(
                    "True", "true"
                ).replace("False", "false")
                fallback = ".running .cpuExact" if host else ".stopped"
                refine = ".running .deviceExact" if gpu else fallback
                start = ".running .deviceScreen" if screen else refine
                cases = [
                    (".ready", ".capable", start),
                    (".ready", ".unavailable", fallback),
                ]
                for case in ("rounding", "sign"):
                    cases.append(
                        ("(.running .deviceScreen)", f"(.inconclusive .{case})", refine)
                    )
                for phase in (
                    "(.running .deviceScreen)",
                    "(.running .deviceExact)",
                    "(.running .cpuExact)",
                ):
                    for signal in (
                        ".unavailable",
                        ".requestNative",
                        "(.failed .execution)",
                        "(.failed .malformed)",
                        "(.failed .verification)",
                    ):
                        cases.append((phase, signal, ".stopped"))
                for phase, signal, expected in cases:
                    lines.append(
                        f"#guard transition {policy} {phase} {signal} == {expected}"
                    )
    replay = subprocess.run(
        ["lake", "env", "lean", "--stdin"],
        cwd=project,
        input="\n".join(lines) + "\n",
        capture_output=True,
        text=True,
    )
    assert replay.returncode == 0, replay.stdout + replay.stderr
