"""Restore verified input files where the stage can read them."""

from __future__ import annotations

import hashlib
import os
import shutil
from collections.abc import Generator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import copy_context
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import BinaryIO

import httpx

from .._artifact_selection import artifact_producer
from .._offload import current_session
from .._schema import ArtifactName, RelPath
from .._source import RunFetcher
from .._verification.storage import snapshot_artifact_files
from ..artifact_values import (
    Artifact,
    ArtifactPointer,
    ResolvedArtifact,
    ResolvedSingleFileArtifact,
    StageArtifactRef,
    _artifact_value,
    artifact_members,
    readable,
)
from ..benchmark import _SavedInput
from ..evidence import (
    VerificationError,
    VerificationPolicy,
    VerifiedArtifact,
    VerifiedProducerRun,
    VerifiedSnapshotFile,
)
from ..http import (
    BuiltinHttpImplementationSpec,
    HttpRetrievalError,
    ResolvedHttpRetrieval,
    _invoke_http,
    resolve_http,
)
from ..ids import InputName, RunId, StageId
from ..inputs import (
    ExternalInputRef,
    ResolvedExternalInputRef,
    ResolvedInputRef,
    ResolvedProducerInputRef,
)
from ..references import (
    BenchmarkFile,
    GitFileRef,
    ResolvedFileRef,
    RunFile,
    SnapshotFileRef,
    StageResultRef,
    resolve_snapshot_file_ref,
)
from ..repository import resolve_root
from ..reuse import (
    ReuseInputIdentity,
    artifact_input_identity,
    member_input_identity,
)
from ..serialization import parse_yaml_bytes, replace_synchronized
from ..stages import (
    ComputationApplication,
    DownloadApplication,
    DownloadResult,
    StageApplication,
    StageResult,
)
from ..storage import ArtifactStore, snapshot_file, workflow
from ..verification import (
    bind_producer,
    select_artifact_in_run,
    verify_pointer_producer,
    verify_producer_artifact,
    verify_snapshot_artifact,
)
from ..workspace import (
    AttemptWorkspace,
    captured_input_path,
    captured_input_snapshot_path,
    stored_input_path,
)
from .errors import RunError


def _write_materialized_file(
    root: Path,
    relative_path: str,
    verified_file: VerifiedSnapshotFile,
) -> None:
    """Write a verified input using a streamed path-backed copy."""
    target = (root / relative_path).resolve()
    if not target.is_relative_to(root):
        raise RunError("materialized input escapes the repository root")
    if target.exists():
        if not target.is_file():
            raise RunError("materialized input path contains different bytes")
        with target.open("rb") as stream:
            target_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
        if (
            target.stat().st_size != verified_file.reference.bytes
            or target_sha256 != verified_file.reference.sha256
        ):
            raise RunError("materialized input path contains different bytes")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    if verified_file.content is not None:
        target.write_bytes(verified_file.content)
    else:
        assert verified_file.local_path is not None
        try:
            os.link(verified_file.local_path, target)
        except OSError:
            shutil.copyfile(verified_file.local_path, target)
        mode = verified_file.local_path.stat().st_mode
        os.chmod(target, mode & ~0o222)


def materialize_verified_artifact(
    root: Path,
    target_path: str,
    artifact: VerifiedArtifact,
) -> Path:
    """Use an existing local artifact or assemble its required bundle layout."""
    store = ArtifactStore(root)
    session = current_session()
    if artifact.references:
        local_files = []
        for file, reference in zip(artifact.files, artifact.references, strict=True):
            if file.local_path is None:
                local_files.append(file)
            else:
                local = store.adopt_verified_reference(reference, file.local_path)
                local_files.append(replace(file, local_path=local))
        artifact = replace(artifact, files=tuple(local_files))

    direct: Path | None = None
    if artifact.artifact.kind == "file":
        direct = artifact.files[0].local_path
    elif artifact.files and all(file.local_path is not None for file in artifact.files):
        first = artifact.files[0].local_path
        assert first is not None
        relative = Path(artifact.artifact.members[0].relative_path)
        candidate = first.parents[len(relative.parts) - 1]
        if all(
            file.local_path == candidate / member.relative_path
            for member, file in zip(
                artifact.artifact.members, artifact.files, strict=True
            )
        ):
            direct = candidate
    if direct is not None and direct.is_relative_to(root):
        if session is not None:
            for file, reference in zip(
                artifact.files, artifact.references, strict=True
            ):
                assert file.local_path is not None
                session.hold(reference, store=store.store)
                session.record_path(reference, file.local_path, store=store.store)
        return direct

    if artifact.artifact.kind == "file":
        _write_materialized_file(root, target_path, artifact.files[0])
        paths = (root / target_path,)
    else:
        paths = tuple(
            root / target_path / member.relative_path
            for member in artifact.artifact.members
        )
        for path, file in zip(paths, artifact.files, strict=True):
            _write_materialized_file(root, path.relative_to(root).as_posix(), file)
    if session is not None:
        for path, reference in zip(paths, artifact.references, strict=True):
            if isinstance(reference.stored_at, GitFileRef):
                raise VerificationError("artifact does not have a stage snapshot")
            store.registry.record_materialization(
                reference,
                path,
                custody="cache",
            )
            session.hold(reference, store=store.store)
            session.record_path(reference, path, store=store.store)
    return root / target_path


def _bound_members(
    stage: StageResultRef, artifact: ResolvedArtifact, fetcher: RunFetcher
) -> dict[RelPath | None, ResolvedFileRef]:
    """Bind exact members from the sealed inventory metadata."""
    files = snapshot_artifact_files(stage, artifact, fetcher=fetcher)
    if not set(files).issubset(fetcher.snapshot_files(stage.snapshot)):
        raise VerificationError("artifact files differ from the snapshot inventory")
    return {
        name: resolve_snapshot_file_ref(stage.snapshot, file)
        for name, file in artifact_members(artifact).items()
    }


def resolve_inputs(
    root: Path,
    workspace: AttemptWorkspace,
    run_id: RunId,
    attempt_id: int,
    stage_id: StageId,
    stage: ComputationApplication,
    completed: Mapping[StageId, StageResultRef],
    completed_results: Mapping[StageId, StageResult],
    stage_specs: Mapping[StageId, StageApplication],
    fetcher: RunFetcher,
    policy: VerificationPolicy,
) -> tuple[
    dict[InputName, ResolvedInputRef],
    dict[str, Path],
    dict[InputName, SnapshotFileRef],
    dict[InputName, tuple[ResolvedFileRef, ...]],
    tuple[ReuseInputIdentity, ...],
]:
    """Bind exact input identities; materialize only when a path is required."""
    resolved: dict[InputName, ResolvedInputRef] = {}
    paths: dict[str, Path] = {}
    captured: dict[InputName, SnapshotFileRef] = {}
    produced: dict[InputName, tuple[ResolvedFileRef, ...]] = {}
    identities: list[ReuseInputIdentity] = []
    verified_runs: dict[RunFile, VerifiedProducerRun] = {}
    eager = stage.file_access == "declared"
    for name, input_ref in stage.inputs.items():
        if isinstance(input_ref, StageArtifactRef):
            producer = completed.get(input_ref.stage_id)
            if producer is None:
                raise RunError("future input producer has not completed")
            producer_result = completed_results.get(input_ref.stage_id)
            if producer_result is None:
                raise RunError("future input producer result is unavailable")
            resolved[name] = ResolvedProducerInputRef(
                producer=producer, name=input_ref.artifact_name
            )
            output_spec, artifact = bind_producer(
                producer,
                stage_specs[input_ref.stage_id],
                producer_result,
                input_ref.artifact_name,
            )
            materialized_path = output_spec.path
            data_role = output_spec.data_role
            verified = (
                verify_snapshot_artifact(
                    producer, artifact, data_role=data_role, fetcher=fetcher
                )
                if eager
                else None
            )
        elif isinstance(input_ref, ExternalInputRef):
            resolved_input, captured_path = capture_external_input(
                root,
                workspace,
                run_id=run_id,
                attempt_id=attempt_id,
                stage_id=stage_id,
                input_name=name,
                input_ref=input_ref,
            )
            resolved[name] = resolved_input
            paths[name] = captured_path
            captured[name] = resolved_input.file
            identities.append(
                member_input_identity(
                    name, input_ref.data_role, {None: resolved_input.file}
                )
            )
            continue
        else:
            resolved_pointer = input_ref.pointer
            pointer_raw = fetcher.read(resolved_pointer)
            pointer = ArtifactPointer.model_validate(parse_yaml_bytes(pointer_raw))
            verified_run = verified_runs.get(pointer.run)
            if verified_run is None:
                verified_run = verify_pointer_producer(
                    pointer,
                    policy=policy,
                    fetcher=fetcher,
                )
                verified_runs[pointer.run] = verified_run
            producer, verified = verify_producer_artifact(
                pointer,
                verified_run=verified_run,
                policy=policy,
                expected_data_role=input_ref.data_role,
                fetcher=fetcher,
            )
            materialized_path = stored_input_path(
                run_id=run_id,
                attempt_id=attempt_id,
                stage_id=stage_id,
                input_name=name,
                declared_path=input_ref.path,
            )
            resolved[name] = ResolvedProducerInputRef(
                producer=producer,
                name=pointer.artifact.artifact_name,
                pointer=resolved_pointer,
            )
            data_role = input_ref.data_role
            artifact = verified.artifact
        if verified is None:
            produced[name] = tuple(_bound_members(producer, artifact, fetcher).values())
        else:
            produced[name] = verified.references
            if eager:
                paths[name] = materialize_verified_artifact(
                    root, materialized_path, verified
                )
        identities.append(artifact_input_identity(name, data_role, artifact))
    return (
        resolved,
        paths,
        captured,
        produced,
        tuple(sorted(identities, key=lambda item: item.input_name)),
    )


def verify_captured_inputs(
    captured: Mapping[InputName, SnapshotFileRef],
    paths: Mapping[str, Path],
) -> None:
    """Require every captured local input to retain its pre-execution identity."""
    for input_name, reference in captured.items():
        try:
            raw = paths[input_name].read_bytes()
        except (KeyError, OSError) as exc:
            raise RunError(
                f"input.local.identity: captured input {input_name!r} is unavailable"
            ) from exc
        if snapshot_file(reference.path, raw) != reference:
            raise RunError(
                f"input.local.identity: captured input {input_name!r} changed"
            )


def retrieve_download_inputs(
    root: Path,
    workspace: AttemptWorkspace,
    stage_id: StageId,
    stage: DownloadApplication,
    established: DownloadResult | None = None,
) -> tuple[
    dict[InputName, ResolvedHttpRetrieval],
    dict[str, ResolvedArtifact],
    dict[str, Path],
]:
    """Retrieve each HTTP input and publish it as its same-named artifact."""
    try:
        implementation = resolve_http(root, stage.http)
    except (HttpRetrievalError, OSError) as exc:
        raise RunError("selected HTTP implementation failed identity checks") from exc

    def retrieve(
        input_name: InputName,
        *,
        transport: httpx.HTTPTransport | None = None,
    ) -> tuple[ResolvedHttpRetrieval, ResolvedSingleFileArtifact, Path]:
        """Retrieve one input through the same verification boundary."""
        request = stage.inputs[input_name]
        retrieval_workspace = workspace.resolve(
            f"stages/{stage_id}/retrievals/{input_name}"
        )
        retrieval_workspace.mkdir(parents=True, exist_ok=True)
        destination = retrieval_workspace / "body"
        started_at = datetime.now(UTC)
        try:
            result, identity = _invoke_http(
                root,
                implementation,
                request,
                stage.policy,
                retrieval_workspace,
                destination,
                transport=transport,
            )
        except (HttpRetrievalError, OSError) as exc:
            raise RunError(f"HTTP input {input_name!r} failed retrieval") from exc
        completed_at = datetime.now(UTC)
        declaration = stage.outputs[input_name]
        if declaration.kind != "file":
            raise RunError("download artifact must be a single file")
        body = SnapshotFileRef(
            path=declaration.path,
            sha256=identity.sha256,
            bytes=identity.bytes,
        )
        if established is not None and body != established.retrievals[input_name].body:
            raise RunError(f"HTTP input {input_name!r} differs from sealed acquisition")
        retrieval = ResolvedHttpRetrieval(
            input_name=input_name,
            request=request,
            http=implementation,
            response=result.response,
            body=body,
            started_at=started_at,
            completed_at=completed_at,
        )
        artifact = ResolvedSingleFileArtifact(
            relative_path=declaration.relative_path,
            file=body,
        )
        return retrieval, artifact, result.body

    if (
        isinstance(stage.http, BuiltinHttpImplementationSpec)
        and stage.http.id == "httpx"
        and len(stage.inputs) > 1
    ):
        workers = min(12, len(stage.inputs))
        with (
            httpx.HTTPTransport(
                trust_env=False,
                limits=httpx.Limits(
                    max_connections=workers, max_keepalive_connections=workers
                ),
            ) as transport,
            ThreadPoolExecutor(max_workers=workers) as executor,
        ):
            futures = [
                executor.submit(copy_context().run, retrieve, name, transport=transport)
                for name in stage.inputs
            ]
            results = [future.result() for future in futures]
    else:
        results = list(map(retrieve, stage.inputs))
    return (
        {retrieval.input_name: retrieval for retrieval, _, _ in results},
        {retrieval.input_name: artifact for retrieval, artifact, _ in results},
        {retrieval.input_name: path for retrieval, _, path in results},
    )


def capture_external_input(
    root: Path,
    workspace: AttemptWorkspace,
    *,
    run_id: RunId,
    attempt_id: int,
    stage_id: StageId,
    input_name: InputName,
    input_ref: ExternalInputRef,
) -> tuple[ResolvedExternalInputRef, Path]:
    """Copy one validated local source into attempt-owned custody."""
    declared_source = root / input_ref.source
    if declared_source.is_symlink():
        raise RunError("input.local.capture: source must not be a symbolic link")
    try:
        source = declared_source.resolve(strict=True)
    except OSError as exc:
        raise RunError("input.local.capture: source is unavailable") from exc
    if not source.is_relative_to(root) or not source.is_file():
        raise RunError("input.local.capture: source must be a repository file")
    raw = source.read_bytes()
    captured_path = captured_input_path(
        run_id=run_id,
        attempt_id=attempt_id,
        stage_id=stage_id,
        input_name=input_name,
        source_path=input_ref.source,
    )
    target = root / captured_path
    if not target.resolve().is_relative_to(workspace.inputs.resolve()):
        raise RunError(
            "input.local.capture: captured path escapes the attempt workspace"
        )
    replace_synchronized(target, raw)
    snapshot_path = captured_input_snapshot_path(
        stage_id=stage_id,
        input_name=input_name,
        source_path=input_ref.source,
    )
    reference = snapshot_file(snapshot_path, raw)
    return (
        ResolvedExternalInputRef(
            source=input_ref.source,
            file=reference,
            data_role=input_ref.data_role,
        ),
        target,
    )


def bind_members(
    repository_root: Path | None,
    reference: RunFile,
    selection: StageArtifactRef | ArtifactName | None,
    benchmark_result: BenchmarkFile | None,
    trusted_source_repositories: frozenset[str],
) -> tuple[Path, str, dict[RelPath | None, ResolvedFileRef], _SavedInput, RunId]:
    """Bind the exact producer and inventory before opening selected files."""
    owner = current_session()
    root = (
        owner.root
        if repository_root is None and owner is not None
        else resolve_root(require_git=False)
        if repository_root is None
        else repository_root.resolve(strict=True)
    )
    with workflow(root):
        fetcher, policy, pointer, producer = artifact_producer(
            root, reference, selection, benchmark_result, trusted_source_repositories
        )
        with fetcher:
            _, stage, _, declaration, artifact = select_artifact_in_run(
                pointer, verified_run=producer, policy=policy, fetcher=fetcher
            )
            return (
                root,
                fetcher.source_repository,
                _bound_members(stage, artifact, fetcher),
                _SavedInput(
                    run=pointer.run,
                    artifact=pointer.artifact,
                    benchmark_result=pointer.benchmark_result,
                    path=f"inputs/{pointer.artifact.artifact_name}/{declaration.relative_path}",
                    data_role=declaration.data_role,
                ),
                producer.plan.run.run_id,
            )


@contextmanager
def _open_object(
    root: Path, repository: str, reference: ResolvedFileRef
) -> Generator[BinaryIO]:
    """Resolve and protect the exact file only for an opened object."""
    with (
        workflow(root),
        RunFetcher(root, ArtifactStore(root), repository) as fetcher,
        fetcher.open(reference) as stream,
    ):
        yield stream


def bind_artifact(
    repository_root: Path | None,
    reference: RunFile,
    selection: StageArtifactRef | ArtifactName | None,
    *,
    benchmark_result: BenchmarkFile | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> Artifact:
    """Bind one immutable file or bundle to lazy, path-free access."""
    root, repository, members, binding, run_id = bind_members(
        repository_root,
        reference,
        selection,
        benchmark_result,
        trusted_source_repositories,
    )
    value = readable(_artifact_value(members, partial(_open_object, root, repository)))
    return Artifact(binding, run_id, value)
