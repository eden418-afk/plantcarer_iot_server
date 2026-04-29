from __future__ import annotations

from http import HTTPStatus

from flask import Blueprint, current_app, jsonify, request

from plantcarer.db import get_db
from plantcarer.services.devices import get_device, get_recent_telemetry, list_devices, mark_config_applied
from plantcarer.services.telemetry import get_or_create_config, ingest_telemetry
from plantcarer.utils import utcnow


api_bp = Blueprint("api", __name__, url_prefix="/api/v1")


def api_success(data, status: int = 200):
    return jsonify({"ok": True, "data": data}), status


def api_error(code: str, message: str, status: int):
    return jsonify({"ok": False, "error": {"code": code, "message": message}}), status


@api_bp.errorhandler(LookupError)
def handle_lookup_error(error):
    return api_error("not_found", str(error), HTTPStatus.NOT_FOUND)


@api_bp.errorhandler(ValueError)
def handle_value_error(error):
    return api_error("validation_error", str(error), HTTPStatus.BAD_REQUEST)


@api_bp.post("/telemetry")
def post_telemetry():
    session = get_db()
    payload = request.get_json(silent=True) or {}
    result = ingest_telemetry(
        session,
        payload,
        offline_after_minutes=current_app.config["OFFLINE_AFTER_MINUTES"],
        temp_high_threshold_c=current_app.config["TEMP_HIGH_THRESHOLD_C"],
        water_low_threshold_pct=current_app.config["WATER_LOW_THRESHOLD_PCT"],
    )
    device = get_device(session, result["device_code"])
    config = get_or_create_config(session, device)
    config_pending = None
    if config.pending_apply:
        config_pending = {
            "config_version": config.config_version,
            "humidity_threshold": config.humidity_threshold,
            "light_threshold": config.light_threshold,
            "irrigation_on_ms": config.irrigation_on_ms,
            "irrigation_wait_ms": config.irrigation_wait_ms,
            "updated_at": config.updated_at.isoformat() if config.updated_at else None,
        }
    session.commit()
    alerts = [
        {"id": alert.id, "severity": alert.severity, "title": alert.title, "category": alert.category}
        for alert in result["alerts_active"]
    ]
    return api_success(
        {
            "device_code": result["device_code"],
            "recorded_at": result["recorded_at"],
            "status": result["status"],
            "pending_apply": result["pending_apply"],
            "server_time": utcnow().isoformat(),
            "poll_after_ms": current_app.config["DEVICE_POLL_AFTER_MS"],
            "config_pending": config_pending,
            "alerts_active": alerts,
        },
        status=HTTPStatus.CREATED,
    )


@api_bp.get("/devices")
def get_devices():
    session = get_db()
    devices = list_devices(
        session,
        search=request.args.get("q"),
        status=request.args.get("status"),
        offline_after_minutes=current_app.config["OFFLINE_AFTER_MINUTES"],
    )
    for device in devices:
        if device["last_seen_at"] is not None:
            device["last_seen_at"] = device["last_seen_at"].isoformat()
    return api_success(devices)


@api_bp.get("/devices/<device_code>/config")
def get_device_config(device_code: str):
    session = get_db()
    device = get_device(session, device_code)
    config = get_or_create_config(session, device)
    return api_success(
        {
            "device_code": device.device_code,
            "pending_apply": config.pending_apply,
            "config": {
                "config_version": config.config_version,
                "humidity_threshold": config.humidity_threshold,
                "light_threshold": config.light_threshold,
                "irrigation_on_ms": config.irrigation_on_ms,
                "irrigation_wait_ms": config.irrigation_wait_ms,
                "last_applied_version": config.last_applied_version,
                "last_applied_at": config.last_applied_at.isoformat() if config.last_applied_at else None,
                "last_apply_result": config.last_apply_result,
                "last_apply_message": config.last_apply_message,
                "desired_state_json": config.desired_state_json,
                "updated_at": config.updated_at.isoformat() if config.updated_at else None,
            },
        }
    )


@api_bp.post("/devices/<device_code>/config/applied")
def post_config_applied(device_code: str):
    session = get_db()
    payload = request.get_json(silent=True) or None
    config = mark_config_applied(session, device_code, payload=payload)
    session.commit()
    return api_success(
        {
            "device_code": device_code,
            "config_version": config.config_version,
            "last_applied_version": config.last_applied_version,
            "last_applied_at": config.last_applied_at.isoformat() if config.last_applied_at else None,
            "last_apply_result": config.last_apply_result,
            "last_apply_message": config.last_apply_message,
            "pending_apply": config.pending_apply,
            "updated_at": config.updated_at.isoformat() if config.updated_at else None,
        }
    )


@api_bp.get("/devices/<device_code>/telemetry/recent")
def get_recent_device_telemetry(device_code: str):
    session = get_db()
    limit = int(request.args.get("limit", "25"))
    limit = max(1, min(limit, 200))
    telemetry = get_recent_telemetry(session, device_code, limit=limit)
    return api_success({"device_code": device_code, "items": telemetry})
