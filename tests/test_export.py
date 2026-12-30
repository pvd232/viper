"""Test exporting completed runs and verifying their files offline."""

from __future__ import annotations

import hashlib
import inspect
import json
import shutil
from pathlib import Path

import pytest

from tests.git_repository import REPOSITORY, run_git
from tests.test_documentation_workflows import run_documented_script
from tests.test_run_execution import _freeze_retry_plan
from tests.test_storage import _git_origin
from tests.test_verification_acceptance import POLICY, build_complete_fixture
from viper import bundles, execution
from viper._source import RunFetcher
from viper.artifact_values import ArtifactPointer
from viper.config import Config, ConfigTypeRef
from viper.evidence import VerificationError, VerificationPolicy
from viper.execution import retry
from viper.execution._attempt import execute_attempt
from viper.execution._export import (
    _BundleFetcher,
    _entry,
    _RecordingFetcher,
    _source_key,
)
from viper.execution.errors import RunError, RunExportError
from viper.execution.results import RunBundleManifest
from viper.http import ExternalExecutableSpec
from viper.references import (
    GitFileRef,
    HuggingFaceStageResultSnapshotRef,
    LocalStageResultSnapshotRef,
    ResolvedFileRef,
    StorageRef,
)
from viper.serialization import parse_yaml_bytes
from viper.storage import ArtifactStore, workflow
from viper.verification import verify_run_result


def test_export_traversal_reads_benchmark_pointers_before_root_attempt() -> None:
    """Retain benchmark pointer dependencies even before evaluation is inspected."""
    resolved_run, store, _ = build_complete_fixture(benchmark_enabled=True)

    class RecordingPlanFetcher:
        """Record plan reads while serving one in-memory provenance fixture."""

        def __init__(self) -> None:
            self.paths: list[str] = []
            self.metric_records = store.metric_records

        def __call__(self, location: StorageRef) -> bytes:
            self.paths.append(location.path)
            return store.fetch(location)

        def path(self, reference: ResolvedFileRef) -> Path:
            """Record artifact retrieval through the simulated store ."""
            self.paths.append(reference.stored_at.path)
            return store.path(reference)

        def read_executable_source(
            self, location: GitFileRef, policy: VerificationPolicy
        ) -> bytes:
            """Read source through the fixture's simulated Git authority."""
            return store.read_executable_source(location, policy)

        def read_plan_source(self, location: GitFileRef) -> bytes:
            return self(location)

        def read_viper_source(self, reference: ConfigTypeRef) -> bytes:
            return (
                Path(inspect.getfile(Config)).resolve().parent / reference.path
            ).read_bytes()

        def list_snapshot_files(
            self,
            snapshot: HuggingFaceStageResultSnapshotRef | LocalStageResultSnapshotRef,
        ) -> tuple[str, ...]:
            return store.list_snapshot_files(snapshot)

    fetcher = RecordingPlanFetcher()
    verified = verify_run_result(resolved_run, policy=POLICY, fetcher=fetcher)
    assert verified.plan.benchmark is not None
    references = (
        verified.plan.benchmark.test,
        *verified.plan.benchmark.splits.values(),
    )
    pointer_paths = {reference.stored_at.path for reference in references}
    pointers = tuple(
        ArtifactPointer.model_validate(
            parse_yaml_bytes(store.fetch(reference.stored_at))
        )
        for reference in references
    )
    root_attempt_path = resolved_run.attempts[0].stored_at.path
    root_attempt_index = fetcher.paths.index(root_attempt_path)

    assert pointer_paths
    assert all(fetcher.paths.index(path) < root_attempt_index for path in pointer_paths)
    assert all(
        fetcher.paths.index(pointer.run.stored_at.path) < root_attempt_index
        for pointer in pointers
    )
    assert all(
        any(
            f"/artifacts/{pointer.artifact.stage_id}/"
            f"{pointer.artifact.artifact_name}/" in path
            for path in fetcher.paths[:root_attempt_index]
        )
        for pointer in pointers
    )


def test_bundle_loader_must_match_authoritative_git(
    tmp_path: Path, monkeypatch
) -> None:
    """A consistent bundle manifest cannot replace executable source from Git."""
    checkout = tmp_path / "source"
    path = "loader.py"
    original = b"def load(path): return path.read_bytes()\n"
    commit = _git_origin(
        checkout,
        {
            path: original,
            "viper.toml": (
                b'[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
            ),
        },
    )
    run_git(checkout, "remote", "add", "origin", REPOSITORY)
    location = GitFileRef(repository=REPOSITORY, commit=commit, path=path)
    policy = VerificationPolicy(frozenset({REPOSITORY}))
    bundle = tmp_path / "bundle"
    source = location.model_dump(mode="json")
    key = _source_key(source)
    relative = f"objects/{key[:2]}/{key}"
    file = bundle / relative
    file.parent.mkdir(parents=True)
    root_entry = _entry("root/resolved.yaml", {"kind": "root_run"}, b"run")

    def reader(raw, *, local_only=False):
        """Build a valid manifest for the supplied source bytes."""
        file.write_bytes(raw)
        manifest = RunBundleManifest(
            root_run=root_entry.path,
            entries=(_entry(relative, source, raw), root_entry),
        )
        return _BundleFetcher(bundle, manifest, checkout, local_only=local_only)

    assert reader(original).read_executable_source(location, policy) == original
    with pytest.raises(VerificationError, match="differs from Git"):
        reader(b"def load(path): return None\n").read_executable_source(
            location, policy
        )

    def absent(*args, **kwargs):
        """Keep the check entirely offline."""
        raise VerificationError("Git source unavailable")

    monkeypatch.setattr("viper.execution._export.fetch_git_file_bytes", absent)
    checkout.rename(tmp_path / "removed")
    with pytest.raises(VerificationError, match="pinned local Git history"):
        reader(original, local_only=True).read_executable_source(location, policy)
    with pytest.raises(VerificationError, match="Git source unavailable"):
        reader(original).read_executable_source(location, policy)


def test_export_keeps_artifacts_file_backed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Export and verify an artifact without requesting its complete bytes."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    build = execution.stage(root / frozen.run.stages[0].spec)
    digest = hashlib.sha256(b"features").hexdigest()

    original_read = RunFetcher.read

    def guarded_read(self: RunFetcher, reference: ResolvedFileRef) -> bytes:
        """Reject in-memory retrieval of the prepared artifact."""
        if reference.sha256 == digest:
            pytest.fail("export requested artifact bytes")
        return original_read(self, reference)

    monkeypatch.setattr(RunFetcher, "read", guarded_read)

    bundle = tmp_path / "bundle"
    exported = execution.export(build.path, bundle, root=root)

    manifest = RunBundleManifest.model_validate_json(
        exported.manifest_path.read_bytes()
    )
    entry = next(item for item in manifest.entries if item.sha256 == digest)
    artifact = bundle.resolve() / entry.path

    original_read_bytes = Path.read_bytes

    def guarded_read_bytes(self: Path) -> bytes:
        """Reject whole-file reads of the bundled artifact."""
        if self == artifact:
            pytest.fail("bundle verification requested artifact bytes")
        return original_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", guarded_read_bytes)

    original_digest = hashlib.file_digest
    artifact_hashes = 0

    def count_digest(stream, *args, **kwargs):
        """Count complete hashing passes over the prepared artifact."""
        nonlocal artifact_hashes
        result = original_digest(stream, *args, **kwargs)
        if result.hexdigest() == digest:
            artifact_hashes += 1
        return result

    monkeypatch.setattr(hashlib, "file_digest", count_digest)
    verified = bundles.verify(
        bundle,
        root=root,
        expected_manifest_sha256=exported.manifest_sha256,
    )
    assert verified.file_count == exported.file_count
    assert artifact_hashes == 1


def test_export_run_verifies_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify bundles with Git history after moving the producing workspace."""
    trusted_repositories = frozenset(
        {REPOSITORY, "https://example.test/extra-repository"}
    )

    def reject_external_fetch(*_args, **_kwargs):
        raise AssertionError("local run source was treated as external")

    monkeypatch.setattr(
        "viper._source.fetch_git_file_bytes",
        reject_external_fetch,
    )
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    with pytest.raises(RunError) as caught:
        execute_attempt(root, frozen.files[-1], plan=frozen.reference)
    failed = caught.value.result
    assert failed is not None

    failed_bundle = tmp_path / "failed-bundle"
    failed_export = execution.export(
        failed.path,
        failed_bundle,
        root=root,
        trusted_source_repositories=trusted_repositories,
    )
    first_duplicate = tmp_path / "failed-bundle-copy"
    execution.export(
        failed.path,
        first_duplicate,
        root=root,
        trusted_source_repositories=trusted_repositories,
    )
    assert (failed_bundle / "manifest.json").read_bytes() == (
        first_duplicate / "manifest.json"
    ).read_bytes()
    failed_manifest = json.loads((failed_bundle / "manifest.json").read_bytes())
    assert failed_manifest["snapshots"]
    assert all(item["members"] for item in failed_manifest["snapshots"])
    assert any(
        entry["source"].get("path") == "environment.yml"
        for entry in failed_manifest["entries"]
    )

    succeeded = retry(frozen.files[-1], root=root)
    succeeded_bundle = tmp_path / "succeeded-bundle"
    succeeded_export = execution.export(
        succeeded.path,
        succeeded_bundle,
        root=root,
        trusted_source_repositories=trusted_repositories,
    )
    checkout = tmp_path / "source-workspace-removed"
    root.rename(checkout)

    verified_failed = bundles.verify(
        failed_bundle,
        trusted_source_repositories=trusted_repositories,
        expected_manifest_sha256=failed_export.manifest_sha256,
        root=checkout,
    )
    verified_succeeded = bundles.verify(
        succeeded_bundle,
        trusted_source_repositories=trusted_repositories,
        expected_manifest_sha256=succeeded_export.manifest_sha256,
        root=checkout,
    )
    assert verified_failed.file_count > 1
    assert verified_succeeded.file_count >= verified_failed.file_count


def test_export_verifier_rejects_missing_or_changed_file(tmp_path: Path) -> None:
    """Reject absent and altered payloads without consulting their source store."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    with pytest.raises(RunError) as caught:
        execute_attempt(root, frozen.files[-1], plan=frozen.reference)
    failed = caught.value.result
    assert failed is not None
    bundle = tmp_path / "bundle"
    execution.export(
        failed.path,
        bundle,
        root=root,
        trusted_source_repositories=frozenset({REPOSITORY}),
    )
    payload = next(
        path
        for path in sorted(bundle.rglob("*"))
        if path.name != "manifest.json" and path.is_file()
    )
    raw = payload.read_bytes()
    payload.unlink()
    with pytest.raises(RunExportError, match="files differ"):
        bundles.verify(
            bundle,
            trusted_source_repositories=frozenset({REPOSITORY}),
        )
    payload.write_bytes(raw + b"changed")
    with pytest.raises(RunExportError, match="byte count differs"):
        bundles.verify(
            bundle,
            trusted_source_repositories=frozenset({REPOSITORY}),
        )


def test_export_verifier_checks_required_graph_with_extra_payloads(
    tmp_path: Path,
) -> None:
    """Reject invalid required evidence while allowing additional inert payloads."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    with pytest.raises(RunError) as caught:
        execute_attempt(root, frozen.files[-1], plan=frozen.reference)
    failed = caught.value.result
    assert failed is not None
    bundle = tmp_path / "bundle"
    execution.export(
        failed.path,
        bundle,
        root=root,
        trusted_source_repositories=frozenset({REPOSITORY}),
    )
    manifest_path = bundle / "manifest.json"
    original_manifest = manifest_path.read_bytes()
    manifest = json.loads(original_manifest)
    source_entry = next(
        entry
        for entry in manifest["entries"]
        if entry["source"].get("kind") == "viper_source"
    )
    source_path = bundle / source_entry["path"]
    original_source = source_path.read_bytes()
    changed_source = b"not the declared VIPER source\n"
    source_path.write_bytes(changed_source)
    source_entry["bytes"] = len(changed_source)
    source_entry["sha256"] = hashlib.sha256(changed_source).hexdigest()
    manifest_path.write_text(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n"
    )
    with pytest.raises(RunExportError, match="evidence graph is invalid"):
        bundles.verify(
            bundle,
            trusted_source_repositories=frozenset({REPOSITORY}),
            root=root,
        )

    source_path.write_bytes(original_source)
    manifest_path.write_bytes(original_manifest)
    manifest = json.loads(original_manifest)
    manifest["snapshots"][0]["members"] = []
    manifest_path.write_text(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n"
    )
    with pytest.raises(RunExportError, match="manifest is invalid"):
        bundles.verify(
            bundle,
            trusted_source_repositories=frozenset({REPOSITORY}),
            root=root,
        )

    manifest_path.write_bytes(original_manifest)
    manifest = json.loads(original_manifest)
    foreign_source = {
        "kind": "git",
        "repository": "https://attacker.invalid/repository",
        "commit": "a" * 40,
        "path": "foreign.bin",
    }
    foreign_source_raw = (
        json.dumps(foreign_source, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode()
    foreign_digest = hashlib.sha256(foreign_source_raw).hexdigest()
    foreign_path = f"objects/{foreign_digest[:2]}/{foreign_digest}"
    foreign_raw = b"foreign snapshot payload"
    foreign_target = bundle / foreign_path
    foreign_target.parent.mkdir(parents=True, exist_ok=True)
    foreign_target.write_bytes(foreign_raw)
    manifest["entries"].append(
        {
            "path": foreign_path,
            "bytes": len(foreign_raw),
            "sha256": hashlib.sha256(foreign_raw).hexdigest(),
            "source": foreign_source,
        }
    )
    manifest["entries"].sort(key=lambda entry: entry["path"])
    manifest["snapshots"][0]["members"].append(foreign_path)
    manifest["snapshots"][0]["members"].sort()
    manifest_path.write_text(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n"
    )
    with pytest.raises(RunExportError, match="evidence graph is invalid"):
        bundles.verify(
            bundle,
            trusted_source_repositories=frozenset({REPOSITORY}),
            root=root,
        )

    foreign_target.unlink()
    manifest_path.write_bytes(original_manifest)
    manifest = json.loads(original_manifest)
    orphan_source = {
        "kind": "executable",
        "command": "unused",
        "executable_id": "unused",
    }
    source_raw = (
        json.dumps(orphan_source, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode()
    source_digest = hashlib.sha256(source_raw).hexdigest()
    orphan_path = f"objects/{source_digest[:2]}/{source_digest}"
    orphan_raw = b"unused executable"
    target = bundle / orphan_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(orphan_raw)
    manifest["entries"].append(
        {
            "path": orphan_path,
            "bytes": len(orphan_raw),
            "sha256": hashlib.sha256(orphan_raw).hexdigest(),
            "source": orphan_source,
        }
    )
    manifest["entries"].sort(key=lambda entry: entry["path"])
    manifest_path.write_text(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n"
    )
    result = bundles.verify(
        bundle,
        trusted_source_repositories=frozenset({REPOSITORY}),
        root=root,
    )
    assert result.file_count == len(manifest["entries"])


def test_export_verifier_wraps_missing_manifest(tmp_path: Path) -> None:
    """Report an incomplete bundle through the public export error type."""
    bundle = tmp_path / "bundle"
    bundle.mkdir()

    with pytest.raises(RunExportError, match="manifest is unavailable"):
        bundles.verify(
            bundle,
            trusted_source_repositories=frozenset({REPOSITORY}),
        )


def test_export_retains_distinct_executable_versions(tmp_path: Path) -> None:
    """Keep two versions of one named executable as distinct bundle payloads."""
    first_raw = b"first executable"
    second_raw = b"second executable"
    first_path = tmp_path / "first"
    second_path = tmp_path / "second"
    first_path.write_bytes(first_raw)
    second_path.write_bytes(second_raw)
    recording = _RecordingFetcher(RunFetcher(tmp_path, ArtifactStore(tmp_path), ""))

    for path, raw in ((first_path, first_raw), (second_path, second_raw)):
        recording.read_external_executable(
            ExternalExecutableSpec(
                executable_id="transfer",
                command="transfer",
                sha256=hashlib.sha256(raw).hexdigest(),
                bytes=len(raw),
            ),
            path,
        )

    assert len(recording.payloads) == 2
    assert {raw for _, raw in recording.payloads.values()} == {first_raw, second_raw}


def test_metric_bundle_reconstructs_only_its_own_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify repeated native and checked occurrences without the source registry."""
    run_documented_script(
        tmp_path,
        "recorded",
        """
import numpy as np
from numpy.typing import NDArray
from viper import execution, metrics
from viper.authoring import stage, plan, input
from viper.config import BuildConfig
from viper.outputs import output
from viper.roles import DataRole
from viper.stages import build, StageContext
from examples.workflow_functions import load_text

@metrics.metric
def pair_score(x: NDArray[np.float32], y: NDArray[np.float32]):
    a,b=x.mean(axis=0), y.mean(axis=0)
    return {"dot": a @ b, "twice": (a @ b)*2}

@metrics.metric
def reading(value):
    return float(value)

@build(config=BuildConfig)
def calculate(context: StageContext[BuildConfig]) -> None:
    raw=context.input_file("source").read_bytes()
    rows=metrics.select_rows((raw[:4],raw[4:]),columns=("x",),
        selections={"x":(0,),"y":(1,)},source="source")
    result=context.metrics[pair_score].evaluate(**rows,step=3)
    assert result.exact("dot")==metrics.load(result.ref).exact("dot")==4
    for _ in range(2):
        context.metrics[reading].evaluate(1.5,step=3)
    context.outputs["score"].write_text(result.ref.model_dump_json())

selected=stage(calculate,stage_id="measure",file_access="declared",
    inputs=(input("source",path="source.bin",data_role=DataRole.TRAIN),),
    outputs={"score":output(relative_path="score.txt",
                           loader=load_text,data_role=DataRole.TRAIN)},
    computations=(metrics.measure(pair_score),metrics.measure(reading)))
""",
        """
from pathlib import Path
from viper.metrics import RecordedMetric,stage_recording
result=execution.run(plan(stage=selected))
assert result.status=="succeeded",str(result.latest_attempt)[-2000:]
for file in result.latest_attempt.measurement_files:
    row = RecordedMetric.model_validate_json(
        Path(file.stored_at.path).read_bytes().splitlines()[0])
    entry=stage_recording(row)
    if entry.metric_id=="pair_score":
        assert metrics.audit(entry.ref).fields.decision=="passed"
other=metrics.evaluate(reading,12.0)
Path("unrelated").write_text(other.ref.digest)
Path("terminal").write_text(str(result.path))
""",
        files={"source.bin": "\x00\x00\x00@" * 2},
    )
    root = tmp_path / "recorded"
    trusted = frozenset({"https://github.com/example/workspace"})
    bundle = tmp_path / "bundle"
    terminal = Path((root / "terminal").read_text())
    with monkeypatch.context() as local:
        local.chdir(root / "examples")
        exported = execution.export(terminal, bundle)
        with pytest.raises(VerificationError, match="approval|trusted|approved"):
            execution.export(
                terminal, tmp_path / "denied", trusted_source_repositories=frozenset()
            )
    manifest_path = bundle / "manifest.json"
    original = manifest_path.read_bytes()
    manifest = json.loads(original)
    entries = [
        e for e in manifest["entries"] if e["source"].get("kind") == "metric_evidence"
    ]
    assert len(entries) == 2
    refs = [d for entry in entries for d in entry["source"]["results"]]
    assert len(set(refs)) == len(refs) == 3
    assert (root / "unrelated").read_text() not in refs
    (certified,) = (e for e in entries if len(e["source"]["results"]) == 1)
    path = bundle / certified["path"]
    evidence = path.read_bytes()
    documents = evidence.splitlines()
    assert sum(json.loads(raw)[2] == "verification" for raw in documents) == 2

    def verify(checkout, expected=None):
        return bundles.verify(
            bundle,
            root=checkout,
            trusted_source_repositories=trusted,
            expected_manifest_sha256=expected,
        )

    # Remove the entry entirely while the source workspace still exists.
    # A missed bundle dependency must never fall through to the ambient database.
    path.unlink()
    manifest["entries"].remove(certified)
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(RunExportError, match="graph is invalid"):
        verify(root)
    path.write_bytes(evidence)
    manifest_path.write_bytes(original)

    # Only the authoritative Git history travels separately. No live registry.
    checkout = tmp_path / "git-only"
    shutil.copytree(root / ".git", checkout / ".git")
    shutil.copyfile(root / "viper.toml", checkout / "viper.toml")
    root.rename(tmp_path / "archived")

    def forbid_fetch(*args, **kwargs):
        raise AssertionError("offline verification accessed the network")

    monkeypatch.setattr("viper.execution._export.fetch_git_file_bytes", forbid_fetch)
    assert verify(checkout, exported.manifest_sha256).file_count == exported.file_count
    nested = checkout / "research"
    nested.mkdir()
    with monkeypatch.context() as local:
        local.chdir(nested)
        assert bundles.verify(bundle).file_count == exported.file_count
        with pytest.raises(RunExportError, match="graph is invalid"):
            bundles.verify(bundle, trusted_source_repositories=frozenset())
    run_git(
        checkout, "remote", "set-url", "origin", "https://github.com/example/foreign"
    )
    with pytest.raises(RunExportError, match="graph is invalid"):
        bundles.verify(bundle, root=checkout)
    run_git(checkout, "remote", "set-url", "origin", next(iter(trusted)))
    assert not (checkout / ".viper").exists()
    with workflow(checkout, destination="local"):
        assert bundles.verify(bundle).file_count == exported.file_count

    # Metric evidence is meaningful only for the cited original occurrences.
    extra = {
        "kind": "metric_evidence",
        "results": [(tmp_path / "archived" / "unrelated").read_text()],
    }
    key = _source_key(extra)
    relative = f"objects/{key[:2]}/{key}"
    orphan = bundle / relative
    orphan.parent.mkdir(exist_ok=True, parents=True)
    orphan.write_bytes(evidence)
    manifest = json.loads(original)
    manifest["entries"].append(
        _entry(relative, extra, evidence).model_dump(mode="json")
    )
    manifest["entries"].sort(key=lambda e: e["path"])
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(RunExportError, match="graph is invalid"):
        verify(checkout)
    orphan.unlink()

    # Remove a required dependency and rehash the untrusted manifest. The
    # evidence graph itself must reject the omission even in unpinned mode.
    changed = b"\n".join(documents[1:])
    path.write_bytes(changed)
    manifest = json.loads(original)
    item = next(e for e in manifest["entries"] if e["path"] == certified["path"])
    item.update(bytes=len(changed), sha256=hashlib.sha256(changed).hexdigest())
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(RunExportError, match="manifest SHA-256"):
        verify(checkout, exported.manifest_sha256)
    with pytest.raises(RunExportError, match="graph is invalid"):
        verify(checkout)
