"""Setup and websocket tests against a real (test) Home Assistant."""

import copy

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hometable.const import DOMAIN
from custom_components.hometable.schedule_model import to_automation, validate_model

from .test_schedule_model import EVENING

MANAGED_ID = "hometable_00aa11bb22cc"


async def _setup(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    hass.config.latitude = 55.49
    hass.config.longitude = 9.47
    assert await async_setup_component(hass, "homeassistant", {})
    managed = to_automation(validate_model(copy.deepcopy(EVENING)), MANAGED_ID)
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "id": "1001",
                    "alias": "Kaffe på hverdage",
                    "triggers": [{"trigger": "time", "at": "06:30:00"}],
                    "conditions": [{"condition": "time", "weekday": ["mon", "tue", "wed", "thu", "fri"]}],
                    "actions": [{"action": "switch.turn_on", "target": {"entity_id": "switch.kaffe"}}],
                },
                {
                    "id": "1002",
                    "alias": "Dør åbnet",
                    "triggers": [{"trigger": "state", "entity_id": "binary_sensor.door", "to": "on"}],
                    "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.gang"}}],
                },
                managed,
            ]
        },
    )
    assert await async_setup_component(
        hass,
        "schedule",
        {"schedule": {"arbejde": {"name": "Arbejde", "monday": [{"from": "08:00", "to": "16:00"}]}}},
    )
    entry = MockConfigEntry(domain=DOMAIN, title="Hometable")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_panel_is_registered(hass: HomeAssistant) -> None:
    await _setup(hass)
    panels = hass.data["frontend_panels"]
    assert "hometable" in panels
    assert panels["hometable"].require_admin


async def test_overview(hass: HomeAssistant, hass_ws_client) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/overview", "start": "2026-12-14", "days": 7})
    msg = await client.receive_json()
    assert msg["success"], msg
    result = msg["result"]
    items = {item["name"]: item for item in result["items"]}

    coffee = items["Kaffe på hverdage"]
    assert coffee["timed"] and not coffee["managed"]
    assert [o["date"] for o in coffee["occurrences"]] == [
        "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18",
    ]
    assert coffee["edit_url"] == "/config/automation/edit/1001"

    door = items["Dør åbnet"]
    assert not door["timed"]
    assert door["event_triggers"][0]["entity_ids"] == ["binary_sensor.door"]

    managed = items["Stue aften"]
    assert managed["managed"] and managed["model"]["targets"][0]["entity_id"] == "light.stue"
    blocks = [o for o in managed["occurrences"] if o["kind"] == "block"]
    assert blocks and blocks[0]["end"] == "23:00"
    # Sunset in Kolding mid December is around 15:50, so the block starts ~15:40.
    assert "15:3" in blocks[0]["start"] or "15:4" in blocks[0]["start"]

    work = items["Arbejde"]
    assert work["kind"] == "schedule"
    assert [(o["date"], o["start"], o["end"]) for o in work["occurrences"]] == [
        ("2026-12-14", "08:00", "16:00")
    ]
    assert result["sun"]["2026-12-14"]["sunset"].startswith("15:")


async def test_build_new_and_existing(hass: HomeAssistant, hass_ws_client) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    model = copy.deepcopy(EVENING)
    await client.send_json({"id": 1, "type": "hometable/build", "model": model})
    msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"]["id"].startswith("hometable_")
    assert msg["result"]["config"]["triggers"][0]["trigger"] == "sun"

    await client.send_json(
        {"id": 2, "type": "hometable/build", "model": {**model, "id": MANAGED_ID, "overnight": False}}
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"]["id"] == MANAGED_ID


async def test_build_rejects_invalid_model(hass: HomeAssistant, hass_ws_client) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json(
        {"id": 1, "type": "hometable/build", "model": {**EVENING, "days": ["funday"]}}
    )
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "invalid_model"
    assert "days" in msg["error"]["message"]


async def test_non_admin_is_refused(
    hass: HomeAssistant, hass_ws_client, hass_read_only_access_token
) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json({"id": 1, "type": "hometable/overview"})
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "unauthorized"
    await client.send_json({"id": 2, "type": "hometable/build", "model": copy.deepcopy(EVENING)})
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "unauthorized"


async def test_build_refuses_overnight_that_changes_with_season(
    hass: HomeAssistant, hass_ws_client
) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    model = {
        **copy.deepcopy(EVENING),
        "start": {"type": "sun", "event": "sunset", "offset": 60},
        "end": {"type": "time", "time": "22:30"},
    }
    await client.send_json({"id": 1, "type": "hometable/build", "model": model})
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "ambiguous_overnight"


async def test_build_refuses_hand_edited_automation(hass: HomeAssistant, hass_ws_client) -> None:
    await _setup(hass)
    component = hass.data["entity_components"]["automation"]
    entity = next(e for e in component.entities if e.unique_id == MANAGED_ID)
    entity.raw_config = {**entity.raw_config, "variables": {"keep": "me"}}
    client = await hass_ws_client(hass)
    await client.send_json(
        {"id": 1, "type": "hometable/build", "model": {**copy.deepcopy(EVENING), "id": MANAGED_ID}}
    )
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "edited_outside"


async def test_unload_removes_panel(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert "hometable" not in hass.data["frontend_panels"]
    # Setting up again must not fail on the already registered static path.
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert "hometable" in hass.data["frontend_panels"]


async def test_config_flow_single_instance(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] == "form"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] == "create_entry"
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] == "abort"


def test_schedule_fallback_for_older_home_assistant() -> None:
    from datetime import time as dtime

    from custom_components.hometable.overview import _read_schedule

    class OldSchedule:
        _config = {"monday": [{"from": dtime(8, 0), "to": dtime(16, 0)}], "name": "Arbejde"}

    schedule = _read_schedule(OldSchedule())
    assert schedule["monday"][0]["to"] == dtime(16, 0)
    assert schedule["sunday"] == []


async def test_hand_edited_schedule_still_shows_its_weekdays(hass: HomeAssistant, hass_ws_client) -> None:
    """Regression: a Mon-Fri schedule edited by hand showed events on weekends too."""
    await _setup(hass)
    component = hass.data["entity_components"]["automation"]
    entity = next(e for e in component.entities if e.unique_id == MANAGED_ID)
    entity.raw_config = {**entity.raw_config, "variables": {"keep": "me"}}
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/overview", "start": "2026-12-14", "days": 7})
    msg = await client.receive_json()
    item = next(i for i in msg["result"]["items"] if i["id"] == MANAGED_ID)
    assert item["model"] is None
    assert {o["date"] for o in item["occurrences"]} <= {
        "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18",
    }
    assert item["conditional"]


async def test_build_refuses_sun_offset_across_midnight(hass: HomeAssistant, hass_ws_client) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    model = {
        **copy.deepcopy(EVENING),
        "days": ["fri"],
        "start": {"type": "sun", "event": "sunset", "offset": 150},
        "end": {"type": "time", "time": "06:00"},
    }
    await client.send_json({"id": 1, "type": "hometable/build", "model": model})
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "sun_crosses_midnight"
