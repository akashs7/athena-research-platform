from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from growwapi.groww.constants import FeedConstants
from growwapi.groww.feed import Feed, FeedStation
from growwapi.groww.proto.proto_parser import StocksSocketResponseProtoDto
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from data_platform.storage.depth_events import DepthArchive, DepthEvent
from research.replay import utc


def test_sdk_callback_preserves_raw_events_and_drains(tmp_path):
    engine = create_engine("sqlite:///"+str(tmp_path/"depth.db"))
    DepthEvent.__table__.create(engine)
    factory = sessionmaker(engine)
    now = datetime.now(timezone.utc)
    archive = DepthArchive(now-timedelta(minutes=1), now+timedelta(minutes=1),
                           factory.begin, lambda *a, **kw: None)
    station = FeedStation()
    archive.feed = SimpleNamespace(_feed_station=station)
    topic = FeedConstants.get_market_depth("FNO", "NSE", "42")
    feed = Feed(topic.get_topic(), archive.callback, topic.get_meta())
    station.add_feed(topic.get_topic(), feed)
    dto = StocksSocketResponseProtoDto()
    dto.stocksMarketDepth.tsInMillis = int(now.timestamp()*1000)
    raw = dto.SerializeToString()
    with archive:
        archive.register({"NIFTYCE":dict(exchange_token="42")})
        feed.update(raw)
        feed.update(b"broken")
        archive.callback({})
    with factory() as session:
        a, b = session.scalars(select(DepthEvent).order_by(DepthEvent.id))
        assert (a.symbol, a.token, a.raw_payload) == ("NIFTYCE", "42", raw)
        assert 0 <= (now-utc(a.event_at)).total_seconds() < .001
        assert now <= utc(a.received_at) <= utc(a.written_at)
        assert b.raw_payload == b"broken" and b.event_at is None
    assert (archive.saved, archive.dropped, archive.undated) == (2, 1, 1)
    engine.dispose()
