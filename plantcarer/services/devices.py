from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from plantcarer.models import Alert, Device, DeviceConfig, Event, Telemetry
from plantcarer.services.telemetry import get_or_create_config, refresh_device_status
from plantcarer.utils import normalize_series, parse_iso_datetime, relative_time, utcnow


WINDOW_UNITS: dict[str, dict[str, Any]] = {
    "minutes": {"label": "Minutos", "delta": lambda value: timedelta(minutes=value), "max_value": 720},
    "hours": {"label": "Horas", "delta": lambda value: timedelta(hours=value), "max_value": 168},
    "days": {"label": "Dias", "delta": lambda value: timedelta(days=value), "max_value": 60},
    "weeks": {"label": "Semanas", "delta": lambda value: timedelta(weeks=value), "max_value": 12},
    "months": {"label": "Meses", "delta": lambda value: timedelta(days=value * 30), "max_value": 12},
}

DEFAULT_WINDOW_VALUE = 6
DEFAULT_WINDOW_UNIT = "hours"
MAX_CHART_POINTS = 120
MAX_WINDOW_TABLE_ROWS = 24


def _latest_telemetry(session: Session, device_id: int) -> Telemetry | None:
    return session.execute(
        select(Telemetry)
        .where(Telemetry.device_id == device_id)
        .order_by(Telemetry.recorded_at.desc(), Telemetry.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _active_alerts(session: Session, device_id: int) -> list[Alert]:
    return session.execute(
        select(Alert).where(Alert.device_id == device_id, Alert.is_active.is_(True)).order_by(Alert.created_at.desc())
    ).scalars().all()


def _recent_events(session: Session, device_id: int, limit: int = 8) -> list[Event]:
    return session.execute(
        select(Event).where(Event.device_id == device_id).order_by(Event.created_at.desc()).limit(limit)
    ).scalars().all()


def _telemetry_history(session: Session, device_id: int, limit: int = 24) -> list[Telemetry]:
    return list(
        reversed(
            session.execute(
                select(Telemetry)
                .where(Telemetry.device_id == device_id)
                .order_by(Telemetry.recorded_at.desc(), Telemetry.id.desc())
                .limit(limit)
            ).scalars().all()
        )
    )


def _telemetry_window(
    session: Session,
    device_id: int,
    *,
    start_at,
    limit: int | None = None,
) -> list[Telemetry]:
    query = (
        select(Telemetry)
        .where(Telemetry.device_id == device_id, Telemetry.recorded_at >= start_at)
        .order_by(Telemetry.recorded_at.asc(), Telemetry.id.asc())
    )
    if limit is not None:
        query = query.limit(limit)
    return session.execute(query).scalars().all()


def _telemetry_payload(sample: Telemetry | None) -> dict[str, Any]:
    if sample is None or not isinstance(sample.raw_payload_json, dict):
        return {}
    return sample.raw_payload_json


def _serialize_config(config: DeviceConfig) -> dict[str, Any]:
    return {
        "humidity_threshold": config.humidity_threshold,
        "light_threshold": config.light_threshold,
        "irrigation_on_ms": config.irrigation_on_ms,
        "irrigation_wait_ms": config.irrigation_wait_ms,
        "pending_apply": config.pending_apply,
        "config_version": config.config_version,
        "last_applied_version": config.last_applied_version,
        "last_applied_at": config.last_applied_at.isoformat() if config.last_applied_at else None,
        "last_apply_result": config.last_apply_result,
        "last_apply_message": config.last_apply_message,
        "updated_at": config.updated_at.isoformat() if config.updated_at else None,
        "desired_state_json": config.desired_state_json,
    }


def _expected_effective_config(config: DeviceConfig) -> dict[str, int]:
    return {
        "config_version": int(config.config_version),
        "humidity_threshold": int(round(config.humidity_threshold)),
        "light_threshold": int(round(config.light_threshold)),
        "irrigation_on_ms": int(config.irrigation_on_ms),
        "irrigation_wait_ms": int(config.irrigation_wait_ms),
    }


def _last_reported_config_version(sample: Telemetry | None) -> int | None:
    raw_payload = _telemetry_payload(sample)
    value = raw_payload.get("config_version_applied")
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _reported_effective_config(sample: Telemetry | None) -> dict[str, int] | None:
    raw_payload = _telemetry_payload(sample)
    if not raw_payload:
        return None
    config_node = raw_payload.get("effective_config")
    if not isinstance(config_node, dict):
        return None

    try:
        reported = {
            "config_version": int(config_node.get("config_version", raw_payload.get("config_version_applied"))),
            "humidity_threshold": int(config_node["humidity_threshold"]),
            "light_threshold": int(config_node["light_threshold"]),
            "irrigation_on_ms": int(config_node["irrigation_on_ms"]),
            "irrigation_wait_ms": int(config_node["irrigation_wait_ms"]),
        }
    except (KeyError, TypeError, ValueError):
        return None
    return reported


def _waiting_state(sample: Telemetry | None) -> bool:
    raw_payload = _telemetry_payload(sample)
    return bool(raw_payload.get("waiting", False))


def _temperature_display(value: float | None) -> str:
    if value is None or value <= -100:
        return "ERR"
    return f"{value:.1f} C"


def _temperature_delta(current: float | None, previous: float | None) -> float | None:
    if current is None or previous is None:
        return None
    if current <= -100 or previous <= -100:
        return None
    return current - previous


def _sample_irrigation_state(sample: Telemetry | None) -> str:
    if sample is None:
        return "OFF"
    return "ON" if sample.relay_on else "WAIT" if _waiting_state(sample) else "OFF"


def _sample_led_state(sample: Telemetry | None) -> str:
    if sample is None:
        return "OFF"
    return "ON" if sample.led_on else "OFF"


def _sanitize_window(window_value: int | None, window_unit: str | None) -> dict[str, Any]:
    unit = (window_unit or DEFAULT_WINDOW_UNIT).strip().lower()
    if unit not in WINDOW_UNITS:
        unit = DEFAULT_WINDOW_UNIT

    try:
        value = int(window_value) if window_value is not None else DEFAULT_WINDOW_VALUE
    except (TypeError, ValueError):
        value = DEFAULT_WINDOW_VALUE

    value = max(1, min(value, int(WINDOW_UNITS[unit]["max_value"])))
    delta = WINDOW_UNITS[unit]["delta"](value)
    label = f"{value} {WINDOW_UNITS[unit]['label'].lower()}"
    return {
        "value": value,
        "unit": unit,
        "label": label,
        "delta": delta,
        "options": [{"value": key, "label": meta["label"]} for key, meta in WINDOW_UNITS.items()],
    }


def _downsample_samples(samples: list[Telemetry], *, max_points: int = MAX_CHART_POINTS) -> list[Telemetry]:
    if len(samples) <= max_points:
        return samples

    if max_points <= 1:
        return [samples[-1]]

    step = (len(samples) - 1) / (max_points - 1)
    indexes = sorted({round(position * step) for position in range(max_points)})
    return [samples[index] for index in indexes]


def _time_label_format(window_unit: str) -> str:
    if window_unit == "minutes":
        return "%H:%M:%S"
    if window_unit == "hours":
        return "%H:%M"
    if window_unit == "days":
        return "%d %b %H:%M"
    return "%d %b"


def _build_time_labels(samples: list[Telemetry], window_unit: str) -> list[dict[str, str]]:
    if not samples:
        return []

    if len(samples) == 1:
        indexes = [0]
    else:
        indexes = sorted({0, len(samples) // 3, (len(samples) * 2) // 3, len(samples) - 1})

    time_format = _time_label_format(window_unit)
    return [{"text": samples[index].recorded_at.strftime(time_format)} for index in indexes]


def _line_chart_points(
    values: list[float | None],
    *,
    minimum: float,
    maximum: float,
    width: int = 900,
    height: int = 180,
    padding_x: int = 18,
    padding_y: int = 18,
) -> dict[str, Any]:
    usable_width = max(width - (padding_x * 2), 1)
    usable_height = max(height - (padding_y * 2), 1)
    scale = maximum - minimum or 1
    step = usable_width / max(len(values) - 1, 1)
    baseline = height - padding_y

    points: list[tuple[float, float]] = []
    for index, value in enumerate(values):
        if value is None:
            continue
        x = padding_x + (step * index)
        normalized = (value - minimum) / scale
        y = baseline - (normalized * usable_height)
        points.append((x, y))

    if not points:
        return {
            "width": width,
            "height": height,
            "points": "",
            "area": "",
            "last_x": None,
            "last_y": None,
            "baseline": baseline,
        }

    points_str = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    area_parts = [f"M {points[0][0]:.1f} {baseline:.1f}", f"L {points[0][0]:.1f} {points[0][1]:.1f}"]
    area_parts.extend(f"L {x:.1f} {y:.1f}" for x, y in points[1:])
    area_parts.append(f"L {points[-1][0]:.1f} {baseline:.1f} Z")
    return {
        "width": width,
        "height": height,
        "points": points_str,
        "area": " ".join(area_parts),
        "last_x": points[-1][0],
        "last_y": points[-1][1],
        "baseline": baseline,
    }


def _build_percent_chart(
    samples: list[Telemetry],
    *,
    chart_key: str,
    title: str,
    subtitle: str,
    value_getter,
    current_display: str,
    window_unit: str,
    window_label: str,
    threshold: float | None = None,
    accent_class: str = "humidity",
) -> dict[str, Any]:
    values = [float(value_getter(sample)) for sample in samples]
    chart = _line_chart_points(values, minimum=0, maximum=100)
    threshold_y = None
    if threshold is not None:
        threshold_y = chart["baseline"] - (((threshold - 0) / 100) * (chart["height"] - 36))
    return {
        "key": chart_key,
        "title": title,
        "subtitle": subtitle,
        "current_display": current_display,
        "threshold_display": f"{threshold:.0f}%" if threshold is not None else None,
        "min_display": "0%",
        "max_display": "100%",
        "y_ticks": ["100%", "50%", "0%"],
        "y_axis_label": "Porcentaje",
        "x_axis_label": f"Tiempo ({window_label})",
        "sample_count": len(samples),
        "window_label": window_label,
        "accent_class": accent_class,
        "has_data": bool(samples),
        "threshold_y": threshold_y,
        "labels": _build_time_labels(samples, window_unit),
        **chart,
    }


def _build_temperature_chart(samples: list[Telemetry], *, window_unit: str, window_label: str) -> dict[str, Any]:
    valid_values = [sample.temperature_c for sample in samples if sample.temperature_c > -100]
    if valid_values:
        minimum = min(valid_values)
        maximum = max(valid_values)
        if minimum == maximum:
            minimum -= 1
            maximum += 1
    else:
        minimum = 0
        maximum = 1
    values = [sample.temperature_c if sample.temperature_c > -100 else None for sample in samples]
    chart = _line_chart_points(values, minimum=minimum, maximum=maximum)
    latest_value = next((sample.temperature_c for sample in reversed(samples) if sample.temperature_c > -100), None)
    midpoint = minimum + ((maximum - minimum) / 2)
    return {
        "key": "temperature",
        "title": "Temperatura",
        "subtitle": "Ultimas lecturas validas",
        "current_display": _temperature_display(latest_value),
        "threshold_display": None,
        "min_display": f"{minimum:.1f} C" if valid_values else "--",
        "max_display": f"{maximum:.1f} C" if valid_values else "--",
        "y_ticks": [
            f"{maximum:.1f} C" if valid_values else "--",
            f"{midpoint:.1f} C" if valid_values else "--",
            f"{minimum:.1f} C" if valid_values else "--",
        ],
        "y_axis_label": "Temperatura",
        "x_axis_label": f"Tiempo ({window_label})",
        "sample_count": len(valid_values),
        "window_label": window_label,
        "accent_class": "temperature",
        "has_data": bool(valid_values),
        "threshold_y": None,
        "labels": _build_time_labels(samples, window_unit),
        **chart,
    }


def _build_sample_rows(samples: list[Telemetry]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for sample in reversed(samples):
        raw_payload = _telemetry_payload(sample)
        rows.append(
            {
                "recorded_at": sample.recorded_at,
                "humidity_pct": int(round(sample.soil_humidity_pct)),
                "humidity_raw": raw_payload.get("soil_humidity_raw"),
                "light_pct": int(round(sample.light_level_pct)),
                "light_raw": raw_payload.get("light_level_raw"),
                "temperature_display": _temperature_display(sample.temperature_c),
                "irrigation_state": _sample_irrigation_state(sample),
                "led_state": _sample_led_state(sample),
                "config_version": raw_payload.get("config_version_applied"),
            }
        )
    return rows


def _runtime_snapshot(config: DeviceConfig, latest: Telemetry | None) -> dict[str, Any]:
    if latest is None:
        return {
            "humidity_pct": None,
            "light_pct": None,
            "temperature_c": None,
            "temperature_display": "ERR",
            "relay_state": "OFF",
            "waiting": False,
            "led_state": "OFF",
            "light_state": "--",
            "humidity_raw": None,
            "light_raw": None,
            "general_page": [],
            "humidity_page": [],
            "light_page": [],
        }

    raw_payload = _telemetry_payload(latest)
    waiting = _waiting_state(latest)
    relay_state = _sample_irrigation_state(latest)
    led_state = _sample_led_state(latest)
    light_state = "Oscuro" if latest.light_level_pct < config.light_threshold else "Claro"
    humidity_pct = int(round(latest.soil_humidity_pct))
    light_pct = int(round(latest.light_level_pct))
    humidity_threshold = int(round(config.humidity_threshold))
    light_threshold = int(round(config.light_threshold))
    irrigation_on_s = max(int(round(config.irrigation_on_ms / 1000)), 0)
    irrigation_wait_s = max(int(round(config.irrigation_wait_ms / 1000)), 0)
    temperature_display = _temperature_display(latest.temperature_c)

    general_page = [
        {"label": "Hum", "value": f"{humidity_pct}%"},
        {"label": "Luz", "value": f"{light_pct}%"},
        {"label": "Temp", "value": temperature_display},
        {"label": "Riego", "value": relay_state if relay_state != "WAIT" else "WAIT"},
    ]
    humidity_page = [
        {"label": "Hum", "value": f"{humidity_pct}%"},
        {"label": "Umbr", "value": f"{humidity_threshold}%"},
        {"label": "ON", "value": f"{irrigation_on_s}s"},
        {"label": "WAIT", "value": f"{irrigation_wait_s}s"},
        {"label": "Riego", "value": relay_state},
    ]
    light_page = [
        {"label": "Luz", "value": f"{light_pct}%"},
        {"label": "Umbr", "value": f"{light_threshold}%"},
        {"label": "LED", "value": led_state},
        {"label": "Estado", "value": light_state},
    ]

    return {
        "humidity_pct": humidity_pct,
        "light_pct": light_pct,
        "temperature_c": None if latest.temperature_c <= -100 else latest.temperature_c,
        "temperature_display": temperature_display,
        "relay_state": relay_state,
        "waiting": waiting,
        "led_state": led_state,
        "light_state": light_state,
        "humidity_raw": raw_payload.get("soil_humidity_raw"),
        "light_raw": raw_payload.get("light_level_raw"),
        "general_page": general_page,
        "humidity_page": humidity_page,
        "light_page": light_page,
    }


def _effective_config_differences(expected: dict[str, int], reported: dict[str, int] | None) -> list[str]:
    if reported is None:
        return []
    labels = {
        "humidity_threshold": "humedad",
        "light_threshold": "luz",
        "irrigation_on_ms": "riego_on",
        "irrigation_wait_ms": "riego_wait",
    }
    differences: list[str] = []
    for key, label in labels.items():
        if reported.get(key) != expected.get(key):
            differences.append(label)
    return differences


def summarize_config_sync(config: DeviceConfig, latest: Telemetry | None = None) -> dict[str, Any]:
    last_reported_version = _last_reported_config_version(latest)
    expected_effective = _expected_effective_config(config)
    reported_effective = _reported_effective_config(latest)
    effective_differences = _effective_config_differences(expected_effective, reported_effective)

    if config.pending_apply and config.last_apply_result == "deferred":
        state = "queued"
        tone = "warning"
        label = f"En cola v{config.config_version}"
    elif config.pending_apply:
        state = "pending"
        tone = "warning"
        label = f"Pendiente v{config.config_version}"
    elif effective_differences:
        state = "desynced"
        tone = "danger"
        label = "Desincronizado"
    elif last_reported_version is not None and last_reported_version != config.last_applied_version:
        state = "reported_mismatch"
        tone = "danger"
        label = f"Nodo reporta v{last_reported_version}"
    elif config.last_apply_result in {"rejected", "error"}:
        state = "attention"
        tone = "danger"
        label = f"Atención {config.last_apply_result}"
    elif latest is None:
        state = "unknown"
        tone = "info"
        label = "Sin telemetría"
    else:
        state = "applied"
        tone = "success"
        label = f"Aplicada v{config.last_applied_version}"

    return {
        "state": state,
        "tone": tone,
        "label": label,
        "current_version": config.config_version,
        "last_applied_version": config.last_applied_version,
        "last_reported_version": last_reported_version,
        "version_gap": max(config.config_version - config.last_applied_version, 0),
        "last_applied_at": config.last_applied_at.isoformat() if config.last_applied_at else None,
        "last_apply_result": config.last_apply_result,
        "last_apply_message": config.last_apply_message,
        "expected_effective": expected_effective,
        "reported_effective": reported_effective,
        "effective_differences": effective_differences,
    }


def serialize_telemetry(sample: Telemetry) -> dict[str, Any]:
    raw_payload = _telemetry_payload(sample)
    return {
        "recorded_at": sample.recorded_at.isoformat(),
        "soil_humidity_pct": sample.soil_humidity_pct,
        "soil_humidity_raw": raw_payload.get("soil_humidity_raw"),
        "light_level_pct": sample.light_level_pct,
        "light_level_raw": raw_payload.get("light_level_raw"),
        "light_level_lux": sample.light_level_lux,
        "temperature_c": sample.temperature_c,
        "relay_on": sample.relay_on,
        "waiting": raw_payload.get("waiting"),
        "irrigation_state": raw_payload.get("irrigation_state"),
        "led_on": sample.led_on,
        "water_level_pct": sample.water_level_pct,
        "config_version_applied": raw_payload.get("config_version_applied"),
        "effective_config": raw_payload.get("effective_config"),
    }


def serialize_device(session: Session, device: Device, *, offline_after_minutes: int) -> dict[str, Any]:
    config = get_or_create_config(session, device)
    latest = _latest_telemetry(session, device.id)
    active_alerts = _active_alerts(session, device.id)
    refresh_device_status(session, device, offline_after_minutes)
    return {
        "device_code": device.device_code,
        "name": device.name,
        "zone": device.zone,
        "cluster": device.cluster,
        "location": device.location,
        "status": device.status,
        "last_seen_at": device.last_seen_at,
        "battery_pct": device.battery_pct,
        "firmware_version": device.firmware_version,
        "notes": device.notes,
        "pending_apply": config.pending_apply,
        "active_alerts": [
            {"id": alert.id, "severity": alert.severity, "title": alert.title, "category": alert.category}
            for alert in active_alerts
        ],
        "config_sync": summarize_config_sync(config, latest),
        "current_config": _serialize_config(config),
        "current_telemetry": serialize_telemetry(latest) if latest else None,
    }


def list_devices(
    session: Session,
    *,
    search: str | None = None,
    status: str | None = None,
    offline_after_minutes: int,
) -> list[dict[str, Any]]:
    devices = session.execute(
        select(Device).order_by(Device.cluster.asc(), Device.zone.asc(), Device.name.asc())
    ).scalars().all()
    output: list[dict[str, Any]] = []
    for device in devices:
        payload = serialize_device(session, device, offline_after_minutes=offline_after_minutes)
        if search:
            needle = search.lower()
            haystack = " ".join(
                filter(None, [payload["device_code"], payload["name"], payload["zone"], payload["cluster"], payload["location"]])
            ).lower()
            if needle not in haystack:
                continue
        if status == "warning":
            if not payload["active_alerts"]:
                continue
        elif status and payload["status"] != status:
            continue
        output.append(payload)
    return output


def get_device(session: Session, device_code: str) -> Device:
    device = session.execute(select(Device).where(Device.device_code == device_code)).scalar_one_or_none()
    if device is None:
        raise LookupError(f"No existe el dispositivo '{device_code}'.")
    return device


def delete_device(session: Session, device_code: str) -> Device:
    device = get_device(session, device_code)
    session.delete(device)
    return device


def get_device_detail(
    session: Session,
    device_code: str,
    *,
    offline_after_minutes: int,
    window_value: int | None = None,
    window_unit: str | None = None,
) -> dict[str, Any]:
    device = get_device(session, device_code)
    refresh_device_status(session, device, offline_after_minutes)
    config = get_or_create_config(session, device)
    latest = _latest_telemetry(session, device.id)
    runtime = _runtime_snapshot(config, latest)
    active_alerts = _active_alerts(session, device.id)
    events = _recent_events(session, device.id, limit=10)
    window = _sanitize_window(window_value, window_unit)
    window_start = utcnow() - window["delta"]
    history = _telemetry_window(session, device.id, start_at=window_start)
    chart_samples = _downsample_samples(history)
    table_samples = history[-MAX_WINDOW_TABLE_ROWS:]
    humidity_series = [point.soil_humidity_pct for point in history]
    temperature_delta: float | None = None
    humidity_delta = 0.0
    if len(history) >= 2:
        temperature_delta = _temperature_delta(history[-1].temperature_c, history[-2].temperature_c)
        humidity_delta = history[-1].soil_humidity_pct - history[-2].soil_humidity_pct

    trend_charts = [
        _build_percent_chart(
            chart_samples,
            chart_key="humidity",
            title="Humedad del suelo",
            subtitle="Porcentaje reportado por el nodo",
            value_getter=lambda sample: sample.soil_humidity_pct,
            current_display=f"{runtime['humidity_pct']}%" if runtime["humidity_pct"] is not None else "--",
            window_unit=window["unit"],
            window_label=window["label"],
            threshold=config.humidity_threshold,
            accent_class="humidity",
        ),
        _build_percent_chart(
            chart_samples,
            chart_key="light",
            title="Nivel de luz",
            subtitle="Porcentaje actual de iluminacion",
            value_getter=lambda sample: sample.light_level_pct,
            current_display=f"{runtime['light_pct']}%" if runtime["light_pct"] is not None else "--",
            window_unit=window["unit"],
            window_label=window["label"],
            threshold=config.light_threshold,
            accent_class="light",
        ),
        _build_temperature_chart(chart_samples, window_unit=window["unit"], window_label=window["label"]),
    ]

    return {
        "device": device,
        "config": config,
        "config_sync": summarize_config_sync(config, latest),
        "latest": latest,
        "latest_payload": _telemetry_payload(latest),
        "runtime": runtime,
        "active_alerts": active_alerts,
        "events": events,
        "history": history,
        "history_window": window,
        "trend_charts": trend_charts,
        "sample_rows": _build_sample_rows(table_samples),
        "history_bars": [
            {
                "label": point.recorded_at.strftime("%H:%M"),
                "humidity_height": max(12, int(point.soil_humidity_pct)),
                "relay_height": 78 if point.relay_on else 14,
                "relay_on": point.relay_on,
            }
            for point in history
        ],
        "humidity_sparkline": normalize_series(humidity_series),
        "summary": {
            "status": device.status,
            "last_seen_relative": relative_time(device.last_seen_at),
            "alerts_count": len(active_alerts),
            "humidity_delta": humidity_delta,
            "temperature_delta": temperature_delta,
            "relay_state": latest.relay_on if latest else False,
            "waiting_state": runtime["waiting"],
            "irrigation_state": runtime["relay_state"],
            "led_state": latest.led_on if latest else False,
            "light_state": runtime["light_state"],
        },
    }


def update_device_config(session: Session, device_code: str, payload: dict[str, Any]) -> DeviceConfig:
    device = get_device(session, device_code)
    config = get_or_create_config(session, device)
    latest = _latest_telemetry(session, device.id)
    humidity_threshold = float(payload["humidity_threshold"])
    light_threshold = float(payload["light_threshold"])
    irrigation_on_ms = int(payload["irrigation_on_ms"])
    irrigation_wait_ms = int(payload["irrigation_wait_ms"])
    if not 0 <= humidity_threshold <= 100:
        raise ValueError("El umbral de humedad debe estar entre 0 y 100.")
    if not 0 <= light_threshold <= 100:
        raise ValueError("El umbral de luz debe estar entre 0 y 100.")
    if irrigation_on_ms < 100:
        raise ValueError("La duración de riego debe ser de al menos 100 ms.")
    if irrigation_wait_ms < 100:
        raise ValueError("El tiempo de espera debe ser de al menos 100 ms.")

    if (
        config.humidity_threshold == humidity_threshold
        and config.light_threshold == light_threshold
        and config.irrigation_on_ms == irrigation_on_ms
        and config.irrigation_wait_ms == irrigation_wait_ms
    ):
        sync = summarize_config_sync(config, latest)
        if not config.pending_apply and sync["state"] != "applied":
            desired_state = {
                "config_version": config.config_version,
                "humidity_threshold": config.humidity_threshold,
                "light_threshold": config.light_threshold,
                "irrigation_on_ms": config.irrigation_on_ms,
                "irrigation_wait_ms": config.irrigation_wait_ms,
                "requested_at": utcnow().isoformat(),
                "mode": "resend",
            }
            config.pending_apply = True
            config.desired_state_json = desired_state
            config.last_apply_message = (
                f"Se reenvió la revisión v{config.config_version} porque el nodo aún no refleja el estado esperado."
            )
            session.add(
                Event(
                    device=device,
                    event_type="config_requeued",
                    description=(
                        f"Se volvió a poner en cola la revisión v{config.config_version} para resincronizar el nodo."
                    ),
                    source="user",
                    severity="warning",
                    payload_json=desired_state,
                )
            )
        return config

    next_version = max(config.config_version, config.last_applied_version) + 1
    desired_state = {
        "config_version": next_version,
        "humidity_threshold": humidity_threshold,
        "light_threshold": light_threshold,
        "irrigation_on_ms": irrigation_on_ms,
        "irrigation_wait_ms": irrigation_wait_ms,
        "requested_at": utcnow().isoformat(),
    }
    config.humidity_threshold = humidity_threshold
    config.light_threshold = light_threshold
    config.irrigation_on_ms = irrigation_on_ms
    config.irrigation_wait_ms = irrigation_wait_ms
    config.config_version = next_version
    config.pending_apply = True
    config.desired_state_json = desired_state
    config.last_apply_message = f"Pendiente de aplicar revisión v{next_version}."
    session.add(
        Event(
            device=device,
            event_type="config_updated",
            description=f"Se actualizó la configuración remota a la revisión v{next_version} y quedó pendiente de aplicación.",
            source="user",
            severity="info",
            payload_json=desired_state,
        )
    )
    return config


def mark_config_applied(
    session: Session,
    device_code: str,
    payload: dict[str, Any] | None = None,
) -> DeviceConfig:
    device = get_device(session, device_code)
    config = get_or_create_config(session, device)
    payload = payload or {}
    if payload.get("config_version") is None:
        raise ValueError("El dispositivo debe confirmar 'config_version' al aplicar la configuración.")
    try:
        config_version = int(payload["config_version"])
    except (TypeError, ValueError) as exc:
        raise ValueError("El campo 'config_version' debe ser entero.") from exc

    if config_version != config.config_version:
        raise ValueError(
            f"La versión confirmada por el dispositivo ({config_version}) no coincide con la revisión pendiente actual ({config.config_version})."
        )

    result = str(payload.get("result", "ok")).strip().lower() or "ok"
    if result not in {"ok", "deferred", "rejected", "error"}:
        raise ValueError("El campo 'result' debe ser uno de: ok, deferred, rejected, error.")

    applied_at = parse_iso_datetime(payload.get("applied_at"))
    message = str(payload.get("message", "")).strip() or None

    config.last_applied_at = applied_at
    config.last_apply_result = result
    if result == "ok":
        config.last_applied_version = config_version
        config.pending_apply = False
        config.desired_state_json = None
        config.last_apply_message = message or f"El dispositivo confirmó la revisión v{config_version}."
    elif result == "deferred":
        config.pending_apply = True
        config.last_apply_message = message or f"El dispositivo pospuso la revisión v{config_version}."
    else:
        config.pending_apply = True
        config.last_apply_message = message or f"El dispositivo reportó '{result}' para la revisión v{config_version}."

    severity = "info"
    if result == "deferred":
        severity = "warning"
    elif result in {"rejected", "error"}:
        severity = "critical"

    session.add(
        Event(
            device=device,
            event_type="config_applied",
            description=(
                f"El dispositivo reportó el resultado '{result}' para la revisión v{config_version}."
            ),
            source="device",
            severity=severity,
            payload_json=payload or {"applied_at": utcnow().isoformat()},
        )
    )
    return config


def get_recent_telemetry(session: Session, device_code: str, *, limit: int = 25) -> list[dict[str, Any]]:
    device = get_device(session, device_code)
    samples = session.execute(
        select(Telemetry)
        .where(Telemetry.device_id == device.id)
        .order_by(desc(Telemetry.recorded_at), desc(Telemetry.id))
        .limit(limit)
    ).scalars().all()
    return [serialize_telemetry(sample) for sample in samples]
