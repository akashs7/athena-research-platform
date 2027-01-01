import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from data_platform.storage import indmoney_events as ws
from data_platform.storage.models import FuturesTick, IndependentDepth

KEY = "2027-01-05/25000/CE/65"


def test_failed_reader_start_stops_archive_writer(monkeypatch):
    now = datetime.now(timezone.utc)
    stream = ws.IndependentStream(create_engine("sqlite://"), "fixture", now, now+timedelta(minutes=1))
    monkeypatch.setattr(stream.reader, "start", Mock(side_effect=RuntimeError("reader")))
    with pytest.raises(RuntimeError, match="reader"):
        with stream:
            pytest.fail("reader did not start")
    assert stream.shutdown.is_set() and not stream.worker.is_alive()


def test_reader_reconnects_resubscribes_and_persists_raw(tmp_path, monkeypatch):
    engine = create_engine("sqlite:///"+str(tmp_path/"events.db"))
    IndependentDepth.__table__.create(engine)
    now = datetime.now(timezone.utc)
    stream = ws.IndependentStream(engine, "fixture", now-timedelta(seconds=1), now+timedelta(minutes=1))
    stream.select({KEY:"NFO_43989"})
    raw = json.dumps(dict(mode="depth", instrument="43989", timestamp=int(now.timestamp()*1000),
        data=dict(bids=[dict(price=101.1, quantity=65)], asks=[dict(price=101.2, quantity=130)])))
    saved = []
    def finish(*args, **kwargs):
        stream.shutdown.set()
        raise TimeoutError
    first = Mock()
    first.recv.side_effect = ConnectionError
    second = Mock()
    packets = iter([TimeoutError, '{"mode":"heartbeat"}', raw])
    def recv(timeout):
        value = next(packets, None)
        if value is None:
            finish()
        if value is TimeoutError:
            raise TimeoutError
        return value
    second.recv.side_effect = recv
    class Socket:
        def __enter__(self):
            return [first, second][len(saved)-1]

        def __exit__(self, *exc):
            pass

    def connect(url, **kwargs):
        saved.append((url, kwargs))
        return Socket()

    monkeypatch.setattr(ws, "connect", connect)
    with stream:
        assert stream.shutdown.wait(6)
    assert len(saved) == 2
    assert all(url == ws.ENDPOINT and args["additional_headers"] == {"Authorization":"fixture"}
               for url, args in saved)
    for socket in (first, second):
        assert json.loads(socket.send.call_args.args[0]) == dict(
            action="subscribe", mode="depth", level=5, instruments=["NFO:43989"])
    with Session(engine) as session:
        row = session.scalars(select(IndependentDepth)).one()
        assert row.raw_payload == raw.encode() and row.contract == KEY
        assert row.sent_at <= row.received_at <= row.written_at
    assert stream.dropped == stream.failed == 0
    engine.dispose()


def test_stream_excludes_unmapped_and_after_close_and_stops_on_auth(monkeypatch):
    now = datetime.now(timezone.utc)
    stream = ws.IndependentStream(create_engine("sqlite://"), "fixture", now, now+timedelta(minutes=1))
    stream.select({KEY:"NFO_42", "conflict":"NFO_42"})
    raw = b'{"mode":"depth","instrument":"NFO:42"}'
    assert not stream.record(raw, now)
    stream.select({KEY:"NFO_42"})
    assert not stream.record(raw, stream.end)
    assert not stream.record(raw, now-timedelta(seconds=1))
    assert stream.record(raw, now)
    assert stream.queue.get_nowait()["sent_at"] is None
    error = ConnectionError()
    error.response = SimpleNamespace(status_code=403)
    connect = Mock(side_effect=error)
    monkeypatch.setattr(ws, "connect", connect)
    stream._listen()
    connect.assert_called_once()


def test_full_ticks_survive_reconnect_without_entering_depth(tmp_path, monkeypatch):
    db = create_engine("sqlite:///"+str(tmp_path/"futures.db"))
    IndependentDepth.__table__.create(db)
    FuturesTick.__table__.create(db)
    now = datetime.now(timezone.utc)
    start, end = now-timedelta(minutes=1), now+timedelta(minutes=1)
    front, nxt = "NIFTY-FUT-2027-01-25", "NIFTY-FUT-2027-02-23"
    archive = ws.FuturesArchive(db, start, end, {front: "NFO_21", nxt: "NFO_22"})
    stream = ws.IndependentStream(db, "fixture", start, end, futures=archive)
    stream.select({KEY: "NFO_42"})
    ms = int(now.timestamp()*1000)
    data = dict(ltt=ms-1000, ltp=25001.5, oi=0, volume=0)
    raw = json.dumps(dict(mode="full", instrument="NFO:21", timestamp=ms, data=data)).encode()
    update = json.dumps(dict(mode="full", instrument="21", timestamp=ms,
                             data=dict(data, oi=5000000000)))
    other = json.dumps(dict(mode="full", instrument="22", data={"oi": -1}))
    depth = json.dumps(dict(mode="depth", instrument="42", timestamp=ms))
    first, second = Mock(), Mock()
    first.recv.side_effect = [raw, ConnectionError()]
    packets = iter([raw, update, other, depth])

    def receive(timeout):
        packet = next(packets, None)
        if packet is None:
            stream.shutdown.set()
            raise TimeoutError
        return packet

    second.recv.side_effect = receive
    from contextlib import nullcontext
    connect = Mock(side_effect=[nullcontext(first), nullcontext(second)])
    monkeypatch.setattr(ws, "connect", connect)
    assert not stream.record(raw, end)
    assert not stream.record(raw, start-timedelta(milliseconds=1))
    assert not stream.record(b'{"mode":"full","instrument":"NSE:21"}', now)
    with archive, stream:
        assert stream.shutdown.wait(6)
    assert connect.call_count == 2
    for socket in (first, second):
        assert [json.loads(call.args[0]) for call in socket.send.call_args_list] == [
            dict(action="subscribe", mode="full", instruments=["NFO:21", "NFO:22"]),
            dict(action="subscribe", mode="depth", level=5, instruments=["NFO:42"])]
    with Session(db) as session:
        ticks = session.scalars(select(FuturesTick).order_by(FuturesTick.id)).all()
        assert [t.raw_payload for t in ticks] == [raw, raw, update.encode(), other.encode()]
        assert [t.oi for t in ticks] == [0, 0, 5000000000, None]
        assert [t.contract for t in ticks] == [front, front, front, nxt]
        assert ticks[0].volume == 0 and ticks[0].ltp == 25001.5
        assert ticks[0].last_trade_at < ticks[0].sent_at <= ticks[0].received_at <= ticks[0].written_at
        assert ticks[-1].sent_at is ticks[-1].last_trade_at is ticks[-1].volume is None
        assert session.scalars(select(IndependentDepth)).one().raw_payload == depth.encode()
    assert archive.saved == 4 and archive.dropped == 1 and archive.failed == 0
    assert archive.counts[front]["zero_oi"] == 2 and archive.counts[front]["changes"] == 1
    assert archive.counts[nxt]["missing_oi"] == archive.counts[nxt]["bad_clocks"] == 1
    db.dispose()
