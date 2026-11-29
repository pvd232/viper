"""Define errors raised by run and benchmark execution."""

from __future__ import annotations

from typing import Literal

from ..ids import RunId
from .results import ConfirmationRunResult, RunExecutionResult


class RunError(RuntimeError):
    """Report a run failure and retain its terminal result when available."""

    def __init__(
        self,
        message: str,
        *,
        result: RunExecutionResult | None = None,
        confirmation: ConfirmationRunResult | None = None,
    ) -> None:
        """Attach the failed terminal result to the propagated exception."""
        super().__init__(message)
        self.result = result
        self.confirmation = confirmation


class RunAdmissionError(RunError):
    """Reject an attempt before execution, with its established run identity."""

    def __init__(
        self,
        message: str,
        *,
        reason: Literal[
            "invalid_plan",
            "active_owner",
            "history_exists",
            "no_history",
            "successful_history",
            "corrupt_history",
            "confirmation_required",
        ],
        run_id: RunId,
    ) -> None:
        """Retain a typed reason for the public admission projection."""
        super().__init__(message)
        self.reason = reason
        self.run_id = run_id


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
