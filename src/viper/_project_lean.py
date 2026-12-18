"""Admit a project definition and keep one isolated Lean evaluator per stage."""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import os
import re
import select
import subprocess
import sys
import tempfile
import textwrap
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ._metric_signature import project_is_stub, project_parameters
from .specifications import LeanDefinition

_VERSION = "4.37.0"
_TOOLCHAIN = Path.home() / ".elan/toolchains" / f"leanprover--lean4---v{_VERSION}"
_RUNNER = Path(__file__).with_name("_lean_metric")
_BWRAP = "/usr/bin/bwrap"
# Include the kernel's primitive roots on both sides of Comparator.
_ROOTS = (
    "semiOutParam autoParam optParam outParam String.mk eagerReduce Char.ofNat "
    "String.ofList Nat.shiftRight Nat.shiftLeft Nat.xor Nat.lor Nat.land Nat.gcd "
    "Nat.brecOn Nat.below Nat.casesOn Nat.rec Unit.unit instOfNatNat Unit Nat "
    "OfNat.ofNat Nat.succ HMul.hMul instMulNat instHAdd PProd HAdd.hAdd "
    "instAddNat instHMul Eq.refl Eq Nat.add Nat.mul Nat.sub Nat.div Nat.mod "
    "instSubNat instHSub Nat.beq Nat.ble Nat.pred Nat.pow "
    "Int Int.ofNat Int.negSucc Int.instAdd Int.instMul Int.instSub Int.instNegInt "
    "Neg.neg instOfNat Zero.ofOfNat0 Int.natAbs Int.toNat List List.nil List.cons "
    "List.foldl List.length List.map List.zipWith List.sum List.casesOn "
    "List.brecOn List.below List.rec"
).split()
_LIMIT = 32 * 1024 * 1024
_MAX_INT = 2**53 - 1


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _policy() -> str:
    """Include the trusted compiler adapter and primitive vocabulary in the plan."""
    return _sha(
        json.dumps(
            [
                _VERSION,
                _ROOTS,
                _sha(Path(__file__).read_bytes()),
                *(
                    _sha((_RUNNER / name).read_bytes())
                    for name in ("ViperNat.lean", "Run.lean")
                ),
            ]
        ).encode()
    )


@dataclass(frozen=True)
class ProjectPlan:
    """Immutable, unverified measurement. Planning only reads source bytes."""

    spec: LeanDefinition
    identity: str
    parameters: tuple[tuple[str, str], ...]
    python_sha256: str | None
    eligible = False
    reason = "unverified_lean"

    @classmethod
    def bind(cls, fn: Callable[..., Any], spec: LeanDefinition) -> ProjectPlan:
        """Pin source and execution policy separately from the stage occurrence."""
        if spec.fingerprint() != spec.sha256:
            raise ValueError("project Lean source differs from its pin")
        source = textwrap.dedent(inspect.getsource(fn))
        declaration = ast.parse(source).body[0]
        if not isinstance(declaration, ast.FunctionDef):
            raise ValueError("expected a project Lean function")
        parameters = project_parameters(declaration)
        digest = None if project_is_stub(declaration) else _sha(source.encode())
        identity = _identity(spec, parameters, digest)
        return cls(spec, identity, parameters, digest)

    def argument(self, *args: Any, **kwargs: Any) -> bytes:
        """Bind in declaration order and encode scalars as singleton rows."""
        if len(args) + len(kwargs) != len(self.parameters):
            raise ValueError("unexpected Lean arguments")
        worker = _active.get().get(self.identity)
        rows = []
        count = 0
        for index, (name, kind) in enumerate(self.parameters):
            if index < len(args):
                value = args[index]
            elif name in kwargs:
                value = kwargs[name]
            else:
                raise ValueError("unexpected Lean arguments")
            if kind == "int":
                row = (value,)
            else:
                if type(value) is not (list if kind == "list[int]" else tuple):
                    raise ValueError("expected the declared integer vector type")
                row = value
            count += len(row)
            if count > 65536:
                raise ValueError("Lean input exceeds 65536 integers")
            # Take one snapshot, then validate and serialize those same values.
            frozen = tuple(row)
            natural = worker is not None and worker.domains[index].startswith("nat")
            for x in frozen:
                if type(x) is not int or abs(x) > _MAX_INT:
                    raise ValueError("expected an exact integer within 53 bits")
                if natural and x < 0:
                    raise ValueError("expected a nonnegative Lean natural")
            rows.append(frozen)
        return json.dumps(rows, separators=(",", ":")).encode()

    def evaluate(self, *args: Any, **kwargs: Any) -> tuple[int, tuple[str, ...]]:
        """Dispatch validated inputs without invoking project Python."""
        value = self.argument(*args, **kwargs)
        worker = _active.get().get(self.identity)
        if worker is None:
            raise ValueError("Lean metric requires an admitted stage evaluator")
        result = worker.call(value)
        return result, (
            self.spec.sha256,
            worker.challenge,
            worker.solution,
            _sha(value),
            _sha(str(result).encode()),
        )


def _identity(
    spec: LeanDefinition,
    parameters: tuple[tuple[str, str], ...],
    python_sha256: str | None,
) -> str:
    """Keep direct calls and checks of distinct Python implementations separate."""
    fields = [spec.sha256, _policy(), parameters]
    if python_sha256 is not None:
        fields.extend(("python-fallback", python_sha256))
    return _sha(json.dumps(fields).encode())


def _limited(argv: list[str]) -> list[str]:
    return [
        "/usr/bin/prlimit",
        "--cpu=120",
        f"--fsize={_LIMIT}",
        "--as=17179869184",
        "--core=0",
        "--",
        *argv,
    ]


def _sandbox(folder: Path, *args: str) -> list[str]:
    """Expose a read-only toolchain and one private input directory."""
    return _limited(
        [
            _BWRAP,
            "--unshare-all",
            "--die-with-parent",
            "--new-session",
            "--cap-drop",
            "ALL",
            "--clearenv",
            "--setenv",
            "PATH",
            "/lean/bin:/usr/bin",
            "--setenv",
            "LEAN_PATH",
            "/work",
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "LEAN_NUM_THREADS",
            "2",
            "--ro-bind",
            "/usr",
            "/usr",
            "--symlink",
            "usr/bin",
            "/bin",
            "--symlink",
            "usr/lib",
            "/lib",
            "--symlink",
            "usr/lib64",
            "/lib64",
            "--ro-bind",
            str(_TOOLCHAIN),
            "/lean",
            "--ro-bind",
            str(folder),
            "/work",
            "--chdir",
            "/work",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--size",
            str(_LIMIT * 2),
            "--tmpfs",
            "/tmp",
            "--",
            *args,
        ]
    )


def _run(root: Path, argv: list[str]) -> bytes:
    """Bound helper output and reject failed commands, including sandbox failures."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        completed = subprocess.run(
            argv,
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            env={
                "PATH": f"{_TOOLCHAIN}/bin:/usr/bin:/bin",
                "HOME": str(root),
                "COMPARATOR_BWRAP": _BWRAP,
                "LEAN_NUM_THREADS": "2",
            },
            timeout=150,
        )
        out.seek(0)
        data = out.read(_LIMIT + 1)
        if completed.returncode or len(data) > _LIMIT:
            err.seek(0)
            detail = err.read(800) or data[:1000]
            raise ValueError(f"Lean admission failed: {detail!r}")
        return data


def _export(root: Path, name: str, source: bytes, spec: LeanDefinition) -> bytes:
    """Build untrusted sources inside disposable storage. Only export data leaves."""
    folder = root / name
    folder.mkdir()
    (folder / f"{name}.lean").write_bytes(source)
    return _run(
        root,
        _sandbox(
            folder,
            "/bin/sh",
            "-ec",
            'cd /tmp; cp "/work/$1.lean" .; lean -o "$1.olean" "$1.lean" >&2; '
            'export LEAN_PATH=/tmp; exec leanexport "$@"',
            "export",
            name,
            "--",
            spec.definition,
            *spec.theorems,
            *_ROOTS,
        ),
    )


def _compare(root: Path, spec: LeanDefinition) -> None:
    """Use a fresh dependency-free Lake project and only the two captured exports."""
    (root / "lakefile.toml").write_text('name = "admission"\n')
    (root / "lake-manifest.json").write_text(
        json.dumps(
            {
                "version": "1.3.0",
                "packagesDir": ".lake/packages",
                "packages": [],
                "name": "admission",
                "lakeDir": ".lake",
                "fixedToolchain": False,
            }
        )
    )
    (root / "comparator.json").write_text(
        json.dumps(
            {
                "challenge_module": "Challenge",
                "solution_module": "Solution",
                "definition_names": [spec.definition],
                "theorem_names": spec.theorems,
                "permitted_axioms": [],
            }
        )
    )
    report = json.loads(
        _run(
            root,
            _limited(
                [
                    str(_TOOLCHAIN / "bin/lake"),
                    "comparator",
                    "--json",
                    "--challenge-from-export",
                    "Challenge.ndjson",
                    "--solution-from-export",
                    "Solution.ndjson",
                ]
            ),
        )
    )
    checks = report["report"]
    if (
        report["sandboxed"] is not True
        or report["judgement"] != "accepted"
        or checks["config"]["definition_names"] != [spec.definition]
        or checks["config"]["theorem_names"] != list(spec.theorems)
        or checks["config"]["permitted_axioms"] != []
        or any(
            check["judgement"] != "success"
            for check in (
                checks["check_axioms"],
                checks["compare_statements"],
                checks["kernel_reports"]["Lean default"],
            )
        )
    ):
        raise ValueError("Lean Comparator rejected the declaration")


@dataclass
class _Worker:
    child: subprocess.Popen[bytes]
    challenge: str
    solution: str
    domains: tuple[str, ...] = ()
    failed: bool = False

    def read(self) -> bytes:
        stream = self.child.stdout
        deadline = time.monotonic() + 90
        line = bytearray()
        while stream is not None and len(line) < 128:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([stream], [], [], remaining)[0]:
                raise ValueError("Lean evaluator unavailable")
            chunk = os.read(stream.fileno(), 128 - len(line))
            if not chunk:
                break
            line.extend(chunk)
            if b"\n" in chunk:
                return bytes(line)
        return b""

    def call(self, value: bytes) -> int:
        if self.failed or self.child.stdin is None:
            raise ValueError("Lean evaluator closed")
        self.failed = True
        key = uuid.uuid4().hex.encode()
        # Vector requests can exceed pipe capacity. Bound each write and the
        # total time spent waiting for the worker to consume this request.
        pending = memoryview(key + b" " + value + b"\n")
        deadline = time.monotonic() + 90
        fd = self.child.stdin.fileno()
        while pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([], [fd], [], remaining)[1]:
                raise ValueError("Lean evaluator unavailable")
            pending = pending[os.write(fd, pending[: select.PIPE_BUF]) :]
        match = re.fullmatch(key + rb" (0|-?[1-9][0-9]{0,15})\n", self.read())
        if not match or abs(int(match[1])) > _MAX_INT:
            raise ValueError("invalid or inexact Lean result")
        self.failed = False
        return int(match[1])


@contextmanager
def _start(plan: ProjectPlan) -> Iterator[_Worker]:
    spec = plan.spec
    sources = spec.snapshot()
    if spec.digest(sources) != spec.sha256 or plan.identity != _identity(
        spec, plan.parameters, plan.python_sha256
    ):
        raise ValueError("Lean source or evaluator policy changed")
    if sys.platform != "linux" or not Path(_BWRAP).is_file():
        raise ValueError("Lean admission requires Linux and /usr/bin/bwrap")
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="viper-lean-") as tmp:
        root = Path(tmp)
        version = _run(root, [str(_TOOLCHAIN / "bin/lean"), "--version"])
        if not version.startswith(f"Lean (version {_VERSION},".encode()):
            raise ValueError("unexpected Lean toolchain")
        challenge = _export(root, "Challenge", sources[0], spec)
        solution = _export(root, "Solution", sources[1], spec)
        (root / "Challenge.ndjson").write_bytes(challenge)
        (root / "Solution.ndjson").write_bytes(solution)
        _compare(root, spec)
        # Reuse the bytes compared above. Never load a project .olean or executable.
        work = root / "worker"
        work.mkdir()
        (work / "Solution.ndjson").write_bytes(solution)
        (work / "entry").write_text(spec.definition)
        (work / "Init.ndjson").write_bytes(
            _run(
                root,
                _limited(
                    [
                        str(_TOOLCHAIN / "bin/leanexport"),
                        "Init",
                        "--",
                        *_ROOTS,
                    ]
                ),
            )
        )
        for name in ("ViperNat.lean", "Run.lean"):
            (work / name).write_bytes((_RUNNER / name).read_bytes())
        _run(
            work,
            _limited(
                [
                    str(_TOOLCHAIN / "bin/lean"),
                    "-o",
                    "ViperNat.olean",
                    "ViperNat.lean",
                ]
            ),
        )
        with subprocess.Popen(
            _sandbox(work, "lean", "--run", "Run.lean"),
            cwd=root,
            env={"PATH": "/usr/bin:/bin"},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            bufsize=0,
        ) as child:
            worker = _Worker(child, _sha(challenge), _sha(solution))
            try:
                ready = re.fullmatch(
                    rb"ready ((?:nat|int)s?(?:,(?:nat|int)s?){0,15})\n", worker.read()
                )
                if not ready:
                    raise ValueError("Lean replay or compilation failed")
                worker.domains = tuple(ready[1].decode().split(","))
                if tuple(d.endswith("s") for d in worker.domains) != tuple(
                    kind != "int" for _, kind in plan.parameters
                ):
                    raise ValueError("Python and Lean parameter shapes disagree")
                yield worker
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait()


_active: ContextVar[dict[str, _Worker]] = ContextVar("lean_workers", default={})


@contextmanager
def project_service(plans: tuple[ProjectPlan, ...]) -> Iterator[None]:
    """Admit all definitions before entering the stage and close them on exit."""
    with ExitStack() as stack:
        workers = {}
        for plan in plans:
            if plan.identity not in workers:
                workers[plan.identity] = stack.enter_context(_start(plan))
        token = _active.set(workers)
        try:
            yield
        finally:
            _active.reset(token)
