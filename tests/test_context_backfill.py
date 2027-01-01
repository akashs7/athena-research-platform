from datetime import date, timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine

from scripts import indmoney_backfill as bf
from data_platform.storage.models import HistoricalSession


def test_expiry_roll_includes_final_day_and_rejects_missing_month():
    expiry = date(2026,12,29)
    following = expiry+timedelta(days=1)
    active = {"NIFTY-FUT-2027-01-25":"NFO_1","NIFTY-FUT-2027-02-23":"NFO_2"}
    expired = [dict(expiry=str(expiry),trading_symbol="NIFTY26DEC29FUT")]
    jobs = bf.plan([expiry,following],expired,active,"vix")
    assert jobs["NIFTY-FUT-2026-12-29","NIFTY26DEC29FUT"]==[expiry]
    assert jobs["NIFTY-FUT-2027-01-25","NFO_1"]==[expiry,following]
    assert jobs["NIFTY-FUT-2027-02-23","NFO_2"]==[following]
    with pytest.raises(ValueError,match="Missing monthly"):
        bf.plan([date(2026,10,1)],expired,active,"vix")


def test_context_features_use_prior_minutes_and_preserve_gaps():
    bars = [dict(ts=i*60,c=100+i,v=1) for i in range(45)]
    front = [dict(b) for b in bars]
    front[30].update(c=131,v=2)
    vix = bars[:15]+bars[16:]
    result = list(bf.derived_rows(bars,front,bars,vix))
    assert result[29]["front_relative_volume_30"] is None
    assert result[30]["front_relative_volume_30"]==2
    assert result[30]["front_basis_bps"]==pytest.approx(10000/130)
    assert result[15]["vix_fraction"] is None
    assert result[25]["vix_return_10"] is None
    assert result[26]["vix_return_10"]==pytest.approx(126/116-1)
    front[-1].update(c=300,v=100)
    assert result[:-1]==list(bf.derived_rows(bars,front,bars,vix))[:-1]


def test_page_retry_archive_and_exact_alignment(monkeypatch):
    engine = create_engine("sqlite://")
    HistoricalSession.__table__.create(engine)
    day = date(2026,12,29)
    prior = day-timedelta(days=1)
    start = int(bf.bounds(day)[0].timestamp())
    bars = [dict(ts=start+60*i,c=100,v=1) for i in range(375)]
    bf.archive(engine,day,bf.INDEX,bars,dict(eligible=True))
    with engine.connect() as conn:
        source = {day:conn.scalar(bf.select(HistoricalSession.digest)),prior:"earlier"}
    fetch = Mock(side_effect=[({day:bars[:374]},{}),({prior:[]},{}),({day:bars},{})])
    monkeypatch.setattr(bf,"fetch",fetch)
    assert list(bf.collect(engine,None,"INDIA-VIX","vix",[prior,day],source))==["missing","complete"]
    with pytest.raises(ValueError,match="Incomplete instrument"):
        list(bf.export_context(engine,{day:source[day]}))
    for name in ("NIFTY-FUT-2026-12-29","NIFTY-FUT-2027-01-25"):
        fetch.side_effect=[({day:bars},{})]
        assert list(bf.collect(engine,None,name,"f",[day],source))==["complete"]
    packet, = bf.export_context(engine,{day:source[day]})
    assert packet["front"]=="NIFTY-FUT-2026-12-29"
    assert len(packet["rows"])==375
    assert packet["instruments"]["INDIA-VIX"]["missing_ist"]==[]
