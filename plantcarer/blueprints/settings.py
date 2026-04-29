from __future__ import annotations

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for

from plantcarer.db import get_db
from plantcarer.services.devices import get_device_detail, list_devices, update_device_config
from plantcarer.services.telemetry import sweep_offline_devices


settings_bp = Blueprint("settings", __name__, url_prefix="/settings")


@settings_bp.route("/")
def index():
    session = get_db()
    devices = list_devices(
        session,
        search=None,
        status=None,
        offline_after_minutes=current_app.config["OFFLINE_AFTER_MINUTES"],
    )
    if devices:
        return redirect(url_for("settings.detail", device_code=devices[0]["device_code"]))
    return render_template("settings/empty.html", title="Configuración", active_nav="settings")


@settings_bp.route("/<device_code>", methods=["GET", "POST"])
def detail(device_code: str):
    session = get_db()
    if request.method == "POST":
        try:
            config = update_device_config(
                session,
                device_code,
                {
                    "humidity_threshold": request.form["humidity_threshold"],
                    "light_threshold": request.form["light_threshold"],
                    "irrigation_on_ms": request.form["irrigation_on_ms"],
                    "irrigation_wait_ms": request.form["irrigation_wait_ms"],
                },
            )
            session.commit()
            flash(
                f"Configuración registrada. Revisión objetivo: v{config.config_version}. El dispositivo la confirmará en su próxima sincronización.",
                "success",
            )
            return redirect(url_for("settings.detail", device_code=device_code))
        except (LookupError, ValueError) as exc:
            session.rollback()
            flash(str(exc), "error")

    sweep_offline_devices(session, current_app.config["OFFLINE_AFTER_MINUTES"])
    session.commit()
    detail = get_device_detail(
        session,
        device_code,
        offline_after_minutes=current_app.config["OFFLINE_AFTER_MINUTES"],
    )
    return render_template("settings/detail.html", title="Configuración remota", active_nav="settings", **detail)
