from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import mean
from typing import Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def parse_iso_datetime(value: str | None) -> datetime:
    if not value:
        return utcnow()
    text = value.strip()
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        return parsed.replace(microsecond=0)
    return parsed.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0)


def as_local(dt: datetime | None, timezone_name: str) -> datetime | None:
    if dt is None:
        return None
    if isinstance(dt, str):
        dt = parse_iso_datetime(dt)
    aware = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    try:
        zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        zone = timezone.utc
    return aware.astimezone(zone)


def format_datetime(dt: datetime | None, timezone_name: str, fmt: str = "%Y-%m-%d %H:%M") -> str:
    local_dt = as_local(dt, timezone_name)
    if local_dt is None:
        return "Sin registro"
    return local_dt.strftime(fmt)


def relative_time(dt: datetime | None, timezone_name: str | None = None) -> str:
    if dt is None:
        return "sin registro"
    delta = utcnow() - dt
    seconds = int(delta.total_seconds())
    if seconds < 60:
        return "hace segundos"
    minutes = seconds // 60
    if minutes < 60:
        return f"hace {minutes} min"
    hours = minutes // 60
    if hours < 24:
        return f"hace {hours} h"
    days = hours // 24
    return f"hace {days} d"


def normalize_series(values: Iterable[float | int], floor: int = 10) -> list[int]:
    series = [float(v) for v in values]
    if not series:
        return []
    max_value = max(series) or 1
    return [max(floor, int((value / max_value) * 100)) for value in series]


def safe_mean(values: Iterable[float | int]) -> float:
    series = [float(v) for v in values]
    if not series:
        return 0.0
    return mean(series)


def date_range_days(end: datetime, days: int) -> tuple[datetime, datetime]:
    return end - timedelta(days=days), end
