"""Setup and websocket tests against a real (test) Home Assistant."""

import copy
import re

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry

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
        _config = {"monday": [{"from": dtime(8, 0), "to": dtime(16, 0)}], "name": "Arbejde"}  # noqa: RUF012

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



RUNNING_ID = "hometable_aa00bb11cc22"
RUNNING = {
    "name": "Kører nu",
    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    "start": {"type": "time", "time": "11:30"},
    "end": {"type": "time", "time": "12:30"},
    "targets": [
        {"entity_id": "light.stue", "start": {"type": "on"}, "end": {"type": "off"}},
        {"entity_id": "switch.kaffe", "start": {"type": "on"}, "end": {"type": "off"}},
    ],
}


def _fix_local_now(monkeypatch, when: str) -> None:
    """Pin "now" for Hometable only (freezing all time breaks the test auth tokens)."""
    from datetime import datetime

    from homeassistant.util import dt as dt_util

    fixed = datetime.fromisoformat(when)
    monkeypatch.setattr(dt_util, "now", lambda time_zone=None: fixed)


async def test_running_schedule_edit_offers_to_reset_devices(
    hass: HomeAssistant, hass_ws_client, monkeypatch
) -> None:
    """Regression: editing a running schedule left devices on until tomorrow."""
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    _fix_local_now(monkeypatch, "2026-12-14T12:00:00+01:00")
    model = validate_model(copy.deepcopy(RUNNING))
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(
        hass, "automation", {"automation": [to_automation(model, RUNNING_ID)]}
    )
    entry = MockConfigEntry(domain=DOMAIN, title="Hometable")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)

    await client.send_json({"id": 1, "type": "hometable/overview"})
    items = (await client.receive_json())["result"]["items"]
    assert next(i for i in items if i["id"] == RUNNING_ID)["active_now"]

    # Removing a device while it runs: only that device needs its default state.
    edited = {**copy.deepcopy(RUNNING), "id": RUNNING_ID, "targets": [RUNNING["targets"][0]]}
    await client.send_json({"id": 2, "type": "hometable/build", "model": edited})
    assert (await client.receive_json())["result"]["stale_entities"] == ["switch.kaffe"]

    # Ending before now: every device needs its default state.
    moved = {**copy.deepcopy(RUNNING), "id": RUNNING_ID, "end": {"type": "time", "time": "11:50"}}
    await client.send_json({"id": 3, "type": "hometable/build", "model": moved})
    stale = (await client.receive_json())["result"]["stale_entities"]
    assert sorted(stale) == ["light.stue", "switch.kaffe"]

    # A change that keeps it running needs nothing.
    later = {**copy.deepcopy(RUNNING), "id": RUNNING_ID, "end": {"type": "time", "time": "13:00"}}
    await client.send_json({"id": 4, "type": "hometable/build", "model": later})
    assert (await client.receive_json())["result"]["stale_entities"] == []

    # Applying the default state calls exactly the end services.
    calls = []
    hass.services.async_register("light", "turn_off", calls.append)
    hass.services.async_register("switch", "turn_off", calls.append)
    await client.send_json(
        {"id": 5, "type": "hometable/apply_end", "automation_id": RUNNING_ID, "entity_ids": ["switch.kaffe"]}
    )
    msg = await client.receive_json()
    assert msg["success"], msg
    assert msg["result"] == {"applied": ["switch.kaffe"], "failed": []}
    assert [(c.domain, c.service, c.data["entity_id"]) for c in calls] == [
        ("switch", "turn_off", "switch.kaffe")
    ]


async def test_one_dead_device_does_not_stop_the_rest(hass: HomeAssistant, hass_ws_client) -> None:
    """Regression: a light that didn't answer left the other devices on, and blocked saving."""
    from homeassistant.exceptions import HomeAssistantError

    model = validate_model(copy.deepcopy(RUNNING))
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(
        hass, "automation", {"automation": [to_automation(model, RUNNING_ID)]}
    )
    entry = MockConfigEntry(domain=DOMAIN, title="Hometable")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)

    async def dead(_call) -> None:
        raise HomeAssistantError("no answer")

    calls = []
    hass.services.async_register("light", "turn_off", dead)
    hass.services.async_register("switch", "turn_off", calls.append)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/apply_end", "automation_id": RUNNING_ID})
    assert (await client.receive_json())["result"] == {"applied": ["switch.kaffe"], "failed": ["light.stue"]}
    assert len(calls) == 1


async def test_not_running_needs_no_reset(hass: HomeAssistant, hass_ws_client, monkeypatch) -> None:
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    _fix_local_now(monkeypatch, "2026-12-14T15:00:00+01:00")
    model = validate_model(copy.deepcopy(RUNNING))
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(
        hass, "automation", {"automation": [to_automation(model, RUNNING_ID)]}
    )
    entry = MockConfigEntry(domain=DOMAIN, title="Hometable")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    client = await hass_ws_client(hass)
    edited = {**copy.deepcopy(RUNNING), "id": RUNNING_ID, "targets": [RUNNING["targets"][0]]}
    await client.send_json({"id": 1, "type": "hometable/build", "model": edited})
    assert (await client.receive_json())["result"]["stale_entities"] == []


async def test_apply_end_refuses_unknown_and_non_admin(
    hass: HomeAssistant, hass_ws_client, hass_read_only_access_token
) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/apply_end", "automation_id": "1001"})
    assert (await client.receive_json())["error"]["code"] == "not_found"
    reader = await hass_ws_client(hass, hass_read_only_access_token)
    await reader.send_json({"id": 1, "type": "hometable/apply_end", "automation_id": MANAGED_ID})
    assert (await reader.receive_json())["error"]["code"] == "unauthorized"


@pytest.mark.parametrize("start", ["9999-12-31", "0001-01-01", "1990-01-01"])
async def test_overview_rejects_far_off_dates(hass: HomeAssistant, hass_ws_client, start) -> None:
    """Regression: a start near date.max made the date arithmetic overflow."""
    await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/overview", "start": start, "days": 14})
    msg = await client.receive_json()
    assert not msg["success"]
    assert msg["error"]["code"] == "invalid_format"


async def test_overview_is_bounded(hass: HomeAssistant, hass_ws_client, monkeypatch) -> None:
    """Lots of time triggers must not produce an unbounded payload."""
    from custom_components.hometable import overview

    monkeypatch.setattr(overview, "MAX_OCCURRENCES_PER_ITEM", 30)
    monkeypatch.setattr(overview, "MAX_OCCURRENCES_TOTAL", 40)
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    assert await async_setup_component(hass, "homeassistant", {})
    times = [f"{h:02d}:{m:02d}:00" for h in range(24) for m in (0, 30)]
    many = {
        "id": "1001",
        "alias": "Mange tider",
        # Duplicates are dropped before expanding.
        "triggers": [{"trigger": "time", "at": t} for t in times + times],
        "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.stue"}}],
    }
    other = {**many, "id": "1002", "alias": "Flere tider"}
    assert await async_setup_component(hass, "automation", {"automation": [many, other]})
    entry = MockConfigEntry(domain=DOMAIN, title="Hometable")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/overview", "start": "2026-12-14", "days": 7})
    result = (await client.receive_json())["result"]
    first, second = (next(i for i in result["items"] if i["id"] == key) for key in ("1001", "1002"))
    assert len(first["rules"]) == 48
    assert len(first["occurrences"]) == 30 and first["truncated"]
    assert first["occurrences"][0]["date"] == "2026-12-14"
    assert len(second["occurrences"]) == 10 and second["truncated"]
    assert result["truncated"]


async def test_changes_made_elsewhere_are_not_overwritten(hass: HomeAssistant, hass_ws_client) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/overview", "start": "2026-12-14", "days": 7})
    item = next(i for i in (await client.receive_json())["result"]["items"] if i["id"] == MANAGED_ID)
    assert item["fingerprint"]
    model = {**item["model"], "name": "Nyt navn"}

    await client.send_json(
        {"id": 2, "type": "hometable/build", "model": model, "fingerprint": item["fingerprint"]}
    )
    assert (await client.receive_json())["success"]
    await client.send_json(
        {"id": 3, "type": "hometable/check", "automation_id": MANAGED_ID, "fingerprint": item["fingerprint"]}
    )
    assert (await client.receive_json())["success"]

    stale = "0000000000000000"
    await client.send_json({"id": 4, "type": "hometable/build", "model": model, "fingerprint": stale})
    assert (await client.receive_json())["error"]["code"] == "changed_elsewhere"
    await client.send_json(
        {"id": 5, "type": "hometable/check", "automation_id": MANAGED_ID, "fingerprint": stale}
    )
    assert (await client.receive_json())["error"]["code"] == "changed_elsewhere"


async def test_edit_url_is_escaped(hass: HomeAssistant, hass_ws_client) -> None:
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    assert await async_setup_component(hass, "homeassistant", {})
    odd = {
        "id": "../../x?y#z",
        "alias": "Mærkeligt id",
        "triggers": [{"trigger": "time", "at": "07:00:00"}],
        "actions": [],
    }
    assert await async_setup_component(hass, "automation", {"automation": [odd]})
    entry = MockConfigEntry(domain=DOMAIN, title="Hometable")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/overview", "start": "2026-12-14", "days": 1})
    item = next(i for i in (await client.receive_json())["result"]["items"] if i["name"] == "Mærkeligt id")
    assert item["edit_url"] == "/config/automation/edit/..%2F..%2Fx%3Fy%23z"


async def test_conflicts_in_overview_and_for_a_draft(hass: HomeAssistant, hass_ws_client) -> None:
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    assert await async_setup_component(hass, "homeassistant", {})
    every_day = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    evening = validate_model(
        {
            "name": "Stue om aftenen",
            "days": every_day,
            "start": {"type": "time", "time": "18:00"},
            "end": {"type": "time", "time": "23:00"},
            "targets": [{"entity_id": "light.stue", "start": {"type": "on"}, "end": {"type": "off"}}],
        }
    )
    goodnight = {
        "id": "2001",
        "alias": "Godnat",
        "triggers": [{"trigger": "time", "at": "22:00:00"}],
        "actions": [{"action": "light.turn_off", "target": {"entity_id": ["light.stue", "light.gang"]}}],
    }
    assert await async_setup_component(
        hass, "automation", {"automation": [to_automation(evening, RUNNING_ID), goodnight]}
    )
    entry = MockConfigEntry(domain=DOMAIN, title="Hometable")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    client = await hass_ws_client(hass)

    await client.send_json({"id": 1, "type": "hometable/overview", "days": 3})
    items = {i["id"]: i for i in (await client.receive_json())["result"]["items"]}
    assert items["2001"]["targets"] == ["light.stue", "light.gang"]
    conflict = items[RUNNING_ID]["conflicts"][0]
    assert conflict["name"] == "Godnat"
    assert conflict["entity_ids"] == ["light.stue"]
    assert conflict["start_min"] == 22 * 60
    assert conflict["dates"] == 3

    # A draft that only touches the hallway after midnight clashes with nothing;
    # editing the evening schedule itself excludes the saved version of it.
    draft = {**copy.deepcopy(evening), "id": RUNNING_ID, "name": "Ny"}
    await client.send_json({"id": 2, "type": "hometable/conflicts", "model": draft})
    found = (await client.receive_json())["result"]["conflicts"]
    assert [c["name"] for c in found] == ["Godnat"]
    hallway = {
        **copy.deepcopy(evening),
        "start": {"type": "time", "time": "01:00"},
        "end": {"type": "time", "time": "02:00"},
        "targets": [{"entity_id": "light.gang", "start": {"type": "on"}, "end": {"type": "off"}}],
    }
    await client.send_json({"id": 3, "type": "hometable/conflicts", "model": hallway})
    assert (await client.receive_json())["result"]["conflicts"] == []
    # Leaving out the other automation (as when converting) leaves nothing to clash with.
    goodnight_key = items["2001"]["key"]
    await client.send_json({"id": 4, "type": "hometable/conflicts", "model": draft, "exclude": [goodnight_key]})
    assert (await client.receive_json())["result"]["conflicts"] == []


class _FakeSchedulerEntity:
    """What Scheduler-component keeps in hass.data for each schedule."""

    def __init__(self, entity_id, schedule, enabled=True):
        self.entity_id = entity_id
        self.schedule = schedule
        self.enabled = enabled


async def test_scheduler_component_schedules(hass: HomeAssistant, hass_ws_client) -> None:
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    coffee = {
        "schedule_id": "a1b2c3",
        "weekdays": ["daily"],
        "start_date": None,
        "end_date": None,
        "timeslots": [
            {"start": "06:45:00", "stop": None, "conditions": [], "condition_type": None, "track_conditions": False,
             "actions": [{"service": "switch.turn_on", "entity_id": "switch.kaffe", "service_data": {}}]}
        ],
        "repeat_type": "repeat",
        "name": "Kaffe",
        "enabled": True,
    }
    broken = {"schedule_id": "zzz", "timeslots": "not a list", "weekdays": None}
    hass.data["scheduler"] = {
        "coordinator": object(),
        "schedules": {
            "a1b2c3": _FakeSchedulerEntity("switch.schedule_a1b2c3", coffee),
            "zzz": _FakeSchedulerEntity("switch.schedule_zzz", broken),
            "off": _FakeSchedulerEntity("switch.schedule_off", coffee, enabled=False),
        },
    }
    hass.states.async_set("switch.schedule_a1b2c3", "on", {"friendly_name": "Kaffe"})
    await _setup(hass)
    client = await hass_ws_client(hass)

    await client.send_json({"id": 1, "type": "hometable/overview", "start": "2026-12-14", "days": 2})
    items = [i for i in (await client.receive_json())["result"]["items"] if i["kind"] == "scheduler"]
    by_key = {i["key"]: i for i in items}
    assert "switch.schedule_off" not in by_key
    coffee_item = by_key["switch.schedule_a1b2c3"]
    assert coffee_item["name"] == "Kaffe" and coffee_item["enabled"]
    assert coffee_item["targets"] == ["switch.kaffe"]
    assert [o["start"] for o in coffee_item["occurrences"]] == ["06:45", "06:45"]
    assert coffee_item["rule_actions"] == [[{"action": "switch.turn_on", "entity_ids": ["switch.kaffe"]}]]
    assert "switch.schedule_zzz" not in by_key  # odd data is skipped, not an error

    await client.send_json({"id": 2, "type": "hometable/scheduler/convert", "entity_id": "switch.schedule_a1b2c3"})
    result = (await client.receive_json())["result"]
    assert result["model"]["start"] == {"type": "time", "time": "06:45"}
    assert result["problems"] == []

    await client.send_json({"id": 3, "type": "hometable/scheduler/convert", "entity_id": "switch.nope"})
    assert (await client.receive_json())["error"]["code"] == "not_found"


async def test_steps_build_and_show_on_the_timeline(hass: HomeAssistant, hass_ws_client) -> None:
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    assert await async_setup_component(hass, "homeassistant", {})
    raw = {
        "name": "Stue med trin",
        "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
        "start": {"type": "time", "time": "07:00"},
        "end": {"type": "time", "time": "23:00"},
        "targets": [{"entity_id": "light.stue", "start": {"type": "on"}, "end": {"type": "off"}}],
        "steps": [{"at": {"type": "time", "time": "08:00"}, "actions": {"light.stue": {"type": "on", "brightness": 30}}}],
    }
    assert await async_setup_component(hass, "automation", {})
    await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/build", "model": raw})
    result = (await client.receive_json())["result"]
    assert [t["id"] for t in result["config"]["triggers"]] == ["hometable_start", "hometable_step_1", "hometable_end"]

    # A sun step that is before the start in winter but not in summer is refused.
    sunny = {
        **raw,
        "start": {"type": "time", "time": "16:00"},
        "steps": [{"at": {"type": "sun", "event": "sunset", "offset": 0}, "actions": {"light.stue": {"type": "on", "brightness": 30}}}],
    }
    await client.send_json({"id": 2, "type": "hometable/build", "model": sunny})
    assert (await client.receive_json())["error"]["code"] in ("steps_order", "invalid_model")


async def test_step_markers_in_overview(hass: HomeAssistant, hass_ws_client) -> None:
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    assert await async_setup_component(hass, "homeassistant", {})
    model = validate_model(
        {
            "name": "Trin",
            "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
            "start": {"type": "time", "time": "07:00"},
            "end": {"type": "time", "time": "23:00"},
            "targets": [{"entity_id": "light.stue", "start": {"type": "on"}, "end": {"type": "off"}}],
            "steps": [{"at": {"type": "time", "time": "08:00"}, "actions": {"light.stue": {"type": "on", "brightness": 30}}}],
        }
    )
    assert await async_setup_component(hass, "automation", {"automation": [to_automation(model, RUNNING_ID)]})
    entry = MockConfigEntry(domain=DOMAIN, title="Hometable")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/overview", "start": "2026-12-14", "days": 1})
    item = next(i for i in (await client.receive_json())["result"]["items"] if i["id"] == RUNNING_ID)
    assert item["model"]["steps"][0]["at"] == {"type": "time", "time": "08:00"}
    steps = [o for o in item["occurrences"] if o["kind"] == "step"]
    assert [(o["start"], o["step"]) for o in steps] == [("08:00", 0)]


async def test_card_for_users_without_admin(
    hass: HomeAssistant, hass_ws_client, hass_read_only_access_token
) -> None:
    await _setup(hass)
    reader = await hass_ws_client(hass, hass_read_only_access_token)
    await reader.send_json({"id": 1, "type": "hometable/card"})
    card = (await reader.receive_json())["result"]
    assert card["details"] is False
    assert card["items"] and all({"key", "name", "spans", "domain"} <= set(i) for i in card["items"])
    assert card["events"] and all("does" not in e for e in card["events"])
    assert {e["phase"] for e in card["events"]} <= {"start", "end", "point", "step"}
    # Nothing about configs or conditions goes to the card.
    assert "model" not in str(card) and "conditions" not in str(card)

    # Only an admin may change what the card shows.
    await reader.send_json({"id": 2, "type": "hometable/settings/set", "card_details": True})
    assert (await reader.receive_json())["error"]["code"] == "unauthorized"
    admin = await hass_ws_client(hass)
    await admin.send_json({"id": 1, "type": "hometable/settings/set", "card_details": True})
    assert (await admin.receive_json())["result"] == {"card_details": True}
    await admin.send_json({"id": 2, "type": "hometable/settings"})
    assert (await admin.receive_json())["result"] == {"card_details": True}

    await reader.send_json({"id": 3, "type": "hometable/card"})
    card = (await reader.receive_json())["result"]
    assert card["details"] is True
    managed = [e for e in card["events"] if e["key"].startswith("automation.") and e.get("does")]
    assert managed and all("entity_id" in d or "action" in d for e in managed for d in e["does"])


async def test_card_filters_by_key(hass: HomeAssistant, hass_ws_client) -> None:
    await _setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/card"})
    keys = [i["key"] for i in (await client.receive_json())["result"]["items"]]
    await client.send_json({"id": 2, "type": "hometable/card", "keys": keys[:1]})
    assert [i["key"] for i in (await client.receive_json())["result"]["items"]] == keys[:1]


async def test_card_only_shows_what_the_user_may_see(
    hass: HomeAssistant, hass_ws_client, hass_read_only_user, hass_read_only_access_token
) -> None:
    await _setup(hass)
    allowed = "automation.kaffe_pa_hverdage"
    hass_read_only_user.mock_policy({"entities": {"entity_ids": {allowed: {"read": True}}}})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json({"id": 1, "type": "hometable/card"})
    card = (await client.receive_json())["result"]
    assert [i["key"] for i in card["items"]] == [allowed]
    assert {e["key"] for e in card["events"]} <= {allowed}


async def test_card_shows_the_next_time_of_an_hourly_automation(
    hass: HomeAssistant, hass_ws_client, monkeypatch
) -> None:
    """Regression: something that ran every hour filled the whole list of coming events."""
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    _fix_local_now(monkeypatch, "2026-12-14T12:10:00+01:00")
    assert await async_setup_component(hass, "homeassistant", {})
    automations = [
        {"id": "1", "alias": "Hver time", "triggers": [{"trigger": "time_pattern", "minutes": 5}], "actions": []},
        {"id": "2", "alias": "Aften", "triggers": [{"trigger": "time", "at": "19:00:00"}], "actions": []},
    ]
    assert await async_setup_component(hass, "automation", {"automation": automations})
    entry = MockConfigEntry(domain=DOMAIN, title="Hometable")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/card"})
    card = (await client.receive_json())["result"]
    assert [(e["name"], e["at"][:16]) for e in card["events"]] == [
        ("Hver time", "2026-12-14T13:05"), ("Aften", "2026-12-14T19:00"), ("Aften", "2026-12-15T19:00"),
    ]
    assert len(next(i for i in card["items"] if i["name"] == "Hver time")["spans"]) == 24


async def test_card_script_loads_for_everyone(hass: HomeAssistant) -> None:
    from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL

    await _setup(hass)
    urls = hass.data[DATA_EXTRA_MODULE_URL].urls if hasattr(hass.data[DATA_EXTRA_MODULE_URL], "urls") else hass.data[DATA_EXTRA_MODULE_URL]
    assert any("card-loader.js" in url for url in urls)


async def test_frontend_files_change_address_together(hass: HomeAssistant, hass_client) -> None:
    """Regression: after an upgrade a browser mixed new files with old ones it had kept."""
    from custom_components.hometable import FRONTEND_DIR, _frontend_version

    await _setup(hass)
    module_url = hass.data["frontend_panels"]["hometable"].config["_panel_custom"]["module_url"]
    folder, name = module_url.rsplit("/", 1)
    assert folder.endswith(f"/{_frontend_version()}") and name == "hometable-panel.js"
    client = await hass_client()
    for path in FRONTEND_DIR.glob("*.js"):
        # Imports are relative, so every file is served from the versioned folder.
        for imported in re.findall(r'(?:from|import)\s*\(?"([^"]+)"', path.read_text()):
            if path.name != "lit.js":
                assert imported.startswith("./") and (FRONTEND_DIR / imported).is_file(), imported
        response = await client.get(f"{folder}/{path.name}")
        assert response.status == 200
        assert "max-age" in response.headers["Cache-Control"]


async def test_card_shows_overnight_schedules_as_running(hass: HomeAssistant, hass_ws_client, monkeypatch) -> None:
    """Regression: at 03:00 a 22:00-07:00 schedule was missing from "running now"."""
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    _fix_local_now(monkeypatch, "2026-12-15T03:00:00+01:00")
    assert await async_setup_component(hass, "homeassistant", {})
    model = validate_model(
        {
            "name": "Natlys",
            "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
            "start": {"type": "time", "time": "22:00"},
            "end": {"type": "time", "time": "07:00"},
            "targets": [{"entity_id": "light.gang", "start": {"type": "on", "brightness": 5}, "end": {"type": "off"}}],
        }
    )
    assert await async_setup_component(hass, "automation", {"automation": [to_automation(model, RUNNING_ID)]})
    entry = MockConfigEntry(domain=DOMAIN, title="Hometable")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/card"})
    card = (await client.receive_json())["result"]
    assert [(e["name"], e["until"]) for e in card["running"]] == [("Natlys", "2026-12-15T07:00:00+01:00")]
    tonight = next(e for e in card["events"] if e["phase"] == "start")
    assert tonight["at"] == "2026-12-15T22:00:00+01:00" and tonight["until"] == "2026-12-16T07:00:00+01:00"


async def test_areas_and_devices_get_names_and_take_part_in_conflicts(
    hass: HomeAssistant, hass_ws_client
) -> None:
    """Home Assistant's editor picks areas and devices, not only single entities."""
    from homeassistant.helpers import area_registry as ar
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    await hass.config.async_set_time_zone("Europe/Copenhagen")
    assert await async_setup_component(hass, "homeassistant", {})
    area = ar.async_get(hass).async_create("Stue")
    owner = MockConfigEntry(domain="test")
    owner.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner.entry_id, identifiers={("test", "lampe")}, name="Standerlampe"
    )
    dr.async_get(hass).async_update_device(device.id, area_id=area.id)
    entities = er.async_get(hass)
    lamp = entities.async_get_or_create("light", "test", "1", suggested_object_id="lampe", device_id=device.id)
    entities.async_get_or_create("switch", "test", "2", suggested_object_id="stik", device_id=device.id)

    def at(clock: str, **config) -> dict:
        return {"triggers": [{"trigger": "time", "at": clock}], **config}

    automations = [
        at("22:00:00", id="1", alias="Hele stuen", actions=[
            {"action": "light.turn_off", "target": {"area_id": area.id}}
        ]),
        at("22:00:00", id="2", alias="Kun lampen", actions=[
            {"action": "light.turn_on", "target": {"entity_id": "light.lampe"}}
        ]),
        at("22:00:00", id="3", alias="Enhed", actions=[
            {"device_id": device.id, "domain": "light", "type": "turn_on", "entity_id": lamp.id}
        ]),
        at("22:00:00", id="4", alias="Stikket", actions=[
            {"action": "switch.turn_off", "target": {"entity_id": "switch.stik"}}
        ]),
    ]
    assert await async_setup_component(hass, "automation", {"automation": automations})
    entry = MockConfigEntry(domain=DOMAIN, title="Hometable")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/overview", "days": 1})
    items = {i["name"]: i for i in (await client.receive_json())["result"]["items"]}

    whole = items["Hele stuen"]
    assert whole["actions"] == [{"action": "light.turn_off", "entity_ids": [], "names": ["Stue"]}]
    assert whole["targets"] == ["light.lampe"]  # the plug isn't a light
    assert items["Enhed"]["actions"] == [{"action": "light.turn_on", "entity_ids": ["light.lampe"]}]
    assert {c["name"] for c in whole["conflicts"]} == {"Kun lampen", "Enhed"}
    assert items["Stikket"]["conflicts"] == []


async def test_new_sun_triggers_are_on_the_timeline(hass: HomeAssistant, hass_ws_client) -> None:
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    hass.config.latitude, hass.config.longitude = 55.49, 9.47
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "input_datetime", {"input_datetime": {"dag": {"has_date": True}}})
    offset = {"days": 0, "hours": 0, "minutes": -20, "seconds": 0}
    automations = [
        {"id": "new", "alias": "Ny", "triggers": [{"trigger": "sun.sunset", "options": {"offset": offset}}], "actions": []},
        {"id": "old", "alias": "Gammel", "triggers": [{"trigger": "sun", "event": "sunset", "offset": "-00:20:00"}], "actions": []},
        {"id": "dusk", "alias": "Skumring", "triggers": [{"trigger": "sun.dusk", "options": {"type": "civil"}}], "actions": []},
        {"id": "date", "alias": "Dato", "triggers": [{"trigger": "time", "at": "input_datetime.dag"}], "actions": []},
    ]
    assert await async_setup_component(hass, "automation", {"automation": automations})
    await hass.services.async_call(
        "input_datetime", "set_datetime", {"entity_id": "input_datetime.dag", "date": "2026-12-14"}, blocking=True
    )
    entry = MockConfigEntry(domain=DOMAIN, title="Hometable")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "hometable/overview", "start": "2026-12-14", "days": 1})
    items = {i["id"]: i for i in (await client.receive_json())["result"]["items"]}
    starts = {key: [o["start"] for o in item["occurrences"]] for key, item in items.items()}
    assert starts["new"] == starts["old"] and starts["new"][0].startswith("15:")
    assert starts["dusk"][0].startswith("16:")
    assert starts["date"] == ["00:00"]
