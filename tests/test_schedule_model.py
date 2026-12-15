"""Schedule model <-> automation config, including Home Assistant's own validation."""

import copy

import pytest
import voluptuous as vol
from homeassistant.components.automation.config import async_validate_config_item
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.hometable.schedule_model import (
    from_automation,
    is_overnight,
    merge_orders,
    model_rule,
    overnight_over_year,
    points_stay_within_day,
    to_automation,
    validate_model,
)

AID = "hometable_0123456789ab"

EVENING = {
    "name": "Stue aften",
    "days": ["mon", "tue", "wed", "thu", "fri"],
    "start": {"type": "sun", "event": "sunset", "offset": -10},
    "end": {"type": "time", "time": "23:00"},
    "conditions": [{"type": "someone_home"}],
    "targets": [
        {
            "entity_id": "light.stue",
            "start": {"type": "on", "brightness": 50, "rgb": [255, 180, 120]},
            "end": {"type": "off"},
        },
        {"entity_id": "cover.stue", "start": {"type": "close"}, "end": {"type": "open"}},
    ],
}

NIGHT = {
    "name": "Nattevarme",
    "days": ["sat", "sun"],
    "start": {"type": "time", "time": "22:00"},
    "end": {"type": "sun", "event": "sunrise", "offset": 15},
    "conditions": [{"type": "below", "entity_id": "sensor.ude_temp", "value": 16}],
    "targets": [
        {
            "entity_id": "climate.bad",
            "start": {"type": "temperature", "temperature": 22},
            "end": {"type": "temperature", "temperature": 18.5},
        },
        {"entity_id": "scene.godnat", "start": {"type": "activate"}},
    ],
}

SINGLE = {
    "name": "Morgen",
    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    "start": {"type": "time", "time": "06:30"},
    "targets": [{"entity_id": "switch.kaffe", "start": {"type": "on"}}],
}


@pytest.mark.parametrize("raw", [EVENING, NIGHT, SINGLE], ids=["evening", "night", "single"])
def test_roundtrip(raw):
    model = validate_model(copy.deepcopy(raw))
    config = to_automation(model, AID)
    back = from_automation(copy.deepcopy(config))
    assert back is not None
    overnight = back.pop("overnight")
    back.pop("step_shifts")
    assert overnight == is_overnight(model)
    assert back == {**model, "id": AID}


def test_overnight_end_uses_next_weekday():
    model = validate_model(copy.deepcopy(NIGHT))
    config = to_automation(model, AID)
    end_branch = config["actions"][0]["choose"][1]
    assert end_branch["conditions"][1] == {"condition": "time", "weekday": ["mon", "sun"]}


def test_all_days_has_no_weekday_condition():
    config = to_automation(validate_model(copy.deepcopy(SINGLE)), AID)
    assert config["actions"][0]["choose"][0]["conditions"] == [
        {"condition": "trigger", "id": "hometable_start"}
    ]
    assert len(config["triggers"]) == 1


def test_hand_edited_automation_is_not_managed():
    config = to_automation(validate_model(copy.deepcopy(EVENING)), AID)
    config["actions"].append({"action": "notify.notify", "data": {"message": "hi"}})
    assert from_automation(config) is None

    config = to_automation(validate_model(copy.deepcopy(EVENING)), AID)
    config["triggers"][0]["offset"] = "-00:12:00"  # still the shape, just a new value
    assert from_automation(config)["start"]["offset"] == -12

    config = to_automation(validate_model(copy.deepcopy(EVENING)), AID)
    config["mode"] = "single"
    assert from_automation(config) is None


def test_old_syntax_written_back_still_matches():
    config = to_automation(validate_model(copy.deepcopy(SINGLE)), AID)
    old = {
        "id": AID,
        "alias": config["alias"],
        "description": config["description"],
        "mode": "restart",
        "trigger": [{**config["triggers"][0]}],
        "condition": [],
        "action": [
            {
                "choose": [
                    {
                        "conditions": config["actions"][0]["choose"][0]["conditions"],
                        "sequence": [
                            {"service": "switch.turn_on", "target": {"entity_id": "switch.kaffe"}}
                        ],
                    }
                ]
            }
        ],
    }
    old["trigger"][0]["platform"] = old["trigger"][0].pop("trigger")
    assert from_automation(old) is not None


def test_not_managed_id_is_ignored():
    config = to_automation(validate_model(copy.deepcopy(SINGLE)), AID)
    config["id"] = "1700000000000"
    assert from_automation(config) is None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda m: m.update(days=[]), "length"),
        (lambda m: m.update(days=["mon", "mon"]), "duplicate"),
        (lambda m: m["targets"][0].update(entity_id="lock.door"), "unsupported"),
        (lambda m: m["targets"][0].update(start={"type": "open"}), "not possible"),
        (lambda m: m["targets"].append(copy.deepcopy(m["targets"][0])), "only be added once"),
        (lambda m: m.update(end=None), "end actions need an end time"),
        (lambda m: m["start"].update(offset=900), "value must be at most"),
        (lambda m: m.update(name="   "), "length"),
    ],
)
def test_validation_errors(change, message):
    raw = copy.deepcopy(EVENING)
    change(raw)
    with pytest.raises(vol.Invalid) as err:
        validate_model(raw)
    assert message in str(err.value)


def test_brightness_only_for_lights():
    raw = copy.deepcopy(SINGLE)
    raw["targets"][0]["start"] = {"type": "on", "brightness": 40}
    with pytest.raises(vol.Invalid):
        validate_model(raw)


def test_model_rule_is_block_or_point():
    assert model_rule(validate_model(copy.deepcopy(EVENING))).type == "block"
    assert model_rule(validate_model(copy.deepcopy(SINGLE))).type == "time"


@pytest.mark.parametrize(
    "raw",
    [EVENING, NIGHT, SINGLE, {**EVENING, "end_conditions": True}],
    ids=["evening", "night", "single", "end-conditions"],
)
async def test_generated_config_passes_home_assistant_validation(hass: HomeAssistant, raw):
    await async_setup_component(hass, "homeassistant", {})
    config = to_automation(validate_model(copy.deepcopy(raw)), AID)
    validated = await async_validate_config_item(hass, AID, copy.deepcopy(config))
    assert validated is not None
    assert getattr(validated, "validation_status", "ok") in ("ok",) or str(
        validated.validation_status
    ).endswith("OK")


@pytest.mark.parametrize("extra", [{"variables": {"x": 1}}, {"max_exceeded": "silent"}, {"initial_state": False}])
def test_hand_added_keys_make_it_unmanaged(extra):
    config = to_automation(validate_model(copy.deepcopy(SINGLE)), AID)
    config.update(extra)
    assert from_automation(config) is None


def test_trailing_newline_rejected():
    raw = copy.deepcopy(SINGLE)
    raw["start"] = {"type": "time", "time": "06:30\n"}
    with pytest.raises(vol.Invalid):
        validate_model(raw)
    raw = copy.deepcopy(SINGLE)
    raw["id"] = AID + "\n"
    with pytest.raises(vol.Invalid):
        validate_model(raw)


def test_fahrenheit_temperature_is_accepted():
    raw = copy.deepcopy(NIGHT)
    raw["targets"][0]["start"] = {"type": "temperature", "temperature": 70}
    assert validate_model(raw)["targets"][0]["start"]["temperature"] == 70


def test_overnight_over_year():
    model = validate_model(
        {
            **copy.deepcopy(SINGLE),
            "start": {"type": "sun", "event": "sunset", "offset": 60},
            "end": {"type": "time", "time": "22:30"},
            "targets": [{"entity_id": "switch.kaffe", "start": {"type": "on"}, "end": {"type": "off"}}],
        }
    )
    june = lambda point: 21 * 60 + 57  # noqa: E731
    december = lambda point: 15 * 60 + 50  # noqa: E731
    assert overnight_over_year(model, [june, december]) is None
    assert overnight_over_year(model, [december, december]) is False
    assert overnight_over_year(model, [june]) is True


def test_equivalent_time_formats_still_match():
    config = to_automation(validate_model(copy.deepcopy(EVENING)), AID)
    config["triggers"][0]["offset"] = -600  # seconds instead of "-00:10:00"
    config["triggers"][1]["at"] = "23:00"  # without seconds
    assert from_automation(config) is not None


@pytest.mark.parametrize(
    "order",
    [
        [("light.a", "none", "off"), ("light.b", "on", "off")],
        [("light.a", "on", "none"), ("light.b", "none", "off"), ("light.c", "on", "off")],
        [("light.c", "none", "off"), ("light.b", "on", "none"), ("light.a", "none", "off")],
    ],
    ids=["end-only-first", "mixed", "reverse"],
)
def test_roundtrip_keeps_target_order(order):
    """Regression: a target that does nothing at the start used to break the roundtrip."""
    raw = {
        "name": "Rækkefølge",
        "days": ["mon"],
        "start": {"type": "time", "time": "07:00"},
        "end": {"type": "time", "time": "08:00"},
        "targets": [
            {"entity_id": e, "start": {"type": s}, "end": {"type": t}} for e, s, t in order
        ],
    }
    model = validate_model(raw)
    config = to_automation(model, AID)
    back = from_automation(copy.deepcopy(config))
    assert back is not None
    # The order inside the saved automation is exactly what was written. (A target
    # that only acts in one phase has no fixed place relative to the others, so the
    # model order may differ, but it always rebuilds the same automation.)
    back.pop("overnight")
    back.pop("step_shifts")
    assert to_automation(back, AID) == config


def test_merge_orders():
    assert merge_orders(["b"], ["a", "b"]) == ["a", "b"]
    assert merge_orders(["a", "c"], ["b", "c"]) == ["a", "b", "c"]
    assert merge_orders([], ["a"]) == ["a"]


def test_sun_offset_must_stay_within_the_day():
    """Regression: sunset + 2.5 h lands after midnight in June and runs on the wrong weekday."""
    model = validate_model(
        {
            **copy.deepcopy(SINGLE),
            "days": ["fri"],
            "start": {"type": "sun", "event": "sunset", "offset": 150},
            "end": {"type": "time", "time": "06:00"},
            "targets": [{"entity_id": "switch.kaffe", "start": {"type": "on"}, "end": {"type": "off"}}],
        }
    )
    june = lambda point: 21 * 60 + 57  # noqa: E731
    december = lambda point: 15 * 60 + 50  # noqa: E731
    assert points_stay_within_day(model, [december])
    assert not points_stay_within_day(model, [december, june])


def test_start_and_end_cannot_be_the_same():
    raw = copy.deepcopy(SINGLE)
    raw["end"] = {"type": "time", "time": "06:30"}
    raw["targets"][0]["end"] = {"type": "off"}
    with pytest.raises(vol.Invalid) as err:
        validate_model(raw)
    assert "same time" in str(err.value)


def test_default_state_ignores_conditions_by_default():
    model = validate_model(copy.deepcopy(EVENING))
    assert model["end_conditions"] is False
    end_branch = to_automation(model, AID)["actions"][0]["choose"][1]
    assert len(end_branch["conditions"]) == 2  # trigger id and weekdays only


def test_end_conditions_roundtrip():
    model = validate_model({**copy.deepcopy(EVENING), "end_conditions": True})
    config = to_automation(model, AID)
    start_branch, end_branch = config["actions"][0]["choose"]
    assert end_branch["conditions"][2:] == start_branch["conditions"][2:]
    back = from_automation(copy.deepcopy(config))
    assert back is not None
    back.pop("overnight")
    back.pop("step_shifts")
    assert back == {**model, "id": AID}


@pytest.mark.parametrize(
    "raw",
    [
        {**SINGLE, "end_conditions": True},
        {**EVENING, "conditions": [], "end_conditions": True},
    ],
    ids=["no-end", "no-conditions"],
)
def test_end_conditions_needs_an_end_and_conditions(raw):
    assert validate_model(copy.deepcopy(raw))["end_conditions"] is False


def test_end_with_other_conditions_is_not_managed():
    model = validate_model({**copy.deepcopy(EVENING), "end_conditions": True})
    config = to_automation(model, AID)
    config["actions"][0]["choose"][1]["conditions"][2] = {
        "condition": "state",
        "entity_id": "zone.home",
        "state": "0",
    }
    assert from_automation(config) is None


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf", float("nan"), float("inf")])
def test_non_finite_numbers_are_rejected(bad):
    temp = copy.deepcopy(NIGHT)
    temp["targets"][0]["start"]["temperature"] = bad
    with pytest.raises(vol.Invalid):
        validate_model(temp)
    cond = copy.deepcopy(NIGHT)
    cond["conditions"][0]["value"] = bad
    with pytest.raises(vol.Invalid):
        validate_model(cond)


DIMMED = {
    **EVENING,
    "targets": [
        {"entity_id": "light.stue", "start": {"type": "on", "brightness": 100}, "end": {"type": "off"}},
        {"entity_id": "switch.tv", "start": {"type": "none"}, "end": {"type": "none"}},
    ],
    "steps": [
        {"at": {"type": "time", "time": "20:00"}, "actions": {"light.stue": {"type": "on", "brightness": 40}}},
        {"at": {"type": "time", "time": "22:30"}, "actions": {"switch.tv": {"type": "off"}, "light.stue": {"type": "none"}}},
    ],
}


def test_steps_roundtrip_and_shape():
    model = validate_model(copy.deepcopy(DIMMED))
    # "none" actions are dropped, and the order follows the targets.
    assert model["steps"][1]["actions"] == {"switch.tv": {"type": "off"}}
    config = to_automation(model, AID)
    assert [t["id"] for t in config["triggers"]] == [
        "hometable_start", "hometable_step_1", "hometable_step_2", "hometable_end"
    ]
    branches = config["actions"][0]["choose"]
    assert branches[1]["sequence"] == [
        {"action": "light.turn_on", "target": {"entity_id": "light.stue"}, "data": {"brightness_pct": 40}}
    ]
    assert branches[2]["conditions"][0] == {"condition": "trigger", "id": "hometable_step_2"}
    back = from_automation(copy.deepcopy(config))
    assert back is not None
    assert back.pop("overnight") is False and back.pop("step_shifts") == [False, False]
    assert back == {**model, "id": AID}


def test_overnight_step_moves_to_the_next_day():
    night = {
        **copy.deepcopy(DIMMED),
        "start": {"type": "time", "time": "22:00"},
        "end": {"type": "time", "time": "06:00"},
        "steps": [{"at": {"type": "time", "time": "01:00"}, "actions": {"light.stue": {"type": "on", "brightness": 10}}}],
    }
    model = validate_model(night)
    config = to_automation(model, AID)
    step_days = config["actions"][0]["choose"][1]["conditions"][1]["weekday"]
    assert step_days == ["tue", "wed", "thu", "fri", "sat"]  # Mon-Fri evenings, the night after
    back = from_automation(copy.deepcopy(config))
    assert back["step_shifts"] == [True]


@pytest.mark.parametrize(
    "change",
    [
        {"end": None},
        {"start": {"type": "time", "time": "17:00"}, "steps": [{"at": {"type": "time", "time": "23:30"}, "actions": {"light.stue": {"type": "off"}}}]},
        {"steps": [{"at": {"type": "sun", "event": "sunset", "offset": -10}, "actions": {"light.stue": {"type": "off"}}}]},
        {"steps": [{"at": {"type": "time", "time": "20:00"}, "actions": {"light.other": {"type": "off"}}}]},
        {"steps": [{"at": {"type": "time", "time": "20:00"}, "actions": {}}]},
        {"start": {"type": "time", "time": "17:00"}, "steps": [
            {"at": {"type": "time", "time": "21:00"}, "actions": {"light.stue": {"type": "off"}}},
            {"at": {"type": "time", "time": "20:00"}, "actions": {"light.stue": {"type": "on"}}},
        ]},
        {"steps": [{"at": {"type": "time", "time": "20:00"}, "actions": {"switch.tv": {"type": "on", "brightness": 5}}}]},
    ],
    ids=["no-end", "after-end", "at-start", "unknown-device", "does-nothing", "out-of-order", "brightness-on-switch"],
)
def test_invalid_steps(change):
    with pytest.raises(vol.Invalid):
        validate_model({**copy.deepcopy(DIMMED), **change})


def test_hand_edited_step_is_not_managed():
    model = validate_model(copy.deepcopy(DIMMED))
    config = to_automation(model, AID)
    config["actions"][0]["choose"][1]["sequence"][0]["data"]["transition"] = 5
    assert from_automation(config) is None


def test_end_weekdays_edited_by_hand_is_not_managed():
    """Regression: an end moved to other weekdays was read back as an overnight schedule."""
    day = {
        **copy.deepcopy(EVENING),
        "days": ["mon", "wed"],
        "start": {"type": "time", "time": "08:00"},
        "end": {"type": "time", "time": "18:00"},
    }
    config = to_automation(validate_model(day), AID)
    config["actions"][0]["choose"][1]["conditions"][1]["weekday"] = ["tue", "thu"]
    assert from_automation(config) is None


def test_sun_steps_are_left_to_the_save_check():
    """Regression: steps were ordered with 06:00/18:00 sun times, refusing valid ones."""
    tropical = {
        **copy.deepcopy(DIMMED),
        "start": {"type": "time", "time": "06:30"},
        "end": {"type": "time", "time": "09:00"},
        "steps": [{"at": {"type": "sun", "event": "sunrise", "offset": 0}, "actions": {"light.stue": {"type": "off"}}}],
    }
    assert validate_model(tropical)["steps"]


def test_every_day_overnight_schedule_reads_back():
    """Regression for the shift check: with all seven days there are no weekday conditions."""
    model = validate_model(
        {
            **copy.deepcopy(NIGHT),
            "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
            "end": {"type": "time", "time": "06:00"},
        }
    )
    back = from_automation(to_automation(model, AID))
    assert back is not None and back["overnight"] is True
