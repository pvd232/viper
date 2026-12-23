"""Compile trusted TeX in a clean directory and bind its outputs to replayed claims."""

from __future__ import annotations

import hashlib
import json
import tempfile
from importlib.metadata import version
from pathlib import Path

from . import _subprocess as subprocess
from .evidence import VerificationError

_AUXILIARY = (
    ".aux",
    ".log",
    ".fls",
    ".fdb_latexmk",
    ".out",
    ".toc",
    ".synctex.gz",
    ".bbl",
    ".blg",
    ".bcf",
    ".run.xml",
    ".lof",
    ".lot",
    ".nav",
    ".snm",
)


def _digest(data: bytes) -> str:
    """Hash the actual file bytes, including line endings."""
    return hashlib.sha256(data).hexdigest()


def _paths(source: Path) -> tuple[Path, Path, Path]:
    """Reserve adjacent generated paths and reject aliases."""
    outputs = (
        source.with_name("metrics.tex"),
        source.with_suffix(".pdf"),
        source.with_suffix(".viper.json"),
    )
    if (
        source.suffix != ".tex"
        or source.name.lower() in {"metrics.tex", "citations.tex"}
        or not source.is_file()
    ):
        raise VerificationError(
            "expected a paper .tex source distinct from generated files"
        )
    if any(
        p.is_symlink() or (p.exists() and not p.is_file()) for p in (source, *outputs)
    ):
        raise VerificationError("paper source and outputs must be regular files")
    return outputs


def _inputs(source: Path, *, citations: bool = False) -> dict[str, str]:
    """Fingerprint local paper sources, figures and bibliography, excluding outputs."""
    outputs = set(_paths(source))
    if citations:
        output = source.with_name("citations.tex")
        if output.is_symlink() or (output.exists() and not output.is_file()):
            raise VerificationError("citation output must be a regular file")
        outputs.add(output)
    inputs: dict[str, str] = {}
    pending = [source.parent]
    while pending:
        for path in pending.pop().iterdir():
            if path.name in {".git", ".venv", "__pycache__", ".viper"}:
                continue
            if path.is_symlink():
                raise VerificationError(f"linked paper input: {path}")
            if path.is_dir():
                pending.append(path)
                continue
            if path in outputs or path.name.endswith(_AUXILIARY):
                continue
            if not path.is_file():
                raise VerificationError(f"invalid paper input: {path}")
            inputs[path.relative_to(source.parent).as_posix()] = _digest(
                path.read_bytes()
            )
    return inputs


def _evidence(bindings: list[dict[str, str]]) -> str:
    """Commit to the ordered replayed claims, including field and format."""
    return _digest(json.dumps(bindings, sort_keys=True, separators=(",", ":")).encode())


def _prepare(root: Path, digest: str, logo: bool) -> None:
    """Inject PDF information and optional artwork only in the build directory."""
    hook = root / "viper-paper.tex"
    coil = root / "viper-coil.pdf"
    if hook.exists() or (logo and coil.exists()):
        raise VerificationError("paper input conflicts with VIPER build assets")
    release = version("viper-provenance")
    code = rf"\pdfinfo{{/ViperVersion({release})/ViperEvidenceSHA256({digest})}}"
    if logo:
        coil.write_bytes(Path(__file__).with_name("_viper_coil.pdf").read_bytes())
        code += r"""
\AddToHook{shipout/lastpage}{%
  \pdfximage height 16mm {viper-coil.pdf}%
  \hbox to \dimexpr\paperwidth-\pdfhorigin\relax{\hfill
    \lower\dimexpr\paperheight-\pdfvorigin-12mm\relax\hbox{\pdfrefximage\pdflastximage}%
    \kern12mm}%
}
"""
    hook.write_text(code, encoding="ascii")


def _check_metadata(pdf: bytes, digest: str) -> str:
    """Read the document information dictionary from the exact bytes being hashed."""
    try:
        result = subprocess.run(
            ["pdfinfo", "-custom", "-"], input=pdf, capture_output=True
        )
    except FileNotFoundError as exc:
        raise VerificationError("paper metadata requires Poppler's pdfinfo") from exc
    if result.returncode:
        raise VerificationError("cannot read paper metadata")
    fields = {}
    for line in result.stdout.decode(errors="replace").splitlines():
        key, _, value = line.partition(":")
        if key in ("ViperEvidenceSHA256", "ViperVersion"):
            if key in fields:
                raise VerificationError("duplicate VIPER metadata")
            fields[key] = value.strip()
    if fields.get("ViperEvidenceSHA256") != digest or not fields.get("ViperVersion"):
        raise VerificationError("PDF metadata differs from replayed bindings")
    return fields["ViperVersion"]


def _receipt(
    source: Path,
    inputs: dict[str, str],
    macros: bytes,
    bindings: list[dict[str, str]],
    pdf: bytes,
    *,
    legacy: bool = False,
    citations: bytes | None = None,
) -> bytes:
    """Bind replayed identities to the exact rendered files."""
    if not pdf.startswith(b"%PDF-") or not macros or not bindings:
        raise VerificationError("paper requires a PDF and verified bindings")
    record = {
        "version": 1,
        "source": source.name,
        "inputs": inputs,
        "bindings": bindings,
        "metrics_sha256": _digest(macros),
        "pdf_sha256": _digest(pdf),
    }
    if citations is not None:
        record["citations_sha256"] = _digest(citations)
    if not legacy:
        digest = _evidence(bindings)
        record.update(
            version=2,
            evidence_sha256=digest,
            viper_version=_check_metadata(pdf, digest),
        )
    return (json.dumps(record, sort_keys=True, indent=2) + "\n").encode()


def _publish(path: Path, data: bytes) -> None:
    """Atomically replace one output on its own filesystem."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        pending = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def build(
    source: Path,
    macros: bytes,
    bindings: list[dict[str, str]],
    *,
    logo: bool = False,
    citations: bytes | None = None,
) -> Path:
    """Publish a fresh PDF and write the receipt last as the commit marker."""
    metrics, pdf, receipt = _paths(source)
    inputs = _inputs(source, citations=citations is not None)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for name, digest in inputs.items():
            data = (source.parent / name).read_bytes()
            if _digest(data) != digest:
                raise VerificationError(f"paper input changed: {name}")
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(data)
        generated = root / metrics.name
        generated.write_bytes(macros)
        generated_citations = root / "citations.tex"
        if citations is not None:
            generated_citations.write_bytes(citations)
        _prepare(root, _evidence(bindings), logo)
        result = subprocess.run(
            [
                "latexmk",
                "-norc",
                f"-jobname={source.stem}",
                r"-usepretex=\input{viper-paper.tex}",
                "-pdf",
                "-recorder",
                "-interaction=nonstopmode",
                "-halt-on-error",
                "-latexoption=-no-shell-escape",
                f"./{source.name}",
            ],
            cwd=root,
            capture_output=True,
            text=True,
            errors="replace",
        )
        recorder = root / source.with_suffix(".fls").name
        output = root / pdf.name
        if result.returncode or not recorder.is_file() or not output.is_file():
            raise VerificationError(
                f"latexmk failed: {result.stdout[-1200:]} {result.stderr[-600:]}"
            )
        reads = recorder.read_text(errors="replace").splitlines()
        if not any(
            (root / line[6:]).resolve() == generated
            for line in reads
            if line.startswith("INPUT ")
        ):
            raise VerificationError("paper must read the generated metrics.tex")
        if (
            generated.is_symlink()
            or not generated.is_file()
            or generated.read_bytes() != macros
            or any(
                (root / line[7:]).resolve() == generated
                for line in reads
                if line.startswith("OUTPUT ")
            )
        ):
            raise VerificationError("paper modified metrics.tex")
        if citations is not None:
            if not any(
                (root / line[6:]).resolve() == generated_citations
                for line in reads
                if line.startswith("INPUT ")
            ):
                raise VerificationError("paper must read the generated citations.tex")
            if (
                generated_citations.is_symlink()
                or not generated_citations.is_file()
                or generated_citations.read_bytes() != citations
                or any(
                    (root / line[7:]).resolve() == generated_citations
                    for line in reads
                    if line.startswith("OUTPUT ")
                )
            ):
                raise VerificationError("paper modified citations.tex")
        if inputs != _inputs(source, citations=citations is not None) or any(
            _digest((root / name).read_bytes()) != digest
            for name, digest in inputs.items()
        ):
            raise VerificationError("paper inputs changed during compilation")
        document = output.read_bytes()
        record = _receipt(
            source, inputs, macros, bindings, document, citations=citations
        )
    _publish(metrics, macros)
    if citations is not None:
        _publish(source.with_name("citations.tex"), citations)
    _publish(pdf, document)
    _publish(receipt, record)
    return pdf


def verify(
    source: Path,
    macros: bytes,
    bindings: list[dict[str, str]],
    *,
    citations: bytes | None = None,
) -> Path:
    """Compare the current paper, verified macros and published PDF to the receipt."""
    metrics, pdf, receipt = _paths(source)
    if not all(path.is_file() for path in (metrics, pdf, receipt)):
        raise VerificationError("paper outputs or receipt missing")
    if metrics.read_bytes() != macros:
        raise VerificationError("metrics.tex differs from replayed bindings")
    if citations is not None:
        citation_path = source.with_name("citations.tex")
        if not citation_path.is_file() or citation_path.read_bytes() != citations:
            raise VerificationError("citations.tex differs from compiled evidence")
    saved = receipt.read_bytes()
    try:
        record = json.loads(saved)
    except ValueError as exc:
        raise VerificationError("invalid paper receipt") from exc
    legacy = isinstance(record, dict) and record.get("version") == 1
    expected = _receipt(
        source,
        _inputs(source, citations=citations is not None),
        macros,
        bindings,
        pdf.read_bytes(),
        legacy=legacy,
        citations=citations,
    )
    if saved != expected:
        raise VerificationError("paper, bindings or PDF differ from the receipt")
    return pdf
