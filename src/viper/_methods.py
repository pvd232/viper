"""Pinned Lean definitions and canonical input packets for registered computations."""

from __future__ import annotations

import hashlib
import inspect
import json
import sys
import unicodedata
from collections.abc import Iterable, Mapping, Set
from dataclasses import dataclass
from fractions import Fraction
from numbers import Integral, Real
from pathlib import Path
from types import MappingProxyType
from typing import Any, TypeGuard

from . import _subprocess as subprocess
from ._binaries import checker, packaged
from ._deferred import _metric_numpy
from ._ontology import ArtifactRef, Result
from ._result import Bounded, Clustering, Selected, direct

_Number = int | float | Fraction
_Vector = Iterable[_Number]
_Matrix = Iterable[_Vector]


def _natural(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, Integral):
        raise TypeError("expected an integer")
    if value < 0:
        raise ValueError("expected a nonnegative integer")
    return int(value)


def _coordinate(value: _Number) -> tuple[str, str]:
    """Preserve the exact binary value of a finite floating-point coordinate."""
    if isinstance(value, bool) or not isinstance(value, Real):
        raise TypeError("expected a finite numeric coordinate")
    try:
        if isinstance(value, Integral):
            q = Fraction(int(value))
        else:
            n, d = value.as_integer_ratio()
            q = Fraction(n, d)
    except (OverflowError, ValueError) as exc:
        raise ValueError("expected a finite numeric coordinate") from exc
    return str(q.numerator), str(q.denominator)


def _vector(values: _Vector) -> list[tuple[str, str]]:
    if isinstance(values, (str, bytes, Mapping, Set)):
        raise TypeError("expected an ordered numeric vector")
    return [_coordinate(x) for x in values]


def _matrix(rows: _Matrix) -> list[list[tuple[str, str]]]:
    if isinstance(rows, (str, bytes, Mapping, Set)):
        raise TypeError("expected an ordered numeric matrix")
    matrix = []
    for row in rows:
        if isinstance(row, (Selected, ArtifactRef)):
            raise TypeError("a selected field must supply a whole argument")
        matrix.append(_vector(row))
    return matrix


def _kmeans(
    points: _Matrix, initial_centers: _Matrix, *, max_iterations: int
) -> dict[str, Any]:
    return {
        "points": _matrix(points),
        "initial_centers": _matrix(initial_centers),
        "max_iterations": _natural(max_iterations),
    }


def _mse(predictions: _Vector, targets: _Vector) -> dict[str, Any]:
    return {"predictions": _vector(predictions), "targets": _vector(targets)}


def _silhouette(points: _Matrix, labels: Iterable[int]) -> dict[str, Any]:
    if isinstance(labels, (str, bytes, Mapping, Set)):
        raise TypeError("expected ordered cluster labels")
    return {"points": _matrix(points), "labels": [_natural(x) for x in labels]}


def _dump(request: dict[str, Any]) -> bytes:
    return json.dumps(request, separators=(",", ":"), allow_nan=False).encode()


def _fraction(pair: list[str]) -> Fraction:
    n, d = pair
    limit = sys.get_int_max_str_digits()
    if limit and max(len(n.removeprefix("-")), len(d)) > limit:
        raise ValueError(
            f"exact result exceeds Python's {limit}-digit integer conversion limit"
        )
    return Fraction(int(n), int(d))


@dataclass(frozen=True, slots=True, eq=False)
class Computation:
    """A registered Lean operation. A direct call produces an in-memory result."""

    name: str
    version: str
    specification: str
    sha256: str

    @property
    def inputs(self) -> tuple[str, ...]:
        """Return argument names in the frozen declaration order."""
        return tuple(self.__signature__.parameters)

    @property
    def source(self) -> str:
        """Read the exact Lean source associated with the registered definition."""
        if not registered(self):
            raise ValueError("expected a registered Lean computation")
        module = self.specification.rsplit(".", 1)[0]
        filename = module.replace(".", "/") + ".lean"
        path = (
            packaged(filename)
            or Path(__file__).resolve().parents[2] / "lean" / filename
        )
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != self.sha256:
            raise ValueError(f"registered definition changed for {self.name}")
        return raw.decode("utf-8")

    @property
    def __signature__(self) -> inspect.Signature:
        """Expose the same parameters for introspection, replay and direct calls."""
        return inspect.signature(_RUNNERS[self.name][0]).replace(
            return_annotation=Result
        )

    def bind(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """Bind original objects in declaration order, preserving result selectors."""
        if not registered(self):
            raise ValueError("expected a registered Lean computation")
        return self.__signature__.bind(*args, **kwargs).arguments

    def encode(self, *args: Any, **kwargs: Any) -> bytes:
        """Freeze all operands as canonical JSON with exact rational coordinates."""
        arguments = self.bind(*args, **kwargs)
        return _dump(_RUNNERS[self.name][0](**arguments))

    def execute_packet(self, data: bytes) -> bytes:
        """Validate the packet and invoke the registered Lean reference evaluator."""
        if not registered(self):
            raise ValueError("expected a registered Lean computation")
        _, command, keys = _RUNNERS[self.name]
        request = json.loads(data)
        if (
            type(request) is not dict
            or tuple(request) != self.inputs
            or _dump(request) != data
        ):
            raise ValueError("expected a canonical computation packet")
        if self is kmeans:
            _natural(request["max_iterations"])
        if self is silhouette_score:
            if type(request["labels"]) is not list:
                raise ValueError("expected a list of labels")
            for label in request["labels"]:
                _natural(label)
        # The trusted checker validates shapes, domains and canonical rationals.
        _ = self.source
        run = subprocess.run(
            [str(checker("verifyPortableOutput")), command],
            input=_dump(dict(zip(keys, request.values(), strict=True))),
            capture_output=True,
            check=False,
        )
        if run.returncode:
            raise ValueError(
                run.stderr.decode(errors="replace").strip() or "Lean evaluation failed"
            )
        return run.stdout

    def replay(self, data: bytes) -> Result:
        """Use the stage's checker service during restricted execution."""
        if not registered(self):
            raise ValueError("expected a registered Lean computation")
        raw = _metric_numpy.registered_values(self.name, data)
        output = json.loads(self.execute_packet(data) if raw is None else raw)
        if self is kmeans:
            return direct(
                Clustering(
                    assignments=tuple(output["assignments"]),
                    centers=tuple(
                        tuple(map(_fraction, row)) for row in output["centers"]
                    ),
                    inertia=_fraction(output["inertia"]),
                    iterations=output["iterations"],
                    converged=output["converged"],
                )
            )
        if self is silhouette_score and isinstance(output, dict):
            return direct(
                Bounded(
                    lower=_fraction(output["lower"]),
                    upper=_fraction(output["upper"]),
                    bits=int(output["bits"]),
                )
            )
        return direct(_fraction(output))

    def __call__(self, *args: Any, **kwargs: Any) -> Result:
        """Evaluate the registered definition directly without issuing a citation."""
        return self.replay(self.encode(*args, **kwargs))

    def __deepcopy__(self, memo: dict[int, Any]) -> Computation:
        """Keep the frozen singleton when copying a stage declaration."""
        return self


_RUNNERS = MappingProxyType(
    {
        "kmeans": (_kmeans, "--kmeans", ("points", "initialCenters", "maxIterations")),
        "mean_squared_error": (_mse, "--mse", ("predictions", "targets")),
        "silhouette_score": (_silhouette, "--silhouette", ("points", "labels")),
    }
)
_METRICS_SHA256 = "e78cc0f3f5185afbb86de1f74eb79929c97ce79720f53548f3c5309bf688f89b"
kmeans = Computation(
    "kmeans",
    "1",
    "Methods.KMeans.fit",
    "c4b8e064985e512abb75e06d0e26aa14eaa978c76b1a2536d1963735fd5e760e",
)
mean_squared_error = Computation(
    "mean_squared_error", "1", "Methods.Metrics.mse", _METRICS_SHA256
)
silhouette_score = Computation(
    "silhouette_score", "1", "Methods.Metrics.silhouette", _METRICS_SHA256
)
registry = MappingProxyType(
    {c.name: c for c in (kmeans, mean_squared_error, silhouette_score)}
)


def lookup(name: str) -> Computation:
    """Resolve a registered name from a frozen declaration."""
    try:
        return registry[name]
    except KeyError as exc:
        raise ValueError(f"unknown Lean computation {name!r}") from exc


def registered(value: object) -> TypeGuard[Computation]:
    """Accept only the registered object, even if another has matching fields."""
    return type(value) is Computation and registry.get(value.name) is value


_RESERVED = frozenset(name.replace("_", "") for name in registry)


def check_name(*names: str) -> None:
    """Reserve the Methods namespace and all official calculation identifiers."""
    for name in names:
        parts = unicodedata.normalize("NFKC", name).casefold().split(".")
        if parts[0] == "methods" or any(
            "".join(c for c in part if c.isalnum()) in _RESERVED for part in parts
        ):
            raise ValueError(f"{name} is reserved for a registered Lean method")
