"""Render versioned links and clone instructions for the package description."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from setuptools import setup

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


setup(
    long_description=_LINK.sub(_published_link, _README),
    long_description_content_type="text/markdown",
)
