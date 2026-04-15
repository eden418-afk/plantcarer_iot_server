from __future__ import annotations

from flask import g
from sqlalchemy import create_engine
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


def get_db():
    if "db_session" not in g:
        g.db_session = SessionLocal()
    return g.db_session


def close_db(_error=None) -> None:
    session = g.pop("db_session", None)
    if session is not None:
        session.close()
    SessionLocal.remove()

