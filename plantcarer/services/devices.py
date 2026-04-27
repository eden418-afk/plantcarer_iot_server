from __future__ import annotations

from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from plantcarer.models import Alert, Device, DeviceConfig, Event, Telemetry
from plantcarer.services.telemetry import get_or_create_config, refresh_device_status
from plantcarer.utils import normalize_series, parse_iso_datetime, relative_time, utcnow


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
    if sample is None or not isinstance(sample.raw_payload_json, dict):
        return None
    value = sample.raw_payload_json.get("config_version_applied")
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _reported_effective_config(sample: Telemetry | None) -> dict[str, int] | None:
    if sample is None or not isinstance(sample.raw_payload_json, dict):
        return None
    raw_payload = sample.raw_payload_json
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

    if config.pending_apply:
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
    raw_payload = sample.raw_payload_json if isinstance(sample.raw_payload_json, dict) else {}
    return {
        "recorded_at": sample.recorded_at.isoformat(),
        "soil_humidity_pct": sample.soil_humidity_pct,
        "light_level_pct": sample.light_level_pct,
        "light_level_lux": sample.light_level_lux,
        "temperature_c": sample.temperature_c,
        "relay_on": sample.relay_on,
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
        if status and payload["status"] != status:
            continue
        output.append(payload)
    return output


def get_device(session: Session, device_code: str) -> Device:
    device = session.execute(select(Device).where(Device.device_code == device_code)).scalar_one_or_none()
    if device is None:
        raise LookupError(f"No existe el dispositivo '{device_code}'.")
    return device


def get_device_detail(session: Session, device_code: str, *, offline_after_minutes: int) -> dict[str, Any]:
    device = get_device(session, device_code)
    refresh_device_status(session, device, offline_after_minutes)
    config = get_or_create_config(session, device)
    latest = _latest_telemetry(session, device.id)
    active_alerts = _active_alerts(session, device.id)
    events = _recent_events(session, device.id, limit=10)
    history = _telemetry_history(session, device.id, limit=16)
    humidity_series = [point.soil_humidity_pct for point in history]
    temperature_delta = 0.0
    humidity_delta = 0.0
    if len(history) >= 2:
        temperature_delta = history[-1].temperature_c - history[-2].temperature_c
        humidity_delta = history[-1].soil_humidity_pct - history[-2].soil_humidity_pct

    return {
        "device": device,
        "config": config,
        "config_sync": summarize_config_sync(config, latest),
        "latest": latest,
        "active_alerts": active_alerts,
        "events": events,
        "history": history,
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
            "led_state": latest.led_on if latest else False,
        },
    }


def update_device_config(session: Session, device_code: str, payload: dict[str, Any]) -> DeviceConfig:
    device = get_device(session, device_code)
    config = get_or_create_config(session, device)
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
