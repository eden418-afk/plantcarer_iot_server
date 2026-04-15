from __future__ import annotations

from flask import Blueprint, render_template, request

from plantcarer.db import get_db
from plantcarer.services.history import get_history_view


history_bp = Blueprint("history", __name__, url_prefix="/history")


@history_bp.route("/")
def index():
    session = get_db()
    device_code = request.args.get("device_code") or None
    variable = request.args.get("variable", "all")
    event_type = request.args.get("event_type", "all")
    days = int(request.args.get("days", "7"))
    context = get_history_view(
        session,
        device_code=device_code,
        variable=variable,
        event_type=event_type,
        days=days,
    )
    return render_template("history/index.html", title="Historial", active_nav="history", **context)

