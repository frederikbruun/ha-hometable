"""Websocket commands used by the Hometable panel. All are admin only."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import MAX_DAYS
from .overview import (
    AUTOMATION_DOMAIN,
    ENTITY_COMPONENTS,
    build_overview,
    sun_minutes_year,
)
from .schedule_model import (
    from_automation,
    new_id,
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


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hometable/overview",
        vol.Optional("start"): cv.date,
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


def _humanize(err: vol.Invalid) -> str:
    path = " → ".join(str(p) for p in err.path)
    return f"{path}: {err.msg}" if path else str(err.msg)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "hometable/build",
        vol.Required("model"): dict,
    }
)
@websocket_api.require_admin
@callback
def ws_build(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Validate an editor model and return the automation config to save."""
    raw = dict(msg["model"])
    raw.pop("overnight", None)
    try:
        model = validate_model(raw)
    except vol.MultipleInvalid as err:
        connection.send_error(msg["id"], "invalid_model", _humanize(err.errors[0]))
        return
    except vol.Invalid as err:
        connection.send_error(msg["id"], "invalid_model", _humanize(err))
        return

    automation_id = model.get("id")
    if automation_id:
        existing = _find_automation(hass, automation_id)
        if existing is not None and from_automation(getattr(existing, "raw_config", None)) is None:
            connection.send_error(
                msg["id"],
                "edited_outside",
                "This automation was changed outside Hometable. Edit it in Home Assistant's editor.",
            )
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
    config = to_automation(model, automation_id, overnight=overnight)
    connection.send_result(
        msg["id"], {"id": automation_id, "config": config, "overnight": overnight}
    )
