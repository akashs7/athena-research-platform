import json
import os
from datetime import timedelta

from sqlalchemy import create_engine, select

from paper import operations, worker
from paper.broker import Broker, Rules, events
from tests.test_validation import CAL, DAY, START, END, market_data


def setup():
    ledger = create_engine("sqlite://")
    worker.initialize(ledger)
    broker = Broker(ledger, worker.ACCOUNT, Rules(), simulated=False)
    with ledger.begin() as conn:
        conn.execute(events.insert().values(account=worker.ACCOUNT, at="2026-12-26",
                     action="OPEN", reason="test", details={}, state=broker.state))
    return market_data(), ledger


def test_opening_and_close_are_separate_and_do_not_mutate_forward_data(tmp_path):
    market, ledger = setup()
    pulse = tmp_path/"pulse"
    pulse.touch()
    before = START-timedelta(minutes=10)
    os.utime(pulse, (before.timestamp(), before.timestamp()))
    with ledger.begin() as conn:
        worker.cycle(conn, market, before, CAL)
    def run(when):
        operations.update(market, ledger, CAL, when, tmp_path, pulse)
    run(START-timedelta(minutes=16))
    opening = tmp_path/f"{DAY}.opening.json"
    assert not opening.exists()
    run(before)
    snapshot = json.loads(opening.read_text())
    assert snapshot["mode"] == "pause" and snapshot["checks"]["Recorder heartbeat"]
    assert snapshot["status"] == "REVIEW" and not snapshot["feed_verified"]
    with ledger.begin() as conn:
        for sec in (54, 57, 60, 63):
            worker.cycle(conn, market, START+timedelta(seconds=sec), CAL)
    run(START+timedelta(minutes=3))
    close = tmp_path/f"{DAY}.summary.json"
    assert not close.exists()
    with ledger.begin() as conn:
        worker.cycle(conn, market, END, CAL)
    run(END+timedelta(minutes=1))
    summary = json.loads(close.read_text())
    assert summary["actions"] == {} and summary["coverage"]["samples"] == 4
    timeline = json.loads((tmp_path/f"{DAY}.timeline.json").read_text())
    assert timeline["actions"] == {"OBSERVE":2} and timeline["rejections"] == {}
    assert json.loads(opening.read_text()) == snapshot
    assert not json.loads((tmp_path/"operations.json").read_text())["checks"]["Recorder heartbeat"]
    with ledger.connect() as conn:
        assert len(conn.execute(select(events)).all()) == 1


def test_timeline_joins_checks_and_keeps_delayed_events():
    _, ledger = setup()
    at = START.isoformat(timespec="microseconds")
    with ledger.begin() as c:
        c.execute(worker.observations.insert().values(day=DAY, at=at, sample=dict(
            decide=True, mode="run", score=.8, spot=25000, checks={"cadence":False})))
        for i, action in enumerate(["BLOCK","WAIT","CANCEL","BUY"]):
            c.execute(events.insert().values(account=worker.ACCOUNT,
                at=(START+timedelta(seconds=i)).isoformat(timespec="microseconds"),
                action=action, reason="feed gap" if not i else action, details={}, state={}))
        c.execute(events.insert().values(account="demo", at=at, action="BUY",
                                        reason="fixture", details={}, state={}))
        result = operations.timeline(c, DAY, START, END)
    assert len(result["rows"]) == 4 and result["rows"][0]["failed"] == ["cadence"]
    assert result["rows"][0]["score"] == .8
    assert result["rejections"] == {"feed gap":1,"CANCEL":1}
    assert result["waits"] == {"WAIT":1}


def test_metrics_with_linux_stats_and_missing_proc(tmp_path):
    assert "cpu_ticks" not in operations.resources(tmp_path, tmp_path)
    (tmp_path/"meminfo").write_text("MemTotal: 4000 kB\nMemAvailable: 1000 kB\n")
    (tmp_path/"stat").write_text("cpu  10 20 30 40 50 60 70 80\n")
    (tmp_path/"loadavg").write_text("0.31 0.2 0.1 1/4 1")
    stats = operations.resources(tmp_path, tmp_path)
    assert stats["cpu_ticks"] == [360, 90] and stats["memory_pct"] == 75
    assert stats["load_1m"] == .31
