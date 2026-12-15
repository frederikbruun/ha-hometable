"""Data for the Lovelace card, which every logged-in user may see.

Only names, icons and times go out, unless an admin has allowed the card to
show what each event does. Conditions and automation configs never do.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .overview import build_overview

OPTION_CARD_DETAILS = "card_details"
MAX_EVENTS = 60


def card_details_allowed(hass: HomeAssistant) -> bool:
    entries = hass.config_entries.async_entries(DOMAIN)
    return bool(entries and entries[0].options.get(OPTION_CARD_DETAILS, False))


def _at(day: str, minute: int) -> datetime:
    """The wall-clock time `minute` on `day` (minutes count clock time, not elapsed time)."""
    zone = dt_util.get_default_time_zone()
    days, minute = divmod(minute, 24 * 60)  # 24:00 is midnight of the next day
    return datetime.combine(
        date.fromisoformat(day) + timedelta(days=days), time(minute // 60, minute % 60), tzinfo=zone
    )


def _domain(item: dict[str, Any]) -> str | None:
    """The kind of device an item controls, for the card's colors."""
    if item["kind"] == "schedule":
        return "schedule"
    for entity_id in item.get("targets") or []:
        return entity_id.split(".", 1)[0]
    for action in item.get("actions") or []:
        return action["action"].split(".", 1)[0]
    return None


def _does(item: dict[str, Any], phase: str, step: int | None) -> list[dict[str, Any]]:
    """What happens at one event, as {entity_id, action} (Hometable) or service calls."""
    model = item.get("model")
    if model is None:
        return [dict(a) for a in item.get("actions") or []] if phase in ("start", "point") else []
    if phase == "step" and step is not None and step < len(model.get("steps", [])):
        return [{"entity_id": e, "action": a} for e, a in model["steps"][step]["actions"].items()]
    key = "end" if phase == "end" else "start"
    return [
        {"entity_id": t["entity_id"], "action": t[key]}
        for t in model["targets"]
        if t[key]["type"] != "none"
    ]


def build_card(
    hass: HomeAssistant, areas: list[str] | None = None, keys: list[str] | None = None
) -> dict[str, Any]:
    details = card_details_allowed(hass)
    today = dt_util.now().date()
    overview = build_overview(hass, today, 2)
    items = []
    events = []
    for item in overview["items"]:
        if not item["timed"] or not item.get("enabled", True) or item.get("paused_until"):
            continue
        if areas and item.get("area_id") not in areas:
            continue
        if keys and item["key"] not in keys:
            continue
        domain = _domain(item)
        spans = []
        for occ in item["occurrences"]:
            if occ.get("paused"):
                continue
            kind = occ["kind"]
            is_block = occ.get("end_min") is not None and kind != "step"
            if occ["date"] == today.isoformat() and kind != "step":
                spans.append({"start_min": occ["start_min"], "end_min": occ.get("end_min")})
            base = {"key": item["key"], "name": item["name"], "icon": item.get("icon"), "domain": domain}
            if kind == "step":
                events.append({**base, "at": _at(occ["date"], occ["start_min"]), "phase": "step", "step": occ.get("step")})
            elif is_block and kind != "band":
                if not occ.get("continued"):
                    events.append({**base, "at": _at(occ["date"], occ["start_min"]), "phase": "start",
                                   "until": _at(occ["date"], occ["end_min"])})
                if not occ.get("continues"):
                    events.append({**base, "at": _at(occ["date"], occ["end_min"]), "phase": "end"})
            elif kind != "band":
                events.append({**base, "at": _at(occ["date"], occ["start_min"]), "phase": "point"})
        items.append({"key": item["key"], "name": item["name"], "icon": item.get("icon"), "domain": domain, "spans": spans})
        if details:
            for event in events:
                if event["key"] == item["key"] and "does" not in event:
                    event["does"] = _does(item, event["phase"], event.get("step"))
    now = dt_util.now()
    events.sort(key=lambda e: e["at"])
    # Blocks that have started but not ended are "running now".
    running = [e for e in events if e["phase"] == "start" and e["at"] <= now < e["until"]]
    upcoming = [e for e in events if e["at"] >= now][:MAX_EVENTS]

    def out(event: dict[str, Any]) -> dict[str, Any]:
        return {**event, "at": event["at"].isoformat(), **({"until": event["until"].isoformat()} if "until" in event else {})}

    return {
        "now": now.isoformat(),
        "date": today.isoformat(),
        "sun": overview["sun"].get(today.isoformat()),
        "details": details,
        "items": items,
        "running": [out(e) for e in running],
        "events": [out(e) for e in upcoming],
    }
