"""Read-only NIFTY experiments. A run never connects to athena_paper."""
import json
import math
from collections import Counter
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import URL, create_engine, insert, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from data_platform.storage.models import Base, IndexSample, InstrumentVersion, QuoteSample
from paper.broker import Broker, Rules, events
from paper.decision import advance
from paper.readiness import paired_books
from paper.replay import frames
from research.explorer import Explorer
from research.indicators import indicators
from research.context import Context, KEYS
from research.replay import UTC, session_bounds

router = APIRouter(prefix="/api/lab")
busy = Lock()
DEMO = "2026-12-28"
STRATEGIES = ("Weighted v1", "EMA 20/50 v1")


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    threshold: float = Field(default=.60, gt=0, le=1)
    hold: int = Field(default=90, ge=1, le=240, strict=True)
    stop: int = Field(default=250, ge=10, le=500, strict=True)


class Variant(Parameters):
    name: str = Field(min_length=1, max_length=40)
    factors: dict[str, float] = Field(default_factory=dict)

    @field_validator("factors")
    @classmethod
    def validate_factors(cls, factors):
        if factors.keys() - {i.name for i in indicators()} or any(not -5 <= v <= 5 for v in factors.values()):
            raise ValueError("Expected registered indicators and multipliers from -5 to 5")
        return factors


class Experiment(Parameters):
    reconstruct: bool = Field(default=False, strict=True)
    dataset: str = Field(pattern=r"^(demo|[0-9]{4}-[0-9]{2}-[0-9]{2})$")
    spread: int = Field(default=100, ge=5, le=500, strict=True)
    variants: list[Variant] = Field(default_factory=list, max_length=6)

    @field_validator("variants")
    @classmethod
    def unique_names(cls, variants):
        names = [v.name.strip().casefold() for v in variants]+[s.casefold() for s in STRATEGIES]
        if "" in names or len(set(names)) != len(names):
            raise ValueError("Choose distinct strategy names")
        return variants


def rescore(signal, bias, factors, context=None):
    total = bias
    for key, contribution in signal["contributions"].items():
        if key == "news_sentiment":
            # An explicit external VADER experiment replaces the FinBERT slot.
            if not factors.get(key):
                total += contribution
            continue
        total += contribution*factors.get(key, 1)
    for key in KEYS:
        if factors.get(key):
            if not context or key not in context:
                return None
            total += factors[key]*context[key]["scaled"]/12
    return math.tanh(total)


def regime(signal, inputs):
    if not inputs.get("close") or inputs.get("atr") is None or signal.get("adx") is None:
        return "Unavailable"
    if inputs["atr"]/inputs["close"] >= .0015:
        return "Volatile"
    return "Trending" if signal["adx"] >= 25 else "Sideways"


def minute_view(session, now, spot, books, check, signal, spread):
    inputs = session.info.get("lab_inputs", {}) if signal else {}
    pairs = paired_books(now, spot, books, spread)
    nearest = {}
    for b in sorted(pairs, key=lambda b: (b.expiry, abs(b.strike-spot), b.strike, b.symbol)):
        nearest.setdefault(b.side, dict(symbol=b.symbol, spread=b.ask-b.bid, bid_size=b.bid_size,
                                        ask_size=b.ask_size, age=(now-b.event).total_seconds()))
    return dict(at=now.isoformat(), spot=spot, bars=session.info.get("bars", 0),
                failed=[k for k,v in check["checks"].items() if not v], books=nearest,
                regime=regime(signal, inputs), signal=signal, inputs=inputs)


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
    decisions = []
    peak = drawdown = 0
    for row in conn.execute(select(events).where(events.c.account == broker.account).order_by(events.c.at)):
        s, d = row.state, row.details
        if row.at[17:19] == "00" and row.action != "UNRESOLVED":
            decisions.append(dict(at=row.at, action=row.action, reason=row.reason, score=d.get("score"),
                                  symbol=d.get("symbol") or (s["position"] or s["pending"] or {}).get("symbol")))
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
    return dict(strategy=broker.account, decisions=decisions, trades=len(closed), wins=sum(x > 0 for x in closed),
                net=sum(closed) if closed else None, fees=sum(f["fee"] for f in fills),
                drawdown=drawdown, fills=fills, curve=curve, reasons=dict(reasons),
                unresolved=bool(broker.state["position"] or broker.state["unresolved"]))


def compare(session, request, day, schedule, *, study_contexts=None):
    demo = request.dataset == "demo"
    start, end = session_bounds(day, schedule)
    requested = {k for v in request.variants for k in KEYS if v.factors.get(k)}
    if requested and demo:
        raise HTTPException(422, "External indicators require recorded NIFTY sessions.")
    if study_contexts is not None:
        # Offline matched-model experiments only. Never supplied by the HTTP request.
        context = study_contexts[request.variants[0].name]
    else:
        context = Context.load(day, start, end, request.reconstruct, session) if requested else None
    if context and not context.rows:
        raise HTTPException(422, f"No captured context on {day}. Choose historical reconstruction or remove external inputs.")
    rules = Rules(threshold=request.threshold, hold_minutes=request.hold,
                  spread=request.spread, stop=request.stop*100)
    ledger = create_engine("sqlite://")
    timeline = []
    session.info["lab_detail"] = True
    try:
        brokers = [Broker(ledger, name, rules, simulated=demo) for name in STRATEGIES]
        variants = [Broker(ledger, v.name, replace(rules, threshold=v.threshold, stop=v.stop*100,
                           hold_minutes=v.hold), simulated=demo) for v in request.variants]
        explorer = None if demo else Explorer(brokers[0], end)
        counts = Counter()
        models = set()
        options = {"technical_baseline": True} if study_contexts is not None else {}
        for now, decide, spot, score, books, check in frames(
                session, day, schedule, "fixture" if demo else "groww", demo, rules.spread, **options):
            signal = session.info.get("signal") or {}
            fast, slow = signal.get("ema20"), signal.get("ema50")
            trend = None
            if fast is not None and slow is not None:
                trend = float(int(fast > slow)-int(fast < slow))
            if score is not None and trend is not None:
                models.add(str(signal["model"] or "default"))
            if decide:
                timeline.append(minute_view(session, now, spot, books, check, signal, rules.spread))
                if context:
                    timeline[-1]["context"] = context.at(now)
                counts["minutes"] += 1
                counts["index"] += int(spot is not None)
                counts["ready"] += int(check["ok"])
                counts["eligible"] += int(check["ok"] and trend is not None and score is not None)
            weighted, baseline = brokers
            flat = not (weighted.state["position"] or weighted.state["pending"])
            value = score if trend is not None else None
            action = advance(weighted, now, start, end, books, spot, value, check, decide, "run", signal)
            advance(baseline, now, start, end, books, spot, trend, check, decide, "run", signal)
            for variant, config in zip(variants, request.variants):
                adjusted = None
                if value is not None:
                    minute = timeline[-1]
                    external = (study_contexts[config.name].at(now) if study_contexts is not None
                                else minute.get("context"))
                    adjusted = rescore(signal, minute["inputs"].get("bias", 0), config.factors, external)
                advance(variant, now, start, end, books, spot, adjusted, check, decide, "run", None)
            if explorer:
                explorer.observe(now, decide, spot, value, books, check, signal, action, flat)
        for broker in brokers+variants:
            if broker.state["position"] or broker.state["pending"]:
                broker.step(end, start, end, [], control="pause")
        with ledger.connect() as conn:
            results = [metrics(conn, b) for b in brokers]
            comparisons = [dict(metrics(conn, b), parameters=v.model_dump()) for b,v in zip(variants, request.variants)]
            for item in comparisons:
                item["missing_context"] = sum(d["score"] is None and base["score"] is not None
                                              for d,base in zip(item["decisions"], results[0]["decisions"], strict=True))
            research = None
            if explorer:
                reasons = conn.execute(select(events.c.at, events.c.reason).where(
                    events.c.account == STRATEGIES[0]))
                research = explorer.finish(dict(reasons.all()))
        return dict(day=day, demo=demo, research=research, source="Synthetic fixture" if demo else "Groww recorder",
                    start=start, end=end, clock_seconds=3, rules=asdict(rules), models=sorted(models),
                    context_source=("reconstructed" if request.reconstruct else "captured") if context else None,
                    context_coverage={key:sum(key in m["context"] for m in timeline) for key in sorted(requested)},
                    coverage=dict(counts), results=results, timeline=timeline, variants=comparisons)
    finally:
        session.info.pop("lab_detail", None)
        session.info.pop("lab_inputs", None)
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
