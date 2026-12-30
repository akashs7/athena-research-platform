from pathlib import Path
import os

from alembic import command
from alembic.config import Config

password = Path("/run/secrets/app").read_text().strip()
os.environ["DATABASE_URL"] = f"postgresql+psycopg2://athena:{password}@db:5432/athena_market"

from data_platform.storage.db import engine, SessionLocal
from data_platform.storage.models import IndexAnomaly, IndexSample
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
    anomaly = IndexAnomaly(source="integration-test", observed_at=now, event_at=now,
                           simulated=True, attempt=1, retried=False, reason="nonpositive",
                           response={"value": 0}, raw_payload=b"\x00\xff")
    session.add(anomaly)
    session.flush()
    key = sample.id
    anomaly_key = anomaly.id
    session.expire_all()
    if anomaly.raw_payload != b"\x00\xff" or anomaly.response != {"value": 0}:
        raise RuntimeError("index anomaly readback failed")
    if session.get(IndexSample, key).price != 25000:
        raise RuntimeError("readback failed")
    session.rollback()
    if session.get(IndexSample, key) is not None or session.get(IndexAnomaly, anomaly_key) is not None:
        raise RuntimeError("rollback failed")
print("Athena ORM insert/read/rollback passed:", inspect(engine).get_table_names())
