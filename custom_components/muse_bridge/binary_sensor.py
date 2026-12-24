"""Binary sensor: is the outbound bridge delivering?"""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    bridge = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([BridgeConnectedSensor(bridge)])


class BridgeConnectedSensor(BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_icon = "mdi:bridge"

    def __init__(self, bridge) -> None:
        self._bridge = bridge
        self._attr_unique_id = f"{bridge.entry.entry_id}_connected"
        self._attr_name = f"{bridge.house_name} Muse Bridge Connected"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, bridge.entry.entry_id)},
            "name": f"Muse Bridge ({bridge.house_name})",
            "manufacturer": "krl22tosh",
            "model": "Muse Bridge",
        }

    @property
    def is_on(self) -> bool | None:
        if not self._bridge.webhook_url:
            return None  # unknown: no outbound webhook configured
        return bool(self._bridge.last_delivery_ok)

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "webhook_configured": bool(self._bridge.webhook_url),
            "inbound_webhook_id": self._bridge.webhook_id,
            "watched_entities": self._bridge.watched,
            "people": self._bridge.people,
        }
