from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from plantcarer.models import Alert, Device, Event
from plantcarer.services.telemetry import refresh_device_status
from plantcarer.utils import utcnow


def get_alerts_view(
    session: Session,
    *,
    severity: str,
    cluster: str,
    state: str,
    hours: int,
    offline_after_minutes: int,
) -> dict:
    since = utcnow() - timedelta(hours=hours)
    alerts = session.execute(
        select(Alert).join(Device).where(Alert.created_at >= since).order_by(Alert.is_active.desc(), Alert.created_at.desc())
    ).scalars().all()
    filtered = []
    for alert in alerts:
        refresh_device_status(session, alert.device, offline_after_minutes)
        if severity != "all" and alert.severity != severity:
            continue
        if state == "active" and not alert.is_active:
            continue
        if state == "resolved" and alert.is_active:
            continue
        if cluster != "all" and alert.device.cluster != cluster:
            continue
        filtered.append(alert)

    resolved_durations = [
        (alert.resolved_at - alert.created_at).total_seconds() / 60
        for alert in alerts
        if alert.resolved_at and not alert.is_active
    ]
    average_resolution = round(sum(resolved_durations) / len(resolved_durations), 1) if resolved_durations else 0
    devices = session.execute(select(Device)).scalars().all()
    active_count = sum(1 for alert in alerts if alert.is_active)
    fleet_health = 100 - min(90, active_count * 4)
    return {
        "alerts": filtered,
        "filters": {"severity": severity, "cluster": cluster, "state": state, "hours": hours},
        "clusters": sorted({device.cluster for device in devices if device.cluster}),
        "stats": {"active_count": active_count, "average_resolution": average_resolution, "fleet_health": fleet_health},
    }


def resolve_alert(session: Session, alert_id: int, *, offline_after_minutes: int) -> Alert:
    alert = session.execute(select(Alert).where(Alert.id == alert_id)).scalar_one_or_none()
    if alert is None:
        raise LookupError("La alerta solicitada no existe.")
    if alert.is_active:
        alert.is_active = False
        alert.resolved_at = utcnow()
        session.add(
            Event(
                device=alert.device,
                event_type="alert_confirmed",
                description=f"La alerta '{alert.title}' fue confirmada y cerrada desde la interfaz web.",
                source="user",
                severity=alert.severity,
                payload_json={"alert_id": alert.id, "category": alert.category},
            )
        )
    refresh_device_status(session, alert.device, offline_after_minutes)
    return alert
