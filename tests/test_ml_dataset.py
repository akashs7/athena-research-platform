from datetime import date, datetime, timedelta
import json
from hashlib import sha256

import pyarrow.parquet as pq
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from data_platform.storage.models import Base, BrokerSnapshot, ContextSnapshot, IndexSample
from research import ml_dataset as ml
from research.ml_parquet import write
from research.replay import MINUTE, session_bounds, store

DAY = "2026-12-31"
CAL = {DAY: ["09:15","11:10"]}
START, END = session_bounds(DAY, CAL)


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for i in range(115*20):
            at = START+timedelta(seconds=i*3)
            db.add(IndexSample(observed_at=at, event_at=at, price=25000+i/100,
                               source="groww", simulated=False))
        db.add(IndexSample(observed_at=START+50*MINUTE, event_at=START+50*MINUTE,
                           price=1, source="groww", simulated=True))
        for i, score in [(50, -.5), (51, .5)]:
            at = START+i*MINUTE
            db.add(ContextSnapshot(trading_day=date.fromisoformat(DAY), observed_at=at,
                payload=dict(observed=at.isoformat(), markets={}, finbert=dict(status="ok", revision="test"),
                             news=[dict(published=at.isoformat(), finbert_score=score)])))
        db.commit()
        yield db
    engine.dispose()


def test_export_as_of_labels_and_manifest(session, tmp_path):
    with pytest.raises(ValueError):
        ml.extract(session, DAY, CAL, as_of=END)
    data = ml.extract(session, DAY, CAL, as_of=END+3*MINUTE)
    rows = data["rows"]
    from research.indicators import RESEARCH_TECHNICAL
    assert data["version"] == "nifty-minute-v2"
    assert set(RESEARCH_TECHNICAL) <= set(data["features"])
    assert all(rows[50][k] is not None for k in RESEARCH_TECHNICAL)
    assert all(rows[49][k] is None for k in RESEARCH_TECHNICAL)
    assert len(rows) == 115 and rows[49]["feature_exclusion"] == "insufficient_bars"
    assert rows[50]["news_sentiment"] == -.5 and rows[51]["news_sentiment"] == .5
    assert rows[72]["feature_exclusion"] == "missing_finbert"
    assert rows[50]["spot"] == 25010
    assert rows[50]["return_60"] == pytest.approx(25022/25010-1)
    assert rows[50]["matures_60"] == START+110*MINUTE
    assert rows[50]["direction_60"] == 1 and rows[50]["exclude_90"] == "past_close"
    assert rows[50]["return_90"] is None and not rows[50]["eligible_60"]
    assert "lab_inputs" not in session.info
    out = tmp_path/"dataset"
    packet = json.loads(json.dumps(data, default=datetime.isoformat))
    manifest = write([packet], out)
    assert manifest["sessions"][0]["training_windows"]["60"] == 0
    assert manifest["sessions"][0]["technical_windows"]["60"] == 5
    for name, digest in manifest["files"].items():
        assert sha256((out/name).read_bytes()).hexdigest() == digest
    saved = pq.read_table(out/f"{DAY}.rows.parquet").to_pylist()
    assert saved == rows and len(pq.read_table(out/f"{DAY}.quotes.parquet")) == 0
    with pytest.raises(FileExistsError):
        write([packet], out)
    with pytest.raises(ValueError):
        write([packet, packet], tmp_path/"duplicate")
    assert not (tmp_path/"duplicate").exists()
    packet["rows"][50]["finbert_at"] = START+51*MINUTE
    with pytest.raises(ValueError,match="Sentiment unavailable"):
        write([packet],tmp_path/"late")
    assert not (tmp_path/"late").exists()


def test_receipt_gap_and_no_future_book_evidence(session, monkeypatch, tmp_path):
    monkeypatch.setattr(ml, "evaluate", lambda *args:dict(data_quality=dict(grade="B", reasons=[])))
    at = START+50*MINUTE
    evidence = {}
    for side in ("CE", "PE"):
        terms = dict(symbol="NIFTY"+side, token=side, source="groww", side=side,
                     expiry=DAY, strike=25000, lot=65, tick=.05)
        for seen in (at, at+MINUTE):
            store(session, terms, seen, dict(tsInMillis=seen.timestamp()*1000,
                buyBook={"1":dict(price=99, qty=65)}, sellBook={"1":dict(price=100, qty=65)}),
                simulated=False)
        evidence[f"{DAY}/25000/{side}/65"] = [99,100]
    for seen in (at+timedelta(milliseconds=1), at+MINUTE):
        session.add(BrokerSnapshot(source="indmoney", observed_at=seen,
            requested_at=seen, response={}, snapshot=dict(books=evidence)))
    session.commit()
    result = ml.extract(session, DAY, CAL, as_of=END+3*MINUTE)
    assert result["rows"][50]["eligible_60"]
    assert [q["at"] for q in result["quotes"]] == [at+MINUTE]*2
    write([result],tmp_path/"valid")
    result["quotes"][0]["indmoney_at"] = at+2*MINUTE
    with pytest.raises(ValueError,match="Verified quote unavailable"):
        write([result],tmp_path/"late")
    gap = START+80*MINUTE
    session.query(IndexSample).filter(IndexSample.observed_at.between(
        gap+timedelta(seconds=15),gap+timedelta(seconds=24))).delete()
    session.commit()
    row = ml.extract(session, DAY, CAL, as_of=END+3*MINUTE)["rows"][50]
    assert row["exclude_60"] == "index_gap" and row["return_60"] is None
    assert not row["eligible_60"]
