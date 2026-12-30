"""Evidence recovery never implies execution certification."""

import hashlib
from datetime import UTC, datetime
from io import BytesIO

import pytest
from pydantic import ValidationError

from viper.references import SnapshotFileRef
from viper.runs import ExternalRun


class _File:
    """Provide a small in-memory evidence member."""

    def __init__(self, data: bytes):
        self.data = data

    def open(self) -> BytesIO:
        """Open the evidence bytes."""
        return BytesIO(self.data)

    def read_bytes(self) -> bytes:
        return self.data

    def read_text(self, encoding: str = "utf-8") -> str:
        return self.data.decode(encoding)


def _record(data: bytes = b"historical log") -> ExternalRun:
    return ExternalRun(
        original_id="P74",
        seed=123464,
        status="succeeded",
        completed_at=datetime(2026, 12, 23, tzinfo=UTC),
        reported_metrics={"hold_pearson": 0.6326438077004141},
        evidence=(
            SnapshotFileRef(
                path="trial.log",
                bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
            ),
        ),
    )


def test_roundtrip_and_exact_evidence():
    """Round-trip reported results without inventing missing provenance."""
    saved = _record()
    assert ExternalRun.model_validate_json(saved.model_dump_json()) == saved
    saved.verify_files({"trial.log": _File(b"historical log")})
    assert saved.source is None  # A missing source is not fabricated.


@pytest.mark.parametrize(
    "files",
    [
        {},
        {"trial.log": _File(b"historical log"), "other": _File(b"x")},
        {"trial.log": _File(b"historical LOG")},
    ],
)
def test_rejects_missing_extra_or_changed_evidence(files):
    """Reject incomplete or substituted evidence."""
    with pytest.raises(ValueError, match="external run evidence"):
        _record().verify_files(files)


def test_rejects_duplicate_paths_and_nonfinite_metrics():
    """Reject ambiguous identity and invalid numeric claims."""
    saved = _record()
    with pytest.raises(ValidationError, match="unique"):
        ExternalRun.model_validate(
            {**saved.model_dump(), "evidence": saved.evidence * 2}
        )
    with pytest.raises(ValidationError):
        ExternalRun.model_validate(
            {**saved.model_dump(), "reported_metrics": {"loss": float("nan")}}
        )
