"""Expand time rules into concrete occurrences for a range of days.

Pure functions. Anything that needs Home Assistant (sun times, entity values)
comes in through the ``Resolvers`` callbacks, which return *naive local*
(wall clock) values, so the tests can use fixed numbers.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from .const import MAX_DOTS_PER_DAY
from .parser import Pattern, TimePoint, TimeRule, TimeWindow

MINUTES_PER_DAY = 1440

SunResolver = Callable[[date, str], datetime | None]
EntityResolver = Callable[[str], time | datetime | None]


@dataclass
class Resolvers:
    """Callbacks for values that depend on Home Assistant."""

    sun: SunResolver
    entity: EntityResolver


def _hhmm(minutes: int) -> str:
    minutes = max(0, min(MINUTES_PER_DAY, minutes))
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _minute_of(dt: datetime, day: date) -> int:
    return int((dt - datetime.combine(day, time())).total_seconds() // 60)


def resolve_point(point: TimePoint, day: date, resolvers: Resolvers) -> datetime | None:
    """Return the naive local datetime a point resolves to on ``day``."""
    if point.kind == "fixed" and point.at is not None:
        return datetime.combine(day, point.at)
    if point.kind == "sun" and point.event:
        base = resolvers.sun(day, point.event)
        return None if base is None else base + point.offset
    if point.kind == "entity" and point.entity_id:
        value = resolvers.entity(point.entity_id)
        if isinstance(value, datetime):
            fired = value + point.offset
            return fired if fired.date() == day else None
        if isinstance(value, time):
            return datetime.combine(day, value) + point.offset
    return None


Windows = TimeWindow | list[TimeWindow] | None


def _as_windows(windows: Windows) -> list[TimeWindow]:
    if windows is None:
        return []
    if isinstance(windows, TimeWindow):
        return [windows]
    return windows


def _in_one_window(moment: time, window: TimeWindow) -> bool:
    # Same as homeassistant.helpers.condition.time(): a missing after is 00:00,
    # a missing before is the end of the day, and after == before always passes.
    after = window.after or time(0)
    before = window.before or time.max
    if after < before:
        return after <= moment < before
    return not before <= moment < after


def in_window(moment: time, windows: Windows) -> bool:
    """True if ``moment`` passes every time condition window."""
    return all(_in_one_window(moment, window) for window in _as_windows(windows))


def _one_window_ranges(window: TimeWindow) -> list[tuple[int, int]]:
    start = window.after.hour * 60 + window.after.minute if window.after else 0
    end = window.before.hour * 60 + window.before.minute if window.before else MINUTES_PER_DAY
    if start < end:
        return [(start, end)]
    if start == end:
        return [(0, MINUTES_PER_DAY)]
    return [(start, MINUTES_PER_DAY), (0, end)]


def _window_ranges(windows: Windows) -> list[tuple[int, int]]:
    """Minute ranges within one day that pass every window."""
    ranges = [(0, MINUTES_PER_DAY)]
    for window in _as_windows(windows):
        ranges = [
            (max(a, c), min(b, d))
            for a, b in ranges
            for c, d in _one_window_ranges(window)
            if max(a, c) < min(b, d)
        ]
    return sorted(ranges)


def _pattern_values(spec: Any, maximum: int) -> list[int]:
    if spec == "*":
        return list(range(maximum + 1))
    if isinstance(spec, str) and spec.startswith("/"):
        step = int(spec[1:]) if spec[1:].isdigit() else 0
        if step <= 0:
            return []
        return [v for v in range(maximum + 1) if v % step == 0]
    value = int(spec)
    return [value] if 0 <= value <= maximum else []


def pattern_occurrences(
    pattern: Pattern, window: Windows
) -> tuple[list[int], list[tuple[int, int]], int]:
    """Return (dot minutes, band ranges, times per hour) for one day."""
    hours = _pattern_values(pattern.hours, 23)
    minutes = _pattern_values(pattern.minutes, 59)
    seconds = _pattern_values(pattern.seconds, 59)
    per_hour = len(minutes) * len(seconds)
    total = len(hours) * per_hour
    if total == 0:
        return [], [], 0
    if total <= MAX_DOTS_PER_DAY and len(seconds) == 1:
        dots = sorted(
            h * 60 + m
            for h in hours
            for m in minutes
            if in_window(time(h, m, seconds[0]), window)
        )
        return dots, [], per_hour
    # Too dense for dots: contiguous hour runs become bands, clipped to the window.
    runs: list[tuple[int, int]] = []
    for hour in hours:
        if runs and runs[-1][1] == hour * 60:
            runs[-1] = (runs[-1][0], (hour + 1) * 60)
        else:
            runs.append((hour * 60, (hour + 1) * 60))
    bands: list[tuple[int, int]] = []
    for run_start, run_end in runs:
        for win_start, win_end in _window_ranges(window):
            start, end = max(run_start, win_start), min(run_end, win_end)
            if start < end:
                bands.append((start, end))
    return [], sorted(bands), per_hour


def _point_occurrence(day: date, moment: datetime, kind: str, index: int) -> dict[str, Any]:
    minute = _minute_of(moment, day)
    return {
        "date": day.isoformat(),
        "start": _hhmm(minute),
        "start_min": minute,
        "end": None,
        "end_min": None,
        "kind": kind,
        "rule": index,
    }


def _segment(
    day: date, start_min: int, end_min: int, kind: str, index: int, **extra: Any
) -> dict[str, Any]:
    return {
        "date": day.isoformat(),
        "start": _hhmm(start_min),
        "start_min": start_min,
        "end": _hhmm(end_min),
        "end_min": end_min,
        "kind": kind,
        "rule": index,
        **extra,
    }


def split_block(
    begin: datetime, finish: datetime, kind: str, index: int, dates: set[date]
) -> list[dict[str, Any]]:
    """Split [begin, finish) into one segment per calendar day inside ``dates``."""
    segments = []
    day = begin.date()
    while datetime.combine(day, time()) < finish:
        day_start = datetime.combine(day, time())
        seg_start = max(begin, day_start)
        seg_end = min(finish, day_start + timedelta(days=1))
        if day in dates and seg_start < seg_end:
            segments.append(
                _segment(
                    day,
                    _minute_of(seg_start, day),
                    _minute_of(seg_end, day),
                    kind,
                    index,
                    continued=seg_start > begin,
                    continues=seg_end < finish,
                )
            )
        day += timedelta(days=1)
    return segments


def expand_rules(
    rules: Iterable[TimeRule],
    window: Windows,
    start: date,
    days: int,
    resolvers: Resolvers,
) -> list[dict[str, Any]]:
    """Expand rules into occurrences for ``days`` days starting at ``start``."""
    dates = [start + timedelta(days=i) for i in range(days)]
    date_set = set(dates)
    result: list[dict[str, Any]] = []
    for index, rule in enumerate(rules):
        if rule.type == "pattern" and rule.pattern is not None:
            dots, bands, per_hour = pattern_occurrences(rule.pattern, window)
            for day in dates:
                if day.weekday() not in rule.weekdays:
                    continue
                for minute in dots:
                    result.append(
                        _point_occurrence(
                            day, datetime.combine(day, time()) + timedelta(minutes=minute),
                            "pattern", index,
                        )
                    )
                for band_start, band_end in bands:
                    result.append(
                        _segment(day, band_start, band_end, "band", index, per_hour=per_hour)
                    )
            continue

        if rule.type == "block" and rule.start and rule.end:
            # Look one day back so a block that started yesterday evening shows up.
            for day in [start - timedelta(days=1), *dates]:
                if day.weekday() not in rule.weekdays:
                    continue
                begin = resolve_point(rule.start, day, resolvers)
                finish = resolve_point(rule.end, day, resolvers)
                if begin is None or finish is None:
                    continue
                if finish <= begin:
                    finish = resolve_point(rule.end, day + timedelta(days=1), resolvers)
                    if finish is None or finish <= begin:
                        continue
                result.extend(split_block(begin, finish, "block", index, date_set))
            continue

        if rule.start is None:
            continue
        seen: set[datetime] = set()
        # Offsets can move a sun or entity time into the day before or after.
        for day in [start - timedelta(days=1), *dates, start + timedelta(days=days)]:
            moment = resolve_point(rule.start, day, resolvers)
            if moment is None or moment in seen or moment.date() not in date_set:
                continue
            seen.add(moment)
            if moment.weekday() not in rule.weekdays:
                continue
            if not in_window(moment.time(), window):
                continue
            result.append(_point_occurrence(moment.date(), moment, rule.type, index))
    result.sort(key=lambda occ: (occ["date"], occ["start_min"]))
    return result


def expand_schedule_helper(
    schedule: dict[str, list[dict[str, Any]]],
    weekday_keys: tuple[str, ...],
    start: date,
    days: int,
) -> list[dict[str, Any]]:
    """Expand a schedule helper (``Schedule.get_schedule()``) into blocks."""
    result = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        for index, block in enumerate(schedule.get(weekday_keys[day.weekday()], []) or []):
            begin, finish = block.get("from"), block.get("to")
            if not isinstance(begin, time) or not isinstance(finish, time):
                continue
            start_min = begin.hour * 60 + begin.minute
            end_min = (
                MINUTES_PER_DAY if finish == time.max else finish.hour * 60 + finish.minute
            )
            if end_min > start_min:
                result.append(_segment(day, start_min, end_min, "block", index))
    return result
