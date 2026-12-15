"""The vacation switch: pauses every timed automation until it is switched off."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .pause import PauseManager


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([VacationSwitch(hass.data[DOMAIN]["pauses"], entry.entry_id)])


class VacationSwitch(SwitchEntity):
    """On while the vacation pause is active."""

    _attr_has_entity_name = True
    _attr_translation_key = "vacation"
    _attr_icon = "mdi:beach"
    _attr_should_poll = False

    def __init__(self, manager: PauseManager, entry_id: str) -> None:
        self._manager = manager
        self._attr_unique_id = f"{entry_id}_vacation"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Hometable",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._manager.async_add_listener(self.async_write_ha_state))

    @property
    def is_on(self) -> bool:
        return self._manager.vacation_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._manager.async_set_vacation(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._manager.async_set_vacation(False)
