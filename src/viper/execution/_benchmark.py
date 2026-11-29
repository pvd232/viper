"""Execute and publish one independent benchmark confirmation."""

from __future__ import annotations

import hashlib
import logging
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

from .._graph import enroll_run
from .._offload import PublicationSession
from .._source import RunFetcher, run_git
from .._verification.attempt import verify_attempt_stages
from .._verification.metrics import benchmark_status
from .._verification.paths import run_root
from .._verification.storage import RecordResolver, read_resolved_file
from ..benchmark import (
    BenchmarkResult,
    BenchmarkSpec,
)
from ..catalog import Catalog, CatalogBenchmarkSource
from ..evidence import VerificationPolicy
from ..references import (
    ResolvedBenchmarkResultRef,
    ResolvedBenchmarkSpecRef,
    storage_file,
)
from ..repository import resolve_path
from ..runs import RunAttempt, RunPlan, RunResult
from ..serialization import parse_yaml_bytes, serialize_document, write_synchronized
from ..storage import (
    LocalArtifactStore,
    bind_run_destination,
    load_storage_settings,
    publish_resolved_files,
    workflow,
)
from ..verification import (
    VerificationSession,
    benchmark_comparisons,
    verify_benchmark_evidence,
)
from ..workspace import RunWorkspaceLock, attempt_directories
from ._publication import persist_terminal_reference, terminal_reference_path
from ._restore import resolve_benchmark_reference, resolve_run_reference
from ._run import execute_benchmark_confirmation
from .errors import BenchmarkExecutionError
from .results import BenchmarkExecutionResult


def _benchmark_mirror_path(
    root: Path,
    benchmark: BenchmarkSpec,
    candidate_path: Path,
) -> Path:
    """Return the benchmark-indexed mirror path for one candidate run."""
    run_directory = candidate_path.parent.relative_to(root)
    parts = run_directory.parts
    if len(parts) != 5 or parts[0] != "experiments" or parts[2] != "runs":
        raise BenchmarkExecutionError("candidate run path is outside experiments")
    _, experiment_id, _, variant_id, run_id = parts
    return (
        root
        / "benchmarks"
        / benchmark.benchmark_id
        / "runs"
        / experiment_id
        / variant_id
        / run_id
        / "benchmark.result.yaml"
    )


def benchmark(
    repository_root: Path,
    resolved_run_path: Path,
    benchmark_spec_path: Path,
    *,
    timeout_seconds: float | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
    _session: PublicationSession | None = None,
) -> BenchmarkExecutionResult:
    """Execute, assemble, verify, and publish one benchmark confirmation."""
    root = repository_root.resolve()
    with workflow(root, session=_session) as publication, ExitStack() as ownership:
        selected = (
            resolved_run_path
            if resolved_run_path.is_absolute()
            else root / resolved_run_path
        )
        candidate_path = resolve_path(
            root, selected.relative_to(root).as_posix(), operation="write"
        )
        candidate_raw = candidate_path.read_bytes()
        candidate = RunResult.model_validate(parse_yaml_bytes(candidate_raw))
        run_spec_path = candidate_path.with_name("spec.yaml")
        source_repository = (
            run_git(root, "remote", "get-url", "origin").decode().strip()
        )
        fetcher = RunFetcher(root, LocalArtifactStore(root), source_repository)
        run = RunPlan.model_validate(parse_yaml_bytes(fetcher.read(candidate.spec)))
        if str(run.source.repository) != source_repository:
            raise BenchmarkExecutionError(
                "Git origin differs from candidate source repository"
            )
        expected_root = run_root(run)
        if (
            candidate_path != root / expected_root / "resolved.yaml"
            or candidate.spec.stored_at.path != f"{expected_root}/spec.yaml"
        ):
            raise BenchmarkExecutionError(
                "candidate run path differs from its frozen plan"
            )
        lock = ownership.enter_context(
            RunWorkspaceLock.for_run(root / ".viper/workspaces", run.run_id)
        )
        if candidate_path.read_bytes() != candidate_raw:
            raise BenchmarkExecutionError(
                "candidate changed before benchmark admission"
            )
        candidate_reference = resolve_run_reference(
            root, candidate_path, fetcher=fetcher
        )
        if read_resolved_file(candidate_reference, fetcher=fetcher) != candidate_raw:
            raise BenchmarkExecutionError("stored candidate bytes differ")
        policy = VerificationPolicy(
            trusted_source_repositories=(
                frozenset({source_repository}) | trusted_source_repositories
            )
        )
        verification = VerificationSession(policy, RecordResolver(fetcher))
        verified_candidate = verification.verify_run(candidate)
        plan = verified_candidate.plan
        if candidate.status != "succeeded":
            raise BenchmarkExecutionError("benchmark requires a successful candidate")
        enroll_run(
            root,
            candidate_reference,
            trusted_source_repositories=trusted_source_repositories,
        )
        destination = bind_run_destination(
            root,
            plan.run.run_id,
            load_storage_settings(root).destination,
        )
        if plan.benchmark is None or plan.run.benchmark_id is None:
            raise BenchmarkExecutionError(
                "candidate run has no benchmark specification"
            )

        expected_benchmark_path = (
            root / f"benchmarks/{plan.benchmark.benchmark_id}.spec.yaml"
        )
        selected_benchmark_path = resolve_path(
            root,
            (
                benchmark_spec_path
                if benchmark_spec_path.is_absolute()
                else root / benchmark_spec_path
            )
            .relative_to(root)
            .as_posix(),
            operation="read",
        )
        if selected_benchmark_path != expected_benchmark_path:
            raise BenchmarkExecutionError("benchmark path differs from the frozen plan")
        benchmark_raw = selected_benchmark_path.read_bytes()
        benchmark = BenchmarkSpec.model_validate(parse_yaml_bytes(benchmark_raw))
        if benchmark != plan.benchmark:
            raise BenchmarkExecutionError(
                "benchmark document differs from the frozen plan"
            )
        benchmark_location = storage_file(
            candidate.spec.stored_at,
            f"benchmarks/{benchmark.benchmark_id}.spec.yaml",
        )
        if fetcher(benchmark_location) != benchmark_raw:
            raise BenchmarkExecutionError("benchmark bytes differ from the frozen plan")

        result_path = resolve_path(
            root, f"{expected_root}/benchmark.result.yaml", operation="write"
        )
        mirror_path = resolve_path(
            root,
            _benchmark_mirror_path(root, benchmark, candidate_path)
            .relative_to(root)
            .as_posix(),
            operation="write",
        )
        benchmark_reference = ResolvedBenchmarkSpecRef(
            sha256=hashlib.sha256(benchmark_raw).hexdigest(),
            bytes=len(benchmark_raw),
            stored_at=benchmark_location,
        )
        if result_path.exists():
            # A canonical result is the recovery authority. Verify both executions
            # before repairing its mirror or resuming publication.
            result_raw = result_path.read_bytes()
            result = BenchmarkResult.model_validate(parse_yaml_bytes(result_raw))
            if (
                result.run != candidate_reference
                or result.benchmark != benchmark_reference
                or serialize_document(result) != result_raw
            ):
                raise BenchmarkExecutionError("existing benchmark result differs")
            verified_benchmark = verify_benchmark_evidence(
                result,
                verified_candidate,
                policy=policy,
                fetcher=fetcher,
                session=verification,
            )
        else:
            if mirror_path.exists():
                raise BenchmarkExecutionError(
                    "benchmark mirror exists without canonical result"
                )
            for attempt_dir in attempt_directories(
                root / expected_root / "attempts", prefix=""
            ).values():
                saved = attempt_dir / "resolved.yaml"
                if saved.is_file():
                    attempt = RunAttempt.model_validate(
                        parse_yaml_bytes(saved.read_bytes())
                    )
                    if (
                        attempt.purpose == "benchmark_confirmation"
                        and attempt.status == "succeeded"
                    ):
                        raise BenchmarkExecutionError(
                            "saved confirmation requires exact result recovery"
                        )
            confirmation_result = execute_benchmark_confirmation(
                root,
                run_spec_path,
                plan=candidate.spec,
                _session=publication,
                _held_lock=lock,
                timeout_seconds=timeout_seconds,
                trusted_source_repositories=trusted_source_repositories,
            )
            confirmation = confirmation_result.attempt
            confirmation_stages = verify_attempt_stages(
                confirmation,
                plan.run,
                plan.stages,
                require_complete=True,
                plan_reference=plan.reference,
                policy=policy,
                fetcher=fetcher,
                records=verification.records,
            )
            artifacts, metrics = benchmark_comparisons(
                benchmark,
                verified_candidate,
                confirmation,
                confirmation_stages,
                session=verification,
            )
            result = BenchmarkResult(
                benchmark=benchmark_reference,
                run=candidate_reference,
                confirmation=confirmation_result.attempt_reference,
                artifacts=artifacts,
                metrics=metrics,
                status=benchmark_status(benchmark, artifacts, metrics),
                completed_at=datetime.now(UTC),
            )
            verified_benchmark = verify_benchmark_evidence(
                result,
                verified_candidate,
                policy=policy,
                fetcher=fetcher,
                verified_confirmation=(confirmation, confirmation_stages),
                session=verification,
            )
            result_raw = serialize_document(result)
        if candidate_path.read_bytes() != candidate_raw:
            raise BenchmarkExecutionError(
                "candidate changed during benchmark confirmation"
            )
        try:
            write_synchronized(result_path, result_raw)
            write_synchronized(mirror_path, result_raw)
        except FileExistsError as exc:
            raise BenchmarkExecutionError(
                "benchmark result already exists with different bytes"
            ) from exc
        result_relative_path = result_path.relative_to(root).as_posix()
        if terminal_reference_path(result_path).exists():
            reference = resolve_benchmark_reference(root, result_path, fetcher=fetcher)
        else:
            result_reference = publish_resolved_files(
                root,
                destination,
                {result_relative_path: result_raw},
            )[result_relative_path]
            reference = ResolvedBenchmarkResultRef(
                sha256=result_reference.sha256,
                bytes=result_reference.bytes,
                stored_at=result_reference.stored_at,
            )
            persist_terminal_reference(result_path, reference)
        publication.note_result(result.status != "failed")
        try:
            Catalog(root).register_benchmark(
                CatalogBenchmarkSource(reference=reference, verified=verified_benchmark)
            )
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "Benchmark catalog registration failed: %s. Preserve its result path.",
                exc,
            )
        return BenchmarkExecutionResult(
            publication_path=publication.operation_path,
            record=result,
            reference=reference,
            path=result_path,
        )
