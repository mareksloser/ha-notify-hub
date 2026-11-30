"""WebSocket API pro panel (jen admin)."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError


def _hub(hass: HomeAssistant):
    from . import get_hub  # noqa: PLC0415 – kruhový import

    return get_hub(hass)


@callback
def async_register(hass: HomeAssistant) -> None:
    for cmd in (ws_get, ws_save, ws_history, ws_test, ws_send):
        websocket_api.async_register_command(hass, cmd)


def _wrap(connection, msg, fn) -> bool:
    try:
        return fn()
    except ServiceValidationError as err:
        connection.send_error(msg["id"], "not_setup", str(err))
    except (ValueError, KeyError, TypeError) as err:
        connection.send_error(msg["id"], "invalid", str(err))
    return False


@websocket_api.websocket_command({vol.Required("type"): "notify_hub/config/get"})
@websocket_api.require_admin
@callback
def ws_get(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    def run():
        hub = _hub(hass)
        connection.send_result(msg["id"], {"config": hub.config, "queue": len(hub.queue)})
    _wrap(connection, msg, run)


@websocket_api.websocket_command({vol.Required("type"): "notify_hub/config/save", vol.Required("config"): dict})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        hub = _hub(hass)
        await hub.async_set_config(msg["config"])
    except ServiceValidationError as err:
        connection.send_error(msg["id"], "not_setup", str(err))
        return
    except (ValueError, KeyError, TypeError) as err:
        connection.send_error(msg["id"], "invalid", f"Neplatná konfigurace: {err}")
        return
    connection.send_result(msg["id"], {"config": hub.config})


@websocket_api.websocket_command({vol.Required("type"): "notify_hub/history"})
@websocket_api.require_admin
@callback
def ws_history(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    def run():
        hub = _hub(hass)
        connection.send_result(msg["id"], {"history": hub.history, "queue": len(hub.queue)})
    _wrap(connection, msg, run)


@websocket_api.websocket_command({
    vol.Required("type"): "notify_hub/test",
    vol.Required("recipient"): str,
    vol.Required("device"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_test(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        item = await _hub(hass).async_test(msg["recipient"], msg["device"])
    except (ServiceValidationError, ValueError) as err:
        connection.send_error(msg["id"], "invalid", str(err))
        return
    connection.send_result(msg["id"], item)


@websocket_api.websocket_command({
    vol.Required("type"): "notify_hub/send_topic_test",
    vol.Required("topic"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_send(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Zkušební zpráva tématu – projde celým směrováním jako ze skutečné automatizace."""
    from .router import Message, find_topic  # noqa: PLC0415

    try:
        hub = _hub(hass)
        name = find_topic(hub.config, msg["topic"])["name"]
        item = await hub.async_send(
            Message(message=f"Zkušební zpráva tématu {name}", title="Notify Hub", topic=msg["topic"]),
            "panel Notify Hub",
        )
    except ServiceValidationError as err:
        connection.send_error(msg["id"], "not_setup", str(err))
        return
    connection.send_result(msg["id"], item)
