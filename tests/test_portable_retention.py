"""Exercise native artifact publication, trusted result lookup and independent audit."""

import inspect
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from contextlib import chdir
from pathlib import Path

import pytest

from tests import test_portable_plan as examples
from viper import _portable_execution, _portable_run, diagnostics, portable
from viper.evidence import VerificationError
from viper.references import ResolvedFileRef
from viper.storage import ArtifactStore

checker = examples.checker


def _publish(root: Path, binary: Path, owner: diagnostics.Origin) -> ResolvedFileRef:
    """Run in a separate interpreter and remove the original NPZ before returning."""
    with chdir(root):
        artifact = root / "bank.npz"
        plan = examples._example(binary, artifact)
        result_id = _portable_run.execute(
            plan, artifact=artifact, checker=binary, origin=owner
        )
        artifact.unlink()
        return result_id


@pytest.fixture(scope="module")
def published(tmp_path_factory: pytest.TempPathFactory, checker: Path):
    """Keep a single real publication for the read-only tests."""
    root = tmp_path_factory.mktemp("published")
    (root / "viper.toml").touch()
    owner = diagnostics.new_origin("portable")
    with ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        result_id = pool.submit(_publish, root, checker, owner).result(timeout=90)
    return root, owner, result_id


@pytest.fixture
def local(published, monkeypatch: pytest.MonkeyPatch):
    """Use the workspace containing the original artifact references."""
    root, owner, result_id = published
    monkeypatch.chdir(root)
    return root, owner, result_id


def test_automatic_recovery(local) -> None:
    """Recover two ordered fields and both traces after the publishing process exits."""
    root, owner, original = local
    result_id = _portable_run.for_origin(owner)
    assert result_id == original
    assert not (root / "bank.npz").exists()
    logical = portable.cite(result_id)
    result = portable.evidence(logical)
    assert isinstance(result, portable.MetricEvidence)
    assert isinstance(result.calculation, _portable_execution.Record)
    assert list(result.fields.items()) == [("separation", 1 / 3), ("distance", 1.0)]
    assert result.authorization.origin == owner
    assert result.path == result_id.stored_at.path
    assert tuple(result.fields)[1] == "distance"
    assert result.calculation.measurement.trace != result.calculation.verification.trace
    assert portable.audit(logical) == portable.load(logical)
    with pytest.raises(VerificationError):
        _portable_run.for_origin(diagnostics.new_origin("portable"))


def test_public_metric_reads(local, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ten loads access only the result. Only audit can resolve dependencies."""
    _, _, result_id = local
    for operation in (portable.load, portable.audit):
        assert len(inspect.signature(operation).parameters) == 1
    for private in ("receipt_identity", "execute", "Record"):
        assert not hasattr(portable, private)

    logical = portable.cite(result_id)
    saved = portable.evidence(logical)
    original = _portable_execution.check_original
    checks = []
    read = ArtifactStore.read
    resolve = ArtifactStore.resolve
    opened = []

    def observe(*args, **kwargs):
        """Count full numerical checks."""
        checks.append(1)
        return original(*args, **kwargs)

    def fetch(store, reference, **kwargs):
        """Track reads of the result or checker file."""
        opened.append(reference)
        return read(store, reference, **kwargs)

    def locate(store, reference, **kwargs):
        """Track resolution of the original source file."""
        opened.append(reference)
        return resolve(store, reference, **kwargs)

    monkeypatch.setattr(_portable_execution, "check_original", observe)
    monkeypatch.setattr(ArtifactStore, "read", fetch)
    monkeypatch.setattr(ArtifactStore, "resolve", locate)
    for _ in range(10):
        loaded = portable.load(logical)
        assert isinstance(loaded, portable.MetricResult)
        assert portable.value(logical.select("separation")) == 1 / 3
    with pytest.raises(VerificationError, match="unknown or undefined field"):
        portable.value(logical.select("unknown"))
    assert not opened
    assert not checks
    assert portable.audit(logical) == loaded
    assert portable.value(logical.select("distance")) == 1.0
    assert opened == [result_id, saved.source, saved.checker]
    assert checks == [1]


def test_missing_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unregistered observations cannot restore their own authority."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").touch()
    owner = diagnostics.new_origin("portable")
    path = tmp_path / owner.file
    path.parent.mkdir(parents=True)
    path.write_bytes(b"{}")
    with pytest.raises(VerificationError, match="missing or ambiguous"):
        _portable_run.for_origin(owner)
    assert not ArtifactStore().registry.path.exists()


def test_substituted_publication(local) -> None:
    """Reject even a syntactically valid result under a substituted file identity."""
    _, _, result_id = local
    changed = result_id.model_copy(update={"sha256": "0" * 64})
    with pytest.raises(VerificationError, match="metric result artifact"):
        portable.cite(changed)
    for operation in (portable.load, portable.audit):
        with pytest.raises(VerificationError, match="registered result reference"):
            operation(changed)


def test_first_publication_wins(local, checker: Path, tmp_path: Path) -> None:
    """Retrying the same owner cannot overwrite the verified artifact."""
    _, owner, result_id = local
    source = tmp_path / "another.npz"
    plan = examples._example(checker, source)
    with pytest.raises(VerificationError, match="already published"):
        _portable_run.execute(plan, artifact=source, checker=checker, origin=owner)
    assert _portable_run.for_origin(owner) == result_id
    logical = portable.cite(result_id)
    loaded = portable.evidence(logical)
    assert isinstance(loaded, portable.MetricEvidence)
    assert loaded["separation"] == 1 / 3


def test_registry_commit_required(
    tmp_path: Path, checker: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dependency publication failure must leave no retrievable metric."""
    (tmp_path / "viper.toml").touch()
    owner = diagnostics.new_origin("portable")

    def refuse(*args, **kwargs):
        """Simulate interruption before the dependency snapshot commits."""
        raise VerificationError("commit failed")

    monkeypatch.setattr(ArtifactStore, "write", refuse)
    with pytest.raises(VerificationError, match="commit failed"):
        _publish(tmp_path, checker, owner)
    with (
        chdir(tmp_path),
        pytest.raises(VerificationError, match="missing or ambiguous"),
    ):
        _portable_run.for_origin(owner)


def test_checker_requires_independent_trust(local, monkeypatch: pytest.MonkeyPatch):
    """A saved result can never authorize an arbitrary executable for audit."""
    _, _, result_id = local
    monkeypatch.setenv("VIPER_CHECKER_SHA256", "0" * 64)
    logical = portable.cite(result_id)
    loaded = portable.evidence(logical)
    assert isinstance(loaded, portable.MetricEvidence)
    assert loaded["distance"] == 1.0
    with pytest.raises(VerificationError, match="trusted installation"):
        portable.audit(logical)


def test_valid_bytes_without_publication(local, monkeypatch: pytest.MonkeyPatch):
    """A genuine file and its exact hash cannot replace the publication record."""
    _, _, result_id = local
    logical = portable.cite(result_id)
    registry = type(ArtifactStore().registry)
    monkeypatch.setattr(registry, "references_at", lambda self, path: set())
    for operation in (portable.evidence, portable.audit):
        with pytest.raises(VerificationError, match="metric result artifact"):
            operation(logical)
    with pytest.raises(VerificationError, match="metric result artifact"):
        portable.cite(result_id)
