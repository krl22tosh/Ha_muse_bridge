"""Notify entity (layer 2): send alerts to Muse / the glasses."""

from __future__ import annotations

from homeassistant.components.notify import NotifyEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    bridge = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([MuseNotifyEntity(bridge)])


class MuseNotifyEntity(NotifyEntity):
    _attr_icon = "mdi:glasses"

    def __init__(self, bridge) -> None:
        self._bridge = bridge
        self._attr_unique_id = f"{bridge.entry.entry_id}_notify"
        self._attr_name = f"{bridge.house_name} Muse"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, bridge.entry.entry_id)},
            "name": f"Muse Bridge ({bridge.house_name})",
            "manufacturer": "krl22tosh",
            "model": "Muse Bridge",
        }

    async def async_send_message(self, message: str, title: str | None = None,
                                 **kwargs) -> None:
        await self._bridge.async_send_alert(
            title or "Home Assistant", message, source="notify")
