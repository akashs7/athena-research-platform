"""Offline tests using the recorder's real protobuf decoder and cache."""
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from data_platform import groww_client as broker
from data_platform.storage.models import Base, IndexAnomaly, IndexSample
from research.quotes import AUCTION_SOURCE, PROBE_SOURCE
from research.replay import store_index

NOW = datetime(2026, 12, 30, 9, 30, tzinfo=timezone.utc)
START = NOW - timedelta(hours=5)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture
def sdk():
    pytest.importorskip("growwapi")
    from growwapi.groww.constants import FeedConstants
    from growwapi.groww.feed import Feed, FeedStation, GrowwFeed
    from growwapi.groww.proto.proto_parser import StocksSocketResponseProtoDto

    feed = object.__new__(GrowwFeed)
    feed._feed_station = FeedStation()
    topic = FeedConstants.get_live_index_topic("CASH", "NSE", "NIFTY")
    cache = Feed(topic.get_topic(), meta=topic.get_meta())
    feed._feed_station.add_feed(topic.get_topic(), cache)

    def message(price):
        msg = StocksSocketResponseProtoDto()
        msg.stocksLiveIndices.tsInMillis = NOW.timestamp()*1000
        if price is not None:
            msg.stocksLiveIndices.value = price
        return msg.SerializeToString()

    return feed, cache, message


@pytest.mark.parametrize("recover", [True, False])
def test_retries_capture_exact_payload_even_after_cache_changes(db, sdk, monkeypatch, recover):
    feed, cache, message = sdk
    clock = Mock()
    clock.now.return_value = NOW
    monkeypatch.setattr(broker, "datetime", clock)
    monkeypatch.setattr(broker.time, "sleep", lambda delay: None)
    original = message(None)
    cache.update(original)
    expected = feed.get_index_value()

    def retry(at, read):
        store_index(db, "groww", at, read, simulated=False, start=START, retried=True)
        if recover:
            cache.update(message(25000))

    final = broker._read_index(feed, START, NOW+timedelta(minutes=1), None, retry)
    cache.update(message(999))
    store_index(db, "groww", NOW, final, simulated=False, start=START)
    db.commit()
    rows = db.scalars(select(IndexAnomaly).order_by(IndexAnomaly.id)).all()
    assert [(r.attempt, r.retried) for r in rows] == (
        [(1, True)] if recover else [(1, True), (2, True), (3, True), (4, False)])
    for row in rows:
        assert row.response == expected
        assert row.response["NSE"]["CASH"]["NIFTY"]["value"] == 0
        assert row.reason == "nonpositive" and row.raw_payload == original
        assert row.event_at == row.observed_at
    assert db.scalars(select(IndexSample.price)).all() == ([25000] if recover else [])


@pytest.mark.parametrize("payload,reason", [(None, "missing"), (b"\xff", "decode_error")])
def test_missing_or_undecodable(db, sdk, payload, reason):
    feed, cache, _ = sdk
    cache.update(payload)
    read = broker._index_snapshot(feed)
    for source in (AUCTION_SOURCE, PROBE_SOURCE):
        store_index(db, source, NOW, read, simulated=False)
    db.commit()
    rows = db.scalars(select(IndexAnomaly)).all()
    assert {r.source for r in rows} == {AUCTION_SOURCE, PROBE_SOURCE}
    assert all(r.event_at is None and r.raw_payload == payload and r.reason == reason for r in rows)
    assert db.scalar(select(IndexSample.id)) is None


def test_future_tick_cannot_become_valid_during_depth_read(db, monkeypatch):
    clock, feed = Mock(), Mock()
    clock.now.return_value = NOW
    monkeypatch.setattr(broker, "datetime", clock)
    future = dict(value=25000, tsInMillis=NOW.timestamp()*1000+20)
    feed.get_index_value.return_value = {"NSE": {"CASH": {"NIFTY": future}}}
    read = broker._read_index(feed, START, NOW+timedelta(milliseconds=150), None)
    store_index(db, "groww", NOW+timedelta(milliseconds=40), read, simulated=False)
    anomaly = db.query(IndexAnomaly).one()
    assert anomaly.reason == "future" and anomaly.observed_at.replace(tzinfo=timezone.utc) == NOW
    assert db.scalar(select(IndexSample.id)) is None
