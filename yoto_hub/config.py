"""Settings, all from environment variables. See the README for the full list."""

from __future__ import annotations

import os


def _url(name: str, default: str) -> str:
    return (os.environ.get(name) or default).rstrip("/")


DATA_DIR = os.environ.get("DATA_DIR") or "/data"

# Where you open the web UI.
APP_BASE_URL = _url("APP_BASE_URL", "http://localhost:8080")
# Address written into podcast cards. The players fetch /m/<token>.<ext> from it.
PUBLIC_BASE_URL = _url("PUBLIC_BASE_URL", APP_BASE_URL)

# Your own app from https://dashboard.yoto.dev (public client, no secret).
YOTO_CLIENT_ID = os.environ.get("YOTO_CLIENT_ID", "")
YOTO_REDIRECT_URI = os.environ.get("YOTO_REDIRECT_URI") or f"{APP_BASE_URL}/auth/callback"

YOTO_API_URL = _url("YOTO_API_URL", "https://api.yotoplay.com")
YOTO_LOGIN_URL = _url("YOTO_LOGIN_URL", "https://login.yotoplay.com")
YOTO_MQTT_HOST = os.environ.get("YOTO_MQTT_HOST") or "aqrphjqbp3u2z-ats.iot.eu-west-2.amazonaws.com"

# Seconds between feed checks.
SYNC_INTERVAL = int(os.environ.get("SYNC_INTERVAL") or 21600)
