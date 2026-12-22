"""Constants for the Hometable integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "hometable"

PANEL_URL_PATH: Final = "hometable"
PANEL_COMPONENT_NAME: Final = "hometable-panel"
PANEL_ICON: Final = "mdi:home-clock-outline"
PANEL_TITLE: Final = "Hometable"
STATIC_URL: Final = "/hometable_static"

# Automations created by the Hometable editor use this id prefix and description.
MANAGED_ID_PREFIX: Final = "hometable_"
MANAGED_DESCRIPTION: Final = "Hometable"
TRIGGER_ID_START: Final = "hometable_start"
TRIGGER_ID_END: Final = "hometable_end"
# Steps between start and end: hometable_step_1, hometable_step_2, ...
TRIGGER_ID_STEP: Final = "hometable_step_{}"
MAX_STEPS: Final = 6

WEEKDAYS: Final = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
SCHEDULE_WEEKDAYS: Final = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)

# Sun events that can be placed on the timeline: the astral function that finds
# them and, for those before sunrise and after sunset, how many degrees below the
# horizon the sun is. The angles are those of Home Assistant's own sun triggers.
SUN_EVENTS: Final[dict[str, tuple[str, float | None]]] = {
    "sunrise": ("sunrise", None),
    "sunset": ("sunset", None),
    "noon": ("noon", None),
    "midnight": ("midnight", None),
    "dawn": ("dawn", 6),
    "dawn_nautical": ("dawn", 12),
    "dawn_astronomical": ("dawn", 18),
    "dusk": ("dusk", 6),
    "dusk_nautical": ("dusk", 12),
    "dusk_astronomical": ("dusk", 18),
    "blue_hour_started_morning": ("dawn", 6),
    "blue_hour_started_evening": ("dusk", 4),
    "blue_hour_ended_morning": ("dawn", 4),
    "blue_hour_ended_evening": ("dusk", 6),
    "golden_hour_started_morning": ("dawn", 4),
    "golden_hour_started_evening": ("dusk", -6),
    "golden_hour_ended_morning": ("dawn", -6),
    "golden_hour_ended_evening": ("dusk", 4),
}

MAX_DAYS: Final = 14
# How far from today the panel may ask for a timeline.
MAX_YEARS_AWAY: Final = 10
# A time_pattern that fires more often than this per day is drawn as a band.
MAX_DOTS_PER_DAY: Final = 48
# Keep the overview payload bounded, whatever the automations contain.
MAX_RULES_PER_ITEM: Final = 100
MAX_OCCURRENCES_PER_ITEM: Final = 1500
MAX_OCCURRENCES_TOTAL: Final = 25000
