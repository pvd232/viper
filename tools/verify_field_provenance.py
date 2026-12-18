"""Build or check the inspectable relaxed contract and execution checklist."""

import argparse
import hashlib
import json
import re
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REVIEW = "evidence/field-provenance/review/initial/review.json"
CONTRACT = "contracts/field-provenance"
CHECKLIST = "checklists/field-provenance"


def block(**fields: object) -> str:
    """Keep prose and shell blocks readable in both TOML files."""
    return "".join(f"{k} = {_encode(v)}\n" for k, v in fields.items())


def _encode(value: object) -> str:
    if isinstance(value, str) and "\n" in value and "'''" not in value:
        return "'''\n" + value + "'''"
    if isinstance(value, list) and any("\n" in str(v) for v in value):
        return "[\n" + ",\n".join(map(_encode, value)) + "\n]"
    return json.dumps(value, ensure_ascii=False)


def ids(s: str, prefix: str) -> list[str]:
    """Expand inclusive identifier ranges from the reviewed requirements."""
    values = set(re.findall(prefix + r"\d\d", s))
    for a, b in re.findall(prefix + r"(\d\d) through " + prefix + r"(\d\d)", s):
        values.update(f"{prefix}{i:02}" for i in range(int(a), int(b) + 1))
    return sorted(values)


def render() -> dict[str, str]:
    """Project the pinned decisions and written plan into matching TOML."""
    trace = json.loads((ROOT / REVIEW).read_text())
    for p, h in (trace["sources"] | trace["contracts"]).items():
        if hashlib.sha256((ROOT / p).read_bytes()).hexdigest() != h:
            raise ValueError(f"Review source changed: {p}")
    source = (ROOT / next(iter(trace["sources"]))).read_text()
    c = (ROOT / (CONTRACT + ".md")).read_text()
    k = (ROOT / (CHECKLIST + ".md")).read_text()
    shared = block(execution_mode="relaxed", revision=1, traceability=REVIEW)
    a = (
        block(title="Scientific field provenance")
        + shared
        + block(
            markdown=CONTRACT + ".md",
            scope=c.split("## FP-01")[0].split("\n\n", 2)[2].strip(),
        )
    )
    b = (
        block(title="Field provenance execution checklist")
        + shared
        + block(
            contract=CONTRACT + ".toml",
            markdown=CHECKLIST + ".md",
            baseline=k.split("## Gate 1")[0].strip(),
            remaining_evidence=k.split("## Remaining evidence")[1].strip(),
        )
    )
    cases = {}
    for rid, name, body in re.findall(
        r"^## (FP-\d+) — (.+?)\n([\s\S]*?)(?=^## |\Z)", c, re.M
    ):
        fields = {
            key.lower().replace(" ", "_"): " ".join(value.split())
            for key, value in re.findall(
                r"^- ([\w ]+) — ([\s\S]*?)(?=^- |\Z)", body, re.M
            )
        }
        cases[rid] = ids(fields["verifier"], "FP-T")
        a += "\n[[requirements]]\n" + block(
            id=rid,
            title=name,
            dependencies=ids(fields.pop("depends_on"), "FP-"),
            **fields,
            checks=cases[rid],
            claims=[
                key for key, v in trace["links"].items() if rid in v["requirements"]
            ],
        )
    for n, name, body in re.findall(
        r"^## Gate (\d) — (.+?)\n([\s\S]*?)(?=^## |\Z)", k, re.M
    ):
        b += "\n[[gates]]\n" + block(
            id=int(n),
            title=name,
            guidance=re.sub(r"(?m)^\|.*?\|$|```sh[\s\S]*?```", "", body).strip(),
            commands=re.findall(r"```sh\n([\s\S]*?)\n```", body),
        )
        for rid, title, owner, need, status, evidence in re.findall(
            r"^\| \[(FP-\d+) — (.*?)\]\(.*?\) · (.*?) \| (.*?) \| (.*?) \| (.*?) \|$",
            body,
            re.M,
        ):
            b += "\n[[steps]]\n" + block(
                id=rid,
                gate=int(n),
                title=title,
                owner=owner,
                prerequisite=need,
                status=status,
                evidence=evidence,
                checks=cases[rid],
            )
    targets = json.loads((ROOT / (CHECKLIST + "-tests.json")).read_text())
    used: set[str] = set()
    rows = source[source.index("| Existing K-means") :].splitlines()
    for i, (tid, name, test) in enumerate(
        re.findall(r"^\| (FP-T\d+) \| (.*?) \| (.*?) \|$", k, re.M)
    ):
        original, outcome = map(str.strip, rows[i].strip("|").split("|"))
        if name != original.replace(r"\(", "").replace(r"\)", ""):
            raise ValueError(f"Checklist disagrees with {tid}: {name}")
        spec = block(
            id=tid,
            case=original,
            expected=outcome,
            requirements=[r for r, v in cases.items() if tid in v],
        )
        tests = re.findall(r"`(test_\w+)`", test)
        if not tests:
            raise ValueError(f"Missing test mapping for {tid}")
        nodes = [
            node for node in targets if node.split("::")[-1].partition("[")[0] in tests
        ]
        if {node.split("::")[-1].partition("[")[0] for node in nodes} != set(tests):
            raise ValueError(f"Incomplete pytest mapping for {tid}")
        used.update(nodes)
        spec += block(tests=nodes)
        a += "\n[[verifiers]]\n" + spec
        b += "\n[[checks]]\n" + spec + block(verification=test)
    if len(used) != len(targets):
        raise ValueError("Unused or duplicated pytest target")
    for area, estimate, risk in re.findall(
        r"^\| (.*?) \| (\d+)% \| (.*?) \|$", source, re.M
    ):
        a += "\n[[initial_estimates]]\n" + block(
            area=area, percent=int(estimate), concern=risk
        )
    for key, entry in trace["obligations"].items():
        a += "\n[[claims]]\n" + block(
            id=key,
            quote=entry["quote"],
            line=entry["line"],
            requirements=trace["links"][key]["requirements"],
        )
    return {CONTRACT: a, CHECKLIST: b}


def report_coverage(paths: list[Path], checks: list[dict]) -> dict[str, list[str]]:
    """Link each check to its concrete pytest cases in local JUnit reports."""
    results: set[str] = set()
    for path in paths:
        suite = ET.parse(path)
        cases = suite.findall(".//testcase")
        if not cases:
            raise ValueError(f"Empty report: {path}")
        for case in cases:
            name = case.attrib["name"]
            owner = case.attrib["classname"]
            if any(child.tag in {"error", "failure", "skipped"} for child in case):
                raise ValueError(f"Incomplete test in {path}: {owner}::{name}")
            results.add(f"{owner}::{name}")
    coverage = {}
    for check in checks:
        missing = set(check["tests"]) - results
        if missing:
            raise ValueError(f"{check['id']} lacks results for {sorted(missing)}")
        coverage[check["id"]] = sorted(check["tests"])
    return coverage


def main() -> None:
    """Validate the trace links and reject stale TOML unless writing explicitly."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument(
        "--reports", type=Path, nargs="+", help="Targeted pytest JUnit XML reports"
    )
    args = parser.parse_args()
    docs = render()
    a, b = map(tomllib.loads, docs.values())
    for records, prefix, size in [
        (a["requirements"], "FP-", 7),
        (b["steps"], "FP-", 7),
        (a["verifiers"], "FP-T", 17),
        (b["checks"], "FP-T", 17),
    ]:
        if [r["id"] for r in records] != [
            f"{prefix}{n:02}" for n in range(1, size + 1)
        ]:
            raise ValueError(f"Incomplete {prefix} inventory")
    if (
        len(a["claims"]) != 106
        or len(b["gates"]) != 3
        or any(not t["requirements"] for t in b["checks"])
    ):
        raise ValueError("Incomplete traceability")
    known = set()
    for requirement, step in zip(a["requirements"], b["steps"], strict=True):
        if not set(requirement["dependencies"]) <= known or any(
            requirement[k] != step[k] for k in ("id", "title", "checks")
        ):
            raise ValueError(f"Invalid step {step['id']}")
        known.add(step["id"])
    for claim in a["claims"]:
        if not claim["requirements"] or not set(claim["requirements"]) <= known:
            raise ValueError(f"Unassigned claim {claim['id']}")
    for stem, content in docs.items():
        path = ROOT / (stem + ".toml")
        if args.write:
            path.write_text(content)
        if path.read_text() != content:
            raise ValueError(f"Out of sync: {path}")
        if not args.reports:
            print(path, path.stat().st_size)
    if args.reports:
        print(json.dumps(report_coverage(args.reports, b["checks"]), indent=2))


if __name__ == "__main__":
    main()
