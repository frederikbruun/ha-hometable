"""Parser tests with YAML fixtures in both old and new syntax."""

from datetime import time, timedelta

import pytest
import yaml

from custom_components.hometable.parser import (
    ALL_DAYS,
    describe_condition,
    parse_automation,
    parse_offset,
    parse_time,
)


def p(text: str):
    return parse_automation(yaml.safe_load(text))


def test_fixed_time_new_syntax():
    parsed = p(
        """
        triggers:
          - trigger: time
            at: "06:30:00"
        actions:
          - action: light.turn_on
            target: {entity_id: light.kitchen}
        """
    )
    assert len(parsed.rules) == 1
    rule = parsed.rules[0]
    assert rule.type == "time"
    assert rule.start.at == time(6, 30)
    assert rule.weekdays == ALL_DAYS
    assert parsed.actions == [{"action": "light.turn_on", "entity_ids": ["light.kitchen"]}]
    assert not parsed.conditional


def test_old_syntax_and_list_of_times():
    parsed = p(
        """
        trigger:
          platform: time
          at: ["07:00", "19:15"]
        action:
          service: switch.turn_off
          entity_id: switch.heater
        """
    )
    assert [r.start.at for r in parsed.rules] == [time(7, 0), time(19, 15)]
    assert parsed.actions[0]["entity_ids"] == ["switch.heater"]


def test_time_trigger_weekday_option():
    parsed = p(
        """
        triggers:
          - trigger: time
            at: "08:00"
            weekday: [sat, sun]
        actions: []
        """
    )
    assert parsed.rules[0].weekdays == frozenset({5, 6})


def test_weekday_condition_narrows_all_rules():
    parsed = p(
        """
        triggers:
          - trigger: time
            at: "06:00"
          - trigger: sun
            event: sunset
            offset: "-00:10:00"
        conditions:
          - condition: time
            weekday: [mon, tue, wed, thu, fri]
        actions: []
        """
    )
    assert all(r.weekdays == frozenset(range(5)) for r in parsed.rules)
    assert parsed.rules[1].start.offset == timedelta(minutes=-10)
    assert not parsed.conditional
    assert parsed.conditions == []  # weekdays are shown with the rules instead


def test_nested_and_condition_and_time_window():
    parsed = p(
        """
        triggers:
          - trigger: time_pattern
            minutes: "/30"
        conditions:
          - condition: and
            conditions:
              - condition: time
                after: "22:00"
                before: "06:00"
        actions: []
        """
    )
    assert parsed.windows[0].after == time(22, 0)
    assert parsed.windows[0].before == time(6, 0)
    assert not parsed.conditional
    assert parsed.conditions == [{"type": "time", "after": "22:00", "before": "06:00"}]


def test_state_condition_marks_conditional():
    parsed = p(
        """
        triggers:
          - trigger: time
            at: "07:00"
        conditions:
          - condition: state
            entity_id: person.fred
            state: home
          - "{{ is_state('sun.sun', 'below_horizon') }}"
        actions: []
        """
    )
    assert parsed.conditional
    assert parsed.conditions[0] == {"type": "state", "entity_ids": ["person.fred"], "state": "home"}
    assert parsed.conditions[1] == {"type": "template"}


def test_time_condition_with_entity_is_conditional():
    parsed = p(
        """
        triggers: [{trigger: time, at: "07:00"}]
        conditions:
          - condition: time
            after: input_datetime.wake
        actions: []
        """
    )
    assert parsed.conditional
    assert parsed.windows == []


def test_entity_time_triggers():
    parsed = p(
        """
        triggers:
          - trigger: time
            at: input_datetime.wake_up
          - trigger: time
            at:
              entity_id: sensor.phone_next_alarm
              offset: "-00:05:00"
        actions: []
        """
    )
    assert [r.type for r in parsed.rules] == ["entity", "entity"]
    assert parsed.rules[1].start.offset == timedelta(minutes=-5)


def test_time_pattern_defaults_like_home_assistant():
    parsed = p(
        """
        triggers:
          - trigger: time_pattern
            hours: "/2"
        actions: []
        """
    )
    pattern = parsed.rules[0].pattern
    assert (pattern.hours, pattern.minutes, pattern.seconds) == ("/2", 0, 0)


def test_event_driven_triggers_are_listed():
    parsed = p(
        """
        triggers:
          - trigger: state
            entity_id: binary_sensor.front_door
            to: "on"
          - trigger: homeassistant
            event: start
        actions: []
        """
    )
    assert not parsed.is_timed
    assert parsed.event_triggers[0] == {
        "type": "state",
        "entity_ids": ["binary_sensor.front_door"],
        "to": "on",
    }
    assert parsed.event_triggers[1]["type"] == "homeassistant"


def test_disabled_triggers_and_conditions_are_ignored():
    parsed = p(
        """
        triggers:
          - trigger: time
            at: "05:00"
            enabled: false
          - trigger: time
            at: "06:00"
        conditions:
          - condition: state
            entity_id: input_boolean.x
            state: "on"
            enabled: false
        actions: []
        """
    )
    assert [r.start.at for r in parsed.rules] == [time(6, 0)]
    assert not parsed.conditional


def test_blueprint_style_nested_trigger_lists():
    parsed = parse_automation(
        {"triggers": [[{"trigger": "time", "at": "06:00"}], {"triggers": [{"trigger": "time", "at": "07:00"}]}]}
    )
    assert [r.start.at for r in parsed.rules] == [time(6, 0), time(7, 0)]


def test_actions_inside_choose_and_scene_shorthand():
    parsed = p(
        """
        triggers: [{trigger: time, at: "06:00"}]
        actions:
          - choose:
              - conditions: []
                sequence:
                  - action: cover.open_cover
                    target: {entity_id: [cover.a, cover.b]}
            default:
              - scene: scene.morning
          - if: []
            then:
              - service: climate.set_temperature
                data: {entity_id: climate.office, temperature: 20}
        """
    )
    assert parsed.actions == [
        {"action": "cover.open_cover", "entity_ids": ["cover.a", "cover.b"]},
        {"action": "scene.turn_on", "entity_ids": ["scene.morning"]},
        {"action": "climate.set_temperature", "entity_ids": ["climate.office"]},
    ]


@pytest.mark.parametrize(
    "raw",
    [None, {}, {"triggers": "nonsense"}, {"triggers": [{"trigger": "time", "at": 390}]}],
)
def test_garbage_does_not_crash(raw):
    parsed = parse_automation(raw)
    assert not parsed.rules


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("-00:10:00", timedelta(minutes=-10)),
        ("01:30", timedelta(hours=1, minutes=30)),
        (90, timedelta(seconds=90)),
        ({"minutes": -15}, timedelta(minutes=-15)),
        (None, timedelta(0)),
        ("abc", None),
    ],
)
def test_parse_offset(value, expected):
    assert parse_offset(value) == expected


def test_parse_time_rejects_invalid():
    assert parse_time("25:00") is None
    assert parse_time("7:05") == time(7, 5)


def test_separate_time_conditions_are_all_kept():
    parsed = p(
        """
        triggers: [{trigger: time, at: "07:00"}]
        conditions:
          - condition: time
            after: "08:00"
          - condition: time
            before: "10:00"
        actions: []
        """
    )
    assert [(w.after, w.before) for w in parsed.windows] == [(time(8, 0), None), (None, time(10, 0))]


def test_zero_step_pattern_is_not_a_time_rule():
    parsed = p(
        """
        triggers: [{trigger: time_pattern, minutes: "/0"}]
        actions: []
        """
    )
    assert not parsed.rules


def test_trailing_newline_is_not_a_time():
    assert parse_time("06:30\n") == time(6, 30)  # whitespace is stripped
    parsed = parse_automation({"triggers": [{"trigger": "time", "at": "light.x\n"}]})
    assert not parsed.rules


def test_trigger_id_branches_limit_weekdays():
    """Regression: weekday conditions inside choose branches were ignored."""
    parsed = p(
        """
        triggers:
          - {trigger: time, at: "07:00", id: morning}
          - {trigger: time, at: "22:00", id: night}
        actions:
          - choose:
              - conditions:
                  - {condition: trigger, id: morning}
                  - {condition: time, weekday: [mon, tue, wed, thu, fri]}
                sequence: [{action: light.turn_on, target: {entity_id: light.a}}]
              - conditions:
                  - {condition: trigger, id: night}
                sequence: [{action: light.turn_off, target: {entity_id: light.a}}]
        """
    )
    assert [sorted(r.weekdays) for r in parsed.rules] == [[0, 1, 2, 3, 4], list(range(7))]
    assert not parsed.conditional


def test_other_conditions_in_actions_mark_conditional():
    for actions in (
        "[{condition: state, entity_id: person.fred, state: home}, {action: light.turn_on}]",
        "[{if: [{condition: state, entity_id: sun.sun, state: below_horizon}], then: []}]",
        "[{choose: [{conditions: [{condition: state, entity_id: x.y, state: 'on'}], sequence: []}]}]",
        "[{choose: [{conditions: [{condition: trigger, id: a}, {condition: state, entity_id: x.y, state: 'on'}], sequence: []}]}]",
    ):
        parsed = p(f"triggers: [{{trigger: time, at: '07:00', id: a}}]\nactions: {actions}")
        assert parsed.conditional, actions
        assert {"type": "in_actions"} in parsed.conditions


def test_sun_condition_keeps_offsets():
    described = describe_condition(
        {"condition": "sun", "after": "sunrise", "after_offset": "00:30:00", "before": "sunset"}
    )
    assert described == {
        "type": "sun",
        "after": "sunrise",
        "after_offset": "00:30:00",
        "before": "sunset",
    }


# --- the triggers, conditions and targets Home Assistant's editor makes since 2026


def test_sun_triggers_from_the_current_editor():
    """Regression: "sun.sunset" was listed as an event instead of on the timeline."""
    parsed = p(
        """
        triggers:
          - trigger: sun.sunset
            options: {offset: {days: 0, hours: 0, minutes: -20, seconds: 0}}
          - trigger: sun.sunrise
            options: {offset: {days: 0, hours: 0, minutes: 15, seconds: 0}, offset_type: before}
          - trigger: sun.solar_noon
          - trigger: sun.dawn
            options: {type: nautical}
          - trigger: sun
            options: {event: sunset, offset: "00:30:00"}
        actions: []
        """
    )
    assert [(r.start.event, r.start.offset) for r in parsed.rules] == [
        ("sunset", timedelta(minutes=-20)),
        ("sunrise", timedelta(minutes=-15)),
        ("noon", timedelta(0)),
        ("dawn_nautical", timedelta(0)),
        ("sunset", timedelta(minutes=30)),
    ]
    assert parsed.event_triggers == []


def test_golden_hour_happens_twice_unless_one_is_chosen():
    both = p("triggers: [{trigger: sun.golden_hour_started}]\nactions: []")
    assert [r.start.event for r in both.rules] == [
        "golden_hour_started_morning", "golden_hour_started_evening",
    ]
    one = p("triggers: [{trigger: sun.golden_hour_started, options: {period: evening}}]\nactions: []")
    assert [r.start.event for r in one.rules] == ["golden_hour_started_evening"]


def test_sun_triggers_without_a_time_are_events():
    parsed = p(
        """
        triggers:
          - trigger: sun.elevation_crossed_threshold
          - trigger: sun.midnight_sun_started
        actions: []
        """
    )
    assert parsed.rules == []
    assert [t["type"] for t in parsed.event_triggers] == [
        "sun.elevation_crossed_threshold", "sun.midnight_sun_started",
    ]


def test_newer_triggers_and_conditions_keep_their_target():
    parsed = p(
        """
        triggers:
          - trigger: light.turned_on
            target: {entity_id: light.bed, area_id: bedroom}
            options: {behavior: each}
        conditions:
          - condition: light.is_on
            target: {entity_id: [light.hall]}
        actions: []
        """
    )
    assert parsed.event_triggers == [
        {"type": "light.turned_on", "entity_ids": ["light.bed"], "refs": {"area_id": ["bedroom"]}}
    ]
    assert parsed.conditions == [{"type": "light.is_on", "entity_ids": ["light.hall"]}]


def test_short_form_of_combined_conditions():
    parsed = p(
        """
        triggers: [{trigger: time, at: "07:00"}]
        conditions:
          - and:
              - {condition: time, weekday: [sat, sun]}
          - or:
              - {condition: state, entity_id: person.fred, state: home}
              - {condition: state, entity_id: person.anna, state: home}
        actions: []
        """
    )
    assert parsed.rules[0].weekdays == frozenset({5, 6})
    assert [c["type"] for c in parsed.conditions] == ["or"]


def test_actions_on_areas_devices_and_labels():
    parsed = p(
        """
        triggers: [{trigger: time, at: "22:00"}]
        actions:
          - action: light.turn_off
            target: {area_id: living_room, label_id: [night]}
          - action: light.turn_off
            target: {entity_id: light.hall}
          - action: "{{ my_action }}"
        """
    )
    assert parsed.actions == [
        {
            "action": "light.turn_off",
            "entity_ids": [],
            "refs": {"area_id": ["living_room"], "label_id": ["night"]},
        },
        {"action": "light.turn_off", "entity_ids": ["light.hall"]},
    ]
    assert parsed.entities == ["light.hall"]
    assert parsed.refs == [("light", {"area_id": ["living_room"], "label_id": ["night"]})]


def test_device_actions():
    parsed = p(
        """
        triggers: [{trigger: time, at: "22:00"}]
        actions:
          - {device_id: d1, domain: light, type: turn_off, entity_id: 0123456789abcdef0123456789abcdef}
          - {device_id: d2, domain: cover, type: close, entity_id: cover.bedroom}
          - {device_id: d3, domain: mobile_app, type: notify, message: Goodnight}
          - {condition: device, device_id: d4, domain: light, type: is_on}
        """
    )
    assert parsed.actions == [
        {
            "action": "light.turn_off",
            "entity_ids": [],
            "refs": {"registry_id": ["0123456789abcdef0123456789abcdef"]},
        },
        {"action": "cover.close_cover", "entity_ids": ["cover.bedroom"]},
        {"action": "mobile_app.notify", "entity_ids": [], "refs": {"device_id": ["d3"]}},
    ]
    assert parsed.conditional


def test_several_entities_in_one_text():
    parsed = p(
        """
        trigger: {platform: time, at: "22:00"}
        action:
          service: light.turn_off
          entity_id: light.hall, light.bed
        """
    )
    assert parsed.actions == [{"action": "light.turn_off", "entity_ids": ["light.hall", "light.bed"]}]
