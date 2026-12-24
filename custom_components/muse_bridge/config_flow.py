"""Config flow for Muse Bridge."""

from __future__ import annotations

import secrets

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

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
