import json
import sys
from contextlib import contextmanager
from datetime import timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from data_platform.storage.models import Base, IndexSample, QuoteSample
from paper import reconciliation as rc, validation
from research.quotes import AUCTION_SOURCE, recording_end, report_due
from research.replay import MINUTE, session_bounds, store_index

DAY = "2026-12-28"
CAL = {DAY: ["09:15", "15:30"]}
START, CLOSE = session_bounds(DAY, CAL)
STOP = CLOSE+15*MINUTE
DUE = STOP+2*MINUTE
REPLAY = dict(deterministic=True, coverage_matches=True, differences=0,
              unresolved=False, longest_worker_gap_seconds=3)


def test_window_does_not_change_trading_calendar():
    assert recording_end(DAY, CAL, CLOSE) == STOP
    assert report_due(DAY, CAL, CLOSE) == DUE
    assert session_bounds(DAY, CAL)[1] == CLOSE
    assert recording_end(DAY, {DAY:["09:15","12:00"]}, CLOSE) == CLOSE
    assert recording_end("2026-12-04", {"2026-12-04":CAL[DAY]}, CLOSE) == CLOSE


def test_recorder_disallows_post_close_depth_and_cached_spot(monkeypatch, tmp_path):
    from scripts import nifty_session as recorder

    db = create_engine("sqlite://")
    Base.metadata.create_all(db)
    calendar = tmp_path/"calendar.json"
    calendar.write_text(json.dumps(CAL))
    monkeypatch.setattr(sys, "argv", ["session", "record", DAY, "--calendar", str(calendar)])
    clock = Mock()
    clock.now.return_value = CLOSE+MINUTE
    monkeypatch.setattr(recorder, "datetime", clock)
    monkeypatch.setattr(recorder, "init_db", lambda: None)
    monkeypatch.setattr(recorder, "GrowwClient", Mock())

    @contextmanager
    def session():
        with Session(db) as s:
            yield s
            s.commit()

    def stream(client, start, end, retained, **kwargs):
        assert end == CLOSE and kwargs["observe_until"] == STOP
        for observed,event in [(CLOSE,CLOSE-timedelta(seconds=1)), (CLOSE+MINUTE,CLOSE+MINUTE), (STOP,STOP)]:
            yield observed, dict(value=25000,tsInMillis=event.timestamp()*1000), [({}, {})]

    monkeypatch.setattr(recorder, "get_session", session)
    monkeypatch.setattr(recorder, "nifty_depth_stream", stream)
    recorder.main()
    with Session(db) as s:
        assert s.scalars(select(IndexSample.source)).all() == [AUCTION_SOURCE]
        assert s.scalar(select(QuoteSample.id)) is None


@pytest.fixture
def market(monkeypatch):
    db = create_engine("sqlite://")
    Base.metadata.create_all(db)
    with Session(db) as s:
        for t, price in [(START,25295.10), (START+MINUTE,25372.85),
                         (START+2*MINUTE,25164.25), (CLOSE-timedelta(seconds=2),25353.10)]:
            store_index(s, "groww", t, dict(value=price,tsInMillis=t.timestamp()*1000), simulated=False)
        s.commit()
    monkeypatch.setattr(rc, "yahoo", lambda *_: {
        START:dict(low=25200,high=25299.1,close=25295.1),
        START+MINUTE:dict(low=25360,high=25373.55,close=25372.85),
        START+2*MINUTE:dict(low=25163.55,high=25178,close=25164.25),
        CLOSE-MINUTE:dict(low=25345.10,high=25355.15,close=25351.2)})
    monkeypatch.setattr(rc, "nse", lambda *_: dict(open=25280.8,high=25390.65,low=25163.55,closing=25390.65))
    return db


def add_tick(s, t, price=25390.65, *, source=AUCTION_SOURCE, lag=0):
    s.add(IndexSample(source=source, observed_at=t+timedelta(seconds=lag), event_at=t,
                      price=price, simulated=False))


def test_separate_close_does_not_override_continuous_ohlc(market):
    with Session(market) as s:
        add_tick(s,CLOSE,25355)
        add_tick(s,CLOSE+11*MINUTE)
        add_tick(s,CLOSE+11*MINUTE,lag=3)
        add_tick(s,STOP,99999)
        add_tick(s,STOP-MINUTE,99999,source="groww")
        s.commit()
    r = rc.reconcile(market, DAY, CAL, DUE, REPLAY)
    auction = r["closing_observations"]
    assert auction["verification"] == "match"
    assert (auction["polls"],auction["unique_events"],auction["minutes"]) == (3,2,2)
    assert r["local"]["sampled_ohlc"]["closing"] == 25353.10
    assert r["local"]["tick_ranges"]["inside"] == 4
    assert r["daily_reference"]["sampled_minus_official_points"]["closing"] == -37.55
    assert r["daily_reference"]["review_fields"] == ["open"]
    assert "feed_quality" in r["flags"] and "daily_deviations" in r["flags"]


@pytest.mark.parametrize("price,flag", [(None,"closing_tick_unavailable"),(25390.60,"closing_tick_mismatch")])
def test_no_false_close_confirmation(market,price,flag):
    with Session(market) as s:
        add_tick(s,CLOSE+9*MINUTE)
        add_tick(s,CLOSE+11*MINUTE,lag=11)
        if price:
            add_tick(s,CLOSE+12*MINUTE,price)
        s.commit()
    result = rc.reconcile(market, DAY, CAL, DUE, REPLAY)
    assert flag in result["flags"] and "invalid_closing_ticks" in result["flags"]
    assert "high" in result["daily_reference"]["review_fields"]


def test_tick_range_checks_every_event_and_unknowns(market,monkeypatch):
    monkeypatch.setattr(rc, "yahoo", lambda *_: {START:dict(low=25295,high=25296,close=25295.10)})
    with Session(market) as s:
        add_tick(s, START+timedelta(seconds=1), 25300, source="groww")
        add_tick(s, START+timedelta(seconds=4), 25295.10, source="groww")
        s.commit()
    r = rc.reconcile(market, DAY, CAL, DUE, REPLAY)
    assert r["minute_reference"]["outside_tolerance"] == 0
    assert "tick_range_deviations" in r["flags"]
    stats = r["local"]["tick_ranges"]
    assert (stats["checked"],stats["outside"],stats["unchecked"]) == (3,1,3)


def test_close_report_waits_for_passive_window(market,monkeypatch,tmp_path):
    calls = []
    monkeypatch.setattr(validation,"audit",lambda *args: calls.append(True) or REPLAY.copy())
    for now in (CLOSE+2*MINUTE,STOP,DUE-timedelta(seconds=1)):
        validation.update_report(market,None,DAY,CAL,now,tmp_path)
    assert not calls
    validation.update_report(market,None,DAY,CAL,DUE,tmp_path)
    assert calls == [True]
    assert json.loads((tmp_path/(DAY+".json")).read_text())["reconciliation"]["through_exclusive_ist"] == "15:30"
