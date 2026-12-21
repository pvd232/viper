"""Check what portable execution, authenticated loading and independent audits trust."""

import json
import multiprocessing
import os
import secrets
import shutil
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from tests import _sharing_cases
from tests import test_portable_plan as examples
from viper import _portable_execution, _portable_plan, diagnostics
from viper import _portable_scheduling as sc
from viper import _portable_sharing as cs
from viper.evidence import VerificationError
from viper.references import _FileIdentity

checker = examples.checker


def test_both_workers_wrong(
    tmp_path: Path, checker: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both workers agree on the next binary64 value above one third."""
    artifact = tmp_path / "bank.npz"
    plan = examples._example(checker, artifact)
    owner = diagnostics.new_origin("portable")
    run_worker = diagnostics._worker_bytes
    observed = []

    def corrupt_reply(job, *options: str) -> bytes:
        """Change only the result returned by each real child process."""
        reply = json.loads(run_worker(job, *options))
        assert reply["result"][0] == ["separation", examples.THIRD]
        reply["result"][0][1] += 1
        observed.append(reply["trace"]["purpose"])
        return json.dumps(reply).encode()

    # Both replies must fail verification before a record is published.
    with monkeypatch.context() as patch:
        patch.setattr(diagnostics, "_worker_bytes", corrupt_reply)
        with pytest.raises(VerificationError, match="result verification failed"):
            _portable_execution.execute(
                plan, artifact=artifact, checker=checker, origin=owner, store=tmp_path
            )

    assert sorted(observed) == ["measurement", "verification"]
    assert not (tmp_path / owner.file).exists()

    # Start from a valid publication under a fresh authorization.
    clean = diagnostics.new_origin("portable")
    ref = _portable_execution.execute(
        plan, artifact=artifact, checker=checker, origin=clean, store=tmp_path
    )
    path = tmp_path / clean.file
    record = json.loads(path.read_bytes())
    for purpose in ("measurement", "verification"):
        field = record[purpose]["result"][0]
        assert field == ["separation", examples.THIRD]
        field[1] += 1

    # Update the digest so the numerical check must detect the forgery.
    data = json.dumps(record).encode()
    path.write_bytes(data)
    forged = ref.model_copy(
        update={"record_sha256": _FileIdentity._from_bytes(data).sha256}
    )

    with ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        result = pool.submit(
            _portable_execution.audit,
            plan,
            forged,
            artifact=artifact,
            checker=checker,
            store=tmp_path,
        )
        with pytest.raises(VerificationError, match="result verification failed"):
            result.result(timeout=60)


def _publish(store: Path, checker: Path, trusted: Path):
    """Store the identity with the owning run while the verified reply is trusted."""
    artifact = store / "bank.npz"
    plan = examples._example(checker, artifact)
    reference = _portable_execution.execute(
        plan,
        artifact=artifact,
        checker=checker,
        origin=diagnostics.new_origin("portable"),
        store=store,
    )
    expected = _portable_execution.receipt_identity(reference)
    trusted.write_text(expected.model_dump_json())
    return plan, reference


@pytest.fixture(scope="module")
def publication(tmp_path_factory: pytest.TempPathFactory, checker: Path):
    """Terminate the publishing process before opening any of its results."""
    store = tmp_path_factory.mktemp("verified")
    trusted = tmp_path_factory.mktemp("owning-run") / "identity.json"
    with ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        plan, reference = pool.submit(_publish, store, checker, trusted).result(
            timeout=90
        )

    # The editable result directory never supplies the expected identity.
    expected = _FileIdentity.model_validate_json(trusted.read_bytes())
    return store, plan, reference, expected


@pytest.fixture
def saved(publication, tmp_path: Path):
    """Give each tampering test its own copy of the published files."""
    original, plan, reference, expected = publication
    shutil.copytree(original, tmp_path, dirs_exist_ok=True)
    return plan, reference, expected


def _ten_loads(plan, reference, expected, store: Path):
    """Prevent access to the original evidence and count all ten successful reads."""

    def forbidden(*args, **kwargs):
        """Fail on worker launch, source access or numerical replay."""
        raise AssertionError("ordinary load attempted to reproduce the metric")

    with pytest.MonkeyPatch.context() as guard:
        guard.setattr(diagnostics, "_worker_bytes", forbidden)
        guard.setattr(_portable_execution, "check_original", forbidden)
        guard.setattr(_portable_plan, "open_file", forbidden)
        guard.setattr(_portable_plan, "_run_checker", forbidden)
        guard.setattr(cs, "compute", forbidden)
        return [
            _portable_execution.load(
                plan, reference, expected=expected, store=store
            ).measurement.result
            for _ in range(10)
        ]


def test_rebuild_in_fresh_process(saved, tmp_path: Path, checker: Path) -> None:
    """Audit from the original artifact in a new interpreter and match a fast load."""
    plan, reference, expected = saved
    loaded = _portable_execution.load(
        plan, reference, expected=expected, store=tmp_path
    )
    with ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        audited = pool.submit(
            _portable_execution.audit,
            plan,
            reference,
            artifact=tmp_path / "bank.npz",
            checker=checker,
            store=tmp_path,
        ).result(timeout=60)

    assert audited == loaded
    assert audited.measurement.result == (
        ("separation", examples.THIRD),
        ("distance", 0x3FF0000000000000),
    )
    assert audited.measurement.input_uses() == audited.verification.input_uses()
    assert len(audited.measurement.input_uses()) == 16


def test_load_without_recomputation(saved, tmp_path: Path) -> None:
    """Ten charts reuse the same ordered bits after the producer file goes offline."""
    plan, reference, expected = saved
    (tmp_path / "bank.npz").unlink()
    with ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        results = pool.submit(_ten_loads, plan, reference, expected, tmp_path).result(
            timeout=60
        )
    assert (
        results
        == [(("separation", examples.THIRD), ("distance", 0x3FF0000000000000))] * 10
    )


def _replace_record(store, reference, record):
    """Let the attacker replace the file and update its editable digest."""
    data = json.dumps(record).encode()
    (store / reference.authorization.origin.file).write_bytes(data)
    return reference.model_copy(
        update={"record_sha256": _FileIdentity._from_bytes(data).sha256}
    )


def test_untrusted_receipt(saved, tmp_path: Path) -> None:
    """Reject changed bits even if both replies and a replacement digest agree."""
    plan, reference, expected = saved
    # Omitting the independently retained identity must fail even on valid data.
    load_without_identity: Any = _portable_execution.load
    with pytest.raises(TypeError, match="expected"):
        load_without_identity(plan, reference, store=tmp_path)

    path = tmp_path / reference.authorization.origin.file
    record = json.loads(path.read_bytes())
    for purpose in ("measurement", "verification"):
        record[purpose]["result"][0][1] += 1
    forged = _replace_record(tmp_path, reference, record)
    with pytest.raises(VerificationError, match="file changed"):
        _portable_execution.load(plan, reference, expected=expected, store=tmp_path)
    with pytest.raises(VerificationError, match="owning run"):
        _portable_execution.load(plan, forged, expected=expected, store=tmp_path)
    with pytest.raises(VerificationError, match="owning run"):
        _portable_execution.load(
            plan, forged, expected=_FileIdentity._from_bytes(b""), store=tmp_path
        )


def test_changed_inputs_require_audit(saved, tmp_path: Path, checker: Path) -> None:
    """A saved result describes its original input. An audit detects replacement."""
    plan, reference, expected = saved
    artifact = tmp_path / "bank.npz"
    data = artifact.read_bytes()
    artifact.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    result = _portable_execution.load(
        plan, reference, expected=expected, store=tmp_path
    )
    assert result.plan.source._identity() == _FileIdentity._from_bytes(data)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        _portable_execution.audit(
            plan, reference, artifact=artifact, checker=checker, store=tmp_path
        )


def test_stale_scope(saved, tmp_path: Path, checker: Path) -> None:
    """A different formula or execution cannot borrow the original publication."""
    plan, reference, expected = saved
    other = examples._example(checker, tmp_path / "other.npz", reverse=True)
    with pytest.raises(VerificationError, match="different portable plan"):
        _portable_execution.load(other, reference, expected=expected, store=tmp_path)
    authorization = reference.authorization
    path = tmp_path / authorization.origin.file
    original = path.read_bytes()
    for change in (
        {"execution": "0" * 32},
        {"purpose": "measurement"},
        {"authorization": "0" * 64},
    ):
        record = json.loads(original)
        record["verification"]["trace"].update(change)
        forged = _replace_record(tmp_path, reference, record)
        with pytest.raises(VerificationError, match="owning run"):
            _portable_execution.load(plan, forged, expected=expected, store=tmp_path)
        with pytest.raises(VerificationError, match="execution or owner"):
            _portable_execution.audit(
                plan,
                forged,
                artifact=tmp_path / "bank.npz",
                checker=checker,
                store=tmp_path,
            )

    path.write_bytes(original)
    path.with_name("authorization.json").write_bytes(b"{}")
    with pytest.raises(VerificationError, match="authorization"):
        _portable_execution.load(plan, reference, expected=expected, store=tmp_path)


def test_swapped_occurrences(saved, tmp_path: Path, checker: Path) -> None:
    """Rows 13 and 15 contain equal values but are distinct original occurrences."""
    plan, reference, expected = saved
    record = json.loads((tmp_path / reference.authorization.origin.file).read_bytes())
    for purpose in ("measurement", "verification"):
        worker = record[purpose]
        rows = next(n["rows"] for n in worker["trace"]["nodes"] if n["tag"] == "mean")
        assert [key for key, _ in rows[:2]] == [13, 15]
        rows[0], rows[1] = rows[1], rows[0]
        parsed = _portable_execution._Execution.model_validate_json(json.dumps(worker))
        worker["trace_sha256"] = _portable_execution.tracing.digest(
            parsed.trace, parsed.result
        )
    forged = _replace_record(tmp_path, reference, record)
    with pytest.raises(VerificationError, match="owning run"):
        _portable_execution.load(plan, forged, expected=expected, store=tmp_path)
    with pytest.raises(VerificationError, match="original rows"):
        _portable_execution.audit(
            plan,
            forged,
            artifact=tmp_path / "bank.npz",
            checker=checker,
            store=tmp_path,
        )


def _run_graph(request: cs.Request):
    """Build the graph in this process and observe both warm and evicted tiles."""
    schedule = sc.schedule(request)
    normal = sc.execute(request, schedule)
    evicted = sc.execute(request, schedule, flush_after=(0,))
    return os.getpid(), schedule, normal, evicted


def test_shared_worker_buffer(checker: Path) -> None:
    """Reject a measurement calculation returned as the verification calculation."""
    request = _sharing_cases.pair()
    assert request.calls[0].pin.checker == checker
    jobs = [
        replace(
            request,
            scope=cs.Scope(
                request.scope.owner,
                request.scope.workload,
                request.scope.authorization,
                purpose,
                secrets.token_hex(16),
            ),
        )
        for purpose in ("measurement", "verification")
    ]
    # A dedicated interpreter for each role prevents reuse of Python objects.
    context = multiprocessing.get_context("spawn")
    with (
        ProcessPoolExecutor(max_workers=1, mp_context=context) as measurement,
        ProcessPoolExecutor(max_workers=1, mp_context=context) as verification,
    ):
        first = measurement.submit(_run_graph, jobs[0])
        second = verification.submit(_run_graph, jobs[1])
        replies = [first.result(timeout=90), second.result(timeout=90)]
    assert len({os.getpid(), replies[0][0], replies[1][0]}) == 3

    for job, (_, schedule, normal, evicted) in zip(jobs, replies, strict=True):
        rebuilt = sc.schedule(job)
        assert cs.same(rebuilt, schedule)
        sc.check_replies(job, rebuilt, normal)
        sc.check_replies(job, rebuilt, evicted, flush_after=(0,))
        assert normal.fields == evicted.fields
        assert [value for _, value in normal.fields] == [3, 6]
        means = [
            i for i, node in enumerate(schedule.graph.nodes) if node.op.tag == "mean"
        ]
        assert len(means) == 1
        assert [a.tile for a in normal.attempts if a.node == means[0]] == [0]
        assert [a.tile for a in evicted.attempts if a.node == means[0]] == [0, 1]
        assert means[0] in evicted.evictions[0][1]

    # Both computations have the same numbers. Their field addresses differ.
    with pytest.raises(VerificationError, match="VR-TILE"):
        sc.check_replies(jobs[1], replies[1][1], replies[0][2])
