"""Conversation agent (layer 1): Assist/voice questions about the house.

Questions it understands locally ("who's home", "house status", "lights")
are answered from live state. Anything else is forwarded to the bridge
webhook as an ``ask`` payload; if the webhook replies with JSON containing
``speech``/``message``/``text``, that is spoken back.
"""

from __future__ import annotations

from homeassistant.components import conversation
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import intent

from .const import DOMAIN

_HOUSE_WORDS = ("who's home", "whos home", "who is home", "house status",
                "status of the house", "how's the house", "hows the house",
                "lights", "summary")


class MuseBridgeAgent(conversation.AbstractConversationAgent):
    """Answer house questions; forward the rest across the bridge."""

    def __init__(self, bridge) -> None:
        self._bridge = bridge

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


async def async_setup_conversation(hass: HomeAssistant, entry: ConfigEntry,
                                   bridge) -> None:
    conversation.async_set_agent(hass, entry, MuseBridgeAgent(bridge))
    entry.async_on_unload(
        lambda: conversation.async_unset_agent(hass, entry))
