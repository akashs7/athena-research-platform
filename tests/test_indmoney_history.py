from datetime import date, timedelta
from unittest.mock import Mock

import pytest
import pandas as pd
import pyarrow.parquet as pq
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session

from data_platform.storage.models import Base, HistoricalSession, IndexSample, Candle
from scripts import indmoney_history as history
from data_platform.features.pipeline import technical_vector, opening_range
from research.indicators import extract_raw
from research.historical_dataset import (barrier_label, excursions, packets, readings, FEATURES,
                                         BARRIER_VERSION, LEGACY_VERSION)
from research.historical_parquet import write

DAY = date(2026, 8, 24)
START, END = history.bounds(DAY)
INDEX = history.INDEX
OPTION = "NIFTY26AUG2523950CE"


def fixture(n=375):
    return [dict(ts=int(START.timestamp())+60*i, o=25000+i, h=25002+i, l=24999+i,
                 c=25001+i, v=0) for i in range(n)]


def client(symbol, bars):
    mock = Mock()
    mock.get.return_value.json.return_value = dict(success=True,data={symbol:dict(candles=bars)})
    return mock


def test_paths_units_timestamps_and_extra_hours():
    bars = fixture(2)
    extra = dict(bars[0],ts=int(END.timestamp()))
    api = client(INDEX,[extra,*bars[::-1]])
    excluded = {}
    assert history.historical(api,INDEX,DAY,DAY,excluded) == {DAY:bars}
    assert excluded == {DAY:["15:30"]}
    path,params,_ = api.get.call_args.args
    assert path == "historical/1minute" and params["scrip-codes"] == INDEX
    assert params["start_time"] == int(START.timestamp())*1000
    assert params["end_time"] == int(END.timestamp())*1000-1
    api = client(OPTION,bars)
    assert history.historical(api,OPTION,DAY,DAY) == {DAY:bars}
    path,params,_ = api.get.call_args.args
    assert path == "historical/expired/1minute" and params["trading-symbols"] == OPTION
    with pytest.raises(ValueError):
        history.historical(api,INDEX,DAY,DAY)
    with pytest.raises(ValueError):
        history.historical(api,INDEX,DAY,DAY+timedelta(days=7))
    for invalid in ([bars[0]]*2,[dict(bars[0],h=1)],[dict(bars[0],ts=bars[0]["ts"]*1000)],
                    [dict(bars[0],c=float("nan"))]):
        with pytest.raises(ValueError):
            history.historical(client(INDEX,invalid),INDEX,DAY,DAY)


def test_excursions_use_first_extreme_and_exclude_the_entry_candle_range():
    bars = [dict(c=100,h=150,l=50),dict(h=105,l=102),dict(h=105,l=98),dict(h=112,l=90)]
    assert excursions(bars,0,1) == (.05,0,1,0)
    assert excursions(bars,0,2) == (.05,.02,1,2)


def test_first_barrier_uses_only_future_ranges_and_stops_at_first_hit():
    bars = [dict(c=100,h=110,l=90)]+[dict(c=100,h=100.9,l=99.1) for _ in range(120)]
    assert barrier_label(bars,0,120,.5) == (0,120,None)
    bars[120]["l"] = 99
    assert barrier_label(bars,0,120,.5) == (-1,120,None)
    bars[12]["h"] = 101
    assert barrier_label(bars,0,120,.5) == (1,12,None)
    bars[12]["l"] = 99
    assert barrier_label(bars,0,120,.5) == (None,12,"ambiguous")
    assert barrier_label(bars,0,120,0) == (None,None,"unavailable_volatility")


def test_archive_isolation_quality_and_export(tmp_path,monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    bars = fixture()
    bars[30]["c"] -= 2  # Include a loss so Wilder RSI has a nonzero denominator.
    monkeypatch.setattr(history,"nse",lambda day:dict(open=25000, high=25376,low=24999,closing=25000))
    audit = history.validate(engine,DAY,INDEX,bars)
    assert audit["eligible"] and audit["nse_bps"]["closing"] != 0
    assert not history.validate(engine,DAY,INDEX,bars[:-1])["eligible"]
    assert not history.validate(engine,DAY,OPTION,bars)["eligible"]
    assert history.archive(engine,DAY,INDEX,bars,audit) == 1
    assert history.archive(engine,DAY,INDEX,bars,audit) == 0
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(Candle)) == 0
        assert s.scalar(select(func.count()).select_from(IndexSample)) == 0
        result, = packets(s,DAY,DAY)
        assert result["rows"][49]["eligible_90"]
        assert result["rows"][49]["return_90"] == pytest.approx(25140/25050-1)
        assert result["rows"][49]["at"] == START+50*history.MINUTE
        assert not result["rows"][-1]["eligible_60"]
        assert not result["rows"][48]["eligible_90"]
        assert "spot" not in result["rows"][49]
        manifest = write([result], tmp_path/"export")
        assert len(manifest["features"]) == 12
        assert manifest["sessions"][0]["absolute_move_bps"] == pytest.approx(150)
        saved = pq.read_table(tmp_path/"export"/manifest["sessions"][0]["file"])
        assert len(saved) == 375 and saved["barrier_90"][49].as_py() == 1
        assert saved["barrier_90"][-1].as_py() is None
        assert saved["max_up_return_90"][49].as_py() == pytest.approx(91/25050)
        assert saved["future_range_90"][49].as_py() == pytest.approx(92/25050)
        assert saved["time_to_high_90"][49].as_py() == 90
        assert saved["max_down_return_90"][-1].as_py() is None
        v2 = dict(result,version=BARRIER_VERSION,rows=[
            {k:v for k,v in row.items() if not k.startswith(("max_","time_to_","future_range_"))}
            for row in result["rows"]])
        assert write([v2],tmp_path/"v2")["version"] == BARRIER_VERSION
        legacy = dict(v2,version=LEGACY_VERSION,rows=[
            {k:v for k,v in row.items() if not k.startswith("barrier_")} for row in v2["rows"]])
        legacy.pop("absolute_move_bps")
        old = write([legacy],tmp_path/"legacy")
        assert old["version"] == LEGACY_VERSION and "absolute_move_bps" not in old["sessions"][0]
        with pytest.raises(ValueError,match="incompatible"):
            write([legacy,dict(result,day="2026-08-25")],tmp_path/"mixed")
        s.add(IndexSample(source="groww", event_at=START,observed_at=START,
                          price=23000,simulated=False))
        s.commit()
    failed = history.validate(engine,DAY,INDEX,bars)
    assert not failed["eligible"] and failed["ticks_outside"] == 1
    assert history.archive(engine,DAY,INDEX,bars,failed) == 1
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(HistoricalSession)) == 2


def test_pagination_and_missing_data(monkeypatch):
    monkeypatch.setattr(history.time, "sleep", lambda _:None)
    api = client(INDEX,None)
    first = DAY-timedelta(days=14)
    engine = create_engine("sqlite://")
    windows = list(history.backfill(api,engine,first,DAY))
    assert [w["state"] for w in windows] == ["empty"]*3
    assert windows[0]["last"] == str(first+timedelta(days=6))
    assert windows[1]["first"] == str(first+timedelta(days=7))
    assert windows[2]["first"] == windows[2]["last"] == str(DAY)
    assert api.get.call_count == 3


def test_technical_history_is_causal_and_isolates_gaps():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    bars = fixture(130)
    bars[65]["c"] -= 1
    audit = dict(count=130,eligible=False,flags=["missing_minutes"])
    history.archive(engine,DAY,INDEX,bars,audit)
    with Session(engine) as session:
        before, = packets(session,DAY,DAY)
    del bars[68]
    history.archive(engine,DAY,INDEX,bars,dict(audit,count=129))
    with Session(engine) as session:
        after, = packets(session,DAY,DAY)
    for name in ("roc_10","orb_15","ema_cross","bb_width","realized_vol_30"):
        assert before["rows"][60][name] == after["rows"][60][name]
    assert after["rows"][68]["bars"] == 1
    assert after["rows"][60]["return_60"] is None
    assert after["rows"][60]["exclude_60"] == "index_gap"
    assert after["rows"][60]["barrier_exclude_60"] == "index_gap"
    assert after["rows"][60]["max_up_return_60"] is None
    assert not any(row["eligible_60"] for row in after["rows"])


def test_batched_vectors_match_worker_across_window_boundary():
    bars = [dict(ts=START+i*history.MINUTE, open=25000, high=25030+i%9, low=24960-i%11,
                 close=25000+(i*7)%23,volume=0) for i in range(375)]
    opening = opening_range(bars, START)
    batch = list(readings(bars, opening))
    for n in (50, 100, 299, 300, 301, 375):
        vector = technical_vector(pd.DataFrame(bars[:n]), "NIFTY", START+n*history.MINUTE,
                                  session_start=START, opening=opening)
        expected = extract_raw(vector)
        for k in FEATURES:
            assert batch[n-1][k] == pytest.approx(expected[k])


def test_expand_counts_existing_and_skips_failed_dates(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(history.time, "sleep", lambda _:None)
    days = [DAY-timedelta(days=i) for i in range(4)]
    history.archive(engine, DAY, INDEX, fixture(), dict(eligible=True,flags=[]))
    monkeypatch.setattr(history,"historical",lambda *_: {d:fixture() for d in sorted(days)})
    monkeypatch.setattr(history,"validate",lambda _,day,*args: dict(eligible=day!=days[1],flags=[]))
    results = list(history.expand(None,engine,days[-1],DAY,2))
    assert [r["day"] for r in results] == list(map(str,days[1:3]))
    assert results[-1]["total_eligible"] == 2
    assert not list(history.expand(None,engine,days[-1],DAY,2))
    with pytest.raises(ValueError, match="Only 3"):
        list(history.expand(None,engine,days[-1],DAY,4))
