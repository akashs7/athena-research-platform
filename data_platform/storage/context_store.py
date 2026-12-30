"""Append-only external snapshots and migration from legacy daily reports."""
import json
from datetime import date, datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from data_platform.storage.models import ContextSnapshot

table = ContextSnapshot.__table__


def _query(day):
    return select(table.c.payload).where(table.c.trading_day == date.fromisoformat(day))


def latest(conn, day):
    return conn.scalar(_query(day).order_by(table.c.observed_at.desc()).limit(1))


def load_day(session, day):
    return session.scalars(_query(day).order_by(table.c.observed_at)).all()


def recent(session, day, earliest, now):
    return session.scalars(_query(day).where(table.c.observed_at.between(earliest, now))
                           .order_by(table.c.observed_at)).all()


def save(conn, day, snapshot):
    """Allow identical reimports, but never replace an observation with changed data."""
    observed = datetime.fromisoformat(snapshot["observed"])
    if observed.utcoffset() is None or not isinstance(snapshot["news"], list) or not isinstance(snapshot["markets"], dict):
        raise ValueError("Invalid context snapshot")
    observed = observed.astimezone(timezone.utc)
    json.dumps(snapshot, allow_nan=False)
    insert = pg_insert if conn.dialect.name == "postgresql" else sqlite_insert
    result = conn.execute(insert(table).values(trading_day=date.fromisoformat(day),
                          observed_at=observed, payload=snapshot).on_conflict_do_nothing())
    if result.rowcount:
        return 1
    if conn.scalar(_query(day).where(table.c.observed_at == observed)) != snapshot:
        raise ValueError(f"Conflicting context snapshot at {observed.isoformat()}")
    return 0


def prepare(market, folder):
    """Create the store and import original snapshots before the first live poll."""
    imported = 0
    with market.begin() as conn:
        table.create(conn, checkfirst=True)
        if conn.dialect.name == "postgresql" and conn.scalar(text("SELECT to_regrole('athena_monitor') IS NOT NULL")):
            conn.execute(text("GRANT SELECT ON context_snapshots TO athena_monitor"))
        for path in sorted(folder.glob("????-??-??.context.json")):
            day = path.name[:10]
            rows = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(rows, list):
                raise ValueError(f"Invalid context report for {day}")
            for row in rows:
                imported += save(conn, day, row)
    return imported
