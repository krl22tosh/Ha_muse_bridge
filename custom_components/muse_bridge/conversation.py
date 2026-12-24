"""Conversation agent (layer 1): Assist/voice questions about the house.

Exposed as a conversation entity (the conversation platform), as HA
requires from 2026.2 — registering an agent without an entity no
longer works. Questions it understands locally ("who's home", "house
status", "lights") are answered from live state. Anything else is
forwarded to the bridge webhook as an ``ask`` payload; if the webhook
replies with JSON containing ``speech``/``message``/``text``, that is
spoken back.
"""

from __future__ import annotations

from homeassistant.components import conversation
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import intent
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN

_HOUSE_WORDS = ("who's home", "whos home", "who is home", "house status",
                "status of the house", "how's the house", "hows the house",
                "lights", "summary")


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Muse Bridge conversation entity."""
    bridge = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([MuseBridgeConversationEntity(entry, bridge)])


class MuseBridgeConversationEntity(conversation.ConversationEntity):
    """Answer house questions; forward the rest across the bridge."""

    _attr_name = "Muse Bridge"
    _attr_has_entity_name = True

    def __init__(self, entry: ConfigEntry, bridge) -> None:
        self._bridge = bridge
        self._attr_unique_id = f"{entry.entry_id}_conversation"

    @property
    def supported_languages(self) -> list[str]:
        return ["en"]

    async def async_process(
        self, user_input: conversation.ConversationInput
    ) -> conversation.ConversationResult:
        text = (user_input.text or "").strip()
        lowered = text.lower()
        if any(word in lowered for word in _HOUSE_WORDS):
            speech = self._bridge.house_summary()["sentence"]
        else:
            result = await self._bridge.async_ask(text)
            reply = result.get("reply") or {}
            speech = (
                reply.get("speech") or reply.get("message")
                or reply.get("text")
                if isinstance(reply, dict) else None
            ) or (
                "I passed that to Muse across the bridge."
                if result.get("delivered")
                else "No bridge webhook is configured yet, so I can't reach "
                     "Muse. I can still answer house questions like "
                     "'who's home?'."
            )
        response = intent.IntentResponse(language=user_input.language)
        response.async_set_speech(speech)
        return conversation.ConversationResult(
            response=response, conversation_id=user_input.conversation_id)
