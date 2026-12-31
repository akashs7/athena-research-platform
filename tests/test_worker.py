from datetime import timedelta

import pytest
from sqlalchemy import create_engine, select

from paper.broker import Book, Broker, Rules, events
from paper import worker as w
from research.replay import session_bounds

DAY = "2026-12-28"
CAL = {DAY: ["09:15", "15:30"]}
START, END = session_bounds(DAY, CAL)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///" + str(tmp_path/"worker.db"))
    w.initialize(engine)
    b = Broker(engine, w.ACCOUNT, Rules(), simulated=False)
    with engine.begin() as c:
        c.execute(events.insert().values(account=w.ACCOUNT, at=(START-timedelta(days=1)).isoformat(),
                  action="OPEN", reason="test", details={}, state=b.state))

    def feed(session, start, now, decide):
        session.info["ticks"] = [(now-timedelta(seconds=i),now-timedelta(seconds=i)) for i in (4,1)]
        return 25000, .9 if decide else None, [
            Book("NIFTY25000"+side, side, DAY, 25000, 65, 5, 9950, 10000, 65, 65, now)
            for side in ("CE", "PE")]

    monkeypatch.setattr(w, "snapshot", feed)
    def tick(sec, command=None, token=None):
        with engine.begin() as conn:
            if command:
                w.submit(conn, command, token or str(sec))
            return w.cycle(conn, engine, START+timedelta(seconds=sec), CAL)
    return engine, tick


def test_restart_duplicate_and_emergency(setup):
    engine, tick = setup
    assert tick(0)["mode"] == "pause"
    tick(1, "start", "one")
    tick(4)
    assert tick(5, "pause")["mode"] == "pause"
    assert tick(7, "start", "one")["mode"] == "pause"
    assert tick(8, "emergency")["mode"] == "emergency"
    assert tick(10, "start")["mode"] == "emergency"
    assert tick(11, "reset")["mode"] == "pause"
    tick(22500)
    tick(22505)
    with engine.connect() as c:
        report = c.scalar(select(w.reports.c.summary))
        assert report["actions"]["BUY"] == report["actions"]["SELL"] == 1
        assert report["drawdown"] == 10155 and report["fees"] == 6255
        assert report["realised"] == -10155 and report["position"] is None
    assert Broker(engine, w.ACCOUNT, Rules(), simulated=False).state["trades"] == 1


def test_pause_cancels_pending(setup):
    engine, tick = setup
    tick(0, "start")
    tick(2, "pause")
    with engine.connect() as c:
        assert c.execute(select(events.c.action).order_by(events.c.at)).scalars().all() == [
            "OPEN", "ENTRY_ORDER", "CANCEL"]


def test_missing_feed_and_close(setup, monkeypatch):
    engine, tick = setup
    tick(0, "start")
    tick(3)
    monkeypatch.setattr(w, "snapshot", lambda *args: (None, None, []))
    assert tick(6, "close")["alert"]
    assert tick(22500)["mode"] == "emergency"
    with engine.connect() as c:
        assert c.scalar(select(w.reports.c.summary))["unresolved"]


def test_rollback_on_failure(setup, monkeypatch):
    engine, tick = setup
    with engine.begin() as c:
        w.submit(c, "start", "retry")
    def fail(*args):
        raise RuntimeError("offline")
    monkeypatch.setattr(w, "snapshot", fail)
    with pytest.raises(RuntimeError):
        tick(0)
    with engine.connect() as c:
        assert c.scalar(select(w.commands.c.result)) is None
        assert c.scalar(select(w.status.c.info))["mode"] == "pause"


def test_snapshot_uses_completed_minutes_only():
    from sqlalchemy.orm import Session
    from data_platform.storage.models import Base
    from research.replay import store_index, store

    db = create_engine("sqlite://")
    Base.metadata.create_all(db)
    with Session(db) as session:
        now = START + timedelta(minutes=50, seconds=1)
        for i in range(50):
            t = START + timedelta(minutes=i, seconds=58)
            store_index(session, "groww", t, dict(value=25000+i, tsInMillis=t.timestamp()*1000),
                        simulated=False)
        terms = dict(symbol="NIFTY25000CE", source="groww", side="CE", lot=65,
                     strike=25000, tick=.05, expiry=DAY, token="1")
        store(session, terms, now, dict(tsInMillis=now.timestamp()*1000,
              buyBook={"1":dict(price=100, qty=65)}, sellBook={"1":dict(price=100.5, qty=65)}),
              simulated=False)
        from data_platform.storage.context_store import save
        from research.finbert import REVISION
        assert w.snapshot(session, START, now, True)[1] is None
        assert "FinBERT" in session.info["signal"]["unavailable"]
        save(session.connection(), DAY, dict(observed=now.isoformat(), markets={},
             finbert=dict(status="ok", revision=REVISION),
             news=[dict(published=now.isoformat(), score=.95, finbert_score=-.6)]))
        before = w.snapshot(session, START, now, True)
        technical = session.info["signal"]["technical"]
        assert len(technical) == 8 and technical["orb_15"] > 0
        assert not set(technical).intersection(session.info["signal"]["contributions"])
        assert session.info["signal"]["contributions"]["news_sentiment"] == pytest.approx(-.6/12)
        assert session.info["visible"]["finbert"] == now.isoformat()
        from paper.replay import frames
        limits = dict(session.info["visible"])
        late = now-timedelta(milliseconds=100)
        save(session.connection(), DAY, dict(observed=late.isoformat(), markets={},
             finbert=dict(status="ok", revision=REVISION),
             news=[dict(published=late.isoformat(), score=-.9, finbert_score=.9)]))
        def replay_score(stamp):
            visibility = {now:dict(limits, finbert=stamp)}
            return list(frames(session, DAY, CAL, "groww", False, 100, [(now, True)],
                               visibility=visibility))[0][3]
        assert replay_score(None) is None
        assert replay_score(late.isoformat()) > before[1]
        assert replay_score(now.isoformat()) == before[1]
        assert before[0] == 25049 and before[1] is not None and before[2][0].bid == 10000
        future = now + timedelta(seconds=2)
        store_index(session, "groww", future, dict(value=10000, tsInMillis=future.timestamp()*1000),
                    simulated=False)
        assert before == w.snapshot(session, START, now, True)
        assert w.snapshot(session, START, now+timedelta(seconds=20), False) == (None, None, [])
