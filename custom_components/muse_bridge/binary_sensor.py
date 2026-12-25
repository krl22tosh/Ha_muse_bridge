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
    _attr_should_poll = False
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

    async def async_added_to_hass(self) -> None:
        # v0.3.2: rewrite state the moment a delivery result lands;
        # without this Connected stayed unknown after restart +
        # successful send until some unrelated rewrite.
        self.async_on_remove(
            self._bridge.register_update_callback(
                self.async_write_ha_state))

    @property
    def is_on(self) -> bool | None:
        bridge = self._bridge
        if not bridge.webhook_url and not bridge.email_ready:
            return None  # unknown: local-only, no outbound road configured
        results = [r for r in (bridge.last_delivery_ok,
                               bridge.last_email_ok) if r is not None]
        if not results:
            return None  # configured but nothing sent yet
        return any(results)

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "webhook_configured": bool(self._bridge.webhook_url),
            "email_configured": self._bridge.email_ready,
            "email_notify_entity": self._bridge.email_notify_entity or None,
            "inbound_webhook_id": self._bridge.webhook_id,
            "watched_entities": self._bridge.watched,
            "people": self._bridge.people,
        }
