"""Hometable: a Homey-style timeline of automations and schedules."""

from __future__ import annotations

import hashlib
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.automation import EVENT_AUTOMATION_RELOADED
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from . import websocket
from .const import (
    DOMAIN,
    PANEL_COMPONENT_NAME,
    PANEL_ICON,
    PANEL_TITLE,
    PANEL_URL_PATH,
    STATIC_URL,
)
from .overview import async_reset_running, timed_automation_ids
from .pause import PauseManager

FRONTEND_DIR = Path(__file__).parent / "frontend"
PLATFORMS = [Platform.SWITCH]


def _frontend_version() -> str:
    """A name for exactly these frontend files, which changes when any of them does."""
    digest = hashlib.sha256()
    for path in sorted(FRONTEND_DIR.glob("*.js")):
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Register the static files, websocket commands and the sidebar panel."""
    data = hass.data.setdefault(DOMAIN, {})
    # Static routes and websocket commands cannot be unregistered, so they are
    # registered once per Home Assistant run, even if the entry is reloaded.
    if "frontend_url" not in data:
        # The version is in the path, not in a query, because the files import each
        # other: they all change address together, and a browser that has kept some
        # of them for days can never mix files from two versions.
        url = f"{STATIC_URL}/{await hass.async_add_executor_job(_frontend_version)}"
        await hass.http.async_register_static_paths(
            [StaticPathConfig(url, str(FRONTEND_DIR), cache_headers=True)]
        )
        websocket.async_register(hass)
        data["frontend_url"] = url

    manager = PauseManager(
        hass,
        lambda: timed_automation_ids(hass),
        lambda entity_ids: async_reset_running(hass, entity_ids),
    )
    await manager.async_load()
    data["pauses"] = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Pauses are checked when automations have been loaded, so neither a restart nor
    # an edit in the middle of a pause sets anything going by mistake.
    async def _loaded(_event: Event | None = None) -> None:
        await manager.async_reconcile(loaded=True)

    async def _started(_hass: HomeAssistant) -> None:
        data.setdefault("started", dt_util.utcnow())
        entry.async_on_unload(hass.bus.async_listen(EVENT_AUTOMATION_RELOADED, _loaded))
        await _loaded()

    entry.async_on_unload(async_at_started(hass, _started))

    # The dashboard card is for everyone, so it loads for every user.
    frontend.add_extra_js_url(hass, f"{data['frontend_url']}/card-loader.js")

    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_COMPONENT_NAME,
        sidebar_title=PANEL_TITLE,
        sidebar_icon=PANEL_ICON,
        module_url=f"{data['frontend_url']}/hometable-panel.js",
        require_admin=True,
        config={},
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Remove the sidebar panel, the switch and the pause timers."""
    data = hass.data[DOMAIN]
    frontend.async_remove_panel(hass, PANEL_URL_PATH)
    frontend.remove_extra_js_url(hass, f"{data['frontend_url']}/card-loader.js")
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if manager := data.pop("pauses", None):
        if entry.disabled_by is not None:
            # Nobody would switch the paused automations back on while it is disabled.
            await manager.async_suspend()
        else:
            manager.async_unload()
            await manager.async_flush()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Removing Hometable ends its pauses, so nothing is left switched off."""
    manager = PauseManager(hass, list)
    await manager.async_load()
    await manager.async_remove()
