from datetime import timedelta

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from data_platform.storage.models import Base
from paper import worker
from paper.broker import Broker, Rules, events
from paper.validation import audit
from paper.replay import run_session
from research.replay import session_bounds, store, store_index

DAY = "2026-12-28"
CAL = {DAY: ["09:15", "09:30"]}
START, END = session_bounds(DAY, CAL)


def market_data():
    market = create_engine("sqlite://")
    Base.metadata.create_all(market)
    with Session(market) as session:
        for n in (54, 57, 60, 63):
            at = START + timedelta(seconds=n)
            ts = at.timestamp()*1000
            store_index(session, "groww", at, dict(tsInMillis=ts, value=25000), simulated=False)
            for side in ("CE", "PE"):
                terms = dict(symbol="NIFTY"+side, token=side, source="groww", side=side,
                             expiry=DAY, strike=25000, lot=65, tick=.05)
                book = dict(tsInMillis=ts, buyBook={"1":dict(price=99.5, qty=65)},
                            sellBook={"1":dict(price=100, qty=65)})
                store(session, terms, at, {} if n == 63 and side == "PE" else book, simulated=False)
        session.commit()
    return market


def test_audit_reconciles_paused_irregular_clock_and_detects_drift():
    market, ledger = market_data(), create_engine("sqlite://")
    worker.initialize(ledger)
    broker = Broker(ledger, worker.ACCOUNT, Rules(), simulated=False)
    with ledger.begin() as conn:
        conn.execute(events.insert().values(account=worker.ACCOUNT, at="2026-12-26",
                     action="OPEN", reason="test", details={}, state=broker.state))
        for sec in (54.1, 57.5, 60.2, 63.4, 900):
            worker.cycle(conn, market, START+timedelta(seconds=sec), CAL)
    report = audit(market, ledger, DAY, CAL)
    assert report["deterministic"] and report["coverage_matches"]
    assert report["differences"] == 0 and report["modes"] == {"pause": 4}
    assert report["coverage"]["passed"] == 2
    assert report["longest_worker_gap_seconds"] > 800
    with ledger.begin() as conn:
        assert len(conn.execute(select(events)).all()) == 1
        row = conn.execute(select(worker.observations)).first()
        conn.execute(worker.observations.update().where(worker.observations.c.at == row.at)
                     .values(sample=dict(row.sample, depth="changed")))
    assert audit(market, ledger, DAY, CAL)["first_differences"][0]["fields"] == ["depth"]


def test_gap_cancels_replay_pending_order(monkeypatch):
    monkeypatch.setattr("paper.decision.signal_at", lambda *args, **kwargs: .9)
    ledger = create_engine("sqlite://")
    broker = Broker(ledger, "test", Rules(), simulated=False)
    with Session(market_data()) as session:
        run_session(session, broker, DAY, CAL, "groww",
                    clock=[(START+timedelta(seconds=n), n == 60) for n in (60, 63)])
    with ledger.connect() as conn:
        assert list(conn.scalars(select(events.c.action).order_by(events.c.at))) == ["ENTRY_ORDER", "CANCEL"]


def test_empty_session_is_not_a_match():
    ledger = create_engine("sqlite://")
    worker.initialize(ledger)
    report = audit(market_data(), ledger, DAY, {DAY:["09:15","09:16"]})
    assert report["differences"] is None and not report["coverage_matches"]
    assert report["review_required"] and report["clock"] == "nominal 3s"


def test_late_commit_replayed_only_after_worker_saw_it():
    market, ledger = create_engine("sqlite://"), create_engine("sqlite://")
    Base.metadata.create_all(market)
    worker.initialize(ledger)
    broker = Broker(ledger, worker.ACCOUNT, Rules(), simulated=False)

    def record(second, price):
        at = START + timedelta(seconds=second)
        ts = at.timestamp()*1000
        with Session(market) as session:
            store_index(session, "groww", at, dict(tsInMillis=ts, value=price), simulated=False)
            for side in ("CE", "PE"):
                terms = dict(symbol="NIFTY"+side, token=side, source="groww", side=side,
                             expiry=DAY, strike=25000, lot=65, tick=.05)
                store(session, terms, at, dict(tsInMillis=ts,
                      buyBook={"1":dict(price=99.5, qty=65)},
                      sellBook={"1":dict(price=100, qty=65)}), simulated=False)
            session.commit()

    with ledger.begin() as conn:
        conn.execute(events.insert().values(account=worker.ACCOUNT, at="2026-12-26",
                     action="OPEN", reason="test", details={}, state=broker.state))
        worker.cycle(conn, market, START+timedelta(seconds=57.02), CAL)
        record(57, 25000)
        worker.cycle(conn, market, START+timedelta(seconds=60.04), CAL)
        record(60, 25003)  # observed before the decision, committed after it
        worker.cycle(conn, market, START+timedelta(seconds=63), CAL)
        worker.cycle(conn, market, END, CAL)
        rows = list(conn.execute(select(worker.observations).order_by(worker.observations.c.at)))
        assert rows[0].sample["visible"] == {"index":0, "depth":0, "finbert":None}
        assert [row.sample["spot"] for row in rows] == [None, 25000, 25003]
    report = audit(market, ledger, DAY, CAL)
    assert report["deterministic"] and report["coverage_matches"]
    assert report["visibility_samples"] == 3 and report["differences"] == 0
    # Historical records without cutoffs must still expose real discrepancies.
    with ledger.begin() as conn:
        legacy = dict(rows[1].sample)
        del legacy["visible"]
        conn.execute(worker.observations.update().where(worker.observations.c.at == rows[1].at)
                     .values(sample=legacy))
    mixed = audit(market, ledger, DAY, CAL)
    assert mixed["legacy_samples"] == mixed["legacy_differences"] == mixed["differences"] == 1
    assert mixed["visibility_differences"] == 0
