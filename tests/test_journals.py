"""Observe exact-text parsing, publication safety, and learned-vector identities."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

import viper.journals as journals
from viper.evidence import VerifiedRunResult
from viper.journals import (
    JournalEncodingResult,
    JournalPublicationResult,
    JournalSettings,
    parse_journal,
)
from viper.knowledge import (
    JournalAssertion,
    JournalEncoderSpec,
    JournalEncoding,
    JournalEvidence,
    JournalSource,
    knowledge,
)
from viper.references import RunFile, SnapshotFileRef
from viper.serialization import document_digest
from viper.storage import ArtifactStore


def test_parser_preserves_unicode_crlf_fields_and_claim_kinds() -> None:
    """Keep exact spans while exposing methods, falsification, and corrections."""
    raw = (
        "# Scientific journal\r\n\r\n## Question and hypothesis\r\n"
        "Question: Does α improve retrieval?\r\nHypothesis: α improves it.\r\n"
        "Falsification: No matched-seed improvement.\r\n\r\n"
        "## Comparison and methods\r\nBaseline: old\r\nCandidate: new\r\n"
        "Held constant: seed and split\r\n\r\n"
        "## Observations\r\nID: obs-1\r\nMetric: mse\r\nStage: train\r\n"
        "Epoch: 20\r\nRecorded result is finite.\r\n\r\n"
        "## Interpretation and decision\r\nSupports: obs-1\r\n"
        "Supersedes: decision-0\r\nLimitations: toy data\r\n"
        "Next action: held-out evaluation\r\nReview: accepted\r\n\r\n"
        "## Notes\r\nUnclassified original prose.\r\n"
    ).encode()
    passages = parse_journal(raw)
    assert [passage.kind for passage in passages] == [
        "hypothesis",
        "note",
        "observation",
        "decision",
        "note",
    ]
    assert passages[0].fields["falsification"] == "No matched-seed improvement."
    assert passages[1].fields["held_constant"] == "seed and split"
    assert passages[3].fields["supersedes"] == "decision-0"
    for passage in passages:
        assert raw[passage.byte_start : passage.byte_end] == passage.text.encode(
            "utf-8"
        )


def test_parser_does_not_classify_headings_inside_code_fences() -> None:
    """Preserve code examples as notes instead of extracting fictional claims."""
    raw = b"## Notes\n```markdown\n## Hypothesis\nnot a real claim\n```\n"
    passages = parse_journal(raw)
    assert len(passages) == 1
    assert passages[0].kind == "note"
    assert passages[0].text == raw[len(b"## Notes\n") :].decode()


def test_shorter_fences_and_code_fields_do_not_change_scientific_structure() -> None:
    """Keep inner three-backtick examples inside an outer four-backtick fence."""
    raw = (
        b"## Notes\n````markdown\n```\n## Hypothesis\n"
        b"Hypothesis: example only\nMetric: not-real\n```\n````\n"
    )
    passages = parse_journal(raw)
    assert len(passages) == 1
    assert passages[0].kind == "note"
    assert passages[0].fields == {}


def test_parser_rejects_duplicate_fields_and_non_utf8() -> None:
    """Reject ambiguous scientific fields and invalid source encoding."""
    with pytest.raises(ValueError, match="duplicate journal field"):
        parse_journal(b"## Observations\nMetric: a\nMetric: b\n")
    with pytest.raises(UnicodeDecodeError):
        parse_journal(b"\xff")


def test_journal_publication_is_default_on_with_strict_optout() -> None:
    """Keep publication on by default and reject unknown opt-out settings."""
    assert JournalSettings().enabled
    assert not JournalSettings(enabled=False).enabled
    with pytest.raises(ValueError):
        JournalSettings.model_validate({"enable": False})


@pytest.mark.parametrize("timeout_seconds", (None, 12.0))
def test_encoder_budget_covers_slow_startup_and_preserves_explicit_limits(
    monkeypatch: pytest.MonkeyPatch, timeout_seconds: float | None
) -> None:
    """Allow a simulated 180-second worker only with the new default budget."""
    text = "Exact journal text.\r\n"
    encoder = JournalEncoderSpec(
        files=(SnapshotFileRef(path="model.safetensors", sha256="0" * 64, bytes=1),),
        transformers_version="test",
        torch_version="test",
        python_version="test",
        platform="test",
        tokenizers_version="test",
        safetensors_version="test",
    )
    expected = JournalEncodingResult(
        encoder=encoder,
        values=((1.0,) + (0.0,) * 1023,),
        encodings=(
            JournalEncoding(
                text_sha256=hashlib.sha256(text.encode()).hexdigest(),
                encoder_sha256=document_digest(encoder),
                token_count=5,
            ),
        ),
    )

    def worker(command: tuple[str, ...], **options: object) -> SimpleNamespace:
        """Represent a 180-second worker by checking its deadline."""
        budget = cast(float, options["timeout"])
        assert budget == (600 if timeout_seconds is None else timeout_seconds)
        if budget < 180:
            raise journals.subprocess.TimeoutExpired(command, budget)
        return SimpleNamespace(returncode=0, stdout=expected.model_dump_json())

    monkeypatch.setattr(journals.subprocess, "run", worker)
    assert JournalSettings().timeout_seconds == 600
    if timeout_seconds is None:
        assert journals.encode_journal((text,)) == expected
    else:
        with pytest.raises(journals.subprocess.TimeoutExpired):
            journals.encode_journal((text,), timeout_seconds=timeout_seconds)


def test_optout_does_not_read_journal_or_invoke_encoder(tmp_path: Path) -> None:
    """Disable the entire capture path before resolving experiment files."""
    (tmp_path / "viper.toml").write_text("[journals]\nenabled = false\n")
    result = journals.publish_completed_journal(
        tmp_path, cast(RunFile, None), cast(VerifiedRunResult, None)
    )
    assert result == JournalPublicationResult(skipped=True)
    assert not (tmp_path / ".viper").exists()


def test_absent_journal_does_not_invoke_encoder(tmp_path: Path) -> None:
    """Avoid model downloads and knowledge state for experiments without notes."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    verified = cast(
        VerifiedRunResult,
        SimpleNamespace(
            plan=SimpleNamespace(run=SimpleNamespace(experiment_id="no-notes"))
        ),
    )
    result = journals.publish_completed_journal(tmp_path, cast(RunFile, None), verified)
    assert result.skipped
    assert not (tmp_path / ".viper").exists()


def test_capture_failure_warns_without_changing_saved_run(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Leave closure intact when downloading or encoding the journal fails."""

    def failed(*_args: object) -> None:
        """Represent an unavailable learned encoder."""
        raise RuntimeError("encoder unavailable")

    monkeypatch.setattr(journals, "publish_completed_journal", failed)
    verified = cast(
        VerifiedRunResult,
        SimpleNamespace(plan=SimpleNamespace(run=SimpleNamespace(run_id="saved-run"))),
    )
    journals.capture_completed_journal(Path.cwd(), cast(RunFile, None), verified)
    assert "saved-run is saved; journal publication failed" in caplog.text
    assert "without repeating model inference" in caplog.text


def test_publication_rejects_assertion_not_matching_retained_span(
    tmp_path: Path,
) -> None:
    """Reject a forged offset even when the assertion's own digest is correct."""
    raw = b"First passage.\nSecond passage.\n"
    source = ArtifactStore(tmp_path).write(
        {"knowledge/journal.md": raw}, destination="local"
    )["knowledge/journal.md"]
    run_ref = ArtifactStore(tmp_path).resolved_files({"run.yaml": b"run"})[0]
    assertion = JournalAssertion(
        assertion_id="bad-span",
        kind="note",
        text="Second passage.\n",
        evidence=(JournalEvidence(kind="run", reference=run_ref),),
        status="proposed",
        authored_by="test",
        created_at=datetime.now(UTC),
        source=JournalSource(
            document=source,
            byte_start=0,
            byte_end=len(b"Second passage.\n"),
            text_sha256=hashlib.sha256(b"Second passage.\n").hexdigest(),
            section="Notes",
        ),
    )
    with pytest.raises(ValueError, match="source passage differs"):
        knowledge(root=tmp_path, destination="local").publish(assertion)


def test_repeated_unicode_passages_keep_byte_offsets() -> None:
    """Compute UTF-8 boundaries separately for repeated paragraphs."""
    paragraph = "Hypothesis: αβ 🧬\r\n".encode()
    raw = paragraph + b"\r\n" + paragraph
    first, second = parse_journal(raw)
    assert first.kind == second.kind == "hypothesis"
    assert first.byte_end == len(paragraph)
    assert second.byte_start == len(paragraph) + 2
    assert second.byte_end == len(raw)
    assert "byte_end" not in first.model_dump()
    assert "kind" not in first.model_dump()


_RUN = "01MA776QAHRVQFDN6PG45V46CC"
_PROVENANCE = f"## Inputs and provenance\nRun ID: `{_RUN}`\n\n"
_METHODS = "## Formal methodology\nFit the fixed gene program matrix.\n"


@pytest.mark.parametrize(
    "heading", ["Methods", "Formal methodology", "Comparison and methods"]
)
def test_journal_requires_real_run_and_populated_methods(heading: str) -> None:
    """Accept flexible methods headings and nested subheadings."""
    raw = (_PROVENANCE + f"## {heading}\n### Steps\nFit $W$.\n").encode()
    result, passages = journals.validate_journal_document(raw, _RUN)
    assert result == raw
    assert passages[0].fields["run_id"] == f"`{_RUN}`"


def test_template_binding_is_exact_and_preserves_other_bytes() -> None:
    """Bind the declared slot while preserving line endings and code examples."""
    raw = (
        b"## Inputs and provenance\r\n"
        b"Run ID: <producing run ID from resolved.yaml>\r\n\r\n"
        b"## Methods\r\nFit $W$.\r\n\r\n"
        b"## Notes\r\n```markdown\r\n"
        b"Run ID: <producing run ID from resolved.yaml>\r\n```\r\n"
    )
    bound, passages = journals.validate_journal_document(raw, _RUN)
    assert bound == raw.replace(
        b"<producing run ID from resolved.yaml>", _RUN.encode(), 1
    )
    assert passages[0].fields["run_id"] == _RUN
    assert journals.validate_journal_document(bound, _RUN)[0] == bound


@pytest.mark.parametrize(
    "text,error",
    [
        (_METHODS, "exactly one Run ID"),
        (
            _PROVENANCE.replace(_RUN, "01MA776QAHRVQFDN6PG45V46CD") + _METHODS,
            "must match",
        ),
        (_PROVENANCE + _PROVENANCE + _METHODS, "exactly one Run ID"),
        ("## Notes\nRun ID: " + _RUN + "\n" + _METHODS, "exactly one Run ID"),
        (_PROVENANCE + "## Methods\n", "populated Methods"),
        (
            _PROVENANCE + "## Results\n```markdown\n" + _METHODS + "```\n",
            "populated Methods",
        ),
        (_PROVENANCE + "## Methods\n" + r"\(x\)", "chat delimiters"),
        (_PROVENANCE + "## Methods\n$x", "unbalanced dollar"),
        (
            _PROVENANCE
            + "## Methods\n"
            + r"$B^{(b)}_Q$ and $3\epsilon_{\mathrm{dtype}}$",
            "Markdown-sensitive inline math",
        ),
    ],
)
def test_invalid_journal_rejected_before_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str, error: str
) -> None:
    """Reject invalid input before recording any journal evidence."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    path = tmp_path / "experiments/demo/JOURNAL.md"
    path.parent.mkdir(parents=True)
    path.write_text(text)
    verified = cast(
        VerifiedRunResult,
        SimpleNamespace(
            plan=SimpleNamespace(run=SimpleNamespace(experiment_id="demo", run_id=_RUN))
        ),
    )

    def fail(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Invalid journal reached the evidence store or encoder")

    monkeypatch.setattr(journals, "ArtifactStore", fail)
    monkeypatch.setattr(journals, "encode_journal", fail)
    with pytest.raises(ValueError, match=error):
        journals.publish_completed_journal(tmp_path, cast(RunFile, None), verified)
