"""Tests for pauses, vacations and the vacation switch."""

from datetime import timedelta
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.hometable.const import DOMAIN

TIMED = [
    {"id": "t1", "alias": "Morgen", "triggers": [{"trigger": "time", "at": "07:00:00"}], "actions": []},
    {"id": "t2", "alias": "Aften", "triggers": [{"trigger": "time", "at": "19:00:00"}], "actions": []},
    {"id": "t3", "alias": "Allerede slukket", "initial_state": False, "triggers": [{"trigger": "time", "at": "12:00:00"}], "actions": []},
    {"id": "e1", "alias": "Dørklokke", "triggers": [{"trigger": "state", "entity_id": "binary_sensor.door"}], "actions": []},
]


async def _setup(hass: HomeAssistant):
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "automation", {"automation": TIMED})
    entry = MockConfigEntry(domain=DOMAIN, title="Hometable")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN]["pauses"]


def _state(hass, entity_id):
    return hass.states.get(entity_id).state


async def test_pause_some_and_resume(hass: HomeAssistant, hass_ws_client) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json(
        {"id": 1, "type": "hometable/pause/set", "targets": ["automation.morgen", "automation.allerede_slukket"], "days": 3}
    )
    pause = (await client.receive_json())["result"]
    await hass.async_block_till_done()
    assert _state(hass, "automation.morgen") == "off"
    assert _state(hass, "automation.aften") == "on"

    await client.send_json({"id": 2, "type": "hometable/overview", "days": 7})
    items = {i["entity_id"]: i for i in (await client.receive_json())["result"]["items"] if i["kind"] == "automation"}
    assert items["automation.morgen"]["paused_until"] == pause["end"]
    today = dt_util.now().date()
    upcoming = [
        o for o in items["automation.morgen"]["occurrences"]
        if today < dt_util.parse_date(o["date"]) <= today + timedelta(days=2)
    ]
    assert upcoming and all(o.get("paused") for o in upcoming)
    later = [o for o in items["automation.morgen"]["occurrences"] if dt_util.parse_date(o["date"]) > today + timedelta(days=3)]
    assert later and not any(o.get("paused") for o in later)
    assert items["automation.allerede_slukket"]["paused_until"] is None  # was off already

    await client.send_json({"id": 3, "type": "hometable/pause/delete", "pause_id": pause["id"]})
    assert (await client.receive_json())["result"] == {"deleted": True}
    await hass.async_block_till_done()
    assert _state(hass, "automation.morgen") == "on"
    assert _state(hass, "automation.allerede_slukket") == "off"  # stays as it was


async def test_vacation_switch_pauses_only_timed_automations(hass: HomeAssistant) -> None:
    manager = await _setup(hass)
    switch = "switch.hometable_vacation_mode"
    assert _state(hass, switch) == "off"
    await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    await hass.async_block_till_done()
    assert _state(hass, switch) == "on"
    assert _state(hass, "automation.morgen") == "off"
    assert _state(hass, "automation.aften") == "off"
    assert _state(hass, "automation.dorklokke") == "on"  # event-driven, not paused

    # Switched on by hand during the vacation: left alone, even when pauses change.
    await hass.services.async_call("automation", "turn_on", {"entity_id": "automation.aften"}, blocking=True)
    await hass.async_block_till_done()
    await manager.async_reconcile()
    assert _state(hass, "automation.aften") == "on"

    await hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
    await hass.async_block_till_done()
    assert _state(hass, switch) == "off"
    assert _state(hass, "automation.morgen") == "on"


async def test_a_pause_ends_by_itself(hass: HomeAssistant, freezer) -> None:
    manager = await _setup(hass)
    now = dt_util.utcnow()
    await manager.async_set(["automation.morgen"], now, now + timedelta(minutes=30))
    assert _state(hass, "automation.morgen") == "off"
    freezer.tick(timedelta(minutes=31))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _state(hass, "automation.morgen") == "on"
    assert manager.pauses == []


async def test_a_future_pause_starts_by_itself(hass: HomeAssistant, freezer) -> None:
    manager = await _setup(hass)
    now = dt_util.utcnow()
    await manager.async_set(["automation.aften"], now + timedelta(hours=1), now + timedelta(hours=2))
    assert _state(hass, "automation.aften") == "on"
    freezer.tick(timedelta(hours=1, minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _state(hass, "automation.aften") == "off"


async def test_restart_keeps_what_a_vacation_switched_off(hass: HomeAssistant) -> None:
    manager = await _setup(hass)
    await manager.async_set_vacation(True)
    assert "automation.morgen" in manager.paused_by_us
    # Right after a restart the automations may not be loaded yet.
    manager._timed_entities = list
    await manager.async_reconcile()
    assert "automation.morgen" in manager.paused_by_us


async def test_pause_dates_are_checked(hass: HomeAssistant, hass_ws_client) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    today = dt_util.now().date()
    await client.send_json(
        {"id": 1, "type": "hometable/pause/set", "targets": "all",
         "start_date": str(today + timedelta(days=5)), "end_date": str(today + timedelta(days=2))}
    )
    assert (await client.receive_json())["error"]["code"] == "invalid_dates"
    await client.send_json(
        {"id": 2, "type": "hometable/pause/set", "targets": "all",
         "start_date": str(today + timedelta(days=2)), "end_date": str(today + timedelta(days=5))}
    )
    pause = (await client.receive_json())["result"]
    assert pause["targets"] == "all"
    await hass.async_block_till_done()
    assert _state(hass, "automation.morgen") == "on"  # not started yet


async def test_resume_one_automation_during_a_vacation(hass: HomeAssistant, hass_ws_client) -> None:
    manager = await _setup(hass)
    await manager.async_set_vacation(True)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/pause/release", "entity_id": "automation.aften"})
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    assert _state(hass, "automation.aften") == "on"
    assert _state(hass, "automation.morgen") == "off"
    await manager.async_reconcile()  # stays resumed
    assert _state(hass, "automation.aften") == "on"
    assert manager.paused_until("automation.aften") is None
    assert manager.paused_until("automation.morgen") == "indefinite"


async def test_removing_hometable_ends_its_pauses(hass: HomeAssistant, hass_storage) -> None:
    """Regression: removing the integration during a vacation left automations off."""
    manager = await _setup(hass)
    await manager.async_set_vacation(True)
    await hass.async_block_till_done()
    assert _state(hass, "automation.morgen") == "off"
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, "automation.morgen") == "on"
    assert DOMAIN not in hass_storage


async def test_overlapping_changes_do_not_strand_an_automation(hass: HomeAssistant) -> None:
    """Regression: two reconciles at once could leave an automation off and forgotten."""
    import asyncio

    manager = await _setup(hass)

    async def slow_reset(_entity_ids):
        await asyncio.sleep(0.05)

    manager._on_start = slow_reset
    now = dt_util.utcnow()
    pause = await manager.async_set(["automation.morgen"], now, now + timedelta(days=1))
    await asyncio.gather(
        manager.async_set(["automation.aften"], now, now + timedelta(days=1)),
        manager.async_delete(pause["id"]),
    )
    await hass.async_block_till_done()
    assert _state(hass, "automation.morgen") == "on"
    assert _state(hass, "automation.aften") == "off" and "automation.aften" in manager.paused_by_us


async def test_switched_on_by_hand_after_being_off_stays_on(hass: HomeAssistant) -> None:
    """Regression: an automation that was off when the pause began was switched off again."""
    manager = await _setup(hass)
    await hass.services.async_call("automation", "turn_off", {"entity_id": "automation.aften"}, blocking=True)
    await manager.async_set_vacation(True)
    await hass.services.async_call("automation", "turn_on", {"entity_id": "automation.aften"}, blocking=True)
    await hass.async_block_till_done()
    await manager.async_reconcile()
    assert _state(hass, "automation.aften") == "on"


async def test_only_automations_and_a_limited_number_of_pauses(hass: HomeAssistant, hass_ws_client) -> None:
    from custom_components.hometable import pause as pause_module

    await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/pause/set", "targets": ["light.stue"], "days": 1})
    assert (await client.receive_json())["error"]["code"] == "invalid_format"
    pause_module.MAX_PAUSES, old = 1, pause_module.MAX_PAUSES
    try:
        await client.send_json({"id": 2, "type": "hometable/pause/set", "targets": ["automation.morgen"], "days": 1})
        assert (await client.receive_json())["success"]
        await client.send_json({"id": 3, "type": "hometable/pause/set", "targets": ["automation.aften"], "days": 1})
        assert (await client.receive_json())["error"]["code"] == "too_many"
    finally:
        pause_module.MAX_PAUSES = old


async def test_restart_during_a_vacation_switches_automations_off_again(hass: HomeAssistant) -> None:
    """Regression: "initial_state: true" brought an automation back in the middle of a vacation."""
    manager = await _setup(hass)
    await hass.services.async_call("automation", "turn_off", {"entity_id": "automation.aften"}, blocking=True)
    await manager.async_set_vacation(True)
    assert "automation.morgen" in manager.paused_by_us and "automation.aften" in manager.left_off
    # What a restart does: the timers are gone, and Home Assistant starts both switched on.
    manager.async_unload()
    for entity_id in ("automation.morgen", "automation.aften"):
        await hass.services.async_call("automation", "turn_on", {"entity_id": entity_id}, blocking=True)
    await manager.async_reconcile(loaded=True)
    assert _state(hass, "automation.morgen") == "off"
    assert _state(hass, "automation.aften") == "off"

    await manager.async_set_vacation(False)
    assert _state(hass, "automation.morgen") == "on"
    assert _state(hass, "automation.aften") == "on"


async def test_switched_on_by_hand_is_no_longer_shown_as_paused(hass: HomeAssistant, hass_ws_client) -> None:
    """Regression: the panel said "paused" about an automation that was running."""
    manager = await _setup(hass)
    await manager.async_set_vacation(True)
    await hass.services.async_call("automation", "turn_on", {"entity_id": "automation.aften"}, blocking=True)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/overview", "days": 7})
    items = {i["entity_id"]: i for i in (await client.receive_json())["result"]["items"]}
    assert items["automation.aften"]["paused_until"] is None
    assert not any(o.get("paused") for o in items["automation.aften"]["occurrences"])
    assert items["automation.morgen"]["paused_until"] == "indefinite"

    # Switching the vacation on once more changes nothing, and it survives a restart.
    await manager.async_set_vacation(True)
    await manager.async_reconcile(loaded=True)
    assert _state(hass, "automation.aften") == "on"
    assert _state(hass, "automation.morgen") == "off"


async def test_automations_loaded_during_a_vacation_are_paused_too(hass: HomeAssistant, hass_ws_client) -> None:
    """Regression: a new one was shown as paused, but ran until the next restart."""
    manager = await _setup(hass)
    await manager.async_set_vacation(True)
    new = {"id": "t4", "alias": "Ny", "triggers": [{"trigger": "time", "at": "21:00:00"}], "actions": []}
    changed = {**TIMED[0], "initial_state": True}
    config = {"automation": [changed, *TIMED[1:], new]}
    with patch("homeassistant.config.async_hass_config_yaml", return_value=config):
        await hass.services.async_call("automation", "reload", blocking=True)
    await hass.async_block_till_done()
    assert _state(hass, "automation.ny") == "off"
    assert _state(hass, "automation.morgen") == "off"
    assert _state(hass, "automation.dorklokke") == "on"
    assert manager.paused_until("automation.ny") == "indefinite"

    # Without a pause, nothing is touched.
    await manager.async_set_vacation(False)
    with patch("homeassistant.config.async_hass_config_yaml", return_value=config):
        await hass.services.async_call("automation", "reload", blocking=True)
    await hass.async_block_till_done()
    assert _state(hass, "automation.ny") == "on"
    assert _state(hass, "automation.morgen") == "on"


async def test_disabling_hometable_ends_its_hold_on_automations(hass: HomeAssistant) -> None:
    from homeassistant.config_entries import ConfigEntryDisabler

    manager = await _setup(hass)
    await manager.async_set_vacation(True)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert _state(hass, "automation.morgen") == "on"

    await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
    await hass.async_block_till_done()
    assert _state(hass, "automation.morgen") == "off"
    assert hass.data[DOMAIN]["pauses"].vacation_on
