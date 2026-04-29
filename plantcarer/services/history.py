from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from plantcarer.models import Alert, Device, Event, Telemetry
from plantcarer.utils import normalize_series, safe_mean, utcnow


VARIABLE_OPTIONS = [
    ("all", "Todas las variables"),
    ("humidity", "Humedad del suelo"),
    ("temperature", "Temperatura"),
    ("light", "Luz"),
    ("irrigation", "Actividad de riego"),
]

VARIABLE_META = {
    "all": {
        "label": "Humedad del suelo",
        "unit": "%",
        "icon": "droplet",
        "accent": "humidity",
        "axis": "Porcentaje de humedad",
    },
    "humidity": {
        "label": "Humedad del suelo",
        "unit": "%",
        "icon": "droplet",
        "accent": "humidity",
        "axis": "Porcentaje de humedad",
    },
    "temperature": {
        "label": "Temperatura",
        "unit": "°C",
        "icon": "thermometer",
        "accent": "temperature",
        "axis": "Grados Celsius",
    },
    "light": {
        "label": "Nivel de luz",
        "unit": "%",
        "icon": "sun",
        "accent": "light",
        "axis": "Porcentaje de luz",
    },
    "irrigation": {
        "label": "Actividad de riego",
        "unit": "%",
        "icon": "sync",
        "accent": "cycle",
        "axis": "Porcentaje de muestras con relay activo",
    },
}


def _telemetry_payload(sample: Telemetry) -> dict:
    return sample.raw_payload_json or {}


def _sample_irrigation_state(sample: Telemetry) -> str:
    payload = _telemetry_payload(sample)
    state = payload.get("irrigation_state")
    if state:
        return str(state).upper()
    if payload.get("waiting"):
        return "WAIT"
    return "ON" if sample.relay_on else "OFF"


def _sample_rows(samples: list[Telemetry]) -> list[dict]:
    rows = []
    for sample in samples:
        payload = _telemetry_payload(sample)
        rows.append(
            {
                "recorded_at": sample.recorded_at,
                "humidity_pct": sample.soil_humidity_pct,
                "humidity_raw": payload.get("soil_humidity_raw"),
                "light_pct": sample.light_level_pct,
                "light_raw": payload.get("light_level_raw"),
                "temperature_c": sample.temperature_c,
                "irrigation_state": _sample_irrigation_state(sample),
                "waiting": payload.get("waiting"),
                "led_on": sample.led_on,
                "config_version": payload.get("config_version_applied"),
            }
        )
    return rows


def get_history_view(
    session: Session,
    *,
    device_code: str | None,
    variable: str,
    event_type: str,
    days: int,
) -> dict:
    devices = session.execute(select(Device).order_by(Device.name.asc())).scalars().all()
    device = None
    if device_code:
        device = session.execute(select(Device).where(Device.device_code == device_code)).scalar_one_or_none()

    selected_variable = variable if variable in VARIABLE_META else "all"
    start = utcnow() - timedelta(days=days)

    telemetry_query = select(Telemetry).where(Telemetry.recorded_at >= start).order_by(Telemetry.recorded_at.asc())
    events_query = select(Event).where(Event.created_at >= start).order_by(Event.created_at.desc())
    alerts_query = select(Alert).where(Alert.created_at >= start)
    if device is not None:
        telemetry_query = telemetry_query.where(Telemetry.device_id == device.id)
        events_query = events_query.where(Event.device_id == device.id)
        alerts_query = alerts_query.where(Alert.device_id == device.id)

    samples = session.execute(telemetry_query).scalars().all()
    events = session.execute(events_query).scalars().all()
    alerts = session.execute(alerts_query).scalars().all()

    event_type_options = sorted({event.event_type for event in events})
    if event_type != "all":
        events = [event for event in events if event.event_type == event_type]

    grouped_primary: dict[str, list[float]] = defaultdict(list)
    grouped_secondary: dict[str, list[float]] = defaultdict(list)
    for sample in samples:
        key = sample.recorded_at.strftime("%a").upper()
        if selected_variable == "temperature":
            grouped_primary[key].append(sample.temperature_c)
        elif selected_variable == "light":
            grouped_primary[key].append(sample.light_level_pct)
        elif selected_variable == "irrigation":
            grouped_primary[key].append(100.0 if sample.relay_on else 0.0)
        else:
            grouped_primary[key].append(sample.soil_humidity_pct)
        grouped_secondary[key].append(100.0 if sample.relay_on else 0.0)

    labels = list(grouped_primary.keys())
    primary_values = [safe_mean(grouped_primary[label]) for label in labels]
    secondary_values = [safe_mean(grouped_secondary[label]) for label in labels]
    chart_rows = [
        {
            "label": labels[index],
            "primary_height": max(10, primary),
            "secondary_height": max(10, int(secondary_values[index])),
            "primary_value": round(primary_values[index], 1),
            "secondary_value": round(secondary_values[index], 1),
        }
        for index, primary in enumerate(normalize_series(primary_values, floor=14))
    ]

    insight = "La flota se mantiene estable dentro de la red local."
    if primary_values and min(primary_values) < 25:
        insight = "Se observa caída sostenida de humedad; conviene revisar riego y periodicidad de muestreo."
    elif any(sample.temperature_c >= 30 for sample in samples):
        insight = "Las temperaturas máximas sugieren ventanas de estrés térmico en horas pico."

    resolved_count = sum(1 for alert in alerts if not alert.is_active)
    relay_on_count = sum(1 for sample in samples if sample.relay_on)
    led_on_count = sum(1 for sample in samples if sample.led_on)
    chart_meta = VARIABLE_META[selected_variable]

    return {
        "devices": devices,
        "selected_device_code": device_code or "",
        "selected_variable": selected_variable,
        "selected_event_type": event_type,
        "selected_days": days,
        "variable_options": VARIABLE_OPTIONS,
        "event_type_options": ["all", *event_type_options],
        "chart_meta": chart_meta,
        "chart_rows": chart_rows,
        "metrics": {
            "avg_humidity": safe_mean(sample.soil_humidity_pct for sample in samples),
            "avg_light": safe_mean(sample.light_level_pct for sample in samples),
            "max_temperature": max((sample.temperature_c for sample in samples), default=0),
            "relay_on_count": relay_on_count,
            "led_on_count": led_on_count,
            "sample_count": len(samples),
            "alerts_total": len(alerts),
            "alerts_resolved": resolved_count,
        },
        "sample_rows": _sample_rows(samples[-12:]),
        "events": events[:30],
        "insight": insight,
    }
