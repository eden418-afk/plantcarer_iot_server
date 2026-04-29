from __future__ import annotations

import os
from pathlib import Path


class Config:
    APP_NAME = "Plantcarer IoT"
    BASE_DIR = Path(__file__).resolve().parent.parent
    INSTANCE_DIR = BASE_DIR / "instance"
    DATABASE_URL = f"sqlite:///{INSTANCE_DIR / 'plantcarer.db'}"
    SECRET_KEY = os.getenv("SECRET_KEY", "plantcarer-local-dev")
    DISPLAY_TIMEZONE = os.getenv("PLANTCARER_TZ", "America/Mexico_City")
    OFFLINE_AFTER_MINUTES = int(os.getenv("PLANTCARER_OFFLINE_AFTER_MINUTES", "10"))
    TEMP_HIGH_THRESHOLD_C = float(os.getenv("PLANTCARER_TEMP_HIGH_THRESHOLD_C", "31.5"))
    WATER_LOW_THRESHOLD_PCT = float(os.getenv("PLANTCARER_WATER_LOW_THRESHOLD_PCT", "15"))
    DASHBOARD_PRIORITY_LIMIT = int(os.getenv("PLANTCARER_DASHBOARD_PRIORITY_LIMIT", "4"))
    DEVICE_POLL_AFTER_MS = int(os.getenv("PLANTCARER_DEVICE_POLL_AFTER_MS", "15000"))
