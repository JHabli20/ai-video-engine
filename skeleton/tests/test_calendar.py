from datetime import datetime, timezone

from video_pipeline.calendar import PlatformRule, PostingCalendar, QuietHours, default_calendar


def utc(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=timezone.utc)


def test_quiet_hours_wrap_midnight():
    q = QuietHours("22:00", "07:00")
    assert q.contains(utc(2026, 12, 7, 23, 0))
    assert q.contains(utc(2026, 12, 7, 3, 0))
    assert not q.contains(utc(2026, 12, 7, 7, 0))   # end is exclusive
    assert q.contains(utc(2026, 12, 7, 22, 0))      # start is inclusive
    assert not q.contains(utc(2026, 12, 7, 12, 0))


def test_quiet_hours_same_day_window():
    q = QuietHours("12:00", "14:00")
    assert q.contains(utc(2026, 12, 7, 13)) and not q.contains(utc(2026, 12, 7, 15))


def test_quiet_hours_respect_utc_offset():
    q = QuietHours("22:00", "07:00", utc_offset_minutes=120)  # local = UTC+2
    assert q.contains(utc(2026, 12, 7, 21, 0))      # 23:00 local
    assert not q.contains(utc(2026, 12, 7, 9, 0))   # 11:00 local


def test_next_slot_picks_first_slot_after_now():
    cal = default_calendar()
    assert cal.next_slot("short_a", utc(2026, 12, 7, 8)) == utc(2026, 12, 7, 9, 30)
    assert cal.next_slot("short_a", utc(2026, 12, 7, 10)) == utc(2026, 12, 7, 17, 30)


def test_next_slot_rolls_to_next_day_after_last_slot():
    assert default_calendar().next_slot("short_b", utc(2026, 12, 7, 20)) == utc(2026, 12, 8, 12, 0)


def test_weekday_only_platform_skips_weekend():
    # 2026-12-11 is a Friday, 15:00 slot already gone, so the next one is Monday 12-14
    assert default_calendar().next_slot("long_c", utc(2026, 12, 11, 16)) == utc(2026, 12, 14, 15, 0)


def test_per_day_cap_pushes_to_next_day():
    cal = default_calendar()
    taken = [utc(2026, 12, 7, 12, 0)]
    assert cal.next_slot("short_b", utc(2026, 12, 7, 8), taken) == utc(2026, 12, 8, 12, 0)


def test_slot_inside_quiet_hours_is_never_chosen():
    cal = PostingCalendar({"x": PlatformRule(slots=("23:00", "10:00"), max_per_day=2)}, QuietHours("22:00", "07:00"))
    assert cal.next_slot("x", utc(2026, 12, 7, 8)) == utc(2026, 12, 7, 10, 0)
    assert cal.next_slot("x", utc(2026, 12, 7, 11)) == utc(2026, 12, 8, 10, 0)  # 23:00 is skipped
