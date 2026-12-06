from __future__ import annotations

from dataclasses import dataclass, field

from .calendar import PostingCalendar, default_calendar
from .retry import RetryPolicy

PIPELINE_STAGES = ("research", "script", "voice", "render", "gates", "schedule")

DEFAULT_BANNED = (
    "guaranteed",
    "miracle",
    "get rich quick",
    "no risk",
    "act now",
)


@dataclass(frozen=True)
class GateConfig:
    min_duration_s: float = 15.0
    max_duration_s: float = 60.0
    render_duration_tolerance_s: float = 0.5
    rms_min_dbfs: float = -26.0
    rms_max_dbfs: float = -12.0
    peak_max_dbfs: float = -1.0
    brand_words: tuple[str, ...] = ("Example Brand",)
    banned_words: tuple[str, ...] = DEFAULT_BANNED
    black_luma_threshold: float = 12.0
    max_black_seconds: float = 0.75
    freeze_diff_epsilon: float = 0.5
    max_freeze_seconds: float = 1.5


@dataclass(frozen=True)
class PipelineConfig:
    gates: GateConfig = GateConfig()
    calendar: PostingCalendar = field(default_factory=default_calendar)
    retry: RetryPolicy = RetryPolicy()
    stage_timeout_s: float = 30.0
    stage_timeouts: dict[str, float] = field(default_factory=dict)
    lease_grace_s: float = 30.0
    schedule_lead_s: int = 600
    words_per_second: float = 2.5

    def timeout_for(self, stage: str) -> float:
        return self.stage_timeouts.get(stage, self.stage_timeout_s)
