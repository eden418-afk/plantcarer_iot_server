from __future__ import annotations

from flask import Blueprint, Response, render_template, request

from plantcarer.db import get_db
from plantcarer.services.reports import build_report_context


reports_bp = Blueprint("reports", __name__, url_prefix="/reports")


def _report_filters():
    period = request.args.get("period", "monthly")
    scopes = request.args.getlist("scope")
    include_visuals = request.args.get("include_visuals", "1") == "1"
    return period, scopes, include_visuals


@reports_bp.route("/")
def index():
    session = get_db()
    period, scopes, include_visuals = _report_filters()
    context = build_report_context(
        session,
        period=period,
        scopes=scopes,
        include_visuals=include_visuals,
    )
    return render_template("reports/index.html", title="Reportes", active_nav="reports", **context)


@reports_bp.route("/print")
def print_view():
    session = get_db()
    period, scopes, include_visuals = _report_filters()
    context = build_report_context(
        session,
        period=period,
        scopes=scopes,
        include_visuals=include_visuals,
    )
    return render_template("reports/printable.html", title="Reporte imprimible", **context)


@reports_bp.route("/export.html")
def export_html():
    session = get_db()
    period, scopes, include_visuals = _report_filters()
    context = build_report_context(
        session,
        period=period,
        scopes=scopes,
        include_visuals=include_visuals,
    )
    html = render_template("reports/printable.html", title="Reporte HTML", **context)
    filename = f"plantcarer-report-{period}.html"
    return Response(
        html,
        mimetype="text/html",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

