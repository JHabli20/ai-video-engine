"""Structured JSON logs: one object per line, stable key order."""
from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from .clock import fmt_ts


class JsonLogger:
    def __init__(self, clock, stream: TextIO | None = None, base: dict[str, Any] | None = None):
        self.clock = clock
        self.stream = stream if stream is not None else sys.stderr
        self.base = dict(base or {})
        self.records: list[dict[str, Any]] = []

    def bind(self, **fields: Any) -> "JsonLogger":
        child = JsonLogger(self.clock, self.stream, {**self.base, **fields})
        child.records = self.records  # share the in-memory list
        return child

    def emit(self, event: str, level: str = "info", **fields: Any) -> dict[str, Any]:
        record = {"ts": fmt_ts(self.clock.now()), "level": level, "event": event, **self.base, **fields}
        self.records.append(record)
        if self.stream is not None:
            self.stream.write(json.dumps(record, sort_keys=False, default=str) + "\n")
            self.stream.flush()
        return record

    def warn(self, event: str, **fields: Any) -> dict[str, Any]:
        return self.emit(event, level="warn", **fields)

    def error(self, event: str, **fields: Any) -> dict[str, Any]:
        return self.emit(event, level="error", **fields)
