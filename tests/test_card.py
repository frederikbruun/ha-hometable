"""Tests for the card's time handling."""

from homeassistant.core import HomeAssistant

from custom_components.hometable.card import _at


async def test_card_times_are_wall_clock_on_dst_days(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/Copenhagen")
    # Regression: minutes were added as elapsed time, so 07:00 became 08:00 or 06:00.
    assert _at("2027-03-28", 7 * 60).isoformat() == "2027-03-28T07:00:00+02:00"
    assert _at("2026-10-25", 7 * 60).isoformat() == "2026-10-25T07:00:00+01:00"
    assert _at("2026-12-15", 24 * 60).isoformat() == "2026-12-16T00:00:00+01:00"
