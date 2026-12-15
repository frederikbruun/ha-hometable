"""Websocket commands used by the Hometable panel. All are admin only."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import DOMAIN, MAX_DAYS, MAX_YEARS_AWAY
from .card import OPTION_CARD_DETAILS, build_card, card_details_allowed
from .pause import ALL, MAX_DAYS_AHEAD, MAX_PAUSES, TooManyPauses, day_start
from .scheduler_import import convert, find_schedule
from .overview import (
    AUTOMATION_DOMAIN,
    ENTITY_COMPONENTS,
    build_overview,
    conflicts_for_model,
    fingerprint,
    is_active_now,
    sun_minutes_year,
)
from .schedule_model import (
    end_service_calls,
    from_automation,
    new_id,
    step_shifts_over_year,
    steps_in_order,
    overnight_over_year,
    points_stay_within_day,
    to_automation,
    validate_model,
)


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register the websocket commands."""
    websocket_api.async_register_command(hass, ws_overview)
    websocket_api.async_register_command(hass, ws_build)
    websocket_api.async_register_command(hass, ws_apply_end)
    websocket_api.async_register_command(hass, ws_check)
    websocket_api.async_register_command(hass, ws_conflicts)
    websocket_api.async_register_command(hass, ws_scheduler_convert)
    websocket_api.async_register_command(hass, ws_pause_list)
    websocket_api.async_register_command(hass, ws_pause_set)
    websocket_api.async_register_command(hass, ws_pause_delete)
    websocket_api.async_register_command(hass, ws_pause_release)
    websocket_api.async_register_command(hass, ws_card)
    websocket_api.async_register_command(hass, ws_settings)
    websocket_api.async_register_command(hass, ws_settings_set)


def _near_today(value: Any) -> date:
    """A date within ten years of today, so date arithmetic can't overflow."""
    day = cv.date(value)
    if abs((day - dt_util.now().date()).days) > MAX_YEARS_AWAY * 366:
        raise vol.Invalid("start date is too far from today")
    return day


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hometable/overview",
        vol.Optional("start"): _near_today,
        vol.Optional("days", default=7): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_DAYS)),
    }
)
@websocket_api.require_admin
@callback
def ws_overview(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return automations, schedules and their occurrences."""
    start = msg.get("start") or dt_util.now().date()
    connection.send_result(msg["id"], build_overview(hass, start, msg["days"]))


def _find_automation(hass: HomeAssistant, automation_id: str) -> Any | None:
    component = hass.data.get(ENTITY_COMPONENTS, {}).get(AUTOMATION_DOMAIN)
    if component is None:
        return None
    for entity in component.entities:
        if entity.unique_id == automation_id:
            return entity
    return None


CHANGED_ELSEWHERE = "The schedule was changed elsewhere after it was opened. Open it again."


def _unchanged(entity: Any | None, seen: str | None) -> bool:
    """True if no fingerprint was given, or the automation still matches it."""
    if seen is None:
        return True
    return entity is not None and fingerprint(getattr(entity, "raw_config", None)) == seen


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hometable/check",
        vol.Required("automation_id"): str,
        vol.Required("fingerprint"): str,
    }
)
@websocket_api.require_admin
@callback
def ws_check(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Check that an automation is unchanged since the panel read it (before deleting)."""
    if _unchanged(_find_automation(hass, msg["automation_id"]), msg["fingerprint"]):
        connection.send_result(msg["id"], {"unchanged": True})
    else:
        connection.send_error(msg["id"], "changed_elsewhere", CHANGED_ELSEWHERE)


@websocket_api.websocket_command(
    {vol.Required("type"): "hometable/scheduler/convert", vol.Required("entity_id"): str}
)
@websocket_api.require_admin
@callback
def ws_scheduler_convert(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """A Hometable model for one of Scheduler-component's schedules, plus what was lost."""
    schedule = find_schedule(hass, msg["entity_id"])
    if schedule is None:
        connection.send_error(msg["id"], "not_found", "No Scheduler schedule with this entity id.")
        return
    result = convert(schedule)
    if result["model"] is not None:
        try:
            result["model"] = validate_model(result["model"])
        except vol.Invalid as err:
            first = err.errors[0] if isinstance(err, vol.MultipleInvalid) else err
            result = {"model": None, "problems": [*result["problems"], {"code": "invalid", "value": _humanize(first)}]}
    connection.send_result(msg["id"], result)


def _pauses(hass: HomeAssistant) -> Any:
    return hass.data[DOMAIN]["pauses"]


@websocket_api.websocket_command({vol.Required("type"): "hometable/pause/list"})
@websocket_api.require_admin
@callback
def ws_pause_list(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Current and planned pauses."""
    manager = _pauses(hass)
    connection.send_result(msg["id"], {"pauses": manager.as_list(), "vacation": manager.vacation_on})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hometable/pause/set",
        vol.Optional("pause_id"): vol.All(str, vol.Length(min=1, max=40)),
        vol.Required("targets"): vol.Any(
            ALL, vol.All([vol.All(cv.entity_id, vol.Match(r"^automation\."))], vol.Length(min=1, max=500))
        ),
        # Either a number of days from now, or a range of whole days.
        vol.Exclusive("days", "when"): vol.All(vol.Coerce(int), vol.Range(min=1, max=365)),
        vol.Exclusive("start_date", "when"): cv.date,
        vol.Optional("end_date"): cv.date,
        vol.Optional("reason", default=""): vol.All(str, vol.Length(max=100)),
        vol.Optional("reset", default=True): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_pause_set(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Create or change a pause."""
    now = dt_util.utcnow()
    today = dt_util.now().date()
    if "days" in msg:
        start, end = now, now + timedelta(days=msg["days"])
    elif "start_date" in msg and "end_date" in msg:
        first, last = msg["start_date"], msg["end_date"]
        if last < first or last < today or (last - today).days > MAX_DAYS_AHEAD:
            connection.send_error(msg["id"], "invalid_dates", "Choose an end on or after the start, within a year.")
            return
        start, end = day_start(first), day_start(last + timedelta(days=1))
    else:
        connection.send_error(msg["id"], "invalid_dates", "Give days, or a start and end date.")
        return
    try:
        pause = await _pauses(hass).async_set(
            msg["targets"], start, end, msg["reason"], msg["reset"], msg.get("pause_id")
        )
    except TooManyPauses:
        connection.send_error(msg["id"], "too_many", f"Remove a pause first (at most {MAX_PAUSES}).")
        return
    connection.send_result(msg["id"], pause)


@websocket_api.websocket_command(
    {vol.Required("type"): "hometable/pause/delete", vol.Required("pause_id"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_pause_delete(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """End or cancel a pause; what it switched off is switched back on."""
    connection.send_result(msg["id"], {"deleted": await _pauses(hass).async_delete(msg["pause_id"])})


@websocket_api.websocket_command(
    {vol.Required("type"): "hometable/pause/release", vol.Required("entity_id"): cv.entity_id}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_pause_release(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Resume one automation now, leaving the rest of its pause as it is."""
    await _pauses(hass).async_release(msg["entity_id"])
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hometable/card",
        vol.Optional("areas"): vol.All([str], vol.Length(max=50)),
        vol.Optional("keys"): vol.All([str], vol.Length(max=200)),
    }
)
@callback
def ws_card(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Today and tomorrow for the dashboard card. Any logged-in user may ask."""
    connection.send_result(msg["id"], build_card(hass, msg.get("areas"), msg.get("keys")))


@websocket_api.websocket_command({vol.Required("type"): "hometable/settings"})
@websocket_api.require_admin
@callback
def ws_settings(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    connection.send_result(msg["id"], {OPTION_CARD_DETAILS: card_details_allowed(hass)})


@websocket_api.websocket_command(
    {vol.Required("type"): "hometable/settings/set", vol.Required(OPTION_CARD_DETAILS): bool}
)
@websocket_api.require_admin
@callback
def ws_settings_set(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Change Hometable's settings (stored in the integration's options)."""
    entries = hass.config_entries.async_entries(DOMAIN)
    if not entries:
        connection.send_error(msg["id"], "not_found", "Hometable is not set up.")
        return
    entry = entries[0]
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, OPTION_CARD_DETAILS: msg[OPTION_CARD_DETAILS]}
    )
    connection.send_result(msg["id"], {OPTION_CARD_DETAILS: msg[OPTION_CARD_DETAILS]})


def _humanize(err: vol.Invalid) -> str:
    path = " → ".join(str(p) for p in err.path)
    return f"{path}: {err.msg}" if path else str(err.msg)


def _validated(connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> dict[str, Any] | None:
    """The validated editor model, or None after sending the error."""
    raw = dict(msg["model"])
    raw.pop("overnight", None)
    raw.pop("step_shifts", None)
    try:
        return validate_model(raw)
    except vol.MultipleInvalid as err:
        connection.send_error(msg["id"], "invalid_model", _humanize(err.errors[0]))
    except vol.Invalid as err:
        connection.send_error(msg["id"], "invalid_model", _humanize(err))
    return None


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hometable/conflicts",
        vol.Required("model"): dict,
        # Items to leave out, e.g. the Scheduler schedule a conversion replaces.
        vol.Optional("exclude", default=list): vol.All([str], vol.Length(max=20)),
    }
)
@websocket_api.require_admin
@callback
def ws_conflicts(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Which other schedules set the same devices at the same time as this one."""
    model = _validated(connection, msg)
    if model is not None:
        conflicts = conflicts_for_model(hass, model, set(msg["exclude"]))
        connection.send_result(msg["id"], {"conflicts": conflicts})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hometable/build",
        vol.Required("model"): dict,
        # The fingerprint the panel saw; if the automation changed since, refuse.
        vol.Optional("fingerprint"): str,
    }
)
@websocket_api.require_admin
@callback
def ws_build(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Validate an editor model and return the automation config to save."""
    model = _validated(connection, msg)
    if model is None:
        return

    automation_id = model.get("id")
    old_model = None
    if automation_id:
        existing = _find_automation(hass, automation_id)
        old_model = from_automation(getattr(existing, "raw_config", None)) if existing else None
        if existing is not None and old_model is None:
            connection.send_error(
                msg["id"],
                "edited_outside",
                "This automation was changed outside Hometable. Edit it in Home Assistant's editor.",
            )
            return
        if not _unchanged(existing, msg.get("fingerprint")):
            connection.send_error(msg["id"], "changed_elsewhere", CHANGED_ELSEWHERE)
            return
    else:
        automation_id = new_id()

    year = sun_minutes_year(hass)
    if not points_stay_within_day(model, year):
        connection.send_error(
            msg["id"],
            "sun_crosses_midnight",
            "With this offset the sun time falls on another day during the year. "
            "Use a smaller offset or a fixed time.",
        )
        return
    overnight = overnight_over_year(model, year)
    if overnight is None:
        connection.send_error(
            msg["id"],
            "ambiguous_overnight",
            "Because of the sun, the end is sometimes before and sometimes after the start "
            "during the year. Use a fixed time for the start or the end.",
        )
        return
    shifts = None
    if model["steps"]:
        if not all(steps_in_order(model, resolver) for resolver in year):
            connection.send_error(
                msg["id"],
                "steps_order",
                "Because of the sun, a step is not always between the start and the end "
                "during the year. Use fixed times.",
            )
            return
        shifts = step_shifts_over_year(model, year)
        if shifts is None:
            connection.send_error(
                msg["id"],
                "ambiguous_overnight",
                "Because of the sun, a step is sometimes before and sometimes after midnight "
                "during the year. Use a fixed time for it.",
            )
            return
    config = to_automation(model, automation_id, overnight=overnight, shifts=shifts)
    connection.send_result(
        msg["id"],
        {
            "id": automation_id,
            "config": config,
            "overnight": overnight,
            "stale_entities": _stale_entities(hass, old_model, model),
        },
    )


def _stale_entities(
    hass: HomeAssistant, old: dict[str, Any] | None, new: dict[str, Any]
) -> list[str]:
    """Devices the running old schedule set, that the new one will not end.

    Saving reloads the automation, and a reloaded automation never fires an end
    trigger that it has missed. So if the old schedule is running right now,
    devices it turned on would stay on: those removed from the schedule, or all
    of them if the new schedule is not running now.
    """
    if old is None or not is_active_now(hass, old):
        return []
    entity = _find_automation(hass, old["id"])
    state = hass.states.get(entity.entity_id) if entity is not None else None
    if state is None or state.state != STATE_ON:
        return []
    with_end = [t["entity_id"] for t in old["targets"] if t["end"]["type"] != "none"]
    if not is_active_now(hass, new):
        return with_end
    kept = {t["entity_id"] for t in new["targets"]}
    return [entity_id for entity_id in with_end if entity_id not in kept]


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hometable/apply_end",
        vol.Required("automation_id"): str,
        vol.Optional("entity_ids"): [str],
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_apply_end(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Run a Hometable schedule's end actions now (its default state)."""
    entity = _find_automation(hass, msg["automation_id"])
    model = from_automation(getattr(entity, "raw_config", None)) if entity else None
    if model is None:
        connection.send_error(msg["id"], "not_found", "No Hometable schedule with this id.")
        return
    wanted = set(msg["entity_ids"]) if "entity_ids" in msg else None
    applied = []
    for call in end_service_calls(model, wanted):
        domain, service = call["action"].split(".", 1)
        await hass.services.async_call(
            domain, service, call.get("data"), blocking=True, target=call["target"]
        )
        applied.append(call["target"]["entity_id"])
    connection.send_result(msg["id"], {"applied": applied})
