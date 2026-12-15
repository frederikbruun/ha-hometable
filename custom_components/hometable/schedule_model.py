"""The Homey-style schedule model and its mapping to a Home Assistant automation.

A schedule created in the Hometable editor is stored as a normal automation
with a fixed shape, so it keeps working without this integration and can be
inspected in Home Assistant's own editor. ``to_automation`` builds that shape
and ``from_automation`` reads it back. If someone has edited the automation so
that it no longer matches the shape, ``from_automation`` returns None and the
panel sends the user to Home Assistant's editor instead of overwriting it.
"""

from __future__ import annotations

import math
import re
import secrets
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import voluptuous as vol

from .const import (
    MANAGED_DESCRIPTION,
    MANAGED_ID_PREFIX,
    MAX_STEPS,
    TRIGGER_ID_END,
    TRIGGER_ID_START,
    TRIGGER_ID_STEP,
    WEEKDAYS,
)
from .parser import TimePoint, TimeRule, as_list, parse_offset, parse_time

# \Z rather than $ so a trailing newline does not pass.
ID_RE = re.compile(rf"^{MANAGED_ID_PREFIX}[0-9a-f]{{8,32}}\Z")
HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d\Z")
ENTITY_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+\Z")

# Which actions each domain supports, per phase.
DOMAIN_ACTIONS: dict[str, set[str]] = {
    "light": {"on", "off", "none"},
    "switch": {"on", "off", "none"},
    "fan": {"on", "off", "none"},
    "input_boolean": {"on", "off", "none"},
    "media_player": {"on", "off", "none"},
    "cover": {"open", "close", "position", "none"},
    "climate": {"temperature", "off", "none"},
    "scene": {"activate", "none"},
    "script": {"activate", "none"},
}
SUPPORTED_DOMAINS = tuple(DOMAIN_ACTIONS)

# Sun events used to decide whether a schedule runs past midnight when no real
# sun times are available.
FALLBACK_SUN_MINUTES = {"sunrise": 6 * 60, "sunset": 18 * 60}

# Keys Hometable writes. Anything else means the automation was edited by hand.
_MANAGED_KEYS = {
    "id", "alias", "description", "mode",
    "triggers", "trigger", "conditions", "condition", "actions", "action",
}

MinuteResolver = Callable[[dict[str, Any]], int]


def _entity_id(value: Any) -> str:
    if not isinstance(value, str) or not ENTITY_RE.match(value):
        raise vol.Invalid("invalid entity id")
    if value.split(".", 1)[0] not in SUPPORTED_DOMAINS:
        raise vol.Invalid(f"unsupported entity type: {value.split('.', 1)[0]}")
    return value


def _rgb(value: Any) -> list[int]:
    if (
        not isinstance(value, (list, tuple))
        or len(value) != 3
        or not all(isinstance(v, int) and not isinstance(v, bool) for v in value)
        or not all(0 <= v <= 255 for v in value)
    ):
        raise vol.Invalid("rgb must be three numbers 0-255")
    return list(value)


def _by_type(schemas: dict[str, vol.Schema]) -> Callable[[Any], dict[str, Any]]:
    """Pick the schema from the "type" key, so errors point at the right fields."""

    def validate(value: Any) -> dict[str, Any]:
        if not isinstance(value, dict) or value.get("type") not in schemas:
            raise vol.Invalid(f"type must be one of: {', '.join(sorted(schemas))}")
        return schemas[value["type"]](value)

    return validate


POINT_SCHEMA = _by_type({
    "time": vol.Schema({vol.Required("type"): "time", vol.Required("time"): vol.Match(HHMM_RE)}),
    "sun": vol.Schema(
        {
            vol.Required("type"): "sun",
            vol.Required("event"): vol.In(["sunrise", "sunset"]),
            vol.Optional("offset", default=0): vol.All(
                vol.Coerce(int), vol.Range(min=-720, max=720)
            ),
        }
    ),
})

def _finite(value: Any) -> float:
    """A real number: NaN and infinity would end up in automations.yaml."""
    number = float(value)
    if not math.isfinite(number):
        raise vol.Invalid("must be a finite number")
    return number


_SIMPLE_ACTION = {
    kind: vol.Schema({vol.Required("type"): kind})
    for kind in ("off", "open", "close", "activate", "none")
}
ACTION_SCHEMA = _by_type({
    "on": vol.Schema(
        {
            vol.Required("type"): "on",
            vol.Optional("brightness"): vol.All(vol.Coerce(int), vol.Range(min=1, max=100)),
            vol.Optional("rgb"): _rgb,
        }
    ),
    **_SIMPLE_ACTION,
    "position": vol.Schema(
        {
            vol.Required("type"): "position",
            vol.Required("position"): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
        }
    ),
    "temperature": vol.Schema(
        {
            vol.Required("type"): "temperature",
            # Wide enough for both °C and °F; the thermostat enforces its own limits.
            vol.Required("temperature"): vol.All(_finite, vol.Range(min=4, max=95)),
        }
    ),
})

_NUMERIC_CONDITION = {
    kind: vol.Schema(
        {
            vol.Required("type"): kind,
            vol.Required("entity_id"): vol.Match(ENTITY_RE),
            vol.Required("value"): vol.All(
                _finite, vol.Range(min=-1_000_000, max=1_000_000)
            ),
        }
    )
    for kind in ("below", "above")
}
CONDITION_SCHEMA = _by_type({
    "someone_home": vol.Schema({vol.Required("type"): "someone_home"}),
    "nobody_home": vol.Schema({vol.Required("type"): "nobody_home"}),
    "state": vol.Schema(
        {
            vol.Required("type"): "state",
            vol.Required("entity_id"): vol.Match(ENTITY_RE),
            vol.Required("state"): vol.All(str, vol.Length(min=1, max=100)),
        }
    ),
    **_NUMERIC_CONDITION,
})

STEP_SCHEMA = vol.Schema(
    {
        vol.Required("at"): POINT_SCHEMA,
        # What each device does at this step; devices left out do nothing.
        vol.Optional("actions", default=dict): vol.All(
            {vol.Match(ENTITY_RE): ACTION_SCHEMA}, vol.Length(max=30)
        ),
    }
)

TARGET_SCHEMA = vol.Schema(
    {
        vol.Required("entity_id"): _entity_id,
        vol.Required("start"): ACTION_SCHEMA,
        vol.Optional("end", default=lambda: {"type": "none"}): ACTION_SCHEMA,
    }
)


def _unique_days(value: list[str]) -> list[str]:
    if len(set(value)) != len(value):
        raise vol.Invalid("duplicate weekday")
    return sorted(value, key=WEEKDAYS.index)


def _unique_targets(value: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ids = [target["entity_id"] for target in value]
    if len(set(ids)) != len(ids):
        raise vol.Invalid("each device can only be added once")
    return value


def _check_target_actions(model: dict[str, Any]) -> dict[str, Any]:
    for target in model["targets"]:
        domain = target["entity_id"].split(".", 1)[0]
        allowed = DOMAIN_ACTIONS[domain]
        for phase in ("start", "end"):
            action_type = target[phase]["type"]
            if action_type not in allowed:
                raise vol.Invalid(
                    f"{target['entity_id']}: '{action_type}' is not possible for {domain}"
                )
            if action_type == "on" and domain != "light" and len(target[phase]) > 1:
                raise vol.Invalid(f"{target['entity_id']}: brightness/color only for lights")
        if model["end"] is None and target["end"]["type"] != "none":
            raise vol.Invalid("end actions need an end time")
    if all(t["start"]["type"] == "none" for t in model["targets"]):
        raise vol.Invalid("at least one device must do something at the start")
    if model["end"] is not None and model["end"] == model["start"]:
        raise vol.Invalid("start and end are the same time")
    if model["end"] is None or not model["conditions"]:
        model["end_conditions"] = False
    return model


MODEL_SCHEMA = vol.All(
    vol.Schema(
        {
            vol.Optional("id"): vol.Match(ID_RE),
            vol.Required("name"): vol.All(str, vol.Strip, vol.Length(min=1, max=100)),
            vol.Required("days"): vol.All(
                [vol.In(WEEKDAYS)], vol.Length(min=1, max=7), _unique_days
            ),
            vol.Required("start"): POINT_SCHEMA,
            vol.Optional("end", default=None): vol.Any(None, POINT_SCHEMA),
            vol.Optional("conditions", default=list): vol.All(
                [CONDITION_SCHEMA], vol.Length(max=10)
            ),
            # False: the conditions only gate the start, and the default state is
            # always restored. True: the end is skipped too when they are not met.
            vol.Optional("end_conditions", default=False): bool,
            vol.Required("targets"): vol.All(
                [TARGET_SCHEMA], vol.Length(min=1, max=30), _unique_targets
            ),
            vol.Optional("steps", default=list): vol.All([STEP_SCHEMA], vol.Length(max=MAX_STEPS)),
        }
    ),
    _check_target_actions,
    lambda model: _check_steps(model),
)


def _check_action(entity_id: str, action: dict[str, Any]) -> None:
    domain = entity_id.split(".", 1)[0]
    if action["type"] not in DOMAIN_ACTIONS[domain]:
        raise vol.Invalid(f"{entity_id}: '{action['type']}' is not possible for {domain}")
    if action["type"] == "on" and domain != "light" and len(action) > 1:
        raise vol.Invalid(f"{entity_id}: brightness/color only for lights")


def _check_steps(model: dict[str, Any]) -> dict[str, Any]:
    """Steps need an end, only use the schedule's devices, and do something."""
    if not model["steps"]:
        return model
    if model["end"] is None:
        raise vol.Invalid("steps need an end time")
    order = [t["entity_id"] for t in model["targets"]]
    points = [model["start"], model["end"]]
    for step in model["steps"]:
        for entity_id, action in step["actions"].items():
            if entity_id not in order:
                raise vol.Invalid(f"{entity_id}: add the device to the schedule first")
            _check_action(entity_id, action)
        # Doing nothing is the same as leaving the device out; keep the model order.
        step["actions"] = {
            e: step["actions"][e] for e in order if e in step["actions"] and step["actions"][e]["type"] != "none"
        }
        if not step["actions"]:
            raise vol.Invalid("each step must change at least one device")
        if step["at"] in points:
            raise vol.Invalid("two events are at the same time")
        points.append(step["at"])
    # With sun times the order depends on the place and the season, so that is
    # checked with the real sun times over the year when saving.
    if all(p["type"] == "time" for p in points) and not steps_in_order(model):
        raise vol.Invalid("steps must come between the start and the end, in order")
    return model


def validate_model(model: Any) -> dict[str, Any]:
    """Validate and normalize an editor model. Raises vol.Invalid."""
    return MODEL_SCHEMA(model)


def new_id() -> str:
    """Return a fresh automation id for a Hometable schedule."""
    return f"{MANAGED_ID_PREFIX}{secrets.token_hex(6)}"


def is_managed_id(automation_id: Any) -> bool:
    """True if the id looks like one Hometable created."""
    return isinstance(automation_id, str) and bool(ID_RE.match(automation_id))


# ---------------------------------------------------------------------------
# Model -> automation
# ---------------------------------------------------------------------------


def _offset_str(minutes: int) -> str:
    sign = "-" if minutes < 0 else ""
    minutes = abs(minutes)
    return f"{sign}{minutes // 60:02d}:{minutes % 60:02d}:00"


def _point_trigger(point: dict[str, Any], trigger_id: str) -> dict[str, Any]:
    if point["type"] == "time":
        return {"trigger": "time", "at": f"{point['time']}:00", "id": trigger_id}
    trigger: dict[str, Any] = {"trigger": "sun", "event": point["event"]}
    if point.get("offset"):
        trigger["offset"] = _offset_str(point["offset"])
    trigger["id"] = trigger_id
    return trigger


def _service_call(entity_id: str, action: dict[str, Any]) -> dict[str, Any] | None:
    domain = entity_id.split(".", 1)[0]
    kind = action["type"]
    data: dict[str, Any] = {}
    if kind == "none":
        return None
    if kind == "on":
        service = f"{domain}.turn_on"
        if "brightness" in action:
            data["brightness_pct"] = action["brightness"]
        if "rgb" in action:
            data["rgb_color"] = list(action["rgb"])
    elif kind == "off":
        service = f"{domain}.turn_off"
    elif kind == "open":
        service = "cover.open_cover"
    elif kind == "close":
        service = "cover.close_cover"
    elif kind == "position":
        service = "cover.set_cover_position"
        data["position"] = action["position"]
    elif kind == "temperature":
        service = "climate.set_temperature"
        data["temperature"] = action["temperature"]
    elif kind == "activate":
        service = f"{domain}.turn_on"
    else:  # pragma: no cover - guarded by the schema
        return None
    call: dict[str, Any] = {"action": service, "target": {"entity_id": entity_id}}
    if data:
        call["data"] = data
    return call


def end_service_calls(
    model: dict[str, Any], entity_ids: set[str] | None = None
) -> list[dict[str, Any]]:
    """The validated service calls of a schedule's end (default state)."""
    calls = []
    for target in model["targets"]:
        if entity_ids is not None and target["entity_id"] not in entity_ids:
            continue
        call = _service_call(target["entity_id"], target["end"])
        if call is not None:
            calls.append(call)
    return calls


def condition_config(condition: dict[str, Any]) -> dict[str, Any]:
    kind = condition["type"]
    if kind == "someone_home":
        return {"condition": "numeric_state", "entity_id": "zone.home", "above": 0}
    if kind == "nobody_home":
        return {"condition": "numeric_state", "entity_id": "zone.home", "below": 1}
    if kind == "state":
        return {
            "condition": "state",
            "entity_id": condition["entity_id"],
            "state": condition["state"],
        }
    return {
        "condition": "numeric_state",
        "entity_id": condition["entity_id"],
        kind: condition["value"],
    }


def _weekday_condition(days: list[str]) -> list[dict[str, Any]]:
    if len(days) == 7:
        return []
    return [{"condition": "time", "weekday": list(days)}]


def shift_days(days: list[str]) -> list[str]:
    """Each weekday moved one day forward (for the end of overnight schedules)."""
    shifted = {WEEKDAYS[(WEEKDAYS.index(day) + 1) % 7] for day in days}
    return sorted(shifted, key=WEEKDAYS.index)


def point_minutes(point: dict[str, Any], sun_minutes: MinuteResolver | None = None) -> int:
    """Approximate minute of day for a point, used to detect overnight schedules."""
    if point["type"] == "time":
        hour, minute = point["time"].split(":")
        return int(hour) * 60 + int(minute)
    base = (
        sun_minutes(point)
        if sun_minutes is not None
        else FALLBACK_SUN_MINUTES[point["event"]]
    )
    return base + int(point.get("offset", 0))


def is_overnight(model: dict[str, Any], sun_minutes: MinuteResolver | None = None) -> bool:
    """True if the end comes at or before the start, so it ends the next day."""
    if model["end"] is None:
        return False
    return point_minutes(model["end"], sun_minutes) <= point_minutes(
        model["start"], sun_minutes
    )


def _after_start(model: dict[str, Any], point: dict[str, Any], sun_minutes: MinuteResolver | None) -> int:
    """Minutes from the start to a point, going forward around midnight."""
    return (point_minutes(point, sun_minutes) - point_minutes(model["start"], sun_minutes)) % (24 * 60)


def steps_in_order(model: dict[str, Any], sun_minutes: MinuteResolver | None = None) -> bool:
    """True if start, the steps and the end follow each other within one cycle."""
    if not model.get("steps"):
        return True
    offsets = [_after_start(model, step["at"], sun_minutes) for step in model["steps"]]
    end = _after_start(model, model["end"], sun_minutes) or 24 * 60
    return all(a < b for a, b in zip([0, *offsets], [*offsets, end], strict=True))


def step_shifts(model: dict[str, Any], sun_minutes: MinuteResolver | None = None) -> list[bool]:
    """For each step, whether it falls on the day after the start (past midnight)."""
    start = point_minutes(model["start"], sun_minutes)
    return [point_minutes(step["at"], sun_minutes) < start for step in model.get("steps", [])]


def step_shifts_over_year(
    model: dict[str, Any], resolvers: list[MinuteResolver]
) -> list[bool] | None:
    """Step day shifts that hold all year, None if one changes with the season."""
    answers = {tuple(step_shifts(model, resolver)) for resolver in resolvers}
    return list(answers.pop()) if len(answers) == 1 else None


def overnight_over_year(
    model: dict[str, Any], resolvers: list[MinuteResolver]
) -> bool | None:
    """Overnight decision for sun times across the year, None if it changes.

    The end of an overnight schedule is tied to the next weekday, so a schedule
    that is overnight in June but not in December cannot be expressed. Each
    resolver gives sun minutes for one sample date.
    """
    answers = {is_overnight(model, resolver) for resolver in resolvers}
    return answers.pop() if len(answers) == 1 else None


def points_stay_within_day(
    model: dict[str, Any], resolvers: list[MinuteResolver]
) -> bool:
    """False if a sun time plus its offset leaves 00:00-24:00 on any sampled day.

    Home Assistant checks the weekday when the trigger fires, so a start at
    "sunset + 3 h" that lands after midnight would be checked against the next
    day and silently skipped.
    """
    for point in (model["start"], model["end"], *(step["at"] for step in model.get("steps", []))):
        if point is None or point["type"] != "sun":
            continue
        for resolver in resolvers:
            if not 0 <= point_minutes(point, resolver) < 24 * 60:
                return False
    return True


def to_automation(
    model: dict[str, Any],
    automation_id: str,
    *,
    overnight: bool | None = None,
    shifts: list[bool] | None = None,
    sun_minutes: MinuteResolver | None = None,
) -> dict[str, Any]:
    """Build the automation config for a validated model."""
    if overnight is None:
        overnight = is_overnight(model, sun_minutes)
    steps = model.get("steps") or []
    if shifts is None:
        shifts = step_shifts(model, sun_minutes)
    triggers = [_point_trigger(model["start"], TRIGGER_ID_START)]
    start_sequence = [
        call
        for target in model["targets"]
        if (call := _service_call(target["entity_id"], target["start"])) is not None
    ]
    options: list[dict[str, Any]] = [
        {
            "conditions": [
                {"condition": "trigger", "id": TRIGGER_ID_START},
                *_weekday_condition(model["days"]),
                *(condition_config(c) for c in model["conditions"]),
            ],
            "sequence": start_sequence,
        }
    ]
    for number, (step, shifted) in enumerate(zip(steps, shifts, strict=True), start=1):
        trigger_id = TRIGGER_ID_STEP.format(number)
        triggers.append(_point_trigger(step["at"], trigger_id))
        options.append(
            {
                "conditions": [
                    {"condition": "trigger", "id": trigger_id},
                    *_weekday_condition(shift_days(model["days"]) if shifted else list(model["days"])),
                    # A step belongs to the running schedule, so it has the start's conditions.
                    *(condition_config(c) for c in model["conditions"]),
                ],
                "sequence": [
                    call
                    for entity_id, action in step["actions"].items()
                    if (call := _service_call(entity_id, action)) is not None
                ],
            }
        )
    if model["end"] is not None:
        triggers.append(_point_trigger(model["end"], TRIGGER_ID_END))
        end_days = shift_days(model["days"]) if overnight else list(model["days"])
        options.append(
            {
                "conditions": [
                    {"condition": "trigger", "id": TRIGGER_ID_END},
                    *_weekday_condition(end_days),
                    *(
                        condition_config(c)
                        for c in (model["conditions"] if model["end_conditions"] else [])
                    ),
                ],
                "sequence": [
                    call
                    for target in model["targets"]
                    if (call := _service_call(target["entity_id"], target["end"]))
                    is not None
                ],
            }
        )
    return {
        "id": automation_id,
        "alias": model["name"],
        "description": MANAGED_DESCRIPTION,
        "mode": "restart",
        "triggers": triggers,
        "conditions": [],
        "actions": [{"choose": options}],
    }


# ---------------------------------------------------------------------------
# Automation -> model
# ---------------------------------------------------------------------------


def merge_orders(first: list[str], second: list[str]) -> list[str]:
    """One order that keeps the relative order of both lists.

    The start and end sequences are each the targets in model order, minus the
    ones that do nothing in that phase, so both are subsequences of the order
    the user chose. Merging them recovers an order that rebuilds both exactly.
    """
    result: list[str] = []
    i = j = 0
    while i < len(first) or j < len(second):
        if i < len(first) and first[i] in result:
            i += 1
        elif j < len(second) and second[j] in result:
            j += 1
        elif i < len(first) and (j >= len(second) or first[i] not in second[j:]):
            result.append(first[i])
            i += 1
        elif j < len(second) and (i >= len(first) or second[j] not in first[i:]):
            result.append(second[j])
            j += 1
        else:
            # Both heads are still ahead in the other list. For orders that came
            # from one list they are the same entity; otherwise the strict
            # comparison afterwards rejects the automation.
            result.append(first[i])
            i += 1
    return result


class _NotManaged(Exception):
    """The automation does not have the Hometable shape."""


def _expect(condition: bool) -> None:
    if not condition:
        raise _NotManaged


def _read_point(trigger: dict[str, Any], trigger_id: str) -> dict[str, Any]:
    _expect(trigger.get("id") == trigger_id)
    platform = trigger.get("trigger", trigger.get("platform"))
    if platform == "time":
        at = parse_time(trigger.get("at"))
        _expect(at is not None and at.second == 0)
        return {"type": "time", "time": at.strftime("%H:%M")}
    _expect(platform == "sun" and trigger.get("event") in ("sunrise", "sunset"))
    offset = parse_offset(trigger.get("offset"))
    _expect(offset is not None and offset.total_seconds() % 60 == 0)
    return {"type": "sun", "event": trigger["event"], "offset": int(offset.total_seconds() // 60)}


def _read_action(call: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    service = call.get("action", call.get("service"))
    target = call.get("target") or {}
    _expect(isinstance(service, str) and isinstance(target, dict))
    entity_id = target.get("entity_id")
    _expect(isinstance(entity_id, str))
    data = call.get("data") or {}
    domain, verb = service.split(".", 1)
    _expect(entity_id.split(".", 1)[0] == domain)
    if verb == "turn_on" and domain in ("scene", "script"):
        return entity_id, {"type": "activate"}
    if verb == "turn_on":
        action: dict[str, Any] = {"type": "on"}
        if "brightness_pct" in data:
            action["brightness"] = data["brightness_pct"]
        if "rgb_color" in data:
            action["rgb"] = list(data["rgb_color"])
        return entity_id, action
    if verb == "turn_off":
        return entity_id, {"type": "off"}
    if service == "cover.open_cover":
        return entity_id, {"type": "open"}
    if service == "cover.close_cover":
        return entity_id, {"type": "close"}
    if service == "cover.set_cover_position":
        return entity_id, {"type": "position", "position": data.get("position")}
    if service == "climate.set_temperature":
        return entity_id, {"type": "temperature", "temperature": data.get("temperature")}
    raise _NotManaged


def _read_condition(condition: dict[str, Any]) -> dict[str, Any]:
    kind = condition.get("condition")
    entity_id = condition.get("entity_id")
    if kind == "numeric_state" and entity_id == "zone.home":
        if condition.get("above") == 0 and "below" not in condition:
            return {"type": "someone_home"}
        if condition.get("below") == 1 and "above" not in condition:
            return {"type": "nobody_home"}
    if kind == "state":
        return {"type": "state", "entity_id": entity_id, "state": condition.get("state")}
    if kind == "numeric_state":
        has_below, has_above = "below" in condition, "above" in condition
        _expect(has_below != has_above)
        key = "below" if has_below else "above"
        return {"type": key, "entity_id": entity_id, "value": condition[key]}
    raise _NotManaged


def _split_branch(option: dict[str, Any], trigger_id: str) -> tuple[list[str], list[Any]]:
    conditions = as_list(option.get("conditions"))
    _expect(bool(conditions) and conditions[0] == {"condition": "trigger", "id": trigger_id})
    rest = conditions[1:]
    days = list(WEEKDAYS)
    if rest and isinstance(rest[0], dict) and rest[0].get("condition") == "time":
        _expect(set(rest[0]) == {"condition", "weekday"})
        days = [d for d in as_list(rest[0]["weekday"])]
        rest = rest[1:]
    return days, rest


def from_automation(config: dict[str, Any] | None) -> dict[str, Any] | None:
    """Read a Hometable model back from an automation, or None if not possible."""
    if not isinstance(config, dict) or not is_managed_id(config.get("id")):
        return None
    if not set(config) <= _MANAGED_KEYS:
        return None
    try:
        triggers = as_list(config.get("triggers", config.get("trigger")))
        _expect(1 <= len(triggers) <= 2 + MAX_STEPS)
        start = _read_point(triggers[0], TRIGGER_ID_START)
        has_end = len(triggers) > 1 and isinstance(triggers[-1], dict) and triggers[-1].get("id") == TRIGGER_ID_END
        end = _read_point(triggers[-1], TRIGGER_ID_END) if has_end else None
        step_triggers = triggers[1:-1] if has_end else triggers[1:]
        step_points = [
            _read_point(trigger, TRIGGER_ID_STEP.format(number))
            for number, trigger in enumerate(step_triggers, start=1)
        ]
        _expect(not as_list(config.get("conditions", config.get("condition"))))
        actions = as_list(config.get("actions", config.get("action")))
        _expect(len(actions) == 1 and isinstance(actions[0], dict))
        options = as_list(actions[0].get("choose"))
        _expect(len(options) == len(triggers) and set(actions[0]) == {"choose"})

        days, extra = _split_branch(options[0], TRIGGER_ID_START)
        conditions = [_read_condition(c) for c in extra]
        targets: dict[str, dict[str, Any]] = {}
        orders: list[list[str]] = [[]]
        for call in as_list(options[0].get("sequence")):
            entity_id, action = _read_action(call)
            _expect(entity_id not in targets)
            targets[entity_id] = {"entity_id": entity_id, "start": action, "end": {"type": "none"}}
            orders[0].append(entity_id)

        steps = []
        shifts = []
        for number, (point, option) in enumerate(zip(step_points, options[1:], strict=False), start=1):
            step_days, step_extra = _split_branch(option, TRIGGER_ID_STEP.format(number))
            _expect(step_extra == extra)
            shifted = sorted(step_days, key=WEEKDAYS.index) != sorted(days, key=WEEKDAYS.index)
            _expect(not shifted or set(step_days) == set(shift_days(days)))
            shifts.append(shifted)
            step_actions: dict[str, Any] = {}
            orders.append([])
            for call in as_list(option.get("sequence")):
                entity_id, action = _read_action(call)
                _expect(entity_id not in step_actions)
                step_actions[entity_id] = action
                targets.setdefault(
                    entity_id,
                    {"entity_id": entity_id, "start": {"type": "none"}, "end": {"type": "none"}},
                )
                orders[-1].append(entity_id)
            steps.append({"at": point, "actions": step_actions})

        overnight = False
        end_conditions = False
        if end is not None:
            end_days, end_extra = _split_branch(options[-1], TRIGGER_ID_END)
            # The end either has no extra conditions or exactly the start's.
            end_conditions = bool(end_extra)
            _expect(not end_extra or end_extra == extra)
            if sorted(end_days, key=WEEKDAYS.index) != sorted(days, key=WEEKDAYS.index):
                _expect(set(end_days) == set(shift_days(days)))
                overnight = True
            orders.append([])
            for call in as_list(options[-1].get("sequence")):
                entity_id, action = _read_action(call)
                target = targets.setdefault(
                    entity_id,
                    {"entity_id": entity_id, "start": {"type": "none"}, "end": {"type": "none"}},
                )
                _expect(target["end"] == {"type": "none"})
                target["end"] = action
                orders[-1].append(entity_id)

        order: list[str] = []
        for part in orders:
            order = merge_orders(order, part)
        model = validate_model(
            {
                "id": config["id"],
                "name": config.get("alias") or config["id"],
                "days": days,
                "start": start,
                "end": end,
                "conditions": conditions,
                "end_conditions": end_conditions,
                "targets": [targets[e] for e in order],
                "steps": steps,
            }
        )
        # With fixed times the day shifts follow from the times; a config that
        # shifts differently was edited by hand (saving would undo it).
        # (On every day of the week there are no weekday conditions, so no shift to check.)
        every_day = len(days) == len(WEEKDAYS)
        if end is not None and start["type"] == "time" and end["type"] == "time":
            if every_day:
                overnight = is_overnight(model)
            _expect(overnight == is_overnight(model))
        for index, step in enumerate(model["steps"]):
            if start["type"] == "time" and step["at"]["type"] == "time":
                implied = step_shifts({**model, "steps": [step]})[0]
                if every_day:
                    shifts[index] = implied
                _expect(shifts[index] == implied)
        # Strict check: regenerate and compare so hand edits are never lost.
        rebuilt = to_automation(model, config["id"], overnight=overnight, shifts=shifts)
        for key in ("triggers", "actions", "mode", "description"):
            _expect(_canonical(config.get(key, config.get(key.rstrip("s")))) == _canonical(rebuilt[key]))
    except (_NotManaged, vol.Invalid, KeyError, ValueError, TypeError, AttributeError):
        return None
    model["overnight"] = overnight
    model["step_shifts"] = shifts
    return model


def _canonical(value: Any) -> Any:
    """Normalize old syntax keys so a saved config compares equal to a rebuilt one."""
    if isinstance(value, list):
        return [_canonical(v) for v in value]
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key == "platform":
                key = "trigger"
            elif key == "service":
                key = "action"
            if key == "offset" and (offset := parse_offset(item)) is not None:
                result[key] = int(offset.total_seconds())  # "-00:30:00" == -1800
            elif key == "at" and (at := parse_time(item)) is not None:
                result[key] = at.isoformat()
            else:
                result[key] = _canonical(item)
        return result
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


# ---------------------------------------------------------------------------
# Model -> timeline rule
# ---------------------------------------------------------------------------


def _time_point(point: dict[str, Any]) -> TimePoint:
    if point["type"] == "time":
        at = parse_time(point["time"])
        return TimePoint("fixed", at=at)
    return TimePoint("sun", event=point["event"], offset=timedelta(minutes=point.get("offset", 0)))


def step_rules(model: dict[str, Any]) -> list[TimeRule]:
    """A point rule per step, on the day it actually happens."""
    shifts = model.get("step_shifts") or step_shifts(model)
    rules = []
    for step, shifted in zip(model.get("steps") or [], shifts, strict=False):
        days = shift_days(model["days"]) if shifted else model["days"]
        point = _time_point(step["at"])
        rules.append(
            TimeRule(
                "time" if point.kind == "fixed" else "sun",
                start=point,
                weekdays=frozenset(WEEKDAYS.index(d) for d in days),
            )
        )
    return rules


def model_rule(model: dict[str, Any]) -> TimeRule:
    """The timeline rule for a schedule: a block, or a single event without end."""
    days = frozenset(WEEKDAYS.index(d) for d in model["days"])
    start = _time_point(model["start"])
    if model.get("end") is None:
        return TimeRule("time" if start.kind == "fixed" else "sun", start=start, weekdays=days)
    return TimeRule("block", start=start, end=_time_point(model["end"]), weekdays=days)
