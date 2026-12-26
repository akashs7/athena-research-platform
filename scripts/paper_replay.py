"""Replay a recorded session into a separate paper ledger or run an offline demo."""
import argparse
import json
import os
from datetime import timedelta
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from data_platform.storage.models import Base
from paper.broker import Broker, Rules, events
from paper.replay import run_session
from research.replay import session_bounds, store, store_index


def fixture(session):
    day = "2026-12-28"
    calendar = {day: ["09:15", "10:30"]}
    start, _ = session_bounds(day, calendar)
    for minute in range(75):
        for second in range(0, 60, 3):
            at = start + timedelta(minutes=minute, seconds=second)
            ms = int(at.timestamp()*1000)
            store_index(session, "fixture", at, dict(tsInMillis=ms, value=25000+minute),
                        simulated=True)
            for side in ("CE", "PE"):
                terms = dict(symbol="NIFTY25050"+side, token=side, source="fixture", side=side,
                             expiry="2026-12-29", strike=25050, lot=65, tick=.05)
                book = dict(tsInMillis=ms, buyBook={"1": dict(price=99.50, qty=65)},
                            sellBook={"1": dict(price=100, qty=65)})
                store(session, terms, at, book, simulated=True)
    session.commit()
    return day, calendar


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account", required=True)
    parser.add_argument("--day", help="Use recorded Groww observations instead of the demo")
    args = parser.parse_args()
    if args.day:
        from config.settings import settings
        market = create_engine(settings.database_url)
        calendar = json.loads(Path("config/sessions.json").read_text())
        day = args.day
        session_bounds(day, calendar)
    else:
        market = create_engine("sqlite://")
        Base.metadata.create_all(market)
    Path("data").mkdir(exist_ok=True)
    url = make_url(os.getenv("PAPER_DATABASE_URL", "sqlite:///data/paper.db"))
    if url.get_backend_name() == "postgresql" and url.database != "athena_paper":
        parser.error("Use athena_paper for the ledger")
    if args.day and (url == market.url or (url.get_backend_name() == market.url.get_backend_name()
            == "sqlite" and Path(url.database).resolve() == Path(market.url.database).resolve())):
        parser.error("Paper and market stores must differ")
    ledger = create_engine(url)
    broker = Broker(ledger, args.account, Rules(), simulated=not args.day)
    if broker.last:
        parser.error("Replay requires a new account; existing history is immutable")
    with Session(market) as session:
        if not args.day:
            day, calendar = fixture(session)
        state = run_session(session, broker, day, calendar, "groww" if args.day else "fixture",
                            fixture_score=None if args.day else .8)
    print("RECORDED PAPER" if args.day else "SYNTHETIC DEMO", day, args.account)
    with ledger.connect() as conn:
        for row in conn.execute(select(events).where(events.c.account == args.account,
                                events.c.action.in_(["BUY", "SELL", "UNRESOLVED"])).order_by(events.c.at)):
            print(row.at, row.action, row.reason, row.details)
    print("Closing ledger (paise):", json.dumps(state))


if __name__ == "__main__":
    main()
