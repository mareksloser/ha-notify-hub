"""Testy směrování – běží bez Home Assistantu: python3 -m pytest tests/"""
import importlib.util
import pathlib
import sys
from datetime import datetime, timedelta

import pytest

root = pathlib.Path(__file__).parent.parent
spec = importlib.util.spec_from_file_location("router", root / "custom_components/notify_hub/router.py")
router = importlib.util.module_from_spec(spec)
sys.modules["router"] = router
spec.loader.exec_module(router)
Message, Context, route = router.Message, router.Context, router.route


def cfg():
    return router.normalize_config({
        "recipients": [
            {"id": "marek", "name": "Marek", "person": "person.marek", "devices": [
                {"id": "pixel", "name": "Pixel 9", "target": "notify.mobile_app_pixel_9", "platform": "android"},
                {"id": "watch", "name": "Pixel Watch", "target": "notify.mobile_app_pixel_watch",
                 "min_priority": "high", "quiet": {"start": "22:00", "end": "07:00"}},
                {"id": "pc", "name": "PC", "target": "notify.pc", "when": "entity", "when_entity": "binary_sensor.pc"},
            ]},
            {"id": "stana", "name": "Stáňa", "person": "person.stana", "devices": [
                {"id": "iphone", "name": "iPhone", "target": "notify.mobile_app_stana_iphone", "platform": "ios"},
                {"id": "ipad", "name": "iPad", "target": "notify.ipad", "when": "home"},
            ]},
        ],
        "topics": [
            {"id": "benzin", "name": "Benzín", "priority": "low", "throttle_min": 360},
            {"id": "homelab", "priority": "normal", "routing": {"stana": "never"}},
            {"id": "nvr", "routing": {"marek": "away", "stana": "away"}, "quiet": "drop"},
            {"id": "alarm", "priority": "critical", "quiet": "ignore"},
        ],
    })


def ctx(hour=13, home=("person.marek",), on=(), last=None):
    return Context(
        now=datetime(2026, 11, 30, hour, 0),
        presence=lambda p: p in home,
        entity_on=lambda e: e in on,
        last_sent=last or {},
    )


def summary(decisions):
    return {(d.recipient["id"], d.device["id"] if d.device else None): d.action for d in decisions}


def test_benzin_low_priority():
    s = summary(route(cfg(), Message("x", topic="benzin"), ctx()))
    assert s == {
        ("marek", "pixel"): "send", ("marek", "watch"): "skip", ("marek", "pc"): "skip",
        ("stana", "iphone"): "send", ("stana", "ipad"): "skip",  # Stáňa je pryč
    }


def test_entity_condition():
    s = summary(route(cfg(), Message("x", topic="benzin"), ctx(on=("binary_sensor.pc",))))
    assert s[("marek", "pc")] == "send"


def test_topic_never_and_to_override():
    s = summary(route(cfg(), Message("x", topic="homelab"), ctx()))
    assert s[("stana", None)] == "skip"
    s = summary(route(cfg(), Message("x", topic="homelab", to=["stana"]), ctx()))
    assert ("marek", "pixel") not in s and s[("stana", "iphone")] == "send"


def test_away_topic():
    s = summary(route(cfg(), Message("x", topic="nvr"), ctx()))
    assert s[("marek", None)] == "skip" and s[("stana", "iphone")] == "send"


def test_quiet_hours_defer_and_drop():
    d = route(cfg(), Message("x", topic="homelab", priority="high"), ctx(hour=23))
    watch = next(x for x in d if x.device and x.device["id"] == "watch")
    assert watch.action == "defer" and watch.until == datetime(2026, 12, 1, 7, 0)
    d = route(cfg(), Message("x", topic="nvr", priority="high"), ctx(hour=23, home=()))
    watch = next(x for x in d if x.device and x.device["id"] == "watch")
    assert watch.action == "skip"


def test_critical_bypasses_mute_and_quiet():
    c = cfg()
    c["recipients"][0]["muted"] = True
    d = summary(route(c, Message("x", topic="alarm"), ctx(hour=3)))
    assert d[("marek", "pixel")] == "send" and d[("marek", "watch")] == "send"


def test_mute():
    c = cfg()
    c["recipients"][1]["muted"] = True
    assert summary(route(c, Message("x"), ctx()))[("stana", None)] == "skip"


def test_throttle():
    now = datetime(2026, 11, 30, 13, 0)
    last = {router.throttle_key(Message("x", topic="benzin")): now - timedelta(hours=1)}
    assert set(summary(route(cfg(), Message("x", topic="benzin"), ctx(last=last))).values()) == {"skip"}
    last = {router.throttle_key(Message("x", topic="benzin")): now - timedelta(hours=7)}
    assert "send" in summary(route(cfg(), Message("x", topic="benzin"), ctx(last=last))).values()


def test_unknown_topic_goes_everywhere():
    s = summary(route(cfg(), Message("x", topic="neco"), ctx()))
    assert s[("marek", "pixel")] == "send" and s[("stana", "iphone")] == "send"


@pytest.mark.parametrize("now,expected", [("23:30", True), ("06:59", True), ("07:00", False), ("12:00", False)])
def test_in_quiet(now, expected):
    h, m = map(int, now.split(":"))
    assert router.in_quiet({"start": "22:00", "end": "07:00"}, datetime(2026, 1, 1, h, m)) is expected


def test_normalize_drops_garbage():
    c = router.normalize_config({"recipients": [{"id": "", "name": "x"}, {"id": "a", "name": "A", "devices": [
        {"id": "d", "target": "notify.x", "platform": "evil", "min_priority": "ultra"}]}],
        "topics": [{"id": "t", "routing": {"a": "home", "ghost": "always", }}]})
    assert [r["id"] for r in c["recipients"]] == ["a"]
    dev = c["recipients"][0]["devices"][0]
    assert dev["platform"] == "other" and dev["min_priority"] == "low"
    assert c["topics"][0]["id"] == "obecne" and c["topics"][1]["routing"] == {"a": "home"}
    with pytest.raises(ValueError):
        router.normalize_config({"recipients": [{"id": "a", "name": "A", "devices": [
            {"id": "d", "target": "notify.x", "quiet": {"start": "25:99", "end": "07:00"}}]}]})
