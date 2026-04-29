from __future__ import annotations

import click
from flask import Flask

from plantcarer.blueprints.alerts import alerts_bp
from plantcarer.blueprints.api import api_bp
from plantcarer.blueprints.dashboard import dashboard_bp
from plantcarer.blueprints.devices import devices_bp
from plantcarer.blueprints.history import history_bp
from plantcarer.blueprints.reports import reports_bp
from plantcarer.blueprints.settings import settings_bp
from plantcarer.config import Config
from plantcarer.db import SessionLocal, close_db, init_db, init_engine, migrate_db
from plantcarer.services.seeding import seed_demo_data
from plantcarer.utils import format_datetime, relative_time


def create_app(config_class: type[Config] = Config) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_class)
    app.config.from_pyfile("settings.py", silent=True)
    config_class.INSTANCE_DIR.mkdir(parents=True, exist_ok=True)

    init_engine(app.config["DATABASE_URL"])
    with app.app_context():
        init_db()
        migrate_db()

    app.teardown_appcontext(close_db)
    register_blueprints(app)
    register_template_helpers(app)
    register_cli(app)
    return app


def register_blueprints(app: Flask) -> None:
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(devices_bp)
    app.register_blueprint(history_bp)
    app.register_blueprint(alerts_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(settings_bp)
    app.register_blueprint(api_bp)


def register_template_helpers(app: Flask) -> None:
    @app.context_processor
    def inject_globals():
        return {
            "app_name": app.config["APP_NAME"],
            "display_timezone": app.config["DISPLAY_TIMEZONE"],
            "navigation_items": [
                {"endpoint": "dashboard.index", "key": "dashboard", "label": "Tablero", "icon": "dashboard"},
                {"endpoint": "devices.index", "key": "devices", "label": "Dispositivos", "icon": "sensors"},
                {"endpoint": "history.index", "key": "history", "label": "Historial", "icon": "history"},
                {"endpoint": "alerts.index", "key": "alerts", "label": "Alertas", "icon": "warning"},
                {"endpoint": "reports.index", "key": "reports", "label": "Reportes", "icon": "analytics"},
                {"endpoint": "settings.index", "key": "settings", "label": "Configuración", "icon": "settings"},
            ],
        }

    @app.template_filter("datetime_local")
    def datetime_local(value, fmt: str = "%Y-%m-%d %H:%M"):
        return format_datetime(value, app.config["DISPLAY_TIMEZONE"], fmt)

    @app.template_filter("relative_time")
    def relative_time_filter(value):
        return relative_time(value, app.config["DISPLAY_TIMEZONE"])


def register_cli(app: Flask) -> None:
    @app.cli.command("seed-demo")
    @click.option("--reset/--no-reset", default=True, help="Recrea los datos demo desde cero.")
    @click.option("--devices", default=8, show_default=True, help="Número de dispositivos demo.")
    def seed_demo_command(reset: bool, devices: int):
        session = SessionLocal()
        try:
            seed_demo_data(session, reset=reset, device_count=devices)
            click.echo("Datos demo creados correctamente.")
        finally:
            session.close()
