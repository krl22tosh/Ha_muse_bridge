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
