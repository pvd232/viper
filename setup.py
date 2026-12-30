"""Build platform wheels with the CPU kernels and the pinned Lean verifiers."""

from __future__ import annotations

import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from setuptools import Distribution, setup
from setuptools.command.bdist_wheel import bdist_wheel
from setuptools.command.build_py import build_py

_ROOT = Path(__file__).parent
_PROJECT = tomllib.loads((_ROOT / "pyproject.toml").read_text())["project"]
_VERSION = _PROJECT["version"]
_TAG = (
    f"preview-{_VERSION}"
    if re.fullmatch(r"\d+\.\d+\.\d+b\d+", _VERSION)
    else f"v{_VERSION}"
)
_BASE = f"https://github.com/pvd232/viper/blob/{_TAG}/"
_LINK = re.compile(r"(?P<label>\[[^\]\n]*\])\((?P<target>[^)\s]+)\)")
_README = (
    (_ROOT / "README.md")
    .read_text(encoding="utf-8")
    .replace(
        "git clone https://github.com/pvd232/viper.git",
        f"git clone --branch {_TAG} https://github.com/pvd232/viper.git",
    )
)


def _published_link(match: re.Match[str]) -> str:
    """Resolve file links against the release tag and preserve external URLs."""
    target = match["target"]
    if urlsplit(target).scheme or target.startswith(("#", "/")):
        return match[0]
    return f"{match['label']}({urljoin(_BASE, target)})"


class _PlatformDistribution(Distribution):
    """Install into platlib even though the compiled programs use no Python ABI."""

    def has_ext_modules(self) -> bool:
        """Mark the wheel as platform-specific."""
        return True


class _Wheel(bdist_wheel):
    """Share one wheel across supported Python versions on each platform."""

    def get_tag(self) -> tuple[str, str, str]:
        """Advertise the native host and the deployment target used at link time."""
        host = super().get_tag()[2]
        if sys.platform == "darwin":
            host = f"macosx_14_0_{platform.machine()}"
        return "py3", "none", host


def _install_proof_modules(lean: Path, destination: Path) -> None:
    """Ship the compiled definitions used by the project-specific Lean proof."""
    root = (lean / ".lake/build/lib/lean").resolve()
    pending = [root / "Portable/Certification/Specification.olean"]
    visited: set[Path] = set()
    while pending:
        module = pending.pop()
        if module in visited or not module.is_relative_to(root):
            continue
        visited.add(module)
        relative = module.relative_to(root)
        output = destination / relative
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(module, output)
        # Ask the pinned toolchain for imports. Its standard library stays
        # with the toolchain, exactly as in a developer checkout.
        deps = subprocess.check_output(
            ["lean", "--deps", str(relative.with_suffix(".lean"))],
            cwd=lean,
            env={**os.environ, "LEAN_PATH": str(root)},
            text=True,
        )
        pending.extend(Path(path) for path in deps.splitlines())


class _BuildPackage(build_py):
    """Bundle compiled artifacts only in installed distributions."""

    def run(self) -> None:
        """Build from the source tree without importing VIPER or its dependencies."""
        super().run()
        if self.editable_mode:
            return
        if sys.platform not in ("darwin", "linux") or sys.byteorder != "little":
            raise RuntimeError(
                "VIPER native wheels require little-endian macOS or Linux"
            )
        target = Path(self.build_lib) / "viper" / "_native"
        target.mkdir(parents=True, exist_ok=True)
        lean = _ROOT / "lean"
        env = os.environ.copy()
        flags = ["-O3", "-std=c11", "-fPIC", "-ffp-contract=off", "-fno-fast-math"]
        if sys.platform == "darwin":
            env["MACOSX_DEPLOYMENT_TARGET"] = "14.0"
            flags.append("-dynamiclib")
        else:
            flags.extend(["-shared", "-pthread"])
        for kernel in ("energy", "radix"):
            source = _ROOT / "src" / "viper" / f"_portable_{kernel}.c"
            subprocess.run(
                [
                    *shlex.split(env.get("CC", "clang")),
                    *flags,
                    str(source),
                    "-o",
                    str(target / f"{kernel}.so"),
                    "-lm",
                ],
                check=True,
                env=env,
            )
        checkers = ("verifyPortableOutput", "verifyScreen")
        subprocess.run(["lake", "build", *checkers], cwd=lean, env=env, check=True)
        subprocess.run(
            [sys.executable, _ROOT / "tools/verify_lean.py", "--build-stage-reuse"],
            env=env,
            check=True,
        )
        shutil.copyfile(
            lean / ".lake/build/bin/stage_reuse.so", target / "stage_reuse.so"
        )
        _install_proof_modules(lean, target / "lean")
        (target / "Methods").mkdir(exist_ok=True)
        for filename in ("Methods/KMeans.lean", "Methods/Metrics.lean"):
            shutil.copyfile(lean / filename, target / filename)
        shutil.copyfile(lean / "VerifyModules.lean", target / "VerifyModules.lean")
        for checker in checkers:
            destination = target / checker
            shutil.copyfile(lean / ".lake/build/bin" / checker, destination)
            destination.chmod(0o755)
        prefix = Path(
            subprocess.check_output(
                ["lean", "--print-prefix"], cwd=lean, text=True, env=env
            ).strip()
        )
        for license_file in ("LICENSE", "LICENSES"):
            shutil.copyfile(prefix / license_file, target / license_file)


setup(
    distclass=_PlatformDistribution,
    cmdclass={"build_py": _BuildPackage, "bdist_wheel": _Wheel},
    long_description=_LINK.sub(_published_link, _README),
    long_description_content_type="text/markdown",
)
