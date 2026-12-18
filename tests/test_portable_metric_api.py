"""Observe ordinary framework calls, frozen stage signatures and bound previews."""

from __future__ import annotations

import inspect
import json
import types
from dataclasses import replace
from fractions import Fraction
from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import torch
from pydantic import ValidationError

from tests import _compiler as portable
from tests import test_portable_plan
from tests.test_documentation_workflows import run_documented_script
from tests.test_portable_numpy_frontend import _distance, _gap, _ratio, _restart
from viper import _metric_numpy, metrics
from viper._file_identity import identify_path
from viper._metric_call import Group, PortableObservation
from viper._metric_signature import ArraySignature
from viper._verification.plan import verify_metric_signature
from viper.artifact_values import _FileObject
from viper.authoring import _compile_metric
from viper.config import BuildConfig, MetricConfig
from viper.evidence import VerificationError
from viper.metrics import (
    MeasurementSink,
    MetricError,
    MetricHandle,
    MetricSpec,
    RecordedMetric,
    _MetricInputs,
    bind_stage_metric,
    load_metric_object,
    measure,
    observation,
    recorded_observation,
    recorded_value,
)
from viper.references import _FileIdentity
from viper.stages import StageContext

checker = test_portable_plan.checker


@observation(metric_id="restart_separation")
def restart_separation(a_r, b_r, a_s, b_s):
    """Use the four documented products and the framework's own reductions."""
    a = a_r.mean(dim=0)
    b = b_r.mean(dim=0)
    c = a_s.mean(dim=0)
    d = b_s.mean(dim=0)
    same = torch.dot(a, c) + torch.dot(b, d)
    swapped = torch.dot(a, d) + torch.dot(b, c)
    return (same - swapped) / 2


SOURCE = "import torch\nfrom viper.metrics import observation\n" + inspect.getsource(
    restart_separation
)
NAMES = ("a_r", "b_r", "a_s", "b_s")


def sink(path: Path) -> MeasurementSink:
    """Use an actual synchronized measurement file for every managed assertion."""
    return MeasurementSink(
        path,
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ0",
        attempt_id=1,
        stage_id="measure",
        metric_id="restart_separation",
    )


def _registration(root: Path, source: str = SOURCE) -> tuple[Any, MetricSpec]:
    path = root / "restart.py"
    path.write_text(source)
    fn = load_metric_object(path, "restart_separation")
    spec = _compile_metric(root, measure(fn))
    saved = MetricSpec.model_validate_json(spec.model_dump_json())
    verify_metric_signature(saved, path.read_bytes())
    assert isinstance(saved.signature, ArraySignature)
    assert saved.signature.names == NAMES
    return fn, saved


def _groups() -> dict[str, Group]:
    data = torch.tensor([[2.0], [0.0], [2.0], [0.0]])
    raw = data.numpy().tobytes()
    file = _FileObject(_FileIdentity._from_bytes(raw), lambda: BytesIO(raw))
    return {
        name: Group(file, ("x",), (i,), data[i : i + 1]) for i, name in enumerate(NAMES)
    }


@pytest.mark.parametrize(
    "workspace", [False, True], ids=["registration", "execution_run_restart"]
)
def test_ordinary_stage_and_direct_calls(tmp_path: Path, workspace: bool) -> None:
    """Exercise autograd, real stage registration, loaded plans and persisted rows."""
    if workspace:
        _execution_run_restart(tmp_path)
        return
    args = [torch.tensor([[v]], requires_grad=True) for v in (2.0, 0.0, 2.0, 0.0)]
    score = restart_separation(*args)
    assert type(score) is torch.Tensor and score.dtype == args[0].dtype
    assert score.device == args[0].device and score.item() == 2.0
    score.backward()
    assert [x.grad.item() for x in args if x.grad is not None] == [1.0, -1.0, 1.0, -1.0]
    with pytest.raises(RuntimeError, match="1D|size|inconsistent"):
        restart_separation(args[0], args[1], args[2], torch.zeros((1, 3)))
    _, spec = _registration(tmp_path, _stage_source())
    file = tmp_path / "measurements.jsonl"
    stage_fn = load_metric_object(tmp_path / "restart.py", "measure_groups")
    handle = bind_stage_metric(
        tmp_path,
        spec,
        sink(file),
        _MetricInputs(MetricConfig()),
        stage_function=stage_fn,
    )
    out = tmp_path / "score.txt"
    source = _groups()["a_r"].file
    assert isinstance(source, _FileObject)
    stage_fn(
        StageContext(
            config=BuildConfig(),
            inputs={"groups": source},
            outputs={"score": out},
            metrics={stage_fn.__globals__["restart_separation"]: handle},
            numpy_generators={},
        )
    )
    row = RecordedMetric.model_validate_json(file.read_bytes())
    obs = recorded_observation(row)
    assert obs is not None
    assert out.read_text() == str(recorded_value(row))
    assert (
        recorded_value(row),
        row.producer.epoch,
        row.producer.step,
        obs.status,
    ) == (
        2.0,
        3,
        8,
        "certified",
    )
    assert obs and obs.route == "portable" and len(obs.sources) == 4
    assert obs.framework == "PyTorch" and obs.reason is None


def _stage_source() -> str:
    return (
        SOURCE
        + """
import hashlib
from pathlib import Path
from viper import execution, runs
from viper._metric_call import Group
from viper.authoring import stage, plan, input
from viper.config import BuildConfig
from viper.metrics import RecordedMetric, recorded_value, recorded_observation, measure
from viper.outputs import output
from viper.roles import DataRole
from viper.stages import build, StageContext
from examples.workflow_functions import load_text

@build(config=BuildConfig)
def measure_groups(context: StageContext[BuildConfig]) -> None:
    file=context.input_file("groups")
    data=torch.frombuffer(bytearray(file.read_bytes()),dtype=torch.float32).reshape(4,1)
    groups={name:Group(file,("x",),(i,),data[i:i+1])
            for i,name in enumerate(("a_r","b_r","a_s","b_s"))}
    score=context.metrics[restart_separation].evaluate(**groups,epoch=3,step=8)
    out=context.outputs["score"]
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(str(score.value))

selected=stage(measure_groups,stage_id="measure",file_access="declared",
    inputs=(input("groups",path="groups.bin",data_role=DataRole.TRAIN),),
    outputs={"score":output(relative_path="score.txt",loader=load_text,
                            data_role=DataRole.TRAIN)},
    computations=(measure(restart_separation),))
"""
    )


def _execution_run_restart(tmp_path: Path) -> None:
    """Run a separate workspace and recover the saved route by immutable reference."""
    declarations = _stage_source()
    actions = """result=execution.run(plan(stage=selected))
assert result.status=="succeeded"
assert runs.resolve(result.path)==result.reference
ref,=result.latest_attempt.measurement_files
raw=Path(ref.stored_at.path).read_bytes()
assert hashlib.sha256(raw).hexdigest()==ref.sha256
row=RecordedMetric.model_validate_json(raw)
obs=recorded_observation(row)
assert obs.status=="certified"
assert (recorded_value(row),row.producer.epoch,row.producer.step)==(2.,3,8)
assert obs.route=="portable" and len(obs.sources)==4
assert obs.reason is None and obs.framework=="PyTorch"
"""
    run_documented_script(
        tmp_path,
        "restart",
        declarations,
        actions,
        files={"groups.bin": "\x00\x00\x00@\x00\x00\x00\x00" * 2},
    )


def test_decorator_wraps_function() -> None:
    """Catch replacement by a wrapper even if its metadata looks identical."""

    def original(x):
        return x

    code = original.__code__
    decorated = observation(metric_id="identity")(original)
    assert decorated is original and decorated.__code__ is code
    x = torch.tensor(2.0, requires_grad=True)
    assert decorated(x) is x
    with pytest.raises(MetricError, match="duplicate"):
        observation(metric_id="again")(original)


@pytest.mark.usefixtures("metric_workspace")
def test_injected_context(tmp_path: Path) -> None:
    """Check exact arguments and reject ambiguous calls before any effects."""
    seen = []

    def once(x, y=1):
        seen.append(x)
        return x + y

    path = tmp_path / "out"
    handle = MetricHandle(once, sink(path), _MetricInputs(MetricConfig()))
    x = torch.tensor(3.0)
    assert handle.evaluate(x).value == 4.0
    assert handle.evaluate(x=x).value == 4.0
    assert len(seen) == 2 and all(arg is x for arg in seen)

    def requires_arg(c, x=3):
        raise AssertionError("missing argument must fail before entry")

    with pytest.raises(MetricError, match="VR-ENTRY"):
        MetricHandle(requires_arg, sink(path), _MetricInputs(MetricConfig())).evaluate()


@pytest.mark.usefixtures("metric_workspace")
def test_signature_substitution(tmp_path: Path) -> None:
    """Reject changed role order, calling convention and false source bindings."""
    _, spec = _registration(tmp_path)
    assert isinstance(spec.signature, ArraySignature)
    raw = (tmp_path / "restart.py").read_bytes()
    path = tmp_path / "rows"
    for signature in (
        "context",
        spec.signature.model_copy(update={"names": NAMES[::-1]}),
    ):
        bad = spec.model_copy(update={"signature": signature})
        with pytest.raises(VerificationError, match="signature"):
            verify_metric_signature(bad, raw)
        with pytest.raises(MetricError, match="VR-ENTRY"):
            bind_stage_metric(tmp_path, bad, sink(path), _MetricInputs(MetricConfig()))
    handle = bind_stage_metric(
        tmp_path, spec, sink(path), _MetricInputs(MetricConfig())
    )
    groups = _groups()
    groups["a_r"] = replace(groups["a_r"], rows=(1,))
    with pytest.raises(VerificationError, match="VR-ENTRY"):
        handle.evaluate(**groups, epoch=None, step=None, require_certified=True)
    assert not path.exists()
    (tmp_path / "restart.py").write_bytes(raw + b"\n# changed after registration\n")
    with pytest.raises(MetricError, match="VR-ENTRY"):
        handle.evaluate(**_groups(), epoch=None, step=None, require_certified=True)
    assert not path.exists()


@pytest.mark.usefixtures("metric_workspace")
def test_standalone_and_managed_agree(tmp_path: Path) -> None:
    """Compare three real invocations and their ordered input references."""
    fn, spec = _registration(tmp_path)
    groups = _groups()
    preview = portable.compile(fn, **groups)
    assert preview.route == "portable" and preview.frontend == "PyTorch"
    assert preview.expression is not None and preview.reason is None
    direct = portable.evaluate(fn, **groups)
    compiled = portable.evaluate(preview)
    stage = bind_stage_metric(
        tmp_path, spec, sink(tmp_path / "rows"), _MetricInputs(MetricConfig())
    )
    measured = stage.evaluate(**groups, epoch=None, step=None, require_certified=True)
    row = RecordedMetric.model_validate_json((tmp_path / "rows").read_bytes())
    assert measured.value == metrics.load(measured.ref).value == recorded_value(row)
    assert direct.fields == compiled.fields == (("value", recorded_value(row)),)
    obs = recorded_observation(row)
    assert obs is not None
    observations = (direct.evidence, compiled.evidence, obs)
    assert len({o.owner for o in observations}) == 3
    assert all(
        o.route == "portable"
        and o.sources == preview.sources
        and o.status == "certified"
        for o in observations
    )

    def plain(x):
        return {"z": x.sum(), "a": x.mean()}

    x = torch.tensor([1.0, 3.0])
    assert portable.evaluate(plain, x=x).fields == (("z", 4.0), ("a", 2.0))


def test_stale_compilation(tmp_path: Path) -> None:
    """Reject changed source, loaded code and mutable tensor contents."""
    fn, _ = _registration(tmp_path)
    plan = portable.compile(fn, **_groups())
    (tmp_path / "restart.py").write_text(SOURCE.replace("/ 2", "/ 3") + "\n# changed\n")
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)

    def square(x):
        return x * x

    x = torch.tensor(2.0)
    frozen = portable.compile(square, x=x)
    x.add_(1)
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(frozen)
    updated = portable.compile(square, x=x)
    square.__code__ = (lambda x: x + x).__code__
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(updated)


def test_changed_bindings() -> None:
    """Substitution by equal values still changes the original occurrence."""
    groups = _groups()
    plan = portable.compile(restart_separation, **groups)
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan, **groups)
    groups["a_r"], groups["a_s"] = groups["a_s"], groups["a_r"]
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(replace(plan, _kwargs=tuple(groups.items())))


def test_compile_runs_native() -> None:
    """Inspection must not enter a mutating body or produce an observation."""
    calls = []

    def mutating(x):
        calls.append(x)
        return x.add_(1)

    x = torch.tensor(2.0)
    plan = portable.compile(mutating, x=x)
    assert plan.reason == "unsupported_effect" and not calls and x.item() == 2.0
    assert portable.evaluate(plan).value == 3.0
    assert len(calls) == 1 and calls[0] is x and x.item() == 3.0


def test_guard_closure_and_defaults() -> None:
    """Reject changed option defaults and captured constants before side effects."""
    state = {"bias": 1.0}
    seen = []

    def shift(x, scale=2.0):
        seen.append(x)
        return x * scale + state["bias"]

    x = torch.tensor(1.0)
    plan = portable.compile(shift, x=x)
    state["bias"] = 3.0
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)
    plan = portable.compile(shift, x=x)
    shift.__defaults__ = (4.0,)
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)
    assert not seen


def test_no_inspection_hooks() -> None:
    """A callable object may have effectful reflection hooks."""
    seen = []

    class Foreign:
        def __getattr__(self, name):
            seen.append(name)
            raise AttributeError(name)

        def __call__(self, x):
            seen.append(x)
            return x

    with pytest.raises(TypeError, match="VR-TOOLS"):
        portable.compile(Foreign(), x=1)
    assert not seen


def test_unavailable_source_and_options() -> None:
    """Keep native options and disclose unavailable inspection separately."""
    dynamic = eval(compile("lambda x: x.sum()", "<cell>", "eval"))
    x = torch.tensor([2.0, 4.0])
    answer = portable.evaluate(dynamic, x=x)
    assert answer.value == 6 and answer.evidence.reason == "unavailable_source"

    def variance(x, *, correction):
        return torch.var(x, correction=correction)

    for option in (0, 1):
        result = portable.evaluate(variance, x=x, correction=option)
        assert result.value == variance(x, correction=option).item()
        assert result.evidence.reason == "unsupported_option"

    def total(x):
        return x.sum()

    for dtype in (torch.bfloat16, torch.float64):
        assert (
            portable.evaluate(total, x=x.to(dtype)).evidence.reason
            == "unsupported_dtype"
        )
    assert (
        portable.evaluate(total, x=x.reshape(1, 1, 2)).evidence.reason
        == "unsupported_shape"
    )


@pytest.mark.parametrize(
    ("indices", "data"),
    [
        ((0, 0), (1.0, 1.0)),
        ((1, 0), (1.0, 1.0)),
        ((0, 1), (1.0, float("nan"))),
        ((0, 1), (float("inf"), 1.0)),
    ],
)
@pytest.mark.usefixtures("metric_workspace")
def test_unread_group_checked_before_native_entry(
    indices: tuple[int, int], data: tuple[float, float], tmp_path: Path
) -> None:
    """Reject invalid source membership even for unused native parameters."""
    raw = torch.tensor(data, dtype=torch.float32).numpy().tobytes()
    file = _FileObject(_FileIdentity._from_bytes(raw), lambda: BytesIO(raw))
    y = Group(file, ("x",), indices, torch.tensor(data).reshape(2, 1))
    events = []

    def ignored(x, y):
        events.append(y)
        return torch.log(x).sum()

    x = torch.ones(2)
    with pytest.raises(VerificationError, match="VR-ENTRY"):
        portable.evaluate(ignored, x=x, y=y)
    path = tmp_path / "observations"
    handle = MetricHandle(ignored, sink(path), _MetricInputs(MetricConfig()))
    with pytest.raises(VerificationError, match="VR-ENTRY"):
        handle.evaluate(x=x, y=y)
    assert not events and not path.exists()


def test_local_helper_named_like_library() -> None:
    """Expose an unknown Python helper without entering it during inspection."""
    events = []

    def dot(x):
        events.append(x)
        return x.sum()

    def metric_fn(x):
        return dot(x)

    x = torch.ones(2)
    plan = portable.compile(metric_fn, x=x)
    assert not events
    assert plan.reason == "unsupported_operation"
    assert plan.operation == "dot" and plan.line
    assert portable.evaluate(plan).value == 2.0
    assert len(events) == 1 and events[0] is x


@pytest.mark.parametrize("nested", [False, True])
def test_module_binding_rechecked_before_native_entry(nested: bool) -> None:
    """A module captured through a closure can replace an operation after preview."""
    lib = types.ModuleType("torch")
    inner = types.ModuleType("stat")
    vars(lib)["stat"] = inner
    events = []

    def original(x):
        events.append("original")
        return x.sum()

    def replacement(x):
        events.append("replacement")
        return x.mean()

    def direct(x):
        return lib.sum(x)

    def indirect(x):
        return lib.stat.sum(x)

    target = inner if nested else lib
    vars(target)["sum"] = original
    x = torch.ones(2)
    plan = portable.compile(indirect if nested else direct, x=x)
    assert not events
    assert plan.reason == "unsupported_operation"
    assert portable.evaluate(plan).value == 2.0
    events.clear()
    vars(target)["sum"] = replacement
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)
    assert not events


def test_mutated_module_implementation() -> None:
    """Check changes in a captured helper even when its identity stays the same."""
    lib = types.ModuleType("library")

    def first(x):
        return x.sum()

    def second(x):
        return x.mean()

    def total(x):
        return lib.sum(x)

    vars(lib)["sum"] = first
    plan = portable.compile(total, x=torch.ones(2))
    first.__code__ = second.__code__
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)


def test_parameter_rebinding_before_entry() -> None:
    """Guard the standard parameter subclass across in-place updates."""
    calls = []

    def total(x):
        calls.append(1)
        return x.sum()

    x = torch.nn.Parameter(torch.ones(2), requires_grad=False)
    plan = portable.compile(total, x=x)
    x.add_(1)
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)
    assert not calls
    assert portable.evaluate(total, x=x).value == 4
    assert calls == [1]


def test_transitive_module_rebinding() -> None:
    """Guard captured module operations of reachable ordinary helpers."""
    lib = types.ModuleType("foreign")
    vars(lib)["sum"] = torch.sum
    calls = []

    def helper(x):
        return lib.sum(x)

    def total(x):
        calls.append(1)
        return helper(x)

    plan = portable.compile(total, x=torch.ones(2))
    vars(lib)["sum"] = torch.mean
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)
    assert not calls


@pytest.mark.usefixtures("metric_workspace")
def test_unannotated_array_record(tmp_path: Path) -> None:
    """A frozen ordinary declaration cannot receive an implicit context."""
    calls = []

    def constant(x):
        calls.append(x)
        return 1.0

    declaration = ArraySignature(
        version="metric/array/v1",
        names=("x",),
        positional_only=0,
        keyword_only=(),
        optional=(),
        annotated=False,
    )
    path = tmp_path / "out"
    handle = MetricHandle(
        constant, sink(path), _MetricInputs(MetricConfig()), declaration
    )
    with pytest.raises(MetricError, match="VR-ENTRY"):
        handle.evaluate()
    assert not calls and not path.exists()
    x = torch.ones(1)
    assert handle.evaluate(x).value == 1.0 and len(calls) == 1 and calls[0] is x


def test_tensor_subclass_cannot_reuse_an_opaque_binding() -> None:
    """Keep immediate native calls available without trusting an opaque snapshot."""

    class Derived(torch.Tensor):
        pass

    calls = []

    def total(x):
        calls.append(1)
        return x.sum()

    x = torch.ones(2).as_subclass(Derived)
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        metrics.compile(total, x=x)
    x.add_(1)
    assert not calls
    assert portable.evaluate(total, x=x).value == 4.0
    assert calls == [1]


def test_nested_code_member_binding() -> None:
    """Read dependencies of lexical code objects without instantiating helpers."""
    calls = []
    lib = types.ModuleType("lib")
    vars(lib)["sum"] = torch.sum

    def total(x):
        def inner(y):
            return lib.sum(y)

        calls.append(1)
        return inner(x)

    plan = portable.compile(total, x=torch.ones(2))
    vars(lib)["sum"] = torch.mean
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)
    assert not calls


def test_preview_does_not_resolve_deferred_annotations() -> None:
    """Reading a Python signature must leave annotation code unevaluated."""
    events: list[str] = []
    scope: dict[str, Any] = {"events": events}
    source = "def total(x: events.append('annotation')):\n    return x.sum()"
    exec(compile(source, "<deferred>", "exec", dont_inherit=True), scope)
    events.clear()  # Earlier interpreters evaluate annotations at definition time.
    plan = portable.compile(scope["total"], x=torch.ones(2))
    assert events == []
    assert portable.evaluate(plan).value == 2.0
    assert events == []


def test_writeable_flag_invalidates_preview() -> None:
    """Flags influence lawful native branches even when array bytes agree."""
    calls = []

    def score(x):
        calls.append(1)
        return x.sum() if x.flags.writeable else 0.0

    x = np.ones(2, dtype=np.float32)
    plan = portable.compile(score, x=x)
    x.setflags(write=False)
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)
    assert calls == []
    assert portable.evaluate(score, x=x).value == 0.0
    assert calls == [1]


def test_object_array_has_no_reusable_byte_snapshot() -> None:
    """An unchanged object pointer cannot authenticate a changed referent."""
    calls = []

    def score(x):
        calls.append(1)
        return x[0][0]

    x = np.empty(1, dtype=object)
    x[0] = [2.0]
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        metrics.compile(score, x=x)
    x[0][0] = 7.0
    assert calls == []
    assert portable.evaluate(score, x=x).value == 7.0
    assert calls == [1]


def test_option_snapshot_before_entry() -> None:
    """Recheck a captured option and refuse an uninspectable input."""
    calls = []
    options = types.SimpleNamespace(scale=2.0)

    def score(x):
        calls.append(1)
        return x * options.scale

    plan = portable.compile(score, x=2.0)
    options.scale = 3.0
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)
    assert calls == []
    assert portable.evaluate(score, x=2.0).value == 6.0
    assert calls == [1]

    class Options:
        value = 2.0

    def read(x):
        calls.append(2)
        return x.value

    opaque = Options()
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        metrics.compile(read, x=opaque)
    opaque.value = 3.0
    assert calls == [1]
    assert portable.evaluate(read, x=opaque).value == 3.0
    assert calls == [1, 2]
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        metrics.compile(read, x=Options)
    Options.value = 4.0
    assert calls == [1, 2]
    assert portable.evaluate(read, x=Options).value == 4.0
    assert calls == [1, 2, 2]


@pytest.mark.parametrize("nested", [False, True])
def test_explicit_module_option_before_entry(nested: bool) -> None:
    """A module with a stable identity and version can change arbitrary data."""
    calls = []
    options = types.ModuleType("options")
    vars(options)["scale"] = 2.0

    def score(arg):
        calls.append(1)
        return arg[0].scale if nested else arg.scale

    value = [options] if nested else options
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        metrics.compile(score, arg=value)
    vars(options)["scale"] = 3.0
    assert calls == []
    assert portable.evaluate(score, arg=value).value == 3.0
    assert calls == [1]


@pytest.mark.parametrize("kind", ["positional", "keyword", "helper", "captured"])
def test_indirect_module_options(kind: str) -> None:
    """Account for data reached through defaults and lexical containers."""
    calls = []
    module = types.ModuleType("options")
    vars(module)["scale"] = 2.0
    options = [module]

    def positional(x, arg=options):
        calls.append(1)
        return x * arg[0].scale

    def keyword(x, *, arg=options):
        calls.append(1)
        return x * arg[0].scale

    def helper(x):
        return positional(x)

    def captured(x):
        calls.append(1)
        return x * options[0].scale

    score = {
        "positional": positional,
        "keyword": keyword,
        "helper": helper,
        "captured": captured,
    }[kind]
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        metrics.compile(score, x=1.0)
    vars(module)["scale"] = 3.0
    assert calls == []
    assert portable.evaluate(score, x=1.0).value == 3.0
    assert calls == [1]


@pytest.mark.parametrize("via_default", [False, True])
def test_module_receiver_in_container(via_default: bool) -> None:
    """Revalidate method receivers reached indirectly through lexical data."""
    module = types.ModuleType("options")
    readers = [module.__dir__]
    calls = []

    def helper(x, options=readers):
        calls.append(1)
        return x * len(tuple(options[0]()))

    def score(x):
        if via_default:
            return helper(x)
        calls.append(1)
        return x * len(tuple(readers[0]()))

    with pytest.raises(VerificationError, match="VR-TOOLS"):
        metrics.compile(score, x=1.0)
    vars(module)["scale"] = 3.0
    assert calls == []
    assert portable.evaluate(score, x=1.0).value == len(dir(module))
    assert calls == [1]


def test_immutable_method_receiver() -> None:
    """A builtin class method can be supplied explicitly or by closure."""
    make = dict.fromkeys

    def score(x):
        return x * len(make(("a", "b")))

    def explicit(x, factory):
        return x * len(factory(("a", "b")))

    for fn, kw in ((score, {}), (explicit, {"factory": make})):
        plan = portable.compile(fn, x=1.0, **kw)
        assert portable.evaluate(plan).value == 2.0
        assert portable.evaluate(fn, x=1.0, **kw).value == 2.0


def test_bound_method_option_before_entry() -> None:
    """A stable callable identity can refer to a changing receiver."""
    calls = []
    options = {"scale": 2.0}

    def score(lookup):
        calls.append(1)
        return lookup("scale")

    plan = portable.compile(score, lookup=options.get)
    options["scale"] = 3.0
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)
    assert calls == []
    assert portable.evaluate(score, lookup=options.get).value == 3.0
    assert calls == [1]


def test_unchanged_framework_dispatcher() -> None:
    """A framework operation stays usable on an unchanged bound array."""

    def score(x):
        return np.dot(x, x)

    x = np.ones(3, dtype=np.float32)
    plan = portable.compile(score, x=x)
    assert portable.evaluate(plan).value == portable.evaluate(score, x=x).value == 3.0


@pytest.mark.parametrize("leaf", [True, False])
def test_gradient_binding_before_entry(leaf: bool) -> None:
    """Recheck an independent gradient even when all forward values match."""
    calls = []

    def score(x):
        calls.append(1)
        return x.grad.item()

    x = torch.tensor(1.0, requires_grad=True)
    if not leaf:
        x = x * 2
        assert not x.is_leaf and not x.retains_grad
    x.grad = torch.tensor(2.0)
    plan = portable.compile(score, x=x)
    x.grad.add_(1.0)
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)
    assert calls == []
    assert portable.evaluate(score, x=x).value == 3.0
    assert calls == [1]


@pytest.mark.filterwarnings("ignore:torch.quantize_per_tensor:UserWarning")
@pytest.mark.parametrize("channel", [False, True])
def test_quantization_binding_before_entry(channel: bool) -> None:
    """Equal integer storage can denote different real values after copy."""
    calls = []

    def score(x):
        calls.append(1)
        return x.dequantize().item()

    def quantize(n):
        value = torch.tensor([float(n)])
        if channel:
            return torch.quantize_per_channel(
                value, torch.tensor([n / 4]), torch.tensor([0]), 0, torch.quint8
            )
        return torch.quantize_per_tensor(value, n / 4, 0, torch.quint8)

    x = quantize(1)
    replacement = quantize(2)
    assert torch.equal(x.int_repr(), replacement.int_repr())
    plan = portable.compile(score, x=x)
    x.copy_(replacement)
    with pytest.raises(VerificationError, match="VR-TOOLS"):
        portable.evaluate(plan)
    assert calls == []
    assert portable.evaluate(score, x=x).value == 2.0
    assert calls == [1]


def _numpy_groups():
    """Keep exact source rows with a unit that an FP32 dot product loses."""
    data = np.array(
        [[2**24, 1], [2**24, 0], [2**24, 0], [1, 1], [0, 0], [0, 0], [0, 0]],
        dtype="<f4",
    )
    raw = data.tobytes()
    file = _FileObject(_FileIdentity._from_bytes(raw), lambda: BytesIO(raw))
    return [
        portable.Group(file, ("p", "q"), rows, data[list(rows)])
        for rows in ((0,), (1, 2), (3,), (4, 5, 6))
    ]


@pytest.mark.usefixtures("metric_workspace")
def test_numpy_bound_execution(tmp_path: Path, checker: Path) -> None:
    """Compare a native tie, exact standalone fields and the reloaded stage value."""
    groups = _numpy_groups()
    assert _restart(*(g.value for g in groups))["same_minus_swapped"] == 0
    preview = portable.compile(_restart, **dict(zip("abcd", groups, strict=True)))
    assert preview.route == "portable" and preview.expression is not None
    result = portable.evaluate(preview)
    assert isinstance(result.evidence, PortableObservation)
    assert result.evidence.exact[-1] == ("same_minus_swapped", Fraction(1, 2))
    assert result.fields[-1] == ("same_minus_swapped", 0.5)
    assert result.evidence.checker_sha256 == identify_path(checker)[0].sha256
    assert result.evidence.executions[0] != result.evidence.executions[1]
    path = tmp_path / "numpy"
    handle = MetricHandle(_gap, sink(path), _MetricInputs(MetricConfig()))
    measured = handle.evaluate(*groups, epoch=2, step=7)
    row = RecordedMetric.model_validate_json(path.read_bytes())
    assert measured.value == metrics.load(measured.ref).value == recorded_value(row)
    obs = recorded_observation(row)
    assert obs is not None
    assert obs.status == "certified" and recorded_value(row) == 0.5
    assert RecordedMetric.model_validate_json(path.read_bytes()) == row
    for key, value in (("value", 0.0), ("status", "native"), ("receipt", "0" * 64)):
        raw = json.loads(path.read_bytes())
        if key == "value":
            raw["fields"][0][1] = 0
        else:
            receipt = json.loads(raw["producer"]["evidence"])
            receipt["observation"][key] = value
            raw["producer"]["evidence"] = json.dumps(receipt)
        with pytest.raises(ValidationError):
            RecordedMetric.model_validate_json(json.dumps(raw))


@pytest.mark.parametrize("framework", ["NumPy", "JAX"])
def test_numpy_execution_run(tmp_path: Path, checker: Path, framework: str) -> None:
    """Reach the common entry through a real declared stage and reopen the sink."""
    declarations = (
        _stage_source()
        .replace(
            SOURCE,
            """
import numpy as np
from viper.metrics import observation

@observation(metric_id="restart_separation")
def restart_separation(a_r,b_r,a_s,b_s):
    a,b=a_r.mean(axis=0),b_r.mean(axis=0)
    c,d=a_s.mean(axis=0),b_s.mean(axis=0)
    return (a@c+b@d-(a@d+b@c))/2
""",
        )
        .replace(
            "torch.frombuffer(bytearray(file.read_bytes()),dtype=torch.float32)",
            'np.frombuffer(file.read_bytes(),dtype="<f4")',
        )
    )
    if framework == "JAX":
        declarations = declarations.replace(
            "import numpy as np", "import numpy as np\nimport jax.numpy as jnp"
        ).replace(
            'np.frombuffer(file.read_bytes(),dtype="<f4")',
            'jnp.asarray(np.frombuffer(file.read_bytes(),dtype="<f4"))',
        )
    run_documented_script(
        tmp_path,
        "numpy_stage",
        declarations,
        """
result=execution.run(plan(stage=selected))
assert result.status=="succeeded"
ref,=result.latest_attempt.measurement_files
raw=Path(ref.stored_at.path).read_bytes()
assert hashlib.sha256(raw).hexdigest()==ref.sha256
row=RecordedMetric.model_validate_json(raw)
obs=recorded_observation(row)
assert obs.status=="certified"
assert (recorded_value(row),row.producer.epoch,row.producer.step)==(2.,3,8)
assert obs.backend=="exact-cpu" and len(obs.sources)==4
assert obs.framework=="FRAMEWORK"
""".replace("FRAMEWORK", framework),
        files={"groups.bin": "\x00\x00\x00@\x00\x00\x00\x00" * 2},
    )


def test_numpy_native_and_stale(checker: Path) -> None:
    """Allow unbound and mixed calls while refusing a changed authenticated source."""
    x = _numpy_groups()[0]

    def mixed(x):
        """A single unsupported output moves the whole call to native evaluation."""
        y = x.mean(axis=0)
        return {"sum": np.sum(y), "root": np.sqrt(np.sum(y))}

    result = portable.evaluate(mixed, x=x)
    assert result.status == "native" and result.evidence.operation == "np.sqrt"
    assert (
        portable.evaluate(_distance, x=x.value[0], y=x.value[0]).evidence.reason
        == "unbound_inputs"
    )
    vector = replace(x, rows=(x.rows[0],), value=x.value[0])
    plan = portable.compile(_distance, x=vector, y=vector)
    assert plan.route == "portable"
    x.value[0, 0] = 12
    with pytest.raises(VerificationError, match="differs from source"):
        portable.evaluate(plan)


def test_numpy_execution_errors(monkeypatch, checker: Path) -> None:
    """Check zero denominators, internal faults and checker failure without retry."""
    x = _numpy_groups()[-1]
    vector = replace(x, rows=(x.rows[0],), value=x.value[0])
    with pytest.raises(VerificationError):
        portable.evaluate(_ratio, x=vector)

    def fail(*args, **kwargs):
        """Fail after the numerical plan is committed."""
        raise VerificationError("rejected")

    monkeypatch.setattr(_metric_numpy.checker, "evaluate_exact", fail)
    with pytest.raises(VerificationError, match="rejected"):
        portable.evaluate(_distance, x=vector, y=vector)
    monkeypatch.setattr(_metric_numpy, "_dispatch", fail)
    with pytest.raises(VerificationError, match="rejected"):
        portable.evaluate(_distance, x=vector, y=vector)
