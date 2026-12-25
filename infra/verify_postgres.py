from pathlib import Path
import os

from alembic import command
from alembic.config import Config

password = Path("/run/secrets/app").read_text().strip()
os.environ["DATABASE_URL"] = f"postgresql+psycopg2://athena:{password}@db:5432/athena_market"

from data_platform.storage.db import engine, SessionLocal
from data_platform.storage.models import IndexSample
from datetime import datetime, timezone
from sqlalchemy import inspect

cfg = Config("alembic.ini")
command.upgrade(cfg, "head")
command.check(cfg)
with SessionLocal() as session:
    now = datetime.now(timezone.utc)
    sample = IndexSample(source="integration-test", observed_at=now, event_at=now,
                         simulated=True, price=25000)
    session.add(sample)
    session.flush()
    key = sample.id
    session.expire_all()
    if session.get(IndexSample, key).price != 25000:
        raise RuntimeError("readback failed")
    session.rollback()
    if session.get(IndexSample, key) is not None:
        raise RuntimeError("rollback failed")
print("Athena ORM insert/read/rollback passed:", inspect(engine).get_table_names())
