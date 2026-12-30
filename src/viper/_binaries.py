"""Resolve trusted runtime binaries within the installed distribution."""

import ctypes as ct
from functools import cache
from pathlib import Path

_PACKAGE = Path(__file__).resolve().parent
_ROOT = _PACKAGE.parents[1]


def packaged(name: str) -> Path | None:
    """Only source checkouts may use Lake and developer build directories."""
    if _PACKAGE.parent.name == "src" and (_ROOT / "lean/lean-toolchain").is_file():
        return None
    return _PACKAGE / "_native" / name


def checker(name: str) -> Path:
    """Never search PATH or a project's working directory for a verifier."""
    return packaged(name) or _ROOT / "lean/.lake/build/bin" / name


def proof_modules() -> Path:
    """Use the Lean definitions shipped with this checker for project proofs."""
    return packaged("lean") or _ROOT / "lean/.lake/build/lib/lean"


@cache
def _stage_library() -> ct.CDLL:
    """Load the scalar Lean export once, using only VIPER's own library."""
    lib = ct.CDLL(str(checker("stage_reuse.so")))
    # Lean emits three UInt32 stage IDs and five unboxed Bool arguments.
    # The default ctypes return type would discard the producer's upper word.
    lib.viper_result_pair_v2.argtypes = (ct.c_uint32,) * 3 + (ct.c_uint8,) * 5
    lib.viper_result_pair_v2.restype = ct.c_uint64
    return lib


def result_pair(
    owner: int,
    source: int,
    consumer: int,
    *,
    producer_stage: bool,
    consumer_stage: bool,
    dependencies: bool,
    array: bool,
    specification: bool,
) -> tuple[int, int] | None:
    """Ask Lean which stages this metric and input require in this attempt."""
    word = _stage_library().viper_result_pair_v2(
        owner,
        source,
        consumer,
        producer_stage,
        consumer_stage,
        dependencies,
        array,
        specification,
    )
    # Inverse of StageProvenance.resultPair. Only real stages receive positive IDs.
    return divmod(word, 1 << 32) if word else None
