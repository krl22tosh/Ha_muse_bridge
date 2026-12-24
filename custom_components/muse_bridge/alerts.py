"""Pure email-alert rule logic (no Home Assistant imports, unit-testable).

v0.3.0: bridge-native alert rules. Each rule watches one entity (the
filter rule watches two) and, on a transition into its "bad" state,
produces an alert dict that ``__init__`` sends through the existing
``async_send_alert`` email path. Rules are configured in the options
flow; every rule defaults ON with Karl's entity ids prefilled, and each
can be disabled or repointed there. Existing config entries upgrade
cleanly: missing options fall back to these defaults.

Anti-spam: a rule alerts only on the transition into the bad state
(threshold/range rules re-arm when the value returns to normal), and a
per-rule cooldown caps repeats. ``unavailable``/``unknown`` states never
alert and never crash evaluation.

Startup behavior: states already bad when HA (re)starts do NOT alert.
The engine is seeded with current states via :meth:`AlertEngine.seed`,
which marks them bad silently; the rule re-arms when the value returns
to normal and alerts on the next crossing. So a battery already at 1%
on upgrade day does not email until it recovers and drops again (or the
rule is repointed) — no surprise mail on restart.
"""

from __future__ import annotations

IGNORED_STATES = {"unavailable", "unknown", "", None}

# Rule ids.
RULE_FRONT_DOOR = "front_door"
RULE_DOORBELL = "doorbell"
RULE_BACKDOOR_BATTERY = "backdoor_battery"
RULE_DOORBELL_BATTERY = "doorbell_battery"
RULE_AQUARIUM_TEMP = "aquarium_temp"
RULE_FILTER = "filter"
RULE_PI_POWER = "pi_power"

# Config keys are f"alert_{rule}_enabled" / f"alert_{rule}_entity",
# except the filter rule's second entity and the aquarium range.
CONF_TEMP_MIN = "alert_aquarium_temp_min"
CONF_TEMP_MAX = "alert_aquarium_temp_max"
CONF_FILTER_REACHABLE_ENTITY = "alert_filter_reachable_entity"

DEFAULT_TEMP_MIN = 70.0
DEFAULT_TEMP_MAX = 84.0

# Fixed thresholds (documented in README; entity + enable are options).
BACKDOOR_BATTERY_THRESHOLD = 5.0
DOORBELL_BATTERY_THRESHOLD = 20.0

# rule -> (default entity, priority, cooldown seconds, title)
RULES = {
    RULE_FRONT_DOOR: (
        "binary_sensor.front_door_contact", "high", 5 * 60,
        "Front door opened while nobody is home"),
    RULE_DOORBELL: (
        "binary_sensor.door_bell_doorbell", "high", 5 * 60,
        "Doorbell pressed"),
    RULE_BACKDOOR_BATTERY: (
        "sensor.backdoor_battery", "high", 6 * 3600,
        "Backdoor camera battery critical"),
    RULE_DOORBELL_BATTERY: (
        "sensor.door_bell_battery", "normal", 6 * 3600,
        "Doorbell battery low"),
    RULE_AQUARIUM_TEMP: (
        "sensor.aquarium_temperature_2", "high", 6 * 3600,
        "Aquarium temperature out of range"),
    RULE_FILTER: (
        "switch.aquarium_filter_power", "high", 6 * 3600,
        "Aquarium filter problem"),
    RULE_PI_POWER: (
        "binary_sensor.rpi_power_status", "high", 6 * 3600,
        "Raspberry Pi power problem"),
}

DEFAULT_FILTER_REACHABLE_ENTITY = "binary_sensor.fluval_filter_reachable"


def rule_enabled_key(rule: str) -> str:
    return f"alert_{rule}_enabled"


def rule_entity_key(rule: str) -> str:
    return f"alert_{rule}_entity"


def default_config() -> dict:
    """Default alert-rule options (all rules on, Karl's entities)."""
    config: dict = {}
    for rule, (entity, _priority, _cooldown, _title) in RULES.items():
        config[rule_enabled_key(rule)] = True
        config[rule_entity_key(rule)] = entity
    config[CONF_FILTER_REACHABLE_ENTITY] = DEFAULT_FILTER_REACHABLE_ENTITY
    config[CONF_TEMP_MIN] = DEFAULT_TEMP_MIN
    config[CONF_TEMP_MAX] = DEFAULT_TEMP_MAX
    return config


def nobody_home(people_states) -> bool:
    """True when no tracked person is home.

    ``people_states`` is an iterable of person entity states. An empty
    list means nobody is tracked, so the door rule alerts regardless.
    """
    states = list(people_states or [])
    if not states:
        return True
    return all(state != "home" for state in states)


def _as_float(state) -> float | None:
    try:
        return float(state)
    except (TypeError, ValueError):
        return None


class AlertEngine:
    """Stateful rule evaluator: transitions, re-arming, cooldowns."""

    def __init__(self, config: dict | None = None) -> None:
        merged = default_config()
        for key, value in (config or {}).items():
            if value is not None:
                merged[key] = value
        self.config = merged
        self._bad: dict[str, bool] = {}        # entity_id -> in bad state
        self._last_alert: dict[str, float] = {}  # rule -> monotonic time

    # -- configuration ---------------------------------------------------
    def enabled(self, rule: str) -> bool:
        return bool(self.config.get(rule_enabled_key(rule), True))

    def entity_for(self, rule: str) -> str:
        return str(self.config.get(rule_entity_key(rule)) or "").strip()

    def rule_entities(self) -> dict[str, str]:
        """Map of watched entity_id -> rule id (enabled rules only)."""
        mapping: dict[str, str] = {}
        for rule in RULES:
            if not self.enabled(rule):
                continue
            entity = self.entity_for(rule)
            if entity:
                mapping[entity] = rule
            if rule == RULE_FILTER:
                reachable = str(
                    self.config.get(CONF_FILTER_REACHABLE_ENTITY)
                    or "").strip()
                if reachable:
                    mapping[reachable] = rule
        return mapping

    # -- bad-state predicates ---------------------------------------------
    def _is_bad(self, rule: str, entity_id: str, state) -> bool | None:
        """True/False for bad/normal, None for ignored/unparseable."""
        if state in IGNORED_STATES:
            return None
        if rule in (RULE_FRONT_DOOR, RULE_DOORBELL, RULE_PI_POWER):
            return state == "on"
        if rule == RULE_FILTER:
            # Filter power switch off, or reachable sensor off = bad.
            return state == "off"
        value = _as_float(state)
        if value is None:
            return None
        if rule == RULE_BACKDOOR_BATTERY:
            return value <= BACKDOOR_BATTERY_THRESHOLD
        if rule == RULE_DOORBELL_BATTERY:
            return value <= DOORBELL_BATTERY_THRESHOLD
        if rule == RULE_AQUARIUM_TEMP:
            low = _as_float(self.config.get(CONF_TEMP_MIN)) \
                or DEFAULT_TEMP_MIN
            high = _as_float(self.config.get(CONF_TEMP_MAX)) \
                or DEFAULT_TEMP_MAX
            if low > high:
                low, high = high, low
            return value < low or value > high
        return None

    # -- lifecycle ---------------------------------------------------------
    def seed(self, states: dict[str, str]) -> None:
        """Record current states at startup without alerting."""
        for entity_id, rule in self.rule_entities().items():
            bad = self._is_bad(rule, entity_id, states.get(entity_id))
            if bad is not None:
                self._bad[entity_id] = bad

    def evaluate(self, entity_id: str, old_state, new_state, *,
                 people_states=(), now: float = 0.0,
                 house_name: str = "Home",
                 timestamp: str | None = None) -> dict | None:
        """Evaluate one state change; return an alert dict or None."""
        rule = self.rule_entities().get(entity_id)
        if rule is None:
            return None
        new_bad = self._is_bad(rule, entity_id, new_state)
        if new_bad is None:
            return None  # unavailable/unknown/garbage: ignore entirely
        was_bad = self._bad.get(entity_id)
        if was_bad is None:
            # First sighting (or first good reading after startup with an
            # unavailable entity): seed silently, never alert.
            old_bad = self._is_bad(rule, entity_id, old_state)
            was_bad = old_bad if old_bad is not None else new_bad
        self._bad[entity_id] = new_bad
        if not new_bad or was_bad:
            return None  # normal now, or already bad (no repeat spam)
        if rule == RULE_FRONT_DOOR and not nobody_home(people_states):
            return None
        _entity, priority, cooldown, title = RULES[rule]
        last = self._last_alert.get(rule)
        if last is not None and now - last < cooldown:
            return None
        self._last_alert[rule] = now
        message = (
            f"{title} at {house_name}. {entity_id} changed "
            f"{old_state} -> {new_state}."
        )
        if timestamp:
            message += f" Time: {timestamp}."
        return {
            "rule": rule,
            "title": title,
            "message": message,
            "priority": priority,
            "source": f"alert_rule:{rule}",
            "entity_id": entity_id,
            "from": old_state,
            "to": new_state,
        }
