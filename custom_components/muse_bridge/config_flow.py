"""Config flow for Muse Bridge."""

from __future__ import annotations

import secrets

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .alerts import (
    CONF_FILTER_REACHABLE_ENTITY,
    CONF_TEMP_MAX,
    CONF_TEMP_MIN,
    RULES,
    default_config,
    rule_enabled_key,
    rule_entity_key,
)
from .const import (
    CONF_BRIDGE_TOKEN,
    CONF_EMAIL_NOTIFY_ENTITY,
    CONF_FORWARD_ALERTS,
    CONF_HOUSE_NAME,
    CONF_MUSE_EMAIL,
    CONF_PEOPLE,
    CONF_WATCHED_ENTITIES,
    CONF_WEBHOOK_URL,
    DEFAULT_HOUSE_NAME,
    DOMAIN,
)


_RULE_DOMAINS = {
    "front_door": "binary_sensor",
    "doorbell": "binary_sensor",
    "backdoor_battery": "sensor",
    "doorbell_battery": "sensor",
    "aquarium_temp": "sensor",
    "filter": "switch",
    "pi_power": "binary_sensor",
}


def _entity_selector(domain: str) -> selector.EntitySelector:
    """Entity picker filtered to one domain, nothing else.

    v0.3.1: use the modern ``filter=`` form with the domain as a
    list, and no device_class/integration filter. The legacy
    top-level ``domain=`` string form left Karl's aquarium selectors
    showing "Unknown entity selected" above the stored id in
    Configure on HA 2026.x. That persisted in v0.3.1 because the
    stored ids themselves no longer existed in his registry (dead
    template/package entities); v0.3.2 defaults point at his live
    aquarium entities, which is expected to resolve the display.
    Selector definitions here are plain domain filters, verified
    correct — no device_class/integration filter to exclude them.
    """
    return selector.EntitySelector(selector.EntitySelectorConfig(
        filter=selector.EntityFilterSelectorConfig(domain=[domain])))


def _alert_fields(defaults: dict) -> dict:
    """v0.3.0 email alert rules: per-rule toggle + entity selector.

    Defaults are ON with Karl's entity ids; existing entries without
    these options upgrade cleanly (missing = default).
    """
    merged = {**default_config(), **defaults}
    fields: dict = {}
    for rule in RULES:
        fields[vol.Optional(
            rule_enabled_key(rule),
            default=bool(merged.get(rule_enabled_key(rule), True)))] = \
            selector.BooleanSelector()
        fields[vol.Optional(
            rule_entity_key(rule),
            default=merged.get(rule_entity_key(rule), ""))] = \
            _entity_selector(_RULE_DOMAINS[rule])
    fields[vol.Optional(
        CONF_FILTER_REACHABLE_ENTITY,
        default=merged.get(CONF_FILTER_REACHABLE_ENTITY, ""))] = \
        _entity_selector("binary_sensor")
    for key in (CONF_TEMP_MIN, CONF_TEMP_MAX):
        fields[vol.Optional(key, default=float(merged[key]))] = \
            selector.NumberSelector(selector.NumberSelectorConfig(
                min=32, max=110, step=0.5,
                mode=selector.NumberSelectorMode.BOX,
                unit_of_measurement="\u00b0F"))
    return fields


def _schema(defaults: dict) -> vol.Schema:
    return vol.Schema({
        vol.Required(CONF_HOUSE_NAME,
                     default=defaults.get(CONF_HOUSE_NAME, DEFAULT_HOUSE_NAME)):
            selector.TextSelector(),
        vol.Optional(CONF_WEBHOOK_URL,
                     default=defaults.get(CONF_WEBHOOK_URL, "")):
            selector.TextSelector(selector.TextSelectorConfig(
                type=selector.TextSelectorType.URL)),
        vol.Optional(CONF_BRIDGE_TOKEN,
                     default=defaults.get(CONF_BRIDGE_TOKEN, "")):
            selector.TextSelector(selector.TextSelectorConfig(
                type=selector.TextSelectorType.PASSWORD)),
        vol.Optional(CONF_PEOPLE, default=defaults.get(CONF_PEOPLE, [])):
            selector.EntitySelector(selector.EntitySelectorConfig(
                domain="person", multiple=True)),
        vol.Optional(CONF_WATCHED_ENTITIES,
                     default=defaults.get(CONF_WATCHED_ENTITIES, [])):
            selector.EntitySelector(selector.EntitySelectorConfig(
                multiple=True)),
        vol.Optional(CONF_FORWARD_ALERTS,
                     default=defaults.get(CONF_FORWARD_ALERTS, True)):
            selector.BooleanSelector(),
        # Email road (house -> Muse mailbox). No address is prefilled:
        # each owner's Muse mailbox is their own. Pick the notify entity
        # created by HA's built-in SMTP integration (free); this
        # integration never stores SMTP credentials itself.
        vol.Optional(CONF_MUSE_EMAIL,
                     default=defaults.get(CONF_MUSE_EMAIL, "")):
            selector.TextSelector(selector.TextSelectorConfig(
                type=selector.TextSelectorType.EMAIL)),
        vol.Optional(CONF_EMAIL_NOTIFY_ENTITY,
                     default=defaults.get(CONF_EMAIL_NOTIFY_ENTITY, "")):
            selector.EntitySelector(selector.EntitySelectorConfig(
                domain="notify")),
        **_alert_fields(defaults),
    })


class MuseBridgeConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the initial setup."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        if user_input is not None:
            if not user_input.get(CONF_BRIDGE_TOKEN):
                user_input[CONF_BRIDGE_TOKEN] = secrets.token_urlsafe(24)
            await self.async_set_unique_id(
                f"{DOMAIN}_{user_input[CONF_HOUSE_NAME].strip().lower()}")
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=f"Muse Bridge ({user_input[CONF_HOUSE_NAME]})",
                data=user_input,
            )
        return self.async_show_form(step_id="user", data_schema=_schema({}))

    @staticmethod
    @callback
    def async_get_options_flow(entry):
        return MuseBridgeOptionsFlow(entry)


class MuseBridgeOptionsFlow(config_entries.OptionsFlow):
    """Allow editing bridge settings after setup."""

    def __init__(self, entry) -> None:
        self._entry = entry

    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        defaults = {**self._entry.data, **self._entry.options}
        return self.async_show_form(step_id="init", data_schema=_schema(defaults))
