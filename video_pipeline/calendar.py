"""Per-platform posting calendar and the quiet-hours rule.

All times in a rule are local to the rule's UTC offset. Fixed offsets are used
instead of named time zones so the code has no dependency on a tz database.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone


def _parse_hhmm(value: str) -> time:
    hh, mm = value.split(":")
    return time(int(hh), int(mm))


@dataclass(frozen=True)
class QuietHours:
    """No posting between start and end (local time). The window may wrap midnight."""
    start: str = "22:00"
    end: str = "07:00"
    utc_offset_minutes: int = 0

    def _local(self, dt: datetime) -> time:
        tz = timezone(timedelta(minutes=self.utc_offset_minutes))
        return dt.astimezone(tz).time()

    def contains(self, dt: datetime) -> bool:
        t = self._local(dt)
        s, e = _parse_hhmm(self.start), _parse_hhmm(self.end)
        if s == e:
            return False
        if s < e:
            return s <= t < e
        return t >= s or t < e  # wraps midnight


@dataclass(frozen=True)
class PlatformRule:
    weekdays: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6)  # Monday = 0
    slots: tuple[str, ...] = ("09:30",)
    max_per_day: int = 1
    utc_offset_minutes: int = 0
    quiet: QuietHours | None = None  # falls back to the calendar default


@dataclass(frozen=True)
class PostingCalendar:
    rules: dict[str, PlatformRule] = field(default_factory=dict)
    quiet: QuietHours = QuietHours()
    horizon_days: int = 21

    def platforms(self) -> list[str]:
        return sorted(self.rules)

    def quiet_for(self, platform: str) -> QuietHours:
        rule = self.rules.get(platform)
        return (rule.quiet if rule and rule.quiet else self.quiet)

    def in_quiet_hours(self, platform: str, dt: datetime) -> bool:
        return self.quiet_for(platform).contains(dt)

    def next_slot(self, platform: str, after: datetime, taken: list[datetime] | None = None) -> datetime:
        """First allowed slot at or after `after`: allowed weekday, listed time,
        outside quiet hours, and under the per-day cap given already `taken` slots."""
        rule = self.rules[platform]
        tz = timezone(timedelta(minutes=rule.utc_offset_minutes))
        taken = taken or []
        quiet = self.quiet_for(platform)
        start_day = after.astimezone(tz).date()
        for offset in range(self.horizon_days + 1):
            day = start_day + timedelta(days=offset)
            if day.weekday() not in rule.weekdays:
                continue
            used = sum(1 for t in taken if t.astimezone(tz).date() == day)
            for slot in sorted(rule.slots):
                if used >= rule.max_per_day:
                    break
                candidate = datetime.combine(day, _parse_hhmm(slot), tzinfo=tz).astimezone(timezone.utc)
                if candidate < after or quiet.contains(candidate) or candidate in taken:
                    continue
                return candidate
        raise LookupError(f"no free slot for {platform} within {self.horizon_days} days")


def default_calendar() -> PostingCalendar:
    return PostingCalendar(
        rules={
            "short_a": PlatformRule(slots=("09:30", "17:30"), max_per_day=2),
            "short_b": PlatformRule(slots=("12:00", "19:00"), max_per_day=1),
            "long_c": PlatformRule(weekdays=(0, 1, 2, 3, 4), slots=("15:00",), max_per_day=1),
        },
        quiet=QuietHours("22:00", "07:00"),
    )
