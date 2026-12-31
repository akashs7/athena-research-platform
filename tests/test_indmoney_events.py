import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from data_platform.storage import indmoney_events as ws
from data_platform.storage.models import IndependentDepth

KEY = "2027-01-05/25000/CE/65"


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
