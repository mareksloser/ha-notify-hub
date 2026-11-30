"""NotifyHub – drží konfiguraci, historii a frontu odložených zpráv, doručuje."""
from __future__ import annotations

import logging
import uuid
from dataclasses import asdict
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify

from .adapters import build_data
from .const import EVENT_SENT, HISTORY_LIMIT, SIGNAL_UPDATED, STORAGE_KEY, STORAGE_VERSION
from .router import (
    DEFER, PRIORITY_NAMES, SEND, Context, Message, effective_priority, find_topic, normalize_config, route,
    throttle_key,
)

_LOGGER = logging.getLogger(__name__)

STATUS = {SEND: "sent", DEFER: "deferred"}


class NotifyHub:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.config: dict = {"recipients": [], "topics": []}
        self.history: list[dict] = []
        self.queue: list[dict] = []
        self._last_sent: dict[str, datetime] = {}

    # ------------------------------------------------------------------ úložiště

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        self.config = normalize_config(data.get("config") or self._initial_config())
        self.history = data.get("history") or []
        self.queue = data.get("queue") or []
        if "config" not in data:
            self._save()

    def _initial_config(self) -> dict:
        """První spuštění: každá osoba v HA = příjemce bez zařízení."""
        recipients = [
            {"id": slugify(st.name) or st.object_id, "name": st.name, "person": st.entity_id, "devices": []}
            for st in self.hass.states.async_all("person")
        ]
        return {"recipients": recipients, "topics": []}

    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {"config": self.config, "history": self.history, "queue": self.queue}, 2
        )

    def _changed(self) -> None:
        self._save()
        async_dispatcher_send(self.hass, SIGNAL_UPDATED)

    def recipient(self, rid: str) -> dict | None:
        return next((r for r in self.config["recipients"] if r["id"] == rid), None)

    async def async_set_config(self, cfg: dict) -> None:
        new = normalize_config(cfg)
        old_ids = [r["id"] for r in self.config["recipients"]]
        self.config = new
        self._changed()
        if [r["id"] for r in new["recipients"]] != old_ids:
            # přepínače "ztlumit" se tvoří podle příjemců
            self.hass.config_entries.async_schedule_reload(self.entry.entry_id)

    def set_muted(self, rid: str, muted: bool) -> None:
        if rec := self.recipient(rid):
            rec["muted"] = muted
            self._changed()

    # ------------------------------------------------------------------ odesílání

    def _presence(self, person: str) -> bool | None:
        st = self.hass.states.get(person)
        if st is None or st.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None
        return st.state == "home"

    def _entity_on(self, entity_id: str) -> bool:
        st = self.hass.states.get(entity_id)
        return st is not None and st.state in (STATE_ON, "home", "playing", "open")

    async def async_send(self, msg: Message, source: str | None = None) -> dict:
        now = dt_util.now()
        ctx = Context(now=now, presence=self._presence, entity_on=self._entity_on, last_sent=self._last_sent)
        decisions = route(self.config, msg, ctx)
        prio = effective_priority(self.config, msg)
        topic = find_topic(self.config, msg.topic)
        item = {
            "id": uuid.uuid4().hex, "time": now.isoformat(), "topic": msg.topic, "topic_name": topic["name"],
            "title": msg.title, "message": msg.message, "priority": prio, "source": source, "rows": [],
        }
        for d in decisions:
            row = {
                "recipient": d.recipient["name"], "device": d.device["name"] if d.device else None,
                "status": STATUS.get(d.action, "skipped"), "reason": d.reason,
            }
            if d.action == SEND:
                if err := await self._deliver(d.device, msg, prio):
                    row.update(status="error", reason=err)
            elif d.action == DEFER:
                self.queue.append({
                    "history_id": item["id"], "row": len(item["rows"]), "recipient": d.recipient["id"],
                    "device": d.device["id"], "until": d.until.isoformat(), "msg": asdict(msg), "priority": prio,
                })
            item["rows"].append(row)

        if any(r["status"] in ("sent", "deferred") for r in item["rows"]):
            self._last_sent[throttle_key(msg)] = now
        self._log(item)
        return item

    def _log(self, item: dict) -> None:
        self.history.insert(0, item)
        del self.history[HISTORY_LIMIT:]
        self._changed()
        self.hass.bus.async_fire(EVENT_SENT, {
            "id": item["id"], "topic": item["topic"], "title": item["title"], "priority": item["priority"],
            "sent": sum(r["status"] == "sent" for r in item["rows"]),
            "deferred": sum(r["status"] == "deferred" for r in item["rows"]),
        })

    async def _deliver(self, device: dict, msg: Message, priority: str) -> str | None:
        """Pošle zprávu na jedno zařízení. Vrací text chyby, nebo None."""
        target = device["target"]
        domain, _, name = target.partition(".")
        if domain != "notify" or not name:
            return f"neplatný cíl {target}"
        try:
            if self.hass.services.has_service("notify", name):
                data: dict[str, Any] = {"message": msg.message}
                if msg.title:
                    data["title"] = msg.title
                extra = build_data(device.get("platform", "other"), priority, msg.tag, msg.data)
                if extra:
                    data["data"] = extra
                await self.hass.services.async_call("notify", name, data, blocking=True)
            elif self.hass.states.get(target) is not None:
                # novější notify entity (nepodporují data/prioritu)
                data = {"entity_id": target, "message": msg.message}
                if msg.title:
                    data["title"] = msg.title
                await self.hass.services.async_call("notify", "send_message", data, blocking=True)
            else:
                return f"{target} neexistuje"
        except Exception as err:  # noqa: BLE001 – chyba jednoho zařízení nesmí shodit ostatní
            _LOGGER.warning("Doručení na %s selhalo: %s", target, err)
            return f"chyba: {err}"
        return None

    async def async_flush_queue(self, now: datetime | None = None) -> None:
        """Doručí odložené zprávy, kterým skončily tiché hodiny (volá se každou minutu)."""
        now = dt_util.now()
        due = [q for q in self.queue if datetime.fromisoformat(q["until"]) <= now]
        if not due:
            return
        self.queue = [q for q in self.queue if q not in due]
        for q in due:
            rec = self.recipient(q["recipient"])
            dev = next((d for d in (rec or {}).get("devices", []) if d["id"] == q["device"]), None)
            if dev is None:
                status, reason = "error", "zařízení mezitím smazáno"
            elif err := await self._deliver(dev, Message(**q["msg"]), q["priority"]):
                status, reason = "error", err
            else:
                status, reason = "sent", f"odloženo, doručeno {now:%H:%M}"
            hist = next((h for h in self.history if h["id"] == q["history_id"]), None)
            if hist and q["row"] < len(hist["rows"]):
                hist["rows"][q["row"]].update(status=status, reason=reason)
        self._changed()

    async def async_test(self, rid: str, did: str) -> dict:
        rec = self.recipient(rid)
        dev = next((d for d in (rec or {}).get("devices", []) if d["id"] == did), None)
        if dev is None:
            raise ValueError("Zařízení nenalezeno")
        msg = Message(message=f"Testovací zpráva pro {dev['name']}", title="Notify Hub", topic="test")
        err = await self._deliver(dev, msg, "normal")
        item = {
            "id": uuid.uuid4().hex, "time": dt_util.now().isoformat(), "topic": "test", "topic_name": "Test",
            "title": msg.title, "message": msg.message, "priority": "normal", "source": "panel Notify Hub",
            "rows": [{"recipient": rec["name"], "device": dev["name"], "status": "error" if err else "sent",
                      "reason": err or "test z panelu"}],
        }
        self._log(item)
        return item

    @staticmethod
    def priority_name(p: str) -> str:
        return PRIORITY_NAMES.get(p, p)
