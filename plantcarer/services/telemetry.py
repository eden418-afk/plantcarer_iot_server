from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from plantcarer.models import Alert, Device, DeviceConfig, Event, Telemetry
from plantcarer.utils import parse_iso_datetime, utcnow


DEFAULT_CONFIG = {
    "humidity_threshold": 30.0,
    "light_threshold": 20.0,
    "irrigation_on_ms": 3000,
    "irrigation_wait_ms": 5000,
}


def _coerce_float(value: Any, field: str, minimum: float | None = None, maximum: float | None = None) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"El campo '{field}' debe ser numérico.") from exc
    if minimum is not None and numeric < minimum:
        raise ValueError(f"El campo '{field}' debe ser >= {minimum}.")
    if maximum is not None and numeric > maximum:
        raise ValueError(f"El campo '{field}' debe ser <= {maximum}.")
    return numeric


def _coerce_temperature_c(value: Any, field: str = "temperature_c") -> float:
    numeric = _coerce_float(value, field, -127, 125)
    if numeric <= -100:
        return numeric
    if numeric < -55:
        raise ValueError(f"El campo '{field}' debe ser >= -55 o usar un valor de error <= -100.")
    return numeric


def _coerce_bool(value: Any, field: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "si"}:
            return True
        if normalized in {"false", "0", "no"}:
            return False
    raise ValueError(f"El campo '{field}' debe ser booleano.")


def _display_name_from_code(device_code: str) -> str:
    return device_code.replace("_", " ").replace("-", " ").title()


def validate_telemetry_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("El cuerpo debe ser un objeto JSON.")
    device_code = str(payload.get("device_code", "")).strip()
    if not device_code:
        raise ValueError("El campo 'device_code' es obligatorio.")
    validated = {
        "device_code": device_code,
        "soil_humidity_pct": _coerce_float(payload.get("soil_humidity_pct"), "soil_humidity_pct", 0, 100),
        "light_level_pct": _coerce_float(payload.get("light_level_pct"), "light_level_pct", 0, 100),
        "temperature_c": _coerce_temperature_c(payload.get("temperature_c"), "temperature_c"),
        "relay_on": _coerce_bool(payload.get("relay_on"), "relay_on"),
        "led_on": _coerce_bool(payload.get("led_on"), "led_on"),
        "timestamp": parse_iso_datetime(payload.get("timestamp")),
        "light_level_lux": None,
        "water_level_pct": None,
        "battery_pct": None,
        "firmware_version": None,
    }
    if payload.get("light_level_lux") is not None:
        validated["light_level_lux"] = _coerce_float(payload.get("light_level_lux"), "light_level_lux", 0)
    if payload.get("water_level_pct") is not None:
        validated["water_level_pct"] = _coerce_float(payload.get("water_level_pct"), "water_level_pct", 0, 100)
    if payload.get("battery_pct") is not None:
        validated["battery_pct"] = _coerce_float(payload.get("battery_pct"), "battery_pct", 0, 100)
    if payload.get("firmware_version"):
        validated["firmware_version"] = str(payload["firmware_version"]).strip()
    return validated


def _expected_effective_config(config: DeviceConfig) -> dict[str, int]:
    return {
        "config_version": int(config.config_version),
        "humidity_threshold": int(round(config.humidity_threshold)),
        "light_threshold": int(round(config.light_threshold)),
        "irrigation_on_ms": int(config.irrigation_on_ms),
        "irrigation_wait_ms": int(config.irrigation_wait_ms),
    }


def _reported_config_version(payload: dict[str, Any]) -> int | None:
    value = payload.get("config_version_applied")
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _reported_effective_config(payload: dict[str, Any]) -> dict[str, int] | None:
    config_node = payload.get("effective_config")
    if not isinstance(config_node, dict):
        return None
    try:
        return {
            "config_version": int(config_node.get("config_version", payload.get("config_version_applied"))),
            "humidity_threshold": int(config_node["humidity_threshold"]),
            "light_threshold": int(config_node["light_threshold"]),
            "irrigation_on_ms": int(config_node["irrigation_on_ms"]),
            "irrigation_wait_ms": int(config_node["irrigation_wait_ms"]),
        }
    except (KeyError, TypeError, ValueError):
        return None


def _telemetry_confirms_target_config(config: DeviceConfig, payload: dict[str, Any]) -> bool:
    reported_version = _reported_config_version(payload)
    if reported_version != config.config_version:
        return False
    expected = _expected_effective_config(config)
    reported = _reported_effective_config(payload)
    if reported is None:
        return False
    return all(reported.get(key) == expected.get(key) for key in expected)


def reconcile_config_from_telemetry(
    session: Session,
    device: Device,
    config: DeviceConfig,
    payload: dict[str, Any],
    *,
    observed_at,
) -> bool:
    if not _telemetry_confirms_target_config(config, payload):
        return False

    already_current = (
        not config.pending_apply
        and config.last_applied_version == config.config_version
        and config.last_apply_result == "ok"
    )
    config.pending_apply = False
    config.last_applied_version = config.config_version
    config.last_applied_at = observed_at
    config.last_apply_result = "ok"
    config.desired_state_json = None
    config.last_apply_message = f"El nodo reporto por telemetria la revision v{config.config_version} en operacion."

    if already_current:
        return False

    _record_event(
        session,
        device,
        "config_reconciled",
        f"El servidor reconcilio la revision v{config.config_version} usando la telemetria del nodo.",
        "system",
        severity="info",
        payload={"config_version": config.config_version, "observed_at": observed_at.isoformat()},
    )
    return True


def ensure_device(session: Session, device_code: str) -> Device:
    device = session.execute(select(Device).where(Device.device_code == device_code)).scalar_one_or_none()
    if device:
        return device
    device = Device(
        device_code=device_code,
        name=_display_name_from_code(device_code),
        zone="Sin asignar",
        cluster="Red local",
        location="LAN / WiFi local",
        status="online",
        notes="Nodo registrado automáticamente desde la API de telemetría.",
    )
    session.add(device)
    session.flush()
    get_or_create_config(session, device)
    return device


def ensure_device(session: Session, device_code: str) -> Device:
    device = session.execute(select(Device).where(Device.device_code == device_code)).scalar_one_or_none()
    if device:
        return device
    device = Device(
        device_code=device_code,
        name=device_code,
        zone=None,
        cluster=None,
        location=None,
        status="online",
        notes=None,
    )
    session.add(device)
    session.flush()
    get_or_create_config(session, device)
    return device


def get_or_create_config(session: Session, device: Device) -> DeviceConfig:
    if device.config is not None:
        return device.config
    config = DeviceConfig(
        device=device,
        config_version=1,
        last_applied_version=1,
        last_applied_at=utcnow(),
        last_apply_result="assumed",
        last_apply_message="Configuración base inicial asumida como vigente.",
        **DEFAULT_CONFIG,
    )
    session.add(config)
    session.flush()
    return config


def _record_event(
    session: Session,
    device: Device,
    event_type: str,
    description: str,
    source: str,
    severity: str | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    session.add(
        Event(
            device=device,
            event_type=event_type,
            description=description,
            source=source,
            severity=severity,
            payload_json=payload,
        )
    )


def _sync_alert(
    session: Session,
    device: Device,
    *,
    category: str,
    triggered: bool,
    severity: str,
    title: str,
    description: str,
    recommended_action: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    active_alert = session.execute(
        select(Alert).where(
            Alert.device_id == device.id,
            Alert.category == category,
            Alert.is_active.is_(True),
        )
    ).scalar_one_or_none()

    if triggered and active_alert is None:
        session.add(
            Alert(
                device=device,
                severity=severity,
                category=category,
                title=title,
                description=description,
                recommended_action=recommended_action,
                is_active=True,
                metadata_json=metadata,
            )
        )
        _record_event(
            session,
            device,
            "alert_triggered",
            f"{title}. {description}",
            "system",
            severity=severity,
            payload={"category": category, "metadata": metadata},
        )
        return

    if triggered and active_alert is not None:
        active_alert.severity = severity
        active_alert.title = title
        active_alert.description = description
        active_alert.recommended_action = recommended_action
        active_alert.metadata_json = metadata
        return

    if not triggered and active_alert is not None:
        active_alert.is_active = False
        active_alert.resolved_at = utcnow()
        _record_event(
            session,
            device,
            "alert_resolved",
            f"Se resolvió la alerta '{active_alert.title}'.",
            "system",
            severity=active_alert.severity,
            payload={"category": active_alert.category},
        )


def refresh_device_status(session: Session, device: Device, offline_after_minutes: int) -> None:
    cutoff = utcnow() - timedelta(minutes=offline_after_minutes)
    if device.last_seen_at is None or device.last_seen_at < cutoff:
        device.status = "offline"
    else:
        device.status = "online"


def evaluate_alerts(
    session: Session,
    device: Device,
    telemetry: Telemetry,
    config: DeviceConfig,
    *,
    temp_high_threshold_c: float,
    water_low_threshold_pct: float,
) -> None:
    _sync_alert(
        session,
        device,
        category="humidity_low",
        triggered=telemetry.soil_humidity_pct < config.humidity_threshold,
        severity="warning",
        title=f"Humedad bajo umbral en {device.name}",
        description=(
            f"Humedad actual {telemetry.soil_humidity_pct:.1f}% por debajo del "
            f"umbral configurado de {config.humidity_threshold:.1f}%."
        ),
        recommended_action="Verificar sustrato y duración del siguiente ciclo de riego.",
        metadata={"current": telemetry.soil_humidity_pct, "threshold": config.humidity_threshold},
    )
    _sync_alert(
        session,
        device,
        category="temp_high",
        triggered=telemetry.temperature_c >= temp_high_threshold_c,
        severity="warning",
        title=f"Temperatura elevada en {device.name}",
        description=(
            f"Temperatura detectada de {telemetry.temperature_c:.1f} °C, por encima del "
            f"límite operativo de {temp_high_threshold_c:.1f} °C."
        ),
        recommended_action="Revisar ventilación, sombreado y frecuencia de sincronización del nodo.",
        metadata={"current": telemetry.temperature_c, "threshold": temp_high_threshold_c},
    )
    _sync_alert(
        session,
        device,
        category="water_low",
        triggered=telemetry.water_level_pct is not None and telemetry.water_level_pct <= water_low_threshold_pct,
        severity="critical",
        title=f"Reserva de agua baja en {device.name}",
        description=(
            f"El nivel de agua reportado es {telemetry.water_level_pct:.1f}%."
            if telemetry.water_level_pct is not None
            else "El nivel de agua reportado es crítico."
        ),
        recommended_action="Recargar depósito y revisar el circuito de bombeo antes del siguiente ciclo.",
        metadata={"current": telemetry.water_level_pct, "threshold": water_low_threshold_pct},
    )


def sweep_offline_devices(session: Session, offline_after_minutes: int) -> None:
    cutoff = utcnow() - timedelta(minutes=offline_after_minutes)
    devices = session.execute(select(Device)).scalars().all()
    for device in devices:
        is_offline = device.last_seen_at is None or device.last_seen_at < cutoff
        description = (
            f"Último reporte: {device.last_seen_at.isoformat()}" if device.last_seen_at else "Sin reportes todavía."
        )
        _sync_alert(
            session,
            device,
            category="offline",
            triggered=is_offline,
            severity="critical",
            title=f"Dispositivo fuera de línea: {device.name}",
            description=f"{description} Ventana máxima esperada: {offline_after_minutes} minutos.",
            recommended_action="Confirmar energía, red WiFi/hotspot local y reiniciar el nodo si es necesario.",
            metadata={"last_seen_at": device.last_seen_at.isoformat() if device.last_seen_at else None},
        )
        refresh_device_status(session, device, offline_after_minutes)


def ingest_telemetry(
    session: Session,
    payload: dict[str, Any],
    *,
    offline_after_minutes: int,
    temp_high_threshold_c: float,
    water_low_threshold_pct: float,
) -> dict[str, Any]:
    validated = validate_telemetry_payload(payload)
    device = ensure_device(session, validated["device_code"])
    config = get_or_create_config(session, device)
    last_sample = session.execute(
        select(Telemetry)
        .where(Telemetry.device_id == device.id)
        .order_by(Telemetry.recorded_at.desc(), Telemetry.id.desc())
        .limit(1)
    ).scalar_one_or_none()

    telemetry = Telemetry(
        device=device,
        recorded_at=validated["timestamp"],
        soil_humidity_pct=validated["soil_humidity_pct"],
        light_level_pct=validated["light_level_pct"],
        light_level_lux=validated["light_level_lux"],
        temperature_c=validated["temperature_c"],
        relay_on=validated["relay_on"],
        led_on=validated["led_on"],
        water_level_pct=validated["water_level_pct"],
        raw_payload_json=payload,
    )
    session.add(telemetry)

    if last_sample is not None and last_sample.relay_on != telemetry.relay_on:
        _record_event(
            session,
            device,
            "relay_state_changed",
            f"Riego cambió a {'ACTIVO' if telemetry.relay_on else 'INACTIVO'}.",
            "device",
            severity="info",
            payload={"from": last_sample.relay_on, "to": telemetry.relay_on},
        )
    if last_sample is not None and last_sample.led_on != telemetry.led_on:
        _record_event(
            session,
            device,
            "led_state_changed",
            f"Iluminación cambió a {'ACTIVA' if telemetry.led_on else 'INACTIVA'}.",
            "device",
            severity="info",
            payload={"from": last_sample.led_on, "to": telemetry.led_on},
        )

    device.last_seen_at = telemetry.recorded_at
    device.status = "online"
    if validated["battery_pct"] is not None:
        device.battery_pct = validated["battery_pct"]
    if validated["firmware_version"] is not None:
        device.firmware_version = validated["firmware_version"]
    reconcile_config_from_telemetry(
        session,
        device,
        config,
        payload,
        observed_at=telemetry.recorded_at,
    )

    evaluate_alerts(
        session,
        device,
        telemetry,
        config,
        temp_high_threshold_c=temp_high_threshold_c,
        water_low_threshold_pct=water_low_threshold_pct,
    )
    sweep_offline_devices(session, offline_after_minutes)
    session.flush()

    return {
        "device_code": device.device_code,
        "recorded_at": telemetry.recorded_at.isoformat(),
        "status": device.status,
        "pending_apply": bool(config.pending_apply),
        "alerts_active": session.execute(
            select(Alert).where(Alert.device_id == device.id, Alert.is_active.is_(True))
        ).scalars().all(),
    }
