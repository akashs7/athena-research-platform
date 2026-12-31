from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from config.settings import settings
from data_platform.storage.models import Base

if settings.database_url.startswith("sqlite"):
    # Make sure ./data exists so the sqlite file can be created.
    Path("data").mkdir(parents=True, exist_ok=True)
    _connect_args = {"check_same_thread": False}
else:
    _connect_args = {}

engine = create_engine(settings.database_url, connect_args=_connect_args, future=True,
                       hide_parameters=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)


def init_db() -> None:
    """Creates tables if they don't exist yet. Safe to call on every process start."""
    Base.metadata.create_all(engine)
    _ensure_feature_vector_columns()


def _ensure_feature_vector_columns() -> None:
    """Small additive migration for deployments created before sentiment
    fields existed. A full migration framework can replace this when schema
    changes become more frequent."""
    inspector = inspect(engine)
    if "feature_vectors" not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns("feature_vectors")}
    additions = {
        "news_sentiment": "FLOAT",
        "news_volume": "FLOAT",
        "research_technical": "JSON",
    }
    with engine.begin() as connection:
        for column, sql_type in additions.items():
            if column not in existing:
                connection.execute(text(f"ALTER TABLE feature_vectors ADD COLUMN {column} {sql_type}"))


@contextmanager
def get_session() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
