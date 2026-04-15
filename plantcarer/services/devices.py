from __future__ import annotations

from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from plantcarer.models import Alert, Device, DeviceConfig, Event, Telemetry
from plantcarer.services.telemetry import get_or_create_config, refresh_device_status
from plantcarer.utils import normalize_series, relative_time, utcnow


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
        "updated_at": config.updated_at.isoformat() if config.updated_at else None,
        "desired_state_json": config.desired_state_json,
    }


def serialize_telemetry(sample: Telemetry) -> dict[str, Any]:
    return {
        "recorded_at": sample.recorded_at.isoformat(),
        "soil_humidity_pct": sample.soil_humidity_pct,
        "light_level_pct": sample.light_level_pct,
        "light_level_lux": sample.light_level_lux,
        "temperature_c": sample.temperature_c,
        "relay_on": sample.relay_on,
        "led_on": sample.led_on,
        "water_level_pct": sample.water_level_pct,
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

    desired_state = {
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
    config.pending_apply = True
    config.desired_state_json = desired_state
    session.add(
        Event(
            device=device,
            event_type="config_updated",
            description="Se actualizó la configuración remota y quedó pendiente de aplicación.",
            source="user",
            severity="info",
            payload_json=desired_state,
        )
    )
    return config


def mark_config_applied(session: Session, device_code: str) -> DeviceConfig:
    device = get_device(session, device_code)
    config = get_or_create_config(session, device)
    config.pending_apply = False
    config.desired_state_json = None
    session.add(
        Event(
            device=device,
            event_type="config_applied",
            description="El dispositivo confirmó la aplicación de la configuración remota.",
            source="device",
            severity="info",
            payload_json={"applied_at": utcnow().isoformat()},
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
