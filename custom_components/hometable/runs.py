"""How far back the logbook can tell that an automation did not run.

The panel compares planned times with the runs in the logbook. No run only means
"didn't run" if the logbook goes back that far, and if the automation was there
with the same times. Otherwise a new schedule would look as if it had failed.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.automation import EVENT_AUTOMATION_TRIGGERED
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import get_instance
from homeassistant.util import dt as dt_util

from .const import DOMAIN


def logbook_start(hass: HomeAssistant) -> datetime | None:
    """When the recorded history begins, or None if runs aren't recorded."""
    if "recorder" not in hass.config.components:
        return None
    recorder = get_instance(hass)
    if EVENT_AUTOMATION_TRIGGERED in recorder.exclude_event_types:
        return None
    start = recorder.recorder_runs_manager.first.start
    if start.tzinfo is None:  # SQLite returns UTC without saying so
        start = start.replace(tzinfo=dt_util.UTC)
    if recorder.auto_purge:
        start = max(start, dt_util.utcnow() - timedelta(days=recorder.keep_days))
    return start


def runs_known_from(
    hass: HomeAssistant, entity_id: str, state: State | None, start: datetime | None
) -> str | None:
    """From when a planned time without a run means that this automation didn't run."""
    if start is None or state is None:
        return None
    recorded = get_instance(hass).entity_filter
    if recorded is not None and not recorded(entity_id):
        return None
    moments = [start]
    if (entry := er.async_get(hass).async_get(entity_id)) is not None:
        moments.append(entry.created_at)
    # The state is new when an automation is edited or switched on. Before that it
    # may have had other times, or been off. (A restart also makes the state new.)
    started: Any = hass.data.get(DOMAIN, {}).get("started")
    if started is not None and state.last_changed > started:
        moments.append(state.last_changed)
    return max(moments).isoformat()
