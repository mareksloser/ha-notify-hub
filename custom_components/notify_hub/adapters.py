"""Překlad priority do formátu jednotlivých platforem (bez závislosti na HA)."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

# Android companion app: kanál určuje zvuk/důležitost, "alarm_stream" hraje i v tichém režimu
_ANDROID_CHANNEL = {
    "low": "Notify Hub – nízká",
    "normal": "Notify Hub",
    "high": "Notify Hub – vysoká",
}
_ANDROID_IMPORTANCE = {"low": "low", "normal": "default", "high": "high"}
_IOS_LEVEL = {"low": "passive", "normal": "active", "high": "time-sensitive", "critical": "critical"}


def _merge(base: dict, extra: dict) -> dict:
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def build_data(platform: str, priority: str, tag: str | None, extra: dict[str, Any] | None) -> dict[str, Any]:
    """Vrátí `data` pro notify službu. Uživatelská `data` ze zprávy mají přednost."""
    data: dict[str, Any] = {}
    if platform == "android":
        if priority == "critical":
            data.update(channel="alarm_stream", priority="high", ttl=0)
        else:
            data.update(channel=_ANDROID_CHANNEL[priority], importance=_ANDROID_IMPORTANCE[priority])
            if priority == "high":
                data.update(priority="high", ttl=0)
        if tag:
            data["tag"] = tag
    elif platform == "ios":
        push: dict[str, Any] = {"interruption-level": _IOS_LEVEL[priority]}
        if priority == "critical":
            push["sound"] = {"name": "default", "critical": 1, "volume": 1.0}
        data["push"] = push
        if tag:
            data["tag"] = tag
    # "other" (Telegram, TV, PC…): bez překladu priority, jen data ze zprávy
    return _merge(data, deepcopy(extra or {}))
