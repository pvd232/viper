"""Discover and validate the root of a Git-backed VIPER workspace."""

from __future__ import annotations

import json
import keyword
import os
import re
import shlex
import shutil
import tempfile
import tomllib
from collections.abc import Iterable, Iterator
from importlib.metadata import version
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

import viper._subprocess as subprocess

from ._deferred import _offload, storage
from ._local_scope import local_scope_root
from ._schema import ProtocolModel, RelPath
from .references import (
    GitFileRef,
    GitSource,
    git_repository_identity,
    same_git_repository,
)

PACKAGE_PATTERN = re.compile(r"[a-z][a-z0-9_]*\Z")
ROOT_FILES: dict[str, str] = {
    "viper.toml": '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n',
    "inputs/.gitkeep": "",
}


class InitError(RuntimeError):
    """Report an invalid target or a failed scaffold write."""


class InitConflict(InitError):
    """Report a scaffold path that conflicts with existing files."""


class RepositorySettings(ProtocolModel):
    """Represent the ``[workspace]`` table stored in ``viper.toml``."""

    schema_version: Literal[2] = Field(
        description="Version of the workspace-marker schema."
    )


class RootError(ValueError):
    """Report failure to discover or validate a VIPER workspace root."""


class PathError(RootError):
    """Report a workspace path that escapes its root or uses a symlink."""


PathOperation = Literal["read", "write"]


def find_root(start: Path) -> Path:
    """Return the nearest ancestor of ``start`` that contains ``viper.toml``."""
    candidate = start.resolve()
    if candidate.is_file():
        candidate = candidate.parent
    for directory in (candidate, *candidate.parents):
        if (directory / "viper.toml").is_file():
            return directory
    raise RootError(f"no viper.toml found from {start}")


def _require_git_work_tree(root: Path) -> None:
    """Require ``root`` to equal the top level of its Git work tree."""
    completed = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
        check=False,
        capture_output=True,
        text=True,
    )

    if completed.returncode != 0:
        raise RootError(f"workspace root is not in a Git work tree: {root}")
    if Path(completed.stdout.strip()).resolve() != root:
        raise RootError(f"viper.toml must be a Git work-tree root: {root}")


def resolve_root(root: Path | None = None, *, require_git: bool = True) -> Path:
    """Choose an explicit workspace, active workflow, scope or nearest marker."""
    if root is None:
        resolved = storage.storage_root()
    else:
        resolved = find_root(root)
    marker = resolved / "viper.toml"
    try:
        data = tomllib.loads(marker.read_text(encoding="utf-8"))
        RepositorySettings.model_validate(data.get("workspace", {}))
    except (OSError, tomllib.TOMLDecodeError, ValidationError) as error:
        raise RootError(f"invalid workspace marker: {marker}") from error

    if require_git:
        _require_git_work_tree(resolved)
    return resolved


def resolve_execution_path(
    path: Path,
    root: Path | None = None,
    *,
    require_git: bool = True,
    operation: PathOperation = "read",
) -> tuple[Path, Path]:
    """Resolve a saved execution record and infer its enclosing workspace."""
    # Canonical run paths are relative to the workspace even in a nested shell.
    # Ordinary paths can also name a manifest in a different checkout.
    relative_to_workspace = root is not None
    if root is None and not path.is_absolute():
        relative_to_workspace = (
            path.parts[:1] == ("experiments",)
            or _offload.current_session() is not None
            or local_scope_root() is not None
        )
    workspace = resolve_root(
        root if relative_to_workspace else path, require_git=require_git
    )
    selected = workspace / path if relative_to_workspace else path
    absolute = Path(os.path.abspath(selected))
    if absolute.is_relative_to(workspace):
        relative = absolute.relative_to(workspace)
    else:
        # Normalize aliases above the workspace, not symlinks inside it.
        for ancestor in reversed(absolute.parents):
            if ancestor.resolve() == workspace:
                relative = absolute.relative_to(ancestor)
                break
        else:
            raise PathError("execution record is outside the workspace")
    return workspace, resolve_path(workspace, relative.as_posix(), operation=operation)


def read_source(root: Path | None = None, *, remote: str = "origin") -> GitSource:
    """Read the checked-out commit and normalized identity of the selected Git remote.

    Return the committed source identity used by plans. Raise RootError when
    the workspace, HEAD, or remote is unavailable. GitSource validates the URL.
    """
    repository_root = resolve_root(root)
    try:
        commit = subprocess.run(
            ("git", "-C", str(repository_root), "rev-parse", "HEAD"),
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        repository = subprocess.run(
            ("git", "-C", str(repository_root), "remote", "get-url", remote),
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RootError(
            "cannot read the committed source and selected Git remote"
        ) from exc
    return GitSource.model_validate(
        {"repository": git_repository_identity(repository), "commit": commit}
    )


def require_source_history(root: Path, source: GitSource) -> None:
    """Require a pinned commit in HEAD ancestry or the origin-tracking history."""
    origin = read_source(root)
    if not same_git_repository(origin.repository, source.repository):
        raise RootError("Git origin differs from source repository")
    if origin.commit == source.commit:
        return
    command = ("git", "-C", str(root))
    ancestor = subprocess.run(
        (*command, "merge-base", "--is-ancestor", source.commit, "HEAD"),
        check=False,
        capture_output=True,
    )
    if ancestor.returncode == 0:
        return
    tracking = subprocess.run(
        (
            *command,
            "for-each-ref",
            "--contains",
            source.commit,
            "--format=%(refname)",
            "refs/remotes/origin/",
        ),
        check=False,
        capture_output=True,
    )
    if tracking.returncode != 0 or not tracking.stdout.strip():
        raise RootError("commit is outside the checkout's source history")


def read_local_git_source(root: Path, location: GitFileRef) -> bytes:
    """Read a pinned file from the approved checkout's Git history."""
    return next(read_local_git_sources(root, location, (location.path,)))


def read_local_git_sources(
    root: Path, source: GitSource, paths: Iterable[RelPath]
) -> Iterator[bytes]:
    """Yield pinned file bytes in order after authenticating their shared history."""
    require_source_history(root, source)
    for path in paths:
        try:
            yield subprocess.run(
                ("git", "-C", str(root), "show", f"{source.commit}:{path}"),
                check=True,
                capture_output=True,
            ).stdout
        except (OSError, subprocess.CalledProcessError) as error:
            raise RootError("local Git source file is unavailable") from error


def resolve_path(
    repository_root: Path,
    path: RelPath,
    *,
    operation: PathOperation,
) -> Path:
    """Resolve one symlink-free workspace path for a local read or write."""
    root = repository_root.resolve(strict=True)
    relative = Path(path)
    if relative.is_absolute() or ".." in relative.parts:
        raise PathError(f"workspace path escapes ROOT: {path}")

    candidate = root / relative
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise PathError(f"workspace path contains a symlink: {path}")
        if not current.exists():
            break

    resolved = candidate.resolve(strict=False)
    if not resolved.is_relative_to(root):
        raise PathError(f"resolved workspace path escapes ROOT: {path}")
    if operation == "read" and not resolved.is_file():
        raise PathError(f"workspace file is missing: {path}")
    return resolved


def validate_package_name(package: str) -> None:
    """Require one importable lowercase Python package name."""
    if PACKAGE_PATTERN.fullmatch(package) is None or keyword.iskeyword(package):
        raise InitError(
            "package must be a lowercase Python identifier outside keywords"
        )


def workspace_package_name(path: Path, package: str | None = None) -> str:
    """Infer the import package from the target directory or use an explicit name."""
    selected = (
        path.resolve().name.lower().replace("-", "_") if package is None else package
    )
    try:
        validate_package_name(selected)
    except InitError as exc:
        if package is None:
            raise InitError(
                f"cannot infer a package from {path.name!r}; supply --package"
            ) from exc
        raise
    return selected


def workspace_files(package: str) -> dict[str, str]:
    """Return the complete starter-workspace file mapping."""
    viper_version = version("viper-provenance")
    dependencies = [f"viper-provenance[torch]=={viper_version}"]
    preview_settings = ""
    preview_note = ""
    if re.fullmatch(r"\d+\.\d+\.\d+b\d+", viper_version):
        # Match the receiving host, even when the project was created elsewhere.
        wheels = {
            "macosx_14_0_arm64": (
                'sys_platform == "darwin" and platform_machine == "arm64"'
            ),
            "manylinux_2_34_x86_64": (
                'sys_platform == "linux" and platform_machine == "x86_64"'
            ),
        }
        dependencies = [
            "viper-provenance[torch] @ https://github.com/pvd232/viper/releases/download/"
            f"preview-{viper_version}/viper_provenance-{viper_version}"
            f"-py3-none-{tag}.whl ; {marker}"
            for tag, marker in wheels.items()
        ]
        markers = json.dumps(list(wheels.values()))
        preview_settings = f"\n[tool.uv]\nenvironments = {markers}\n"
        preview_note = (
            "The preview supports Apple silicon on macOS 14 or newer and "
            "Linux x86-64 with glibc 2.34 or newer.\n\n"
        )
    files: dict[str, str] = {
        **ROOT_FILES,
        "viper.toml": ROOT_FILES["viper.toml"] + "\n[journals]\nenabled = false\n",
        "inputs/train.csv": "x,y\n1,2\n2,4\n3,6\n",
        "inputs/test.csv": "x,y\n4,8\n5,10\n6,12\n",
        "inputs/holdout.json": "[0, 2]\n",
        "experiments/starter/JOURNAL.md": """# Starter experiment

## Question and hypothesis

Question: Can a one-dimensional linear model fit y = 2x?
Hypothesis: The held-out root mean squared error is below 0.01.

## Inputs and provenance

Run ID: <producing run ID from resolved.yaml>
Inputs: training CSV, test CSV, and holdout indices.

## Methods

Fit the training rows with gradient descent and evaluate rows 0 and 2
from the separate test file. VIPER independently repeats the candidate.
""",
        ".gitignore": (
            ".viper/*\n"
            "!.viper/pointers/\n"
            "!.viper/pointers/**\n"
            "experiments/**/artifacts/\n"
            "__pycache__/\n"
            ".venv\n"
            "/lean/.lake\n"
            "/.viper-fetch.*/\n"
            ".pytest_cache/\n"
            ".ruff_cache/\n"
            "*.py[cod]\n"
            "/build/\n"
            "/dist/\n"
            "*.egg-info/\n"
        ),
        "README.md": f"""# {package}

This workspace fits a small linear model to y = 2x, evaluates separate
held-out rows, and independently confirms the benchmark. The entire example
runs locally on the CPU. The stage functions implement the actual numerical
computation; replace them with your own scientific methods.

## Set up the workspace

{preview_note}Use uv to install the workspace and lock its dependencies:

    uv sync --extra test
    source .venv/bin/activate
    python -m pytest -q

For a new Git repository, use HTTPS or a supported SSH remote (for example,
`git@github.com:YOUR_ACCOUNT/YOUR_REPOSITORY.git`). For an existing repository,
retain its configuration. Review and commit the generated files and
`uv.lock`, replacing the example URL with your own. The run plan captures
the committed lockfile and current Python environment automatically:

    git init
    git remote add origin https://github.com/YOUR_ACCOUNT/YOUR_REPOSITORY.git
    git add .
    git commit -m "Initialize VIPER workspace"

## Run and retrieve an artifact

    python run.py

The driver prepares the fixed test data, builds training features, fits the
model, evaluates predictions, writes a diagnostic report, and calls
`execution.benchmark()` for independent confirmation. It prints the actual
candidate `resolved.yaml` path. Pass that path to the reader:

    python inspect_model.py "<printed Run YAML path>"

The reader opens the estimator declared in the frozen plan with
`artifact(run_path).open()`, prints the fitted model's JSON parameters,
and releases the reader scope. Set the cloud destination and
`storage.offload = true` in `viper.toml` to publish and automatically
release eligible local payloads.

## Customize the experiment

Declare stages, variants, and experiments directly in `run.py`. Edit
the training implementation in `src/{package}/stages/train.py`.
Commit changes before executing a new plan. The starter reuses its first
successful held-out data run so later candidates share the same benchmark.
Choose new experiment and benchmark IDs when changing their specifications.
The sample journal is included; its learned indexing is disabled in
`viper.toml` for offline execution. Enable `journals.enabled` to index notes.
Declare shared benchmarks in Python. VIPER saves their specifications
under `benchmarks/<benchmark_id>/spec.yaml`. See the guides in
`experiments/` and `benchmarks/` for the generated layout.
""",
        "pyproject.toml": f'''[build-system]
requires = ["setuptools>=75"]
build-backend = "setuptools.build_meta"

[project]
name = "{package.replace("_", "-")}"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = {json.dumps(dependencies)}
{preview_settings}
[project.optional-dependencies]
test = ["pytest>=9,<10"]

[tool.setuptools.packages.find]
where = ["src"]

[tool.pytest.ini_options]
pythonpath = ["src"]
''',
        f"src/{package}/__init__.py": (
            f'"""Workspace-owned stages and provenance extensions for {package}."""\n'
        ),
        f"src/{package}/config.py": (
            '''"""Define workspace-owned stage config types."""

from pydantic import Field
from viper.config import (
    BuildConfig as ViperBuildConfig,
    DiagnosticConfig as ViperDiagnosticConfig,
    EmbedConfig as ViperEmbedConfig,
    EvalConfig as ViperEvalConfig,
    TrainConfig as ViperTrainConfig,
)


class BuildConfig(ViperBuildConfig):
    """Select the delimiter in the training CSV."""

    delimiter: str = ","


class EmbedConfig(ViperEmbedConfig):
    """Choose the number of polynomial features."""

    dimensions: int = Field(default=1, gt=0)


class TrainConfig(ViperTrainConfig):
    """Choose the number of gradient descent updates."""

    epochs: int = Field(default=20, gt=0)


class EvalConfig(ViperEvalConfig):
    """Label the held-out prediction records."""

    label: str = "baseline"


class DiagnosticConfig(ViperDiagnosticConfig):
    """Choose whether the report includes prediction errors."""

    include_summary: bool = True
'''
        ),
        f"src/{package}/artifact_loaders/__init__.py": (
            '"""Workspace-owned artifact reconstruction functions."""\n'
        ),
        f"src/{package}/artifact_loaders/bytes_file.py": (
            '''"""Load one file artifact as exact bytes."""

from viper.artifact_values import Readable


def load(value: Readable) -> bytes:
    """Read the bytes of a single-file artifact."""
    return value.read_bytes()
'''
        ),
        f"src/{package}/artifact_loaders/resume_state.py": (
            '''"""Reconstruct the example terminal training state."""

from viper.artifact_values import Readable
from viper.resume import ResumeState, load_resume_state


def load(path: Readable) -> ResumeState:
    """Reconstruct the saved optimizer, RNG, and loader state from exact bytes."""
    with path.open() as stream:
        return load_resume_state(stream)
'''
        ),
        f"src/{package}/metrics/__init__.py": (
            '"""Workspace-owned metric implementations."""\n'
        ),
        f"src/{package}/metrics/eval.py": rf'''"""Measure held-out prediction error."""

import json

from {package}.artifact_loaders.bytes_file import load

from viper.artifact_values import Readable
from viper.metrics import metric


@metric
def rmse(predictions: Readable) -> float:
    """Return root mean squared error for saved prediction-target pairs."""
    pairs = json.loads(load(predictions))["pairs"]
    return (sum((pred - target) ** 2 for pred, target in pairs) / len(pairs)) ** 0.5
''',
        "experiments/README.md": """# Experiments

Declare the experiment and its variants in Python. VIPER creates this tree
when it freezes and executes the plan:

    experiments/starter/
        spec.yaml
        JOURNAL.md                  # optional research notes
        variants/baseline/spec.yaml
        runs/baseline/<run-id>/
            spec.yaml
            resolved.yaml
            benchmark.result.yaml   # after benchmark confirmation
            stages/
                build/spec.yaml
                embed/spec.yaml
                train/spec.yaml
                eval/spec.yaml
                diagnostic/spec.yaml
            attempts/
                1/resolved.yaml
                1/measurements/
                2/resolved.yaml
                2/measurements/

The experiment defines the scientific comparison. Variants select
configurations and stages. Each run records one variant and replicate.
Edit the sample JOURNAL.md to record hypotheses and observations. The
holdout_data experiment owns the fixed test dataset and split. VIPER manages
the YAML evidence and physical artifact storage. Open a saved run's
estimator through viper.artifact().
""",
        "benchmarks/README.md": """# Benchmarks

Define a shared evaluation contract in Python using
viper.benchmark.benchmark(): test inputs, splits, metrics, and criteria.
Pass that declaration to plan(benchmark=...). VIPER saves its specification:

    benchmarks/holdout_v1/spec.yaml

Each candidate and its independent confirmation belong to the candidate's
experiment. After confirmation, the run directory contains
benchmark.result.yaml. Use the saved run path with execution.benchmark()
to execute the selected benchmark. Query the catalog across experiments:

    from viper.catalog import BenchmarkQuery, catalog

    page = catalog().benchmarks(
        BenchmarkQuery(benchmark_ids=("holdout_v1",))
    )
    for result in page.items:
        print(result.run, result.status, result.metrics)

Use the same benchmark ID and immutable specification for comparable
candidates. Follow page.next_cursor to retrieve further results.
""",
        "run.py": rf'''"""Train and confirm the starter benchmark."""

from {package}.artifact_loaders.bytes_file import load as load_bytes
from {package}.artifact_loaders.resume_state import load as load_resume_state
from {package}.config import EmbedConfig, TrainConfig
from {package}.metrics.eval import rmse
from {package}.stages.build import build, prepare_holdout
from {package}.stages.diagnostic import diagnostic
from {package}.stages.embed import embed
from {package}.stages.eval import eval
from {package}.stages.train import train, training_loss

from viper import artifact, execution
from viper.authoring import (
    experiment,
    input,
    plan,
    replicate,
    stage,
    variant,
)
from viper.benchmark import at_most, benchmark
from viper.catalog import RunQuery, catalog
from viper.metrics import FloatComparator, MetricDependency, measure, min
from viper.outputs import output
from viper.roles import DataRole
from viper.storage import publication_status, workflow

holdout = stage(
    prepare_holdout,
    stage_id="build",
    file_access="declared",
    inputs=(
        input("test", path="inputs/test.csv", data_role=DataRole.BENCHMARK),
        input("split", path="inputs/holdout.json", data_role=DataRole.BENCHMARK),
    ),
    outputs={{
        'test_data': output(
            relative_path="test.csv",
            loader=load_bytes,
            data_role=DataRole.BENCHMARK
        ),
        'test_split': output(
            relative_path="holdout.json",
            loader=load_bytes,
            data_role=DataRole.BENCHMARK
        ),
    }},
)
prepared = stage(
    build,
    stage_id="train_data",
    file_access="declared",
    inputs=(input("dataset", path="inputs/train.csv", data_role=DataRole.TRAIN),),
    outputs={{
        "result": output(
            relative_path="training.csv",
            loader=load_bytes,
            data_role=DataRole.TRAIN
        )
    }},
)
data_study = experiment(
    experiment_id="holdout_data",
    variants=(
        variant(
            "baseline",
            stages=(holdout,),
            estimator=holdout.outputs["test_data"],
        ),
    ),
    replicates=(replicate(seed=7),),
)
error = measure(
    rmse,
    dependencies=(
        MetricDependency(
            source="artifact", name="predictions", data_role=DataRole.BENCHMARK
        ),
    ),
    comparator=FloatComparator(mode="absolute", tolerance=1e-12),
)


if __name__ == "__main__":
    with workflow() as publication:
        # Reuse the fixed holdout; prepare the current training data separately.
        index = catalog()
        saved = (
            index.runs(
                RunQuery(experiment_id="holdout_data", statuses=("succeeded",), limit=1)
            ).items
            if index.path.is_file()
            else ()
        )
        if saved:
            data_reference = saved[0].run
        else:
            data_run = execution.run(
                plan(experiment=data_study)
            )
            data_reference = data_run.reference
        print("Test data run:", data_reference.stored_at.path, flush=True)
        training_data = execution.run(
            plan(stage=prepared, seed=7)
        )

        # The benchmark and eval require the immutable completed data reference.
        test_data = artifact(data_reference, "test_data")
        test_split = artifact(data_reference, "test_split")
        embedded = stage(
            embed,
            stage_id="embed",
            config=EmbedConfig(dimensions=1),
            file_access="declared",
            inputs=(training_data.output,),
            outputs={{
                'embedding': output(
                    relative_path="features.json",
                    loader=load_bytes,
                    data_role=DataRole.TRAIN
                )
            }},
        )
        loss = measure(training_loss)
        training = stage(
            train,
            stage_id="train",
            config=TrainConfig(epochs=20),
            file_access="declared",
            inputs=(embedded.outputs["embedding"],),
            outputs={{
                "model": output(
                    relative_path="model.json",
                    loader=load_bytes,
                    data_role=DataRole.TRAIN
                ),
                'resume_state': output(
                    relative_path="resume_state.pt", loader=load_resume_state,
                    data_role=DataRole.TRAIN,
                ),
            }},
            computations=(loss,),
            objective=min(loss),
        )
        evaluation = stage(
            eval,
            stage_id="eval",
            file_access="declared",
            eval_id="holdout",
            inputs=(
                training.outputs["model"],
                input("test", source=test_data),
                input("holdout", source=test_split),
            ),
            split_inputs=("holdout",),
            outputs={{
                'predictions': output(
                    relative_path="predictions.json",
                    loader=load_bytes,
                    data_role=DataRole.BENCHMARK,
                )
            }},
            computations=(error,),
            objective=min(error),
        )
        report = stage(
            diagnostic,
            stage_id="diagnostic",
            file_access="declared",
            inputs=(evaluation.outputs["predictions"],),
            outputs={{
                'report': output(
                    relative_path="report.json",
                    loader=load_bytes,
                    data_role=DataRole.BENCHMARK
                )
            }},
        )
        baseline = variant(
            "baseline",
            stages=(embedded, training, evaluation, report),
            estimator=training.outputs["model"],
        )
        study = experiment(
            experiment_id="starter",
            variants=(baseline,),
            replicates=(replicate(seed=7),),
        )
        criteria = benchmark(
            benchmark_id="holdout_v1",
            eval_id="holdout",
            test=test_data,
            splits={{"holdout": test_split}},
            metrics=(error,),
            criteria=(at_most(error, 0.01),),
        )
        draft = plan(experiment=study, benchmark=criteria)
        result = execution.run(draft)
        print("Run ID:", result.run_id, flush=True)
        print("Run YAML:", result.path, flush=True)
        confirmation = execution.benchmark(result.path)
        print("Benchmark:", confirmation.status, confirmation.path, flush=True)
        if confirmation.status != "passed":
            raise RuntimeError("starter benchmark failed")

    status = publication_status(publication.operation_path)
    if status.status == "failed":
        raise RuntimeError(status.error or status.status)
    print("Publication:", status.status, status.operation_path)
''',
        "inspect_model.py": '''"""Read the starter model from its saved run."""

from argparse import ArgumentParser

from viper import artifact

if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("run_path", help="Run YAML path printed by run.py")
    args = parser.parse_args()

    with artifact(args.run_path).open() as stream:
        print(stream.read().decode("utf-8"), end="")
''',
        "tests/test_stage_definitions.py": (
            f'''"""Verify generated stages expose their VIPER definitions."""

from {package}.stages.build import build
from {package}.stages.embed import embed
from {package}.stages.eval import eval
from {package}.stages.diagnostic import diagnostic
from {package}.stages.train import train

from viper.stages import stage_definition


def test_stage_kinds() -> None:
    """Match each callable with the stage kind fixed by its decorator."""
    stages = (build, embed, train, eval, diagnostic)

    assert tuple(stage_definition(stage).kind for stage in stages) == (
        "build",
        "embed",
        "train",
        "eval",
        "diagnostic",
    )
'''
        ),
    }
    files.update(
        {
            f"src/{package}/stages/build.py": rf'''"""Prepare training and test data."""

import csv
import io

from {package}.artifact_loaders.bytes_file import load
from {package}.config import BuildConfig

from viper.stages import StageContext, build


@build(config=BuildConfig)
def prepare_holdout(context: StageContext[BuildConfig]) -> None:
    """Save the test CSV and its fixed row indices."""
    context.outputs["test_data"].write_bytes(load(context.inputs["test"]))
    context.outputs["test_split"].write_bytes(load(context.inputs["split"]))


@build(config=BuildConfig)
def build(context: StageContext[BuildConfig]) -> None:
    """Normalize the training CSV to comma-separated numeric rows."""
    rows = csv.reader(
        io.StringIO(load(context.inputs["dataset"]).decode()),
        delimiter=context.config.delimiter,
    )
    header = next(rows)
    text = ",".join(header) + "\n"
    text += "".join(f"{{float(x)}},{{float(y)}}\n" for x, y in rows)
    context.outputs["result"].write_text(text, encoding="utf-8")
''',
            f"src/{package}/stages/embed.py": rf'''"""Create polynomial features."""

import csv
import io
import json

from {package}.artifact_loaders.bytes_file import load
from {package}.config import EmbedConfig

from viper.stages import StageContext, embed


def features(x: float, dimensions: int) -> list[float]:
    """Return powers of x used by training and inference."""
    return [x**degree for degree in range(1, dimensions + 1)]


@embed(config=EmbedConfig)
def embed(context: StageContext[EmbedConfig]) -> None:
    """Save a feature matrix and its target vector."""
    rows = csv.DictReader(io.StringIO(load(context.inputs["result"]).decode()))
    matrix, targets = [], []
    for row in rows:
        matrix.append(features(float(row["x"]), context.config.dimensions))
        targets.append(float(row["y"]))
    context.outputs["embedding"].write_text(
        json.dumps({{"features": matrix, "targets": targets}}) + "\n",
        encoding="utf-8",
    )
''',
            f"src/{package}/stages/train.py": rf'''"""Fit model weights."""

import json

from {package}.artifact_loaders.bytes_file import load
from {package}.config import TrainConfig

from viper.metrics import metric
from viper.randomness import capture_main_process_rng
from viper.resume import (
    DataLoaderConfiguration,
    DataLoaderResumeState,
    ResumeState,
    save_resume_state,
)
from viper.stages import StageContext, train


@metric
def training_loss(values: list[float]) -> float:
    """Return the mean squared training error."""
    return sum(values) / len(values)


@train(config=TrainConfig)
def train(context: StageContext[TrainConfig]) -> None:
    """Fit model weights, record loss, and save the training checkpoint."""
    data = json.loads(load(context.inputs["embedding"]))
    matrix, targets = data["features"], data["targets"]
    weights = [0.0] * len(matrix[0])
    rate = 0.25 * len(matrix) / sum(sum(x * x for x in row) for row in matrix)
    for epoch in range(1, context.config.epochs + 1):
        errors = [
            sum(w * x for w, x in zip(weights, row, strict=True)) - target
            for row, target in zip(matrix, targets, strict=True)
        ]
        context.evaluate(
            training_loss, [e * e for e in errors], epoch=epoch, step=epoch
        )
        weights = [
            w
            - rate
            * 2
            * sum(e * row[j] for e, row in zip(errors, matrix, strict=True))
            / len(matrix)
            for j, w in enumerate(weights)
        ]
    context.outputs["model"].write_text(
        json.dumps({{"weights": weights}}) + "\n", encoding="utf-8"
    )
    save_resume_state(
        context.outputs["resume_state"],
        ResumeState(
            optimizer_state={{"weights": weights}},
            main_process_rng=capture_main_process_rng(
                context.numpy_generators, capture_legacy_global=True
            ),
            dataloader=DataLoaderResumeState(
                configuration=DataLoaderConfiguration(workers=0),
                state_dict={{"num_yielded": context.config.epochs}},
            ),
        ),
    )
''',
            f"src/{package}/stages/eval.py": rf'''"""Evaluate held-out rows."""

import csv
import io
import json

from {package}.artifact_loaders.bytes_file import load
from {package}.config import EvalConfig
from {package}.stages.embed import features

from viper.stages import StageContext, eval


@eval(config=EvalConfig)
def eval(context: StageContext[EvalConfig]) -> None:
    """Save held-out predictions paired with their targets."""
    weights = json.loads(load(context.inputs["model"]))["weights"]
    rows = list(csv.DictReader(io.StringIO(load(context.inputs["test"]).decode())))
    indices = json.loads(load(context.inputs["holdout"]))
    pairs = []
    for index in indices:
        row = rows[index]
        vector = features(float(row["x"]), len(weights))
        prediction = sum(w * x for w, x in zip(weights, vector, strict=True))
        pairs.append([prediction, float(row["y"])])
    context.outputs["predictions"].write_text(
        json.dumps({{"label": context.config.label, "pairs": pairs}}) + "\n",
        encoding="utf-8",
    )
''',
            f"src/{package}/stages/diagnostic.py": rf'''"""Summarize errors."""

import json

from {package}.artifact_loaders.bytes_file import load
from {package}.config import DiagnosticConfig

from viper.stages import StageContext, diagnostic


@diagnostic(config=DiagnosticConfig)
def diagnostic(context: StageContext[DiagnosticConfig]) -> None:
    """Report prediction count and mean absolute error."""
    pairs = json.loads(load(context.inputs["predictions"]))["pairs"]
    report: dict[str, int | float] = {{"count": len(pairs)}}
    if context.config.include_summary:
        report["mean_absolute_error"] = sum(
            abs(pred - target) for pred, target in pairs
        ) / len(pairs)
    context.outputs["report"].write_text(json.dumps(report) + "\n", encoding="utf-8")
''',
        }
    )
    files[f"src/{package}/stages/__init__.py"] = (
        '"""Workspace-owned decorated stage callables."""\n'
    )
    return files


def _workspace_additions(target: Path, files: dict[str, str]) -> dict[str, str]:
    """Preserve workspace metadata and reject scaffold path collisions."""
    preserved = {"pyproject.toml", ".gitignore", "inputs/.gitkeep"}
    guide = "README.md"
    readme = target / "README.md"
    if readme.exists() and (
        not readme.is_file()
        or readme.is_symlink()
        or readme.read_bytes() != files[guide].encode("utf-8")
    ):
        guide = "VIPER.md"
        files[guide] = files.pop("README.md")
    pyproject = target / "pyproject.toml"
    if (
        pyproject.is_file()
        and not pyproject.is_symlink()
        and pyproject.read_bytes() != files["pyproject.toml"].encode("utf-8")
    ):
        dependencies = tomllib.loads(files["pyproject.toml"])["project"]["dependencies"]
        files[guide] = (
            files[guide]
            .replace(
                "Use uv to install the workspace and lock its dependencies:",
                "Use uv to add the starter dependencies to your existing project:",
            )
            .replace(
                "uv sync --extra test",
                f"uv add {shlex.join(dependencies)}\n    uv add --dev pytest",
            )
            .replace("python -m pytest -q", "PYTHONPATH=src python -m pytest -q")
            .replace("python run.py", "PYTHONPATH=src python run.py")
        )
    ignore = target / ".gitignore"
    if (
        ignore.is_file()
        and not ignore.is_symlink()
        and ignore.read_bytes() != files[".gitignore"].encode("utf-8")
    ):
        ignore_note = (
            "Before committing, add any missing VIPER ignore rules to your "
            "existing .gitignore:\n\n"
            + "".join(f"    {line}\n" for line in files[".gitignore"].splitlines())
            + "\n"
        )
        files[guide] = files[guide].replace(
            "## Set up the workspace\n\n", "## Set up the workspace\n\n" + ignore_note
        )
    additions = {}
    for relative, content in sorted(files.items()):
        path = target / relative
        for parent in path.parents:
            if parent == target:
                break
            if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
                raise InitConflict(f"scaffold directory conflicts with {parent}")
        if path.is_symlink():
            raise InitConflict(f"scaffold path is a symlink: {path}")
        if path.exists():
            if path.is_file() and (
                relative in preserved or path.read_bytes() == content.encode("utf-8")
            ):
                continue
            raise InitConflict(f"scaffold file already exists: {path}")
        additions[relative] = content
    return additions


def _install_workspace_files(
    target: Path, staging: Path, files: dict[str, str]
) -> None:
    """Install staged files while preserving existing files and directories."""
    created_files: list[Path] = []
    created_directories: list[Path] = []
    try:
        for relative in files:
            destination = resolve_path(target, relative, operation="write")
            missing = []
            parent = destination.parent
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for directory in reversed(missing):
                directory.mkdir()
                created_directories.append(directory)
            os.link(staging / relative, destination)
            created_files.append(destination)
    except BaseException:
        for path in reversed(created_files):
            path.unlink(missing_ok=True)
        for directory in reversed(created_directories):
            directory.rmdir()
        raise


def init_workspace(
    path: Path = Path("."), package: str | None = None
) -> tuple[Path, ...]:
    """Add starter files while preserving the existing workspace."""
    target = path.resolve()
    package = workspace_package_name(target, package)
    if target.exists() and not target.is_dir():
        raise InitConflict("workspace target must be a directory")

    files = workspace_files(package)
    existing = target.is_dir()
    if existing:
        files = _workspace_additions(target, files)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(
        tempfile.mkdtemp(
            prefix=f".{target.name}-", dir=target if existing else target.parent
        )
    )
    try:
        for relative_path, content in files.items():
            destination = staging / relative_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(content, encoding="utf-8")
        if existing:
            _install_workspace_files(target, staging, files)
        else:
            staging.replace(target)
    except (FileExistsError, PathError) as exc:
        raise InitConflict("workspace scaffold conflicts with existing files") from exc
    except Exception as exc:
        raise InitError("workspace scaffold could not be written") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return tuple(target / relative_path for relative_path in sorted(files))
