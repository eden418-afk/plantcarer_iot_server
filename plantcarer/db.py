from __future__ import annotations

from flask import g
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, scoped_session, sessionmaker


Base = declarative_base()
SessionLocal = scoped_session(
    sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, future=True)
)
_engine = None


def init_engine(database_url: str):
    global _engine
    connect_args = {}
    if database_url.startswith("sqlite:///"):
        connect_args["check_same_thread"] = False
    _engine = create_engine(database_url, future=True, connect_args=connect_args)
    SessionLocal.configure(bind=_engine)
    return _engine


def init_db() -> None:
    if _engine is None:
        raise RuntimeError("Database engine has not been initialized.")
    Base.metadata.create_all(bind=_engine)


def migrate_db() -> None:
    if _engine is None:
        raise RuntimeError("Database engine has not been initialized.")

    inspector = inspect(_engine)
    if not inspector.has_table("device_configs"):
        return

    columns = {column["name"] for column in inspector.get_columns("device_configs")}
    statements: list[str] = []
    if "config_version" not in columns:
        statements.append("ALTER TABLE device_configs ADD COLUMN config_version INTEGER NOT NULL DEFAULT 1")
    if "last_applied_version" not in columns:
        statements.append("ALTER TABLE device_configs ADD COLUMN last_applied_version INTEGER NOT NULL DEFAULT 1")
    if "last_applied_at" not in columns:
        statements.append("ALTER TABLE device_configs ADD COLUMN last_applied_at DATETIME")
    if "last_apply_result" not in columns:
        statements.append("ALTER TABLE device_configs ADD COLUMN last_apply_result VARCHAR(32)")
    if "last_apply_message" not in columns:
        statements.append("ALTER TABLE device_configs ADD COLUMN last_apply_message TEXT")

    with _engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
        connection.execute(
            text(
                """
                UPDATE device_configs
                SET
                    config_version = COALESCE(config_version, 1),
                    last_applied_version = COALESCE(
                        last_applied_version,
                        CASE WHEN pending_apply = 1 THEN 0 ELSE COALESCE(config_version, 1) END
                    ),
                    last_applied_at = COALESCE(
                        last_applied_at,
                        CASE WHEN pending_apply = 1 THEN NULL ELSE updated_at END
                    ),
                    last_apply_result = COALESCE(
                        last_apply_result,
                        CASE WHEN pending_apply = 1 THEN NULL ELSE 'assumed' END
                    ),
                    last_apply_message = COALESCE(
                        last_apply_message,
                        CASE
                            WHEN pending_apply = 1 THEN 'Configuración pendiente de confirmación por el dispositivo.'
                            ELSE 'Configuración base asumida como vigente.'
                        END
                    )
                """
            )
        )


def get_db():
    if "db_session" not in g:
        g.db_session = SessionLocal()
    return g.db_session


def close_db(_error=None) -> None:
    session = g.pop("db_session", None)
    if session is not None:
        session.close()
    SessionLocal.remove()
