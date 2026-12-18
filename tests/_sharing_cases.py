"""Synthetic archive built without the graph or batch implementation."""

import hashlib
import os
from dataclasses import replace
from functools import cache
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest

from tests import _compiler as p
from viper import _subprocess as subprocess
from viper._portable_batch import ProjectedCall
from viper._portable_plan import Formula
from viper._portable_projection import BoundPin, Pin, Selection, project
from viper._portable_sharing import Request, Scope
from viper.evidence import VerificationError
from viper.references import _FileIdentity

AX = ("x", "y")
SCOPE = Scope("author", "study", "grant", "worker-a", "run-1")
CHECKER = (
    Path(__file__).absolute().parents[1] / "lean/.lake/build/bin/verifyPortableOutput"
)
LABELS = (4, 7, 9, 12, 16, 17)
ROWS = ((2, 4), (1, 0), (4, 8), (4, 8), (0, 1), (-1, 3))


@pytest.fixture(autouse=True)
def sharing_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the macOS subprocess bridge the same package path as pytest."""
    root = Path(__file__).absolute().parents[1]
    monkeypatch.setenv("PYTHONPATH", str(root / "src"), prepend=os.pathsep)
    if not CHECKER.is_file():
        subprocess.run(
            ["lake", "build", "verifyPortableOutput"], cwd=root / "lean", check=True
        )


@cache
def _checker_identity() -> _FileIdentity:
    """Pin once and let projection replay detect later changes."""
    return _FileIdentity._from_bytes(CHECKER.read_bytes())


def call(ordinal, fields, bindings, *, axis=AX, rows=ROWS, labels=LABELS):
    """Build an independently pinned source and check the projected reply."""
    labels = np.array(labels, dtype="<i4")
    values = np.array(rows, dtype="<f4")
    stream = BytesIO()
    np.savez(stream, axis=np.array(axis), labels=labels, values=values)
    raw = stream.getvalue()
    pin = BoundPin(
        Pin(
            run="01J00000000000000000000000",
            attempt=1,
            stage="fit",
            output="vectors",
            declaration_sha256="b" * 64,
            artifact=_FileIdentity._from_bytes(raw),
            inventory=_FileIdentity._from_bytes(b"synthetic publication"),
            checker=_checker_identity(),
            interpretation="matrix-v1",
            axis_field="axis",
            label_field="labels",
            value_field="values",
            axis=axis,
            shape=values.shape,
            label_dtype="<i4",
            labels_sha256=hashlib.sha256(labels.tobytes()).hexdigest(),
            values_sha256=hashlib.sha256(values.tobytes()).hexdigest(),
        ),
        CHECKER,
    )
    args = tuple((name, Selection(restart=0, keys=keys)) for name, keys in bindings)
    wire = project(pin, raw, tuple(q for _, q in args)).to_bytes()
    return ProjectedCall(
        ordinal,
        pin,
        raw,
        tuple(Formula(name=n, expression=x) for n, x in fields),
        args,
        wire,
    )


def pair(keys=(4, 9)):
    """Use opposite argument roles and a nonmonotone caller order."""
    a = call(
        9,
        [("first", p.dot(p.input("u", AX), p.mean("right", AX, (0, 1))))],
        [("u", (7,)), ("right", (4, 9))],
    )
    b = call(
        4,
        [("second", p.dot(p.mean("left", AX, (0, 1)), p.input("v", AX)))],
        [("left", keys), ("v", (16,))],
    )
    return Request(SCOPE, (a, b), ("A", "B"))


def repeated():
    """Both copies of the difference must retain every member."""
    d = p.vsub(p.mean("g", AX, (0, 1)), p.input("u", AX))
    c = call(17, [("distance", p.dot(d, d))], [("g", (4, 9)), ("u", (7,))])
    return Request(SCOPE, (c,), ("A",))


def reject(rule, fn, *args, **kwargs):
    """No successful value may cross a rejecting boundary."""
    published = []
    with pytest.raises(VerificationError, match=rule):
        published.append(fn(*args, **kwargs))
    assert published == []


def change(xs, i, x):
    """Replace exactly one element."""
    return (*xs[:i], x, *xs[i + 1 :])


def corrupt_node(g, i, **kw):
    """Mutate one topological record."""
    return replace(g, nodes=change(g.nodes, i, replace(g.nodes[i], **kw)))
