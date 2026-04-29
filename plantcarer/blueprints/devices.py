from __future__ import annotations

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for

from plantcarer.db import get_db
from plantcarer.services.devices import delete_device, get_device_detail, list_devices
from plantcarer.services.telemetry import sweep_offline_devices


devices_bp = Blueprint("devices", __name__, url_prefix="/devices")


@devices_bp.route("/")
def index():
    session = get_db()
    sweep_offline_devices(session, current_app.config["OFFLINE_AFTER_MINUTES"])
    session.commit()
    search = request.args.get("q", "").strip()
    status = request.args.get("status", "").strip() or None
    if status == "all":
        status = None
    devices = list_devices(
        session,
        search=search,
        status=status,
        offline_after_minutes=current_app.config["OFFLINE_AFTER_MINUTES"],
    )
    return render_template(
        "devices/index.html",
        title="Dispositivos",
        active_nav="devices",
        devices=devices,
        filters={"q": search, "status": status or "all"},
    )


@devices_bp.route("/<device_code>")
def detail(device_code: str):
    session = get_db()
    sweep_offline_devices(session, current_app.config["OFFLINE_AFTER_MINUTES"])
    session.commit()
    window_value = request.args.get("window_value", type=int)
    window_unit = request.args.get("window_unit", "").strip() or None
    detail = get_device_detail(
        session,
        device_code,
        offline_after_minutes=current_app.config["OFFLINE_AFTER_MINUTES"],
        window_value=window_value,
        window_unit=window_unit,
    )
    return render_template("devices/detail.html", title=detail["device"].name, active_nav="devices", **detail)


@devices_bp.post("/<device_code>/delete")
def delete(device_code: str):
    session = get_db()
    try:
        device = delete_device(session, device_code)
        device_name = device.name
        session.commit()
        flash(f"El dispositivo '{device_name}' fue eliminado junto con su telemetria, alertas y configuracion.", "success")
    except LookupError as exc:
        session.rollback()
        flash(str(exc), "error")
    return redirect(url_for("devices.index"))
