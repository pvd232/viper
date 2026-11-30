"""Discover and validate the root of a Git-backed VIPER workspace."""

from __future__ import annotations

import keyword
import os
import re
import shutil
import tempfile
import tomllib
from importlib.metadata import version
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError

import viper._subprocess as subprocess

from ._schema import ProtocolModel, RelPath
from .references import GitSource

PACKAGE_PATTERN = re.compile(r"[a-z][a-z0-9_]*\Z")
ROOT_FILES: dict[str, str] = {
    "viper.toml": "[workspace]\nschema_version = 2\n",
    "inputs/.gitkeep": "",
}


class InitError(RuntimeError):
    """Report an invalid target or a failed scaffold write."""


class InitConflict(InitError):
    """Report a scaffold path that conflicts with existing project files."""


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


def resolve_root(root: Path | None = None) -> Path:
    """Return a workspace root with a valid marker at its Git work-tree boundary."""
    resolved = find_root(root if root is not None else Path.cwd())
    marker = resolved / "viper.toml"
    try:
        data = tomllib.loads(marker.read_text(encoding="utf-8"))
        RepositorySettings.model_validate(data.get("workspace", {}))
    except (OSError, tomllib.TOMLDecodeError, ValidationError) as error:
        raise RootError(f"invalid workspace marker: {marker}") from error

    _require_git_work_tree(resolved)
    return resolved


def read_source(root: Path | None = None, *, remote: str = "origin") -> GitSource:
    """Read the checked-out commit and HTTP(S) URL of the selected Git remote.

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
    return GitSource.model_validate({"repository": repository, "commit": commit})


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
    stage_definitions = {
        "build": ("BuildConfig", "build", "result"),
        "embed": ("EmbedConfig", "embed", "embedding"),
        "train": ("TrainConfig", "train", "model"),
        "eval": ("EvalConfig", "eval", "predictions"),
        "diagnostic": ("DiagnosticConfig", "diagnostic", "report"),
    }
    files: dict[str, str] = {
        **ROOT_FILES,
        "inputs/train.csv": "x,y\n1,2\n2,4\n3,6\n",
        ".gitignore": (
            ".viper/*\n"
            "!.viper/pointers/\n"
            "!.viper/pointers/**\n"
            "experiments/**/artifacts/\n"
            "__pycache__/\n"
            ".venv/\n"
            ".pytest_cache/\n"
            "*.egg-info/\n"
        ),
        "README.md": f"""# {package}

This workspace contains one decorated callable for each VIPER stage kind and
a complete starter experiment. The training template copies the sample CSV
into a model artifact and saves a checkpoint. Replace its computation with
your own training algorithm.

## Set up the workspace

Use the environment containing VIPER {viper_version}, the version that
generated this workspace. Install the workspace and its test dependencies:

    python -m pip install -e '.[test]'
    python -m pytest -q

For a new Git repository, initialize Git and select your repository URL.
For an existing repository, retain its configuration. Commit the generated
files after reviewing the changes. Replace the example URL with your own:

    git init
    git remote add origin https://github.com/YOUR_ACCOUNT/YOUR_REPOSITORY.git
    git add .
    git commit -m "Initialize VIPER workspace"

## Run and retrieve an artifact

    python run.py

The driver calls `viper.execution.run()` and prints the run's actual
`resolved.yaml` path. Pass that path as an argument to the reader:

    python inspect_model.py "<printed Run YAML path>"

The reader opens the estimator declared in the frozen plan with
`artifact(run_path).open()`, prints the starter model's CSV contents,
and releases the reader scope. Set the cloud destination and
`storage.offload = true` in `viper.toml` to publish and automatically
release eligible local payloads.

## Customize the experiment

Declare stages, variants, and experiments directly in `run.py`. Edit
the training implementation in `src/{package}/stages/train.py`.
Commit changes before executing a new plan.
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
requires-python = ">=3.11"
dependencies = ["viper-provenance=={viper_version}"]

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
    """Select the delimiter consumed by the prior builder."""

    delimiter: str = ","


class EmbedConfig(ViperEmbedConfig):
    """Select the dimension of the example embedding."""

    dimensions: int = Field(default=2, gt=0)


class TrainConfig(ViperTrainConfig):
    """Select the number of example training passes."""

    epochs: int = Field(default=1, gt=0)


class EvalConfig(ViperEvalConfig):
    """Select the label written beside the example predictions."""

    label: str = "baseline"


class DiagnosticConfig(ViperDiagnosticConfig):
    """Configure the example terminal diagnostic report."""

    include_summary: bool = True
'''
        ),
        f"src/{package}/artifact_loaders/__init__.py": (
            '"""Workspace-owned artifact reconstruction functions."""\n'
        ),
        f"src/{package}/artifact_loaders/bytes_file.py": (
            '''"""Load one file artifact as exact bytes."""

from pathlib import Path


def load(path: Path) -> bytes:
    """Return the complete file contents."""
    return path.read_bytes()
'''
        ),
        f"src/{package}/artifact_loaders/resume_state.py": (
            '''"""Reconstruct the example terminal training state."""

from pathlib import Path

from viper.resume import ResumeState, load_resume_state


def load(path: Path) -> ResumeState:
    """Reconstruct the saved optimizer, RNG, and loader state from exact bytes."""
    return load_resume_state(path)
'''
        ),
        f"src/{package}/metrics/__init__.py": (
            '"""Workspace-owned metric implementations."""\n'
        ),
        f"src/{package}/metrics/eval.py": (
            '''"""Define one recomputed eval metric."""

from viper.metrics import metric


@metric(metric_id="prediction_bytes", mode="stateless")
def prediction_bytes(context) -> float:
    """Return the byte count of the verified prediction artifact."""
    return float(len(context.artifacts["predictions"].read_bytes()))
'''
        ),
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
            stages/train/spec.yaml
            attempts/1/resolved.yaml
            attempts/1/measurements/

The experiment defines the scientific comparison. Variants select
configurations and stages. Each run records one variant and replicate.
Create JOURNAL.md to record hypotheses and observations. VIPER manages
the YAML evidence and physical artifact storage. Open a saved run's
estimator through viper.artifacts.artifact().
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
        "run.py": f'''"""Declare and run the starter experiment."""

from {package}.artifact_loaders.bytes_file import load as load_bytes
from {package}.artifact_loaders.resume_state import load as load_resume_state
from {package}.config import TrainConfig
from {package}.stages.train import train, training_loss
from viper import execution
from viper.authoring import experiment, input, plan, replicate, stage, variant
from viper.config import MetricConfig
from viper.metrics import measure, min
from viper.outputs import TrainOutputs, output
from viper.references import GitFileRef
from viper.repository import read_source, resolve_root
from viper.roles import DataRole
from viper.runtime import LocalEnvSpec, observe_python_env
from viper.storage import publication_status


loss = measure(training_loss, config=MetricConfig())
training = stage(
    train,
    stage_id="train",
    config=TrainConfig(),
    inputs=(input("dataset", path="inputs/train.csv", data_role=DataRole.TRAIN),),
    outputs=TrainOutputs(
        model=output(
            path="model.bin",
            loader=load_bytes,
            data_role=DataRole.TRAIN,
        ),
        resume_state=output(
            path="resume_state.pt",
            loader=load_resume_state,
            data_role=DataRole.TRAIN,
        ),
    ),
    metrics=(loss,),
    objective=min(loss),
)
baseline = variant(
    "baseline",
    stages=(training,),
    estimator=training.outputs["model"],
)
study = experiment(
    experiment_id="starter",
    variants=(baseline,),
    replicates=(replicate(seed=7),),
)


if __name__ == "__main__":
    root = resolve_root()
    source = read_source(root)
    environment = LocalEnvSpec(
        lockfile=GitFileRef(
            repository=source.repository,
            commit=source.commit,
            path="pyproject.toml",
        ),
        python_env=observe_python_env(),
    )
    draft = plan(experiment=study, source=source, env=environment)
    result = execution.run(draft, repository_root=root)
    print("Run ID:", result.run_id)
    print("Run YAML:", result.path)
    if result.publication_path is not None:
        status = publication_status(
            result.publication_path, wait=True, timeout_seconds=600
        )
        if status.status != "complete":
            raise RuntimeError(status.error or status.status)
        print("Publication:", status.status)
''',
        "inspect_model.py": '''"""Read the starter model from its saved run."""

from argparse import ArgumentParser

from viper.artifacts import artifact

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
    for stage, (config_class, decorator, artifact) in stage_definitions.items():
        if stage == "eval":
            input_read = (
                "    payload = b''.join(\n"
                "        context.inputs[name].read_bytes()\n"
                "        for name in sorted(context.inputs)\n"
                "    )\n"
            )
        elif stage == "train":
            input_read = (
                "    source = next(iter(context.inputs.values()))\n"
                "    payload = b''\n"
                "    for _ in range(context.config.epochs):\n"
                "        payload = source.read_bytes()\n"
            )
        else:
            input_read = (
                "    source = next(iter(context.inputs.values()))\n"
                "    payload = source.read_bytes()\n"
            )
        extra_output = ""
        metric_import = ""
        metric_definition = ""
        if stage == "train":
            extra_output = (
                "    save_resume_state(\n"
                "        context.outputs['resume_state'],\n"
                "        ResumeState(\n"
                "            optimizer_state={'state': {}, 'param_groups': []},\n"
                "            main_process_rng=capture_main_process_rng(\n"
                "                context.numpy_generators,\n"
                "                capture_legacy_global=True,\n"
                "            ),\n"
                "            dataloader=DataLoaderResumeState(\n"
                "                configuration=DataLoaderConfiguration(workers=0),\n"
                "                state_dict={'num_yielded': context.config.epochs},\n"
                "            ),\n"
                "        ),\n"
                "    )\n"
                "    context.metrics['training_loss'].record([0.0], epoch=0, step=1)\n"
            )
            metric_import = (
                "from viper.metrics import metric\n"
                "from viper.randomness import capture_main_process_rng\n"
                "from viper.resume import (\n"
                "    DataLoaderConfiguration,\n"
                "    DataLoaderResumeState,\n"
                "    ResumeState,\n"
                "    save_resume_state,\n"
                ")\n"
            )
            metric_definition = '''

@metric(metric_id="training_loss", mode="stateless")
def training_loss(context, values) -> float:
    """Return the mean loss recorded by the example training stage."""
    return float(sum(values) / len(values))
'''
        destination_line = f'    destination = context.outputs["{artifact}"]\n'
        stage_body = f"""{input_read}{destination_line}\
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(payload)
{extra_output}"""
        files[
            f"src/{package}/stages/{stage}.py"
        ] = f'''"""Execute the example {stage} stage."""

from {package}.config import {config_class}
{metric_import}\
from viper.stages import {decorator}
{metric_definition}

@{decorator}(config={config_class})
def {stage}(context) -> None:
    """Write the declared {artifact} output from verified inputs."""
{stage_body}'''
    files[f"src/{package}/stages/__init__.py"] = (
        '"""Workspace-owned decorated stage callables."""\n'
    )
    return files


def _workspace_additions(target: Path, files: dict[str, str]) -> dict[str, str]:
    """Preserve existing project metadata and reject scaffold path collisions."""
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
        files[guide] = (
            files[guide]
            .replace(
                "python -m pip install -e '.[test]'",
                "python -m pip install pytest",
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
    """Add starter files at the selected root, preserving existing project files."""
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
