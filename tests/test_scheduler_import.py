"""Tests for reading and converting Scheduler-component schedules."""

from datetime import time, timedelta

import pytest

from custom_components.hometable.scheduler_import import convert, parse_days, parse_point
from custom_components.hometable.schedule_model import validate_model


def _slot(start, stop=None, actions=None, conditions=None, **extra):
    slot = {"start": start, "stop": stop, "conditions": conditions or [], "condition_type": None,
            "track_conditions": False, "actions": actions if actions is not None else [], **extra}
    return slot


def _schedule(timeslots, weekdays=("daily",), **extra):
    return {"schedule_id": "abc123", "weekdays": list(weekdays), "start_date": None, "end_date": None,
            "timeslots": timeslots, "repeat_type": "repeat", "name": "Kaffe", "enabled": True, **extra}


ON = {"service": "switch.turn_on", "entity_id": "switch.kaffe", "service_data": {}}
OFF = {"service": "switch.turn_off", "entity_id": "switch.kaffe", "service_data": {}}


@pytest.mark.parametrize(
    ("text", "kind", "at", "event", "offset"),
    [
        ("07:00", "fixed", time(7, 0), None, timedelta(0)),
        ("07:30:00", "fixed", time(7, 30), None, timedelta(0)),
        ("sunrise+00:30", "sun", None, "sunrise", timedelta(minutes=30)),
        ("sunset-01:00:00", "sun", None, "sunset", timedelta(hours=-1)),
    ],
)
def test_parse_point(text, kind, at, event, offset):
    point = parse_point(text)
    assert (point.kind, point.at, point.event, point.offset) == (kind, at, event, offset)


def test_parse_point_rejects_junk():
    assert parse_point("noon+1") is None
    assert parse_point(None) is None


def test_parse_days():
    assert parse_days(["daily"]) == frozenset(range(7))
    assert parse_days(["workday"]) == frozenset(range(5))
    assert parse_days(["weekend", "mon"]) == frozenset({0, 5, 6})
    assert parse_days([]) == frozenset(range(7))


def test_single_time_becomes_a_schedule_without_end():
    result = convert(_schedule([_slot("06:45", actions=[ON])], weekdays=["mon", "tue"]))
    assert result["problems"] == []
    model = validate_model(result["model"])
    assert model["name"] == "Kaffe"
    assert model["days"] == ["mon", "tue"]
    assert model["start"] == {"type": "time", "time": "06:45"}
    assert model["end"] is None
    assert model["targets"] == [{"entity_id": "switch.kaffe", "start": {"type": "on"}, "end": {"type": "none"}}]


def test_two_slot_day_becomes_schedule_and_default():
    light_on = {"service": "light.turn_on", "entity_id": "light.stue", "service_data": {"brightness": 153}}
    light_off = {"service": "light.turn_off", "entity_id": "light.stue", "service_data": {}}
    result = convert(_schedule([_slot("sunset-00:15", "23:00:00", [light_on]), _slot("23:00:00", "sunset-00:15", [light_off])]))
    assert result["problems"] == []
    model = validate_model(result["model"])
    assert model["start"] == {"type": "sun", "event": "sunset", "offset": -15}
    assert model["end"] == {"type": "time", "time": "23:00"}
    assert model["targets"] == [
        {"entity_id": "light.stue", "start": {"type": "on", "brightness": 60}, "end": {"type": "off"}}
    ]


def test_heating_scheme_starts_with_the_first_slot_of_the_day():
    warm = {"service": "climate.set_temperature", "entity_id": "climate.stue", "service_data": {"temperature": 21}}
    cool = {"service": "climate.set_temperature", "entity_id": "climate.stue", "service_data": {"temperature": 17}}
    result = convert(_schedule([_slot("22:00", "06:00", [cool]), _slot("06:00", "22:00", [warm])]))
    model = validate_model(result["model"])
    # 06-22 is the schedule; 22-06, which runs past midnight, is the default.
    assert (model["start"]["time"], model["end"]["time"]) == ("06:00", "22:00")
    assert model["targets"][0]["start"] == {"type": "temperature", "temperature": 21.0}
    assert model["targets"][0]["end"] == {"type": "temperature", "temperature": 17.0}


def test_approximations_are_reported_but_still_convert():
    cond = {"entity_id": "binary_sensor.home", "attribute": None, "value": "on", "match_type": "is"}
    result = convert(_schedule([_slot("07:00:30", "08:00", [ON], [cond])], weekdays=["workday"]))
    codes = {p["code"] for p in result["problems"]}
    assert codes == {"workday", "seconds", "no_end_action"}
    assert all(p.get("info") for p in result["problems"])
    model = validate_model(result["model"])
    assert model["days"] == ["mon", "tue", "wed", "thu", "fri"]
    assert model["conditions"] == [{"type": "state", "entity_id": "binary_sensor.home", "state": "on"}]


@pytest.mark.parametrize(
    ("schedule", "code"),
    [
        (_schedule([_slot("07:00", actions=[ON])], start_date="2026-12-01"), "dates"),
        (_schedule([_slot("07:00", actions=[ON])], repeat_type="single"), "repeat"),
        (_schedule([_slot("07:00", "08:00", [ON]), _slot("08:30", "09:00", [OFF]), _slot("09:00", "07:00", [ON])]), "slots"),
        (_schedule([_slot("07:00", actions=[{"service": "notify.mobile", "entity_id": None, "service_data": {}}])]), "action"),
        (_schedule([_slot("07:00", actions=[{"service": "light.turn_on", "entity_id": "light.a", "service_data": {"effect": "x"}}])]), "action"),
        (_schedule([_slot("07:00", actions=[ON], conditions=[{"entity_id": "sensor.t", "attribute": None, "value": "5", "match_type": "not"}])]), "condition"),
        (_schedule([_slot("07:00", actions=[])]), "no_actions"),
        (_schedule([]), "no_slots"),
    ],
    ids=["dates", "single", "gap-between-slots", "notify", "extra-data", "not-condition", "no-actions", "no-slots"],
)
def test_what_cannot_be_converted(schedule, code):
    result = convert(schedule)
    assert result["model"] is None
    assert code in {p["code"] for p in result["problems"] if not p.get("info")}


def test_heating_programme_becomes_steps():
    def temp(value):
        return {"service": "climate.set_temperature", "entity_id": "climate.stue", "service_data": {"temperature": value}}

    slots = [_slot("16:00", "07:00", [temp(21)]), _slot("07:00", "08:00", [temp(22)]), _slot("08:00", "16:00", [temp(18)])]
    result = convert(_schedule(slots))
    assert result["problems"] == []
    model = validate_model(result["model"])
    # The day starts with the first slot (07-08); the last (16-07) is the default.
    assert (model["start"]["time"], model["end"]["time"]) == ("07:00", "16:00")
    assert model["targets"] == [
        {"entity_id": "climate.stue", "start": {"type": "temperature", "temperature": 22.0},
         "end": {"type": "temperature", "temperature": 21.0}}
    ]
    assert model["steps"] == [
        {"at": {"type": "time", "time": "08:00"}, "actions": {"climate.stue": {"type": "temperature", "temperature": 18.0}}}
    ]


def test_weekday_programme_keeps_its_weekdays():
    """Regression: the 07:00 'on' of a Mon-Fri programme landed on Tue-Sat."""
    on = {"service": "light.turn_on", "entity_id": "light.stue", "service_data": {}}
    off = {"service": "light.turn_off", "entity_id": "light.stue", "service_data": {}}
    days = ["mon", "tue", "wed", "thu", "fri"]
    result = convert(_schedule([_slot("22:00", "07:00", [off]), _slot("07:00", "22:00", [on])], weekdays=days))
    model = validate_model(result["model"])
    assert (model["start"]["time"], model["end"]["time"], model["days"]) == ("07:00", "22:00", days)
    assert model["targets"][0]["start"] == {"type": "on"} and model["targets"][0]["end"] == {"type": "off"}


@pytest.mark.parametrize("service", ["script.turn_off", "script.toggle", "script.reload"])
def test_script_domain_services_are_not_scripts(service):
    """Regression: script.turn_off became 'activate the script called turn_off'."""
    result = convert(_schedule([_slot("07:00", actions=[{"service": service, "entity_id": "script.wake", "service_data": {}}])]))
    assert result["model"] is None
    assert {p["code"] for p in result["problems"]} >= {"action"}


def test_script_run_as_its_own_service():
    result = convert(_schedule([_slot("07:00", actions=[{"service": "script.wake", "entity_id": None, "service_data": {}}])]))
    assert validate_model(result["model"])["targets"][0] == {"entity_id": "script.wake", "start": {"type": "activate"}, "end": {"type": "none"}}


def test_templates_and_brightness_zero():
    template = {"service": "climate.set_temperature", "entity_id": "climate.a", "service_data": {"temperature": "{{ states('input_number.t') }}"}}
    assert convert(_schedule([_slot("07:00", actions=[template])]))["model"] is None
    dark = {"service": "light.turn_on", "entity_id": "light.a", "service_data": {"brightness": 0}}
    model = validate_model(convert(_schedule([_slot("07:00", actions=[dark])]))["model"])
    assert model["targets"][0]["start"] == {"type": "off"}
