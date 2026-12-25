"""Sensors: house summary + last alert (layer 3 awareness)."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    bridge = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([HouseSummarySensor(bridge), LastAlertSensor(bridge)])


class _BridgeSensor(SensorEntity):
    _attr_should_poll = False

    def __init__(self, bridge, key: str, name: str) -> None:
        self._bridge = bridge
        self._attr_unique_id = f"{bridge.entry.entry_id}_{key}"
        self._attr_name = f"{bridge.house_name} {name}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, bridge.entry.entry_id)},
            "name": f"Muse Bridge ({bridge.house_name})",
            "manufacturer": "krl22tosh",
            "model": "Muse Bridge",
        }

    async def async_added_to_hass(self) -> None:
        @callback
        def _changed(event) -> None:
            entity_id = event.data.get("entity_id")
            if entity_id in self._bridge.watched or entity_id in self._bridge.people:
                self.async_write_ha_state()

        self.async_on_remove(
            self.hass.bus.async_listen(EVENT_STATE_CHANGED, _changed))
        # v0.3.2: Last Muse Alert (and summary) also rewrite when
        # the bridge records a delivery result / new alert.
        self.async_on_remove(
            self._bridge.register_update_callback(
                self.async_write_ha_state))


class HouseSummarySensor(_BridgeSensor):
    """One-sentence house summary; full detail in attributes."""

    _attr_icon = "mdi:home-heart"

    def __init__(self, bridge) -> None:
        super().__init__(bridge, "house_summary", "House Summary")

    @property
    def native_value(self) -> str:
        return self._bridge.house_summary()["sentence"]

    @property
    def extra_state_attributes(self) -> dict:
        summary = self._bridge.house_summary()
        return {
            "people_home": summary["people_home"],
            "people_away": summary["people_away"],
            "lights_on": summary["lights_on"],
            "active": summary["active"],
            "unavailable": summary["unavailable"],
            "inbound_webhook_id": self._bridge.webhook_id,
        }


class LastAlertSensor(_BridgeSensor):
    """Most recent alert sent across the bridge."""

    _attr_icon = "mdi:bell-ring-outline"

    def __init__(self, bridge) -> None:
        super().__init__(bridge, "last_alert", "Last Muse Alert")

    @property
    def native_value(self) -> str | None:
        alert = self._bridge.last_alert
        return alert["message"] if alert else None

    @property
    def extra_state_attributes(self) -> dict:
        return dict(self._bridge.last_alert or {})
