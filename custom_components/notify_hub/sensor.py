"""Senzory: poslední zpráva a počet odložených zpráv ve frontě."""
from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import NotifyHubConfigEntry
from .const import SIGNAL_UPDATED


async def async_setup_entry(
    hass: HomeAssistant, entry: NotifyHubConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([LastMessageSensor(entry), QueueSensor(entry)])


class _Base(SensorEntity):
    _attr_has_entity_name = False
    _attr_should_poll = False

    def __init__(self, entry: NotifyHubConfigEntry, key: str) -> None:
        self._hub = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_{key}"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_UPDATED, self.async_write_ha_state))


class LastMessageSensor(_Base):
    _attr_name = "Notify Hub poslední zpráva"
    _attr_icon = "mdi:message-badge"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, entry: NotifyHubConfigEntry) -> None:
        super().__init__(entry, "last")

    @property
    def native_value(self) -> datetime | None:
        return datetime.fromisoformat(self._hub.history[0]["time"]) if self._hub.history else None

    @property
    def extra_state_attributes(self) -> dict:
        if not self._hub.history:
            return {}
        h = self._hub.history[0]
        return {
            "title": h["title"], "message": h["message"], "topic": h["topic"], "priority": h["priority"],
            "source": h["source"],
            "sent_to": [f"{r['recipient']} · {r['device']}" for r in h["rows"] if r["status"] == "sent"],
        }


class QueueSensor(_Base):
    _attr_name = "Notify Hub odložené zprávy"
    _attr_icon = "mdi:tray-full"
    _attr_native_unit_of_measurement = "zpráv"

    def __init__(self, entry: NotifyHubConfigEntry) -> None:
        super().__init__(entry, "queue")

    @property
    def native_value(self) -> int:
        return len(self._hub.queue)
