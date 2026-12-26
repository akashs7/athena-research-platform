"""Single-writer forward paper simulator. Reads stored observations only."""
import argparse
import json
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import Column, Integer, JSON, MetaData, String, Table, create_engine, select, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from data_platform.storage.models import IndexSample, InstrumentVersion, QuoteSample
from paper.readiness import assess, record_check
from paper.broker import Book, Broker, Rules, events, paise
from research.replay import IST, MINUTE, quality, session_bounds, signal_at, utc

ACCOUNT = "nifty-forward"
schema = MetaData()
status = Table("paper_worker", schema, Column("id", Integer, primary_key=True),
               Column("info", JSON, nullable=False))
commands = Table("paper_commands", schema, Column("seq", Integer, primary_key=True),
                 Column("token", String(80), unique=True, nullable=False),
                 Column("command", String(20), nullable=False), Column("result", String(80)))
reports = Table("paper_reports", schema, Column("day", String(10), primary_key=True),
                Column("summary", JSON, nullable=False))
ACTIONS = ("start", "pause", "close", "emergency", "reset")


def initialize(engine):
    schema.create_all(engine)
    with engine.begin() as conn:
        if conn.scalar(select(status.c.id)) is None:
            conn.execute(status.insert().values(id=1, info={"mode": "pause"}))


def submit(conn, command, token):
    if command not in ACTIONS or not token.strip() or len(token) > 80:
        raise ValueError("Invalid command or id")
    prior = conn.execute(select(commands).where(commands.c.token == token)).first()
    if prior:
        if prior.command != command:
            raise ValueError("Command ID already used")
        return prior.result or "queued"
    conn.execute(commands.insert().values(command=command, token=token))
    return "queued"


def control(conn, mode, exposed):
    for row in conn.execute(select(commands).where(commands.c.result.is_(None)).order_by(commands.c.seq)):
        cmd = row.command
        result = "accepted"
        if cmd == "reset":
            if exposed or mode != "emergency":
                result = "rejected: must be stopped and flat"
            else:
                mode = "pause"
        elif mode == "emergency":
            result = "rejected: emergency latched"
        elif mode == "close" and exposed and cmd != "emergency":
            result = "rejected: awaiting exit"
        else:
            mode = "run" if cmd == "start" else cmd
        conn.execute(commands.update().where(commands.c.seq == row.seq).values(result=result))
        if cmd in ("emergency", "close", "pause", "reset"):
            break
    return mode


def snapshot(session, start, now, decide):
    ticks = session.scalars(select(IndexSample).where(
        IndexSample.source == "groww", IndexSample.simulated.is_(False),
        IndexSample.observed_at.between(start if decide else now-timedelta(seconds=10), now)
    ).order_by(IndexSample.observed_at))
    bars, spot = [], None
    recent = []
    boundary = now.replace(second=0, microsecond=0)
    for tick in ticks:
        seen, event = utc(tick.observed_at), utc(tick.event_at)
        if not 0 <= (seen-event).total_seconds() <= 10:
            continue
        recent.append((seen,event))
        if (now-event).total_seconds() <= 10:
            spot = tick.price
        minute = seen.replace(second=0, microsecond=0)
        if not decide or minute >= boundary or event < minute:
            continue
        if not bars or bars[-1]["ts"] != minute:
            if bars and (minute-bars[-1]["ts"] != MINUTE or bars[-1]["event"].second < 50):
                bars.clear()
            bars.append(dict(ts=minute, open=tick.price, high=tick.price, low=tick.price, volume=0))
        bar = bars[-1]
        bar.update(close=tick.price, high=max(tick.price, bar["high"]),
                   low=min(tick.price, bar["low"]), event=event)
    score = None
    if bars and bars[-1]["ts"] == boundary-MINUTE and bars[-1]["event"].second >= 50:
        score = signal_at(session, now, bars, False)
    latest = {}
    rows = session.execute(select(QuoteSample, InstrumentVersion).join(InstrumentVersion).where(
        InstrumentVersion.source == "groww", QuoteSample.simulated.is_(False),
        QuoteSample.observed_at.between(max(start, now-timedelta(seconds=10)), now)
    ).order_by(QuoteSample.observed_at, QuoteSample.id))
    for q, c in rows:
        latest.pop(c.symbol, None)
        if quality(q, now) == "ok":
            try:
                book = Book(c.symbol, c.side, c.expiry, c.strike, c.lot, paise(c.tick),
                            paise(q.bid), paise(q.ask), q.bid_size, q.ask_size, utc(q.event_at))
                if book.valid(now):
                    latest[c.symbol] = book
            except ValueError:
                continue
    session.info["bars"] = len(bars) if bars and bars[-1]["ts"] == boundary-MINUTE and bars[-1]["event"].second >= 50 else 0
    session.info["ticks"] = recent
    return spot, score, list(latest.values())


def summary(conn, day):
    actions = Counter()
    fees = drawdown = 0
    peak = None
    last = None
    for row in conn.execute(select(events).where(events.c.account == ACCOUNT,
            events.c.state["day"].as_string() == day).order_by(events.c.at)):
        last = row.state
        actions[row.action] += 1
        fees += row.details.get("fee", 0)
        if last["unrealised"] is not None:
            value = last["daily"] + last["unrealised"]
            peak = max(peak or 0, value)
            drawdown = max(drawdown, peak-value)
    return dict(actions=dict(actions), fees=fees, drawdown=drawdown,
                realised=last["daily"] if last else 0, position=last and last["position"],
                unresolved=bool(last and last["unresolved"]))


def cycle(conn, market, now, calendar):
    info = conn.scalar(select(status.c.info).where(status.c.id == 1).with_for_update())
    broker = Broker(conn, ACCOUNT, Rules(), simulated=False)
    s = broker.state
    if not broker.last or s["cash"] + (s["position"] or {}).get("cost", 0) != broker.r.capital+s["realised"]:
        raise RuntimeError("Ledger needs reconciliation")
    mode = control(conn, info["mode"], bool(s["position"] or s["pending"]))
    day = now.astimezone(IST).date().isoformat()
    alert = None
    phase = "outside session"
    monitored = info.get("coverage", {}).get("day")
    prior = s["day"] if s["position"] or s["pending"] else monitored or s["day"]
    if prior and prior in calendar:
        opening, close = session_bounds(prior, calendar)
        if now >= close and not conn.scalar(select(reports.c.day).where(reports.c.day == prior)):
            if s["position"] or s["pending"]:
                broker.step(close, opening, close, [], control="pause")
            report = summary(conn, prior)
            if monitored == prior:
                report["coverage"] = info["coverage"]
            conn.execute(reports.insert().values(day=prior, summary=report))
            s = broker.state
    if s["position"] and (prior != day or prior not in calendar or now >= session_bounds(prior, calendar)[1]):
        mode, alert = "emergency", "Unresolved session exit: reconciliation required"
    elif day in calendar:
        start, end = session_bounds(day, calendar)
        if start <= now < end:
            phase = "session open"
            minute = now.isoformat(timespec="minutes")
            decide = info.get("minute") != minute or (mode == "run" and info["mode"] != "run")
            with Session(market) as session:
                spot, score, books = snapshot(session, start, now, decide)
                check = assess(now, spot, books, session.info.get("ticks", []), broker.r.spread)
                record_check(info, day, check)
                if not check["ok"]:
                    alert = "Check feed: " + ", ".join(k for k,v in check["checks"].items() if not v)
                if decide:
                    info["signal"] = session.info.get("signal", dict(at=now.isoformat(), score=None,
                        bars=session.info.get("bars", 0)))
            if decide:
                info["minute"] = minute
            if not s["position"]:
                keys = {(b.expiry, b.strike, b.side) for b in books}
                books = [b for b in books if (b.expiry, b.strike,
                         "PE" if b.side == "CE" else "CE") in keys]
            if not spot or not books:
                alert = "Missing fresh market inputs"
            if (decide and mode == "run") or s["position"] or s["pending"]:
                broker.step(now, start, end, books, score=score, spot=spot,
                            explanation=info.get("signal") if decide else None,
                            control="feed gap" if alert and not s["position"] and mode == "run" else mode)
            if broker.state["unresolved"]:
                alert = "Missing executable exit quote"

    elif not any(d > day for d in calendar):
        alert = "Calendar exhausted"
    if mode == "close" and not broker.state["position"] and not broker.state["pending"]:
        mode = "pause"
    info.update(mode=mode, heartbeat=now.isoformat(), phase=phase, alert=alert)
    conn.execute(status.update().where(status.c.id == 1).values(info=info))
    return info


def database(name):
    return create_engine(URL.create("postgresql+psycopg2", username="athena", host="db",
        database=name, password=Path("/password").read_text().strip()),
        connect_args={"connect_timeout": 5, "options": "-c statement_timeout=10000"})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", nargs="?", choices=ACTIONS)
    parser.add_argument("--id")
    args = parser.parse_args()
    ledger = database("athena_paper")
    if args.command:
        if not args.id:
            parser.error("--id is required")
        with ledger.begin() as conn:
            print(submit(conn, args.command, args.id))
        return
    market = database("athena_market")
    with ledger.connect() as conn:
        if not conn.scalar(text("SELECT pg_try_advisory_lock(8210421)")):
            raise RuntimeError("Worker already active")
        conn.commit()
        initialize(ledger)
        last = None
        while True:
            with conn.begin():
                info = cycle(conn, market, datetime.now(timezone.utc),
                             json.loads(Path("/sessions.json").read_text()))
            state = (info["mode"], info["phase"], info["alert"])
            if last != state:
                print(*state, flush=True)
                last = state
            time.sleep(3)


if __name__ == "__main__":
    main()
