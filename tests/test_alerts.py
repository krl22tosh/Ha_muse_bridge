"""Unit tests for the pure v0.3.0 alert-rule logic (no HA needed).

Run: python3 -m pytest tests/  (or python3 tests/test_alerts.py)
"""

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components" / "muse_bridge")
)

from alerts import (  # noqa: E402
    PI_POWER_DEBOUNCE_SECONDS,
    STARTUP_GRACE_SECONDS,
    AlertEngine,
    default_config,
    nobody_home,
)

DOOR = "binary_sensor.front_door_contact"
BELL = "binary_sensor.door_bell_doorbell"
BACK_BATT = "sensor.backdoor_battery"
BELL_BATT = "sensor.door_bell_battery"
TEMP = "sensor.aquarium_glowrium_water_temperature"
FILTER = "switch.aquariumfilter"
REACHABLE = "binary_sensor.aquarium_fluval_reachable"
PI = "binary_sensor.rpi_power_status"


def test_defaults_all_on_karls_entities():
    config = default_config()
    assert config["alert_front_door_enabled"] is True
    assert config["alert_front_door_entity"] == DOOR
    assert config["alert_aquarium_temp_entity"] == TEMP
    assert config["alert_filter_entity"] == FILTER
    assert config["alert_filter_reachable_entity"] == REACHABLE
    assert config["alert_aquarium_temp_min"] == 70.0
    assert config["alert_aquarium_temp_max"] == 84.0
    engine = AlertEngine()  # old entry with no alert options at all
    assert set(engine.rule_entities()) == {
        DOOR, BELL, BACK_BATT, BELL_BATT, TEMP, FILTER, REACHABLE, PI}


def test_door_only_when_nobody_home():
    engine = AlertEngine()
    engine.seed({DOOR: "off"})
    assert engine.evaluate(DOOR, "off", "on",
                           people_states=["home", "not_home"],
                           now=0) is None
    engine.evaluate(DOOR, "on", "off", people_states=["home"], now=10)
    alert = engine.evaluate(DOOR, "off", "on",
                            people_states=["not_home", "Tascha work"],
                            now=1000, house_name="Home",
                            timestamp="2026-12-24T15:00:00-08:00")
    assert alert["priority"] == "high"
    assert alert["source"] == "alert_rule:front_door"
    assert DOOR in alert["message"] and "off -> on" in alert["message"]
    assert "Home" in alert["message"]
    assert "2026-12-24T15:00:00-08:00" in alert["message"]


def test_door_no_people_tracked_alerts():
    assert nobody_home([]) is True
    assert nobody_home(["home"]) is False
    engine = AlertEngine()
    engine.seed({DOOR: "off"})
    assert engine.evaluate(DOOR, "off", "on", people_states=[],
                           now=0) is not None


def test_doorbell_and_cooldown():
    engine = AlertEngine()
    engine.seed({BELL: "off"})
    assert engine.evaluate(BELL, "off", "on", now=0) is not None
    engine.evaluate(BELL, "on", "off", now=30)
    # Second press inside the 5-minute cooldown: suppressed.
    assert engine.evaluate(BELL, "off", "on", now=120) is None
    engine.evaluate(BELL, "on", "off", now=200)
    assert engine.evaluate(BELL, "off", "on", now=400) is not None


def test_battery_threshold_crossing_and_rearm():
    engine = AlertEngine()
    engine.seed({BACK_BATT: "24"})
    assert engine.evaluate(BACK_BATT, "24", "6", now=0) is None
    alert = engine.evaluate(BACK_BATT, "6", "5", now=10)
    assert alert is not None and alert["priority"] == "high"
    # Still bad, lower: no repeat.
    assert engine.evaluate(BACK_BATT, "5", "1", now=20) is None
    # Recover (re-arm), drop again inside 6h cooldown: suppressed.
    engine.evaluate(BACK_BATT, "1", "90", now=30)
    assert engine.evaluate(BACK_BATT, "90", "3", now=40) is None
    engine.evaluate(BACK_BATT, "3", "90", now=50)
    assert engine.evaluate(BACK_BATT, "90", "3",
                           now=6 * 3600 + 60) is not None


def test_doorbell_battery_threshold():
    engine = AlertEngine()
    engine.seed({BELL_BATT: "24"})
    assert engine.evaluate(BELL_BATT, "24", "21", now=0) is None
    alert = engine.evaluate(BELL_BATT, "21", "20", now=10)
    assert alert is not None and alert["priority"] == "normal"


def test_aquarium_temp_range_and_custom_bounds():
    engine = AlertEngine()
    engine.seed({TEMP: "76.1"})
    assert engine.evaluate(TEMP, "76.1", "84", now=0) is None
    assert engine.evaluate(TEMP, "84", "84.5", now=10) is not None
    assert engine.evaluate(TEMP, "84.5", "90", now=20) is None
    engine.evaluate(TEMP, "90", "76", now=30)
    assert engine.evaluate(TEMP, "76", "69.9",
                           now=6 * 3600 + 40) is not None
    custom = AlertEngine({"alert_aquarium_temp_min": 74,
                          "alert_aquarium_temp_max": 80})
    custom.seed({TEMP: "76"})
    assert custom.evaluate(TEMP, "76", "81", now=0) is not None


def test_filter_power_and_reachable():
    engine = AlertEngine()
    engine.seed({FILTER: "on", REACHABLE: "on"})
    assert engine.evaluate(FILTER, "on", "off", now=0) is not None
    engine.evaluate(FILTER, "off", "on", now=10)
    # Shared rule cooldown: reachable drop 1h later is suppressed.
    assert engine.evaluate(REACHABLE, "on", "off", now=3600) is None
    engine.evaluate(REACHABLE, "off", "on", now=3700)
    assert engine.evaluate(REACHABLE, "on", "off",
                           now=6 * 3600 + 10) is not None


def test_pi_power_debounced_then_alerts():
    # v0.3.1: Pi power no longer emails instantly; it must persist
    # through the debounce, then confirm_pending fires the alert.
    engine = AlertEngine()
    engine.seed({PI: "off"})
    assert engine.evaluate(PI, "off", "on", now=0) is None
    assert engine.has_pending(PI)
    assert engine.pending_delay(PI, 0) == PI_POWER_DEBOUNCE_SECONDS
    # Too early: no alert, pending kept.
    assert engine.confirm_pending(PI, "on", now=60) is None
    assert engine.has_pending(PI)
    alert = engine.confirm_pending(
        PI, "on", now=PI_POWER_DEBOUNCE_SECONDS + 1)
    assert alert is not None and alert["priority"] == "high"
    assert alert["source"] == "alert_rule:pi_power"
    assert not engine.has_pending(PI)
    assert engine.evaluate(PI, "on", "on", now=400) is None


def test_pi_startup_transient_suppressed():
    # Live 2026-12-24: rpi_power_status flipped on during startup,
    # emailed, then recovered. Grace + debounce must suppress that.
    engine = AlertEngine()
    engine.seed({PI: "off"}, now=0)  # bridge setup at t=0
    assert engine.evaluate(PI, "off", "on", now=120) is None
    # Due time is max(grace end, transition + debounce) = grace end.
    assert engine.pending_delay(PI, 120) == STARTUP_GRACE_SECONDS - 120
    # Recovers during boot: pending cancelled, never alerts.
    assert engine.evaluate(PI, "on", "off", now=300) is None
    assert not engine.has_pending(PI)
    assert engine.confirm_pending(
        PI, "off", now=STARTUP_GRACE_SECONDS + 60) is None


def test_pi_sustained_problem_alerts_after_grace():
    engine = AlertEngine()
    engine.seed({PI: "off"}, now=0)
    assert engine.evaluate(PI, "off", "on", now=60) is None
    # Still bad after grace + debounce: sustained problem alerts.
    alert = engine.confirm_pending(
        PI, "on", now=STARTUP_GRACE_SECONDS + 1)
    assert alert is not None and alert["priority"] == "high"
    # Recovery re-arms; a later post-grace problem debounces again
    # and alerts (subject to the 6h cooldown from the first alert).
    engine.evaluate(PI, "on", "off", now=STARTUP_GRACE_SECONDS + 10)
    later = STARTUP_GRACE_SECONDS + 6 * 3600 + 100
    assert engine.evaluate(PI, "off", "on", now=later) is None
    assert engine.confirm_pending(
        PI, "on", now=later + PI_POWER_DEBOUNCE_SECONDS + 1) is not None


def test_pi_recovery_before_debounce_cancels_post_grace():
    engine = AlertEngine()
    engine.seed({PI: "off"}, now=0)
    t = STARTUP_GRACE_SECONDS + 1000  # long past startup grace
    assert engine.evaluate(PI, "off", "on", now=t) is None
    assert engine.evaluate(PI, "on", "off", now=t + 60) is None
    assert not engine.has_pending(PI)
    assert engine.confirm_pending(
        PI, "off", now=t + PI_POWER_DEBOUNCE_SECONDS + 1) is None
    # Unreadable state also cancels a pending alert.
    assert engine.evaluate(PI, "off", "on", now=t + 500) is None
    assert engine.evaluate(PI, "on", "unavailable", now=t + 560) is None
    assert not engine.has_pending(PI)


def test_startup_already_bad_does_not_alert():
    engine = AlertEngine()
    engine.seed({BACK_BATT: "1", TEMP: "90", FILTER: "off", PI: "on"})
    assert engine.evaluate(BACK_BATT, "1", "1", now=0) is None
    assert engine.evaluate(TEMP, "90", "91", now=0) is None
    assert engine.evaluate(FILTER, "off", "off", now=0) is None
    assert engine.evaluate(PI, "on", "on", now=0) is None
    # After recovery the next crossing alerts normally.
    engine.evaluate(BACK_BATT, "1", "80", now=10)
    assert engine.evaluate(BACK_BATT, "80", "2", now=20) is not None


def test_unavailable_and_garbage_ignored():
    engine = AlertEngine()
    engine.seed({TEMP: "76", DOOR: "off"})
    assert engine.evaluate(TEMP, "76", "unavailable", now=0) is None
    assert engine.evaluate(TEMP, "unavailable", "unknown", now=10) is None
    assert engine.evaluate(TEMP, "unknown", "not-a-number", now=20) is None
    assert engine.evaluate(DOOR, "off", "unavailable",
                           people_states=[], now=30) is None
    # Recovery to normal, then a real crossing still alerts.
    engine.evaluate(TEMP, "not-a-number", "76", now=40)
    assert engine.evaluate(TEMP, "76", "95", now=50) is not None


def test_disabled_and_repointed_rules():
    engine = AlertEngine({
        "alert_doorbell_enabled": False,
        "alert_front_door_entity": "binary_sensor.side_door",
    })
    assert BELL not in engine.rule_entities()
    assert engine.evaluate(BELL, "off", "on", now=0) is None
    engine.seed({"binary_sensor.side_door": "off"})
    assert engine.evaluate("binary_sensor.side_door", "off", "on",
                           people_states=[], now=0) is not None
    assert engine.evaluate(DOOR, "off", "on",
                           people_states=[], now=1000) is None


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("all alert tests passed")
