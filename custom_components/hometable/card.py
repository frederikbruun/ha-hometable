"""Data for the Lovelace card, which every logged-in user may see.

Only names, icons and times go out, and only for entities the user may see,
unless an admin has allowed the card to show what each event does. Conditions
and automation configs never do.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from itertools import zip_longest
from typing import Any

from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_READ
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
    hass: HomeAssistant,
    user: User,
    areas: list[str] | None = None,
    keys: list[str] | None = None,
) -> dict[str, Any]:
    details = card_details_allowed(hass)
    now = dt_util.now()
    today = now.date()
    overview = build_overview(hass, today, 2, conflicts=False)
    items = []
    events = []
    running = []
    for item in overview["items"]:
        if not item["timed"] or not item.get("enabled", True) or item.get("paused_until"):
            continue
        if areas and item.get("area_id") not in areas:
            continue
        if keys and item["key"] not in keys:
            continue
        if not user.permissions.check_entity(item["entity_id"], POLICY_READ):
            continue
        domain = _domain(item)
        base = {"key": item["key"], "name": item["name"], "icon": item.get("icon"), "domain": domain}

        def event(at: datetime, phase: str, step: int | None = None, **extra: Any) -> dict[str, Any]:
            data = {**base, "at": at, "phase": phase, **extra}  # noqa: B023 - used within this item
            if step is not None:
                data["step"] = step
            if details:
                data["does"] = _does(item, phase, step)  # noqa: B023
            return data

        spans = []
        blocks = []
        repeats = False
        for occ in item["occurrences"]:
            if occ.get("paused"):
                continue
            kind = occ["kind"]
            if occ["date"] == today.isoformat() and kind != "step":
                spans.append({"start_min": occ["start_min"], "end_min": occ.get("end_min")})
            if kind == "band":
                continue
            at = _at(occ["date"], occ["start_min"])
            if kind == "pattern":
                # Only the next time: something that runs every hour would fill the whole card.
                if at >= now and not repeats:
                    repeats = True
                    events.append(event(at, "point"))
            elif kind == "step":
                events.append(event(at, "step", occ.get("step")))
            elif occ.get("end_min") is None:
                events.append(event(at, "point"))
            else:
                blocks.append(occ)
        blocks.sort(key=lambda o: (o["date"], o["start_min"]))
        for occ, following in zip_longest(blocks, blocks[1:]):
            start, stop = _at(occ["date"], occ["start_min"]), _at(occ["date"], occ["end_min"])
            until = stop
            # A block that runs past midnight is two segments; its end is the second one's.
            if occ.get("continues") and following is not None and following.get("continued"):
                until = _at(following["date"], following["end_min"])
            if not occ.get("continued"):
                events.append(event(start, "start", until=until))
            if not occ.get("continues"):
                events.append(event(stop, "end"))
            if start <= now < stop:
                running.append(event(start, "start", until=until))
        items.append({**base, "spans": spans})

    events.sort(key=lambda e: e["at"])
    upcoming = [e for e in events if e["at"] >= now][:MAX_EVENTS]

    def out(e: dict[str, Any]) -> dict[str, Any]:
        data = {**e, "at": e["at"].isoformat()}
        if e.get("until") is not None:
            data["until"] = e["until"].isoformat()
        else:
            data.pop("until", None)
        return data

    return {
        "now": now.isoformat(),
        "date": today.isoformat(),
        "sun": overview["sun"].get(today.isoformat()),
        "details": details,
        "items": items,
        "running": [out(e) for e in running],
        "events": [out(e) for e in upcoming],
    }
