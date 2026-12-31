import json
from datetime import timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from data_platform.storage.models import Base
from paper import reconciliation as rc, validation as validator
from research.replay import session_bounds, store, store_index

DAY = "2026-12-28"
CAL = {DAY: ["09:15", "09:17"]}
START, END = session_bounds(DAY, CAL)
REPLAY = dict(deterministic=True, coverage_matches=True, differences=0,
              unresolved=False, longest_worker_gap_seconds=3)


@pytest.fixture
def engine(monkeypatch):
    db = create_engine("sqlite://")
    Base.metadata.create_all(db)
    with Session(db) as s:
        for sec in range(0, 120, 3):
            t = START + timedelta(seconds=sec)
            ts = t.timestamp()*1000
            store_index(s, "groww", t, dict(value=25000, tsInMillis=ts), simulated=False)
            store_index(s, "groww", t, dict(value=1, tsInMillis=ts), simulated=True)
            for side in ("CE", "PE"):
                terms = dict(symbol="NIFTY"+side, token=side, source="groww", side=side,
                             expiry=DAY, strike=25000, lot=65, tick=.05)
                store(s, terms, t, dict(tsInMillis=ts-500, buyBook={"1":dict(price=99, qty=65)},
                      sellBook={"1":dict(price=100, qty=65)}), simulated=False)
        s.commit()
    monkeypatch.setattr(rc, "yahoo", lambda start,end: {
        t:dict(close=25000,low=24999,high=25001) for t in (START, START+rc.MINUTE) if t<end})
    monkeypatch.setattr(rc, "nse", lambda day: dict(open=25000,high=25000,low=25000,closing=25000))
    return db


def test_broker_alignment_and_differences(engine):
    from data_platform.storage.models import BrokerSnapshot
    from scripts.indmoney_service import include_recorded
    keys = {f"{DAY}/25000/{side}/65": {"code": side} for side in ("CE", "PE")}
    selected = {}
    include_recorded(engine, keys, selected, START, END)
    assert set(selected) == set(keys)
    with Session(engine) as s:
        for sec in range(0, 120, 3):
            # One already-confirmed poll at decision time. All others arrive later.
            received = START + timedelta(seconds=sec+(-.4 if sec == 9 else .4))
            snapshot = dict(spot=25100 if sec == 0 else 25000,
                            books={key: [101,102] if sec == 0 else [99,100] for key in keys})
            if sec == 6:
                snapshot["books"] = {}
            s.add(BrokerSnapshot(source="indmoney", observed_at=received,
                requested_at=received-timedelta(seconds=2 if sec == 3 else .1),
                response={}, snapshot=snapshot))
        s.commit()
    report = rc.reconcile(engine, DAY, CAL, END, REPLAY)
    cross = report["cross_broker"]
    assert cross["state"] == "divergent" and cross["slow_batches"] == 1
    assert cross["index"]["matched"] == 39 and cross["index"]["outside"] == 1
    assert cross["options"]["missing_contract"] == 2
    assert cross["options"]["matched"] == 76 and cross["options"]["outside"] == 2
    assert cross["options"]["examples"][0]["points"] == -2
    assert cross["options"]["either_outside"] == 2
    point, = cross["series"]
    assert (point["age_ms"], point["request_ms"], point["skew_ms"]) == (500, 100, 400)
    assert point["ask"] == point["bid"] == point["mid"] == 2
    from research.freshness import study
    with Session(engine) as s:
        results = study(s, DAY, CAL)["results"]
        assert results[0]["book_observations"] == results[-1]["book_observations"] == 2
    assert "broker_divergence" in report["flags"]
    assert not report["option_prices_independently_verified"]


def test_one_side_can_fail_while_midpoint_passes():
    from paper.cross_broker import option_flags
    assert option_flags([19.90, 20.10], [20, 20], .05) == (False, False, False)
    assert option_flags([19.85, 20.05], [20, 20], .05) == (True, False, False)
    assert option_flags([19.95, 20.15], [20, 20], .05) == (False, True, False)


def test_independent_coverage_cannot_pass_on_one_matching_sample(engine):
    from data_platform.storage.models import BrokerSnapshot
    with Session(engine) as s:
        s.add(BrokerSnapshot(source="indmoney", observed_at=START, requested_at=START,
                             response={}, snapshot={"spot": 25000, "books": {}}))
        s.commit()
    result = rc.reconcile(engine, DAY, CAL, END, REPLAY)
    cross = result["cross_broker"]
    assert cross["state"] == "incomplete" and "broker_coverage" in result["flags"]
    assert cross["index"]["matched"] == 1 and cross["index"]["missing_time"] == 39
    assert cross["options"]["matched"] == 0


def test_completed_minutes_and_healthy_session(engine):
    r = rc.reconcile(engine, DAY, CAL, START+timedelta(seconds=95))
    assert r["local"]["expected_minutes"] == 1 and r["local"]["index_samples"] == 20
    assert r["minute_reference"]["matched"] == 1 and r["daily_reference"]["error"] == "not_due"
    final = rc.reconcile(engine, DAY, CAL, END, REPLAY)
    assert final["status"] == "INDEX_MATCH" and final["review_required"]
    assert final["local"]["paired_batches"] == 40
    assert final["local"]["depth_lag_seconds"]["p95"] == .5
    assert not final["option_prices_independently_verified"]
    assert final["cross_broker"]["state"] == "unavailable"
    assert r["data_quality"] is None
    assert final["data_quality"]["grade"] == "B"


def test_event_alignment_sizes_stale_and_invalid_updates(engine):
    from growwapi.groww.proto.proto_parser import StocksSocketResponseProtoDto
    from data_platform.storage.models import DepthEvent, IndependentDepth
    from research.session_quality import evaluate
    from paper.event_quality import grade

    def grow(ms, side="CE"):
        at = START+timedelta(milliseconds=ms)
        dto = StocksSocketResponseProtoDto()
        depth = dto.stocksMarketDepth
        depth.tsInMillis = int(at.timestamp()*1000)
        depth.buyBook[1].price, depth.buyBook[1].qty = 99, 65
        depth.sellBook[1].price, depth.sellBook[1].qty = 100, 130
        return DepthEvent(symbol="NIFTY"+side, token=side, event_at=at,
            received_at=at, written_at=at, raw_payload=dto.SerializeToString())

    def other(ms, bid=99, valid=True):
        at = START+timedelta(milliseconds=ms)
        data = dict(bids=[dict(price=bid, quantity=130)], asks=[dict(price=99.95, quantity=130)])
        return IndependentDepth(contract=f"{DAY}/25000/CE/65", token="123",
            sent_at=at, received_at=at, written_at=at,
            raw_payload=json.dumps(dict(data=data)).encode() if valid else b"bad")

    with Session(engine) as session:
        session.add_all([grow(50), other(100), grow(100), grow(150, "PE"),
                         grow(1600), grow(1601), other(2000, bid=97), grow(2200),
                         other(2250, valid=False), grow(2300), grow(120000)])
        session.commit()
        result = evaluate(session, DAY, CAL)
    e = result["event_comparison"]
    assert e["groww"] == 7 and e["indmoney"] == 3
    assert e["invalid_indmoney"] == 1 and e["missing"] == 3 and e["stale"] == 1
    assert e["matched"] == e["bid_size_diff"] == e["spread_diff"] == 3
    assert e["ask_size_diff"] == e["ask_outside"] == 0
    assert e["liquid_agreement"] == 2 and e["either_outside"] == 1
    assert e["receipt_gap_ms"][250] == dict(matched=1, outside=1)
    assert e["minute_coverage"] == .5 and e["mean_spread_gap_paise"] == 205/3
    report = rc.reconcile(engine, DAY, CAL, END, REPLAY)
    assert report["event_comparison"] == e and result["data_quality"] == report["data_quality"]
    local = report["local"]
    assert e["paired_minutes"] == 0
    with Session(engine) as session:
        session.execute(DepthEvent.__table__.delete())
        session.execute(IndependentDepth.__table__.delete())
        for ms in (500, 60500):
            for side in ("CE", "PE"):
                packet = other(ms-50)
                packet.contract = f"{DAY}/25000/{side}/65"
                session.add_all([packet, grow(ms, side)])
        session.commit()
        clean = evaluate(session, DAY, CAL)["event_comparison"]
    assert clean["paired_minutes"] == 2 and clean["paired_coverage"] == 1
    poll = dict(state="within_tolerance")
    assert grade(local, poll, clean)["grade"] == "A"
    assert grade(local, poll, e)["grade"] == "B"
    assert grade(dict(local, depth_runtime_missing=1), poll, clean)["grade"] == "C"
    assert grade(dict(local, index_samples=0), poll, clean)["grade"] == "D"


def test_missing_data_and_mismatch(engine, monkeypatch):
    monkeypatch.setattr(rc, "yahoo", lambda *args: {START:dict(close=25100)})
    monkeypatch.setattr(rc, "nse", lambda day: (_ for _ in ()).throw(TimeoutError()))
    with engine.begin() as conn:
        conn.execute(rc.IndexSample.__table__.delete().where(rc.IndexSample.observed_at >= START+rc.MINUTE))
        conn.execute(rc.QuoteSample.__table__.update().values(ask=98))
    r = rc.reconcile(engine, DAY, CAL, END, dict(REPLAY, differences=1))
    assert r["status"] == "REVIEW"
    assert r["local"]["missing_index_ist"] == ["09:16"]
    assert r["local"]["issues"]["crossed"] == 80
    assert r["minute_reference"]["outliers"][0]["points"] == -100
    assert {"minute_deviations","insufficient_minute_reference","daily_reference_unavailable",
            "replay_review","missing_index_or_paired_depth"} <= set(r["flags"])


def test_extra_index_observations_never_change_regular_results(engine):
    with Session(engine) as s:
        for sec, price in [(1, 25002), (2, 24999)]:
            at = START+timedelta(seconds=sec)
            store_index(s, rc.PROBE_SOURCE, at, dict(value=price, tsInMillis=at.timestamp()*1000),
                        simulated=False)
        s.commit()
    result = rc.reconcile(engine, DAY, CAL, END, REPLAY)
    local = result["local"]
    assert result["status"] == "INDEX_MATCH"
    assert local["first_observed_at"] == START.isoformat()
    assert local["last_observed_at"] == (END-timedelta(seconds=3)).isoformat()
    assert local["index_samples"] == local["index_probe"]["regular"]["unique_events"] == 40
    assert local["sampled_ohlc"]["high"] == local["sampled_ohlc"]["low"] == 25000
    assert local["index_probe"]["combined"]["high"] == 25002
    assert local["index_probe"]["combined"]["low"] == 24999


def test_one_sided_quotes_have_distinct_counts_and_no_pairs(engine):
    table = rc.QuoteSample.__table__
    with engine.begin() as conn:
        conn.execute(table.update().where(table.c.observed_at < START+rc.MINUTE).values(bid=0, bid_size=0))
        conn.execute(table.update().where(table.c.observed_at >= START+rc.MINUTE).values(ask=0, ask_size=0))
    local = rc.reconcile(engine, DAY, CAL, END, REPLAY)["local"]
    assert local["issues"] == {"no_bid": 40, "no_ask": 40}
    assert local["paired_batches"] == 0


def test_provider_validation(monkeypatch):
    archive = "Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value\n"
    monkeypatch.setattr(rc, "fetch", lambda url: archive+"NIFTY 50,28-12-2026,100,120,90,115")
    assert rc.nse(DAY)["closing"] == 115
    assert rc.reference(rc.nse, "2026-12-29")[0] == {}
    data = dict(meta=dict(symbol="^NSEI", dataGranularity="1m"),
                timestamp=[START.timestamp(), END.timestamp()],
                indicators=dict(quote=[dict(close=[100,99],low=[98,99],high=[101,99])]))
    monkeypatch.setattr(rc, "fetch", lambda url: json.dumps(dict(chart=dict(result=[data]))))
    assert rc.yahoo(START, END) == {START:dict(close=100,low=98,high=101)}
    data["meta"]["symbol"] = "OTHER"
    assert rc.reference(rc.yahoo, START, END)[0] == {}


def test_delayed_daily_report_retries_without_rerunning_audit(engine, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(validator, "audit", lambda *args: calls.append(True) or REPLAY.copy())
    daily = rc.nse
    monkeypatch.setattr(rc, "nse", lambda day: {})
    def update(t):
        validator.update_report(engine, None, DAY, CAL, t, tmp_path)
    update(START+rc.MINUTE)
    assert (tmp_path/(DAY+".intraday.json")).exists()
    update(END+2*rc.MINUTE)
    path = tmp_path/(DAY+".json")
    assert json.loads(path.read_text())["reconciliation"]["status"] == "REVIEW"
    monkeypatch.setattr(rc, "nse", daily)
    update(END+3*rc.MINUTE)
    assert json.loads(path.read_text())["reconciliation"]["status"] == "REVIEW"
    update(END+32*rc.MINUTE)
    assert json.loads(path.read_text())["reconciliation"]["status"] == "INDEX_MATCH"
    assert calls == [True]


def test_ranges_retry_even_when_closes_matched(engine, monkeypatch, tmp_path):
    complete = rc.yahoo
    monkeypatch.setattr(validator, "audit", lambda *args: REPLAY.copy())
    monkeypatch.setattr(rc, "yahoo", lambda *_: {START:dict(close=25000), START+rc.MINUTE:dict(close=25000)})
    validator.update_report(engine, None, DAY, CAL, END+2*rc.MINUTE, tmp_path)
    path = tmp_path/(DAY+".json")
    first = json.loads(path.read_text())["reconciliation"]
    assert first["minute_reference"]["coverage"] == 1
    assert "insufficient_tick_ranges" in first["flags"]
    monkeypatch.setattr(rc, "yahoo", complete)
    validator.update_report(engine, None, DAY, CAL, END+32*rc.MINUTE, tmp_path)
    assert json.loads(path.read_text())["reconciliation"]["status"] == "INDEX_MATCH"


def test_startup_and_runtime_issues_remain_visible(engine):
    with engine.begin() as c:
        t = rc.IndexSample.observed_at
        c.execute(rc.IndexSample.__table__.delete().where(
            (t < START+timedelta(seconds=9)) |
            (t.between(START+timedelta(seconds=30), START+timedelta(seconds=33)))))
        c.execute(rc.QuoteSample.__table__.update().where(rc.QuoteSample.observed_at.in_(
            [START, START+timedelta(seconds=3), START+timedelta(seconds=30)])).values(event_at=None))
    r = rc.reconcile(engine, DAY, CAL, END, REPLAY)
    q = r["local"]
    assert q["opening_delay_seconds"] == 9
    assert q["runtime_gaps_over_6s"] == 1 and q["gaps_over_6s"] == 2
    assert q["depth_startup_missing"] == 4 and q["depth_runtime_missing"] == 2
    assert q["depth_pending_contracts"] == 0 and q["first_depth_wait_seconds"]["maximum"] == 6
    assert q["issues"]["missing"] == 6 and "feed_quality" in r["flags"]


def test_december_28_gap_pattern():
    """Reproduce the recorded boundaries with synthetic intervening ticks and books."""
    db = create_engine("sqlite://")
    Base.metadata.create_all(db)
    start, end = session_bounds(DAY, {DAY:["09:15","15:30"]})

    def at(clock):
        return rc.datetime.fromisoformat(DAY+"T"+clock+"+05:30").astimezone(rc.UTC)

    before, after = at("15:20:36.267470"), at("15:20:42.458481")
    ticks = []
    for t, stop in [(at("09:15:18.542578"), before), (after, end)]:
        while t < stop:
            ticks.append(dict(source="groww", simulated=False, observed_at=t, event_at=t, price=25300))
            t += timedelta(seconds=3)
    ticks.append(dict(source="groww", simulated=False, observed_at=before, event_at=before, price=25300))
    with Session(db) as s:
        s.execute(rc.IndexSample.__table__.insert(), ticks)
        for first, second, strikes in [
            ("09:15:18.542578","09:15:21.795661",[25250,25300,25350]),
            ("09:15:24.877066","09:15:27.947589",[25200]),
            ("09:15:55.456477","09:15:58.504433",[25150]),
            ("09:31:09.280079","09:31:12.410103",[25100]),
            ("10:38:46.589391","10:38:49.693138",[25400]),
        ]:
            for k in strikes:
                for side in ("CE","PE"):
                    terms = dict(symbol=f"NIFTY{k}{side}", token=f"{k}{side}", source="groww",
                                 side=side, expiry="2026-12-29", strike=k, lot=65, tick=.05)
                    store(s, terms, at(first), None, simulated=False)
                    store(s, terms, at(second), dict(tsInMillis=at(second).timestamp()*1000,
                          buyBook={"1":dict(price=99, qty=65)}, sellBook={"1":dict(price=100, qty=65)}),
                          simulated=False)
        q, _ = rc.scan(s, start, end)
    assert q["opening_delay_seconds"] == 18.543
    assert q["max_runtime_gap_seconds"] == 6.191 and q["runtime_gaps_over_6s"] == 1
    assert q["depth_startup_missing"] == 14 and q["depth_runtime_missing"] == 0
    assert q["depth_pending_contracts"] == 0
