"""Resolve trusted runtime binaries within the installed distribution."""

import ctypes as ct
from functools import cache, lru_cache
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
    """Load the proved decision once. Only unboxed integers cross this boundary."""
    lib = ct.CDLL(str(checker("stage_reuse.so")))
    # ctypes defaults to a signed C int, which would truncate the high bits.
    lib.viper_required_mask_v1.argtypes = (ct.c_uint64, ct.c_uint64)
    lib.viper_required_mask_v1.restype = ct.c_uint64
    return lib


@lru_cache(maxsize=128)
def required_stages(
    names: tuple[str, ...], edges: tuple[tuple[str, str], ...]
) -> frozenset[str]:
    """Translate a frozen graph to 64-stage blocks and decode Lean's decisions."""
    if not edges:
        return frozenset()

    # Positions are local to this call. Receipts and catalog keys keep their names.
    ids = {name: i for i, name in enumerate(names)}
    blocks = (len(names) + 63) // 64
    producers = [0] * blocks
    consumers = [0] * blocks
    for source, target in edges:
        # Each endpoint can belong to a different block. Repeated edges set
        # the same bit, so several inputs from one producer are harmless.
        block, bit = divmod(ids[source], 64)
        producers[block] |= 1 << bit
        block, bit = divmod(ids[target], 64)
        consumers[block] |= 1 << bit

    decide = _stage_library().viper_required_mask_v1
    required = set()
    for block, (p, c) in enumerate(zip(producers, consumers, strict=True)):
        mask = decide(p, c)
        start = 64 * block
        for bit, name in enumerate(names[start : start + 64]):
            if mask & (1 << bit):
                required.add(name)
    return frozenset(required)
