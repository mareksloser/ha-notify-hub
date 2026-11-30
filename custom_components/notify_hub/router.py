"""Směrování zpráv – čistá logika bez závislosti na Home Assistantu.

Vstup: konfigurace (příjemci, zařízení, témata), zpráva a kontext (kdo je doma,
které entity jsou zapnuté, aktuální čas, kdy naposledy odešlo stejné téma).
Výstup: pro každé zařízení jedno rozhodnutí – poslat, odložit, nebo přeskočit,
vždy s lidsky čitelným důvodem (ukazuje se v historii).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any, Callable

PRIORITIES = ["low", "normal", "high", "critical"]
PRIORITY_NAMES = {"low": "nízká", "normal": "běžná", "high": "vysoká", "critical": "kritická"}
DEFAULT_TOPIC = "obecne"

SEND, DEFER, SKIP = "send", "defer", "skip"


def prio_rank(p: str | None) -> int:
    try:
        return PRIORITIES.index(p or "normal")
    except ValueError:
        return 1


@dataclass
class Message:
    message: str
    title: str | None = None
    topic: str = DEFAULT_TOPIC
    priority: str | None = None  # None = podle tématu
    to: list[str] | None = None  # id příjemců; None = podle tématu
    tag: str | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Context:
    now: datetime
    presence: Callable[[str], bool | None]  # person entity -> doma? (None = neznámo)
    entity_on: Callable[[str], bool]
    last_sent: dict[str, datetime] = field(default_factory=dict)


@dataclass
class Decision:
    recipient: dict
    device: dict | None
    action: str
    reason: str
    until: datetime | None = None


def find_topic(config: dict, topic_id: str) -> dict:
    for t in config.get("topics", []):
        if t["id"] == topic_id:
            return t
    # neznámé téma: chová se jako obecné, ať zpráva nezmizí
    return {"id": topic_id, "name": topic_id, "priority": "normal", "routing": {}, "quiet": "defer", "throttle_min": 0}


def parse_hm(value: str) -> time:
    h, m = value.split(":")[:2]
    return time(int(h), int(m))


def in_quiet(quiet: dict | None, now: datetime) -> bool:
    if not quiet or not quiet.get("start") or not quiet.get("end"):
        return False
    start, end, t = parse_hm(quiet["start"]), parse_hm(quiet["end"]), now.time()
    if start == end:
        return False
    if start < end:
        return start <= t < end
    return t >= start or t < end  # přes půlnoc (22:00–07:00)


def quiet_end(quiet: dict, now: datetime) -> datetime:
    end = parse_hm(quiet["end"])
    candidate = now.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
    return candidate if candidate > now else candidate + timedelta(days=1)


def effective_priority(config: dict, msg: Message) -> str:
    p = msg.priority or find_topic(config, msg.topic).get("priority") or "normal"
    return p if p in PRIORITIES else "normal"


def throttle_key(msg: Message) -> str:
    return f"{msg.topic}|{msg.tag or ''}"


def route(config: dict, msg: Message, ctx: Context) -> list[Decision]:
    topic = find_topic(config, msg.topic)
    prio = effective_priority(config, msg)
    critical = prio == "critical"
    out: list[Decision] = []

    throttled = False
    minutes = int(topic.get("throttle_min") or 0)
    last = ctx.last_sent.get(throttle_key(msg))
    if minutes and last and not critical and ctx.now - last < timedelta(minutes=minutes):
        throttled = True

    for rec in config.get("recipients", []):
        def skip_all(reason: str) -> None:
            out.append(Decision(rec, None, SKIP, reason))

        if msg.to is not None and rec["id"] not in msg.to:
            continue  # zpráva cílená jinam – nepatří ani do historie
        if throttled:
            skip_all(f"omezení četnosti ({minutes} min)")
            continue
        rule = (topic.get("routing") or {}).get(rec["id"], "always")
        if msg.to is not None and rule == "never":
            rule = "always"  # explicitní `to` přebije matici témat
        if rule == "never":
            skip_all("téma tomuto příjemci nechodí")
            continue
        home = ctx.presence(rec["person"]) if rec.get("person") else None
        if rule == "home" and home is False:
            skip_all("téma jen doma, příjemce je pryč")
            continue
        if rule == "away" and home is True:
            skip_all("téma jen pryč, příjemce je doma")
            continue
        if rec.get("muted") and not critical:
            skip_all("příjemce ztlumen")
            continue

        devices = rec.get("devices") or []
        if not devices:
            skip_all("příjemce nemá žádné zařízení")
            continue
        for dev in devices:
            out.append(_device_decision(rec, dev, topic, prio, home, ctx))
    return out


def _device_decision(rec: dict, dev: dict, topic: dict, prio: str, home: bool | None, ctx: Context) -> Decision:
    def d(action: str, reason: str, until: datetime | None = None) -> Decision:
        return Decision(rec, dev, action, reason, until)

    critical = prio == "critical"
    if not dev.get("enabled", True):
        return d(SKIP, "zařízení vypnuto")
    if topic["id"] in (dev.get("exclude_topics") or []):
        return d(SKIP, "téma na zařízení vypnuto")
    need = dev.get("min_priority") or "low"
    if prio_rank(prio) < prio_rank(need):
        return d(SKIP, f"priorita {PRIORITY_NAMES[prio]} < {PRIORITY_NAMES.get(need, need)}")

    when = dev.get("when") or "always"
    if when == "home" and home is False:
        return d(SKIP, "jen doma, příjemce je pryč")
    if when == "away" and home is True:
        return d(SKIP, "jen pryč, příjemce je doma")
    if when == "entity":
        eid = dev.get("when_entity")
        if eid and not ctx.entity_on(eid):
            return d(SKIP, f"{eid} není zapnutá")

    quiet = dev.get("quiet")
    if not critical and in_quiet(quiet, ctx.now):
        mode = topic.get("quiet") or "defer"
        if mode == "drop":
            return d(SKIP, "tiché hodiny")
        if mode == "defer":
            until = quiet_end(quiet, ctx.now)
            return d(DEFER, f"tiché hodiny → do {until:%H:%M}", until)
        return d(SEND, "tiché hodiny ignoruje téma")

    reasons = {"always": "vždy", "home": "příjemce je doma", "away": "příjemce je pryč"}
    reason = reasons.get(when, f"{dev.get('when_entity')} je zapnutá")
    if critical:
        reason = "kritická priorita"
    return d(SEND, reason)


# --------------------------------------------------------------------------- validace konfigurace


def normalize_config(cfg: dict) -> dict:
    """Doplní výchozí hodnoty a zahodí nesmysly. Vstup je z panelu – nevěřit mu."""
    def s(v: Any, default: str = "") -> str:
        return str(v).strip() if v is not None else default

    out: dict = {"recipients": [], "topics": []}
    for r in cfg.get("recipients") or []:
        if not s(r.get("id")) or not s(r.get("name")):
            continue
        devices = []
        for dv in r.get("devices") or []:
            if not s(dv.get("id")) or not s(dv.get("target")):
                continue
            quiet = dv.get("quiet") or None
            if quiet and not (quiet.get("start") and quiet.get("end")):
                quiet = None
            if quiet:
                parse_hm(quiet["start"]), parse_hm(quiet["end"])  # ValueError = špatný čas
            devices.append({
                "id": s(dv["id"]),
                "name": s(dv.get("name")) or s(dv["target"]),
                "target": s(dv["target"]),
                "platform": dv.get("platform") if dv.get("platform") in ("android", "ios", "other") else "other",
                "enabled": bool(dv.get("enabled", True)),
                "min_priority": dv.get("min_priority") if dv.get("min_priority") in PRIORITIES else "low",
                "when": dv.get("when") if dv.get("when") in ("always", "home", "away", "entity") else "always",
                "when_entity": s(dv.get("when_entity")) or None,
                "quiet": quiet and {"start": s(quiet["start"]), "end": s(quiet["end"])},
                "exclude_topics": [s(t) for t in dv.get("exclude_topics") or [] if s(t)],
            })
        out["recipients"].append({
            "id": s(r["id"]), "name": s(r["name"]), "person": s(r.get("person")) or None,
            "muted": bool(r.get("muted")), "devices": devices,
        })
    rec_ids = {r["id"] for r in out["recipients"]}
    for t in cfg.get("topics") or []:
        if not s(t.get("id")):
            continue
        routing = {k: v for k, v in (t.get("routing") or {}).items()
                   if k in rec_ids and v in ("always", "home", "away", "never")}
        out["topics"].append({
            "id": s(t["id"]), "name": s(t.get("name")) or s(t["id"]),
            "priority": t.get("priority") if t.get("priority") in PRIORITIES else "normal",
            "routing": routing,
            "quiet": t.get("quiet") if t.get("quiet") in ("defer", "drop", "ignore") else "defer",
            "throttle_min": max(0, int(t.get("throttle_min") or 0)),
        })
    if not any(t["id"] == DEFAULT_TOPIC for t in out["topics"]):
        out["topics"].insert(0, {"id": DEFAULT_TOPIC, "name": "Obecné", "priority": "normal", "routing": {},
                                 "quiet": "defer", "throttle_min": 0})
    return out
