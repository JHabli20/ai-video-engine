"""The Stage plugin interface.

A stage is any object with a `name` and a `run(ctx) -> StageResult` method.
The runner owns everything around it: retries, backoff, timeout, leases,
dead-lettering, logging and moving on to the next stage. A stage only does its
one job and must be safe to run twice (same inputs, same outputs, files written
atomically), because a crash or a timeout means it will be run again.
"""
from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from ..config import PipelineConfig
from ..logs import JsonLogger
from ..models import JobSpec


@dataclass
class StageContext:
    run_id: str
    job_key: str
    topic: str
    dry_run: bool
    attempt: int
    workdir: Path
    artifacts: dict[str, Any]           # merged output of earlier stages
    config: PipelineConfig
    logger: JsonLogger
    now: datetime
    cancel: threading.Event             # set when the stage timed out; long loops should check it
    platform: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    taken_slots: Callable[[str], list[datetime]] = lambda platform: []

    def path(self, name: str) -> Path:
        return self.workdir / name


@dataclass
class StageResult:
    artifacts: dict[str, Any] = field(default_factory=dict)  # JSON-serialisable
    spawn: list[JobSpec] = field(default_factory=list)       # extra jobs, created atomically with success


class Stage(ABC):
    name: str = ""

    @abstractmethod
    def run(self, ctx: StageContext) -> StageResult:
        ...
