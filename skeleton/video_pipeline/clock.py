"""Clocks. The pipeline never calls datetime.now() directly, so tests and demos
can run on simulated time and backoff waits cost nothing."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone


def parse_ts(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def fmt_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


class SystemClock:
    """Real time. sleep() really sleeps."""

    def now(self) -> datetime:
        return datetime.now(timezone.utc).replace(microsecond=0)

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)


class SimClock:
    """Simulated time. sleep() advances the clock instead of waiting."""

    def __init__(self, start: datetime | str):
        self._now = parse_ts(start) if isinstance(start, str) else start
        self.slept: list[float] = []

    def now(self) -> datetime:
        return self._now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self._now = self._now + timedelta(seconds=max(0.0, seconds))

    def advance(self, **kwargs: float) -> None:
        self._now = self._now + timedelta(**kwargs)
