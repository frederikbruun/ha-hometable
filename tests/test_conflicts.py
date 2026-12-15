"""Tests for finding schedules that set the same device at the same time."""

from custom_components.hometable.conflicts import device_entities, find_conflicts
from custom_components.hometable.parser import controlled_entities


def _item(key, targets, occurrences, enabled=True):
    return {"key": key, "name": key.title(), "enabled": enabled, "targets": targets, "occurrences": occurrences}


def _block(day, start, end):
    return {"date": day, "start_min": start, "end_min": end}


def _point(day, minute):
    return {"date": day, "start_min": minute, "end_min": None}


def test_overlapping_blocks_on_a_shared_light():
    evening = _item("evening", ["light.stue"], [_block("2026-12-14", 18 * 60, 23 * 60)])
    night = _item("night", ["light.stue", "switch.tv"], [_point("2026-12-14", 22 * 60)])
    found = find_conflicts([evening, night])
    assert found["evening"] == [
        {
            "key": "night",
            "name": "Night",
            "entity_ids": ["light.stue"],
            "date": "2026-12-14",
            "start_min": 22 * 60,
            "end_min": 22 * 60 + 1,
            "dates": 1,
        }
    ]
    assert found["night"][0]["key"] == "evening"


def test_no_conflict_without_overlap_or_shared_device_or_when_disabled():
    a = _item("a", ["light.stue"], [_block("2026-12-14", 60, 120)])
    later = _item("later", ["light.stue"], [_block("2026-12-14", 120, 180)])  # touching is fine
    other_day = _item("other_day", ["light.stue"], [_block("2026-12-15", 60, 120)])
    other_light = _item("other_light", ["light.kitchen"], [_block("2026-12-14", 60, 120)])
    disabled = _item("disabled", ["light.stue"], [_block("2026-12-14", 60, 120)], enabled=False)
    assert find_conflicts([a, later, other_day, other_light, disabled]) == {}


def test_counts_every_date_with_an_overlap():
    days = [f"2026-12-{d}" for d in (14, 15, 16)]
    a = _item("a", ["switch.kaffe"], [_point(day, 6 * 60) for day in days])
    b = _item("b", ["switch.kaffe"], [_block(day, 5 * 60, 7 * 60) for day in days[1:]])
    assert find_conflicts([a, b])["a"][0]["dates"] == 2


def test_only_device_domains_count():
    assert device_entities(["light.a", "script.b", "scene.c", "notify.d", "cover.e"]) == [
        "light.a",
        "cover.e",
    ]


def test_controlled_entities_walks_branches():
    actions = [
        {"action": "light.turn_on", "target": {"entity_id": ["light.a", "light.b"]}},
        {"choose": [{"conditions": [], "sequence": [{"service": "switch.turn_off", "entity_id": "switch.c"}]}]},
        {"if": [], "then": [{"action": "cover.open_cover", "data": {"entity_id": "cover.d"}}]},
        {"action": "light.turn_off", "target": {"entity_id": "light.a"}, "enabled": True},
        {"action": "light.turn_off", "target": {"entity_id": "light.x"}, "enabled": False},
    ]
    assert controlled_entities(actions) == ["light.a", "light.b", "switch.c", "cover.d"]
