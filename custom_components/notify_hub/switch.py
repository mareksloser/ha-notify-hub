"""Přepínač „ztlumit“ pro každého příjemce (kritické zprávy projdou vždy)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import NotifyHubConfigEntry
from .const import SIGNAL_UPDATED


async def async_setup_entry(
    hass: HomeAssistant, entry: NotifyHubConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities(MuteSwitch(entry, r["id"], r["name"]) for r in entry.runtime_data.config["recipients"])


class MuteSwitch(SwitchEntity):
    _attr_has_entity_name = False
    _attr_should_poll = False
    _attr_icon = "mdi:bell-off"

    def __init__(self, entry: NotifyHubConfigEntry, rid: str, name: str) -> None:
        self._hub = entry.runtime_data
        self._rid = rid
        self._attr_name = f"Notify Hub ztlumit {name}"
        self._attr_unique_id = f"{entry.entry_id}_mute_{rid}"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_UPDATED, self.async_write_ha_state))

    @property
    def is_on(self) -> bool:
        rec = self._hub.recipient(self._rid)
        return bool(rec and rec.get("muted"))

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._hub.set_muted(self._rid, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._hub.set_muted(self._rid, False)
