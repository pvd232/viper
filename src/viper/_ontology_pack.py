"""The immutable ontology pack format carried by ordinary VIPER snapshots."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from .evidence import VerificationError
from .references import SnapshotFileRef

PREFIX = ".viper/ontology/"
DISCOVERY = "ontology/packs"
HEADER = b'["viper-ontology",1]\n'
Binding = tuple[str, str, int, str]
RELATIONS = frozenset(
    (
        "assignment",
        "execution",
        "worker",
        "result",
        "history",
        "check",
        "authorization",
        "portable",
        "diagnostic",
    )
)


def encode(value: object) -> bytes:
    """Encode a canonical line, independent of host and SQLite representation."""
    return (
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        + b"\n"
    )


def is_digest(value: object) -> bool:
    """Check the canonical SHA-256 spelling."""
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


@dataclass(frozen=True)
class PackIndex:
    """List exact records and ordered bindings, without downloading record bodies."""

    payload: str
    records: tuple[str, ...]
    bindings: tuple[Binding, ...]

    def encode(self) -> bytes:
        """The canonical index is itself a verified snapshot member."""
        return encode(
            ["viper-ontology-index", 1, self.payload, self.records, self.bindings]
        )

    @classmethod
    def decode(cls, raw: bytes, member: SnapshotFileRef, payload: str) -> PackIndex:
        """Authenticate the index against its snapshot member and pack address."""
        if len(raw) != member.bytes or hashlib.sha256(raw).hexdigest() != member.sha256:
            raise VerificationError("ontology index differs from its snapshot")
        try:
            magic, version, address, records, bindings = json.loads(raw)
            if (magic, version, address) != ("viper-ontology-index", 1, payload):
                raise ValueError("different ontology pack")
            if not isinstance(records, list) or not all(is_digest(x) for x in records):
                raise ValueError("invalid record digest")
            if records != sorted(set(records)):
                raise ValueError("duplicate or unordered records")
            rows: list[Binding] = []
            if not isinstance(bindings, list):
                raise ValueError("invalid bindings")
            for relation, owner, position, digest in bindings:
                if (
                    relation not in RELATIONS
                    or not isinstance(owner, str)
                    or not owner
                    or type(position) is not int
                    or position < 0
                    or not is_digest(digest)
                ):
                    raise ValueError("invalid binding")
                rows.append((relation, owner, position, digest))
            if rows != sorted(rows) or len({row[:3] for row in rows}) != len(rows):
                raise ValueError("duplicate or unordered bindings")
            result = cls(address, tuple(records), tuple(rows))
            if result.encode() != raw or not (result.records or result.bindings):
                raise ValueError("noncanonical or empty index")
            return result
        except (ValueError, TypeError, KeyError) as exc:
            raise VerificationError("invalid ontology pack index") from exc


def pack_members(
    members: tuple[SnapshotFileRef, ...],
) -> tuple[SnapshotFileRef, SnapshotFileRef] | None:
    """Recognize a reserved snapshot only if both exact members are present."""
    reserved = tuple(member for member in members if member.path.startswith(PREFIX))
    if not reserved:
        return None
    if len(members) == 2 and len(reserved) == 2:
        index, payload = reserved
        if (
            payload.path == f"{PREFIX}packs/{payload.sha256}.jsonl"
            and index.path == f"{PREFIX}indexes/{payload.sha256}.json"
        ):
            return payload, index
    raise VerificationError("invalid reserved ontology snapshot")
