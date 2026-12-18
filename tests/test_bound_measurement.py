"""Exercise the actual pinned function, compiled checker and observation identity."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from dataclasses import replace
from importlib.metadata import version
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from tests.test_entity_resolution import KEYS, ROOT, _fit
from viper import _entity_resolution as er
from viper import _subprocess as subprocess
from viper import diagnostics as d
from viper._diagnostic import Authorization, Job, Outcome, digest, executions_json
from viper._entity_probe import Probe, ResolutionError
from viper._file_identity import identify_path
from viper._verification.diagnostic import verify_record
from viper._workers import diagnostic as worker
from viper.evidence import VerificationError
from viper.metrics import MetricError, load_metric_object, measure
from viper.outputs import EntitySpec, output
from viper.roles import DataRole

FIXTURE = """from dataclasses import dataclass
import numpy as np
from viper.diagnostics import ZeroNorm
from viper.metrics import metric

@dataclass(frozen=True,slots=True,init=False)
class Center:
    gene_ids: tuple
    data: bytes
    def __init__(self,gene_ids,weights):
        object.__setattr__(self,"gene_ids",gene_ids)
        object.__setattr__(self,"data",weights.tobytes())
    @property
    def weights(self):
        return np.frombuffer(self.data,dtype="<f4")

@dataclass
class Bank:
    genes: tuple
    keys: np.ndarray
    rows: np.ndarray

def decode(file):
    with file.open() as stream, np.load(stream) as a:
        return Bank(tuple(a["genes"].tolist()), a["keys"], a["rows"])

entries=[]
@metric(metric_id="probe",joint="distinct_keys")
def score(left: Center,right: Center)->float:
    entries.append((left,right))
    if not left.weights.any() or not right.weights.any():
        raise ZeroNorm
    return 2.0*float(left.weights[0])+float(right.weights[0])
"""


def make_job(
    root: Path,
    *,
    zero: bool = False,
    fixture: str = FIXTURE,
    infer_workspace: bool = False,
) -> Job:
    """Compile an independent two-key declaration with three original occurrences."""
    module = root / "workspace.py"
    module.write_text(fixture)
    score = load_metric_object(module, "score")
    decoder = sys.modules[score.__module__].decode
    binary = ROOT / "lean/.lake/build/bin/probe"
    subprocess.run(
        ["lake", "build", "probe"], cwd=ROOT / "lean", check=True, capture_output=True
    )
    file = _fit()
    path = root / "bank.npz"
    path.write_bytes(file.read_bytes())
    run = "01J00000000000000000000000"
    workspace = None if infer_workspace else root
    source = d.source(
        root=workspace,
        run_root=f"runs/{run}",
        run=run,
        attempt=1,
        stage="fit",
        output="bank",
        declaration=output(
            relative_path="bank.npz",
            data_role=DataRole.TRAIN,
            loader=decoder,
            entity=EntitySpec(
                profile="control-fit/v1",
                value_type="Center",
                bank_type="Bank",
                shared_field="genes",
                key_field="keys",
                row_field="rows",
            ),
        ),
        artifact=path,
    )
    calls = tuple(
        d.Invocation(field=field, request=(("left", left), ("right", right)))
        for field, left, right in (
            ("first", 21 if zero else 13, 15),
            ("other", 15, 13),
            ("again", 21 if zero else 13, 15),
        )
    )
    plan = d.plan(
        root=workspace,
        producer=source,
        inventory=file.read_bytes(),
        metric=measure(score),
        calls=calls,
        checker=binary,
        domain="zero_norm",
    )
    auth = Authorization(
        origin=d.new_origin("diagnose"),
        plan=digest(plan),
        measurement="a" * 32,
        verification="b" * 32,
    )
    return Job(
        root=root,
        path=path,
        binary=binary,
        plan=plan,
        authorizations=(auth,),
        purpose="measurement",
    )


def test_diagnostic_inputs_hide_storage_protocols(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Author, execute and reload from a nested directory with no root argument."""
    (tmp_path / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    nested = tmp_path / "analysis" / "figures"
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)
    job = make_job(tmp_path, infer_workspace=True)
    source = job.plan.source
    raw = job.path.read_bytes()
    assert (source.artifact_bytes, source.artifact_sha256) == (
        len(raw),
        hashlib.sha256(raw).hexdigest(),
    )
    assert job.plan.inventory_sha256 == hashlib.sha256(raw).hexdigest()
    assert (
        job.plan.checker_sha256 == hashlib.sha256(job.binary.read_bytes()).hexdigest()
    )
    assert "identity" not in type(source).model_fields
    assert {"inventory", "checker"}.isdisjoint(type(job.plan).model_fields)
    paths = dict(artifact=job.path, binary=job.binary, store=tmp_path / "results")
    ref = d.execute(job.plan, origin=d.new_origin("analysis"), **paths)
    record = d.reload(job.plan, ref, **paths)
    assert record.plan == job.plan and record.citation == ref


def test_roundtrip_bound_measurements(tmp_path: Path) -> None:
    """Freeze each assignment once and preserve distinct equal-valued occurrences."""
    job = make_job(tmp_path)
    first = job.plan.calls[0]
    implementation = load_metric_object(tmp_path / "workspace.py", "score")
    with patch.object(
        worker, "load_metric_object", return_value=implementation
    ) as load:
        observed: dict[int, Any] = {}
        observe = er._observe

        def capture(slot: er.MetricInput) -> tuple[object, ...]:
            """Record the exact evidence objects independently of the metric."""
            assert slot.key not in observed
            observed[slot.key] = slot.value
            return observe(slot)

        with patch.object(er, "_observe", capture):
            (result,) = worker.execute(job)
        assert load.call_count == 1
    entries = sys.modules[implementation.__module__].entries
    assert tuple(observed) == KEYS and len(entries) == 3
    for (left, right), call in zip(entries, job.plan.calls, strict=True):
        assert left is observed[call.request[0][1]]
        assert right is observed[call.request[1][1]]
    assert result.observations[0].field == first.field
    assert result.observations[0].outcome == result.observations[1].outcome
    assert result.observations[0].binding != result.observations[1].binding
    ref = d.execute(
        job.plan,
        root=tmp_path,
        artifact=job.path,
        binary=job.binary,
        origin=job.authorizations[0].origin,
        store=tmp_path,
    )
    receipt = d.receipt(ref, store=tmp_path)
    assert "identity" not in type(receipt).model_fields
    assert (
        receipt.record_sha256
        == hashlib.sha256(
            (tmp_path / receipt.authorization.origin.file).read_bytes()
        ).hexdigest()
    )
    saved = d.ArtifactRef.model_validate_json(ref.model_dump_json())
    assert job.plan.runtime.viper == version("viper-provenance")
    other = job.plan.runtime.model_copy(update={"viper": "another.version"})
    with pytest.raises(VerificationError, match="VIPER version"):
        d.reload(
            job.plan.model_copy(update={"runtime": other}),
            saved,
            root=tmp_path,
            artifact=job.path,
            binary=job.binary,
            store=tmp_path,
        )
    with patch.object(d, "_dispatch", side_effect=AssertionError):
        record = d.reload(
            job.plan,
            saved,
            root=tmp_path,
            artifact=job.path,
            binary=job.binary,
            store=tmp_path,
        )
    assert record.measurement.execution != record.verification.execution
    assert record.measurement.origin == job.authorizations[0].origin
    selected = record.select("again")
    assert selected == saved.select(2).select("again")
    proof = d.receipt(saved, store=tmp_path)
    assert record.measurement.origin == proof.authorization.origin
    assert (
        record.measurement.observations[2].ordinal
        == record.verification.observations[2].ordinal
        == 2
    )
    assert record.verification.execution == proof.authorization.verification
    assert record.plan.source == job.plan.source
    with pytest.raises(KeyError):
        record.select("unknown")
    assert [f.ordinal for f in record.measurement.observations] == [0, 1, 2]
    assert record.measurement.execution == proof.authorization.measurement
    with (
        patch.object(d, "_dispatch") as launch,
        pytest.raises(VerificationError, match="duplicate invocation"),
    ):
        d.execute(
            job.plan,
            root=tmp_path,
            artifact=job.path,
            binary=job.binary,
            origin=job.authorizations[0].origin,
            store=tmp_path,
        )
    launch.assert_not_called()
    victim = tmp_path / d.receipt(ref, store=tmp_path).authorization.origin.file
    victim.write_bytes(victim.read_bytes() + b" ")
    with pytest.raises(VerificationError, match="binding"):
        d.reload(
            job.plan,
            saved,
            root=tmp_path,
            artifact=job.path,
            binary=job.binary,
            store=tmp_path,
        )


def paired(job: Job) -> d.DiagnosticRecord:
    """Construct records from two separately initialized test executions."""
    (left,) = worker.execute(job)
    (right,) = worker.execute(job.model_copy(update={"purpose": "verification"}))
    return d.DiagnosticRecord(
        plan=job.plan,
        measurement=left,
        verification=right,
    )


def test_reject_duplicate_invocation(tmp_path: Path) -> None:
    """An equal score cannot replace a second occurrence, binding or execution."""
    job = make_job(tmp_path)
    record = paired(job)
    a, b, c = record.measurement.observations
    for changes in (
        {"observations": (a, a, c)},
        {"observations": (a, c)},
        {"observations": (a, b.model_copy(update={"binding": ()}), c)},
        {"execution": record.verification.execution},
    ):
        bad = record.model_copy(
            update={"measurement": record.measurement.model_copy(update=changes)}
        )
        with pytest.raises(VerificationError, match="invocation"):
            verify_record(
                job.plan,
                job.authorizations[0],
                job.path.read_bytes(),
                bad,
                Probe(job.binary, job.plan._checker()),
            )


@pytest.mark.parametrize(
    "fault",
    [
        "witness",
        "observation",
        "projection",
        "roles",
        "joint",
        "missing",
        "stale",
        "timeout",
        "malformed",
    ],
)
def test_zero_entries_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Even a reversed second projection of equal values stops before entry."""
    job = make_job(tmp_path)
    if fault in ("projection", "roles"):
        original = er.EntityWorker.prepare

        def substitute(*args: Any, **kwargs: Any) -> Any:
            """Attempt an unverified projection after a successful check."""
            slots, values = original(*args, **kwargs)
            return (
                (slots, values[::-1])
                if fault == "projection"
                else (slots[::-1], values[::-1])
            )

        monkeypatch.setattr(er.EntityWorker, "prepare", substitute)
    elif fault in ("witness", "observation"):
        read = er._Index.read_metric_input

        def corrupt(index: er._Index, role: str, row: int) -> er.MetricInput:
            """Change the witness or substitute an unrelated value."""
            slot = read(index, role, row)
            return (
                replace(slot, row=0)
                if fault == "witness"
                else replace(slot, value=read(index, role, 0).value)
            )

        monkeypatch.setattr(er._Index, "read_metric_input", corrupt)
    elif fault in ("joint", "missing"):
        call = d.Invocation(
            field="bad",
            request=(("left", 13), ("right", 13 if fault == "joint" else 999)),
        )
        plan = job.plan.model_copy(update={"calls": (*job.plan.calls, call)})
        job = job.model_copy(
            update={
                "plan": plan,
                "authorizations": (
                    job.authorizations[0].model_copy(update={"plan": digest(plan)}),
                ),
            }
        )
    else:
        send = Probe._exchange

        def fail(self: Probe, frame: bytes, expected: bytes) -> None:
            """Attack the first request after a successful readiness handshake."""
            if frame:
                if fault == "timeout":
                    monkeypatch.setattr("viper._entity_probe._TIMEOUT", 0.0)
                elif fault == "malformed":
                    frame = frame[:4] + b"\xff" + frame[5:]
                elif fault == "stale":
                    expected = b"ACCEPT " + b"0" * 32 + b"\n"
            send(self, frame, expected)

        monkeypatch.setattr(Probe, "_exchange", fail)
    with patch.object(worker._Call, "invoke") as entered:
        with pytest.raises((ResolutionError, MetricError)):
            worker.execute(job)
        entered.assert_not_called()


def test_checked_executable_lifetime(tmp_path: Path) -> None:
    """Reuse one stable digest, then fail before a substituted executable runs."""
    job = make_job(tmp_path)
    binary = tmp_path / "probe"
    binary.write_bytes(b"pinned")
    identity = identify_path(binary)[0]
    plan = job.plan.model_copy(
        update={"checker_sha256": identity.sha256, "checker_bytes": identity.bytes}
    )
    auth = job.authorizations[0].model_copy(update={"plan": digest(plan)})
    with patch("hashlib.file_digest", wraps=hashlib.file_digest) as hashing:
        with d.session():
            evidence = Probe(binary, identity).checked_file
            assert Probe(binary, identity).checked_file == evidence
            assert hashing.call_count == 1
        # A private job may reuse the parent's file observation after dispatch.
        child = job.model_copy(
            update={
                "binary": binary,
                "checked_file": evidence,
                "plan": plan,
                "authorizations": (auth,),
            }
        )
        with patch.object(worker._Call, "invoke") as enter:
            with binary.open("r+b") as stream:
                stream.write(b"broken")
            with pytest.raises(ResolutionError, match="executable"):
                worker.execute(child)
            enter.assert_not_called()
        assert hashing.call_count >= 2


def test_owners_share_inputs_only(tmp_path: Path) -> None:
    """Admit once per purpose and execute every requested occurrence."""
    job = make_job(tmp_path)
    auth = job.authorizations[0]
    other = Authorization(
        origin=d.new_origin("diagnose"),
        plan=auth.plan,
        measurement="c" * 32,
        verification="d" * 32,
    )
    with pytest.raises(VerificationError):
        job.model_copy(update={"authorizations": ()}).check()
    group = job.model_copy(update={"authorizations": (auth, other)})
    score = load_metric_object(tmp_path / "workspace.py", "score")
    with (
        patch.object(worker, "_initialize", wraps=worker._initialize) as prepare,
        patch.object(worker, "load_metric_object", return_value=score),
    ):
        first, second = worker.execute(group)
    assert prepare.call_count == 1
    assert (first.origin, second.origin) == (auth.origin, other.origin)
    assert (first.execution, second.execution) == (auth.measurement, other.measurement)
    assert first.observations == second.observations
    entries = sys.modules[score.__module__].entries
    width = len(job.plan.calls)
    assert len(entries) == 2 * width
    for args, repeated in zip(entries[:width], entries[width:], strict=True):
        assert all(a is b for a, b in zip(args, repeated, strict=True))

    for bad in (
        {"origin": auth.origin},
        {"plan": "0" * 64},
        {"verification": auth.measurement},
        {"measurement": auth.verification},
    ):
        forged = job.model_copy(
            update={"authorizations": (auth, other.model_copy(update=bad))}
        )
        with (
            patch.object(worker._Call, "invoke") as enter,
            pytest.raises(VerificationError),
        ):
            worker.execute(forged)
        enter.assert_not_called()


def test_independent_batch_publication(tmp_path: Path) -> None:
    """Persist separate owners and reject repeated reservations."""
    job = make_job(tmp_path, zero=True)
    origins = (job.authorizations[0].origin, d.new_origin("diagnose"))
    paths: dict[str, Path] = {
        "root": tmp_path,
        "artifact": job.path,
        "binary": job.binary,
        "store": tmp_path,
    }
    with patch.object(d, "_dispatch", wraps=d._dispatch) as dispatch:
        refs = d.execute_many(job.plan, origins=origins, **paths)
    assert dispatch.call_count == 2
    ids = {
        token
        for ref in (d.receipt(item, store=tmp_path) for item in refs)
        for token in (ref.authorization.measurement, ref.authorization.verification)
    }
    assert len(ids) == 4
    records = d.reload_many(job.plan, refs, **paths)
    assert len(records) == 2
    with pytest.raises(VerificationError, match="binding"):
        d.reload_many(job.plan, refs * 2, **paths)
    for origin, ref, grouped in zip(origins, refs, records, strict=True):
        record = d.reload(job.plan, ref, **paths)
        assert grouped == record
        address = grouped.select("again")
        assert address == ref.select(2).select("again")
        assert record.measurement.origin == record.verification.origin == origin
        assert record.measurement.observations[0].outcome.reason == "zero_norm"
        assert "fields" not in record.model_dump()
        assert record.select("first").selector == (0, "first")
    with patch.object(d, "_dispatch") as launch:
        for invalid in ((), (origins[0], origins[0]), origins):
            with pytest.raises(VerificationError):
                d.execute_many(job.plan, origins=invalid, **paths)
        launch.assert_not_called()
    (tmp_path / origins[-1].file).write_bytes(b"{}")
    with pytest.raises(VerificationError, match="file changed"):
        d.reload_many(job.plan, refs, **paths)


@pytest.mark.parametrize("fault", ["missing", "reordered", "last_score"])
def test_unverified_group_publishes_nothing(tmp_path: Path, fault: str) -> None:
    """Even a bad final execution keeps every result out of the store."""
    job = make_job(tmp_path)
    origins = (job.authorizations[0].origin, d.new_origin("diagnose"))

    real_dispatch = d._dispatch

    def dispatch(request: Job) -> tuple[d.Execution, ...]:
        values = real_dispatch(request)
        if request.purpose == "measurement":
            return values
        if fault == "missing":
            return values[:-1]
        if fault == "reordered":
            return values[::-1]
        earlier, last = values
        *prev, end = last.observations
        altered = end.model_copy(update={"outcome": Outcome(value=-125.0)})
        return earlier, last.model_copy(update={"observations": (*prev, altered)})

    with (
        patch.object(d, "_dispatch", side_effect=dispatch),
        pytest.raises(VerificationError),
    ):
        d.execute_many(
            job.plan,
            root=tmp_path,
            artifact=job.path,
            binary=job.binary,
            origins=origins,
            store=tmp_path,
        )
    assert all(not (tmp_path / origin.file).exists() for origin in origins)


_SCORE_PREFIX = FIXTURE.rsplit("    return ", 1)[0]
_COUNTER = _SCORE_PREFIX + "    return float(len(entries))\n"
# Three calls per sweep. Only the second sweep's last word changes.
_SIGNED_ZERO = _SCORE_PREFIX + "    return -0.0 if len(entries) == 6 else 0.0\n"


def test_lockstep_counter_cannot_pass_as_stateless(tmp_path: Path) -> None:
    """Expose a hidden counter that two identical worker schedules would miss."""
    job = make_job(tmp_path, fixture=_COUNTER)
    owners = tuple(d.new_origin("counter") for _ in range(3))
    paths = {
        "root": tmp_path,
        "artifact": job.path,
        "binary": job.binary,
        "store": tmp_path,
    }
    with pytest.raises(VerificationError, match="comparison"):
        d.execute_many(job.plan, origins=owners, **paths)
    assert all(not (tmp_path / owner.file).exists() for owner in owners)

    # Attribution preserves the actual outcomes even when they disagree.
    plan = job.plan.model_copy(update={"policy": "attribution"})
    origins = tuple(d.new_origin("counter") for _ in range(3))
    refs = d.execute_many(plan, origins=origins, **paths)
    records = d.reload_many(plan, refs, **paths)
    assert tuple(r.measurement.origin for r in records) == origins
    assert tuple(r.verification.origin for r in records) == origins
    assert [r.measurement.observations[0].outcome.value for r in records] == [1, 4, 7]
    assert [r.verification.observations[0].outcome.value for r in records] == [7, 1, 4]


def test_version_tracks_distribution_replacement() -> None:
    """Only an exact metadata match can reuse a parsed version."""
    from viper import _diagnostic as model  # noqa: PLC0415

    with patch.object(model, "distribution") as dist:
        dist.return_value.read_text.side_effect = [
            "Version: 1.1",
            "Version: 1.1",
            "Version: 1.2",
            "Name: missing",
        ]
        assert [model.installed_version() for _ in range(3)] == ["1.1", "1.1", "1.2"]
        with pytest.raises(ValueError, match="version"):
            model.installed_version()


def test_session_preserves_entry_and_replay(tmp_path: Path) -> None:
    """Count actual invocations and object identities across request boundaries."""
    fixture = FIXTURE.replace("entries=[]", "import os\nentries=[]").replace(
        "entries.append((left,right))",
        """entries.append((left,right))
    with open(__file__ + ".calls", "a") as stream:
        print(os.getpid(), id(left), id(right), file=stream)""",
    )
    job = make_job(tmp_path, fixture=fixture)
    origins = tuple(d.new_origin("again") for _ in range(3))
    paths = {
        "root": tmp_path,
        "store": tmp_path,
        "artifact": job.path,
        "binary": job.binary,
    }
    with d.session(reuse_workers=True):
        first = d.execute(job.plan, origin=origins[0], **paths)
        with pytest.raises(VerificationError, match="duplicate"):
            d.execute(job.plan, origin=origins[0], **paths)
        other = job.plan.model_copy(update={"policy": "absolute"})
        with pytest.raises(VerificationError, match="fixed plan"):
            d.execute(other, origin=origins[1], **paths)
        raw = job.path.read_bytes()
        job.path.write_bytes(raw + b"x")
        with pytest.raises(VerificationError, match="binding"):
            d.execute(job.plan, origin=origins[1], **paths)
        job.path.write_bytes(raw)
        refs = (first, *d.execute_many(job.plan, origins=origins[1:], **paths))
        warm = d.reload_many(job.plan, refs[1:], **paths)
        for record in warm:
            path = tmp_path / record.measurement.origin.file
            assert record.model_dump_json().encode() == path.read_bytes()
    history: dict[str, list[str]] = {}
    for line in (tmp_path / "workspace.py.calls").read_text().splitlines():
        pid, args = line.split(" ", 1)
        history.setdefault(pid, []).append(args)
    assert len(history) == 2
    for calls in history.values():
        assert len(calls) == 9 and calls == calls[:3] * 3
    records = d.reload_many(job.plan, refs, **paths)
    assert tuple(r.measurement.origin for r in records) == origins
    assert executions_json.dump_json(
        tuple(r.measurement for r in warm)
    ) == executions_json.dump_json(tuple(r.measurement for r in records[1:]))
    assert (
        len(
            {
                side.execution
                for r in records
                for side in (r.measurement, r.verification)
            }
        )
        == 6
    )


@pytest.mark.parametrize("fault", ["source", "binding", "execution"])
def test_session_reload_authenticates_latest_record(tmp_path: Path, fault: str) -> None:
    """Challenge the warm path immediately after a second successful publication."""
    job = make_job(tmp_path)
    paths = dict(root=tmp_path, store=tmp_path, artifact=job.path, binary=job.binary)
    with d.session(reuse_workers=True):
        old, ref = (
            d.execute(job.plan, origin=d.new_origin("saved"), **paths) for _ in range(2)
        )
        if fault == "source":
            raw = job.path.read_bytes()
            job.path.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        else:
            path = tmp_path / d.receipt(ref, store=tmp_path).authorization.origin.file
            payload = json.loads(path.read_bytes())
            if fault == "execution":
                payload["measurement"]["execution"] = d.receipt(
                    old, store=tmp_path
                ).authorization.measurement
            else:
                for purpose in ("measurement", "verification"):
                    rows = payload[purpose]["observations"]
                    rows[-1]["binding"] = rows[1]["binding"]
            raw = json.dumps(payload, separators=(",", ":")).encode()
            path.write_bytes(raw)
            with pytest.raises(VerificationError, match="file changed"):
                d.reload(job.plan, ref, **paths)
            proof = d.receipt(ref, store=tmp_path)
            forged = proof.model_copy(
                update={"record_sha256": hashlib.sha256(raw).hexdigest()}
            )
            with (
                patch("viper._diagnostic_history.receipt", return_value=forged),
                pytest.raises(VerificationError, match="binding"),
            ):
                d.reload(job.plan, ref, **paths)
            return
        with pytest.raises(VerificationError, match="binding"):
            d.reload(job.plan, ref, **paths)


def test_session_reuse_tracks_published_checker(tmp_path: Path) -> None:
    """A reload under a replacement checker cannot refresh an earlier publication."""
    job = make_job(tmp_path)
    binary = tmp_path / "probe"
    shutil.copy2(job.binary, binary)
    paths = dict(root=tmp_path, store=tmp_path, artifact=job.path, binary=binary)
    other = job.plan.model_copy(update={"policy": "attribution"})
    saved = d.execute(other, origin=d.new_origin("other"), **paths)
    with d.session(reuse_workers=True):
        ref = d.execute(job.plan, origin=d.new_origin("first"), **paths)
        # Keep the approved digest and path, change the executable's inode.
        replacement = tmp_path / "replacement"
        shutil.copy2(job.binary, replacement)
        replacement.replace(binary)
        d.reload(other, saved, **paths)
        with patch.object(
            Probe, "check", autospec=True, side_effect=Probe.check
        ) as check:
            d.reload(job.plan, ref, **paths)
            check.assert_called_once()


@pytest.mark.parametrize(
    "fixture", [_COUNTER, _SIGNED_ZERO], ids=["counter", "signed-zero"]
)
def test_session_rejects_synchronized_change(tmp_path: Path, fixture: str) -> None:
    """Catch drift in both workers, even a single sign bit at the final ordinal."""
    job = make_job(tmp_path, fixture=fixture)
    first, second = d.new_origin("count"), d.new_origin("count")
    paths = {
        "root": tmp_path,
        "store": tmp_path,
        "artifact": job.path,
        "binary": job.binary,
    }
    with d.session(reuse_workers=True):
        ref = d.execute(job.plan, origin=first, **paths)
        with pytest.raises(VerificationError, match="drift"):
            d.execute(job.plan, origin=second, **paths)
        with pytest.raises(VerificationError, match="closed"):
            d.execute(job.plan, origin=d.new_origin("count"), **paths)
    assert d.reload(job.plan, ref, **paths).measurement.origin == first
    assert not (tmp_path / second.file).exists()


def test_session_attribution_preserves_changed_words(tmp_path: Path) -> None:
    """Attribution keeps the last zero's actual sign through reuse and reload."""
    job = make_job(tmp_path, fixture=_SIGNED_ZERO)
    plan = job.plan.model_copy(update={"policy": "attribution"})
    paths = dict(root=tmp_path, store=tmp_path, artifact=job.path, binary=job.binary)
    with d.session(reuse_workers=True):
        for expected in (0.0, -0.0, 0.0):
            ref = d.execute(plan, origin=d.new_origin("signed"), **paths)
            record = d.reload(plan, ref, **paths)
            raw = (
                tmp_path / d.receipt(ref, store=tmp_path).authorization.origin.file
            ).read_bytes()
            assert record.model_dump_json().encode() == raw
            for side in (record.measurement, record.verification):
                value = side.observations[-1].outcome.value
                assert value is not None and value.hex() == expected.hex()


@pytest.mark.parametrize("failure", ["crash", "replay", "timeout"])
def test_worker_failure_invalidates_session(tmp_path: Path, failure: str) -> None:
    """A worker may never serve another request after a failed reply."""
    from viper import _diagnostic_session as live  # noqa: PLC0415

    job = make_job(tmp_path)
    paths = {
        "root": tmp_path,
        "store": tmp_path,
        "artifact": job.path,
        "binary": job.binary,
    }
    origins = tuple(d.new_origin("run") for _ in range(3))
    with d.session(reuse_workers=True):
        ref = d.execute(job.plan, origin=origins[0], **paths)
        old = d.reload(job.plan, ref, **paths)
        state = live.current.get()
        assert state and state.workers
        children = tuple(state.workers._children)
        if failure == "crash":
            children[0].kill()
            children[0].wait(timeout=5)
        request = live._request

        def answer(child: Any, data: bytes) -> bytes:
            actual = request(child, data)
            if failure == "replay" and child is children[0]:
                return executions_json.dump_json((old.measurement,)) + b"\n"
            return actual

        with (
            patch.object(live, "_request", answer),
            patch.object(live, "_TIMEOUT", 0 if failure == "timeout" else 30),
        ):
            with pytest.raises(VerificationError):
                d.execute(job.plan, origin=origins[1], **paths)
        assert all(child.poll() is not None for child in children)
        with pytest.raises(VerificationError, match="closed"):
            d.execute(job.plan, origin=origins[2], **paths)
    assert not any((tmp_path / o.file).exists() for o in origins[1:])


def test_bitwise_session_anchor_on_reload(tmp_path: Path) -> None:
    """Recheck the first sweep after two matching substitutions and a new file hash."""
    job = make_job(tmp_path)
    paths = {
        "root": tmp_path,
        "store": tmp_path,
        "artifact": job.path,
        "binary": job.binary,
    }
    with d.session(reuse_workers=True):
        first, second = (
            d.execute(job.plan, origin=d.new_origin("saved"), **paths) for _ in range(2)
        )
    anchor = d.receipt(first, store=tmp_path).bitwise_anchor
    assert anchor and anchor == d.receipt(second, store=tmp_path).bitwise_anchor
    saved = d.ArtifactRef.model_validate_json(second.model_dump_json())
    record = d.reload(job.plan, saved, **paths)
    edits = {}
    for name, side in (
        ("measurement", record.measurement),
        ("verification", record.verification),
    ):
        changed = side.observations[0].model_copy(
            update={"outcome": Outcome(value=-0.0)}
        )
        edits[name] = side.model_copy(
            update={"observations": (changed, *side.observations[1:])}
        )
    raw = record.model_copy(update=edits).model_dump_json().encode()
    proof = d.receipt(saved, store=tmp_path)
    (tmp_path / proof.authorization.origin.file).write_bytes(raw)
    forged = proof.model_copy(update={"record_sha256": hashlib.sha256(raw).hexdigest()})
    with (
        patch("viper._diagnostic_history.receipt", return_value=forged),
        pytest.raises(VerificationError, match="drift"),
    ):
        d.reload(job.plan, saved, **paths)


def test_session_signature_depends_on_declaration_and_source(tmp_path: Path) -> None:
    """Reparse changed inputs, and never carry an acceptance into another session."""
    from viper._verification import plan as checks  # noqa: PLC0415

    job = make_job(tmp_path)
    plan = job.plan
    with patch.object(
        checks, "verify_metric_signature", wraps=checks.verify_metric_signature
    ) as verify:
        with d.session():
            for _ in range(2):
                d._check_inputs(tmp_path, plan, job.binary)
            assert verify.call_count == 1
            shape = plan.metric.signature
            assert not isinstance(shape, str)
            edited = shape.model_copy(update={"names": ("right", "left")})
            metric = plan.metric.model_copy(update={"signature": edited})
            with pytest.raises(VerificationError, match="signature"):
                d._check_inputs(
                    tmp_path, plan.model_copy(update={"metric": metric}), job.binary
                )
            assert verify.call_count == 2
        with d.session():
            d._check_inputs(tmp_path, plan, job.binary)
            assert verify.call_count == 3
            (tmp_path / "workspace.py").write_text(FIXTURE + "# new bytes")
            with pytest.raises(VerificationError, match="changed implementation"):
                d._check_inputs(tmp_path, plan, job.binary)
