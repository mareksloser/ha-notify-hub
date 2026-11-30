"""Entita notify.domov – Notify Hub jde vybrat všude, kde UI nabízí notify entitu."""
from __future__ import annotations

from homeassistant.components.notify import NotifyEntity, NotifyEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import NotifyHubConfigEntry
from .router import DEFAULT_TOPIC, Message


async def async_setup_entry(
    hass: HomeAssistant, entry: NotifyHubConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([HubNotifyEntity(entry)])


class HubNotifyEntity(NotifyEntity):
    _attr_has_entity_name = False
    _attr_name = "Domov"
    _attr_icon = "mdi:bell-cog"
    _attr_supported_features = NotifyEntityFeature.TITLE

    def __init__(self, entry: NotifyHubConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_notify"
        self.entity_id = "notify.domov"

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        await self._entry.runtime_data.async_send(Message(message=message, title=title, topic=DEFAULT_TOPIC))
