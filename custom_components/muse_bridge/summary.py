"""Pure house-summary logic (no Home Assistant imports, unit-testable)."""

from __future__ import annotations

ON_STATES = {"on", "home", "open", "playing", "active", "detected"}
OFF_STATES = {"off", "not_home", "closed", "idle", "clear", "unavailable", "unknown"}


def summarize(states: dict[str, str], people: list[str] | None = None) -> dict:
    """Summarize a {entity_id: state} mapping into counts and a sentence.

    ``people`` is an optional list of person.* entity ids whose home/away
    state is reported separately from the generic on/off counts.
    """
    people = people or []
    home = [p for p in people if states.get(p) == "home"]
    away = [p for p in people if p in states and states.get(p) != "home"]
    lights_on = [
        e for e, s in states.items() if e.startswith("light.") and s == "on"
    ]
    on = [e for e, s in states.items() if s in ON_STATES and e not in people]
    unavailable = [e for e, s in states.items() if s in ("unavailable", "unknown")]

    parts: list[str] = []
    if people:
        if home:
            names = ", ".join(_pretty(p) for p in home)
            parts.append(f"{names} {'is' if len(home) == 1 else 'are'} home")
        else:
            parts.append("nobody tracked is home")
    parts.append(f"{len(lights_on)} light{'s' if len(lights_on) != 1 else ''} on")
    parts.append(f"{len(on)} watched thing{'s' if len(on) != 1 else ''} active")
    if unavailable:
        parts.append(f"{len(unavailable)} unavailable")
    sentence = "; ".join(parts).capitalize() + "."

    return {
        "people_home": home,
        "people_away": away,
        "lights_on": lights_on,
        "active": on,
        "unavailable": unavailable,
        "sentence": sentence,
    }


def _pretty(entity_id: str) -> str:
    name = entity_id.split(".", 1)[-1].replace("_", " ").strip()
    return name.title() if name else entity_id


def alert_payload(title: str, message: str, priority: str = "normal",
                  source: str = "home_assistant") -> dict:
    """Build the JSON payload POSTed to the bridge webhook for an alert."""
    return {
        "type": "alert",
        "title": title,
        "message": message,
        "priority": priority,
        "source": source,
    }


def ask_payload(message: str, summary: dict | None = None) -> dict:
    """Build the JSON payload POSTed to the bridge webhook for a question."""
    payload: dict = {"type": "ask", "message": message}
    if summary is not None:
        payload["house"] = summary
    return payload


PRIORITY_LABELS = {
    "low": "LOW",
    "normal": "NORMAL",
    "high": "HIGH",
    "urgent": "URGENT",
}


def valid_email(address: str | None) -> bool:
    """Cheap sanity check (one @, dotted domain, no spaces)."""
    if not address or not isinstance(address, str):
        return False
    address = address.strip()
    if not address or " " in address or address.count("@") != 1:
        return False
    local, _, domain = address.partition("@")
    return bool(local) and "." in domain and not domain.startswith(".") \
        and not domain.endswith(".")


def email_configured(muse_email: str | None,
                     notify_entity: str | None) -> bool:
    """Email road is on only with a valid Muse address + a notify entity."""
    return valid_email(muse_email) and bool(
        notify_entity and str(notify_entity).strip().startswith("notify."))


def format_alert_email(title: str, message: str, priority: str = "normal",
                       source: str = "home_assistant",
                       house_name: str = "Home",
                       summary_sentence: str | None = None,
                       timestamp: str | None = None) -> dict:
    """Build the structured subject/body emailed to Muse's mailbox.

    Pure function (no HA imports) so it is unit-testable. The subject is
    machine-scannable: ``[Muse Bridge][HIGH] Aquarium — Home``.
    """
    label = PRIORITY_LABELS.get(str(priority).lower(), "NORMAL")
    clean_title = (title or "Home Assistant").strip() or "Home Assistant"
    subject = f"[Muse Bridge][{label}] {clean_title} — {house_name}"
    lines = [
        f"House alert from {house_name} (via Home Assistant Muse Bridge).",
        "",
        f"Title: {clean_title}",
        f"Priority: {label.lower()}",
        f"Source: {source or 'home_assistant'}",
    ]
    if timestamp:
        lines.append(f"Time: {timestamp}")
    lines += ["", "Message:", (message or "").strip(), ""]
    if summary_sentence:
        lines += ["House summary at send time:", summary_sentence, ""]
    lines.append(
        "Muse: please relay this to the owner (glasses/chat) if it needs "
        "attention. This email road is one-way (house -> Muse); it cannot "
        "control the house.")
    return {"subject": subject, "body": "\n".join(lines)}


def email_notify_service_data(subject: str, body: str) -> dict:
    """Service data for ``notify.send_message`` on the email notify entity.

    The recipient is already baked into the SMTP integration's notify
    entity, so the data must NOT carry a ``target`` option: the entity
    service rejects it ("not a valid option at 'target'"). The entity is
    selected via the service call's entity target instead.
    """
    return {"title": subject, "message": body}


class UpdateNotifier:
    """Tiny callback registry (pure, unit-testable).

    The bridge fires this whenever delivery state changes
    (``last_delivery_ok`` / ``last_email_ok`` / ``last_alert``) so the
    Connected binary sensor and Last Muse Alert sensor rewrite their
    HA state immediately. Before v0.3.2 nothing triggered that write:
    after a restart Connected stayed ``unknown`` even after a
    successful email, flipping on only after a later restart.
    """

    def __init__(self) -> None:
        self._callbacks: list = []

    def register(self, callback):
        """Add a callback; returns an unregister callable."""
        self._callbacks.append(callback)

        def _unregister() -> None:
            if callback in self._callbacks:
                self._callbacks.remove(callback)

        return _unregister

    def notify(self) -> None:
        """Call every registered callback; one failure breaks none."""
        for callback in list(self._callbacks):
            try:
                callback()
            except Exception:  # noqa: BLE001 - entity write must not
                pass           # break alert delivery
