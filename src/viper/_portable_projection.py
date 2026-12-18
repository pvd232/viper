"""Authenticate NPZ source tables and replay their original occurrences in Lean."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Literal
from zipfile import BadZipFile, ZipFile

import numpy as np
from pydantic import ConfigDict, StrictInt, TypeAdapter

from ._cloud import canonical_json_bytes
from ._entity_resolution import EntitySource
from ._file_identity import identify_path
from ._occurrence import Natural
from ._portable_checker import replay
from ._schema import SHA256, NonEmptyStr, ProtocolModel
from .evidence import VerificationError
from .ids import OutputName, RunId, StageId
from .references import _FileIdentity


class Pin(ProtocolModel):
    """Caller-approved provenance and interpretation, independent of worker data."""

    model_config = ConfigDict(strict=True)
    run: RunId
    attempt: Natural
    stage: StageId
    output: OutputName
    artifact: _FileIdentity
    inventory: _FileIdentity
    checker: _FileIdentity
    interpretation: Literal["matrix-v1", "tensor-v1"]
    axis_field: NonEmptyStr
    label_field: NonEmptyStr
    value_field: NonEmptyStr
    axis: tuple[NonEmptyStr, ...]
    shape: tuple[Natural, ...]
    label_dtype: NonEmptyStr
    labels_sha256: SHA256
    values_sha256: SHA256
    declaration_sha256: SHA256

    @classmethod
    def from_producer(
        cls,
        producer: EntitySource,
        inventory: _FileIdentity,
        *,
        checker: Path,
        interpretation: Literal["matrix-v1", "tensor-v1"],
        axis_field: str,
        label_field: str,
        value_field: str,
        axis: tuple[str, ...],
        shape: tuple[int, ...],
        labels_sha256: str,
        values_sha256: str,
        label_dtype: str = "<i4",
        expected_checker: _FileIdentity | None = None,
    ) -> BoundPin:
        """Bind the independently recovered producer and publication identity once."""
        _, run, attempt, stage, output, _, declaration = producer.scope()
        binary = checker.absolute()
        identity, _ = identify_path(binary, expected=expected_checker)
        return BoundPin(
            cls(
                run=run,
                attempt=attempt,
                stage=stage,
                output=output,
                declaration_sha256=declaration,
                artifact=producer._identity(),
                inventory=inventory,
                checker=identity,
                interpretation=interpretation,
                axis_field=axis_field,
                label_field=label_field,
                value_field=value_field,
                axis=axis,
                shape=shape,
                labels_sha256=labels_sha256,
                values_sha256=values_sha256,
                label_dtype=label_dtype,
            ),
            binary,
        )


@dataclass(frozen=True, slots=True)
class BoundPin:
    """Keep the executable location separate from the portable pin digest."""

    pin: Pin
    checker: Path


class Selection(ProtocolModel):
    """One matrix key list or one assignment label at a zero-based restart."""

    model_config = ConfigDict(strict=True)
    restart: Natural
    keys: tuple[StrictInt, ...]

    @classmethod
    def tensor(cls, restart: int, label: int) -> Selection:
        """Convert an external one-based restart to a zero-based source index."""
        if type(restart) is not int or restart < 1:
            raise VerificationError("VR-MAP expected a positive restart")
        return cls(restart=restart - 1, keys=(label,))


class Member(ProtocolModel):
    """One vector with its original coordinates and unmodified binary32 words."""

    restart: Natural
    column: Natural
    label: StrictInt
    words: tuple[Natural, ...]


class Projection(ProtocolModel):
    """Transport every use, including repeated occurrences in distinct groups."""

    identity: SHA256
    axis: tuple[str, ...]
    selection: tuple[Selection, ...]
    groups: tuple[tuple[Member, ...], ...]

    def to_bytes(self) -> bytes:
        """Encode the complete ordered reply for storage or replay."""
        return canonical_json_bytes(self)

    def read(self, use: int, index: int) -> Member:
        """Read only a valid local position, without Python negative indexing."""
        if type(use) is not int or type(index) is not int or min(use, index) < 0:
            raise VerificationError("VR-MAP invalid local index")
        try:
            return self.groups[use][index]
        except IndexError as exc:
            raise VerificationError("VR-MAP unknown local index") from exc


class _Source(ProtocolModel):
    """Shape-checked raw tables for the Lean source interpreter."""

    identity: SHA256
    tensor: bool
    axis: tuple[str, ...]
    width: Natural
    labels: tuple[tuple[StrictInt, ...], ...]
    words: tuple[tuple[tuple[Natural, ...], ...], ...]


_selection = TypeAdapter(tuple[Selection, ...])


def _source(pin: Pin, artifact: bytes, inventory: _FileIdentity) -> _Source:
    """Read named NPY members once from the exact pinned archive."""
    if (
        type(artifact) is not bytes
        or pin.attempt < 1
        or _FileIdentity._from_bytes(artifact) != pin.artifact
        or inventory != pin.inventory
    ):
        raise ValueError("producer or file identity mismatch")
    names = (pin.axis_field, pin.label_field, pin.value_field)
    with ZipFile(BytesIO(artifact)) as archive:
        files = archive.namelist()
        if len(set(names)) != 3 or any(
            files.count(f"{name}.npy") != 1 or name in files for name in names
        ):
            raise ValueError("ambiguous NPZ columns")
        arrays = []
        for name in names:
            with archive.open(f"{name}.npy") as stream:
                arrays.append(np.lib.format.read_array(stream, allow_pickle=False))
                if stream.read(1):
                    raise ValueError("trailing array data")
        axis, labels, values = arrays
    tensor = pin.interpretation == "tensor-v1"
    if (
        values.dtype.str != "<f4"
        or values.ndim != (3 if tensor else 2)
        or values.shape != pin.shape
        or labels.shape != values.shape[:-1]
        or labels.dtype.kind not in "iu"
        or labels.dtype.str != pin.label_dtype
        or axis.dtype.kind != "U"
        or axis.shape != (values.shape[-1],)
        or tuple(axis.tolist()) != pin.axis
        or hashlib.sha256(labels.tobytes()).hexdigest() != pin.labels_sha256
        or hashlib.sha256(values.tobytes()).hexdigest() != pin.values_sha256
    ):
        raise ValueError("invalid source representation or digest")
    if not tensor:
        labels, values = labels[None], values[None]
    return _Source(
        identity=_FileIdentity._from_bytes(canonical_json_bytes(pin)).sha256,
        tensor=tensor,
        axis=pin.axis,
        width=values.shape[1],
        labels=labels.tolist(),
        words=values.view("<u4").tolist(),
    )


def _checked(
    pin: Pin | BoundPin,
    artifact: bytes,
    selection: tuple[Selection, ...],
    reply: bytes | None,
    inventory: bytes | None = None,
    checker: Path | None = None,
) -> tuple[Projection, _Source]:
    """Compare Python enumeration and the independent Lean source-order scan."""
    try:
        publication = (
            _FileIdentity._from_bytes(inventory) if inventory is not None else None
        )
        if isinstance(pin, BoundPin):
            checker = checker or pin.checker
            pin = pin.pin
            publication = publication or pin.inventory
        if publication is None:
            raise ValueError("missing authenticated inventory")
        if checker is None:
            raise ValueError("missing checker")
        pin = Pin.model_validate_json(canonical_json_bytes(pin))
        selection = _selection.validate_json(
            _selection.dump_json(selection), strict=True
        )
        source = _source(pin, artifact, publication)
        groups = []
        for q in selection:
            if q.restart >= len(source.labels):
                raise ValueError("unknown restart")
            wanted = set(q.keys)
            groups.append(
                tuple(
                    Member(
                        restart=q.restart,
                        column=c,
                        label=label,
                        words=source.words[q.restart][c],
                    )
                    for c, label in enumerate(source.labels[q.restart])
                    if label in wanted
                )
            )
        expected = Projection(
            identity=source.identity,
            axis=pin.axis,
            selection=selection,
            groups=tuple(groups),
        )
        if reply is None:
            reply = canonical_json_bytes(expected)
        proposal = Projection.model_validate_json(reply, strict=True)
        if reply != canonical_json_bytes(proposal):
            raise ValueError("noncanonical projection")
    except (
        ValueError,
        BadZipFile,
        EOFError,
        OSError,
        RuntimeError,
        OverflowError,
    ) as exc:
        raise VerificationError("VR-MAP invalid source, selection or reply") from exc
    replay(
        "VR-MAP",
        checker,
        pin.checker,
        [
            source.model_dump(mode="json"),
            _selection.dump_python(selection, mode="json"),
        ],
        reply,
    )
    if proposal != expected:
        raise VerificationError("VR-MAP divergent source interpretation")
    return expected, source


def checked_source(pin: BoundPin, artifact: bytes) -> _Source:
    """Run the original source checks in Lean with an empty selection list."""
    return _checked(pin, artifact, (), None)[1]


def project(
    pin: Pin | BoundPin,
    artifact: bytes,
    selection: tuple[Selection, ...],
    *,
    inventory: bytes | None = None,
    checker: Path | None = None,
) -> Projection:
    """Return complete checked groups for an independently authorized selection."""
    return _checked(pin, artifact, selection, None, inventory, checker)[0]


def verify_projection(
    pin: Pin | BoundPin,
    artifact: bytes,
    selection: tuple[Selection, ...],
    reply: bytes,
    *,
    inventory: bytes | None = None,
    checker: Path | None = None,
) -> Projection:
    """Reload a canonical wire reply from untrusted storage before any reuse."""
    if type(reply) is not bytes:
        raise VerificationError("VR-MAP missing projection")
    return _checked(pin, artifact, selection, reply, inventory, checker)[0]
