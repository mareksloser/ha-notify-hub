"""Integrační testy proti skutečnému Home Assistantu.

pip install pytest-homeassistant-custom-component && python3 -m pytest tests/
"""
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.notify_hub.const import DOMAIN

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")

CONFIG = {
    "recipients": [
        {"id": "marek", "name": "Marek", "person": "person.marek", "devices": [
            {"id": "pixel", "name": "Pixel 9", "target": "notify.mobile_app_pixel_9", "platform": "android"},
            {"id": "pc", "name": "PC", "target": "notify.pc", "when": "entity", "when_entity": "binary_sensor.pc"},
        ]},
        {"id": "stana", "name": "Stáňa", "person": "person.stana", "devices": [
            {"id": "iphone", "name": "iPhone", "target": "notify.mobile_app_stana_iphone", "platform": "ios"},
        ]},
    ],
    "topics": [{"id": "benzin", "name": "Benzín", "priority": "low", "throttle_min": 360}],
}


@pytest.fixture
async def hub(hass):
    hass.states.async_set("person.marek", "home", {"friendly_name": "Marek"})
    hass.states.async_set("person.stana", "not_home", {"friendly_name": "Stáňa"})
    entry = MockConfigEntry(domain=DOMAIN, title="Notify Hub", unique_id=DOMAIN)
    entry.add_to_hass(hass)
    # panel potřebuje balík home-assistant-frontend – v testech jen ověříme, že se registruje
    with patch("homeassistant.components.panel_custom.async_register_panel") as reg:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert reg.call_args.kwargs["frontend_url_path"] == "notify-hub"
    return entry.runtime_data


async def test_initial_config_from_persons(hass, hub):
    assert [r["id"] for r in hub.config["recipients"]] == ["marek", "stana"]
    assert hass.states.get("notify.domov") is not None
    assert hass.states.get("switch.notify_hub_ztlumit_marek").state == "off"


async def test_send_routes_and_translates_priority(hass, hub):
    pixel = async_mock_service(hass, "notify", "mobile_app_pixel_9")
    iphone = async_mock_service(hass, "notify", "mobile_app_stana_iphone")
    pc = async_mock_service(hass, "notify", "pc")
    await hub.async_set_config(CONFIG)
    await hass.async_block_till_done()

    resp = await hass.services.async_call(
        DOMAIN, "send", {"topic": "benzin", "title": "Benzín zlevnil", "message": "41,90 Kč", "tag": "benzin"},
        blocking=True, return_response=True,
    )
    assert [r["status"] for r in resp["rows"]] == ["sent", "skipped", "sent"]
    assert pixel[0].data["data"] == {"channel": "Notify Hub – nízká", "importance": "low", "tag": "benzin"}
    assert iphone[0].data["data"]["push"]["interruption-level"] == "passive"
    assert not pc

    # omezení četnosti: stejné téma + tag do 6 h znovu neodejde
    resp = await hass.services.async_call(
        DOMAIN, "send", {"topic": "benzin", "message": "x", "tag": "benzin"}, blocking=True, return_response=True
    )
    assert {r["status"] for r in resp["rows"]} == {"skipped"} and len(pixel) == 1

    assert hass.states.get("sensor.notify_hub_posledni_zprava").attributes["topic"] == "benzin"


async def test_mute_switch_and_critical(hass, hub):
    pixel = async_mock_service(hass, "notify", "mobile_app_pixel_9")
    async_mock_service(hass, "notify", "mobile_app_stana_iphone")
    await hub.async_set_config(CONFIG)
    await hass.async_block_till_done()
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.notify_hub_ztlumit_marek"}, blocking=True)
    assert hub.recipient("marek")["muted"]

    await hass.services.async_call(DOMAIN, "send", {"message": "běžná"}, blocking=True)
    assert not pixel
    await hass.services.async_call(DOMAIN, "send", {"message": "požár", "priority": "critical"}, blocking=True)
    assert pixel[0].data["data"]["channel"] == "alarm_stream"


async def test_notify_entity(hass, hub):
    pixel = async_mock_service(hass, "notify", "mobile_app_pixel_9")
    await hub.async_set_config(CONFIG)
    await hass.async_block_till_done()
    await hass.services.async_call(
        "notify", "send_message", {"entity_id": "notify.domov", "message": "ahoj", "title": "T"}, blocking=True
    )
    assert pixel[0].data["message"] == "ahoj"


async def test_failed_device_does_not_block_others(hass, hub):
    iphone = async_mock_service(hass, "notify", "mobile_app_stana_iphone")
    await hub.async_set_config(CONFIG)  # notify.mobile_app_pixel_9 neexistuje
    hass.states.async_set("person.stana", "home")
    resp = await hass.services.async_call(DOMAIN, "send", {"message": "x"}, blocking=True, return_response=True)
    assert resp["rows"][0]["status"] == "error" and resp["rows"][2]["status"] == "sent" and iphone


async def test_websocket(hass, hub, hass_ws_client):
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "notify_hub/config/save", "config": CONFIG})
    res = await ws.receive_json()
    assert res["success"] and res["result"]["config"]["topics"][0]["id"] == "obecne"
    await ws.send_json({"id": 2, "type": "notify_hub/config/save", "config": {"recipients": [
        {"id": "a", "name": "A", "devices": [{"id": "d", "target": "notify.x", "quiet": {"start": "99:00", "end": "1:00"}}]}]}})
    res = await ws.receive_json()
    assert not res["success"]
    await ws.send_json({"id": 3, "type": "notify_hub/history"})
    res = await ws.receive_json()
    assert res["success"] and res["result"]["history"] == []
