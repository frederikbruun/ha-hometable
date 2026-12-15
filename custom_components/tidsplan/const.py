"""Constants for the Tidsplan integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "tidsplan"
VERSION: Final = "0.2.0"

PANEL_URL_PATH: Final = "tidsplan"
PANEL_COMPONENT_NAME: Final = "tidsplan-panel"
PANEL_ICON: Final = "mdi:calendar-clock"
PANEL_TITLE: Final = "Tidsplan"
STATIC_URL: Final = "/tidsplan_static"

# Automations created by the Tidsplan editor use this id prefix and description.
MANAGED_ID_PREFIX: Final = "tidsplan_"
MANAGED_DESCRIPTION: Final = "Tidsplan"
TRIGGER_ID_START: Final = "tidsplan_start"
TRIGGER_ID_END: Final = "tidsplan_end"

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

MAX_DAYS: Final = 14
# A time_pattern that fires more often than this per day is drawn as a band.
MAX_DOTS_PER_DAY: Final = 48
