"""Read schedules from nielsfaber's Scheduler component, and convert them.

Scheduler keeps its schedules in its own storage and runs them itself; they are
not automations. It offers no API to other integrations, so this module reads
its schedule entities defensively and never writes to it. Anything it does not
recognise is skipped (on the timeline) or reported (when converting).
"""

from __future__ import annotations

from datetime import date, timedelta
import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .conflicts import device_entities
from .occurrences import Resolvers, expand_rules
from .parser import ALL_DAYS, TimePoint, TimeRule, describe_condition
from .const import MAX_STEPS
from .schedule_model import DOMAIN_ACTIONS, FALLBACK_SUN_MINUTES

_LOGGER = logging.getLogger(__name__)

SCHEDULER_DOMAIN = "scheduler"
_WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_SUN_RE = re.compile(r"^(sunrise|sunset)([+-])(\d{1,2}):(\d{2})(?::(\d{2}))?$")
MAX_SCHEDULES = 200


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def read_schedules(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Scheduler's schedules as plain dicts, with their entity ids."""
    data = hass.data.get(SCHEDULER_DOMAIN)
    entities = data.get("schedules") if isinstance(data, dict) else None
    if not isinstance(entities, dict):
        return []
    schedules = []
    for entity in list(entities.values())[:MAX_SCHEDULES]:
        schedule = getattr(entity, "schedule", None)
        entity_id = getattr(entity, "entity_id", None)
        if not isinstance(schedule, dict) or not entity_id:
            continue
        if getattr(entity, "enabled", True) is False:  # disabled in the entity registry
            continue
        schedules.append({**schedule, "entity_id": entity_id})
    return schedules


def parse_point(text: Any) -> TimePoint | None:
    """'07:00', '07:00:00', 'sunrise+00:30' or 'sunset-01:00:00'."""
    if not isinstance(text, str):
        return None
    match = _SUN_RE.match(text.strip())
    if match:
        event, sign, hours, minutes, seconds = match.groups()
        offset = timedelta(hours=int(hours), minutes=int(minutes), seconds=int(seconds or 0))
        return TimePoint("sun", event=event, offset=-offset if sign == "-" else offset)
    parsed = dt_util.parse_time(text.strip())
    return TimePoint("fixed", at=parsed) if parsed else None


def parse_days(weekdays: Any) -> frozenset[int]:
    """Scheduler's weekdays; 'workday' is taken as Monday to Friday."""
    days: set[int] = set()
    for day in weekdays if isinstance(weekdays, list) else []:
        if day == "daily":
            days |= ALL_DAYS
        elif day == "workday":
            days |= {0, 1, 2, 3, 4}
        elif day == "weekend":
            days |= {5, 6}
        elif day in _WEEKDAYS:
            days.add(_WEEKDAYS.index(day))
    return frozenset(days) or ALL_DAYS


def _slot_rule(slot: dict[str, Any], days: frozenset[int]) -> TimeRule | None:
    start = parse_point(slot.get("start"))
    if start is None:
        return None
    stop = parse_point(slot.get("stop")) if slot.get("stop") else None
    if stop is not None:
        return TimeRule("block", start=start, end=stop, weekdays=days)
    return TimeRule("time" if start.kind == "fixed" else "sun", start=start, weekdays=days)


def _slot_entities(slot: dict[str, Any]) -> list[str]:
    found = []
    for action in slot.get("actions") or []:
        entity_id = action.get("entity_id") if isinstance(action, dict) else None
        service = action.get("service") if isinstance(action, dict) else None
        if not entity_id and isinstance(service, str) and service.startswith("script."):
            entity_id = service  # 'script.my_script' called as a service
        if isinstance(entity_id, str) and entity_id not in found:
            found.append(entity_id)
    return found


def _ha_condition(cond: dict[str, Any]) -> dict[str, Any]:
    match_type = cond.get("match_type")
    base = {"entity_id": cond.get("entity_id")}
    if match_type in ("below", "above"):
        return {"condition": "numeric_state", **base, match_type: cond.get("value")}
    state = {"condition": "state", **base, "state": cond.get("value")}
    return {"condition": "not", "conditions": [state]} if match_type == "not" else state


def _in_range(day: str, schedule: dict[str, Any]) -> bool:
    start, end = schedule.get("start_date"), schedule.get("end_date")
    return (not start or day >= str(start)) and (not end or day <= str(end))


def scheduler_items(
    hass: HomeAssistant, start: date, days: int, resolvers: Resolvers
) -> list[dict[str, Any]]:
    """Overview items for Scheduler's schedules."""
    items = []
    for schedule in read_schedules(hass):
        try:
            item = _item(hass, schedule, start, days, resolvers)
        except Exception:  # noqa: BLE001 - another integration's data; never break the panel
            _LOGGER.debug("Skipping Scheduler schedule %s", schedule.get("entity_id"), exc_info=True)
            continue
        if item["timed"]:  # nothing we can place on a timeline is left out
            items.append(item)
    return items


def _item(
    hass: HomeAssistant, schedule: dict[str, Any], start: date, days: int, resolvers: Resolvers
) -> dict[str, Any]:
    entity_id = schedule["entity_id"]
    state = hass.states.get(entity_id)
    week = parse_days(schedule.get("weekdays"))
    slots = [s for s in schedule.get("timeslots") or [] if isinstance(s, dict)]
    rules = [rule for rule in (_slot_rule(slot, week) for slot in slots) if rule]
    occurrences = [
        occ
        for occ in expand_rules(rules, None, start, days, resolvers)
        if _in_range(occ["date"], schedule)
    ]
    entities: list[str] = []
    actions = []
    rule_actions = [
        [
            {"action": a["service"], "entity_ids": _slot_entities({"actions": [a]})}
            for a in slot.get("actions") or []
            if isinstance(a, dict) and isinstance(a.get("service"), str)
        ]
        for slot in slots
        if _slot_rule(slot, week)
    ]
    for slot in slots:
        for e in _slot_entities(slot):
            if e not in entities:
                entities.append(e)
        for action in slot.get("actions") or []:
            if isinstance(action, dict) and isinstance(action.get("service"), str):
                actions.append(
                    {"action": action["service"], "entity_ids": _slot_entities({"actions": [action]})}
                )
    conditions = []
    for slot in slots[:1]:
        for cond in slot.get("conditions") or []:
            if isinstance(cond, dict):
                conditions.append(describe_condition(_ha_condition(cond)))
    attributes = state.attributes if state else {}
    return {
        "key": entity_id,
        "kind": "scheduler",
        "id": schedule.get("schedule_id"),
        "entity_id": entity_id,
        "name": schedule.get("name") or attributes.get("friendly_name") or entity_id,
        "enabled": bool(schedule.get("enabled", True)) and (state is None or state.state != "off"),
        "available": state is not None and state.state != "unavailable",
        "area_id": None,
        "area_name": None,
        "icon": attributes.get("icon"),
        "edit_url": None,
        "fingerprint": None,
        "last_triggered": None,
        "timed": bool(rules),
        "rules": [rule.as_dict() for rule in rules],
        "occurrences": occurrences,
        "conditions": conditions,
        "conditional": bool(conditions),
        "actions": actions[:8],
        "rule_actions": [r[:8] for r in rule_actions],
        "targets": device_entities(entities),
        "event_triggers": [],
        "managed": False,
        "model": None,
        "active_now": False,
    }


# ---------------------------------------------------------------------------
# Converting to a Hometable schedule
# ---------------------------------------------------------------------------


def _point(text: Any, problems: list[dict[str, Any]]) -> dict[str, Any] | None:
    point = parse_point(text)
    if point is None:
        problems.append({"code": "time", "value": str(text)})
        return None
    if point.kind == "sun":
        minutes = int(point.offset.total_seconds() // 60)
        if point.offset.total_seconds() % 60:
            problems.append({"code": "seconds", "info": True})
        return {"type": "sun", "event": point.event, "offset": minutes}
    if point.at.second:
        problems.append({"code": "seconds", "info": True})
    return {"type": "time", "time": point.at.strftime("%H:%M")}


def _action(action: dict[str, Any], problems: list[dict[str, Any]]) -> tuple[str, dict[str, Any]] | None:
    """One of Scheduler's service calls as (entity_id, Hometable action)."""
    try:
        return _convert_action(action, problems)
    except (TypeError, ValueError):  # e.g. a template where a number was expected
        problems.append({"code": "action", "value": str(action.get("service")), "entity_id": action.get("entity_id")})
        return None


def _convert_action(action: dict[str, Any], problems: list[dict[str, Any]]) -> tuple[str, dict[str, Any]] | None:
    service = action.get("service")
    entity_id = action.get("entity_id")
    data = dict(action.get("service_data") or {})
    # A script can be run as its own service, 'script.wake'; the services of the
    # script domain itself (turn_off, toggle, reload ...) are not scripts.
    if (
        isinstance(service, str)
        and service.startswith("script.")
        and service.split(".", 1)[1] not in ("turn_on", "turn_off", "toggle", "reload")
    ):
        entity_id, service = service, "script.turn_on"
    if not isinstance(service, str) or "." not in service or not isinstance(entity_id, str):
        problems.append({"code": "action", "value": str(service)})
        return None
    domain, verb = service.split(".", 1)
    entity_domain = entity_id.split(".", 1)[0]
    if entity_domain not in DOMAIN_ACTIONS:
        problems.append({"code": "domain", "value": entity_id})
        return None
    result: dict[str, Any] | None = None
    if verb == "turn_on" and entity_domain in ("scene", "script") and not data:
        result = {"type": "activate"}
    elif verb == "turn_on" and domain == entity_domain and "on" in DOMAIN_ACTIONS[entity_domain]:
        result = {"type": "on"}
        if entity_domain == "light":
            if "brightness_pct" in data:
                result["brightness"] = min(100, int(data.pop("brightness_pct")))
            elif "brightness" in data:
                result["brightness"] = min(100, round(int(data.pop("brightness")) / 2.55))
            if result.get("brightness") == 0:
                result = {"type": "off"}  # brightness 0 turns a light off
            elif "brightness" in result:
                result["brightness"] = max(1, result["brightness"])
            if "rgb_color" in data:
                result["rgb"] = [int(v) for v in data.pop("rgb_color")]
    elif verb == "turn_off" and domain == entity_domain and "off" in DOMAIN_ACTIONS[entity_domain]:
        result = {"type": "off"}
    elif service == "cover.open_cover":
        result = {"type": "open"}
    elif service == "cover.close_cover":
        result = {"type": "close"}
    elif service == "cover.set_cover_position" and "position" in data:
        result = {"type": "position", "position": int(data.pop("position"))}
    elif service == "climate.set_temperature" and "temperature" in data:
        result = {"type": "temperature", "temperature": float(data.pop("temperature"))}
    elif service == "climate.set_hvac_mode" and data.get("hvac_mode") == "off":
        data.pop("hvac_mode")
        result = {"type": "off"}
    if result is None or data:
        problems.append({"code": "action", "value": service, "entity_id": entity_id})
        return None
    return entity_id, result


def _actions(slot: dict[str, Any], problems: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for action in slot.get("actions") or []:
        if isinstance(action, dict):
            converted = _action(action, problems)
            if converted:
                out[converted[0]] = converted[1]
    return out


def _conditions(slot: dict[str, Any], problems: list[dict[str, Any]]) -> list[dict[str, Any]]:
    conditions = [c for c in slot.get("conditions") or [] if isinstance(c, dict)]
    if len(conditions) > 1 and slot.get("condition_type") == "or":
        problems.append({"code": "or_conditions"})
        return []
    out = []
    for cond in conditions:
        match_type = cond.get("match_type")
        if cond.get("attribute"):
            problems.append({"code": "condition", "value": cond.get("entity_id")})
        elif match_type == "is":
            out.append({"type": "state", "entity_id": cond.get("entity_id"), "state": str(cond.get("value"))})
        elif match_type in ("below", "above"):
            try:
                out.append({"type": match_type, "entity_id": cond.get("entity_id"), "value": float(cond.get("value"))})
            except (TypeError, ValueError):
                problems.append({"code": "condition", "value": cond.get("entity_id")})
        else:
            problems.append({"code": "condition", "value": cond.get("entity_id")})
    return out


def _span(slot: dict[str, Any]) -> tuple[str, str] | None:
    return (slot.get("start"), slot.get("stop")) if slot.get("stop") else None


def convert(schedule: dict[str, Any]) -> dict[str, Any]:
    """A Hometable model for a Scheduler schedule, and what could not be carried over.

    Returns ``{"model": dict | None, "problems": [...]}``. Problems marked
    ``info`` are approximations; any other problem means no model.
    """
    problems: list[dict[str, Any]] = []
    slots = [s for s in schedule.get("timeslots") or [] if isinstance(s, dict)]
    if schedule.get("start_date") or schedule.get("end_date"):
        problems.append({"code": "dates"})
    if schedule.get("repeat_type") not in (None, "repeat"):
        problems.append({"code": "repeat", "value": schedule.get("repeat_type")})
    if "workday" in (schedule.get("weekdays") or []):
        problems.append({"code": "workday", "info": True})

    model: dict[str, Any] | None = None
    if not slots:
        problems.append({"code": "no_slots"})
    elif len(slots) == 1:
        slot = slots[0]
        start = _point(slot.get("start"), problems)
        end = _point(slot.get("stop"), problems) if slot.get("stop") else None
        actions = _actions(slot, problems)
        if end is not None:
            problems.append({"code": "no_end_action", "info": True})
        model = {
            "start": start,
            "end": end,
            "conditions": _conditions(slot, problems),
            "targets": [{"entity_id": e, "start": a, "end": {"type": "none"}} for e, a in actions.items()],
        }
    elif (cycle := _day_cycle(slots)) is not None:
        # A day split in slots, in order of their start time: the first slot of
        # the day is the start, the last one (which runs past midnight) the default,
        # and those in between steps. Every slot then starts on the weekday it
        # starts on in Scheduler.
        ordered = sorted(cycle, key=_start_minutes)
        *during_slots, outside = ordered
        if any((slot.get("conditions") or []) != (outside.get("conditions") or []) for slot in during_slots):
            problems.append({"code": "different_conditions"})
        first = during_slots[0]
        start = _point(first.get("start"), problems)
        end = _point(outside.get("start"), problems)
        phases = [_actions(slot, problems) for slot in ordered]
        entities: list[str] = []
        for phase in phases:
            entities.extend(e for e in phase if e not in entities)
        model = {
            "start": start,
            "end": end,
            "conditions": _conditions(first, problems),
            "targets": [
                {"entity_id": e, "start": phases[0].get(e, {"type": "none"}), "end": phases[-1].get(e, {"type": "none"})}
                for e in entities
            ],
            "steps": [
                {"at": _point(slot.get("start"), problems), "actions": phase}
                for slot, phase in zip(during_slots[1:], phases[1:-1], strict=True)
            ],
        }
    else:
        problems.append({"code": "slots", "value": len(slots)})

    if model is not None and not model["targets"]:
        problems.append({"code": "no_actions"})
    if any(not p.get("info") for p in problems) or model is None:
        return {"model": None, "problems": problems}
    week = parse_days(schedule.get("weekdays"))
    model = {
        "name": schedule.get("name") or "Scheduler",
        "days": [_WEEKDAYS[d] for d in sorted(week)],
        "end_conditions": False,
        **model,
    }
    return {"model": model, "problems": problems}


def _day_cycle(slots: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """The slots in time order if they cover the day end to end, else None.

    Each slot must stop where the next starts, the last one wrapping to the
    first. Sun times can only be ordered with two slots.
    """
    if not 2 <= len(slots) <= MAX_STEPS + 2 or any(_span(slot) is None for slot in slots):
        return None
    fixed = all(
        (p := parse_point(slot.get("start"))) is not None and p.kind == "fixed" for slot in slots
    )
    if not fixed and len(slots) != 2:
        return None
    ordered = (
        sorted(slots, key=lambda slot: parse_point(slot["start"]).at) if fixed else list(slots)
    )
    for current, following in zip(ordered, ordered[1:] + ordered[:1], strict=True):
        if parse_point(current["stop"]) != parse_point(following["start"]):
            return None
    return ordered


def _start_minutes(slot: dict[str, Any]) -> int:
    """Rough start of a slot in minutes of the day (sun times at their usual hour)."""
    point = parse_point(slot.get("start"))
    if point.kind == "fixed":
        return point.at.hour * 60 + point.at.minute
    return FALLBACK_SUN_MINUTES[point.event] + int(point.offset.total_seconds() // 60)


def _slot_length(slot: dict[str, Any]) -> int:
    """Rough length of a slot in minutes (sun times at their usual hour)."""
    start, stop = parse_point(slot.get("start")), parse_point(slot.get("stop"))
    if not start or not stop:
        return 0

    def minutes(point: TimePoint) -> int:
        if point.kind == "fixed":
            return point.at.hour * 60 + point.at.minute
        base = FALLBACK_SUN_MINUTES[point.event]
        return base + int(point.offset.total_seconds() // 60)

    return (minutes(stop) - minutes(start)) % (24 * 60)


def find_schedule(hass: HomeAssistant, entity_id: str) -> dict[str, Any] | None:
    return next((s for s in read_schedules(hass) if s["entity_id"] == entity_id), None)
