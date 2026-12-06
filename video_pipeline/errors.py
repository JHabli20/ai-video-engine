"""Error taxonomy. The runner decides what to do from the exception class alone."""
from __future__ import annotations

from typing import Any


class PipelineError(Exception):
    """Base class."""


class TransientError(PipelineError):
    """Worth retrying: network blip, rate limit, busy service."""


class PermanentError(PipelineError):
    """Retrying cannot help: bad input, rejected request. Goes straight to dead-letter."""


class StageTimeout(TransientError):
    """The stage ran longer than its timeout."""


class GateFailure(PermanentError):
    """A quality gate failed. The run is blocked, never retried, never published."""

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.details = details or {}


class SimulatedCrash(BaseException):
    """Stands in for a process kill in tests. Derives from BaseException so the
    runner's error handling does not catch it, which leaves the job in RUNNING
    exactly as a real crash would."""
