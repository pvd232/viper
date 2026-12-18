"""Build scalar V2 formulas with the same aligned operators as array capture."""

from __future__ import annotations

import json
from dataclasses import dataclass
from fractions import Fraction

from pydantic import TypeAdapter

from . import _array_algebra as algebra
from . import _portable_tree as tree
from ._portable_types import Axis, NamedAxis, Positions, Rational

_axes = TypeAdapter(NamedAxis)
_positions = TypeAdapter(Positions)


@dataclass(frozen=True, slots=True, repr=False)
class _Formula:
    """Keep operand rank and ordered coordinates until a scalar is requested."""

    _node: tree.Node
    _axis: Axis | None = None

    def __bool__(self) -> bool:
        raise TypeError("an unevaluated formula has no truth value")

    def _vector(self) -> Axis:
        if self._axis is None or isinstance(self._node, tree.Select):
            raise TypeError("expected a vector")
        return self._axis

    def _aligned(self, other: _Formula) -> None:
        if self._axis != other._axis:
            raise ValueError("operands require the same shape and ordered coordinates")
        if self._axis is not None:
            self._vector()
            other._vector()

    def _combine(self, op: algebra.Op, other: _Operand) -> _Formula:
        rhs = _as_formula(other)
        self._aligned(rhs)
        if self._axis is None:
            return _Formula(tree.Binary(op=op, left=self._node, right=rhs._node))
        return _Formula(algebra.pair(op, self._node, rhs._node), self._axis)

    def __add__(self, other: _Operand) -> _Formula:
        return self._combine("add", other)

    def __radd__(self, other: _Operand) -> _Formula:
        return _as_formula(other) + self

    def __sub__(self, other: _Operand) -> _Formula:
        return self._combine("sub", other)

    def __rsub__(self, other: _Operand) -> _Formula:
        return _as_formula(other) - self

    def __mul__(self, other: _Operand) -> _Formula:
        return self._combine("mul", other)

    def __rmul__(self, other: _Operand) -> _Formula:
        return _as_formula(other) * self

    def __truediv__(self, other: _Operand) -> _Formula:
        return self._combine("div", other)

    def __rtruediv__(self, other: _Operand) -> _Formula:
        return _as_formula(other) / self

    def __pow__(self, exponent: int) -> _Formula:
        if self._axis is None:
            return _Formula(tree.Power(base=self._node, exponent=exponent))
        axis = self._vector()
        return _Formula(algebra.power(self._node, exponent), axis)

    def __matmul__(self, other: _Formula) -> _Formula:
        self._vector()
        self._aligned(other)
        return _Formula(algebra.dot(self._node, other._node))

    def __getitem__(self, index: int) -> _Formula:
        axis = self._vector()
        if type(index) is not int or not 0 <= index < len(axis):
            raise IndexError("coordinate outside the vector")
        return _Formula(algebra.project(self._node, index, axis[index]))

    def _reduce(self, op: algebra.Reduction, axis: int | None) -> _Formula:
        if axis is not None and (type(axis) is not int or axis != 0):
            raise ValueError("only axis 0 is supported")
        if isinstance(self._node, tree.Select):
            if axis is None or op not in ("sum", "product", "mean"):
                raise ValueError("selected rows support sum, prod and mean with axis=0")
            return _Formula(tree.Reduce(op=op, source=self._node), self._axis)
        self._vector()
        return _Formula(algebra.reduce(op, self._node))

    def sum(self, axis: int | None = None) -> _Formula:
        return self._reduce("sum", axis)

    def prod(self, axis: int | None = None) -> _Formula:
        return self._reduce("product", axis)

    def mean(self, axis: int | None = None) -> _Formula:
        return self._reduce("mean", axis)

    def var(self) -> _Formula:
        """Compute population variance, with divisor equal to vector length."""
        return self._reduce("populationVariance", None)

    def count(self) -> _Formula:
        return self._reduce("count", None)

    def to_bytes(self) -> bytes:
        """Serialize one scalar expression for Lean, without binding any data."""
        if self._axis is not None:
            raise ValueError("only scalar outputs can be serialized")
        return json.dumps(
            {
                "version": tree.EXPRESSION_VERSION,
                "expression": self._node.model_dump(mode="json"),
            },
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode()


_Operand = _Formula | int | Fraction


def _as_formula(value: _Operand) -> _Formula:
    return value if isinstance(value, _Formula) else literal(value)


def literal(value: int | Fraction) -> _Formula:
    """Represent an integer or rational constant exactly."""
    if type(value) not in (int, Fraction):
        raise TypeError("expected an int or Fraction")
    return _Formula(
        tree.Constant(
            value=Rational(numerator=value.numerator, denominator=value.denominator)
        )
    )


def scalar(name: str) -> _Formula:
    """Refer to one named scalar input."""
    return _Formula(tree.ScalarInput(binding=name))


def input(name: str, axis: Axis) -> _Formula:
    """Refer to one vector in the given coordinate order."""
    return _Formula(tree.VectorInput(binding=name, axis=axis), axis)


def rows(name: str, axis: Axis, positions: Positions) -> _Formula:
    """Select distinct rows in caller order for a column reduction."""
    selected = tree.Select(
        binding=name, positions=_positions.validate_python(positions, strict=True)
    )
    return _Formula(selected, _axes.validate_python(axis, strict=True))
