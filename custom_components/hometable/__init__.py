"""Hometable: a Homey-style timeline of automations and schedules."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.start import async_at_started

from . import websocket
from .const import (
    DOMAIN,
    PANEL_COMPONENT_NAME,
    PANEL_ICON,
    PANEL_TITLE,
    PANEL_URL_PATH,
    STATIC_URL,
    VERSION,
)

from .overview import async_reset_running, timed_automation_ids
from .pause import PauseManager

FRONTEND_DIR = Path(__file__).parent / "frontend"
PLATFORMS = [Platform.SWITCH]
CARD_URL = f"{STATIC_URL}/hometable-card.js?v={VERSION}"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Register the static files, websocket commands and the sidebar panel."""
    data = hass.data.setdefault(DOMAIN, {})
    # Static routes and websocket commands cannot be unregistered, so they are
    # registered once per Home Assistant run, even if the entry is reloaded.
    if not data.get("registered"):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(FRONTEND_DIR), cache_headers=False)]
        )
        websocket.async_register(hass)
        data["registered"] = True

    manager = PauseManager(
        hass,
        lambda: timed_automation_ids(hass),
        lambda entity_ids: async_reset_running(hass, entity_ids),
    )
    await manager.async_load()
    data["pauses"] = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Pauses are checked once the automations are loaded, so a restart in the
    # middle of a pause switches nothing back on by mistake.
    async def _started(_hass: HomeAssistant) -> None:
        await manager.async_reconcile()

    entry.async_on_unload(async_at_started(hass, _started))

    # The dashboard card is for everyone, so it loads for every user.
    frontend.add_extra_js_url(hass, CARD_URL)

    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_COMPONENT_NAME,
        sidebar_title=PANEL_TITLE,
        sidebar_icon=PANEL_ICON,
        module_url=f"{STATIC_URL}/hometable-panel.js?v={VERSION}",
        require_admin=True,
        config={},
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Remove the sidebar panel, the switch and the pause timers."""
    frontend.async_remove_panel(hass, PANEL_URL_PATH)
    frontend.remove_extra_js_url(hass, CARD_URL)
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if manager := hass.data.get(DOMAIN, {}).pop("pauses", None):
        manager.async_unload()
        await manager.async_flush()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Removing Hometable ends its pauses, so nothing is left switched off."""
    manager = PauseManager(hass, list)
    await manager.async_load()
    await manager.async_remove()
