from __future__ import annotations

from flask import Blueprint, current_app, render_template

from plantcarer.db import get_db
from plantcarer.services.dashboard import get_dashboard_summary
from plantcarer.services.telemetry import sweep_offline_devices


dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/")
@dashboard_bp.route("/dashboard")
def index():
    session = get_db()
    sweep_offline_devices(session, current_app.config["OFFLINE_AFTER_MINUTES"])
    session.commit()
    context = get_dashboard_summary(
        session,
        offline_after_minutes=current_app.config["OFFLINE_AFTER_MINUTES"],
        priority_limit=current_app.config["DASHBOARD_PRIORITY_LIMIT"],
    )
    return render_template("dashboard/index.html", title="Dashboard", active_nav="dashboard", **context)

