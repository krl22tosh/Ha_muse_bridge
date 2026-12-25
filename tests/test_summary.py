"""Unit tests for the pure summary/payload logic (no HA needed).

Run: python3 -m pytest tests/  (or python3 tests/test_summary.py)
"""

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components" / "muse_bridge")
)

from summary import (  # noqa: E402
    UpdateNotifier,
    alert_payload,
    ask_payload,
    summarize,
)


def test_people_and_lights():
    result = summarize(
        {
            "person.karl": "home",
            "person.tascha": "not_home",
            "light.kitchen": "on",
            "light.bedroom": "off",
            "sensor.aquarium_temp": "78.5",
            "binary_sensor.front_door": "off",
        },
        people=["person.karl", "person.tascha"],
    )
    assert result["people_home"] == ["person.karl"]
    assert result["people_away"] == ["person.tascha"]
    assert result["lights_on"] == ["light.kitchen"]
    assert "Karl is home" in result["sentence"]
    assert "1 light on" in result["sentence"]


def test_nobody_home_and_unavailable():
    result = summarize(
        {"person.karl": "not_home", "light.porch": "unavailable"},
        people=["person.karl"],
    )
    assert result["people_home"] == []
    assert result["unavailable"] == ["light.porch"]
    assert "Nobody tracked is home" in result["sentence"]


def test_no_people_configured():
    result = summarize({"light.kitchen": "on", "switch.pump": "on"})
    assert result["sentence"].startswith("1 light on")
    assert len(result["active"]) == 2


def test_payloads():
    alert = alert_payload("Aquarium", "Temp high", "high", "automation")
    assert alert == {
        "type": "alert", "title": "Aquarium", "message": "Temp high",
        "priority": "high", "source": "automation",
    }
    ask = ask_payload("who's home?", {"sentence": "Karl is home."})
    assert ask["type"] == "ask"
    assert ask["house"]["sentence"] == "Karl is home."


def test_update_notifier_register_notify_unregister():
    # Regression (0.3.2): Connected stayed unknown after restart +
    # successful send because nothing rewrote entity state when the
    # delivery result landed. The bridge now notifies registered
    # entity callbacks on every delivery-result change.
    notifier = UpdateNotifier()
    calls = []
    remove_a = notifier.register(lambda: calls.append("a"))
    notifier.register(lambda: calls.append("b"))
    notifier.notify()
    assert calls == ["a", "b"]
    remove_a()
    remove_a()  # idempotent
    notifier.notify()
    assert calls == ["a", "b", "b"]


def test_update_notifier_isolates_failures():
    notifier = UpdateNotifier()
    calls = []

    def boom():
        raise RuntimeError("entity removed")

    notifier.register(boom)
    notifier.register(lambda: calls.append("ok"))
    notifier.notify()  # must not raise into alert delivery
    assert calls == ["ok"]


if __name__ == "__main__":
    test_people_and_lights()
    test_nobody_home_and_unavailable()
    test_no_people_configured()
    test_payloads()
    print("all summary tests passed")


# --- email road (0.2.0) ---
from summary import (  # noqa: E402
    email_configured,
    email_notify_service_data,
    format_alert_email,
    valid_email,
)


def test_valid_email():
    assert valid_email("someone@muse.ai")
    assert valid_email("  a.b@example.com ")
    assert not valid_email("")
    assert not valid_email(None)
    assert not valid_email("no-at-sign")
    assert not valid_email("a@nodot")
    assert not valid_email("a b@example.com")
    assert not valid_email("a@@example.com")


def test_email_configured():
    assert email_configured("x@muse.ai", "notify.smtp")
    assert not email_configured("", "notify.smtp")
    assert not email_configured("x@muse.ai", "")
    assert not email_configured("x@muse.ai", "light.kitchen")
    assert not email_configured(None, None)


def test_format_alert_email():
    email = format_alert_email(
        "Aquarium", "Tank is 84 degrees.", "high", "aquarium_automation",
        house_name="Home", summary_sentence="Karl is home; 1 light on.",
        timestamp="2026-12-24T13:00:00-08:00")
    assert email["subject"] == "[Muse Bridge][HIGH] Aquarium — Home"
    assert "Tank is 84 degrees." in email["body"]
    assert "Priority: high" in email["body"]
    assert "Source: aquarium_automation" in email["body"]
    assert "2026-12-24T13:00:00-08:00" in email["body"]
    assert "Karl is home; 1 light on." in email["body"]
    assert "one-way" in email["body"]


def test_format_alert_email_defaults():
    email = format_alert_email("", "hi", "bogus-priority")
    assert email["subject"] == "[Muse Bridge][NORMAL] Home Assistant — Home"
    assert "hi" in email["body"]


def test_email_notify_service_data_has_no_target():
    # Regression (0.2.1): the SMTP notify entity service rejects a
    # "target" option in the service data ("not a valid option at
    # 'target'") — the recipient is baked into the notify entity and
    # the entity is selected via the service call target instead.
    data = email_notify_service_data("Subject", "Body")
    assert data == {"title": "Subject", "message": "Body"}
    assert "target" not in data


if __name__ == "__main__":
    test_valid_email()
    test_email_configured()
    test_format_alert_email()
    test_format_alert_email_defaults()
    test_email_notify_service_data_has_no_target()
    test_update_notifier_register_notify_unregister()
    test_update_notifier_isolates_failures()
    print("all email tests passed")
