"""Check the frozen metric signature against source and the Lean predicate."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from tests.test_entity_resolution import _fit, _source
from viper import _subprocess as subprocess
from viper._entity_probe import Probe, ResolutionError
from viper._entity_resolution import EntityWorker
from viper._file_identity import identify_path
from viper._metric_signature import ArraySignature, MetricSignature
from viper._verification.plan import verify_metric_signature
from viper.authoring import _compile_metric
from viper.config import MetricConfig
from viper.evidence import VerificationError
from viper.experiments import ExperimentSpec, ReplicateSpec
from viper.metrics import (
    MeasurementSink,
    MetricContext,
    MetricError,
    MetricSpec,
    bind_stage_metric,
    load_metric_object,
    measure,
    validate_assignments,
    validate_metric_definition,
)

ROOT = Path(__file__).resolve().parents[1]
PAIR = (("left", 13), ("right", 15))
PARAMS = "left: GeneProgram, right: GeneProgram"
SOURCE = """from __future__ import annotations
from viper.metrics import metric

class GeneProgram:
    pass

@metric(metric_id="similarity", mode="stateless"{option})
def cosine_similarity({params}) -> {result}:
    raise AssertionError("eligibility must precede entry")
"""


@pytest.fixture(scope="session")
def probe() -> Probe:
    """Use the actual executable for every joint decision."""
    subprocess.run(["lake", "build", "probe"], cwd=ROOT / "lean", check=True)
    binary = ROOT / "lean/.lake/build/bin/probe"
    return Probe(binary, identify_path(binary)[0])


def _declare(
    root: Path,
    params: str = PARAMS,
    result: str = "float",
    joint: str | None = None,
    change: Callable[[str], str] = lambda x: x,
) -> tuple[Any, MetricSpec, bytes]:
    """Build a real decorated workspace function and freeze it through authoring."""
    option = "" if joint is None else f', joint="{joint}"'
    file = root / "similarity.py"
    source = change(SOURCE.format(params=params, result=result, option=option))
    file.write_text(source)
    fn = load_metric_object(file, "cosine_similarity")
    frozen = _compile_metric(root, measure(fn))
    return fn, frozen, file.read_bytes()


def test_derive_ordered_roles(tmp_path: Path, probe: Probe) -> None:
    """Round-trip actual positional parameters, class bytes and result type."""
    fn, spec, raw = _declare(tmp_path, "left: GeneProgram, /, right: GeneProgram")
    plan = ExperimentSpec(
        experiment_id="diagnostics",
        factors=(),
        variant_ids=("baseline",),
        replicates=(ReplicateSpec(replicate_id="r1", seed=7),),
        metrics=(spec,),
    )
    saved = ExperimentSpec.model_validate_json(plan.model_dump_json()).metrics[0]
    assert saved == spec and saved.implementation.symbol == "cosine_similarity"
    shape = saved.signature
    assert isinstance(shape, MetricSignature)
    assert shape.names == ("left", "right")
    assert shape.positional_only == 1 and shape.result == "float64"
    assert shape.value_type.symbol == "GeneProgram"
    assert shape.value_type.path == saved.implementation.path
    assert shape.value_type.sha256 == saved.implementation.sha256
    verify_metric_signature(saved, raw, raw)
    validate_metric_definition(tmp_path, saved)
    validate_assignments(tmp_path, saved, fn, (PAIR,), probe)


@pytest.mark.parametrize(
    "params,result",
    [
        ("", "float"),
        ("left, right: GeneProgram", "float"),
        ("left: Missing", "float"),
        ("left: GeneProgram | int", "float"),
        ("left: GeneProgram, right: int", "float"),
        (PARAMS, "int"),
        ("*args: GeneProgram", "float"),
        ("**kwargs: GeneProgram", "float"),
        ("*, left: GeneProgram", "float"),
        ("left: GeneProgram=None", "float"),
        ("left: int", "float"),
    ],
)
def test_reject_incomplete_signature(tmp_path: Path, params: str, result: str) -> None:
    """Reject ambiguous declarations before selecting any value."""
    with pytest.raises(MetricError, match="signature"):
        _declare(tmp_path, params, result)


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s.replace("def cosine", "async def cosine"),
        lambda s: s.replace("raise AssertionError", "yield AssertionError"),
        lambda s: s + "\ncosine_similarity.__signature__ = None\n",
        lambda s: s + "\ncosine_similarity.__wrapped__ = str\n",
        lambda s: s.replace(
            "@metric", '@metric(metric_id="similarity", mode="stateless")\n@metric'
        ),
        lambda s: s.replace(" -> float", ""),
    ],
)
def test_reject_alternative_call_conventions(
    tmp_path: Path, change: Callable[[str], str]
) -> None:
    """Reject reflection overrides, duplicate metadata and delayed calls."""
    with pytest.raises(MetricError, match="signature"):
        _declare(tmp_path, change=change)


@pytest.mark.parametrize(
    "field,value",
    [
        ("names", ("right", "left")),
        ("positional_only", 1),
        ("joint", "allow_aliases"),
    ],
)
def test_corrupt_frozen_role(
    tmp_path: Path, field: str, value: object, probe: Probe
) -> None:
    """Reject metadata substitution on reload and at runtime."""
    fn, spec, raw = _declare(tmp_path, joint="distinct_keys")
    data = spec.model_dump()
    data["signature"][field] = value
    corrupt = MetricSpec.model_validate(data)
    with pytest.raises(VerificationError, match="signature"):
        verify_metric_signature(corrupt, raw, raw)
    with pytest.raises(MetricError, match="signature"):
        validate_assignments(tmp_path, corrupt, fn, (PAIR,), probe)


def test_signature_is_mandatory(tmp_path: Path) -> None:
    """Deleting the signature or changing its mode cannot enable context entry."""
    _, spec, raw = _declare(tmp_path)
    data = spec.model_dump()
    data.pop("signature")
    with pytest.raises(ValidationError, match="signature"):
        MetricSpec.model_validate(data)
    with pytest.raises(VerificationError, match="signature"):
        verify_metric_signature(spec.model_copy(update={"signature": "context"}), raw)
    with pytest.raises(VerificationError, match="signature"):
        verify_metric_signature(spec, raw, raw + b"# substituted")


@pytest.mark.parametrize(
    "joint,keys,valid",
    [
        ("allow_aliases", (13, 13), True),
        ("distinct_keys", (13, 13), False),
        ("distinct_keys", (15, 13), True),
        ("increasing_keys", (15, 13), False),
        ("increasing_keys", (13, 15), True),
        ("increasing_keys", (13, 13), False),
    ],
)
def test_joint_rule(
    tmp_path: Path, probe: Probe, joint: str, keys: tuple[int, int], valid: bool
) -> None:
    """Individually admissible keys can form an inadmissible ordered pair."""
    fn, spec, _ = _declare(tmp_path, joint=joint)
    roles = (("left", keys[0]), ("right", keys[1]))
    if valid:
        validate_assignments(tmp_path, spec, fn, (roles,), probe)
    else:
        with pytest.raises(MetricError, match="signature"):
            validate_assignments(tmp_path, spec, fn, (roles,), probe)


@pytest.mark.parametrize(
    "roles",
    [
        (),
        PAIR[::-1],
        PAIR[:1],
        (("left", 13), ("left", 15)),
        (("left", True), ("right", 15)),
        (("left", 13), ("right", -1)),
    ],
)
def test_reject_wrong_assignment(
    tmp_path: Path, probe: Probe, roles: tuple[tuple[str, int], ...]
) -> None:
    """Retain every ordered role and require natural-number keys."""
    fn, spec, _ = _declare(tmp_path)
    with pytest.raises(MetricError, match="signature"):
        validate_assignments(tmp_path, spec, fn, (roles,), probe)


def test_equal_payloads_keep_distinct_keys(tmp_path: Path, probe: Probe) -> None:
    """Two checked rows can have identical payloads and still be different inputs."""
    file = _fit()
    source = _source(file)
    a, b = EntityWorker(ROOT, probe).resolve(source, file, source, PAIR)
    assert a.key != b.key and a.value.weights.tobytes() == b.value.weights.tobytes()
    fn, spec, _ = _declare(tmp_path, joint="distinct_keys")
    validate_assignments(
        tmp_path, spec, fn, (((a.role, a.key), (b.role, b.key)),), probe
    )
    with pytest.raises(MetricError, match="signature"):
        validate_assignments(
            tmp_path, spec, fn, (PAIR, ((a.role, a.key), (b.role, a.key))), probe
        )


def test_direct_type_import(
    tmp_path: Path, probe: Probe, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pin source bytes for a type defined outside the metric implementation."""
    module = tmp_path / "example_programs.py"
    module.write_text("class GeneProgram:\n    pass\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    fn, spec, raw = _declare(
        tmp_path,
        change=lambda s: s.replace(
            "class GeneProgram:\n    pass", "from example_programs import GeneProgram"
        ),
    )
    assert isinstance(spec.signature, MetricSignature)
    assert spec.signature.value_type.path == "example_programs.py"
    verify_metric_signature(spec, raw, module.read_bytes())
    validate_assignments(tmp_path, spec, fn, (PAIR,), probe)
    module.write_text("class GeneProgram:\n    changed = True\n")
    with pytest.raises(VerificationError, match="signature"):
        verify_metric_signature(spec, raw, module.read_bytes())
    with pytest.raises(MetricError, match="signature"):
        validate_assignments(tmp_path, spec, fn, (PAIR,), probe)


def test_context_name_is_not_a_fallback(tmp_path: Path) -> None:
    """Use the declared entity type even if a positional role is named context."""
    _, spec, raw = _declare(tmp_path, "context: GeneProgram")
    assert isinstance(spec.signature, MetricSignature)
    with pytest.raises(VerificationError, match="signature"):
        verify_metric_signature(spec.model_copy(update={"signature": "context"}), raw)


@pytest.mark.parametrize("name", ["context", "ctx", "_context", "_ctx"])
def test_context_requires_declared_type(tmp_path: Path, name: str) -> None:
    """A parameter name alone cannot switch the calling convention."""
    # Array declarations can have arbitrary names. A context-shaped spelling
    # gives no authority to inject a value into an ordinary call.
    _, ordinary, source = _declare(tmp_path, name)
    assert isinstance(ordinary.signature, ArraySignature)
    assert ordinary.signature.names == (name,) and not ordinary.signature.annotated
    verify_metric_signature(ordinary, source)
    with pytest.raises(VerificationError, match="signature"):
        verify_metric_signature(
            ordinary.model_copy(update={"signature": "context"}), source
        )
    path = tmp_path / "rows"
    sink = MeasurementSink(
        path,
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
        attempt_id=1,
        stage_id="sample",
        metric_id=ordinary.metric_id,
    )
    handle = bind_stage_metric(tmp_path, ordinary, sink, MetricContext(MetricConfig()))
    with pytest.raises(MetricError, match="signature"):
        handle.record()
    assert not path.exists()
    _, spec, raw = _declare(
        tmp_path,
        "inputs: MetricContext",
        change=lambda src: src.replace(
            "from viper.metrics import metric",
            "from viper.metrics import MetricContext, metric",
        ),
    )
    assert spec.signature == "context"
    verify_metric_signature(spec, raw)
    with pytest.raises(VerificationError, match="signature"):
        verify_metric_signature(
            spec, raw.replace(b"inputs: MetricContext", name.encode())
        )


def test_reject_legacy_context(tmp_path: Path) -> None:
    """An old plan cannot acquire an inferred calling convention."""
    _, spec, _ = _declare(
        tmp_path,
        "context: MetricContext",
        change=lambda src: src.replace(
            "from viper.metrics import metric",
            "from viper.metrics import MetricContext, metric",
        ),
    )
    legacy = spec.model_dump()
    legacy.pop("signature")
    legacy["schema_version"] = 1
    with pytest.raises(ValidationError, match="signature"):
        MetricSpec.model_validate(legacy)


def test_check_every_assignment(tmp_path: Path, probe: Probe) -> None:
    """Reject an empty plan and a valid prefix followed by a wrong role."""
    fn, spec, _ = _declare(tmp_path)
    validate_assignments(tmp_path, spec, fn, (PAIR, PAIR), probe)
    for batch in ((), (PAIR, PAIR[::-1])):
        with pytest.raises(MetricError, match="signature"):
            validate_assignments(tmp_path, spec, fn, batch, probe)


def test_signature_scalar_escapes(probe: Probe) -> None:
    """Escaped controls and surrogate pairs must recover the exact role."""
    role = '"\\/\b\f\n\r\t\0ñ\ud7ff\ue000\U00010000\U0010ffff'
    shape = ["metric/float64/v1", [role], 1, "Point", "allow_aliases"]
    expected = json.dumps(shape).encode()
    actual = json.dumps(shape, ensure_ascii=False).encode()
    roles = json.dumps([[[role, 2**64]]]).replace("/", r"\/").encode()
    probe.check(expected, actual, roles, "signature")
    with pytest.raises(ResolutionError, match="rejected"):
        probe.check(expected, actual, roles.replace(b"ud800", b"ud801"), "signature")


@pytest.mark.parametrize(
    "invalid",
    [
        b"00",
        b"-0",
        b"0.0",
        b"0e0",
        b"false",
        b'""',
        b"0,",
        b"[" * 5000 + b"]" * 5000,
    ],
)
def test_invalid_wire_values(probe: Probe, invalid: bytes) -> None:
    """Reject coercion, trailing commas and excessive nesting in a real frame."""
    with pytest.raises(ResolutionError, match="rejected"):
        probe.check(b"bitwise", b"binary64/v1", b"[[0,0," + invalid + b"]]", "compare")


@pytest.mark.parametrize(
    "bad",
    [b"\x01", rb"\q", rb"\u00XX", rb"\ud800", rb"\udc00", rb"\ud800\u0000"],
)
def test_bad_role_in_every_channel(probe: Probe, bad: bytes) -> None:
    """Even three identical labels must not admit an invalid escape."""
    shape = b'["metric/float64/v1",["' + bad + b'"],1,"Point","allow_aliases"]'
    with pytest.raises(ResolutionError, match="rejected"):
        probe.check(shape, shape, b'[[["' + bad + b'",1]]]', "signature")


def test_wire_consumes_exactly_one_value(probe: Probe) -> None:
    """A valid prefix must never hide truncation or a second verdict."""
    frame = b"[[1,null,null], [0,0,0]]"
    probe.check(b"bitwise", b"binary64/v1", frame, "compare")
    for bad in (frame[:-1], frame + b" null", frame + frame):
        with pytest.raises(ResolutionError, match="rejected"):
            probe.check(b"bitwise", b"binary64/v1", bad, "compare")
