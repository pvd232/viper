"""Authenticate complete groups from a checked source using a detached Merkle root."""

from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from struct import Struct

import numpy as np

from ._cloud import canonical_json_bytes
from ._portable_plan import Formula
from ._portable_projection import (
    BoundPin,
    Member,
    Pin,
    Projection,
    Selection,
    checked_source,
)
from .evidence import VerificationError

_N = Struct("<Q")
_Key = tuple[int, int]
_Queries = tuple[Selection, ...]
_Missing = Callable[[int, int], bytes]


@dataclass(frozen=True, slots=True)
class Demand:
    """Trusted call description. Only the separate proof comes from the supplier."""

    ordinal: int
    pin: Pin
    root: bytes
    fields: tuple[Formula, ...]
    bindings: tuple[tuple[str, Selection], ...]


def _keys(qs: _Queries, tensor: bool) -> list[_Key]:
    """Deduplicate transport only. The outer selection sequence remains untouched."""
    if type(qs) is not tuple:
        raise VerificationError("VR-MAP invalid selections")
    found: set[_Key] = set()
    for q in qs:
        if (
            type(q) is not Selection
            or type(q.restart) is not int
            or not 0 <= q.restart < (1 << 64)
            or type(q.keys) is not tuple
            or not q.keys
            or any(
                type(k) is not int or not -(1 << 63) <= k < (1 << 64) for k in q.keys
            )
            or (tensor and len(q.keys) != 1)
            or len(set(q.keys)) != len(q.keys)
        ):
            raise VerificationError("VR-MAP invalid selection")
        found.update((q.restart, k) for k in q.keys)
    return sorted(found)


def _leaf(key: _Key, data: bytes) -> bytes:
    """Bind restart and label to one complete sequence of column and word records."""
    h = sha256(f"VIPER/bank/1/leaf/{key[0]}/{key[1]}/".encode("ascii"))
    h.update(data)
    return h.digest()


def _root(identity: str, count: int, tree: bytes) -> bytes:
    """Bind the checked producer, interpretation and tree size to the root."""
    return sha256(
        b"VIPER/bank/1/root/" + bytes.fromhex(identity) + _N.pack(count) + tree
    ).digest()


def _fold(
    n: int,
    leaves: dict[int, bytes],
    missing: _Missing,
    save: dict[tuple[int, int], bytes] | None = None,
) -> bytes:
    """Visit a covered leaf or consume exactly one digest per untouched subtree."""
    positions = iter(leaves)
    cursor = next(positions, n)

    def walk(lo: int, hi: int) -> bytes:
        """Use two adjacent leaf depths. Place the deeper leaves on the right."""
        nonlocal cursor
        if lo == hi:
            return sha256(b"VIPER/bank/1/empty").digest()
        if cursor >= hi:
            return missing(lo, hi)
        if hi - lo == 1:
            digest = leaves[lo]
            cursor = next(positions, n)
        else:
            # Start from a perfect tree, expanding its rightmost leaves first.
            # The right half can hold at most half_capacity leaves.
            half_capacity = 1 << ((hi - lo - 1).bit_length() - 1)
            mid = lo + max(half_capacity // 2, hi - lo - half_capacity)
            digest = sha256(
                b"VIPER/bank/1/node/" + walk(lo, mid) + walk(mid, hi)
            ).digest()
        if save is not None:
            save[lo, hi] = digest
        return digest

    return walk(0, n)


def issue(pin: BoundPin, artifact: bytes) -> tuple[bytes, Callable[[_Queries], bytes]]:
    """Replay the complete source once. Retain the returned root independently."""
    source = checked_source(pin, artifact)
    groups: dict[_Key, bytearray] = {}
    for r, (labels, rows) in enumerate(zip(source.labels, source.words, strict=True)):
        for j, (label, row) in enumerate(zip(labels, rows, strict=True)):
            body = groups.setdefault((r, label), bytearray())
            body.extend(_N.pack(j))
            body.extend(np.asarray(row, dtype="<u4").tobytes())

    keys = sorted(groups)
    n = len(keys)
    payloads = {k: (i, bytes(groups[k])) for i, k in enumerate(keys)}
    nodes: dict[tuple[int, int], bytes] = {}
    leaves = {i: _leaf(k, data) for k, (i, data) in payloads.items()}
    tree = _fold(n, leaves, lambda i, j: nodes[i, j], nodes)
    root = _root(source.identity, n, tree)
    tensor, stride = source.tensor, 8 + 4 * len(source.axis)

    # When sorted matrix keys already name columns in order, the worker can
    # derive every column number from the request. Keep one canonical encoding.
    ordered = not tensor and all(
        _N.unpack_from(data)[0] == i for i, data in payloads.values()
    )

    def disclose(qs: _Queries) -> bytes:
        """Send the union once, followed by the canonical frontier in tree order."""
        selected = _keys(qs, tensor)
        if ordered and selected == keys:
            return b"".join(payloads[k][1][8:] for k in selected)
        chunks = [_N.pack(n)]
        chosen = {}
        for k in selected:
            if k not in payloads:
                raise VerificationError("VR-MAP absent bank key")
            i, data = payloads[k]
            chosen[i] = leaves[i]
            if len(selected) < n:
                chunks.append(_N.pack(i))
            if tensor:
                chunks.append(_N.pack(len(data) // stride))
            chunks.append(data)

        def emit(i: int, j: int) -> bytes:
            """Supply the unique omitted subtree digest without disclosing its data."""
            chunks.append(nodes[i, j])
            return nodes[i, j]

        if len(chosen) < n:
            _fold(n, chosen, emit)
        return b"".join(chunks)

    return root, disclose


def verify(pin: Pin, root: bytes, qs: _Queries, packet: bytes) -> Projection:
    """Open only the requested complete groups against a separately trusted root."""
    if (
        type(pin) is not Pin
        or type(root) is not bytes
        or len(root) != 32
        or type(packet) is not bytes
    ):
        raise VerificationError("VR-MAP invalid bank evidence")
    tensor = pin.interpretation == "tensor-v1"
    selected = _keys(qs, tensor)
    identity = sha256(canonical_json_bytes(pin)).hexdigest()
    stride = 8 + 4 * len(pin.axis)
    pos = 0

    def take(size: int) -> bytes:
        """Reject impossible lengths before allocating or decoding any row."""
        nonlocal pos
        if size > len(packet) - pos:
            raise VerificationError("VR-MAP truncated bank packet")
        pos += size
        return packet[pos - size : pos]

    def number() -> int:
        """Read one unsigned little-endian 64-bit field."""
        return int(_N.unpack(take(8))[0])

    # The expected payload length distinguishes the dense encoding. A false
    # guess must still reproduce the original independently issued root.
    dense = (
        not tensor
        and len(selected) == pin.shape[0]
        and len(packet) == len(selected) * (stride - 8)
    )
    n = len(selected) if dense else number()
    if n < len(selected):
        raise VerificationError("VR-MAP impossible group count")
    last = -1
    leaves: dict[int, bytes] = {}
    bodies = {}
    for rank, k in enumerate(selected):
        i = number() if len(selected) < n else rank
        if not last < i < n:
            raise VerificationError("VR-MAP unordered leaf position")
        last = i
        count = number() if tensor else 1
        if count == 0:
            raise VerificationError("VR-MAP empty group")
        data = _N.pack(rank) + take(stride - 8) if dense else take(count * stride)
        leaves[i] = _leaf(k, data)
        bodies[k] = data

    tree = _fold(n, leaves, lambda _i, _j: take(32))
    if pos != len(packet) or _root(identity, n, tree) != root:
        raise VerificationError("VR-MAP wrong bank proof")

    if (
        not tensor
        and not dense
        and len(selected) == n
        and all(_N.unpack_from(data)[0] == i for i, data in enumerate(bodies.values()))
    ):
        raise VerificationError("VR-MAP redundant bank metadata")

    # No untrusted group becomes a numerical operand before root comparison.
    decoded: dict[_Key, tuple[Member, ...]] = {}
    for (restart, label), data in bodies.items():
        decoded[restart, label] = tuple(
            Member(
                restart=restart,
                column=_N.unpack_from(data, j)[0],
                label=label,
                words=tuple(
                    np.frombuffer(
                        data, dtype="<u4", count=len(pin.axis), offset=j + 8
                    ).tolist()
                ),
            )
            for j in range(0, len(data), stride)
        )
    groups = []
    for q in qs:
        group = tuple(m for k in q.keys for m in decoded[q.restart, k])
        if any(a.column >= b.column for a, b in zip(group, group[1:])):
            raise VerificationError("VR-MAP keys outside source order")
        groups.append(group)
    return Projection(
        identity=identity, axis=pin.axis, selection=qs, groups=tuple(groups)
    )
