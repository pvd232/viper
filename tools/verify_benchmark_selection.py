"""Audit axiom dependencies and replay the decoded Python decisions in Lean."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

from viper import benchmarks as api


def _lean(path: Path) -> str:
    """Abort on compilation errors and keep Lean's diagnostics available."""
    result = subprocess.run(
        ["lean", str(path)],
        cwd=Path(__file__).resolve().parents[1] / "lean",
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode or "sorry" in result.stdout:
        raise RuntimeError(result.stdout + result.stderr)
    return result.stdout


def _audit(source: str, report: str) -> int:
    """Require a transitive audit for each theorem and reject foreign axioms."""
    if re.search(r"\b(?:axiom|sorry|admitProof|native_decide)\b", source):
        raise ValueError("unapproved proof escape")
    names = re.findall(r"^theorem (\w+)", source, re.MULTILINE)
    for name in names:
        match = re.search(
            rf"'BenchmarkSelection\.{name}' "
            r"(?:does not depend on any axioms|depends on axioms:\s*\[([^\]]*)\])",
            report,
        )
        if not match:
            raise ValueError(f"missing axiom report for {name}")
        if match[1]:
            unknown = set(re.split(r",\s*", match[1])) - {
                "propext",
                "Classical.choice",
                "Quot.sound",
            }
            if unknown:
                raise ValueError(f"unexpected axioms for {name}: {unknown}")
    return len(names)


Case = tuple[tuple[api.Member, ...], str, str | None]


def _vectors(path: Path | None) -> list[Case]:
    """Cover exact, cancelling, subnormal, invalid and optional live observations."""

    def member(i: int, score: float) -> api.Member:
        """Give each comparison a distinct run and receipt."""
        return api.Member(
            str(i),
            i,
            str(i),
            str(i),
            "rules",
            "id",
            "verified",
            (("q", score, "code"),),
        )

    a, b = member(0, 0.3), member(1, -0.1)
    cases: list[tuple[api.Member, ...]] = [
        (),
        (a,),
        (a, b),
        (a, a),
        (a, replace(b, run_id=a.run_id)),
        (a, replace(b, sha256=a.sha256)),
        (a, replace(b, status="failed")),
        (a, replace(b, specification="other")),
        (a, replace(b, benchmark_id="other")),
        (a, replace(b, scores=(("q", 0.1, "other"),))),
        (member(0, 1e300), member(1, 0.125), member(2, -1e300)),
        (member(0, 5e-324), member(1, 0.0)),
    ]
    vectors: list[Case] = [(members, "q", "mean") for members in cases]
    for x, y in ((20.0, 40.0), (1000.0, 2000.0)):
        vectors.append(
            (
                (
                    replace(a, scores=(("first", 1.0, "a"), ("selected", x, "b"))),
                    replace(b, scores=(("first", 3.0, "a"), ("selected", y, "b"))),
                ),
                "selected",
                "mean",
            )
        )
    if path is not None:
        raw = json.loads(path.read_text())
        members = tuple(
            api.Member(
                m["run_id"],
                m["seed"],
                m["receipt"],
                m["sha256"],
                m["specification"],
                m["benchmark_id"],
                m["status"],
                tuple(
                    (key, value, definition) for key, value, definition in m["scores"]
                ),
            )
            for m in raw["members"]
        )
        result = api._combine(members, raw["metric"], raw["reduction"])
        if (
            result.id != raw["id"]
            or result.exact != raw["exact"]
            or result.value != raw["value"]
        ):
            raise ValueError("recorded aggregate differs from exact arithmetic")
        if result.reduction is None:
            # A single confirmation has no reduction. Replay each metric separately.
            if not members[0].scores:
                raise ValueError("missing single-result metrics")
            vectors.extend((members, key, None) for key, _, _ in members[0].scores)
        else:
            if result.metric is None:
                raise ValueError("missing aggregate metric")
            vectors.append((members, result.metric, result.reduction))
    return vectors


def _check(index: int, case: Case) -> str:
    """Intern opaque identities injectively and compare both decisions exactly."""
    members, selected, reduction = case
    keys: dict[object, int] = {}

    def ident(x: object) -> int:
        """Preserve equality of decoded identifiers in this test vector."""
        return keys.setdefault(x, len(keys))

    rows = []
    selected_definition = ""
    for m in members:
        matches = [score for score in m.scores if score[0] == selected]
        if len(matches) != 1:
            raise ValueError("expected one selected score per member")
        _, value, definition = matches[0]
        if not rows:
            selected_definition = definition
        n, d = value.as_integer_ratio()
        valid = "true" if m.status in {"passed", "verified"} else "false"
        rows.append(
            f"⟨{ident(m.run_id)}, {ident(m.sha256)}, "
            f"{ident((m.benchmark_id, m.specification))}, "
            f"{ident(definition)}, ({n} : Rat) / {d}, {valid}⟩"
        )
    spec, metric = (
        (
            ident((members[0].benchmark_id, members[0].specification)),
            ident(selected_definition),
        )
        if members
        else (0, 0)
    )
    if reduction is None:
        api._combine(members, None, None)
        return (
            f"def single{index} : Member := {rows[0]}\n"
            f"example : admit (fun _ => some single{index}) {spec} {metric} "
            f"[single{index}] = true := by decide +kernel\n"
        )
    try:
        result = api._combine(members, selected, reduction)
    except ValueError:
        expected = "none"
    else:
        q = Fraction(str(result.exact))
        expected = f"some ⟨rows{index}, ({q.numerator} : Rat) / {q.denominator}⟩"
    return (
        f"def rows{index} : List Member := [{', '.join(rows)}]\n"
        f"def ev{index} (i : Nat) := rows{index}.find? (fun m => m.receipt == i)\n"
        f"example : aggregate ev{index} {spec} {metric} rows{index} = "
        f"{expected} := by decide +kernel\n"
    )


def main() -> None:
    """Check proof coverage and optionally include a native CLI publication."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--publication", type=Path)
    path = parser.parse_args().publication
    proof = Path(__file__).resolve().parents[1] / "lean/BenchmarkSelection.lean"
    source = proof.read_text()
    count = _audit(source, _lean(proof))
    cases = _vectors(path)
    with tempfile.TemporaryDirectory() as directory:
        tests = Path(directory) / "Parity.lean"
        tests.write_text(
            source
            + "\nopen BenchmarkSelection\n"
            + "".join(_check(i, m) for i, m in enumerate(cases))
        )
        _lean(tests)
    print(
        json.dumps(
            {
                "theorems": count,
                "comparisons": len(cases),
                "proof_sha256": hashlib.sha256(proof.read_bytes()).hexdigest(),
                "live": path is not None,
            }
        )
    )


if __name__ == "__main__":
    main()
