from pathlib import Path
import hashlib, json, xml.etree.ElementTree as tree


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def passed(host):
    names = []
    for suite, n in [("compact", 22), ("resident", 20), ("bindings", 106)]:
        root = tree.parse(f"{host}/{suite}.xml")
        cases = root.findall(".//testcase")
        assert len(cases) == n and not any(
            c.findall("failure") or c.findall("error") or c.findall("skipped")
            for c in cases
        )
        names.extend(
            c.attrib["classname"].replace(".", "/") + ".py::" + c.attrib["name"]
            for c in cases
            if suite != "bindings"
            or not c.attrib["classname"].endswith(".test_portable_resident")
        )
        log = Path(f"{host}/{suite}.log").read_text()
        assert f"{n} passed" in log
        print(host, suite, log.splitlines()[-1])
    assert len(set(names)) == 128
    assert "0 errors" in Path(host + "/types.log").read_text()
    assert all(
        "All checks passed!" in Path(host + "/" + f + ".log").read_text()
        for f in ["docs", "ruff"]
    )
    assert "4 files already formatted" in Path(host + "/format.log").read_text()
    assert "Axiom audit passed" in Path(host + "/axioms.log").read_text()
    assert (
        "replaying Portable.Certification.Compact"
        in Path(host + "/kernel.log").read_text()
    )
    assert "Build completed successfully" in Path(host + "/build.log").read_text()

    return sorted(set(names))


names = passed("mac")
assert names == passed("linux")
for line in (
    Path("linux/SHA256SUMS").read_text() + Path("linux/diagnostics.sha256").read_text()
).splitlines():
    digest, file = line.split()
    where = Path("linux") / file
    assert sha(where if where.exists() else file) == digest
prev = json.loads(Path("../resident/preview.json").read_text())
from contract_protocol import load_current_execution_state, select_current_pair_block
from pathlib import PurePosixPath

state = load_current_execution_state(
    Path("../../../../checklists/portable-compiler.toml").resolve(),
    PurePosixPath("evidence/compiled/portable-compiler/current.json"),
)
assert select_current_pair_block(state).spec.id == "W1-PB-06"
assert state.contract("portable-compiler").package.sha256 == prev["contract"]
raw = sha("../../../../contracts/portable-compiler.toml")
assert raw == "d6aaeec69cc7b735fe25c4365d1a1428ab4e7f7dd539388853e2fdbf421ede11"
assert (
    raw + "  contracts/portable-compiler.toml"
    in Path("base.sha256").read_text().splitlines()
)
assert len(Path("base.sha256").read_text().splitlines()) == 362
assert (
    sha("pre-resident.sha256")
    == "0c93370c259e7dccef5531873c6fb986863da18975a01643970dba312d615f5b"
)
assert (
    sha("../resident/pb06-resident.patch")
    == "8a33f6f777e4735d15c1c6a25554ee4445af2561cb77318b9598780fc0198410"
)
assert sha("linux/SHA256SUMS") in Path("install.sh").read_text()
import tomllib

pkg = tomllib.loads(Path("../../../../contracts/portable-compiler.toml").read_text())
verifiers = {
    v["id"]: v
    for v in pkg["verifiers"]
    if v["id"] in ("VR-USE", "VR-MAP", "VR-KEY", "VR-GRAPH", "VR-PLAN", "VR-REPLAY")
}
assert len(verifiers) == 6
declared = {
    vid: [
        x["path"] + "::" + x["symbol"]
        for x in [v["success_case"], *v["rejection_cases"]]
    ]
    for vid, v in verifiers.items()
}

from statistics import median


def hashes(name):
    return {l[66:]: l[:64] for l in Path(name).read_text().splitlines()}


assert prev["after_sha256"] == sha("base.sha256")
assert prev["base_sha256"] == sha("pre-resident.sha256")
before = hashes("before.sha256")
final = hashes("after.sha256")
assert len(final) == 364
assert final == {**hashes("base.sha256"), **hashes("compact.sha256")}
assert set(before) == set(final)
assert {k for k in final if before[k] != final[k]} == {
    "src/viper/_portable_resident.py",
    "tests/test_portable_compact.py",
}
assert (
    sha("pb06-compact.patch")
    == "d75a1c0f2e593b95ee6e66d920b1951304c1f0540df12d885a1db16a44d18584"
)
assert (
    sha("pb06-combined.patch")
    == "6d6e5d9f94981bd7330bc9533d623457853930dc3071f62a7581a3f2b5d3aa6b"
)


def read(host, name):
    return json.loads(Path(host + "/" + name + ".json").read_text())


def ms(z):
    return {k: median(v) / 1e6 for k, v in z["ns"].items()}


results = {}
for host in ["mac", "linux"]:
    old = read(host, "baseline")
    v = read(host, "candidate")
    assert old["digest"] == v["digest"] == read("mac", "candidate")["digest"]

    prior = json.loads(Path("../resident/timings.json").read_text())[host]
    assert v["digest"] == prior["digest_144"]
    assert v["ordered"] == prior["digest_2304"] == read("mac", "candidate")["ordered"]
    assert len(v["latency"]) == v["distinct"] == 128 and v["answers"] == 144
    assert all(len(t) >= 5 and min(t) > 0 for t in v["ns"].values())
    assert all(len(t) == 21 and min(t) > 0 for t in v["interleaved"].values())
    b, t = ms(old), ms(v)
    inter = {k: median(a) / 1000 for k, a in v["interleaved"].items()}
    ratios = {
        "rebuild_vs_new_addressed": b["rebuild"] / t["changed"],
        "resident_vs_compact_addressed": b["resident"] / t["addressed"],
        "resident_vs_new_addressed": b["resident"] / t["changed"],
        "resident_group_vs_compact_addressed": b["resident_group"] / t["grouped_addr"],
        "eight_gram_vs_shared": inter["numpy_eight"] / inter["shared"],
        "scalar64_vs_shared": inter["scalar64"] / inter["shared"],
        "shared_time_over_grouped_gram64": inter["shared_group"] / inter["numpy64"],
        "shared_time_over_fastest_grouped64": inter["shared_group"]
        / min(inter["numpy64"], inter["lags64"], inter["scalar64"]),
    }
    latency = sorted(v["latency"])
    results[host] = dict(
        machine=v["machine"],
        baseline_ms=b,
        final_ms=t,
        interleaved_us=inter,
        ratios=ratios,
        median_us=median(latency) / 1e3,
        p95_us=latency[121] / 1e3,
        digest_144=v["digest"],
        digest_2304=v["ordered"],
        unequal_exact=v["unequal_exact"],
        unequal_rounded=v["unequal_rounded"],
    )
    print(host, {k: round(z, 3) for k, z in ratios.items()}, v["unequal_rounded"])
Path("timings.json").write_text(json.dumps(results, indent=2) + "\n")
assert sha("mac/differential.json") == sha("linux/differential.json")
info = dict(
    additional_products_per_host=json.loads(Path("mac/differential.json").read_text()),
    block="W1-PB-06",
    requirement="GPU-03",
    stage="CPU preview of compact role expressions, reusable plans and signed exact dot products",
    contract=prev["contract"],
    declaration_file_sha256=raw,
    mac_base="524ab16adf425f5ede107984440a305952356bac",
    vm_base="d0f8d65c218ee934f456ae89473902d6856c06e3 plus installed guided changes through bank or resident",
    base_sha256=sha("base.sha256"),
    after_sha256=sha("after.sha256"),
    patch_sha256=sha("pb06-compact.patch"),
    combined_base=sha("pre-resident.sha256"),
    combined_patch_sha256=sha("pb06-combined.patch"),
    commands=[
        'cd "$d"; export PYTHONPATH="$PWD/src:$PWD" OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1;  export RUFF_CACHE_DIR="$PWD/ruff"; ',
        "python -m viper._portable_energy",
        'files=($(awk \'{print $2}\' compact.sha256 | grep -E \'^(src|tests)/.*\\.py$\'))\nexport PYTHONPATH="$PWD/src:$PWD" RUFF_CACHE_DIR="$PWD/ruff" PYTHONDONTWRITEBYTECODE=1\nruff format --check "${files[@]}" | tee format.log\nruff check --select D100,D101,D102,D103,D104,D105,D106,D107 "${files[@]}" | tee docs.log\nruff check "${files[@]}" | tee ruff.log\npyrefly check --python-interpreter-path "$(command -v python)" "${files[@]}" 2>&1 | tee types.log',
        "(cd lean\nlake build Portable.Certification.Compact > ../build.log 2>&1 || { grep -A6 '^error:' ../build.log | cut -c1-180 | head -34; exit 1; }\ntail -2 ../build.log\nlake env leanchecker -v Portable.Certification.Compact > ../kernel.log 2>&1 || { tail -12 ../kernel.log; exit 1; }\ntail -3 ../kernel.log\nlake env lean VerifyAxioms.lean > ../axioms.log 2>&1 || { tail -12 ../axioms.log; exit 1; }\necho \"Axiom audit passed\" | tee -a ../axioms.log\n)",
        "python -m pytest -q -p no:cacheprovider tests/test_portable_compact.py -o junit_family=xunit1 --junitxml=compact.xml >compact.log 2>&1 || { tail -48 compact.log|cut -c1-145;exit 1; }; tail -4 compact.log",
        "python -m pytest -q -p no:cacheprovider tests/test_portable_resident.py -o junit_family=xunit1 --junitxml=resident.xml >resident.log 2>&1 || { tail -48 resident.log|cut -c1-145;exit 1; }; tail -4 resident.log",
        "python -m pytest -q -p no:cacheprovider tests/test_portable_resident.py tests/test_portable_gram.py tests/test_portable_bank.py tests/test_portable_reuse.py tests/test_portable_uses.py tests/test_portable_sharing.py -o junit_family=xunit1 --junitxml=bindings.xml >bindings.log 2>&1 || { tail -25 bindings.log | cut -c1-170;exit 1; }; tail -4 bindings.log",
        'PYTHONPATH="$old/src:$old" python measure.py baseline.json|tee baseline.log\npython measure.py candidate.json|tee candidate.log',
    ],
    passed_on_both=names,
    tests="22 compact and 20 resident cases on the final source, plus 86 disjoint regressions on unchanged dependencies. The 106-case initial suite also included the 20 resident cases, which were counted only once. The final change added Shared to the private resident module and two tests. Both affected suites passed again on each host.",
    named_passes={v: [t for t in ts if t in names] for v, ts in declared.items()},
    outside_preview={
        v: [t for t in ts if t not in names] for v, ts in declared.items()
    },
    timings="timings.json",
    vm_directory="~/evidence/viper/checks/W1-PB-06-compact-01",
    pending=[
        "Production integration and live authorization",
        "Independent worker execution and replay",
        "GPU and planned full block gate",
        "Formal block acceptance",
    ],
)
Path("preview.json").write_text(json.dumps(info, indent=2) + "\n")
files = sorted(f for f in Path().rglob("*") if f.is_file() and str(f) != "SHA256SUMS")
Path("SHA256SUMS").write_text("".join(f"{sha(f)}  {f}\n" for f in files))
