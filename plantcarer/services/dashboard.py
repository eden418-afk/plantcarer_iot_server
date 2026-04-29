from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from plantcarer.models import Alert, Device, Event, Telemetry
from plantcarer.services.devices import get_device_detail
from plantcarer.services.telemetry import refresh_device_status
from plantcarer.utils import normalize_series, safe_mean, utcnow


def _latest_sample_map(session: Session) -> dict[int, Telemetry]:
    latest: dict[int, Telemetry] = {}
    device_ids = session.execute(select(Device.id)).scalars().all()
    for device_id in device_ids:
        sample = session.execute(
            select(Telemetry)
            .where(Telemetry.device_id == device_id)
            .order_by(Telemetry.recorded_at.desc(), Telemetry.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        if sample:
            latest[device_id] = sample
    return latest


def get_dashboard_summary(session: Session, *, offline_after_minutes: int, priority_limit: int) -> dict:
    devices = session.execute(select(Device).order_by(Device.updated_at.desc())).scalars().all()
    latest_samples = _latest_sample_map(session)
    active_alerts = session.execute(
        select(Alert).where(Alert.is_active.is_(True)).order_by(Alert.created_at.desc())
    ).scalars().all()

    for device in devices:
        refresh_device_status(session, device, offline_after_minutes)

    online_count = sum(1 for device in devices if device.status == "online")
    active_irrigations = sum(
        1 for device in devices if latest_samples.get(device.id) and latest_samples[device.id].relay_on
    )
    config_attention_count = 0
    estimated_water_liters = 0.0
    for device in devices:
        sample = latest_samples.get(device.id)
        config = device.config
        if sample and config and sample.relay_on:
            estimated_water_liters += max(0.5, (config.irrigation_on_ms / 1000.0) * 0.08)

    priority_cards = []
    for device in devices:
        detail = get_device_detail(session, device.device_code, offline_after_minutes=offline_after_minutes)
        latest = detail["latest"]
        alerts_count = len(detail["active_alerts"])
        config_sync = detail["config_sync"]
        risk_score = alerts_count * 10
        if latest:
            if latest.soil_humidity_pct < detail["config"].humidity_threshold:
                risk_score += 20
            if latest.water_level_pct is not None and latest.water_level_pct <= 15:
                risk_score += 30
            if latest.relay_on:
                risk_score += 10
        if config_sync["state"] in {"pending", "reported_mismatch"}:
            risk_score += 12
            config_attention_count += 1
        elif config_sync["state"] in {"desynced", "attention"}:
            risk_score += 22
            config_attention_count += 1
        priority_cards.append(
            {
                "device": detail["device"],
                "config": detail["config"],
                "config_sync": config_sync,
                "latest": latest,
                "alerts": detail["active_alerts"],
                "risk_score": risk_score,
            }
        )
    priority_cards.sort(key=lambda card: card["risk_score"], reverse=True)

    seven_days_ago = utcnow() - timedelta(days=7)
    recent_samples = session.execute(
        select(Telemetry).where(Telemetry.recorded_at >= seven_days_ago).order_by(Telemetry.recorded_at.asc())
    ).scalars().all()
    humidity_by_day: dict[str, list[float]] = defaultdict(list)
    alerts_by_day: dict[str, int] = defaultdict(int)
    for sample in recent_samples:
        humidity_by_day[sample.recorded_at.strftime("%d/%m")].append(sample.soil_humidity_pct)
    for alert in active_alerts:
        alerts_by_day[alert.created_at.strftime("%d/%m")] += 1
    day_labels = sorted(set(humidity_by_day) | set(alerts_by_day))
    humidity_values = [safe_mean(humidity_by_day[label]) for label in day_labels] if day_labels else []
    alert_values = [alerts_by_day[label] for label in day_labels] if day_labels else []
    recent_events = session.execute(select(Event).order_by(Event.created_at.desc()).limit(8)).scalars().all()

    return {
        "kpis": {
            "total_devices": len(devices),
            "online_devices": online_count,
            "active_alerts": len(active_alerts),
            "active_irrigations": active_irrigations,
            "estimated_water_liters": round(estimated_water_liters, 1),
            "config_attention": config_attention_count,
        },
        "priority_cards": priority_cards[:priority_limit],
        "critical_alerts": active_alerts[:5],
        "recent_events": recent_events,
        "analytics": {
            "labels": day_labels,
            "humidity_avg": humidity_values,
            "humidity_bars": normalize_series(humidity_values, floor=16),
            "alert_frequency": alert_values,
            "alert_bars": normalize_series(alert_values or [0], floor=12),
        },
    }
