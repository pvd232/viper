"""Shared protocol objects used by independent test modules."""

from __future__ import annotations

import random
import sqlite3
from collections.abc import Callable, Generator, Mapping
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from hashlib import sha1, sha256
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any
from urllib.parse import unquote

from huggingface_hub.errors import HfHubHTTPError
from huggingface_hub.hf_api import RepoFile, RepoFolder
from huggingface_hub.utils import httpx as hub_http

from tests.git_repository import REPOSITORY
from viper import config, keys, ontology
from viper._cloud import (
    SnapshotCopy,
    ViperCloudDestination,
    ViperCloudProvider,
)
from viper._measurement import metric_evidence, metric_evidence_path, metric_snapshot
from viper._metric_signature import ArraySignature
from viper._verified_cache import VerifiedObjectCache
from viper.artifact_values import ResolvedSingleFileArtifact, StageArtifactRef
from viper.authoring import FrozenPlanFiles, _spec_path
from viper.benchmark import BenchmarkSpec
from viper.catalog import Catalog, CatalogArtifact, CatalogFile, CatalogRun
from viper.config import ConfigTypeRef
from viper.evidence import VerificationPolicy
from viper.execution._publication import terminal_record
from viper.execution.results import RunExecutionResult
from viper.experiments import ExperimentSpec, VariantSpec
from viper.http import (
    BuiltinHttpImplementationSpec,
    HttpRequestSpec,
    HttpRetrievalPolicy,
)
from viper.inputs import InputRef
from viper.metrics import FloatComparator, MetricDependency, MetricKind, MetricSpec
from viper.outputs import OutputSpec
from viper.randomness import (
    LegacyNumPyRNGState,
    MainProcessRNGState,
    PCG64GeneratorState,
    PythonRNGState,
)
from viper.references import (
    ArtifactRef,
    CallableRef,
    GcsStageResultSnapshotRef,
    GitFileRef,
    GitSource,
    HuggingFaceStageResultSnapshotRef,
    LocalStageResultSnapshotRef,
    PlanFile,
    ResolvedFileRef,
    RunFile,
    StageResultRef,
    StorageRef,
    StoredFile,
    snapshot_for,
)
from viper.resume import (
    DataLoaderConfiguration,
    DataLoaderResumeState,
    ResumeState,
)
from viper.retention import RetentionPreference
from viper.roles import DataRole
from viper.runs import AttemptFile, JournalFile, RunAttempt, RunPlan, RunStageRef
from viper.runtime import (
    GCEEnvSpec,
    GeneratorInitializationReceipt,
    LocalEnvSpec,
    ProcessStartupReceipt,
    ReproducibilitySpec,
    RuntimeControlsReceipt,
    process_environment,
)
from viper.runtime import (
    PythonEnvSpec as PythonEnvironmentSpec,
)
from viper.runtime import (
    observe_python_env as observe_python_environment,
)
from viper.serialization import document_digest, serialize_document, write_synchronized
from viper.stages import (
    ComputationApplication,
    DownloadApplication,
    StageFileAccessMode,
    StageImplementationRef,
    StageResult,
    _BuildOrDiagnosticApplication,
)
from viper.storage import ArtifactStore, snapshot_file

DEFAULT_ARTIFACT_LOADER_SOURCE = b"def load(path):\n    return path.read_bytes()\n"


def corrupt_cached_file(path: Path, raw: bytes) -> None:
    """Check cache protection before deliberately overwriting the same inode."""
    assert not path.stat().st_mode & 0o222
    path.chmod(0o600)
    path.write_bytes(raw)


class DocumentStore:
    """Store immutable test documents by their complete storage identity."""

    def __init__(self) -> None:
        """Initialize an empty in-memory document store."""
        self.documents: dict[tuple[str, str, str, str, str], bytes] = {}
        self.registry_store: ArtifactStore | None = None
        self._directory = TemporaryDirectory(prefix="viper-test-")

    @staticmethod
    def key(location: StorageRef) -> tuple[str, str, str, str, str]:
        """Return the immutable storage identity used as the document key."""
        snapshot = snapshot_for(location)
        if isinstance(snapshot, LocalStageResultSnapshotRef):
            return (
                snapshot.kind,
                snapshot.store,
                snapshot.commit,
                location.path,
                "",
            )
        if isinstance(snapshot, GcsStageResultSnapshotRef):
            return (
                snapshot.kind,
                f"{snapshot.owner}/{snapshot.workspace}",
                snapshot.revision,
                location.path,
                "",
            )
        return (
            snapshot.kind,
            str(snapshot.repository),
            snapshot.commit,
            location.path,
            getattr(snapshot, "repo_type", ""),
        )

    def put(self, location: StorageRef, raw: bytes) -> None:
        """Store exact bytes at one immutable location."""
        self.documents[self.key(location)] = raw

    @property
    def fetch(self) -> DocumentStore:
        """Expose both the file reader and the sealed metric evidence reader."""
        return self

    @contextmanager
    def metric_records(
        self, refs: tuple[ontology.ArtifactRef, ...], location: StoredFile
    ) -> Generator[ontology.Records]:
        """Recover the exact ordered evidence beside this measurement stream."""
        evidence = location.model_copy(
            update={"path": metric_evidence_path(location.path)}
        )
        raw = self.fetch(evidence)
        with closing(sqlite3.connect(":memory:")) as db:
            records = metric_snapshot(db, raw)
            if metric_evidence(records, refs) != raw:
                raise ontology.PublicationError(
                    "different metric evidence or publication order"
                )
            yield records
            if self.registry_store is not None:
                with self.registry_store.transaction(write=True) as destination:
                    destination.retain(db)

    def __call__(self, location: StorageRef) -> bytes:
        """Retrieve exact bytes from one immutable location."""
        return self.documents[self.key(location)]

    def path(self, reference: ResolvedFileRef) -> Path:
        """Materialize fixture bytes and record their identity ."""
        raw = self(reference.stored_at)
        path = Path(self._directory.name) / sha256(raw).hexdigest()
        if not path.exists():
            path.write_bytes(raw)
        return VerifiedObjectCache.verify_path(reference, path)

    def read_executable_source(
        self, location: GitFileRef, policy: VerificationPolicy
    ) -> bytes:
        """Model a trusted Git reader for synthetic fixture source files."""
        assert policy.permits_source(location.repository)
        return self.fetch(location)

    def list_snapshot_files(
        self,
        snapshot: HuggingFaceStageResultSnapshotRef | LocalStageResultSnapshotRef,
    ) -> tuple[str, ...]:
        """List every file stored in one simulated immutable snapshot."""
        if isinstance(snapshot, LocalStageResultSnapshotRef):
            prefix = (snapshot.kind, snapshot.store, snapshot.commit)
        else:
            prefix = (
                snapshot.kind,
                snapshot.repository,
                snapshot.commit,
            )
        return tuple(sorted(key[3] for key in self.documents if key[:3] == prefix))


class SyntheticSourceReader:
    """Supply test bytes in place of a real authenticated Git reader."""

    def __init__(self, read: Callable[[StorageRef], bytes]) -> None:
        """Bind the synthetic source fixture."""
        self.read_source = read

    def __call__(self, location: StorageRef) -> bytes:
        """Read fixture evidence."""
        return self.read_source(location)

    def read_executable_source(
        self, location: GitFileRef, policy: VerificationPolicy
    ) -> bytes:
        """Read from the simulated approved Git source."""
        assert policy.permits_source(location.repository)
        return self.read_source(location)


def hub_http_error(
    message: str, status: int, headers: dict[str, str] | None = None
) -> HfHubHTTPError:
    """Build an HTTP error using the installed Hub SDK's native response."""
    response = hub_http.Response(
        status,
        headers=headers,
        request=hub_http.Request("POST", "https://hub.test/commit"),
    )
    return HfHubHTTPError(message, response=response)


def python_environment() -> PythonEnvironmentSpec:
    """Capture the interpreter and installed distributions used by this test run."""
    return observe_python_environment()


def metric_signature(*names: str, keyword_only: tuple[str, ...] = ()) -> ArraySignature:
    """Freeze one ordinary, unannotated test function with required parameters."""
    return ArraySignature(
        version="metric/array/v1",
        names=(*names, *keyword_only),
        positional_only=0,
        keyword_only=keyword_only,
        optional=(),
        annotated=False,
    )


def metric_source(metric_id: str, kind: MetricKind) -> bytes:
    """Build one decorated metric implementation matched by metric_spec."""
    parameter = "predictions" if kind == "evaluation" else "values"
    return (
        "from viper.metrics import metric\n\n"
        f'@metric(metric_id="{metric_id}")\n'
        f"def compute({parameter}):\n"
        "    return 0.91\n"
    ).encode()


def config_type_ref(kind: str) -> ConfigTypeRef:
    """Build one exact synthetic config-type identity for model tests."""
    raw = config_type_source(kind)
    class_name = f"{kind.title()}Config"
    return ConfigTypeRef(
        owner="workspace",
        path=f"project/config/{kind}.py",
        symbol=class_name,
        sha256=sha256(raw).hexdigest(),
        bytes=len(raw),
    )


def config_type_source(kind: str) -> bytes:
    """Build the source bytes matched by ``config_type_ref``."""
    class_name = f"{kind.title()}Config"
    base_name = {
        "build": "BuildConfig",
        "embed": "EmbedConfig",
        "train": "TrainConfig",
        "evaluate": "EvalConfig",
        "eval": "EvalConfig",
        "metric": "MetricConfig",
        "http": "HttpConfig",
        "diagnostic": "DiagnosticConfig",
    }[kind]
    return (
        "from viper import config\n\n"
        f"class {class_name}(config.{base_name}):\n"
        f'    """Validate the {kind} config used by this fixture."""\n'
    ).encode()


def stage_implementation_ref(
    path: str,
    raw: bytes = b"# stage implementation\n",
    *,
    symbol: str = "run",
) -> StageImplementationRef:
    """Build one exact synthetic stage-callable identity for model tests."""
    return StageImplementationRef(
        path=path,
        symbol=symbol,
        sha256=sha256(raw).hexdigest(),
        bytes=len(raw),
    )


def build_application(
    stage_id: str,
    *,
    inputs: Mapping[str, InputRef] | None = None,
    outputs: tuple[str, ...] = ("data",),
    metric_ids: tuple[str, ...] = (),
    file_access: StageFileAccessMode = "declared",
    run_root: str = "experiments/example/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAV",
) -> ComputationApplication:
    """Build a validated file-producing stage for tests that do not train a model."""
    return _BuildOrDiagnosticApplication(
        kind="build",
        implementation=stage_implementation_ref(f"project/{stage_id}.py"),
        config_type=config_type_ref("build"),
        config=config.BuildConfig(),
        inputs=dict(inputs or {}),
        metric_ids=metric_ids,
        file_access=file_access,
        outputs={
            name: OutputSpec(
                path=f"{run_root}/artifacts/{stage_id}/{name}/{name}.bin",
                relative_path=f"{name}.bin",
                loader=None,
                data_role=DataRole.TRAIN,
            )
            for name in outputs
        },
    )


def artifact_loader_ref(
    path: str,
    raw: bytes = DEFAULT_ARTIFACT_LOADER_SOURCE,
    *,
    symbol: str = "load",
) -> CallableRef:
    """Build one exact synthetic artifact-loader identity for tests."""
    return CallableRef(
        path=path,
        symbol=symbol,
        sha256=sha256(raw).hexdigest(),
        bytes=len(raw),
    )


def http_request(
    *,
    url: str = "https://example.com/fixture.bin",
    body: bytes = b"fixture HTTP body",
    version: str = "v1",
) -> HttpRequestSpec:
    """Build one frozen request whose expected identity matches ``body``."""
    return HttpRequestSpec.model_validate(
        {
            "url": url,
            "version": version,
            "expected_body_sha256": sha256(body).hexdigest(),
            "expected_body_bytes": len(body),
        }
    )


def http_policy(
    *,
    hosts: frozenset[str] = frozenset({"example.com"}),
    ports: frozenset[int] = frozenset({443}),
) -> HttpRetrievalPolicy:
    """Build the bounded retrieval policy used by synthetic download stages."""
    return HttpRetrievalPolicy(
        allowed_schemes=frozenset({"http", "https"}),
        allowed_hosts=hosts,
        allowed_ports=ports,
        max_redirects=2,
        max_body_bytes=1024 * 1024,
        timeout_seconds=30,
    )


def builtin_http() -> BuiltinHttpImplementationSpec:
    """Select the HTTPX implementation for one synthetic download stage."""
    return BuiltinHttpImplementationSpec()


def reproducibility() -> ReproducibilitySpec:
    """Build the strict single-process CPU controls used by execution tests."""
    return ReproducibilitySpec.model_validate(
        {
            "determinism": {
                "deterministic_algorithms": True,
                "deterministic_warn_only": False,
                "cudnn_deterministic": True,
                "cudnn_benchmark": False,
                "cublas_workspace_config": ":4096:8",
            },
            "precision": {
                "float32_matmul_precision": "highest",
                "cudnn_allow_tf32": False,
                "autocast_dtype": None,
            },
            "parallelism": {
                "process_count": 1,
                "torch_intraop_threads": 1,
                "torch_interop_threads": 1,
                "dataloader": {
                    "workers": 0,
                    "prefetch_factor": None,
                    "persistent_workers": False,
                    "in_order": True,
                },
            },
            "numpy_randomness": {
                "generators": {"training": "PCG64"},
                "capture_legacy_global": True,
            },
        }
    )


def startup_receipt(run: RunPlan) -> ProcessStartupReceipt:
    """Build valid CPU startup evidence for one acceptance-stage execution."""
    settings = run.reproducibility
    assert isinstance(settings, ReproducibilitySpec)
    generators = [
        GeneratorInitializationReceipt(
            family="python",
            seed=run.seed,
            state_sha256="1" * 64,
        ),
        GeneratorInitializationReceipt(
            family="torch_cpu",
            seed=run.seed,
            state_sha256="2" * 64,
        ),
    ]
    generators.extend(
        GeneratorInitializationReceipt(
            family="numpy_generator",
            seed=run.seed,
            name=name,
            state_sha256="3" * 64,
        )
        for name in sorted(settings.numpy_randomness.generators)
    )
    if settings.numpy_randomness.capture_legacy_global:
        generators.append(
            GeneratorInitializationReceipt(
                family="numpy_legacy",
                seed=run.seed,
                state_sha256="4" * 64,
            )
        )
    return ProcessStartupReceipt(
        env=process_environment(
            run.seed,
            run.reproducibility,
            "cpu",
        ),
        observed_controls=RuntimeControlsReceipt(
            backend="cpu",
            deterministic_algorithms=settings.determinism.deterministic_algorithms,
            deterministic_warn_only=settings.determinism.deterministic_warn_only,
            cudnn_deterministic=settings.determinism.cudnn_deterministic,
            cudnn_benchmark=settings.determinism.cudnn_benchmark,
            cudnn_allow_tf32=settings.precision.cudnn_allow_tf32,
            float32_matmul_precision=settings.precision.float32_matmul_precision,
            torch_intraop_threads=settings.parallelism.torch_intraop_threads,
            torch_interop_threads=settings.parallelism.torch_interop_threads,
            autocast_enabled=settings.precision.autocast_dtype is not None,
            autocast_dtype=settings.precision.autocast_dtype,
        ),
        reproducibility=run.reproducibility,
        generators=tuple(generators),
    )


def verification_policy(*repositories: object) -> VerificationPolicy:
    """Trust project code from the named test repositories."""
    return VerificationPolicy(
        trusted_source_repositories=frozenset(str(value) for value in repositories)
    )


def metric_spec(
    metric_id: str,
    kind: MetricKind,
    data_role: DataRole = DataRole.TEST,
) -> MetricSpec:
    """Build one metric bound to an exact user-repository implementation path."""
    source = metric_source(metric_id, kind)
    implementation = CallableRef(
        path=f"project/metrics/{kind}/{metric_id}.py",
        symbol="compute",
        sha256=sha256(source).hexdigest(),
        bytes=len(source),
    )
    if kind == "evaluation":
        return MetricSpec(
            signature=metric_signature("predictions"),
            config_type=config.type_ref(config.MetricConfig),
            metric_id=metric_id,
            implementation=implementation,
            config=config.MetricConfig(),
            mode="stateless",
            dependencies=(
                MetricDependency(
                    source="artifact",
                    name="predictions",
                    data_role=data_role,
                ),
            ),
            comparator=FloatComparator(),
        )
    return MetricSpec(
        signature=metric_signature("values"),
        config_type=config.type_ref(config.MetricConfig),
        metric_id=metric_id,
        implementation=implementation,
        config=config.MetricConfig(),
        mode="stateless",
    )


def resume_state(
    *,
    workers: int = 0,
    prefetch_factor: int | None = None,
    persistent_workers: bool = False,
) -> ResumeState:
    """Build a valid serialized resume state for verifier tests."""
    return ResumeState(
        optimizer_state={"state": {}, "param_groups": []},
        main_process_rng=MainProcessRNGState(
            python=PythonRNGState(
                version=3,
                internal_state=random.Random(0).getstate()[1],
                gaussian_cache=None,
            ),
            numpy_generators={
                "training": PCG64GeneratorState(
                    state=1,
                    inc=1,
                    has_uint32=0,
                    uinteger=0,
                )
            },
            numpy_legacy=LegacyNumPyRNGState(
                keys=(0,) * 624,
                position=0,
                has_gaussian=0,
                cached_gaussian=0.0,
            ),
            torch_cpu=b"torch-cpu",
            torch_cuda=(),
        ),
        dataloader=DataLoaderResumeState(
            configuration=DataLoaderConfiguration(
                workers=workers,
                prefetch_factor=prefetch_factor,
                persistent_workers=persistent_workers,
                in_order=True,
            ),
            state_dict={"num_yielded": 10},
        ),
    )


class MemoryHub:
    """Keep complete Hugging Face commits for storage tests."""

    def __init__(self, cache: Path) -> None:
        """Start an empty repository and a separate download cache."""
        self.cache = cache
        self.token = None
        self.head: str = "0" * 40
        self.commits: dict[str, dict[str, bytes]] = {self.head: {}}
        self.messages: dict[str, str] = {}
        self.fail_after_commit = False

    def create_repo(self, **kwargs: Any) -> None:
        """Keep the already-created test repository."""

    def create_commit(self, *, operations: list[Any], **kwargs: Any) -> SimpleNamespace:
        """Apply all files together and optionally lose the response."""
        parent = kwargs.get("parent_commit")
        if parent is not None and parent != self.head:
            raise hub_http_error("parent changed", 412)
        files = dict(self.commits[self.head])
        for operation in operations:
            with operation.as_file() as source:
                files[operation.path_in_repo] = source.read()
        digest = sha1()
        digest.update(self.head.encode())
        for name, raw in sorted(files.items()):
            digest.update(name.encode())
            digest.update(sha256(raw).digest())
        self.head = digest.hexdigest()
        self.commits[self.head] = files
        self.messages[self.head] = kwargs.get("commit_message", "")
        if self.fail_after_commit:
            self.fail_after_commit = False
            raise ConnectionError("commit response lost")
        return SimpleNamespace(oid=self.head)

    def repo_info(self, *args: Any, **kwargs: Any) -> SimpleNamespace:
        """Return the current commit and repository privacy."""
        return SimpleNamespace(sha=self.head, private=True)

    def get_paths_info(
        self, repo_id: str, path: str, *, revision: str, **kwargs: Any
    ) -> list[RepoFile | RepoFolder]:
        """Look up a file or directory in the selected immutable commit."""
        files = self.commits[revision]
        if path in files:
            raw = files[path]
            return [RepoFile(path=path, size=len(raw), oid=sha1(raw).hexdigest())]
        if any(name.startswith(f"{path}/") for name in files):
            return [RepoFolder(path=path, oid="0" * 40)]
        return []

    def list_repo_tree(
        self,
        repo_id: str,
        *,
        path_in_repo: str,
        revision: str,
        recursive: bool,
        **kwargs: Any,
    ) -> list[RepoFile]:
        """Enumerate files at a pinned commit beneath a directory."""
        assert recursive
        return [
            RepoFile(path=path, size=len(raw), oid=sha1(raw).hexdigest())
            for path, raw in sorted(self.commits[revision].items())
            if path.startswith(f"{path_in_repo}/")
        ]

    def list_repo_commits(self, *args: Any, **kwargs: Any) -> list[SimpleNamespace]:
        """Return newest commits first for interrupted-write recovery."""
        return [
            SimpleNamespace(commit_id=commit, title=self.messages.get(commit, ""))
            for commit in reversed(self.commits)
        ]

    def download(self, location: Any) -> Path:
        """Write the exact committed file into the test download cache."""
        raw = self.commits[location.snapshot.commit][location.path]
        path = self.cache / location.snapshot.commit / location.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        return path

    def response(self, request: hub_http.Request) -> hub_http.Response:
        """Serve an exact commit through an in-memory HTTP connection."""
        _, selected = request.url.path.split("/resolve/", 1)
        commit, path = selected.split("/", 1)
        return hub_http.Response(200, content=self.commits[commit][path])


def hub_handler(api: MemoryHub, requests: list[str]) -> type[BaseHTTPRequestHandler]:
    """Serve committed files to the real Hub downloader in a child process."""

    class Handler(BaseHTTPRequestHandler):
        """Answer HEAD and GET requests for the additional repository."""

        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            """Keep test logs focused on failed assertions."""

        def do_HEAD(self) -> None:
            """Return the file identity required by the Hub downloader."""
            self.reply(False)

        def do_GET(self) -> None:
            """Return the exact file bytes from the requested commit."""
            self.reply(True)

        def reply(self, body: bool) -> None:
            """Return a file or an explicit missing-file response."""
            path = unquote(self.path.split("?", 1)[0])
            requests.append(path)
            try:
                prefix, selected = path.split("/resolve/", 1)
                if prefix != "/datasets/owner/additional":
                    raise KeyError(prefix)
                commit, name = selected.split("/", 1)
                raw = api.commits[commit][name]
            except (ValueError, KeyError):
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.send_header("X-Error-Code", "EntryNotFound")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("ETag", '"' + sha256(raw).hexdigest() + '"')
            self.send_header("X-Repo-Commit", commit)
            self.end_headers()
            if body:
                self.wfile.write(raw)

    return Handler


def discovered_copies(
    provider: ViperCloudProvider, destination: ViperCloudDestination
) -> tuple[SnapshotCopy, ...]:
    """Read the independently published copy records in a test workspace."""
    records = []
    for path in provider.iter_discovery(destination, "snapshots"):
        if "/copies/" not in path:
            continue
        raw = provider.read_discovery(destination, path)
        assert raw is not None
        copy = SnapshotCopy.model_validate_json(raw)
        assert (
            path == f"snapshots/{document_digest(copy.source)}/copies/"
            f"{document_digest(copy)}.json"
        )
        records.append(copy)
    return tuple(records)


RECOVERY_PROGRAM = '''"""Restore a test model from its additional cloud host."""
import json
import sys
from pathlib import Path

from viper._source import RunFetcher
from viper.execution import restore
from viper.references import RunFile, StoredFile
from viper.storage import import_publication_copies
from viper.artifact_values import StageArtifactRef

root = Path.cwd()
settings = json.loads(Path(sys.argv[1]).read_text())
original_client = RunFetcher._cloud_service


def allowed_client(self, reference):
    """Reject an attempted read from any original storage location."""
    snapshot = reference.snapshot if isinstance(reference, StoredFile) else reference
    if snapshot.kind != "huggingface" or snapshot.repository != "owner/additional":
        (root / "blocked.json").write_text(reference.model_dump_json())
        raise RuntimeError("original storage is blocked")
    return original_client(self, reference)


RunFetcher._cloud_service = allowed_client
output = root / "prediction.json"
if not output.exists():
    assert not (root / ".viper/cache").exists()
    assert not (root / "hf").exists()
    import_publication_copies(settings["copies"], root=root)
    restored = restore(
        RunFile.model_validate(settings["run"]), root=root,
        artifacts=(
            StageArtifactRef(stage_id="embed", artifact_name="embedding"),
        ),
        output=root / "model.json",
    )
    model = json.loads(restored.artifacts[0].files[0].path.read_text())
    result = {
        "inputs": settings["inputs"],
        "prediction": [model["weight"] * value for value in settings["inputs"]],
    }
    with output.open("x") as stream:
        json.dump(result, stream, sort_keys=True)
result = json.loads(output.read_text())
assert result["inputs"] == settings["inputs"]
assert result["prediction"] == settings["expected"], "prediction differs"
print(json.dumps(result, sort_keys=True))
'''


def write_spec_fixture(
    root: Path, document: ExperimentSpec | VariantSpec | BenchmarkSpec
) -> Path:
    """Write one manually constructed definition for protocol integration fixtures."""
    path = root / _spec_path(document)
    write_synchronized(path, serialize_document(document))
    return path


def catalog_artifact(
    root: Path,
    *,
    run_id: str = "01ARZ3NDEKTSV4RRFFQ69G5FAV",
    stage_id: str = "prepare",
    artifact_name: str = "atlas",
    preference: RetentionPreference = "inherit",
    missing: bool = False,
    completed_at: datetime = datetime(2026, 1, 1, tzinfo=UTC),
) -> CatalogArtifact:
    """Seed an indexed artifact with a tiny payload and real storage registration."""
    root.mkdir(parents=True, exist_ok=True)
    configuration = root / "viper.toml"
    if not configuration.exists():
        configuration.write_text(
            '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
        )
    store = ArtifactStore(root)
    path = f"artifacts/{stage_id}/{artifact_name}.bin"
    source = store.snapshot({path: f"{stage_id}.{artifact_name}\n".encode()})
    (member,) = store.snapshot_files(source)
    selection = StageArtifactRef(stage_id=stage_id, artifact_name=artifact_name)
    resolved = ResolvedSingleFileArtifact(relative_path=path, file=member)
    store.registry.register_artifact(source, selection, resolved)
    store.registry.set_retention(source, selection, preference)
    (reference,) = store.resolved_files(
        {f"runs/{run_id}/resolved.yaml": b"fixture run\n"}
    )
    run = RunFile.at(
        sha256=reference.sha256, bytes=reference.bytes, stored_at=reference.stored_at
    )
    item = CatalogArtifact(
        citation=ArtifactRef(digest=run.sha256).select(artifact_name),
        run=run,
        run_id=run_id,
        stage_id=stage_id,
        artifact_name=artifact_name,
        kind="file",
        data_role=DataRole.TRAIN,
        files=(CatalogFile(snapshot=source, file=member),),
    )
    recorded_run = CatalogRun(
        run=run,
        run_id=run_id,
        experiment_id="example",
        variant_id="baseline",
        replicate_id="seed",
        status="succeeded",
        source_commit="a" * 40,
        env_sha256="b" * 64,
        reproducibility_sha256="c" * 64,
        benchmark_id=None,
        completed_at=completed_at,
    )
    index = Catalog(root)
    if not index.path.exists():
        index.rebuild()
    key = document_digest(run)
    with sqlite3.connect(index.path) as connection:
        connection.execute(
            "INSERT OR IGNORE INTO sources VALUES (?, ?, 1, NULL)",
            (key, run.model_dump_json()),
        )
        connection.execute(
            "INSERT OR IGNORE INTO runs VALUES (?, ?, '{}')",
            (key, recorded_run.model_dump_json()),
        )
        connection.execute(
            "INSERT INTO artifacts VALUES (?, ?)", (key, item.model_dump_json())
        )
    if missing:
        for location in store.registry.locations(member):
            (root / location.path).unlink()
    return item


def freeze_protocol_plan(
    root: Path,
    *,
    stages: tuple[tuple[str, DownloadApplication | ComputationApplication], ...],
    run_id: str = "01ARZ3NDEKTSV4RRFFQ69G5FAV",
    replicate_id: str = "r1",
    source: GitSource,
    env: LocalEnvSpec | GCEEnvSpec,
) -> FrozenPlanFiles:
    """Publish an already-constructed protocol plan for execution-focused tests."""
    files: dict[str, bytes] = {}
    references: list[RunStageRef] = []
    run_root = f"experiments/example/runs/baseline/{run_id}"
    for stage_id, spec in stages:
        stage_path = f"{run_root}/stages/{stage_id}/spec.yaml"
        raw = serialize_document(spec)
        files[stage_path] = raw
        references.append(
            RunStageRef(
                stage_id=stage_id,
                spec=stage_path,
                sha256=sha256(raw).hexdigest(),
                bytes=len(raw),
            )
        )
    run = RunPlan(
        run_id=run_id,
        experiment_id="example",
        variant_id="baseline",
        replicate_id=replicate_id,
        seed=7,
        source=source,
        env=env,
        reproducibility=reproducibility(),
        execution_policy="custom",
        stages=tuple(references),
        estimator=StageArtifactRef(stage_id=stages[-1][0], artifact_name=keys.MODEL),
    )
    run_path = f"{run_root}/spec.yaml"
    run_raw = serialize_document(run)
    files[run_path] = run_raw
    store = ArtifactStore(root)
    commit = store.snapshot(files).commit
    paths = tuple(root / path for path in files)
    for path, raw in zip(paths, files.values(), strict=True):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    return FrozenPlanFiles(
        run=run,
        reference=PlanFile.at(
            sha256=sha256(run_raw).hexdigest(),
            bytes=len(run_raw),
            stored_at=StoredFile(
                snapshot=LocalStageResultSnapshotRef(
                    workspace=store.repository_root, commit=commit
                ),
                path=run_path,
            ),
        ),
        files=paths,
    )


def build_result(
    store: ArtifactStore, spec: ComputationApplication, payloads: dict[str, bytes]
) -> tuple[StageResultRef, StageResult]:
    """Publish the inputs of a materialization test under their declared paths."""
    (application,) = store.resolved_files(
        {"stages/build/spec.yaml": serialize_document(spec)}
    )
    files = {spec.outputs[name].path: raw for name, raw in payloads.items()}
    result = StageResult(
        kind="build",
        application=application,
        artifacts={
            name: ResolvedSingleFileArtifact(
                relative_path=spec.outputs[name].relative_path,
                file=snapshot_file(spec.outputs[name].path, raw),
            )
            for name, raw in payloads.items()
        },
        completed_at=datetime(2026, 9, 13, 0, 0, 30, tzinfo=UTC),
    )
    resolved_path = "stages/build/resolved.yaml"
    raw = serialize_document(result)
    reference = StageResultRef(
        stage_id="build",
        snapshot=store.snapshot({**files, resolved_path: raw}),
        resolved_spec=snapshot_file(resolved_path, raw),
    )
    return reference, result


def freeze_build_plan(
    root: Path, run_id: str, replicate_id: str
) -> tuple[FrozenPlanFiles, ComputationApplication]:
    """Save a one-stage plan shared by the success and recovery fixtures."""
    run_root = f"experiments/example/runs/baseline/{run_id}"
    spec = build_application("build", outputs=(keys.MODEL,), run_root=run_root)
    source = GitSource.model_validate({"repository": REPOSITORY, "commit": "a" * 40})
    frozen = freeze_protocol_plan(
        root,
        run_id=run_id,
        replicate_id=replicate_id,
        stages=(("build", spec),),
        source=source,
        env=LocalEnvSpec(
            lockfile=GitFileRef(
                repository=source.repository, commit=source.commit, path="uv.lock"
            ),
            python_env=python_environment(),
        ),
    )
    return frozen, spec


def batch_entry(
    root: Path, run_id: str, replicate_id: str
) -> tuple[Path, RunExecutionResult]:
    """Prepare one validated success before the scheduler starts its threads."""
    frozen, spec = freeze_build_plan(root, run_id, replicate_id)
    run_root = frozen.reference.stored_at.path.removesuffix("/spec.yaml")
    store = ArtifactStore(root)
    stage_ref, _ = build_result(store, spec, {keys.MODEL: b"model"})
    journal_path = f"{run_root}/attempts/1/journal.jsonl"
    (journal,) = store.resolved_files({journal_path: b""})
    attempt = RunAttempt(
        attempt_id=1,
        purpose="run",
        status="succeeded",
        started_at=datetime(2026, 9, 13, tzinfo=UTC),
        completed_at=datetime(2026, 9, 13, 0, 1, tzinfo=UTC),
        resolved_stages=(stage_ref,),
        invocations=(),
        measurement_files=(),
        log_files=(),
        journal=JournalFile.from_file(journal),
        failure=None,
    )
    (saved,) = store.resolved_files(
        {f"{run_root}/attempts/1/resolved.yaml": serialize_document(attempt)}
    )
    record = terminal_record(
        plan=frozen.reference,
        previous_attempts=(),
        attempt=attempt,
        reference=AttemptFile.from_file(saved),
        completed_at=attempt.completed_at,
    )
    (terminal,) = store.resolved_files(
        {f"{run_root}/resolved.yaml": serialize_document(record)}
    )
    return frozen.files[-1], RunExecutionResult(
        record=record,
        reference=RunFile.from_file(terminal),
        path=root / terminal.stored_at.path,
        journal_path=root / journal_path,
        latest_attempt=attempt,
    )
