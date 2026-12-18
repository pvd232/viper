"""Check citation identity and the LaTeX publication boundary."""

import json
import shutil
from fractions import Fraction
from pathlib import Path

import pytest

from tests.test_documentation_workflows import run_documented_script
from tests.test_metric_stage_public import _CLUSTER_STAGE
from viper import _paper_build, _subprocess, metrics, publication
from viper.evidence import VerificationError
from viper.ontology import ArtifactRef


def test_binding_validation_and_rounding() -> None:
    """Reject ambiguous bindings and round directly from exact fractions."""
    paper = publication.Paper("main.tex")
    ref = ArtifactRef(digest="1" * 64)
    fn = metrics.mean_squared_error
    for name in ("", "A1", r"\Wrong", "A}"):
        with pytest.raises(ValueError):
            paper.bind(name, computation=fn, result=ref)
    with pytest.raises(ValueError):
        paper.bind("Error", computation=fn, result=ref.select("value"))
    paper.bind("Error", computation=fn, result=ref)
    with pytest.raises(ValueError):
        paper.bind("Error", computation=fn, result=ref)
    render = publication.Paper._format
    assert render(Fraction(1, 3), None) == r"\ensuremath{\frac{1}{3}}"
    assert render(Fraction(2, 3), ".2%") == r"66.67\%"
    assert render(Fraction(1, 8), ".2f") == "0.12"
    assert render(Fraction(-3, 8), ".2f") == "-0.38"


@pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("latexmk", "pdflatex", "pdfinfo")),
    reason="requires latexmk, pdflatex and pdfinfo",
)
def test_paper_receipt_and_failed_build(tmp_path: Path) -> None:
    """Require recorded TeX input and reject drift in each published file."""
    source = tmp_path / "main.tex"
    source.write_text(
        r"\documentclass{article}\input{metrics.tex}"
        r"\begin{document}\Coverage\end{document}"
    )
    commands = rb"\newcommand{\Coverage}{66.67\%}"
    bindings = [{"name": "Coverage", "value": "2/3"}]
    pdf = _paper_build.build(source, commands, bindings)
    receipt = source.with_suffix(".viper.json")
    assert _paper_build.verify(source, commands, bindings) == pdf
    assert json.loads(receipt.read_bytes())["bindings"] == bindings
    for item in (source, tmp_path / "metrics.tex", pdf, receipt):
        original = item.read_bytes()
        item.write_bytes(original + b" ")
        with pytest.raises(VerificationError):
            _paper_build.verify(source, commands, bindings)
        item.write_bytes(original)
    original = pdf.read_bytes()
    source.write_text(r"\documentclass{article}\begin{document}Ignored\end{document}")
    with pytest.raises(VerificationError, match="metrics.tex"):
        _paper_build.build(source, commands, bindings)
    assert pdf.read_bytes() == original


def test_paper_replays_original_stage_result(tmp_path: Path) -> None:
    """Keep equal scores tied to their distinct stage occurrences."""
    run_documented_script(
        tmp_path,
        "paper_binding",
        _CLUSTER_STAGE,
        r"""
outcome = execution.run(plan(stage=selected, framework="numpy"))
digests = json.loads(artifact(outcome.reference).read_text())
paper = publication.Paper("main.tex")
fn = metrics.silhouette_score
paper.bind("Score", computation=fn, result=digests[1], format=".2%")
paper.bind("Other", computation=fn, result=digests[3], format=".2%")
commands, bindings = paper._render()
assert commands.count(rb"74.60\%") == 2
assert {r["value"] for r in bindings} == {"47/63"}
assert {r["digest"] for r in bindings} == {digests[1], digests[3]}
wrong = publication.Paper("main.tex")
wrong.bind("Score", computation=metrics.mean_squared_error, result=digests[1])
with pytest.raises(VerificationError):
    wrong.build()
assert not Path("metrics.tex").exists()
""",
        files={"samples.json": '{"points":[[0],[1],[4],[5]],"centers":[[0],[5]]}'},
    )


@pytest.mark.skipif(
    not all(
        shutil.which(tool) for tool in ("latexmk", "pdflatex", "pdfinfo", "pdftoppm")
    ),
    reason="requires TeX and Poppler",
)
def test_last_page_logo_and_evidence(tmp_path: Path) -> None:
    """Check the rendered coil and the same binding digest in both modes."""
    source = tmp_path / "article.tex"
    source.write_text(
        r"\documentclass{article}\input{metrics.tex}"
        r"\begin{document}\Score\newpage\Score\end{document}"
    )
    commands = rb"\newcommand{\Score}{7}"
    bindings = [{"name": "Score", "value": "7"}]
    receipt = source.with_suffix(".viper.json")

    def red_bounds(page: int) -> tuple[int, int, int] | None:
        # At 127 dpi, five pixels measure one millimetre.
        raster = _subprocess.run(
            [
                "pdftoppm",
                "-r",
                "127",
                "-f",
                str(page),
                "-singlefile",
                pdf,
            ],
            check=True,
            capture_output=True,
        )
        magic, size, limit, pixels = raster.stdout.split(b"\n", 3)
        assert (magic, limit) == (b"P6", b"255")
        width, height = map(int, size.split())
        red = [
            divmod(i, width)
            for i, green in enumerate(pixels[1::3])
            if green < 100 and pixels[i * 3] > 200
        ]
        if not red:
            return None
        assert bytes.fromhex("dc2912") in pixels
        rows, cols = zip(*red, strict=True)
        return max(rows) - min(rows) + 1, width - max(cols) - 1, height - max(rows) - 1

    pdf = _paper_build.build(source, commands, bindings)
    original = json.loads(receipt.read_bytes())
    assert red_bounds(1) is None and red_bounds(2) is None
    _paper_build.build(source, commands, bindings, logo=True)
    branded = json.loads(receipt.read_bytes())
    assert original["evidence_sha256"] == branded["evidence_sha256"]
    assert original["pdf_sha256"] != branded["pdf_sha256"]
    assert red_bounds(1) is None
    assert red_bounds(2) == pytest.approx((80, 60, 60), abs=2)
    assert _paper_build.verify(source, commands, bindings) == pdf
    with pytest.raises(VerificationError, match="metadata"):
        _paper_build.verify(source, commands, [{"name": "Score", "value": "8"}])
