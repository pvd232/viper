"""Define errors raised by run and benchmark execution."""

from __future__ import annotations

from .results import RunExecutionResult


class RunError(RuntimeError):
    """Report a run failure and retain its terminal result when available."""

    def __init__(
        self, message: str, *, result: RunExecutionResult | None = None
    ) -> None:
        """Attach the failed terminal result to the propagated exception."""
        super().__init__(message)
        self.result = result


class RunPromotionError(RuntimeError):
    """Report a promotion failure for a saved local run graph."""


class BenchmarkExecutionError(RuntimeError):
    """Report a benchmark request, execution, or publication failure."""


class RunExportError(RuntimeError):
    """Report invalid, incomplete, or unsafe run-bundle operations."""


class RestoreError(RuntimeError):
    """Report an invalid restore reference, selection, or destination."""


__all__ = [
    "BenchmarkExecutionError",
    "RestoreError",
    "RunError",
    "RunExportError",
    "RunPromotionError",
]
