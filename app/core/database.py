import logging
from collections.abc import Callable
from typing import Any, Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


logger = logging.getLogger(__name__)
_POOL_METRICS: dict[str, int] = {
    "connect": 0,
    "checkout": 0,
    "checkin": 0,
    "invalidate": 0,
}


def _inc(metric: str) -> None:
    _POOL_METRICS[metric] = int(_POOL_METRICS.get(metric, 0)) + 1


def get_pool_metrics() -> dict[str, int]:
    return dict(_POOL_METRICS)


def _engine_event_handlers() -> dict[str, Callable[..., None]]:
    return {
        "connect": lambda *_: _inc("connect"),
        "checkout": lambda *_: _inc("checkout"),
        "checkin": lambda *_: _inc("checkin"),
        "invalidate": lambda *_: _inc("invalidate"),
    }


def create_engine_from_url(database_url: str):
    settings = get_settings()
    if database_url.startswith("sqlite"):
        engine = create_engine(
            database_url,
            connect_args={"check_same_thread": False},
            pool_pre_ping=True,
            echo=bool(settings.DB_ECHO_SQL),
        )
    else:
        connect_args: dict[str, Any] = {
            "connect_timeout": int(settings.DB_CONNECT_TIMEOUT_SECONDS),
            "application_name": str(settings.DB_APPLICATION_NAME),
        }
        statement_timeout = getattr(settings, "DB_STATEMENT_TIMEOUT_MS", None)
        if statement_timeout:
            connect_args["options"] = f"-c statement_timeout={int(statement_timeout)}"
        engine = create_engine(
            database_url,
            pool_pre_ping=True,
            pool_size=int(settings.DB_POOL_SIZE),
            max_overflow=int(settings.DB_MAX_OVERFLOW),
            pool_timeout=int(settings.DB_POOL_TIMEOUT_SECONDS),
            pool_recycle=int(settings.DB_POOL_RECYCLE_SECONDS),
            echo=bool(settings.DB_ECHO_SQL),
            connect_args=connect_args,
        )
    for name, handler in _engine_event_handlers().items():
        event.listen(engine.pool, name, handler)
    logger.info("db.engine.initialized")
    return engine


settings = get_settings()
engine = create_engine_from_url(settings.DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
