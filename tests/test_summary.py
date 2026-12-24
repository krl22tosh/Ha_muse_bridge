"""Unit tests for the pure summary/payload logic (no HA needed).

Run: python3 -m pytest tests/  (or python3 tests/test_summary.py)
"""

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "custom_components" / "muse_bridge")
)

from summary import alert_payload, ask_payload, summarize  # noqa: E402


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


if __name__ == "__main__":
    test_people_and_lights()
    test_nobody_home_and_unavailable()
    test_no_people_configured()
    test_payloads()
    print("all summary tests passed")
