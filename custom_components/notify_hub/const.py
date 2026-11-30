"""Konstanty integrace Notify Hub."""
DOMAIN = "notify_hub"
VERSION = "0.1.0"

PANEL_URL_PATH = "notify-hub"
PANEL_JS_URL = "/notify_hub_static/notify-hub-panel.js"
PANEL_ELEMENT = "notify-hub-panel"

STORAGE_KEY = DOMAIN
STORAGE_VERSION = 1
HISTORY_LIMIT = 150

SIGNAL_UPDATED = f"{DOMAIN}_updated"
EVENT_SENT = f"{DOMAIN}_sent"

SERVICE_SEND = "send"
