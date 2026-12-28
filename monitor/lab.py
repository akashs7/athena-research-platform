"""Read-only NIFTY experiments. A run never connects to athena_paper."""
import json
import math
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import URL, create_engine, insert, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from data_platform.storage.models import Base, IndexSample, InstrumentVersion, QuoteSample
from paper.broker import Broker, Rules, events
from paper.decision import advance
from paper.replay import frames
from research.explorer import Explorer
from research.replay import UTC, session_bounds

router = APIRouter(prefix="/api/lab")
busy = Lock()
DEMO = "2026-12-28"
STRATEGIES = ("Weighted v1", "EMA 20/50 v1")


class Experiment(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    dataset: str = Field(pattern=r"^(demo|[0-9]{4}-[0-9]{2}-[0-9]{2})$")
    threshold: float = Field(default=.60, gt=0, le=1)
    hold: int = Field(default=90, ge=1, le=240, strict=True)
    spread: int = Field(default=100, ge=5, le=500, strict=True)
    stop: int = Field(default=250, ge=10, le=500, strict=True)


def market():
    return create_engine(URL.create("postgresql+psycopg2", username="athena_monitor",
        host="db", database="athena_market", password=Path("/password").read_text().strip()),
        poolclass=NullPool, isolation_level="REPEATABLE READ",
        connect_args={"connect_timeout": 4,
                      "options": "-c default_transaction_read_only=on -c statement_timeout=15000"})


def calendar():
    return json.loads(Path("/sessions.json").read_text())


@router.get("/sessions")
def available():
    schedule = calendar()
    try:
        with market().connect() as conn:
            days = conn.scalars(text("""
                SELECT DISTINCT (observed_at AT TIME ZONE 'Asia/Kolkata')::date
                FROM index_samples WHERE source='groww' AND NOT simulated ORDER BY 1 DESC
            """)).all()
    except SQLAlchemyError:
        raise HTTPException(503, "Recording catalogue unavailable. Demo still works.")
    return [str(d) for d in days if str(d) in schedule and
            session_bounds(str(d), schedule)[1] <= datetime.now(UTC)]


def demo_market(start, end):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    times = [start + timedelta(seconds=i) for i in range(0, int((end-start).total_seconds()), 3)]
    with engine.begin() as conn:
        conn.execute(insert(IndexSample), [
            dict(observed_at=t, event_at=t, price=25000+65*math.sin(i/260),
                 source="fixture", simulated=True) for i, t in enumerate(times)])
        for n, side in enumerate(("CE", "PE"), 1):
            conn.execute(insert(InstrumentVersion), dict(id=n, symbol="NIFTY-DEMO-"+side,
                token=side, source="fixture", side=side, strike=25000, expiry=DEMO, lot=65, tick=.05))
            rows = []
            for i, t in enumerate(times):
                mid = 10000 + (1 if n == 1 else -1)*5*round(190*math.sin(i/260))
                rows.append(dict(observed_at=t, event_at=t, instrument_id=n, simulated=True,
                                 bid=(mid-25)/100, ask=(mid+25)/100, bid_size=130, ask_size=130))
            conn.execute(insert(QuoteSample), rows)
    return engine


def metrics(conn, broker):
    fills, curve, reasons = [], [], Counter()
    peak = drawdown = 0
    for row in conn.execute(select(events).where(events.c.account == broker.account).order_by(events.c.at)):
        s, d = row.state, row.details
        if s["unrealised"] is not None:
            value = s["realised"] + s["unrealised"]
            peak = max(peak, value)
            drawdown = max(drawdown, peak-value)
            if not curve or curve[-1][0][:16] != row.at[:16]:
                curve.append([row.at, value])
            else:
                curve[-1] = [row.at, value]
        if row.action in ("BUY", "SELL"):
            fills.append(dict(at=row.at, action=row.action, reason=row.reason, symbol=d["symbol"],
                              price=d["price"], quantity=d["quantity"], fee=d["fee"], pnl=d.get("pnl")))
        if row.action in ("BLOCK", "CANCEL", "WAIT", "UNRESOLVED"):
            reasons[row.reason] += 1
    closed = [f["pnl"] for f in fills if f["action"] == "SELL"]
    return dict(strategy=broker.account, trades=len(closed), wins=sum(x > 0 for x in closed),
                net=sum(closed) if closed else None, fees=sum(f["fee"] for f in fills),
                drawdown=drawdown, fills=fills, curve=curve, reasons=dict(reasons),
                unresolved=bool(broker.state["position"] or broker.state["unresolved"]))


def compare(session, request, day, schedule):
    demo = request.dataset == "demo"
    start, end = session_bounds(day, schedule)
    rules = Rules(threshold=request.threshold, hold_minutes=request.hold,
                  spread=request.spread, stop=request.stop*100)
    ledger = create_engine("sqlite://")
    try:
        brokers = [Broker(ledger, name, rules, simulated=demo) for name in STRATEGIES]
        explorer = None if demo else Explorer(brokers[0], end)
        counts = Counter()
        models = set()
        for now, decide, spot, score, books, check in frames(
                session, day, schedule, "fixture" if demo else "groww", demo, rules.spread):
            signal = session.info.get("signal") or {}
            fast, slow = signal.get("ema20"), signal.get("ema50")
            trend = None
            if score is not None and fast is not None and slow is not None:
                trend = float(int(fast > slow)-int(fast < slow))
                models.add(str(signal["model"] or "default"))
            if decide:
                counts["minutes"] += 1
                counts["index"] += int(spot is not None)
                counts["ready"] += int(check["ok"])
                counts["eligible"] += int(check["ok"] and trend is not None)
            weighted, baseline = brokers
            flat = not (weighted.state["position"] or weighted.state["pending"])
            value = score if trend is not None else None
            action = advance(weighted, now, start, end, books, spot, value, check, decide, "run", signal)
            advance(baseline, now, start, end, books, spot, trend, check, decide, "run", signal)
            if explorer:
                explorer.observe(now, decide, spot, value, books, check, signal, action, flat)
        for broker in brokers:
            if broker.state["position"] or broker.state["pending"]:
                broker.step(end, start, end, [], control="pause")
        with ledger.connect() as conn:
            results = [metrics(conn, b) for b in brokers]
            research = None
            if explorer:
                reasons = conn.execute(select(events.c.at, events.c.reason).where(
                    events.c.account == STRATEGIES[0]))
                research = explorer.finish(dict(reasons.all()))
        return dict(day=day, demo=demo, research=research, source="Synthetic fixture" if demo else "Groww recorder",
                    start=start, end=end, clock_seconds=3, rules=asdict(rules), models=sorted(models),
                    coverage=dict(counts), results=results)
    finally:
        ledger.dispose()


@router.post("/run")
def run(request: Experiment):
    if not busy.acquire(blocking=False):
        raise HTTPException(409, "Another replay is running. Try again shortly.")
    try:
        if request.dataset == "demo":
            day, schedule = DEMO, {DEMO: ["09:15", "11:20"]}
            engine = demo_market(*session_bounds(day, schedule))
        else:
            day, schedule = request.dataset, calendar()
            if day not in schedule or session_bounds(day, schedule)[1] > datetime.now(UTC):
                raise HTTPException(422, "Choose a completed session.")
            engine = market()
        try:
            with Session(engine) as session:
                return compare(session, request, day, schedule)
        finally:
            engine.dispose()
    except SQLAlchemyError:
        raise HTTPException(503, "Could not read the recording. No results generated.")
    finally:
        busy.release()
