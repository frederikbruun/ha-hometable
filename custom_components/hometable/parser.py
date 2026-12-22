"""Turn raw automation config into structured, time-aware rules.

Everything here is pure: no Home Assistant objects, only dicts and dataclasses,
so it can be unit tested with plain YAML fixtures. Both the old syntax
(``trigger``/``platform``/``service``) and the new one
(``triggers``/``trigger``/``action``) are accepted.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import time, timedelta
from itertools import islice
from typing import Any

from .const import SUN_EVENTS, WEEKDAYS

ALL_DAYS: frozenset[int] = frozenset(range(7))
_TIME_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})(?::(\d{2}))?\s*\Z")
_ENTITY_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+\Z")
_REGISTRY_ID_RE = re.compile(r"^[0-9a-f]{32}\Z")
_REF_KEYS = ("area_id", "device_id", "floor_id", "label_id")
_MAX_ACTIONS = 8
_MAX_DEPTH = 6
_MAX_ENTITIES = 50


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def as_list(value: Any) -> list[Any]:
    """Return value as a list (None becomes an empty list)."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _first(conf: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in conf:
            return conf[key]
    return None


def parse_time(value: Any) -> time | None:
    """Parse 'HH:MM' or 'HH:MM:SS'. Returns None for anything else."""
    if isinstance(value, time):
        return value
    if not isinstance(value, str):
        return None
    match = _TIME_RE.match(value)
    if not match:
        return None
    hour, minute, second = int(match[1]), int(match[2]), int(match[3] or 0)
    if hour > 23 or minute > 59 or second > 59:
        return None
    return time(hour, minute, second)


def parse_offset(value: Any) -> timedelta | None:
    """Parse an HA time period: '-00:10:00', '01:30', seconds, or a dict."""
    if value is None:
        return timedelta(0)
    if isinstance(value, timedelta):
        return value
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return timedelta(seconds=value)
    if isinstance(value, dict):
        try:
            return timedelta(
                days=float(value.get("days", 0)),
                hours=float(value.get("hours", 0)),
                minutes=float(value.get("minutes", 0)),
                seconds=float(value.get("seconds", 0)),
                milliseconds=float(value.get("milliseconds", 0)),
            )
        except (TypeError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        sign = -1 if text.startswith("-") else 1
        text = text.lstrip("+-")
        parts = text.split(":")
        try:
            if len(parts) == 1:
                return sign * timedelta(seconds=float(parts[0]))
            if len(parts) == 2:
                return sign * timedelta(hours=int(parts[0]), minutes=int(parts[1]))
            if len(parts) == 3:
                return sign * timedelta(
                    hours=int(parts[0]), minutes=int(parts[1]), seconds=float(parts[2])
                )
        except ValueError:
            return None
    return None


def offset_minutes(offset: timedelta) -> int:
    """Return a timedelta as whole minutes (rounded toward zero)."""
    return int(offset.total_seconds() / 60)


def parse_weekdays(value: Any) -> frozenset[int] | None:
    """Parse 'mon' or ['mon', 'tue'] into weekday indexes (0 = Monday)."""
    days = set()
    for item in as_list(value):
        if not isinstance(item, str) or item.lower() not in WEEKDAYS:
            return None
        days.add(WEEKDAYS.index(item.lower()))
    return frozenset(days) if days else None


def is_entity_id(value: Any) -> bool:
    """Return True for 'domain.object_id'."""
    return isinstance(value, str) and bool(_ENTITY_RE.match(value))


def _entity_ids(value: Any) -> list[str]:
    """Entity ids from a list, a single one, or "light.a, light.b" as in older YAML."""
    texts = [v for v in as_list(value) if isinstance(v, str)]
    return [e for text in texts for part in text.split(",") if is_entity_id(e := part.strip())]


def _refs(target: Any) -> dict[str, Any]:
    """The areas, devices, floors and labels in a target; overview.py looks them up."""
    if not isinstance(target, dict):
        return {}
    refs: dict[str, Any] = {}
    for key in _REF_KEYS:
        ids = [v for v in as_list(target.get(key)) if isinstance(v, str) and "{" not in v]
        if ids:
            refs[key] = ids
    if refs and isinstance(target.get("exclude"), dict):
        refs["exclude"] = target["exclude"]
    return refs


def _settings(conf: dict[str, Any]) -> dict[str, Any]:
    """A trigger or condition with its options and target beside the other keys.

    The newer ones, such as ``light.turned_on``, keep them in ``options`` and ``target``.
    """
    options, target = conf.get("options"), conf.get("target")
    return {
        **conf,
        **(options if isinstance(options, dict) else {}),
        **(target if isinstance(target, dict) else {}),
    }


def _enabled(conf: Any) -> bool:
    return not (isinstance(conf, dict) and conf.get("enabled") is False)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TimePoint:
    """A point in a day: fixed clock time, sun event, or entity value."""

    kind: str  # "fixed" | "sun" | "entity"
    at: time | None = None
    event: str | None = None  # "sunrise" | "sunset"
    entity_id: str | None = None
    offset: timedelta = timedelta(0)

    def as_dict(self) -> dict[str, Any]:
        """Serialize for the frontend."""
        data: dict[str, Any] = {"kind": self.kind}
        if self.at is not None:
            data["at"] = self.at.strftime("%H:%M")
        if self.event:
            data["event"] = self.event
        if self.entity_id:
            data["entity_id"] = self.entity_id
        if self.offset:
            data["offset_min"] = offset_minutes(self.offset)
        return data


@dataclass(frozen=True)
class Pattern:
    """A time_pattern trigger, already defaulted like HA does it."""

    hours: Any
    minutes: Any
    seconds: Any

    def as_dict(self) -> dict[str, Any]:
        """Serialize for the frontend."""
        return {
            "hours": self.hours,
            "minutes": self.minutes,
            "seconds": self.seconds,
        }


@dataclass
class TimeRule:
    """Something that fires at a predictable time."""

    type: str  # "time" | "sun" | "entity" | "pattern" | "block"
    start: TimePoint | None = None
    end: TimePoint | None = None
    pattern: Pattern | None = None
    weekdays: frozenset[int] = ALL_DAYS
    trigger_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """Serialize for the frontend."""
        data: dict[str, Any] = {"type": self.type, "days": sorted(self.weekdays)}
        if self.start:
            data["start"] = self.start.as_dict()
        if self.end:
            data["end"] = self.end.as_dict()
        if self.pattern:
            data["pattern"] = self.pattern.as_dict()
        return data


@dataclass
class TimeWindow:
    """A time condition window (after/before), may wrap midnight."""

    after: time | None
    before: time | None


@dataclass
class ParsedAutomation:
    """Everything the timeline needs to know about one automation."""

    rules: list[TimeRule] = field(default_factory=list)
    event_triggers: list[dict[str, Any]] = field(default_factory=list)
    conditions: list[dict[str, Any]] = field(default_factory=list)
    actions: list[dict[str, Any]] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    # Service domain and the areas, devices, floors or labels it is called on.
    refs: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    weekdays: frozenset[int] = ALL_DAYS
    windows: list[TimeWindow] = field(default_factory=list)
    conditional: bool = False

    @property
    def is_timed(self) -> bool:
        """True if at least one trigger can be placed on the timeline."""
        return bool(self.rules)


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------


def normalize(raw: dict[str, Any]) -> dict[str, list[Any]]:
    """Return triggers, conditions and actions as lists, whatever the syntax."""
    return {
        "triggers": _flatten_triggers(_first(raw, "triggers", "trigger")),
        "conditions": as_list(_first(raw, "conditions", "condition")),
        "actions": as_list(_first(raw, "actions", "action")),
    }


def _flatten_triggers(value: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for item in as_list(value):
        if isinstance(item, list):
            result.extend(_flatten_triggers(item))
        elif isinstance(item, dict):
            if "triggers" in item and not trigger_platform(item):
                result.extend(_flatten_triggers(item["triggers"]))
            else:
                result.append(item)
    return result


def trigger_platform(trigger: dict[str, Any]) -> str | None:
    """Return the trigger type ('time', 'sun', 'state', ...)."""
    value = trigger.get("trigger", trigger.get("platform"))
    return value if isinstance(value, str) else None


# ---------------------------------------------------------------------------
# Triggers
# ---------------------------------------------------------------------------


def _pattern_value(value: Any) -> Any:
    if value is None or value == "*":
        return "*"
    if isinstance(value, str) and value.startswith("/"):
        return value if value[1:].isdigit() and int(value[1:]) > 0 else None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_time_trigger(trigger: dict[str, Any]) -> list[TimeRule] | None:
    days = ALL_DAYS
    if "weekday" in trigger:
        parsed = parse_weekdays(trigger["weekday"])
        if parsed is None:
            return None
        days = parsed
    rules: list[TimeRule] = []
    for at in as_list(trigger.get("at")):
        if isinstance(at, dict):
            entity_id = at.get("entity_id")
            offset = parse_offset(at.get("offset"))
            if not is_entity_id(entity_id) or offset is None:
                return None
            point = TimePoint("entity", entity_id=entity_id, offset=offset)
            rules.append(TimeRule("entity", start=point, weekdays=days))
        elif is_entity_id(at):
            point = TimePoint("entity", entity_id=at)
            rules.append(TimeRule("entity", start=point, weekdays=days))
        elif (parsed_time := parse_time(at)) is not None:
            rules.append(
                TimeRule("time", start=TimePoint("fixed", at=parsed_time), weekdays=days)
            )
        else:
            return None
    return rules or None


def _parse_sun_trigger(kind: str, options: dict[str, Any]) -> list[TimeRule] | None:
    """``sun.sunset`` and its like, which Home Assistant's editor makes since 2026."""
    offset = parse_offset(options.get("offset"))
    if offset is None:
        return None
    if options.get("offset_type") == "before":  # until 2026.10: a direction beside the offset
        offset = -offset
    kind = kind.removeprefix("solar_")
    if kind in ("dawn", "dusk"):
        twilight = options.get("type", "civil")
        events = [kind if twilight == "civil" else f"{kind}_{twilight}"]
    elif "_hour_" in kind:
        period = options.get("period", "any")
        events = [f"{kind}_{part}" for part in ("morning", "evening") if period in ("any", part)]
    else:
        events = [kind]
    if not events or any(event not in SUN_EVENTS for event in events):
        return None  # e.g. the sun reaching a certain height
    return [TimeRule("sun", start=TimePoint("sun", event=e, offset=offset)) for e in events]


def _parse_trigger(trigger: dict[str, Any]) -> list[TimeRule] | None:
    """Return time rules for a trigger, or None if it is event driven."""
    platform = trigger_platform(trigger)
    if platform == "time":
        return _parse_time_trigger(trigger)
    if platform is not None and platform.startswith("sun."):
        return _parse_sun_trigger(platform.removeprefix("sun."), _settings(trigger))
    if platform == "sun":
        trigger = _settings(trigger)
        event = trigger.get("event")
        offset = parse_offset(trigger.get("offset"))
        if event not in ("sunrise", "sunset") or offset is None:
            return None
        point = TimePoint("sun", event=event, offset=offset)
        return [TimeRule("sun", start=point)]
    if platform == "time_pattern":
        hours = trigger.get("hours")
        minutes = trigger.get("minutes")
        seconds = trigger.get("seconds")
        # Same defaulting as homeassistant/components/homeassistant/triggers/time_pattern.py
        if minutes is None and hours is not None:
            minutes = 0
        if seconds is None and minutes is not None:
            seconds = 0
        pattern = Pattern(
            _pattern_value(hours), _pattern_value(minutes), _pattern_value(seconds)
        )
        if None in (pattern.hours, pattern.minutes, pattern.seconds):
            return None
        return [TimeRule("pattern", pattern=pattern)]
    return None


def describe_event_trigger(trigger: dict[str, Any]) -> dict[str, Any]:
    """Short structured description of a non-time trigger."""
    platform = trigger_platform(trigger) or "unknown"
    data: dict[str, Any] = {"type": platform}
    trigger = _settings(trigger)
    entity_ids = _entity_ids(trigger.get("entity_id"))
    if entity_ids:
        data["entity_ids"] = entity_ids[:5]
    if refs := _refs(trigger):
        data["refs"] = refs
    for key in ("to", "from", "above", "below", "event", "event_type", "zone", "topic"):
        value = trigger.get(key)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            data[key] = value
    return data


# ---------------------------------------------------------------------------
# Conditions
# ---------------------------------------------------------------------------


def _full_condition(condition: Any) -> Any:
    """``{"or": [...]}`` is short for ``{"condition": "or", "conditions": [...]}``."""
    if isinstance(condition, dict) and "condition" not in condition:
        for kind in ("and", "or", "not"):
            if kind in condition:
                return {**condition, "condition": kind, "conditions": condition[kind]}
    return condition


def describe_condition(condition: Any) -> dict[str, Any]:
    """Short structured description of a condition for the detail view."""
    if isinstance(condition, str):
        return {"type": "template"}
    condition = _full_condition(condition)
    if not isinstance(condition, dict):
        return {"type": "unknown"}
    kind = condition.get("condition", "unknown")
    data: dict[str, Any] = {"type": kind if isinstance(kind, str) else "unknown"}
    condition = _settings(condition)
    entity_ids = _entity_ids(condition.get("entity_id"))
    if entity_ids:
        data["entity_ids"] = entity_ids[:5]
    if refs := _refs(condition):
        data["refs"] = refs
    for key in ("state", "above", "below", "zone", "after", "before", "after_offset", "before_offset"):
        value = condition.get(key)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            data[key] = value
        elif isinstance(value, list) and key == "state":
            data[key] = ", ".join(str(v) for v in value[:5])
    if kind == "time" and "weekday" in condition:
        days = parse_weekdays(condition["weekday"])
        if days is not None:
            data["weekdays"] = sorted(days)
    return data


def _apply_conditions(parsed: ParsedAutomation, conditions: list[Any]) -> None:
    for condition in map(_full_condition, conditions):
        if not _enabled(condition):
            continue
        if isinstance(condition, dict) and condition.get("condition") == "and":
            _apply_conditions(parsed, as_list(condition.get("conditions")))
            continue
        if isinstance(condition, dict) and condition.get("condition") == "time":
            simple = set(condition) <= {"condition", "weekday", "after", "before", "alias"}
            days = (
                parse_weekdays(condition["weekday"]) if "weekday" in condition else ALL_DAYS
            )
            after = parse_time(condition.get("after")) if "after" in condition else None
            before = parse_time(condition.get("before")) if "before" in condition else None
            resolvable = (
                days is not None
                and ("after" not in condition or after is not None)
                and ("before" not in condition or before is not None)
            )
            if simple and resolvable:
                parsed.weekdays = parsed.weekdays & days
                if after or before:
                    # Several time conditions must all pass, so every window is kept.
                    parsed.windows.append(TimeWindow(after, before))
                    # Weekdays are already shown with the trigger, so only the window is listed.
                    window_only = {k: v for k, v in condition.items() if k != "weekday"}
                    parsed.conditions.append(describe_condition(window_only))
                continue
        parsed.conditional = True
        parsed.conditions.append(describe_condition(condition))


def _is_condition_step(step: dict[str, Any]) -> bool:
    return "condition" in step and "action" not in step and "service" not in step


def _branch_trigger_ids(conditions: list[Any]) -> set[str] | None:
    ids = {
        str(value)
        for condition in conditions
        if isinstance(condition, dict) and condition.get("condition") == "trigger"
        for value in as_list(condition.get("id"))
    }
    return ids or None


def _branch_weekdays(conditions: list[Any]) -> tuple[frozenset[int], bool]:
    """Weekdays a choose branch allows, and whether that is all it checks."""
    days = ALL_DAYS
    only_weekdays = True
    for condition in conditions:
        if isinstance(condition, dict) and condition.get("condition") == "trigger":
            continue
        if (
            isinstance(condition, dict)
            and condition.get("condition") == "time"
            and set(condition) <= {"condition", "weekday", "alias"}
            and (parsed := parse_weekdays(condition.get("weekday"))) is not None
        ):
            days = days & parsed
            continue
        if _enabled(condition):
            only_weekdays = False
    return days, only_weekdays


def _apply_action_conditions(parsed: ParsedAutomation, actions: list[Any]) -> None:
    """Conditions inside the actions also decide whether anything happens.

    The common pattern of a `choose` with `condition: trigger` per branch is
    mapped onto the rules of that trigger (weekdays). Anything else that can stop
    the actions marks the automation as conditional, so the timeline never claims
    certainty it doesn't have.
    """
    branch_days: dict[str, frozenset[int]] = {}
    other = False
    for step in actions:
        if not isinstance(step, dict) or not _enabled(step):
            continue
        if _is_condition_step(step) or "if" in step:
            other = True
            continue
        for option in as_list(step.get("choose")):
            if not isinstance(option, dict):
                continue
            conditions = as_list(option.get("conditions", option.get("condition")))
            ids = _branch_trigger_ids(conditions)
            days, only_weekdays = _branch_weekdays(conditions)
            if ids is None:
                other = True
                continue
            for trigger_id in ids:
                branch_days[trigger_id] = branch_days.get(trigger_id, frozenset()) | days
            if not only_weekdays:
                other = True
    for rule in parsed.rules:
        if rule.trigger_id is not None and rule.trigger_id in branch_days:
            rule.weekdays = rule.weekdays & branch_days[rule.trigger_id]
    if other:
        parsed.conditional = True
        parsed.conditions.append({"type": "in_actions"})


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------


# A device action names what it does in its own words; the rest match the services.
_DEVICE_ACTIONS = {
    "cover.open": "cover.open_cover",
    "cover.close": "cover.close_cover",
    "cover.stop": "cover.stop_cover",
    "cover.set_position": "cover.set_cover_position",
}


def _service_call(action: dict[str, Any]) -> dict[str, Any] | None:
    """A step as ``{action, entity_ids, refs}`` if it calls a service, else None."""
    service = action.get("action", action.get("service"))
    if is_entity_id(service):  # "light.turn_on" has the same form as an entity id
        target = action.get("target") if isinstance(action.get("target"), dict) else {}
        data = action.get("data") if isinstance(action.get("data"), dict) else {}
        ids = [
            *_entity_ids(target.get("entity_id")),
            *_entity_ids(action.get("entity_id")),
            *_entity_ids(data.get("entity_id")),
        ]
        call = {"action": service, "entity_ids": list(dict.fromkeys(ids))}
        refs = _refs(target) or _refs(data)
    elif is_entity_id(action.get("scene")):
        return {"action": "scene.turn_on", "entity_ids": [action["scene"]]}
    elif "condition" not in action and all(
        isinstance(action.get(key), str) for key in ("device_id", "domain", "type")
    ):
        # "Device" actions, which the editor offered first for years.
        name = f"{action['domain']}.{action['type']}"
        entity_id = action.get("entity_id")
        call = {
            "action": _DEVICE_ACTIONS.get(name, name),
            "entity_ids": _entity_ids(entity_id),
        }
        if isinstance(entity_id, str) and _REGISTRY_ID_RE.match(entity_id):
            refs = {"registry_id": [entity_id]}
        else:
            refs = {} if call["entity_ids"] else _refs(action)
    else:
        return None
    if refs:
        call["refs"] = refs
    return call


def iter_calls(actions: list[Any], depth: int = 0) -> Iterator[dict[str, Any]]:
    """Every service call in the actions, also inside choose, if, parallel and repeat."""
    if depth > _MAX_DEPTH:
        return
    for action in actions:
        if not isinstance(action, dict) or not _enabled(action):
            continue
        if (call := _service_call(action)) is not None:
            yield call
            continue
        for option in as_list(action.get("choose")):
            if isinstance(option, dict):
                yield from iter_calls(as_list(option.get("sequence")), depth + 1)
        for key in ("default", "then", "else", "sequence", "parallel"):
            if key in action:
                yield from iter_calls(as_list(action[key]), depth + 1)
        if isinstance(action.get("repeat"), dict):
            yield from iter_calls(as_list(action["repeat"].get("sequence")), depth + 1)


def controlled_entities(actions: list[Any]) -> list[str]:
    """Every entity the actions call a service on (up to a limit), in order."""
    found = dict.fromkeys(e for call in iter_calls(actions) for e in call["entity_ids"])
    return list(found)[:_MAX_ENTITIES]


def controlled_refs(actions: list[Any]) -> list[tuple[str, dict[str, Any]]]:
    """The areas, devices, floors and labels the actions call a service on."""
    calls = (call for call in iter_calls(actions) if "refs" in call)
    return [(c["action"].split(".", 1)[0], c["refs"]) for c in islice(calls, _MAX_ENTITIES)]


def summarize_actions(actions: list[Any]) -> list[dict[str, Any]]:
    """Return up to a handful of service calls with their target entities."""
    return [
        {**call, "entity_ids": call["entity_ids"][:5]}
        for call in islice(iter_calls(actions), _MAX_ACTIONS)
    ]


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def parse_automation(raw: dict[str, Any] | None) -> ParsedAutomation:
    """Parse one automation's raw config."""
    parsed = ParsedAutomation()
    if not isinstance(raw, dict):
        return parsed
    norm = normalize(raw)
    for trigger in norm["triggers"]:
        if not _enabled(trigger):
            continue
        rules = _parse_trigger(trigger)
        if rules:
            trigger_id = trigger.get("id")
            for rule in rules:
                rule.trigger_id = str(trigger_id) if trigger_id is not None else None
            parsed.rules.extend(rules)
        else:
            parsed.event_triggers.append(describe_event_trigger(trigger))
    _apply_conditions(parsed, norm["conditions"])
    for rule in parsed.rules:
        rule.weekdays = rule.weekdays & parsed.weekdays
    _apply_action_conditions(parsed, norm["actions"])
    parsed.actions = summarize_actions(norm["actions"])
    parsed.entities = controlled_entities(norm["actions"])
    parsed.refs = controlled_refs(norm["actions"])
    return parsed
