"""Look up what an automation's areas, devices, floors and labels stand for.

Home Assistant's editor lets you pick an area or a device rather than single
entities. The parser keeps such ids as ``refs``; here they become names to show
and entities to compare schedules by.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr
from homeassistant.helpers import label_registry as lr

try:
    from homeassistant.helpers.target import TargetSelection, async_extract_referenced_entity_ids
except ImportError:  # Older versions: names are still shown, but conflicts only use entities.
    TargetSelection = None

MAX_NAMES = 5


def add_names(hass: HomeAssistant, described: dict[str, Any]) -> None:
    """Replace the refs of an action, trigger or condition with entities and names."""
    refs = described.pop("refs", None)
    if not refs:
        return
    if entities := _registered(hass, refs):
        described["entity_ids"] = [*described.get("entity_ids", []), *entities][:MAX_NAMES]
    lookups = {
        "area_id": ar.async_get(hass).async_get_area,
        "device_id": dr.async_get(hass).async_get,
        "floor_id": fr.async_get(hass).async_get_floor,
        "label_id": lr.async_get(hass).async_get_label,
    }
    names = []
    for key, lookup in lookups.items():
        for ref in refs.get(key, []):
            if (entry := lookup(ref)) is not None:
                names.append(getattr(entry, "name_by_user", None) or entry.name)
    if names:
        described["names"] = [name for name in names if name][:MAX_NAMES]


def _registered(hass: HomeAssistant, refs: dict[str, Any]) -> list[str]:
    """Entity ids for the registry ids that device actions use."""
    registry = er.async_get(hass)
    entries = (registry.async_get(ref) for ref in refs.get("registry_id", []))
    return [entry.entity_id for entry in entries if entry is not None]


def referenced_entities(hass: HomeAssistant, domain: str, refs: dict[str, Any]) -> list[str]:
    """The entities a call to one of the domain's services reaches through its refs."""
    found = set(_registered(hass, refs))
    if TargetSelection is not None:
        selected = async_extract_referenced_entity_ids(
            hass, TargetSelection(refs), expand_group=False
        )
        found |= selected.referenced | selected.indirectly_referenced
    return sorted(
        e for e in found if domain == "homeassistant" or e.split(".", 1)[0] == domain
    )
