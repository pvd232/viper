"""Exercise publication, promotion, storage failure and CLI boundaries."""

from __future__ import annotations

import hashlib
import json
import math
import os
import shlex
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests._documentation import ROOT, code_blocks
from viper import _benchmark_store as disk
from viper import benchmarks as api
from viper import cli, execution


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Supply distinct decoded verifier outcomes without a GPU or a training job."""
    root = tmp_path
    (root / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    monkeypatch.setattr(api, "resolve_root", lambda _: root)
    monkeypatch.setattr(
        api,
        "read_source",
        lambda _: type(
            "Origin", (), {"repository": "https://github.com/example/test"}
        )(),
    )
    monkeypatch.setattr(api, "ArtifactStore", lambda _: None)
    monkeypatch.setattr(api, "RunFetcher", lambda *_: _Reader())
    monkeypatch.setattr(api, "VerificationSession", lambda *_: None)
    monkeypatch.setattr(api._Audit, "member", _verified)
    return root


class _Reader:
    """Stand in for a scoped reader at the decoded evidence boundary."""

    def __enter__(self):
        """Enter the test reader."""
        return self

    def __exit__(self, *_):
        """Propagate all errors from the operation."""


def _verified(self: api._Audit, source: api.Receipt) -> api.Member:
    """Model verifier outputs and failures independently of stored publications."""
    key = str(source)
    if key == "forged":
        raise ValueError("unverified")
    rules = b"other" if key == "other" else b"shared"
    spec = hashlib.sha256(rules).hexdigest()
    self.specs[spec] = rules
    score = {"high": 0.8, "low": 0.2, "x": 1e300, "y": -1e300, "tiny": 0.1}.get(
        key, 0.5
    )
    status = "failed" if key == "failed" else "passed" if key == "low" else "verified"
    return api.Member(
        "low" if key == "same" else key,
        42,
        key,
        disk.digest(key.encode()),
        spec,
        "bench",
        status,
        (
            (
                "pearson_delta" if key.startswith("guide") else "score",
                score,
                "v2" if key == "v2" else "v1",
            ),
        ),
    )


def test_immutable_publication(workspace: Path) -> None:
    """A publication persists rules without pinning or changing other files."""
    root = workspace / "benchmarks"
    original = root / "bench" / "spec.yaml"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"original")
    p = api.publish("high")
    path = root / "results" / f"{p.id}.json"
    inode = path.stat().st_ino
    assert path.read_bytes() and original.read_bytes() == b"original"
    assert (
        root / "specifications" / (p.members[0].specification + ".yaml")
    ).read_bytes() == b"shared"
    assert api.publish(p) == api.publish("high") == api.verify(path)
    assert path.stat().st_ino == inode
    assert api.current() is None and api.history() == ()
    assert not (root / "current.json").exists()
    path.write_bytes(b"damaged")
    with pytest.raises(ValueError, match="conflicting"):
        api.publish(p)
    assert path.read_bytes() == b"damaged"
    with pytest.raises(ValueError, match="digest"):
        api.pin(p)


def test_exact_group(workspace: Path) -> None:
    """Mean arithmetic is exact through cancellation and all original IDs survive."""
    group = api.aggregate(["x", "tiny", "y"], metric="score")
    assert group.exact == str(Fraction.from_float(0.1) / 3)
    assert group.value == float(Fraction.from_float(0.1) / 3)
    assert [m.run_id for m in group.members] == ["x", "tiny", "y"]
    with pytest.raises(FileNotFoundError):
        api.pin(group)
    api.publish(group)
    api.pin(group)
    assert api.current() == api.verify() == group
    with pytest.raises(ValueError):
        api.publish(replace(group, value=0.0))
    with pytest.raises(ValueError):
        api.publish(replace(group, members=group.members[:-1]))
    assert api.current() == group


@pytest.mark.parametrize(
    ("keys", "metric", "reduction"),
    [
        ([], "score", "mean"),
        (["low", "low"], "score", "mean"),
        (["low", "same"], "score", "mean"),
        (["high", "failed"], "score", "mean"),
        (["high", "forged"], "score", "mean"),
        (["high", "other"], "score", "mean"),
        (["high", "v2"], "score", "mean"),
        (["low"], "absent", "mean"),
        (["low"], "score", "max"),
    ],
)
def test_reject_group(
    workspace: Path, keys: list[str], metric: str, reduction: str
) -> None:
    """Reject incomplete, incompatible and repeated evidence before any write."""
    with pytest.raises(ValueError):
        api.aggregate(keys, metric=metric, reduction=reduction)
    assert not (workspace / "benchmarks").exists()


def test_explicit_selection(workspace: Path) -> None:
    """A lower score may win by choice while other selections stay fixed."""
    low = api.publish("low")
    api.pin(low)
    high = api.publish("high")
    assert api.current() == low
    api.pin(high, name="mil")
    api.pin(high)
    api.pin(low.id)
    assert api.current(name="mil") == high
    assert [p.result for p in api.history()] == [low, high, low]
    api.pin(api.history()[1].result)
    assert api.current() == high
    with pytest.raises(ValueError):
        api.pin("failed")
    assert len(api.history()) == 4


def test_layout(workspace: Path) -> None:
    """Combine all four overrides and independently name another model."""
    with (workspace / "viper.toml").open("a") as f:
        f.write(
            '[benchmarks]\ndirectory="reports/paper"\nresults="editions"\ncurrent="best.json"\nname="main"\n'
        )
    result = api.publish("low")
    api.pin(result, name="main")
    assert api.current() == result
    root = workspace / "reports/paper"
    assert (root / "editions" / (result.id + ".json")).exists()
    assert (root / "best.json").is_file()
    assert api.current(name="current") is None
    api.pin(result, name="current")
    assert (root / "selections/current.json").is_file()
    assert not (workspace / "benchmarks").exists()


@pytest.mark.parametrize(
    "entry",
    [
        'directory="../outside"',
        'results="/absolute"',
        'name=".."',
        'directory="a//b"',
        'results="history"',
        'current="results"',
        "verify=false",
        "immutable=false",
        "retain_history=false",
    ],
)
def test_reject_layout(workspace: Path, entry: str) -> None:
    """Reject escapes, overlaps and attempts to waive mandatory safeguards."""
    with (workspace / "viper.toml").open("a") as f:
        f.write("[benchmarks]\n" + entry + "\n")
    with pytest.raises(ValueError):
        api.publish("low")


def test_paths(workspace: Path) -> None:
    """Refuse symlinks, unsafe names and aliases for another selection."""
    with pytest.raises(ValueError):
        api.current(name="../bad")
    (workspace / "benchmarks").symlink_to(workspace, target_is_directory=True)
    with pytest.raises(ValueError):
        api.publish("low")


@pytest.mark.parametrize("target", ["result", "spec", "event", "head", "previous"])
def test_tamper(workspace: Path, target: str) -> None:
    """Reject changed bytes at each level of a previously valid chain."""
    store = disk.Store(workspace)
    p = api.publish("low")
    a = api.pin(p)
    b = api.pin(api.publish("high"))
    path = {
        "result": store.result(p.id),
        "spec": store.spec(p.members[0].specification),
        "previous": store.event(a.id),
        "event": store.event(b.id),
        "head": store.head("current"),
    }[target]
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError):
        api.verify()
    with pytest.raises(ValueError):
        api.pin(p)


def test_interruption(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An interrupted replacement keeps the last committed history and result."""
    a = api.pin(api.publish("low"))
    b = api.publish("high")

    def fail(*_):
        """Simulate a rename failure after the immutable event was written."""
        raise OSError("interrupted")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="interrupted"):
        api.pin(b)
    assert api.history() == (a,) and api.verify() == a.result


def test_interrupted_publication(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed link cannot expose a partial publication under its final ID."""
    original = os.link

    def fail(tmp, path):
        """Allow the specification to commit before failing the publication."""
        if path.suffix == ".json":
            raise OSError("interrupted")
        return original(tmp, path)

    monkeypatch.setattr(os, "link", fail)
    with pytest.raises(OSError, match="interrupted"):
        api.publish("low")
    assert not list((workspace / "benchmarks/results").iterdir())
    assert api.current() is None


def test_concurrent_writers(workspace: Path) -> None:
    """Every writer appends to the last durable head without losing a choice."""
    with ThreadPoolExecutor(max_workers=6) as pool:
        published = list(pool.map(api.publish, ["low", "high"] * 6))
        promoted = list(pool.map(api.pin, published))
    assert len({p.id for p in published}) == 2
    trace = api.history()
    assert len(trace) == 12 and {h.id for h in trace} == {h.id for h in promoted}
    assert trace[-1].previous is None
    assert all(a.previous == b.id for a, b in pairwise(trace))
    assert api.current() == trace[0].result


def test_cli(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Exercise the installed entry point and all five command paths."""

    def command(*args: str, code: int = 0):
        """Return the single JSON document emitted by the CLI."""
        assert cli.main(["--json", "benchmarks", *args]) == code
        return json.loads(capsys.readouterr().out)

    assert command("current") is None
    assert "error" in command("verify", code=1)
    assert "error" in command("publish", "forged", code=1)
    assert "error" in command("publish", "low", "high", code=1)
    assert "error" in command("pin", "low", code=1)
    issued = command("publish", "high", "low", "--metric", "score")
    assert command("pin", issued["id"], "--name", "g")["result"] == issued
    assert command("history", "--name", "g")[0]["result"] == issued
    assert (
        command("verify", "--name", "g") == command("current", "--name", "g") == issued
    )
    assert command("current") is None
    assert math.isclose(issued["value"], 0.5)


def test_existing_project_selection(workspace: Path) -> None:
    """Refuse to overwrite an existing project-specific current.json."""
    result = api.publish("low")
    path = workspace / "benchmarks/current.json"
    previous = b'{"schema":"rico.current-benchmarks.v1","models":{}}\n'
    path.write_bytes(previous)
    with pytest.raises((ValueError, KeyError)):
        api.pin(result)
    api.pin(result, name="new_g")
    assert api.current(name="new_g") == result
    assert path.read_bytes() == previous


def test_wrong_selection_and_missing_history(workspace: Path) -> None:
    """A valid pointer cannot be used under a different name or skip missing links."""
    result = api.publish("high")
    first = api.pin(result)
    api.pin(result)
    api.pin(result, name="other")
    store = disk.Store(workspace)
    store.head("other").write_bytes(store.head("current").read_bytes())
    with pytest.raises(ValueError, match="name"):
        api.current(name="other")
    store.event(first.id).unlink()
    with pytest.raises(FileNotFoundError):
        api.verify()


def test_mutated_aggregate_at_new_address(workspace: Path) -> None:
    """A valid digest of a fabricated mean still fails evidence recomputation."""
    result = api.publish(api.aggregate(["high", "low"], metric="score"))
    fake = replace(result, exact="1", value=1.0)
    store = disk.Store(workspace)
    store.result(fake.id).write_bytes(api._bytes(fake))
    with pytest.raises(ValueError, match="evidence"):
        api.pin(fake.id)
    assert api.current() is None


def test_repeat_selection_is_history(workspace: Path) -> None:
    """Repeated explicit decisions are distinct even for the same benchmark."""
    result = api.publish("low")
    first = api.pin(result)
    second = api.pin(result)
    assert first.id != second.id and second.previous == first.id
    assert api.history() == (second, first)


@pytest.mark.documentation(
    ("docs/how-to/benchmark-selections.md", "python", (0, 1)),
    ("docs/how-to/benchmark-selections.md", "sh", (0,)),
    ("docs/how-to/benchmark-selections.md", "toml", (0,)),
)
def test_guide(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Run the published examples with the fixture's decoded confirmations."""
    guide = (ROOT / "docs/how-to/benchmark-selections.md").read_text()
    with (workspace / "viper.toml").open("a") as config:
        config.write("\n" + code_blocks(guide, "toml")[0])
    monkeypatch.setattr(execution, "benchmark", lambda path: str(path))
    scope = {
        "candidate": SimpleNamespace(path=Path("guide2")),
        "confirmations": ["guide1", "guide2", "guide3"],
    }
    for example in code_blocks(guide, "python"):
        exec(example, scope)
    capsys.readouterr()
    env = {
        "$receipt": "guide2",
        "$first": "guide1",
        "$second": "guide2",
        "$third": "guide3",
    }
    for line in code_blocks(guide, "sh")[0].strip().splitlines():
        program, *args = shlex.split(line)
        assert program == "viper"
        assert cli.main([env.get(arg, arg) for arg in args]) == 0
        output = json.loads(capsys.readouterr().out)
        if "publish" in args:
            env["$published_id"] = output["id"]
    assert api.current(name="gnn") == scope["published"]


def test_nested_help_and_json(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Expose the group and accept the standard global flag after commands."""
    assert cli.main(["help"]) == 0
    assert "benchmarks " in capsys.readouterr().out
    assert cli.main(["help", "benchmarks", "pin"]) == 0
    assert "viper benchmarks pin" in capsys.readouterr().out
    assert cli.main(["benchmarks", "current", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) is None
