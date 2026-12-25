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

v0.3.1: the Pi power rule additionally gets a startup grace period
plus a persistence debounce. Live evidence 2026-12-24: on the v0.3.0
restart ``binary_sensor.rpi_power_status`` flipped off->on during
startup and emailed a HIGH alert, then recovered — a transient
under-voltage while booting (or a seeding race), not a sustained
problem. Now a Pi power problem must still be present after both the
grace period (10 min from bridge setup) and a 3-minute debounce
before it emails; recovering first cancels the pending alert. A
sustained real under-voltage still alerts, just minutes later.
Door/doorbell rules stay instant.

v0.3.2: aquarium rule defaults repointed to Karl's live entities
(``sensor.aquarium_glowrium_water_temperature``,
``switch.aquariumfilter``,
``binary_sensor.aquarium_fluval_reachable``, verified live
2026-12-24). The old template/package entity ids
(``sensor.aquarium_temperature_2`` etc.) no longer exist in his
registry, so those rules could never fire. Saved options are
not overwritten on upgrade; defaults apply to fresh installs
and entries that never saved these options.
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
        "sensor.aquarium_glowrium_water_temperature", "high", 6 * 3600,
        "Aquarium temperature out of range"),
    RULE_FILTER: (
        "switch.aquariumfilter", "high", 6 * 3600,
        "Aquarium filter problem"),
    RULE_PI_POWER: (
        "binary_sensor.rpi_power_status", "high", 6 * 3600,
        "Raspberry Pi power problem"),
}

DEFAULT_FILTER_REACHABLE_ENTITY = "binary_sensor.aquarium_fluval_reachable"

# v0.3.1 Pi power startup grace + persistence debounce (seconds).
# Grace runs from bridge setup/seed; debounce is how long the bad
# state must persist before alerting. Both must elapse.
STARTUP_GRACE_SECONDS = 10 * 60
PI_POWER_DEBOUNCE_SECONDS = 3 * 60
# Rules whose alerts are debounced instead of instant.
DEBOUNCED_RULES = {RULE_PI_POWER}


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
        # Monotonic time the engine was seeded at bridge setup; None
        # means no startup grace applies (unit tests, long-running).
        self._started_at: float | None = None
        # entity_id -> pending debounced alert details.
        self._pending: dict[str, dict] = {}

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
    def seed(self, states: dict[str, str],
             now: float | None = None) -> None:
        """Record current states at startup without alerting.

        ``now`` (monotonic) starts the v0.3.1 startup grace period
        for debounced rules; omit it to disable the grace.
        """
        if now is not None:
            self._started_at = now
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
            # unavailable/unknown/garbage: ignore; a pending debounced
            # alert cannot be confirmed from an unreadable state.
            self._pending.pop(entity_id, None)
            return None
        was_bad = self._bad.get(entity_id)
        if was_bad is None:
            # First sighting (or first good reading after startup with an
            # unavailable entity): seed silently, never alert.
            old_bad = self._is_bad(rule, entity_id, old_state)
            was_bad = old_bad if old_bad is not None else new_bad
        self._bad[entity_id] = new_bad
        if not new_bad:
            # Recovery cancels any pending debounced alert and re-arms.
            self._pending.pop(entity_id, None)
            return None
        if was_bad:
            return None  # already bad (no repeat spam)
        if rule == RULE_FRONT_DOOR and not nobody_home(people_states):
            return None
        if rule in DEBOUNCED_RULES:
            # v0.3.1: do not email yet. Record a pending alert; the
            # caller schedules a timer for pending_delay() and then
            # calls confirm_pending() with the then-current state.
            self._pending[entity_id] = {
                "rule": rule,
                "since": now,
                "from": old_state,
                "to": new_state,
                "house_name": house_name,
                "timestamp": timestamp,
            }
            return None
        return self._make_alert(rule, entity_id, old_state, new_state,
                                now, house_name, timestamp)

    # -- debounced rules (Pi power) ---------------------------------------
    def has_pending(self, entity_id: str) -> bool:
        return entity_id in self._pending

    def pending_delay(self, entity_id: str, now: float) -> float | None:
        """Seconds until a pending alert may fire, or None if none.

        Both the startup grace (from seed) and the persistence
        debounce (from the bad transition) must have elapsed.
        """
        pending = self._pending.get(entity_id)
        if pending is None:
            return None
        due = pending["since"] + PI_POWER_DEBOUNCE_SECONDS
        if self._started_at is not None:
            due = max(due, self._started_at + STARTUP_GRACE_SECONDS)
        return max(0.0, due - now)

    def confirm_pending(self, entity_id: str, current_state, *,
                        now: float = 0.0,
                        timestamp: str | None = None) -> dict | None:
        """Fire a pending debounced alert if still bad and due.

        Called by the caller's timer. Returns the alert dict, or None
        if the state recovered/went unreadable, the grace/debounce
        has not elapsed yet (pending kept), or cooldown suppresses it.
        """
        pending = self._pending.get(entity_id)
        if pending is None:
            return None
        rule = pending["rule"]
        if self._is_bad(rule, entity_id, current_state) is not True:
            self._pending.pop(entity_id, None)
            return None
        if self.pending_delay(entity_id, now) > 0:
            return None  # not due yet; caller reschedules
        self._pending.pop(entity_id, None)
        return self._make_alert(
            rule, entity_id, pending["from"], current_state, now,
            pending["house_name"], timestamp or pending["timestamp"])

    def _make_alert(self, rule, entity_id, old_state, new_state, now,
                    house_name, timestamp) -> dict | None:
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
