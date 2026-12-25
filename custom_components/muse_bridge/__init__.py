"""Muse Bridge: connect Home Assistant to Muse (and, through Muse, Meta glasses).

Layers
------
1. Voice/Assist control: a conversation agent answers house questions and
   forwards anything else to the bridge webhook; an inbound webhook lets the
   Muse side ask for a summary or call a service.
2. Alerts: a notify entity + ``send_alert`` service POST alerts to the bridge
   webhook, email them to Muse's mailbox via a chosen HA notify entity
   (built-in SMTP integration; one-way house -> Muse), and fire a
   ``muse_bridge_alert`` event. v0.3.0 adds bridge-native email alert
   rules (door/doorbell/batteries/aquarium/filter/Pi power; see alerts.py).
3. House awareness: watched entities feed a summary sensor and state-change
   forwarding, so Muse can reason about who's home, the aquarium, routines.

There is no public Muse API today, so the "bridge" is an honest, documented
seam: an outbound webhook URL you configure (where alerts/questions go) and
an inbound Home Assistant webhook (where commands come back). See README.
"""

from __future__ import annotations

import logging
import secrets
import time
from datetime import datetime, timezone

import voluptuous as vol
from aiohttp import web

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later

from .const import (
    ATTR_MESSAGE,
    ATTR_PRIORITY,
    ATTR_SOURCE,
    ATTR_TITLE,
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
    EVENT_ALERT,
    EVENT_ASK,
    EVENT_STATE,
    PLATFORMS,
    SERVICE_ASK,
    SERVICE_HOUSE_SUMMARY,
    SERVICE_SEND_ALERT,
)
from .alerts import AlertEngine
from .summary import (
    UpdateNotifier,
    alert_payload,
    ask_payload,
    email_configured,
    email_notify_service_data,
    format_alert_email,
    summarize,
)

_LOGGER = logging.getLogger(__name__)


class MuseBridge:
    """Runtime state for one config entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        data = {**entry.data, **entry.options}
        self.house_name: str = data.get(CONF_HOUSE_NAME, DEFAULT_HOUSE_NAME)
        self.webhook_url: str = (data.get(CONF_WEBHOOK_URL) or "").strip()
        self.token: str = data.get(CONF_BRIDGE_TOKEN) or ""
        self.watched: list[str] = list(data.get(CONF_WATCHED_ENTITIES) or [])
        self.people: list[str] = list(data.get(CONF_PEOPLE) or [])
        self.forward_alerts: bool = bool(data.get(CONF_FORWARD_ALERTS, True))
        # Email road: Muse mailbox + an existing HA notify entity (from
        # the built-in SMTP integration). No SMTP secrets live here.
        self.muse_email: str = (data.get(CONF_MUSE_EMAIL) or "").strip()
        self.email_notify_entity: str = (
            data.get(CONF_EMAIL_NOTIFY_ENTITY) or "").strip()
        self.last_email_ok: bool | None = None
        self.webhook_id = f"{DOMAIN}_{entry.entry_id}"
        self.last_alert: dict | None = None
        # v0.3.0 bridge-native email alert rules (defaults ON; see
        # alerts.py). Missing options in older entries = defaults.
        self.alert_engine = AlertEngine(data)
        self.last_delivery_ok: bool | None = None
        # v0.3.2: entities register here so delivery-result changes
        # rewrite their HA state at once (Connected was stale-
        # unknown after restart + successful send before this).
        self._updates = UpdateNotifier()

    def register_update_callback(self, callback):
        """Register an entity state-write callback; returns remover."""
        return self._updates.register(callback)

    # -- house state -----------------------------------------------------
    def current_states(self) -> dict[str, str]:
        ids = list(dict.fromkeys([*self.watched, *self.people]))
        states: dict[str, str] = {}
        for entity_id in ids:
            state = self.hass.states.get(entity_id)
            states[entity_id] = state.state if state else "unknown"
        return states

    def people_states(self) -> list[str]:
        """States of configured people (bare names resolve to person.*)."""
        states = []
        for person in self.people:
            entity_id = person if "." in person else f"person.{person}"
            state = self.hass.states.get(entity_id)
            if state is not None:
                states.append(state.state)
        return states

    def house_summary(self) -> dict:
        summary = summarize(self.current_states(), self.people)
        summary["house"] = self.house_name
        return summary

    # -- outbound bridge -------------------------------------------------
    async def async_post(self, payload: dict) -> dict | None:
        """POST payload to the configured bridge webhook; return JSON reply."""
        if not self.webhook_url:
            self.last_delivery_ok = None
            self._updates.notify()
            return None
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        session = async_get_clientsession(self.hass)
        try:
            async with session.post(
                self.webhook_url, json=payload, headers=headers,
                timeout=15,
            ) as resp:
                self.last_delivery_ok = resp.status < 400
                self._updates.notify()
                if resp.content_type == "application/json":
                    return await resp.json()
                return {"status": resp.status, "text": await resp.text()}
        except Exception as err:  # noqa: BLE001 - surface, don't crash HA
            self.last_delivery_ok = False
            self._updates.notify()
            _LOGGER.warning("Muse Bridge webhook POST failed: %s", err)
            return {"error": str(err)}

    @property
    def email_ready(self) -> bool:
        return email_configured(self.muse_email, self.email_notify_entity)

    async def async_send_email_alert(self, title: str, message: str,
                                     priority: str = "normal",
                                     source: str = "home_assistant") -> dict:
        """Email one alert to Muse's mailbox via the chosen notify entity.

        Uses HA's standard ``notify.send_message`` entity service, so the
        SMTP credentials stay in HA's built-in SMTP integration — this
        integration stores none. One-way: house -> Muse only.
        """
        if not self.email_ready:
            if self.muse_email or self.email_notify_entity:
                _LOGGER.warning(
                    "Muse Bridge email road half-configured (muse_email=%r, "
                    "notify entity=%r); alert not emailed. Set both in the "
                    "integration options.", self.muse_email,
                    self.email_notify_entity)
            return {"configured": False, "sent": False}
        # Loop guard: never send through our own notify entity.
        own = f"notify.{self.house_name.strip().lower().replace(' ', '_')}_muse"
        if self.email_notify_entity == own:
            _LOGGER.warning(
                "Muse Bridge email notify entity is the bridge's own entity "
                "(%s); pick the SMTP integration's notify entity instead.",
                own)
            self.last_email_ok = False
            self._updates.notify()
            return {"configured": True, "sent": False,
                    "error": "email notify entity is the bridge itself"}
        email = format_alert_email(
            title, message, priority, source, house_name=self.house_name,
            summary_sentence=self.house_summary()["sentence"],
            timestamp=datetime.now(timezone.utc).astimezone().isoformat(
                timespec="seconds"))
        try:
            # No "target" in the service data: the recipient is baked
            # into the SMTP notify entity, and the entity service
            # rejects a target option. Select the entity via the
            # service call target only.
            await self.hass.services.async_call(
                "notify", "send_message",
                email_notify_service_data(email["subject"], email["body"]),
                target={"entity_id": self.email_notify_entity},
                blocking=True)
        except Exception as err:  # noqa: BLE001 - surface, don't crash HA
            self.last_email_ok = False
            self._updates.notify()
            _LOGGER.warning("Muse Bridge email alert failed: %s", err)
            return {"configured": True, "sent": False, "error": str(err)}
        self.last_email_ok = True
        self._updates.notify()
        return {"configured": True, "sent": True, "to": self.muse_email,
                "subject": email["subject"]}

    async def async_send_alert(self, title: str, message: str,
                               priority: str = "normal",
                               source: str = "home_assistant") -> dict:
        payload = alert_payload(title, message, priority, source)
        self.last_alert = payload
        self._updates.notify()
        self.hass.bus.async_fire(EVENT_ALERT, payload)
        reply = await self.async_post(payload)
        email = await self.async_send_email_alert(
            title, message, priority, source)
        webhook_ok = bool(self.webhook_url and self.last_delivery_ok)
        return {"delivered": webhook_ok or bool(email.get("sent")),
                "reply": reply,
                "webhook": {"configured": bool(self.webhook_url),
                            "sent": webhook_ok},
                "email": email}

    async def async_ask(self, message: str) -> dict:
        payload = ask_payload(message, self.house_summary())
        self.hass.bus.async_fire(EVENT_ASK, payload)
        reply = await self.async_post(payload)
        return {"delivered": bool(self.webhook_url and self.last_delivery_ok),
                "reply": reply, "house": payload["house"]}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    bridge = MuseBridge(hass, entry)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = bridge

    # Inbound webhook: the Muse side POSTs {"action": ..., "token": ...}
    webhook.async_register(
        hass, DOMAIN, "Muse Bridge", bridge.webhook_id,
        _make_webhook_handler(bridge),
    )
    entry.async_on_unload(
        lambda: webhook.async_unregister(hass, bridge.webhook_id)
    )

    # Seed alert rules with current states: already-bad states at
    # startup do not email (see alerts.py); rules re-arm on recovery.
    # Passing now= starts the v0.3.1 Pi-power startup grace period.
    bridge.alert_engine.seed({
        entity_id: (state.state if (state := hass.states.get(entity_id))
                    else None)
        for entity_id in bridge.alert_engine.rule_entities()
    }, now=time.monotonic())

    # v0.3.1 debounced rules (Pi power): when evaluate() records a
    # pending alert instead of firing, schedule a timer for when the
    # startup grace + persistence debounce elapse, then confirm with
    # the then-current state. Recovery before then cancels silently.
    _pending_timers: dict[str, object] = {}

    def _schedule_pending(entity_id: str) -> None:
        delay = bridge.alert_engine.pending_delay(
            entity_id, time.monotonic())
        if delay is None:
            return
        cancel = _pending_timers.pop(entity_id, None)
        if cancel is not None:
            cancel()

        @callback
        def _confirm(_now) -> None:
            _pending_timers.pop(entity_id, None)
            state = hass.states.get(entity_id)
            alert = bridge.alert_engine.confirm_pending(
                entity_id, state.state if state else None,
                now=time.monotonic(),
                timestamp=datetime.now(timezone.utc).astimezone()
                .isoformat(timespec="seconds"))
            if alert is not None:
                hass.async_create_task(bridge.async_send_alert(
                    alert["title"], alert["message"],
                    alert["priority"], source=alert["source"]))
            elif bridge.alert_engine.has_pending(entity_id):
                _schedule_pending(entity_id)  # not due yet; reschedule

        _pending_timers[entity_id] = async_call_later(
            hass, delay, _confirm)

    entry.async_on_unload(
        lambda: [cancel() for cancel in _pending_timers.values()])

    # Forward watched-entity state changes (layer 3) as events + webhook,
    # and evaluate v0.3.0 email alert rules on their entities.
    @callback
    def _state_changed(event) -> None:
        entity_id = event.data.get("entity_id")
        new = event.data.get("new_state")
        old = event.data.get("old_state")
        if new is None or (old is not None and old.state == new.state):
            return
        alert = bridge.alert_engine.evaluate(
            entity_id, old.state if old else None, new.state,
            people_states=bridge.people_states(),
            now=time.monotonic(), house_name=bridge.house_name,
            timestamp=datetime.now(timezone.utc).astimezone().isoformat(
                timespec="seconds"))
        if alert is not None:
            hass.async_create_task(bridge.async_send_alert(
                alert["title"], alert["message"], alert["priority"],
                source=alert["source"]))
        elif bridge.alert_engine.has_pending(entity_id):
            _schedule_pending(entity_id)
        if entity_id not in bridge.watched and entity_id not in bridge.people:
            return
        payload = {
            "type": "state",
            "entity_id": entity_id,
            "from": old.state if old else None,
            "to": new.state,
            "house": bridge.house_summary(),
        }
        hass.bus.async_fire(EVENT_STATE, payload)
        if bridge.forward_alerts and bridge.webhook_url:
            hass.async_create_task(bridge.async_post(payload))

    entry.async_on_unload(
        hass.bus.async_listen(EVENT_STATE_CHANGED, _state_changed)
    )

    _register_services(hass)
    entry.async_on_unload(entry.add_update_listener(_options_updated))

    # The conversation agent is exposed as a conversation entity via
    # the conversation platform (see conversation.py); registering an
    # agent without an entity stops working in HA 2026.2.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if not hass.data[DOMAIN]:
            for service in (SERVICE_ASK, SERVICE_SEND_ALERT, SERVICE_HOUSE_SUMMARY):
                hass.services.async_remove(DOMAIN, service)
    return unloaded


def _bridges(hass: HomeAssistant) -> list[MuseBridge]:
    return list(hass.data.get(DOMAIN, {}).values())


def _register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_ASK):
        return

    async def _ask(call: ServiceCall) -> ServiceResponse:
        results = [await b.async_ask(call.data[ATTR_MESSAGE])
                   for b in _bridges(hass)]
        return {"results": results}

    async def _alert(call: ServiceCall) -> ServiceResponse:
        results = [
            await b.async_send_alert(
                call.data.get(ATTR_TITLE, "Home Assistant"),
                call.data[ATTR_MESSAGE],
                call.data.get(ATTR_PRIORITY, "normal"),
                call.data.get(ATTR_SOURCE, "home_assistant"),
            )
            for b in _bridges(hass)
        ]
        return {"results": results}

    async def _summary(call: ServiceCall) -> ServiceResponse:
        return {"houses": [b.house_summary() for b in _bridges(hass)]}

    hass.services.async_register(
        DOMAIN, SERVICE_ASK, _ask,
        schema=vol.Schema({vol.Required(ATTR_MESSAGE): cv.string}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SEND_ALERT, _alert,
        schema=vol.Schema({
            vol.Required(ATTR_MESSAGE): cv.string,
            vol.Optional(ATTR_TITLE): cv.string,
            vol.Optional(ATTR_PRIORITY, default="normal"): vol.In(
                ["low", "normal", "high", "urgent"]),
            vol.Optional(ATTR_SOURCE): cv.string,
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_HOUSE_SUMMARY, _summary,
        schema=vol.Schema({}),
        supports_response=SupportsResponse.ONLY,
    )


def _make_webhook_handler(bridge: MuseBridge):
    async def _handle(hass: HomeAssistant, webhook_id: str,
                      request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return web.json_response({"error": "invalid JSON"}, status=400)
        # Token check: required when one is configured. Keep the webhook URL
        # itself secret too (it contains a random entry id).
        if bridge.token:
            supplied = body.get("token") or request.headers.get(
                "Authorization", "").removeprefix("Bearer ").strip()
            if not secrets.compare_digest(str(supplied), bridge.token):
                return web.json_response({"error": "unauthorized"}, status=401)

        action = body.get("action", "summary")
        if action == "summary":
            return web.json_response(bridge.house_summary())
        if action == "alert":
            result = await bridge.async_send_alert(
                body.get("title", "Muse"), body.get("message", ""),
                body.get("priority", "normal"), source="muse")
            return web.json_response(result)
        if action == "call_service":
            domain = body.get("domain")
            service = body.get("service")
            if not domain or not service:
                return web.json_response(
                    {"error": "domain and service required"}, status=400)
            await hass.services.async_call(
                domain, service, body.get("data") or {}, blocking=True)
            return web.json_response({"ok": True})
        return web.json_response({"error": f"unknown action {action!r}"},
                                 status=400)

    return _handle
