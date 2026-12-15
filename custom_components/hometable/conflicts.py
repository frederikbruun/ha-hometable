"""Find schedules that control the same device at the same time."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

# Domains whose state an automation actually sets. Scenes, scripts and
# notifications are left out: two automations calling the same script is not a
# conflict we can reason about.
DEVICE_DOMAINS = frozenset(
    {
        "climate",
        "cover",
        "fan",
        "humidifier",
        "input_boolean",
        "lawn_mower",
        "light",
        "lock",
        "media_player",
        "siren",
        "switch",
        "vacuum",
        "valve",
        "water_heater",
    }
)
MAX_CONFLICTS_PER_ITEM = 10


def device_entities(entity_ids: list[str]) -> list[str]:
    return [e for e in entity_ids if e.split(".", 1)[0] in DEVICE_DOMAINS]


def _spans(occurrences: list[dict[str, Any]]) -> dict[str, list[tuple[int, int]]]:
    """Merged busy minutes per date: a block as it is, a single time as one minute."""
    raw: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for occ in occurrences:
        start = occ["start_min"]
        end = occ.get("end_min")
        raw[occ["date"]].append((start, end if end is not None and end > start else start + 1))
    merged: dict[str, list[tuple[int, int]]] = {}
    for day, spans in raw.items():
        out: list[tuple[int, int]] = []
        for start, end in sorted(spans):
            if out and start <= out[-1][1]:
                out[-1] = (out[-1][0], max(out[-1][1], end))
            else:
                out.append((start, end))
        merged[day] = out
    return merged


def _overlap_on(a: list[tuple[int, int]], b: list[tuple[int, int]]) -> tuple[int, int] | None:
    """First overlap of two sorted, merged span lists (two pointers)."""
    i = j = 0
    while i < len(a) and j < len(b):
        start, end = max(a[i][0], b[j][0]), min(a[i][1], b[j][1])
        if start < end:
            return start, end
        if a[i][1] <= b[j][1]:
            i += 1
        else:
            j += 1
    return None


def _first_overlap(
    a: dict[str, list[tuple[int, int]]], b: dict[str, list[tuple[int, int]]]
) -> tuple[str, int, int, int] | None:
    """The first (date, start, end) where a and b overlap, and on how many dates."""
    first = None
    dates = 0
    for day in sorted(set(a) & set(b)):
        hit = _overlap_on(a[day], b[day])
        if hit:
            dates += 1
            if first is None:
                first = (day, *hit)
    return None if first is None else (*first, dates)


def find_conflicts(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Map item key to the other items that set one of its devices at the same time.

    Only enabled items with device targets take part. Each pair is reported on
    both items, with the shared devices and the first overlap.
    """
    candidates = [
        (item, set(item.get("targets") or []), _spans(item["occurrences"]))
        for item in items
        if item.get("enabled") and item.get("targets") and item.get("occurrences")
    ]
    result: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for index, (a, a_targets, a_spans) in enumerate(candidates):
        for b, b_targets, b_spans in candidates[index + 1 :]:
            shared = sorted(a_targets & b_targets)
            if not shared:
                continue
            overlap = _first_overlap(a_spans, b_spans)
            if overlap is None:
                continue
            day, start, end, dates = overlap
            for this, other in ((a, b), (b, a)):
                if len(result[this["key"]]) < MAX_CONFLICTS_PER_ITEM:
                    result[this["key"]].append(
                        {
                            "key": other["key"],
                            "name": other["name"],
                            "entity_ids": shared,
                            "date": day,
                            "start_min": start,
                            "end_min": end,
                            "dates": dates,
                        }
                    )
    return dict(result)
