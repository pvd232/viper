"""Preserve authenticated native observations from the pre-unification API."""

import hashlib

import pytest

from viper._metric_signature import (
    ArraySignature,
    MetricSignature,
    SpecificationBinding,
    check_source,
)
from viper._verification.plan import verify_metric_signature
from viper.config import MetricConfig, type_ref
from viper.evidence import VerificationError
from viper.metrics import MetricSpec
from viper.references import CallableRef

PARAMS = "consistencies: tuple[float, ...], gaps: tuple[float, ...]"


def _historical_source(
    decorator: str = "@observation", params: str = PARAMS
) -> tuple[bytes, CallableRef]:
    raw = (
        "from viper.metrics import observation\n"
        f"{decorator}\n"
        f"def score({params}):\n"
        "    return 0.0\n"
    ).encode()
    return raw, CallableRef(
        path="historical.py",
        symbol="score",
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
    )


SIGNATURE = ArraySignature(
    version="metric/array/v1",
    names=("consistencies", "gaps"),
    positional_only=0,
    keyword_only=(),
    optional=(),
    annotated=True,
)


@pytest.mark.parametrize(
    "decorator", ["@observation", '@observation(metric_id="score")']
)
def test_read_only_historical_declaration(decorator: str) -> None:
    """Accept the authenticated native declaration only on verification."""
    raw, implementation = _historical_source(decorator)
    spec = MetricSpec(
        signature=SIGNATURE,
        metric_id="score",
        implementation=implementation,
        config_type=type_ref(MetricConfig),
        config=MetricConfig(),
        mode="stateless",
    )
    verify_metric_signature(spec, raw)
    # Current authoring still requires the new API.
    with pytest.raises(ValueError, match="signature"):
        check_source(raw, implementation, SIGNATURE)


@pytest.mark.parametrize(
    "decorator,params",
    [
        ("@observation(specification=None)", PARAMS),
        ('@observation(joint="distinct_keys")', PARAMS),
        ("@observation", "gaps: tuple[float, ...], consistencies: tuple[float, ...]"),
        (
            "@observation",
            "consistencies: tuple[float, ...], gaps: tuple[float, ...]=()",
        ),
        ("@unrelated", PARAMS),
    ],
)
def test_historical_signature_rejects_changed_contract(
    decorator: str, params: str
) -> None:
    """Reject incompatible options, roles and defaults."""
    raw, implementation = _historical_source(decorator, params)
    with pytest.raises(ValueError, match="signature"):
        check_source(raw, implementation, SIGNATURE, historical=True)


def test_historical_observation_cannot_claim_lean_specification() -> None:
    """An old native declaration cannot supply certified evidence."""
    raw, implementation = _historical_source("@observation(specification=spec)")
    signature = SIGNATURE.model_copy(
        update={
            "specification": SpecificationBinding(
                kind="rational",
                definition="Example.score",
                specification_sha256="a" * 64,
                plan="b" * 64,
            )
        }
    )
    with pytest.raises(ValueError, match="signature"):
        check_source(raw, implementation, signature, historical=True)


def test_historical_entity_observation_preserves_joint_and_type() -> None:
    """Keep the exact role ordering, type identity and joint rule."""
    raw = b"""from viper.metrics import observation

class Program:
    pass

@observation(joint="distinct_keys")
def score(left: Program, right: Program) -> float:
    return 0.0
"""
    implementation = CallableRef(
        path="historical.py",
        symbol="score",
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
    )
    signature = MetricSignature(
        names=("left", "right"),
        positional_only=0,
        value_type=implementation.model_copy(update={"symbol": "Program"}),
        result="float64",
        joint="distinct_keys",
    )
    spec = MetricSpec(
        signature=signature,
        metric_id="score",
        implementation=implementation,
        config_type=type_ref(MetricConfig),
        config=MetricConfig(),
        mode="stateless",
    )
    verify_metric_signature(spec, raw, raw)
    with pytest.raises(ValueError, match="metric decorator"):
        check_source(raw, implementation, signature)
    with pytest.raises(VerificationError, match="signature"):
        verify_metric_signature(spec, raw, raw + b"# substituted")
    bad = spec.model_copy(
        update={"signature": signature.model_copy(update={"joint": "allow_aliases"})}
    )
    with pytest.raises(VerificationError, match="signature"):
        verify_metric_signature(bad, raw, raw)


def test_historical_stateful_observation_remains_read_only() -> None:
    """Recognize pinned stateful source without restoring its authoring API."""
    raw = b"""from viper.metrics import observation, StatefulMetric

@observation
class Mean(StatefulMetric):
    def update(self, value):
        self.total = value

    def compute(self):
        return self.total
"""
    implementation = CallableRef(
        path="historical.py",
        symbol="Mean",
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
    )
    spec = MetricSpec(
        signature="stateful",
        metric_id="mean",
        implementation=implementation,
        config_type=type_ref(MetricConfig),
        config=MetricConfig(),
        mode="stateful",
    )
    verify_metric_signature(spec, raw)
    with pytest.raises(ValueError, match="decorated class"):
        check_source(raw, implementation, "stateful")
