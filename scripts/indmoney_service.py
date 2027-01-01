"""Independent NIFTY sampling process. No Groww credentials or trading access required."""
import json
import os
from contextlib import ExitStack, nullcontext
import time
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, insert, select
from sqlalchemy.engine import URL
from sqlalchemy.exc import SQLAlchemyError

from data_platform.indmoney import Client, LoginRejected, contracts, normalize
from data_platform.storage.models import BrokerSnapshot, FuturesTick, InstrumentVersion, QuoteSample, IndependentDepth
from data_platform.storage.indmoney_events import FuturesArchive, IndependentStream
from research.quotes import contract_key
from research.indmoney_quality import QUOTE_INTERVAL
from research.replay import IST, UTC, session_bounds
from scripts.indmoney_metrics import discover_futures, research_capture
from scripts.indmoney_constituents import constituent_capture

CREDENTIALS = Path("/run/indmoney/credentials.json")
INTERVAL = QUOTE_INTERVAL


def research_enabled(day):
    # The caller has already checked the IST day against the session calendar.
    return os.getenv("INDMONEY_RESEARCH", "0") in ("1", day)


def extend_selection(front, selected, price):
    if price:
        strikes = sorted({v["strike"] for v in front.values()}, key=lambda s: (abs(s-price), s))
        selected.update({key: item["code"] for key, item in front.items()
                         if item["strike"] in strikes[:3]})


def include_recorded(engine, master, selected, since, until):
    # Recover retained strikes after restarts. Only read contract terms, never Groww prices.
    c = InstrumentVersion
    query = select(c.expiry, c.strike, c.side, c.lot).join(
        QuoteSample, QuoteSample.instrument_id == c.id).where(c.source == "groww",
        QuoteSample.simulated.is_(False), QuoteSample.observed_at >= since,
        QuoteSample.observed_at < until).distinct()
    with engine.connect() as conn:
        for terms in conn.execute(query):
            key = contract_key(*terms)
            if key in master:
                selected[key] = master[key]["code"]


def capture(engine, client, day, start, end, stream=None, master=None):
    if master is None:
        master = client.master()
    expiry = min(v["expiry"] for v in master.values() if v["expiry"] >= day)
    front = {k: v for k, v in master.items() if v["expiry"] == expiry}
    selected = {}
    print("INDmoney ready", day, expiry, len(front), "contracts")
    if datetime.now(UTC) < start:
        # Seed the subscription only. Pre-open prices never enter the archive.
        extend_selection(front, selected, normalize(client.quotes([]), {})["spot"])
        if stream:
            stream.select(selected)
        time.sleep(max(0, (start - datetime.now(UTC)).total_seconds()))
    delay = INTERVAL
    refresh = since = start
    while datetime.now(UTC) < end:
        cycle = time.monotonic()
        now = datetime.now(UTC)
        if now >= refresh:
            try:
                include_recorded(engine, master, selected, since, now)
                since = max(start, now - timedelta(seconds=10))
            except Exception as exc:
                print("Contract refresh failed", type(exc).__name__)
            refresh = now + timedelta(seconds=30)
        if stream:
            stream.select(selected)
        requested = datetime.now(UTC)
        if requested >= end:
            return
        try:
            payload = client.quotes(selected.values())
            received = datetime.now(UTC)
            if received >= end:
                return
            snapshot = normalize(payload, dict(selected))
            with engine.begin() as conn:
                conn.execute(insert(BrokerSnapshot).values(source="indmoney",
                    requested_at=requested, observed_at=received, snapshot=snapshot,
                    response=payload))
            extend_selection(front, selected, snapshot["spot"])
            if stream:
                stream.select(selected)
            delay = INTERVAL
        except LoginRejected:
            raise
        except Exception as exc:
            delay = min(delay * 2, 60)
            print("INDmoney sample failed", type(exc).__name__, "retry seconds", delay)
        time.sleep(max(0, delay - (time.monotonic() - cycle)))


def market_engine():
    return create_engine(URL.create("postgresql+psycopg2", username="athena",
        password=Path("/run/db-password").read_text().strip(), host="db",
        database="athena_market"), hide_parameters=True, pool_pre_ping=True,
        connect_args={"connect_timeout": 5, "options": "-c statement_timeout=10000"})


def record_session(engine, client, day, start, end):
    depth = os.getenv("INDMONEY_DEPTH", "1") == "1"
    research = research_enabled(day)
    oi = os.getenv("INDMONEY_FUTURES_OI") == day
    constituents = os.getenv("INDMONEY_CONSTITUENTS") == day
    pilots = [name for name, enabled in (
        ("INDMONEY_RESEARCH", research), ("INDMONEY_FUTURES_OI", oi),
        ("INDMONEY_CONSTITUENTS", constituents)) if enabled]
    if len(pilots) > 1:
        print("INDmoney conflicting pilots disabled", day, *pilots, flush=True)
        research = oi = constituents = False
    master = None
    futures = []
    if research or oi:
        rows = [row for row in client.instruments("fno")
                if row["EXCH"] == "NSE" and row["INSTRUMENT_NAME"] in ("OPTIDX", "FUTIDX")
                and (row.get("UNDERLYING_SCRIP_NAME") or "").strip().upper() == "NIFTY"]
        master = contracts(rows)
        futures = [row for row in rows if row["INSTRUMENT_NAME"] == "FUTIDX"]

    metrics = research_capture(engine, client.token, start, end, master, futures) if research else nullcontext()
    equities = nullcontext()
    if constituents:
        equities = constituent_capture(engine, client.token, start, end,
                                       CREDENTIALS.with_name(f"nifty50-{day}.json"))
    with metrics, equities, ExitStack() as feeds:
        if depth:
            try:
                IndependentDepth.__table__.create(engine, checkfirst=True)
            except SQLAlchemyError as exc:
                print("INDmoney depth unavailable", type(exc).__name__)
                depth = False
        archive = None
        if oi:
            try:
                instruments = discover_futures(futures, start.astimezone(IST).date())
                if len(instruments) != 2 or set(instruments.values()) & {v["code"] for v in master.values()}:
                    raise ValueError("Expected two unambiguous NIFTY futures")
                FuturesTick.__table__.create(engine, checkfirst=True)
                archive = feeds.enter_context(FuturesArchive(engine, start, end, instruments))
            except (SQLAlchemyError, ValueError, KeyError, TypeError, AttributeError, IndexError, RuntimeError) as exc:
                print("INDmoney futures unavailable", type(exc).__name__, flush=True)
        stream = None
        if depth or archive is not None:
            try:
                stream = feeds.enter_context(IndependentStream(engine, client.token, start, end, futures=archive))
            except Exception as exc:
                print("INDmoney stream unavailable, continuing HTTP", type(exc).__name__, flush=True)
        capture(engine, client, day, start, end, stream if depth else None, master)


def run():
    engine = market_engine()
    calendar = json.loads(Path("config/sessions.json").read_text())
    client = Client()
    blocked = None
    while True:
        try:
            now = datetime.now(UTC)
            day = now.astimezone(IST).date().isoformat()
            if day in calendar:
                start, end = session_bounds(day, calendar)
                if start - timedelta(minutes=2) <= now < end:
                    version = CREDENTIALS.stat().st_mtime_ns
                    if version != blocked:
                        BrokerSnapshot.__table__.create(engine, checkfirst=True)
                        try:
                            client.login(json.loads(CREDENTIALS.read_bytes()), datetime.now(UTC))
                            record_session(engine, client, day, start, end)
                        except LoginRejected:
                            blocked = version
                            client = Client()
                            print("INDmoney authorization rejected. Check credentials before restarting.")
                        continue
            time.sleep(5)
        except Exception as exc:
            print("INDmoney unavailable", type(exc).__name__)
            time.sleep(65)


if __name__ == "__main__":
    run()
