"""Tests for when a planned time without a run counts as missed."""

from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.recorder import get_instance
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry

from custom_components.hometable.const import DOMAIN
from custom_components.hometable.overview import build_overview
from custom_components.hometable.runs import logbook_start

MORNING = {"id": "m", "alias": "Morgen", "triggers": [{"trigger": "time", "at": "07:00:00"}], "actions": []}


async def _setup(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "automation", {"automation": [MORNING]})
    entry = MockConfigEntry(domain=DOMAIN, title="Hometable")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _runs_from(hass: HomeAssistant):
    item = build_overview(hass, dt_util.now().date(), 1)["items"][0]
    return item["runs_from"] and dt_util.parse_datetime(item["runs_from"])


async def test_without_a_recorder_nothing_is_missed(hass: HomeAssistant) -> None:
    await _setup(hass)
    assert _runs_from(hass) is None


@pytest.mark.usefixtures("recorder_mock")
async def test_a_new_or_changed_automation_has_not_missed_anything(hass: HomeAssistant, freezer) -> None:
    """Regression: a schedule made in the afternoon showed that it "didn't run" that morning."""
    start = logbook_start(hass)
    freezer.tick(timedelta(days=2))
    created = dt_util.utcnow()
    await _setup(hass)
    assert start < created
    assert _runs_from(hass) == created

    # Off and on again: it may not have been meant to run before that.
    freezer.tick(timedelta(days=3))
    for service in ("turn_off", "turn_on"):
        await hass.services.async_call("automation", service, {"entity_id": "automation.morgen"}, blocking=True)
    assert _runs_from(hass) == dt_util.utcnow()

    # Older history is deleted, so it can't tell either.
    freezer.tick(timedelta(days=30))
    keep = timedelta(days=get_instance(hass).keep_days)
    assert _runs_from(hass) == dt_util.utcnow() - keep


@pytest.mark.usefixtures("recorder_mock")
async def test_automations_left_out_of_the_recorder(hass: HomeAssistant) -> None:
    await _setup(hass)
    recorder = get_instance(hass)
    assert _runs_from(hass) is not None
    recorder.entity_filter = lambda entity_id: not entity_id.startswith("automation.")
    assert _runs_from(hass) is None
    recorder.entity_filter = None
    recorder.exclude_event_types = {"automation_triggered"}
    assert _runs_from(hass) is None
