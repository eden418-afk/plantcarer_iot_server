from __future__ import annotations

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for

from plantcarer.db import get_db
from plantcarer.services.alerts import get_alerts_view, resolve_alert


alerts_bp = Blueprint("alerts", __name__, url_prefix="/alerts")


@alerts_bp.route("/")
def index():
    session = get_db()
    severity = request.args.get("severity", "all")
    cluster = request.args.get("cluster", "all")
    state = request.args.get("state", "active")
    hours = int(request.args.get("hours", "24"))
    context = get_alerts_view(
        session,
        severity=severity,
        cluster=cluster,
        state=state,
        hours=hours,
        offline_after_minutes=current_app.config["OFFLINE_AFTER_MINUTES"],
    )
    return render_template("alerts/index.html", title="Alertas", active_nav="alerts", **context)


@alerts_bp.post("/<int:alert_id>/resolve")
def resolve(alert_id: int):
    session = get_db()
    try:
        resolve_alert(
            session,
            alert_id,
            offline_after_minutes=current_app.config["OFFLINE_AFTER_MINUTES"],
        )
        session.commit()
        flash("La alerta fue confirmada y cerrada.", "success")
    except LookupError as exc:
        session.rollback()
        flash(str(exc), "error")
    return redirect(url_for("alerts.index", **request.args))
