"""Occurrence expansion with fixed fake sun times."""

from datetime import date, datetime, time, timedelta

from custom_components.hometable.occurrences import (
    Resolvers,
    expand_rules,
    expand_schedule_helper,
    pattern_occurrences,
)
from custom_components.hometable.parser import Pattern, TimePoint, TimeRule, TimeWindow

MONDAY = date(2026, 12, 14)
SCHEDULE_KEYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def sun(day: date, event: str) -> datetime:
    # Sunrise 08:40, sunset 15:50, shifting one minute later per day.
    base = time(8, 40) if event == "sunrise" else time(15, 50)
    return datetime.combine(day, base) + timedelta(minutes=(day - MONDAY).days)


RESOLVERS = Resolvers(sun=sun, entity=lambda _: None)


def starts(occurrences):
    return [(o["date"], o["start"]) for o in occurrences]


def test_fixed_time_respects_weekdays():
    rule = TimeRule("time", start=TimePoint("fixed", at=time(6, 30)), weekdays=frozenset({0, 2}))
    occ = expand_rules([rule], None, MONDAY, 7, RESOLVERS)
    assert starts(occ) == [("2026-12-14", "06:30"), ("2026-12-16", "06:30")]


def test_sun_with_offset_is_computed_per_day():
    rule = TimeRule(
        "sun", start=TimePoint("sun", event="sunset", offset=timedelta(minutes=-10)),
        weekdays=frozenset(range(7)),
    )
    occ = expand_rules([rule], None, MONDAY, 2, RESOLVERS)
    assert starts(occ) == [("2026-12-14", "15:40"), ("2026-12-15", "15:41")]


def test_window_filters_points():
    rules = [
        TimeRule("time", start=TimePoint("fixed", at=time(h, 0)), weekdays=frozenset(range(7)))
        for h in (5, 12, 23)
    ]
    occ = expand_rules(rules, TimeWindow(time(22, 0), time(6, 0)), MONDAY, 1, RESOLVERS)
    assert starts(occ) == [("2026-12-14", "05:00"), ("2026-12-14", "23:00")]


def test_dense_pattern_becomes_band_clipped_to_window():
    dots, bands, per_hour = pattern_occurrences(
        Pattern("*", "/5", 0), TimeWindow(time(22, 0), time(6, 0))
    )
    assert dots == []
    assert per_hour == 12
    assert bands == [(0, 360), (1320, 1440)]


def test_sparse_pattern_becomes_dots():
    dots, bands, _ = pattern_occurrences(Pattern("/6", 0, 0), None)
    assert dots == [0, 360, 720, 1080]
    assert bands == []


def test_block_overnight_is_split_across_days():
    rule = TimeRule(
        "block",
        start=TimePoint("fixed", at=time(22, 0)),
        end=TimePoint("fixed", at=time(6, 0)),
        weekdays=frozenset({0}),  # Monday nights only
    )
    occ = expand_rules([rule], None, MONDAY, 2, RESOLVERS)
    assert [(o["date"], o["start"], o["end"], o["continues"], o["continued"]) for o in occ] == [
        ("2026-12-14", "22:00", "24:00", True, False),
        ("2026-12-15", "00:00", "06:00", False, True),
    ]


def test_block_from_previous_day_spills_into_range():
    rule = TimeRule(
        "block",
        start=TimePoint("sun", event="sunset", offset=timedelta(minutes=-10)),
        end=TimePoint("sun", event="sunrise", offset=timedelta(minutes=15)),
        weekdays=frozenset(range(7)),
    )
    occ = expand_rules([rule], None, MONDAY, 1, RESOLVERS)
    # Sunday evening's block ends Monday 08:54 (sunrise 08:40 on Monday + 15 min... minus a day shift)
    assert occ[0]["start"] == "00:00" and occ[0]["continued"]
    assert occ[1]["start"] == "15:40" and occ[1]["end"] == "24:00"


def test_dst_day_has_fixed_wall_clock_times():
    rule = TimeRule("time", start=TimePoint("fixed", at=time(6, 0)), weekdays=frozenset(range(7)))
    occ = expand_rules([rule], None, date(2027, 3, 28), 1, RESOLVERS)
    assert starts(occ) == [("2027-03-28", "06:00")]


def test_entity_datetime_occurs_once():
    target = datetime(2026, 12, 15, 7, 15)  # noqa: DTZ001 - wall clock time
    resolvers = Resolvers(sun=sun, entity=lambda _: target)
    rule = TimeRule(
        "entity", start=TimePoint("entity", entity_id="sensor.alarm", offset=timedelta(minutes=-5)),
        weekdays=frozenset(range(7)),
    )
    occ = expand_rules([rule], None, MONDAY, 7, resolvers)
    assert starts(occ) == [("2026-12-15", "07:10")]


def test_schedule_helper_blocks_including_midnight():
    schedule = {"monday": [{"from": time(6, 0), "to": time(8, 30)}, {"from": time(22, 0), "to": time.max}]}
    occ = expand_schedule_helper(schedule, SCHEDULE_KEYS, MONDAY, 7)
    assert [(o["start"], o["end"]) for o in occ] == [("06:00", "08:30"), ("22:00", "24:00")]


def test_multiple_windows_must_all_pass():
    rule = TimeRule("time", start=TimePoint("fixed", at=time(7, 0)), weekdays=frozenset(range(7)))
    windows = [TimeWindow(time(8, 0), None), TimeWindow(None, time(10, 0))]
    assert expand_rules([rule], windows, MONDAY, 1, RESOLVERS) == []
    rule9 = TimeRule("time", start=TimePoint("fixed", at=time(9, 0)), weekdays=frozenset(range(7)))
    assert starts(expand_rules([rule9], windows, MONDAY, 1, RESOLVERS)) == [("2026-12-14", "09:00")]


def test_after_equal_before_always_passes():
    rule = TimeRule("time", start=TimePoint("fixed", at=time(7, 0)), weekdays=frozenset(range(7)))
    occ = expand_rules([rule], TimeWindow(time(8, 0), time(8, 0)), MONDAY, 1, RESOLVERS)
    assert starts(occ) == [("2026-12-14", "07:00")]


def test_offset_from_previous_day_lands_on_first_day():
    rule = TimeRule(
        "sun", start=TimePoint("sun", event="sunset", offset=timedelta(hours=8, minutes=30)),
        weekdays=frozenset(range(7)),
    )
    occ = expand_rules([rule], None, MONDAY, 1, RESOLVERS)
    # Sunday's sunset (15:49) + 8:30 is Monday 00:19.
    assert starts(occ) == [("2026-12-14", "00:19")]


def test_zero_step_pattern_does_not_crash():
    assert pattern_occurrences(Pattern("*", "/0", 0), None) == ([], [], 0)
