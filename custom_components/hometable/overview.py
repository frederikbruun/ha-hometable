"""Collect automations and schedule helpers and build the timeline payload."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import date, datetime, time, timedelta
from typing import Any
from urllib.parse import quote

import astral.sun
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.util import dt as dt_util

from .conflicts import device_entities, find_conflicts
from .const import (
    DOMAIN,
    MAX_OCCURRENCES_PER_ITEM,
    MAX_OCCURRENCES_TOTAL,
    MAX_RULES_PER_ITEM,
    SCHEDULE_WEEKDAYS,
    SUN_EVENTS,
)
from .occurrences import Resolvers, expand_rules, expand_schedule_helper
from .parser import ALL_DAYS, TimeRule, describe_condition, parse_automation
from .runs import logbook_start, runs_known_from
from .schedule_model import (
    FALLBACK_SUN_MINUTES,
    condition_config,
    end_service_calls,
    from_automation,
    is_managed_id,
    model_rule,
    step_rules,
)
from .scheduler_import import scheduler_items
from .targets import add_names, referenced_entities

_LOGGER = logging.getLogger(__name__)

AUTOMATION_DOMAIN = "automation"
SCHEDULE_DOMAIN = "schedule"
ENTITY_COMPONENTS = "entity_components"


def _sun_moment(hass: HomeAssistant, day: date, event: str) -> datetime | None:
    """When a sun event happens on a day, or None if it doesn't (far north or south)."""
    function, depression = SUN_EVENTS[event]
    if depression is None:
        return get_astral_event_date(hass, function, day)
    observer = astral.Observer(hass.config.latitude, hass.config.longitude, hass.config.elevation)
    try:
        return getattr(astral.sun, function)(observer, day, depression=depression)
    except ValueError:
        return None


def make_resolvers(hass: HomeAssistant) -> Resolvers:
    """Resolvers backed by Home Assistant's sun helper and current states."""
    cache: dict[tuple[date, str], datetime | None] = {}

    def sun(day: date, event: str) -> datetime | None:
        key = (day, event)
        if key not in cache:
            moment = _sun_moment(hass, day, event)
            cache[key] = None if moment is None else dt_util.as_local(moment).replace(tzinfo=None)
        return cache[key]

    def entity(entity_id: str) -> time | datetime | None:
        state = hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None
        if entity_id.startswith("input_datetime."):
            has_date = state.attributes.get("has_date")
            has_time = state.attributes.get("has_time")
            if has_time and not has_date:
                return dt_util.parse_time(state.state)
            if has_time and has_date:
                parsed = dt_util.parse_datetime(state.state)
                return parsed.replace(tzinfo=None) if parsed else None
            # Only a date: Home Assistant triggers at midnight.
            day = dt_util.parse_date(state.state) if has_date else None
            return datetime.combine(day, time.min) if day else None
        parsed = dt_util.parse_datetime(state.state)
        if parsed is None:
            return None
        if parsed.tzinfo is not None:
            parsed = dt_util.as_local(parsed)
        return parsed.replace(tzinfo=None)

    return Resolvers(sun=sun, entity=entity)


def is_active_now(hass: HomeAssistant, model: dict[str, Any]) -> bool:
    """True if a schedule with a start and an end is inside its block right now."""
    if model.get("end") is None:
        return False
    now = dt_util.now()
    today = now.date()
    minute = now.hour * 60 + now.minute
    for occ in expand_rules([model_rule(model)], None, today, 1, make_resolvers(hass)):
        if occ["date"] == today.isoformat() and occ["start_min"] <= minute < occ["end_min"]:
            return True
    return False


def sun_minutes_on(hass: HomeAssistant, day: date):
    """Callback for schedule_model: a sun event's minute of day on ``day``."""
    resolvers = make_resolvers(hass)

    def resolve(point: dict[str, Any]) -> int:
        moment = resolvers.sun(day, point["event"])
        if moment is None:
            return FALLBACK_SUN_MINUTES[point["event"]]
        return moment.hour * 60 + moment.minute

    return resolve


def sun_minutes_year(hass: HomeAssistant) -> list:
    """Resolvers for every day of the coming year.

    Sampling every day (not every few weeks) matters: the latest sunset can fall
    between samples and flip an overnight decision by a few minutes.
    """
    today = dt_util.now().date()
    return [sun_minutes_on(hass, today + timedelta(days=i)) for i in range(366)]


def _area(
    hass: HomeAssistant, entity_id: str
) -> tuple[str | None, str | None]:
    ent_reg = er.async_get(hass)
    entry = ent_reg.async_get(entity_id)
    if entry is None:
        return None, None
    area_id = entry.area_id
    if area_id is None and entry.device_id:
        device = dr.async_get(hass).async_get(entry.device_id)
        area_id = device.area_id if device else None
    if area_id is None:
        return None, None
    area = ar.async_get(hass).async_get_area(area_id)
    return area_id, area.name if area else None


def _components(hass: HomeAssistant) -> dict[str, Any]:
    return hass.data.get(ENTITY_COMPONENTS, {})


def _model_conditions(model: dict[str, Any]) -> list[dict[str, Any]]:
    # Weekdays are part of the rule text, so only the extra conditions are listed.
    return [describe_condition(condition_config(c)) for c in model["conditions"]]


def fingerprint(raw_config: Any) -> str | None:
    """A short hash of an automation's config, to notice changes made elsewhere."""
    if raw_config is None:
        return None
    data = json.dumps(raw_config, sort_keys=True, default=str)
    return hashlib.sha256(data.encode()).hexdigest()[:16]


def _mark_paused(hass: HomeAssistant, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flag occurrences that fall in a pause, and automations Hometable paused.

    Returns the pauses for the panel.
    """
    manager = hass.data.get(DOMAIN, {}).get("pauses")
    if manager is None:
        return []
    zone = dt_util.get_default_time_zone()
    for item in items:
        if item["kind"] != "automation":
            continue
        item["paused_until"] = manager.paused_until(item["entity_id"])
        windows = manager.windows(item["entity_id"])
        for occ in item["occurrences"] if windows else ():
            clock = time(occ["start_min"] // 60, occ["start_min"] % 60, tzinfo=zone)
            moment = datetime.combine(date.fromisoformat(occ["date"]), clock)
            if any(start <= moment and (end is None or moment < end) for start, end in windows):
                occ["paused"] = True
    return manager.as_list()


def unique_rules(rules: list[TimeRule]) -> list[TimeRule]:
    """Drop duplicate rules (same times and days) and cap how many are kept."""
    seen: set[str] = set()
    result = []
    for rule in rules:
        key = json.dumps(rule.as_dict(), sort_keys=True)
        if key not in seen:
            seen.add(key)
            result.append(rule)
    return result[:MAX_RULES_PER_ITEM]


def _capped(occurrences: list[dict[str, Any]], limit: int) -> tuple[list[dict[str, Any]], bool]:
    """Keep the earliest ``limit`` occurrences."""
    if len(occurrences) <= limit:
        return occurrences, False
    occurrences.sort(key=lambda occ: (occ["date"], occ["start_min"]))
    return occurrences[:limit], True


def _automation_items(
    hass: HomeAssistant, start: date, days: int, resolvers: Resolvers
) -> list[dict[str, Any]]:
    component = _components(hass).get(AUTOMATION_DOMAIN)
    if component is None:
        return []
    items = []
    recorded_from = logbook_start(hass)
    for entity in list(component.entities):
        try:
            item = _automation_item(hass, entity, start, days, resolvers)
            state = hass.states.get(entity.entity_id)
            item["runs_from"] = runs_known_from(hass, entity.entity_id, state, recorded_from)
            items.append(item)
        except Exception:
            _LOGGER.exception("Could not read automation %s", entity.entity_id)
    return items


def _automation_item(
    hass: HomeAssistant, entity: Any, start: date, days: int, resolvers: Resolvers
) -> dict[str, Any]:
    raw = getattr(entity, "raw_config", None)
    unique_id = entity.unique_id
    state = hass.states.get(entity.entity_id)
    parsed = parse_automation(raw)
    for described in (*parsed.actions, *parsed.conditions, *parsed.event_triggers):
        add_names(hass, described)
    managed = is_managed_id(unique_id)
    model = from_automation(raw) if managed else None
    if model is not None:
        rules: list[TimeRule] = [model_rule(model)]
        conditions = _model_conditions(model)
        conditional = bool(model["conditions"])
        window = None
        targets = [t["entity_id"] for t in model["targets"]]
    else:
        rules = unique_rules(parsed.rules)
        conditions = parsed.conditions
        conditional = parsed.conditional
        window = parsed.windows
        targets = [*parsed.entities]
        for domain, refs in parsed.refs:
            targets.extend(referenced_entities(hass, domain, refs))
    area_id, area_name = _area(hass, entity.entity_id)
    attributes = state.attributes if state else {}
    last = attributes.get("last_triggered")
    occurrences = expand_rules(rules, window, start, days, resolvers)
    if model is not None:
        # Steps are markers inside the block; "step" tells which one.
        for index, rule in enumerate(step_rules(model)):
            for occ in expand_rules([rule], None, start, days, resolvers):
                occurrences.append({**occ, "kind": "step", "rule": 0, "step": index})
    return {
        "key": entity.entity_id,
        "kind": "automation",
        "id": unique_id,
        "entity_id": entity.entity_id,
        "name": (attributes.get("friendly_name") or entity.name or entity.entity_id),
        "enabled": state is not None and state.state == STATE_ON,
        "available": state is not None and state.state != STATE_UNAVAILABLE,
        "area_id": area_id,
        "area_name": area_name,
        "icon": attributes.get("icon"),
        "edit_url": f"/config/automation/edit/{quote(unique_id, safe='')}" if unique_id else None,
        "fingerprint": fingerprint(raw),
        "last_triggered": last.isoformat() if isinstance(last, datetime) else last,
        "timed": bool(rules),
        "rules": [rule.as_dict() for rule in rules],
        "occurrences": occurrences,
        "conditions": conditions,
        "conditional": conditional,
        "actions": parsed.actions,
        "targets": device_entities(list(dict.fromkeys(targets))),
        "event_triggers": parsed.event_triggers,
        "managed": managed,
        "model": model,
        "active_now": model is not None and is_active_now(hass, model),
    }


def _read_schedule(entity: Any) -> dict[str, Any] | None:
    """Weekday blocks of a schedule helper.

    ``get_schedule()`` exists from Home Assistant 2025.3. Older versions keep the
    same validated config on the entity, so that is used as a fallback.
    """
    get_schedule = getattr(entity, "get_schedule", None)
    if get_schedule is not None:
        return get_schedule()
    config = getattr(entity, "_config", None)
    if isinstance(config, dict):
        return {day: config.get(day, []) for day in SCHEDULE_WEEKDAYS}
    return None


def _schedule_items(hass: HomeAssistant, start: date, days: int) -> list[dict[str, Any]]:
    component = _components(hass).get(SCHEDULE_DOMAIN)
    if component is None:
        return []
    items = []
    for entity in list(component.entities):
        try:
            schedule = _read_schedule(entity)
            if schedule is None:
                continue
        except Exception:
            _LOGGER.exception("Could not read schedule %s", entity.entity_id)
            continue
        state = hass.states.get(entity.entity_id)
        attributes = state.attributes if state else {}
        area_id, area_name = _area(hass, entity.entity_id)
        blocks_per_day = {
            index: [
                {"from": b["from"].strftime("%H:%M"), "to": "24:00" if b["to"] == time.max else b["to"].strftime("%H:%M")}
                for b in schedule.get(key, []) or []
            ]
            for index, key in enumerate(SCHEDULE_WEEKDAYS)
        }
        items.append(
            {
                "key": entity.entity_id,
                "kind": "schedule",
                "id": entity.unique_id,
                "entity_id": entity.entity_id,
                "name": attributes.get("friendly_name") or entity.name or entity.entity_id,
                "enabled": True,
                "available": state is not None and state.state != STATE_UNAVAILABLE,
                "active": state is not None and state.state == STATE_ON,
                "area_id": area_id,
                "area_name": area_name,
                "icon": attributes.get("icon"),
                "edit_url": "/config/helpers",
                "last_triggered": None,
                "timed": True,
                "rules": [{"type": "schedule", "days": sorted(ALL_DAYS), "blocks": blocks_per_day}],
                "occurrences": expand_schedule_helper(schedule, SCHEDULE_WEEKDAYS, start, days),
                "conditions": [],
                "conditional": False,
                "actions": [],
                "targets": [],
                "event_triggers": [],
                "managed": False,
                "model": None,
            }
        )
    return items


def build_overview(
    hass: HomeAssistant, start: date, days: int, *, conflicts: bool = True
) -> dict[str, Any]:
    """The full payload for the panel."""
    resolvers = make_resolvers(hass)
    sun = {}
    for offset in range(days):
        day = start + timedelta(days=offset)
        sun[day.isoformat()] = {
            event: (moment.strftime("%H:%M") if (moment := resolvers.sun(day, event)) else None)
            for event in ("sunrise", "sunset")
        }
    items = (
        _automation_items(hass, start, days, resolvers)
        + _schedule_items(hass, start, days)
        + scheduler_items(hass, start, days, resolvers)
    )
    budget = MAX_OCCURRENCES_TOTAL
    for item in items:
        limit = max(min(budget, MAX_OCCURRENCES_PER_ITEM), 0)
        item["occurrences"], item["truncated"] = _capped(item["occurrences"], limit)
        budget -= len(item["occurrences"])
    pauses = _mark_paused(hass, items)
    if conflicts:
        found = find_conflicts([i for i in items if not i.get("paused_until")])
        for item in items:
            item["conflicts"] = found.get(item["key"], [])
    return {
        "generated_at": dt_util.now().isoformat(),
        "timezone": str(dt_util.get_default_time_zone()),
        "start": start.isoformat(),
        "days": days,
        "sun": sun,
        "items": items,
        "pauses": pauses,
        "truncated": any(item["truncated"] for item in items),
    }


CONFLICT_CHECK_DAYS = 7


def conflicts_for_model(
    hass: HomeAssistant, model: dict[str, Any], exclude: set[str] | None = None
) -> list[dict[str, Any]]:
    """What a schedule being edited would clash with over the coming week."""
    start = dt_util.now().date()
    others = [
        item
        for item in build_overview(hass, start, CONFLICT_CHECK_DAYS, conflicts=False)["items"]
        if not (model.get("id") and item.get("id") == model["id"])
        and item["key"] not in (exclude or set())
        and not item.get("paused_until")
    ]
    draft = {
        "key": "__draft__",
        "name": model.get("name") or "",
        "enabled": True,
        "targets": device_entities([t["entity_id"] for t in model["targets"]]),
        "occurrences": expand_rules(
            [model_rule(model)], None, start, CONFLICT_CHECK_DAYS, make_resolvers(hass)
        ),
    }
    return find_conflicts([draft, *others]).get("__draft__", [])


def timed_automation_ids(hass: HomeAssistant) -> list[str]:
    """Entity ids of automations that run at times we can see (what a vacation pauses)."""
    component = _components(hass).get(AUTOMATION_DOMAIN)
    if component is None:
        return []
    ids = []
    for entity in list(component.entities):
        raw = getattr(entity, "raw_config", None)
        if (is_managed_id(entity.unique_id) and from_automation(raw)) or parse_automation(raw).rules:
            ids.append(entity.entity_id)
    return ids


async def async_run_end(
    hass: HomeAssistant, model: dict[str, Any], entity_ids: set[str] | None = None
) -> tuple[list[str], list[str]]:
    """Set a schedule's devices to their default state now; returns those done and those not.

    One device that doesn't answer must not leave the others switched on.
    """

    async def run(call: dict[str, Any]) -> bool:
        domain, service = call["action"].split(".", 1)
        try:
            await hass.services.async_call(
                domain, service, call.get("data"), blocking=True, target=call["target"]
            )
        except Exception as err:  # noqa: BLE001 - every integration has its own kinds
            _LOGGER.warning(
                "Could not set %s to its default state: %s", call["target"]["entity_id"], err
            )
            return False
        return True

    calls = end_service_calls(model, entity_ids)
    results = await asyncio.gather(*(run(call) for call in calls))
    done: list[str] = []
    failed: list[str] = []
    for call, worked in zip(calls, results, strict=True):
        (done if worked else failed).append(call["target"]["entity_id"])
    return done, failed


async def async_reset_running(hass: HomeAssistant, entity_ids: list[str]) -> None:
    """Run the end actions of Hometable schedules that are in their block right now."""
    component = _components(hass).get(AUTOMATION_DOMAIN)
    if component is None:
        return
    for entity in list(component.entities):
        if entity.entity_id not in entity_ids:
            continue
        model = from_automation(getattr(entity, "raw_config", None))
        if model is not None and is_active_now(hass, model):
            await async_run_end(hass, model)
