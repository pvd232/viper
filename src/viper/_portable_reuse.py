"""Bind exact CPU work to the lifetime of one authenticated worker request."""

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import fields, is_dataclass
from fractions import Fraction
from pathlib import Path
from threading import current_thread
from typing import Literal

from pydantic import BaseModel

from . import _portable_expression as ex
from . import _portable_gram as gram
from . import _portable_prepared as scalar
from . import _portable_sharing as cs
from ._file_identity import file_observation
from ._portable_batch import ProjectedCall
from ._portable_plan import Formula
from ._portable_projection import BoundPin, Pin, Selection
from ._portable_types import Rational
from .evidence import VerificationError
from .references import FileIdentity

# Only closed v1 records may enter the copy and validation boundary.
_RECORDS = (
    cs.Request,
    cs.Scope,
    ProjectedCall,
    BoundPin,
    Pin,
    Selection,
    FileIdentity,
    Formula,
    ex.Input,
    ex.Mean,
    ex.VectorSub,
    ex.Dot,
    ex.Scale,
    ex.Add,
    ex.Sub,
    Rational,
)
_PATH = type(Path())

# No input, numerical answer or proof lives in a process-wide lookup table.
_active: ContextVar[object | None] = ContextVar("viper_active_request", default=None)


def _capture(request: cs.Request) -> tuple[cs.Request, Callable[[], None]]:
    """Retain each record and its field references, including every nested model."""
    records: list[tuple[object, type, tuple[tuple[str, object], ...], bool]] = []
    paths: set[Path] = set()
    copies: dict[int, object] = {}

    def visit(x: object) -> object:
        """Inspect a shared subtree once. Immutable leaves need no further reads."""
        if type(x) in (bytes, int, str) or x is None:
            return x
        if id(x) in copies:
            return copies[id(x)]
        if type(x) is tuple:
            copies[id(x)] = tuple(visit(child) for child in x)
            return copies[id(x)]
        if type(x) is _PATH and isinstance(x, Path):
            paths.add(x)
            return Path(str(x))
        if type(x) not in _RECORDS:
            raise VerificationError("VR-USE unsupported request record")
        if isinstance(x, BaseModel):
            names = tuple(type(x).model_fields)
        elif is_dataclass(x) and not isinstance(x, type):
            names = tuple(f.name for f in fields(x))
        else:
            raise VerificationError("VR-USE unsupported mutable request value")
        state = tuple((name, getattr(x, name)) for name in names)
        records.append((x, type(x), state, hasattr(x, "__dict__")))
        # Clone from exactly the edges that will be checked, never a second
        # traversal of mutable records. Only the normal verifier admits this copy.
        values = {name: visit(child) for name, child in state}
        if isinstance(x, BaseModel):
            copies[id(x)] = type(x).model_construct(_fields_set=set(values), **values)
        else:
            constructor: Callable[..., object] = type(x)
            copies[id(x)] = constructor(**values)
        return copies[id(x)]

    try:
        owned = visit(request)
        if type(owned) is not cs.Request:
            raise VerificationError("VR-USE invalid request")
        # The normal cold path authenticates the bytes against the pinned digest.
        # Require the same absolute file and observation around that check and use.
        files = tuple(
            (p, str(p.absolute()), file_observation(p.lstat())) for p in paths
        )
    except (AttributeError, OSError, RecursionError, TypeError) as exc:
        raise VerificationError("VR-MAP invalid request or checker") from exc

    def check() -> None:
        """Reject replacements even if equal by Python coercion or numerical value."""
        for obj, cls, state, has_dict in records:
            if type(obj) is not cls or (has_dict and len(vars(obj)) != len(state)):
                raise VerificationError("VR-USE changed record layout")
            for name, original in state:
                if getattr(obj, name, _active) is not original:
                    raise VerificationError("VR-USE changed authenticated request")
        try:
            for p, absolute, observation in files:
                if (
                    str(p.absolute()) != absolute
                    or file_observation(p.lstat()) != observation
                ):
                    raise VerificationError("VR-MAP changed checker")
        except OSError as exc:
            raise VerificationError("VR-MAP missing checker") from exc

    return owned, check


@contextmanager
def session(
    request: cs.Request, *, output: Literal["scalar", "mean"], uses: int = 1
) -> Iterator[Callable[[cs.Request], Fraction]]:
    """Prepare a private snapshot once. A different request needs its own admission."""
    if type(request) is not cs.Request or type(uses) is not int or uses < 1:
        raise VerificationError("VR-USE invalid admission")
    owned, check = _capture(request)
    if type(output) is not str:
        raise VerificationError("VR-PLAN invalid output")
    if output == "scalar":
        evaluate = scalar.prepare(owned).evaluate
    elif output == "mean":
        plan = gram.prepare_mean(owned, uses=uses)
        if plan is None:
            raise VerificationError("VR-PLAN expected a dot collection")
        evaluate = plan.run
    else:
        raise VerificationError("VR-PLAN invalid output")
    check()

    owner, thread, key = os.getpid(), current_thread(), object()
    token = _active.set(key)
    held: tuple[cs.Request, Callable[[], None], Callable[[], Fraction]] | None = (
        request,
        check,
        evaluate,
    )

    def require_current(current: cs.Request) -> None:
        """Check the dynamic call context as well as the lifetime of this handle."""
        if (
            held is None
            or current is not held[0]
            or _active.get() is not key
            or os.getpid() != owner
            or current_thread() is not thread
        ):
            raise VerificationError("VR-USE foreign or expired admission")

    def run(current: cs.Request) -> Fraction:
        """Guard dispatch and delivery. Invalidate on integrity failure."""
        nonlocal held
        require_current(current)
        assert held is not None
        _, validate, execute = held
        try:
            validate()
            value = execute()
            require_current(current)
            validate()
            return value
        except BaseException:
            held = None
            raise

    try:
        yield run
    finally:
        held = None
        _active.reset(token)
