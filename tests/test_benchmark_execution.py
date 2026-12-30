"""Tests for benchmark execution models and the typed API operation."""

import hashlib
from contextlib import nullcontext
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Literal
from unittest.mock import Mock

import pytest
from pydantic import TypeAdapter, ValidationError

import viper.verification as verification
from tests.fixtures import http_policy, http_request, reproducibility
from tests.git_repository import run_git
from tests.test_storage import InMemoryViperCloudProvider
from tests.test_verification_acceptance import (
    POLICY,
    SOURCE_REPOSITORY,
    build_benchmark_fixture,
    build_complete_fixture,
    fetch_attempt,
    loader_ref,
    sha256,
    yaml_bytes,
)
from viper import benchmarks as selections
from viper._cloud import (
    GcsRepository,
    SnapshotInventory,
    SnapshotSources,
    canonical_json_bytes,
)
from viper._ontology import ArtifactRef
from viper._source import RunFetcher
from viper._tags import edit_tags
from viper._verification.metrics import (
    _BenchmarkMeasurement,
    benchmark_metric_results,
    benchmark_status,
    eval_metric_receipts,
)
from viper._verification.plan import (
    _verify_benchmark_numerics,
    verify_run_plan_relationships,
)
from viper._verification.storage import verify_resolved_file_bytes
from viper.api import (
    ViperError,
    catalog_rebuild,
)
from viper.api import execute_benchmark as execute_benchmark_application
from viper.artifact_values import StageArtifactRef
from viper.benchmark import (
    BenchmarkMetricResult,
    BenchmarkSpec,
    MetricCriterion,
)
from viper.catalog import (
    ArtifactQuery,
    BenchmarkQuery,
    Catalog,
    CatalogRunSource,
)
from viper.cloud import PublicationTarget, ViperCloud
from viper.evidence import (
    MetricVerificationReceipt,
    VerificationError,
    VerificationPolicy,
)
from viper.execution._benchmark import benchmark
from viper.execution.errors import BenchmarkExecutionError
from viper.execution.results import BenchmarkExecutionResult, ConfirmationRunResult
from viper.inputs import StoredInputRef
from viper.metrics import FloatComparator
from viper.outputs import OutputSpec
from viper.references import (
    BenchmarkFile,
    LocalStageResultSnapshotRef,
    PointerFile,
    ResolvedFileRef,
    StageResultSnapshotRef,
    StoredFile,
    is_local_file,
    snapshot_for,
)
from viper.roles import DataRole
from viper.runs import RunStageRef
from viper.runtime import JaxReproducibilitySpec, NumPyReproducibilitySpec
from viper.serialization import document_digest, parse_yaml_bytes, serialize_document
from viper.stages import DownloadApplication, EvalApplication
from viper.storage import ArtifactStore, ViperCloudDestination, snapshot_file


def _file(path: str) -> ResolvedFileRef:
    """Build one local file reference for a focused benchmark test."""
    return ResolvedFileRef(
        sha256="a" * 64,
        bytes=1,
        stored_at=StoredFile(
            snapshot=LocalStageResultSnapshotRef(
                workspace=Path("/workspace"), commit="b" * 64
            ),
            path=path,
        ),
    )


def _pointer(path: str) -> PointerFile:
    """Build one resolved benchmark-input pointer."""
    output_name = Path(path).name.removesuffix(".pointer.yaml")
    return PointerFile.at(
        sha256="a" * 64,
        bytes=1,
        stored_at=StoredFile(
            snapshot=LocalStageResultSnapshotRef(
                workspace=Path("/workspace"), commit="b" * 64
            ),
            path=f".viper/pointers/{'a' * 64}/benchmark/{output_name}.pointer.yaml",
        ),
    )


def _measurement(path: str, value: float) -> _BenchmarkMeasurement:
    """Keep the two benchmark sources distinguishable even when values agree."""
    return _BenchmarkMeasurement(
        verification=_file(path),
        citation=ArtifactRef(digest=hashlib.sha256(path.encode()).hexdigest()),
        value=value,
        comparator=FloatComparator(),
        passed=True,
    )


def test_benchmark_uses_the_independent_value_within_tolerance() -> None:
    """Keep the recomputed score when the workers agree within tolerance."""
    run, store, _ = build_complete_fixture()
    attempt = fetch_attempt(store, run.attempts[0])
    (reference,) = attempt.metric_verification_files
    receipt = MetricVerificationReceipt.model_validate(
        parse_yaml_bytes(store.fetch(reference.stored_at))
    )
    comparator = FloatComparator(mode="absolute", tolerance=0.01)
    value = receipt.production.value + 0.005
    updated = receipt.model_copy(
        update={
            "comparator": comparator,
            "recomputation": receipt.recomputation.model_copy(update={"value": value}),
        }
    )
    raw = yaml_bytes(updated)
    store.put(reference.stored_at, raw)
    verification = reference.model_copy(
        update={"sha256": sha256(raw), "bytes": len(raw)}
    )
    attempt = attempt.model_copy(update={"metric_verification_files": (verification,)})

    measurements = eval_metric_receipts(
        attempt, receipt.production.stage_id, reused=None, fetcher=store.fetch
    )

    assert measurements[receipt.production.metric_id] == _BenchmarkMeasurement(
        verification=verification,
        citation=receipt.citation,
        value=value,
        comparator=comparator,
        passed=True,
    )


def test_benchmark_records_metrics_before_criteria() -> None:
    """Record every metric while attaching a criterion only where declared."""
    benchmark = BenchmarkSpec(
        benchmark_id="holdout",
        eval_id="eval",
        test=_pointer("inputs/datasets/holdout/test.pointer.yaml"),
        splits={"split": _pointer("inputs/benchmarks/holdout/split.pointer.yaml")},
        metric_ids=("loss", "accuracy"),
        criteria=(
            MetricCriterion(metric_id="accuracy", comparison="ge", threshold=0.9),
        ),
    )
    candidate = {
        "loss": _measurement("candidate-loss.yaml", 0.2),
        "accuracy": _measurement("candidate-accuracy.yaml", 0.95),
    }
    confirmation = {
        "loss": _measurement("confirmation-loss.yaml", 0.2),
        "accuracy": _measurement("confirmation-accuracy.yaml", 0.95),
    }

    metrics = benchmark_metric_results(benchmark, candidate, confirmation)

    assert tuple(metric.metric_id for metric in metrics) == benchmark.metric_ids
    assert metrics[0].criterion is None
    assert metrics[1].criterion is not None
    assert metrics[1].meets_criterion
    for row in metrics:
        assert row.candidate_citation == candidate[row.metric_id].citation
        assert row.confirmation_citation == confirmation[row.metric_id].citation
        assert row.candidate_verification == candidate[row.metric_id].verification
        assert row.confirmation_verification == confirmation[row.metric_id].verification
    assert benchmark_status(benchmark, (), metrics) == "passed"


def test_benchmark_status_covers_verified_and_failed_results() -> None:
    """Separate criterion-free verification from threshold or parity failure."""
    test = _pointer("inputs/datasets/holdout/test.pointer.yaml")
    splits = {"split": _pointer("inputs/benchmarks/holdout/split.pointer.yaml")}
    verified = BenchmarkSpec(
        benchmark_id="holdout",
        eval_id="eval",
        test=test,
        splits=splits,
        metric_ids=("accuracy",),
    )
    files = {
        "accuracy": _measurement("accuracy.yaml", 0.95),
    }
    metrics = benchmark_metric_results(verified, files, files)
    assert benchmark_status(verified, (), metrics) == "verified"

    threshold = verified.model_copy(
        update={
            "criteria": (
                MetricCriterion(
                    metric_id="accuracy",
                    comparison="ge",
                    threshold=0.99,
                ),
            )
        }
    )
    failed_threshold = benchmark_metric_results(threshold, files, files)
    assert benchmark_status(threshold, (), failed_threshold) == "failed"

    mismatch = benchmark_metric_results(
        verified,
        files,
        {"accuracy": _measurement("confirmation.yaml", 0.94)},
    )
    assert (mismatch[0].candidate_value, mismatch[0].confirmation_value) == (0.95, 0.94)
    assert benchmark_status(verified, (), mismatch) == "failed"


def test_api_returns_the_verified_benchmark_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Return the result and canonical path produced by the benchmark executor."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n',
        encoding="utf-8",
    )
    run_git(tmp_path, "init")
    result, _, _ = build_benchmark_fixture(threshold=None)
    raw = serialize_document(result)
    result_path = tmp_path / "benchmark.result.yaml"
    execution_result = BenchmarkExecutionResult(
        record=result,
        reference=BenchmarkFile.at(
            sha256=hashlib.sha256(raw).hexdigest(),
            bytes=len(raw),
            stored_at=_file(result_path.name).stored_at,
        ),
        path=result_path,
    )
    assert execution_result.status == result.status
    assert execution_result.path == result_path
    monkeypatch.setattr(
        "viper.api.execute_benchmark_run",
        lambda *args, **kwargs: execution_result,
    )

    response = execute_benchmark_application(
        path=tmp_path / "resolved.yaml",
        root=tmp_path,
    )

    assert response.result == result
    assert response.result_path == result_path


def test_benchmark_alias_reaches_document_validation(tmp_path: Path) -> None:
    """Resolve a workspace ancestor alias before parsing the candidate."""
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    run_git(root, "init")
    (root / "resolved.yaml").write_text("{}")
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    with pytest.raises(ViperError) as rejected:
        execute_benchmark_application(path=alias / "resolved.yaml")
    assert isinstance(rejected.value.__cause__, ValidationError)


def test_benchmark_reuses_verified_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recover an indexed benchmark and reject changed source evidence."""
    fixture, candidate, store = build_benchmark_fixture()
    confirmation = fetch_attempt(store, fixture.confirmation)
    candidate_path = tmp_path / fixture.run.stored_at.path
    candidate_path.parent.mkdir(parents=True)
    candidate_path.write_bytes(store.fetch(fixture.run.stored_at))
    benchmark_path = tmp_path / fixture.benchmark.stored_at.path
    benchmark_path.parent.mkdir(parents=True)
    benchmark_path.write_bytes(store.fetch(fixture.benchmark.stored_at))
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )

    run_git(tmp_path, "init", "--quiet")
    run_git(tmp_path, "remote", "add", "origin", str(SOURCE_REPOSITORY))
    monkeypatch.setitem(
        benchmark.__globals__,
        "read_local_run_terminal",
        lambda root, path, *, fetcher=None: (fixture.run, candidate),
    )

    enroll = Mock(return_value=())
    monkeypatch.setitem(benchmark.__globals__, "enroll_run", enroll)

    def fetch(location):
        """Read newly published local records and immutable fixture records."""
        if is_local_file(location):
            return ArtifactStore(tmp_path).read(location)
        return store.fetch(location)

    store.registry_store = ArtifactStore(tmp_path)
    # The benchmark publishes local records, but the two attempts' artifact
    # files still live in the fixture store.
    monkeypatch.setattr(fetch, "path", store.path, raising=False)
    monkeypatch.setattr(fetch, "metric_records", store.metric_records, raising=False)
    monkeypatch.setattr(
        fetch, "list_snapshot_files", store.list_snapshot_files, raising=False
    )
    monkeypatch.setattr(
        fetch, "read_executable_source", store.read_executable_source, raising=False
    )
    monkeypatch.setattr(
        fetch,
        "read",
        lambda reference: verify_resolved_file_bytes(
            reference, fetch(reference.stored_at)
        ),
        raising=False,
    )
    monkeypatch.setitem(
        benchmark.__globals__, "RunFetcher", lambda *args, **kwargs: fetch
    )
    confirm = Mock(
        return_value=ConfirmationRunResult(
            attempt=confirmation,
            attempt_reference=fixture.confirmation,
            attempt_path=tmp_path / "attempt.yaml",
            journal_path=tmp_path / "journal.jsonl",
        )
    )
    monkeypatch.setitem(benchmark.__globals__, "execute_attempt", confirm)
    result = benchmark(tmp_path, candidate_path)
    assert result.status == "passed"
    assert result.record.run == fixture.run
    enroll.assert_called_once_with(
        tmp_path, fixture.run, trusted_source_repositories=frozenset()
    )
    indexed = Catalog(tmp_path).benchmarks().items
    assert len(indexed) == 1
    assert indexed[0].result == result.reference
    assert indexed[0].run == result.record.run
    assert confirm.call_count == 1
    assert (
        verification.verify_benchmark_result(
            result.record, policy=POLICY, fetcher=fetch
        ).result
        == result.record
    )

    assert result.path == candidate_path.with_name("benchmark.result.yaml")
    assert list((tmp_path / "benchmarks").rglob("*.yaml")) == [benchmark_path]

    # Re-open the real terminal and replay both attempts. Only the backing
    # document reader is synthetic, as in the execution above.
    run_git(
        tmp_path,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.org",
        "commit",
        "--allow-empty",
        "-m",
        "fixture",
    )
    with monkeypatch.context() as patch:
        patch.chdir(tmp_path)
        backend = ArtifactStore(tmp_path)
        patch.setattr(fetch, "store", backend, raising=False)
        patch.setattr(fetch, "snapshot_files", backend.snapshot_files, raising=False)
        reader = Mock(side_effect=lambda *args, **kwargs: nullcontext(fetch))
        patch.setattr(selections, "RunFetcher", reader)
        denied = frozenset({"https://github.com/example/unapproved"})
        with pytest.raises(ValueError, match="approved sources"):
            selections.publish(result, trusted_source_repositories=denied)
        reader.assert_not_called()
        altered = result.model_copy(
            update={"record": result.record.model_copy(update={"status": "failed"})}
        )
        with pytest.raises(ValueError, match="substituted"):
            selections.publish(altered)
        published = selections.publish(result)
        assert reader.call_args.kwargs["local_source"] == tmp_path.resolve()
        (member,) = published.members
        assert member.sha256 == result.reference.sha256
        assert member.scores[0][:2] == (
            result.record.metrics[0].metric_id,
            result.record.metrics[0].candidate_value,
        )
        verified_run = verification.verify_benchmark_result(
            result.record, policy=POLICY, fetcher=fetch
        ).run
        definition = next(
            m
            for m in verified_run.plan.experiment.metrics
            if m.metric_id == member.scores[0][0]
        )
        assert (
            member.scores[0][2]
            == hashlib.sha256(canonical_json_bytes(definition)).hexdigest()
        )
        assert (
            selections.verify(
                published.id,
                trusted_source_repositories=frozenset({str(SOURCE_REPOSITORY)}),
            )
            == published
        )
        assert reader.call_args.kwargs["local_source"] is None
    recovered = benchmark(tmp_path, candidate_path)
    assert recovered.record == result.record
    assert recovered.reference == result.reference
    assert confirm.call_count == 1
    benchmark_raw = benchmark_path.read_bytes()
    benchmark_path.write_bytes(b"benchmark_id: changed\n")
    with pytest.raises((ValueError, BenchmarkExecutionError)):
        benchmark(tmp_path, candidate_path)
    benchmark_path.write_bytes(benchmark_raw)
    assert confirm.call_count == 1

    run_git(
        tmp_path, "remote", "set-url", "origin", "https://github.com/example/foreign"
    )
    with pytest.raises(BenchmarkExecutionError, match="Git origin differs"):
        benchmark(
            tmp_path,
            candidate_path,
            trusted_source_repositories=frozenset({str(SOURCE_REPOSITORY)}),
        )
    assert confirm.call_count == 1


def test_benchmark_public_verifier_rejects_changed_evidence() -> None:
    """Check every public call and reject later corruption or a changed policy."""
    result, _, store = build_benchmark_fixture()
    verification.verify_benchmark_result(result, policy=POLICY, fetcher=store.fetch)
    with pytest.raises(VerificationError):
        verification.verify_benchmark_result(
            result,
            policy=VerificationPolicy(trusted_source_repositories=frozenset()),
            fetcher=store.fetch,
        )
    store.put(result.run.stored_at, b"corrupt")
    with pytest.raises(VerificationError):
        verification.verify_benchmark_result(result, policy=POLICY, fetcher=store.fetch)


def test_benchmark_rejects_changed_confirmation_after_stage_verification() -> None:
    """Bind reused stage checks to the exact confirmation attempt read back."""
    result, candidate, store = build_benchmark_fixture()
    checked_run = verification.verify_run_result(
        candidate, policy=POLICY, fetcher=store.fetch
    )
    confirmation = fetch_attempt(store, result.confirmation)
    stages = verification.verify_attempt_stages(
        confirmation,
        checked_run.plan.run,
        checked_run.plan.stages,
        require_complete=True,
        plan_reference=checked_run.plan.reference,
        policy=POLICY,
        fetcher=store.fetch,
    )
    changed = confirmation.model_copy(
        update={"attempt_id": confirmation.attempt_id + 1}
    )
    with pytest.raises(VerificationError, match="verified confirmation differs"):
        verification.verify_benchmark_evidence(
            result,
            checked_run,
            policy=POLICY,
            fetcher=store.fetch,
            verified_confirmation=(changed, stages),
        )


@pytest.mark.parametrize("side", ("candidate", "confirmation"))
@pytest.mark.parametrize("change", ("failed", "comparator", "missing"))
def test_benchmark_metric_results_require_consistent_evidence(
    change: str,
    side: str,
) -> None:
    """Reject failed, incompatible, or missing evidence on either side."""
    spec = BenchmarkSpec(
        benchmark_id="holdout",
        eval_id="eval",
        test=_pointer("inputs/datasets/holdout/test.pointer.yaml"),
        splits={"split": _pointer("inputs/benchmarks/holdout/split.pointer.yaml")},
        metric_ids=("loss",),
    )
    candidate = {"loss": _measurement("candidate.yaml", 0.2)}
    confirmation = {"loss": _measurement("confirmation.yaml", 0.2)}
    changed = candidate if side == "candidate" else confirmation
    if change == "failed":
        changed["loss"] = replace(changed["loss"], passed=False)
    elif change == "comparator":
        changed["loss"] = replace(
            changed["loss"], comparator=FloatComparator(mode="absolute", tolerance=0.1)
        )
    else:
        del changed["loss"]

    with pytest.raises(VerificationError, match="benchmark.metrics"):
        benchmark_metric_results(spec, candidate, confirmation)


def test_benchmark_rejects_changed_metric_criterion() -> None:
    """Check threshold outcomes rather than trusting the assembled result."""
    result, _, store = build_benchmark_fixture()
    metric = result.metrics[0]
    assert metric.criterion is not None
    changed = metric.model_copy(
        update={
            "criterion": metric.criterion.model_copy(
                update={"threshold": metric.criterion.threshold + 1}
            )
        }
    )
    with pytest.raises(VerificationError, match="metric result differs"):
        verification.verify_benchmark_result(
            result.model_copy(update={"metrics": (changed,)}),
            policy=POLICY,
            fetcher=store.fetch,
        )


@pytest.mark.parametrize("changed", [False, True])
def test_benchmark_rejects_unsealed_external_input(changed: bool) -> None:
    """Even equal independently captured bytes are not pre-established identities."""
    result, _, store = build_benchmark_fixture(
        external_training=b"original",
        confirmation_training=b"changed!" if changed else b"original",
    )
    with pytest.raises(VerificationError, match="requires immutable input identities"):
        verification.verify_benchmark_result(result, policy=POLICY, fetcher=store.fetch)


@pytest.mark.parametrize(
    "pin_sha,pin_size", [(True, True), (True, False), (False, True), (False, False)]
)
def test_benchmark_rejects_live_download_even_when_pinned(
    pin_sha: bool, pin_size: bool
) -> None:
    """Only a previously identified HTTP body can enter a benchmark plan."""
    _, candidate, store = build_benchmark_fixture()
    plan = verification.verify_run_result(
        candidate, policy=POLICY, fetcher=store.fetch
    ).plan
    root = plan.run.stages[0].spec.rsplit("/stages/", 1)[0]
    request = http_request()
    selected = DownloadApplication(
        inputs={
            "dataset": request.model_copy(
                update={
                    "expected_body_sha256": request.expected_body_sha256
                    if pin_sha
                    else None,
                    "expected_body_bytes": request.expected_body_bytes
                    if pin_size
                    else None,
                }
            )
        },
        policy=http_policy(),
        outputs={
            "dataset": OutputSpec(
                kind="file",
                path=f"{root}/artifacts/acquire/dataset/data.bin",
                relative_path="data.bin",
                loader=loader_ref("bytes_file"),
                data_role=DataRole.TRAIN,
            )
        },
    )
    raw = serialize_document(selected)
    ref = RunStageRef(
        stage_id="acquire",
        spec=f"{root}/stages/acquire/spec.yaml",
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
    )
    run = plan.run.model_copy(update={"stages": (ref, *plan.run.stages)})
    stages = {
        "acquire": selected,
        **plan.stages,
        "build": plan.stages["build"].model_copy(
            update={
                "inputs": {
                    "dataset": StageArtifactRef(
                        stage_id="acquire", artifact_name="dataset"
                    )
                }
            }
        ),
    }
    with pytest.raises(VerificationError, match="cannot perform live downloads"):
        verify_run_plan_relationships(
            run, plan.experiment, plan.variant, plan.benchmark, stages
        )


def test_benchmark_numerical_controls_are_not_preset_labels() -> None:
    """Custom configurations qualify on enforced numerical controls."""
    torch = reproducibility()
    for settings in (
        torch,
        NumPyReproducibilitySpec(framework="numpy"),
        JaxReproducibilitySpec(),
    ):
        _verify_benchmark_numerics(settings, cuda=False)
    _verify_benchmark_numerics(torch, cuda=True)
    _verify_benchmark_numerics(JaxReproducibilitySpec(enable_x64=True), cuda=True)
    for settings in (torch, NumPyReproducibilitySpec(framework="numpy")):
        mixed = settings.model_copy(update={"jax_keys": {"training": "threefry2x32"}})
        with pytest.raises(VerificationError, match="JAX keys require the JAX runtime"):
            _verify_benchmark_numerics(mixed, cuda=False)
    with pytest.raises(VerificationError, match="JAX keys require the JAX runtime"):
        _verify_benchmark_numerics(
            torch.model_copy(update={"jax_keys": {"training": "threefry2x32"}}),
            cuda=True,
        )
    for settings in (
        torch.model_copy(
            update={
                "determinism": torch.determinism.model_copy(
                    update={"deterministic_warn_only": True}
                )
            }
        ),
        torch.model_copy(
            update={
                "determinism": torch.determinism.model_copy(
                    update={"deterministic_algorithms": False}
                )
            }
        ),
        NumPyReproducibilitySpec(framework="numpy", threads=2),
        JaxReproducibilitySpec(deterministic_algorithms=False),
    ):
        with pytest.raises(VerificationError, match="deterministic numerical settings"):
            _verify_benchmark_numerics(settings, cuda=False)


@pytest.mark.parametrize("name", ["test", "test_split"])
def test_benchmark_plan_requires_exact_resolved_pointer(name: str) -> None:
    """Reject a different digest at the declared benchmark pointer location."""
    _, candidate, store = build_benchmark_fixture()
    plan = verification.verify_run_result(
        candidate, policy=POLICY, fetcher=store.fetch
    ).plan
    stage = plan.stages["evaluate"]
    assert isinstance(stage, EvalApplication)
    declared = stage.inputs[name]
    assert isinstance(declared, StoredInputRef)
    assert isinstance(declared.pointer, PointerFile)
    changed = declared.model_copy(
        update={"pointer": declared.pointer.model_copy(update={"sha256": "0" * 64})}
    )
    stages = {
        **plan.stages,
        "evaluate": stage.model_copy(
            update={"inputs": {**stage.inputs, name: changed}}
        ),
    }
    with pytest.raises(VerificationError, match="does not match the benchmark"):
        verify_run_plan_relationships(
            plan.run, plan.experiment, plan.variant, plan.benchmark, stages
        )


def test_catalog_refresh_preserves_benchmark_and_run_occurrences(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Index the original run and its canonical benchmark result."""
    root = tmp_path.resolve()
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    run_git(root, "init")
    fixture, candidate, store = build_benchmark_fixture()
    raw = serialize_document(candidate)
    original = fixture.run.model_copy(
        update={"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
    )
    store.put(original.stored_at, raw)
    fixture = fixture.model_copy(update={"run": original})
    terminal = root / original.stored_at.path
    terminal.parent.mkdir(parents=True)
    terminal.write_bytes(raw)
    terminal.with_name("resolved.ref.yaml").write_bytes(serialize_document(original))
    benchmark = terminal.with_name("benchmark.result.yaml")
    benchmark_raw = serialize_document(fixture)
    benchmark.write_bytes(benchmark_raw)
    location = ArtifactStore(root).resolved_files(
        {benchmark.relative_to(root).as_posix(): benchmark_raw}
    )[0]
    reference = BenchmarkFile.at(
        stored_at=location.stored_at, sha256=location.sha256, bytes=location.bytes
    )
    request = dict(
        root=root,
        run_paths=(terminal,),
        benchmark_paths=(benchmark,),
        trusted_source_repositories=POLICY.trusted_source_repositories,
    )
    local = ArtifactStore(root)
    member = snapshot_file(terminal.relative_to(root).as_posix(), raw)
    source = TypeAdapter(StageResultSnapshotRef).validate_python(
        snapshot_for(original.stored_at)
    )
    local.registry.register_snapshot(
        SnapshotSources(
            inventory=SnapshotInventory(source=source, source_files=(member,))
        )
    )
    local.registry.record_materialization(member, terminal, custody="external")

    # The fixture supplies immutable remote records. The terminal lookup still
    # checks the actual registry and the registered exact local result bytes.
    reader = RunFetcher(root, local, str(SOURCE_REPOSITORY))

    def fetch(location):
        """Read local registered bytes or the fixture's immutable remote bytes."""
        if is_local_file(location):
            return local.read(location)
        return store.fetch(location)

    store.registry_store = local
    monkeypatch.setattr(
        RunFetcher, "metric_records", store.metric_records, raising=False
    )
    monkeypatch.setattr(RunFetcher, "__call__", lambda self, location: fetch(location))
    monkeypatch.setattr(
        reader,
        "read",
        lambda reference: verify_resolved_file_bytes(
            reference, fetch(reference.stored_at)
        ),
    )

    def materialize(reference: ResolvedFileRef) -> Path:
        """Materialize fixture evidence and verify its exact identity."""
        content = verify_resolved_file_bytes(reference, fetch(reference.stored_at))
        path = root / ".fixture-payloads" / reference.sha256
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(content)
        return path

    monkeypatch.setattr(
        RunFetcher,
        "read_executable_source",
        lambda self, location, policy: fetch(location),
    )
    monkeypatch.setattr(reader, "path", materialize)
    monkeypatch.setattr(reader, "list_snapshot_files", store.list_snapshot_files)
    refresh = catalog_rebuild(**request, fetcher=reader)
    assert (refresh.accepted, refresh.rejected) == (2, 0)
    index = Catalog(root)
    assert index.runs().items[0].run == original
    result = index.benchmarks().items[0]
    assert result.run == original and result.result == reference
    expected = index.artifacts(ArtifactQuery())
    assert expected.items
    (summary,) = index.results().items
    assert summary.run.run == original
    assert summary.outputs == expected.items
    assert summary.benchmarks == (result,)
    edit_tags(root, "create", "sweep", run_ids=(summary.run.run_id,))
    assert index.benchmarks(BenchmarkQuery(tags=("sweep",))).items == (result,)
    assert not index.benchmarks(BenchmarkQuery(tags=("missing",))).items

    # Rejected candidate rows may be replaced only as part of a committed write.
    verified = verification.verify_benchmark_result(
        fixture, policy=POLICY, fetcher=store.fetch
    )
    rejected = CatalogRunSource(
        reference=original,
        verified=replace(
            verified.run,
            result=verified.run.result.model_copy(
                update={
                    "completed_at": verified.run.result.completed_at
                    + timedelta(seconds=1)
                }
            ),
        ),
    )
    assert index.rebuild(runs=(rejected,)).rejected == 1
    before = index.path.read_bytes()
    with pytest.raises(ValueError, match="benchmark"):
        index.index_benchmark(
            reference.model_copy(update={"sha256": "f" * 64}),
            verified,
        )
    assert index.path.read_bytes() == before
    index.index_benchmark(reference, verified)
    assert index.runs().items[0].run == original
    assert index.benchmarks().items[0].result == reference

    # Exercise the same verified graph through the append-only discovery index.
    index.rebuild()
    provider = InMemoryViperCloudProvider(root)
    target = PublicationTarget(
        repository=GcsRepository(bucket=provider.bucket),
        destination=ViperCloudDestination(owner="owner", workspace="models"),
    )
    cloud = ViperCloud(root, target.repository, provider=provider)

    def publish_terminal(ref):
        """Add an immutable path entry to the cloud index."""
        key = f"paths/{ref.stored_at.path}/{document_digest(ref)}.json"
        provider.write_discovery(target.destination, key, canonical_json_bytes(ref))

    with monkeypatch.context() as patch:
        patch.setattr(
            ArtifactStore, "discovery_clients", lambda self: ((target, cloud),)
        )

        def fresh_reader(*args):
            """Supply a new reader for each sync."""
            selected = RunFetcher(root, local, str(SOURCE_REPOSITORY))
            patch.setattr(selected, "read", reader.read)
            patch.setattr(selected, "path", materialize)
            patch.setattr(selected, "list_snapshot_files", store.list_snapshot_files)
            return selected

        patch.setattr("viper.catalog.RunFetcher", fresh_reader)
        publish_terminal(reference)
        synced = index.pull(
            trusted_source_repositories=POLICY.trusted_source_repositories
        )
        assert synced.accepted == 2
        assert index.benchmarks().items[0].result == reference
        assert index.runs().items[0].run == original
        publish_terminal(original)
        assert (
            index.pull(
                trusted_source_repositories=POLICY.trusted_source_repositories
            ).accepted
            == 0
        )
        assert len(index.runs().items) == 1


def test_catalog_refresh_requires_registered_terminal_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject an unregistered terminal file without publishing an occurrence."""
    root = tmp_path.resolve()
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    run_git(root, "init")
    fixture, candidate, store = build_benchmark_fixture()
    terminal = root / fixture.run.stored_at.path
    terminal.parent.mkdir(parents=True)
    terminal.write_bytes(serialize_document(candidate))
    publish = Mock(
        side_effect=AssertionError("refresh must not publish terminal evidence")
    )
    monkeypatch.setattr(ArtifactStore, "resolved_files", publish)
    with pytest.raises(ViperError):
        catalog_rebuild(
            root=root,
            run_paths=(terminal,),
            trusted_source_repositories=POLICY.trusted_source_repositories,
            fetcher=store.fetch,
        )
    publish.assert_not_called()
    assert not Catalog(root).path.exists()


@pytest.mark.parametrize(
    "comparison,candidate,confirmation,expected",
    [
        ("ge", 3.0, 3.0, True),
        ("ge", 4.0, 3.0, True),
        ("ge", 4.0, 2.0, False),
        ("ge", 2.0, 4.0, False),
        ("le", 3.0, 3.0, True),
        ("le", 2.0, 3.0, True),
        ("le", 2.0, 4.0, False),
        ("le", 4.0, 2.0, False),
    ],
)
def test_threshold_uses_both_runs(
    comparison: Literal["ge", "le"],
    candidate: float,
    confirmation: float,
    expected: bool,
) -> None:
    """Exercise both inclusive bounds while separating parity and threshold checks."""
    first = _measurement("candidate.yaml", candidate)
    second = _measurement("confirmation.yaml", confirmation)

    def result(criterion_metric: str) -> BenchmarkMetricResult:
        return BenchmarkMetricResult(
            metric_id="score",
            candidate_citation=first.citation,
            confirmation_citation=second.citation,
            candidate_verification=first.verification,
            confirmation_verification=second.verification,
            candidate_value=candidate,
            confirmation_value=confirmation,
            matched=candidate == confirmation,
            criterion=MetricCriterion(
                metric_id=criterion_metric, comparison=comparison, threshold=3.0
            ),
        )

    assert result("score").meets_criterion == expected
    with pytest.raises(ValidationError, match="different metric"):
        result("other")
