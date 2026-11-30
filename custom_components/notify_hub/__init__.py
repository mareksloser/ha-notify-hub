"""Notify Hub – jedna notifikační služba, směrování na zařízení řeší panel."""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import voluptuous as vol

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType

from . import websocket
from .const import DOMAIN, PANEL_ELEMENT, PANEL_JS_URL, PANEL_URL_PATH, SERVICE_SEND, VERSION
from .hub import NotifyHub
from .router import DEFAULT_TOPIC, PRIORITIES, Message

PLATFORMS = [Platform.NOTIFY, Platform.SENSOR, Platform.SWITCH]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type NotifyHubConfigEntry = ConfigEntry[NotifyHub]

SEND_SCHEMA = vol.Schema({
    vol.Required("message"): cv.string,
    vol.Optional("title"): cv.string,
    vol.Optional("topic", default=DEFAULT_TOPIC): cv.string,
    vol.Optional("priority"): vol.In(PRIORITIES),
    vol.Optional("to"): vol.All(cv.ensure_list, [cv.string]),
    vol.Optional("tag"): cv.string,
    vol.Optional("data", default={}): dict,
})


def get_hub(hass: HomeAssistant) -> NotifyHub:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError("Notify Hub není nastavený")
    return entries[0].runtime_data


def _source(hass: HomeAssistant, call: ServiceCall) -> str | None:
    """Kdo volá – automatizace/skript, jehož běh má stejný kontext jako volání služby."""
    for domain in ("automation", "script"):
        for st in hass.states.async_all(domain):
            if st.context.id == call.context.id:
                return st.name
    return None


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    await hass.http.async_register_static_paths([
        StaticPathConfig(PANEL_JS_URL, str(Path(__file__).parent / "frontend" / "notify-hub-panel.js"), False)
    ])
    websocket.async_register(hass)

    async def handle_send(call: ServiceCall) -> ServiceResponse:
        hub = get_hub(hass)
        d = call.data
        msg = Message(
            message=d["message"], title=d.get("title"), topic=d["topic"], priority=d.get("priority"),
            to=d.get("to"), tag=d.get("tag"), data=dict(d.get("data") or {}),
        )
        item = await hub.async_send(msg, _source(hass, call))
        return {"id": item["id"], "priority": item["priority"], "rows": item["rows"]}

    hass.services.async_register(
        DOMAIN, SERVICE_SEND, handle_send, schema=SEND_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: NotifyHubConfigEntry) -> bool:
    hub = NotifyHub(hass, entry)
    await hub.async_load()
    entry.runtime_data = hub

    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_ELEMENT,
        sidebar_title="Notify Hub",
        sidebar_icon="mdi:bell-cog",
        module_url=f"{PANEL_JS_URL}?v={VERSION}",
        require_admin=True,
        config={},
    )
    entry.async_on_unload(lambda: frontend.async_remove_panel(hass, PANEL_URL_PATH))
    entry.async_on_unload(async_track_time_interval(hass, hub.async_flush_queue, timedelta(minutes=1)))
    await hub.async_flush_queue()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: NotifyHubConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
