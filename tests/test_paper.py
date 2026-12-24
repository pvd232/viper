"""Check citation identity and the LaTeX publication boundary."""

import json
import shutil
import struct
from fractions import Fraction
from pathlib import Path

import pytest

from tests.fixtures import catalog_artifact
from tests.test_documentation_workflows import run_documented_script
from tests.test_metric_stage_public import _CLUSTER_STAGE
from viper import _paper_build, _subprocess, metrics, publication
from viper import ontology as o
from viper.catalog import Catalog, CatalogMeasurement, CatalogResult
from viper.evidence import VerificationError
from viper.ontology import ArtifactRef
from viper.storage import ArtifactStore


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


@pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("latexmk", "pdflatex", "pdfinfo")),
    reason="requires TeX and Poppler",
)
def test_paper_compiles_and_verifies_viperitems(tmp_path, monkeypatch) -> None:
    """Compile genuine selected citations and reject value or sidecar drift."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    with ArtifactStore(tmp_path).transaction(write=True) as records:
        data = records.publish(o.Data(format="text", content=b"input"))
        producer = records.begin_call("metric", "a" * 64, (("x", data),), ("value",))
        result = o.Result(
            producer=producer,
            fields=(("value", int.from_bytes(struct.pack(">d", 0.67), "big")),),
        )
        reference = records.complete(result)
    artifact = catalog_artifact(tmp_path)
    run = Catalog(tmp_path).runs().items[0]
    (file,) = ArtifactStore(tmp_path).resolved_files(
        {"measurement.jsonl": b"fixture\n"}
    )
    row = CatalogMeasurement(
        run=run.run,
        run_id=run.run_id,
        measurement=file,
        citation=reference,
        attempt_id=1,
        stage_id="prepare",
        metric_id="pearson_delta",
        value=0.67,
        position=0,
        origin="executed",
        measured_at=run.completed_at,
    )
    view = CatalogResult(
        run=run,
        outputs=(artifact,),
        latest_measurements=(row,),
        measurement_count=1,
        benchmarks=(),
    )
    entries = publication.citations((view,), root=tmp_path)
    method = entries[
        next(k for k, v in entries.items() if isinstance(v, publication.MetricCitation))
    ]
    citation = entries[
        next(k for k, v in entries.items() if isinstance(v, publication.ResultCitation))
    ]
    ledger = tmp_path / "results.json"
    document = {"results": [view.model_dump(mode="json")]}
    ledger.write_text(json.dumps(document))
    source = tmp_path / "main.tex"
    source.write_text(
        r"\documentclass{article}\input{metrics.tex}\input{citations.tex}"
        r"\begin{document}Example \vpcite{"
        + citation.key
        + r"}{.4f}.\begin{thebibliography}{9}"
        r"\viperitem{" + citation.key + r"}\viperitem{" + method.key + r"}"
        r"\end{thebibliography}\end{document}"
    )
    paper = publication.Paper(source, results=ledger)
    name = "p7.hold.pearson_delta"
    method_name = "metrics.pearson_delta"
    assert (
        paper.cite(name, run_id=run.run_id, metric_id="pearson_delta")
        == citation.reference
    )
    assert (
        paper.cite(
            method_name, run_id=run.run_id, metric_id="pearson_delta", field=None
        )
        == method.reference
    )
    assert (
        paper.cite(name, run_id=run.run_id, metric_id="pearson_delta")
        == citation.reference
    )
    with pytest.raises(VerificationError, match="already bound"):
        paper.cite(name, run_id=run.run_id, metric_id="pearson_delta", field=None)
    source.write_text(
        source.read_text().replace(citation.key, name).replace(method.key, method_name)
    )
    generated = paper.compile_citations()
    assert generated.name == "citations.tex"
    assert r"\bibitem{p7.hold.pearson_delta}" in generated.read_text()
    assert "Recorded value: 0.67" in generated.read_text()
    assert "{0.6700}" in generated.read_text()
    pdf = paper.build()
    assert paper.verify() == pdf
    receipt = json.loads(source.with_suffix(".viper.json").read_text())
    assert receipt["citations_sha256"] and {b["key"] for b in receipt["bindings"]} == {
        name,
        method_name,
    }
    assert any(
        b
        == {
            "kind": "citation_value",
            "key": name,
            "format": ".4f",
            "value": "0.6700",
        }
        for b in receipt["bindings"]
    )
    original_source = source.read_text()
    source.write_text(
        original_source.replace(r"\vpcite{" + name, r"\vpcite{" + method_name)
    )
    with pytest.raises(VerificationError, match="numerical result citation"):
        paper.compile_citations()
    source.write_text(original_source.replace("{.4f}", "{bad}"))
    with pytest.raises(VerificationError, match="format"):
        paper.compile_citations()
    source.write_text(original_source)
    original = generated.read_bytes()
    generated.write_bytes(original + b" ")
    with pytest.raises(VerificationError, match="citations.tex differs"):
        paper.verify()
    generated.write_bytes(original)
    document["results"][0]["latest_measurements"][0]["value"] = 0.68
    ledger.write_text(json.dumps(document))
    with pytest.raises(VerificationError, match="changed cited value"):
        paper.compile_citations()
    assert generated.read_bytes() == original
