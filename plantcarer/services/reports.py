from __future__ import annotations

from datetime import timedelta
from statistics import pstdev

from sqlalchemy import select
from sqlalchemy.orm import Session

from plantcarer.models import Alert, Device, Event, Telemetry
from plantcarer.utils import safe_mean, utcnow


def _scope_matches(device: Device, selected_scopes: list[str]) -> bool:
    if not selected_scopes:
        return True
    return device.cluster in selected_scopes or device.zone in selected_scopes


def build_report_context(
    session: Session,
    *,
    period: str,
    scopes: list[str],
    include_visuals: bool,
) -> dict:
    days = 7 if period == "weekly" else 30
    start = utcnow() - timedelta(days=days)
    devices = session.execute(select(Device).order_by(Device.cluster.asc(), Device.zone.asc())).scalars().all()
    selected_devices = [device for device in devices if _scope_matches(device, scopes)]
    selected_ids = [device.id for device in selected_devices] or [0]

    samples = session.execute(
        select(Telemetry)
        .where(Telemetry.device_id.in_(selected_ids), Telemetry.recorded_at >= start)
        .order_by(Telemetry.recorded_at.asc())
    ).scalars().all()
    alerts = session.execute(
        select(Alert)
        .where(Alert.device_id.in_(selected_ids), Alert.created_at >= start)
        .order_by(Alert.created_at.desc())
    ).scalars().all()
    events = session.execute(
        select(Event)
        .where(Event.device_id.in_(selected_ids), Event.created_at >= start)
        .order_by(Event.created_at.desc())
    ).scalars().all()

    humidity_values = [sample.soil_humidity_pct for sample in samples]
    light_values = [sample.light_level_pct for sample in samples]
    temperature_values = [sample.temperature_c for sample in samples]
    stability_index = max(40.0, 100.0 - pstdev(humidity_values)) if len(humidity_values) > 1 else 96.0
    relay_on_count = sum(1 for sample in samples if sample.relay_on)
    led_on_count = sum(1 for sample in samples if sample.led_on)
    irrigation_activity_pct = round((relay_on_count / len(samples)) * 100, 1) if samples else 0.0

    performance = []
    for device in selected_devices:
        device_samples = [sample for sample in samples if sample.device_id == device.id]
        if not device_samples:
            continue
        device_alerts = [alert for alert in alerts if alert.device_id == device.id and alert.is_active]
        score = safe_mean(sample.soil_humidity_pct for sample in device_samples) - (len(device_alerts) * 8)
        performance.append((device, round(score, 1)))
    performance.sort(key=lambda item: item[1], reverse=True)

    top_performers = performance[:3]
    low_performers = list(reversed(performance[-3:])) if performance else []
    executive_summary = (
        f"Durante el periodo {period}, la red local procesó {len(samples)} lecturas sobre "
        f"{len(selected_devices)} dispositivos. La humedad media fue {safe_mean(humidity_values):.1f}% "
        f"y el índice estimado de estabilidad quedó en {stability_index:.1f}. "
        f"El relay estuvo activo en {relay_on_count} muestras."
    )

    return {
        "period": period,
        "days": days,
        "include_visuals": include_visuals,
        "scope_options": sorted({device.cluster for device in devices if device.cluster})
        + sorted({device.zone for device in devices if device.zone}),
        "selected_scopes": scopes,
        "cycle_label": utcnow().strftime("%B %Y"),
        "executive_summary": executive_summary,
        "metrics": {
            "avg_humidity": safe_mean(humidity_values),
            "avg_light": safe_mean(light_values),
            "max_temperature": max(temperature_values, default=0),
            "relay_on_count": relay_on_count,
            "led_on_count": led_on_count,
            "irrigation_activity_pct": irrigation_activity_pct,
            "sample_count": len(samples),
            "device_count": len(selected_devices),
            "active_alerts": sum(1 for alert in alerts if alert.is_active),
            "stability_index": round(stability_index, 1),
        },
        "top_performers": top_performers,
        "low_performers": low_performers,
        "incidents": alerts[:6] if alerts else events[:6],
    }
