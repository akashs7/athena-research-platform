from datetime import datetime, timedelta, timezone
import json
from unittest.mock import MagicMock, Mock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from data_platform.indmoney import Client, INDEX, LoginRejected, contracts, normalize
from data_platform.storage.models import Base, BrokerSnapshot, HistoricalSession, ResearchChain
from scripts import indmoney_metrics as metrics
from scripts import indmoney_service as service
from research.quotes import contract_key

NOW = datetime(2026, 12, 30, 4, tzinfo=timezone.utc)
KEY = "2027-01-05/25000/CE/65"
CODE = "NFO_43989"
ROW = dict(EXCH="NSE", SEGMENT="D", INSTRUMENT_NAME="OPTIDX", SYMBOL_NAME="",
           UNDERLYING_SCRIP_NAME="NIFTY", EXPIRY_DATE="01/05/2027 14:00",
           STRIKE_PRICE="25000.00000", OPTION_TYPE="CE", TICK_SIZE="5",
           LOT_UNITS="65", SECURITY_ID="43989")
LEVEL = dict(buy=dict(price="101.05", quantity="1,300"), sell=dict(price="101.10", quantity="65.00"))
PAYLOAD = dict(data={INDEX: {"live_price": 25001}, CODE: {"market_depth": {CODE: {"depth": [LEVEL]}}}})


def test_match_exact_contract_only():
    result = contracts([ROW, dict(ROW, UNDERLYING_SCRIP_NAME="BANKNIFTY"),
                        dict(ROW, EXCH="BSE"), dict(ROW, STRIKE_PRICE="NaN")])
    assert list(result) == [KEY]
    assert contract_key("2027-01-05", 25000.0, "CE", 65) == KEY
    assert result[KEY]["tick"] == .05
    assert not contracts([ROW, dict(ROW, SECURITY_ID="111")])
    selected = {}
    service.extend_selection(result, selected, 25001)
    assert selected == {KEY: CODE}
    assert normalize(PAYLOAD, selected)["books"][KEY] == [101.05, 101.1]
    assert normalize({"data": {INDEX: {"live_price": 100}}}, selected)["books"][KEY] is None
    assert normalize({"data": {CODE: {"market_depth": {"depth": [None]}}}}, selected)["spot"] is None


def test_token_daily_reuse_expiry_and_rejection():
    http = Mock()
    client = Client(http)
    credentials = dict(INDMONEY_CLIENT_ID="dummy", INDMONEY_MPIN="0000",
                       INDMONEY_TOTP_SECRET="JBSWY3DPEHPK3PXP" * 2)
    http.post.return_value.status_code = 200
    http.post.return_value.json.return_value = dict(token="sample", expires_in=NOW.timestamp()+100000)
    client.login(credentials, NOW)
    client.login(credentials, NOW+timedelta(hours=1))
    assert http.post.call_count == 1
    assert len(http.post.call_args.kwargs["json"]["totp"]) == 6
    client.login(credentials, NOW+timedelta(days=1))
    assert http.post.call_count == 2
    client.quotes([CODE])
    assert http.get.call_args.kwargs["params"] == {"scrip-codes": INDEX+","+CODE}
    assert http.get.call_args.kwargs["headers"] == {"Authorization": "sample"}
    http.post.return_value.status_code = 400
    with pytest.raises(LoginRejected):
        client.login(credentials, NOW+timedelta(seconds=100001))


def test_independent_session_saves_receipts_and_partial_data(monkeypatch):
    db = create_engine("sqlite://")
    Base.metadata.create_all(db)
    client = Mock()
    client.master.return_value = contracts([ROW])
    clock = Mock()
    current = [NOW-timedelta(seconds=1)]
    clock.now.side_effect = lambda tz: current[0]
    def sleep(seconds):
        current[0] += timedelta(seconds=seconds)
    def quote(codes):
        if current[0] == NOW+timedelta(seconds=6):
            current[0] += timedelta(seconds=3)  # Response arrives at the exclusive close.
        return {"data": {}} if current[0] == NOW+timedelta(seconds=3) else PAYLOAD
    client.quotes.side_effect = quote
    monkeypatch.setattr(service, "datetime", clock)
    monkeypatch.setattr(service, "time", Mock(sleep=sleep, monotonic=lambda: 0))
    service.capture(db, client, "2026-12-30", NOW, NOW+timedelta(seconds=9))
    with Session(db) as session:
        rows = session.scalars(select(BrokerSnapshot).order_by(BrokerSnapshot.observed_at)).all()
        assert len(rows) == 2
        assert rows[0].response == PAYLOAD and rows[0].snapshot["books"][KEY] == [101.05, 101.1]
        assert rows[1].snapshot["books"][KEY] is None
        assert all(row.source == "indmoney" for row in rows)


def test_chain_receipt_contract_and_partial_metrics(monkeypatch):
    db = create_engine("sqlite://")
    Base.metadata.create_all(db)
    expiry = datetime(2027, 1, 5).date()
    expected = {(25000, "PE"): dict(code=CODE, contract_key="2027-01-05/25000/PE/65")}
    leg = dict(security_id="43989", oi=0, previous_oi=18, volume=0,
               greeks=dict(delta=-.48, theta=-12), top_bid_quantity=0)
    packet = dict(status="success", data=dict(expiry=str(expiry), underlying_ltp=25001,
                                             strikes={"25000": {"pe": leg}}))
    client = Mock()
    client.get.return_value.json.return_value = packet
    end = NOW + timedelta(minutes=1)
    received = NOW + timedelta(seconds=2)
    clock = Mock()
    clock.now.side_effect = [NOW, received, NOW, received, NOW, end]
    monkeypatch.setattr(metrics, "datetime", clock)
    for _ in range(2):
        metrics.capture_chain(db, client, expiry, expected, NOW, end)
    metrics.capture_chain(db, client, expiry + timedelta(days=7), expected, NOW, end)
    with Session(db) as session:
        row = session.scalars(select(ResearchChain)).one()
        assert row.observed_at - row.requested_at == timedelta(seconds=2)
        assert row.snapshot["partial"] and "iv" in row.snapshot["missing_fields"]
        saved, = row.snapshot["legs"]
        assert saved["oi"] == saved["volume"] == 0 and saved["iv"] is None
        assert saved["delta"] == -.48 and saved["theta"] == -12 and saved["previous_oi"] == 18
        assert session.scalar(select(BrokerSnapshot)) is None
    with pytest.raises(ValueError, match="Unexpected"):
        metrics.chain_snapshot(packet, expiry + timedelta(days=7), expected)
    for changes in (dict(security_id="999"), dict(volume=-1), dict(iv=float("nan")),
                    dict(oi=None, volume=None, iv=None)):
        packet["data"]["strikes"]["25000"]["pe"] = dict(leg, **changes)
        with pytest.raises(ValueError):
            metrics.chain_snapshot(packet, expiry, expected)


def test_chain_requires_unique_paired_strikes_even_with_42_legs():
    expiry = datetime(2027,1,5).date()
    expected, strikes = {}, {}
    for i in range(22):
        strike = 24500 + 50*i
        pair = {}
        for j,side in enumerate(("ce","pe")):
            code = str(100+2*i+j)
            expected[strike,side.upper()] = dict(code="NFO_"+code)
            pair[side] = dict(security_id=code, oi=0, previous_oi=0, volume=0, iv=0,
                              last_price=1, previous_close_price=1, top_bid_price=1,
                              top_ask_price=2, top_bid_quantity=1, top_ask_quantity=1,
                              greeks=dict.fromkeys(metrics.GREEKS,0))
        strikes[str(strike)] = pair
    packet = dict(status="success",data=dict(expiry=str(expiry),underlying_ltp=25000,strikes=strikes))
    extra = strikes.pop("25550")
    assert not metrics.chain_snapshot(packet,expiry,expected)["partial"]
    strikes["25550"] = extra
    middle = strikes.pop("25000")
    snapshot = metrics.chain_snapshot(packet,expiry,expected)
    assert snapshot["paired_strikes"] == 21 and snapshot["partial"]
    assert snapshot["missing_strikes"] == [25000]
    strikes["25000"] = middle
    del strikes["24500"]["ce"], strikes["25550"]["pe"]
    snapshot = metrics.chain_snapshot(packet,expiry,expected)
    assert len(snapshot["legs"]) == 42 and snapshot["partial"]
    assert snapshot["paired_strikes"] == 20
    assert snapshot["missing_legs"] == [{"strike":24500,"side":"CE"},{"strike":25550,"side":"PE"}]
    strikes["25000.00"] = {"ce":strikes["25000"].pop("ce")}
    with pytest.raises(ValueError, match="Duplicate strike"):
        metrics.chain_snapshot(packet,expiry,expected)


def test_chain_schedule_nearest_two_expiries_no_catch_up(monkeypatch):
    db = create_engine("sqlite://")
    clock = Mock()
    current = [NOW]
    clock.now.side_effect = lambda tz: current[0]
    monkeypatch.setattr(metrics, "datetime", clock)
    stop = Mock()
    stop.is_set.return_value = False
    def wait(seconds):
        current[0] += timedelta(seconds=seconds)
        return False
    stop.wait.side_effect = wait
    client = Mock()
    def request(path, params, timeout):
        assert path == "option-chain" and params["strike_count"] == 10
        expiry = params["expiry"]
        code = "1" if expiry == "2027-01-05" else "2"
        current[0] += timedelta(seconds=2)
        leg = dict(security_id=code, oi=42, iv=12)
        return Mock(json=lambda: dict(status="success", data=dict(expiry=expiry, underlying_ltp=25001,
                                                                  strikes={"25000": {"ce": leg}})))
    client.get.side_effect = request
    master = contracts([dict(ROW, SECURITY_ID=str(i), EXPIRY_DATE=d) for i, d in enumerate(
        ["12/29/2026", "01/05/2027", "01/12/2027", "01/19/2027"])])
    metrics.record_chains(db, client, NOW, NOW+timedelta(minutes=2), stop, master)
    with Session(db) as session:
        rows = session.scalars(select(ResearchChain)).all()
        assert len(rows) == client.get.call_count == 4
        assert {str(r.expiry) for r in rows} == {"2027-01-05", "2027-01-12"}
        assert {r.minute.minute for r in rows} == {0, 1}
        assert all(r.snapshot["legs"][0]["contract_key"].startswith(str(r.expiry)) for r in rows)


def test_denied_chain_does_not_replace_token_or_block_after_close(monkeypatch, tmp_path, capsys):
    db = create_engine("sqlite:///"+str(tmp_path/"research.db"))
    start, end = metrics.bounds(NOW.date())
    current = [start]
    clock = Mock(wraps=datetime)
    clock.now.side_effect = lambda tz: current[0]
    monkeypatch.setattr(metrics, "datetime", clock)
    stop = Mock()
    stop.is_set.return_value = False
    def wait(seconds):
        current[0] += timedelta(seconds=seconds)
        return False
    stop.wait.side_effect = wait
    monkeypatch.setattr(metrics, "Event", lambda: stop)
    http = MagicMock()
    http.__enter__.return_value = http
    monkeypatch.setattr(metrics.requests, "Session", lambda: http)
    def request(url, **kwargs):
        assert kwargs["headers"] == {"Authorization": "fixture"}
        if url.endswith("/option-chain"):
            return Mock(status_code=403)
        assert current[0] == end + timedelta(minutes=5)
        if url.endswith("/instruments"):
            return Mock(status_code=200, content=b"EXCH,SEGMENT,SECURITY_ID\nNSE,India VIX,55\n")
        assert url.endswith("/historical/1minute")
        assert kwargs["params"] == {"scrip-codes": "NFO_11,NFO_12,NIDX_55",
                                    "start_time": int(start.timestamp()*1000),
                                    "end_time": int(end.timestamp()*1000)}
        bar = dict(ts=int(start.timestamp()), o=11, h=12, l=10, c=12, v=75)
        data = {"NFO_11": dict(candles=[bar]), "NIDX_55": dict(candles=[dict(bar, v=0)])}
        return Mock(status_code=200, json=lambda: dict(success=True, data=data))
    http.get.side_effect = request
    futures = [dict(SECURITY_ID=str(i+10), EXPIRY_DATE=d) for i, d in enumerate(
        ["12/29/2026", "01/26/2027", "02/23/2027", "03/30/2027"])]
    for _ in range(2):
        current[0] = start
        with metrics.research_capture(db, "fixture", start, end, contracts([ROW]), futures):
            pass
    assert http.get.call_count == 6
    http.post.assert_not_called()
    with Session(db) as session:
        rows = session.scalars(select(HistoricalSession).order_by(HistoricalSession.instrument)).all()
        assert [r.instrument for r in rows] == ["INDIA-VIX", "NIFTY-FUT-2027-01-26"]
        assert [r.candles[0]["v"] for r in rows] == [0, 75]
        assert all(not r.audit["eligible"] and r.audit["missing"] == 374 for r in rows)
        assert session.scalar(select(ResearchChain)) is None
    logs = capsys.readouterr().out
    assert "fixture" not in logs and "LoginRejected" in logs and "NIFTY-FUT-2027-02-23" in logs
    report = json.loads(logs.splitlines()[-1])
    assert report["kind"] == "indmoney_research_quality"
    assert report["chains"]["2027-01-05"]["missing"] == 375
    assert report["history_bars"] == {"INDIA-VIX": 1, "NIFTY-FUT-2027-01-26": 1}
    assert set(report["review"]) == {"chain_coverage", "quote_timing", "history_coverage"}


def test_pilot_expires_without_a_recorder_restart(monkeypatch):
    monkeypatch.delenv("INDMONEY_RESEARCH", raising=False)
    assert not service.research_enabled("2027-01-04")
    monkeypatch.setenv("INDMONEY_RESEARCH", "2027-01-04")
    assert service.research_enabled("2027-01-04")
    assert not service.research_enabled("2027-01-05")
    monkeypatch.setenv("INDMONEY_RESEARCH", "1")
    assert service.research_enabled("2027-01-05")


def test_futures_only_pilot_shares_master_and_fails_closed(monkeypatch, capsys):
    db = create_engine("sqlite://")
    client = Mock(token="fixture")
    rows = [dict(ROW, INSTRUMENT_NAME="FUTIDX", SECURITY_ID=str(i+10), EXPIRY_DATE=d)
            for i, d in enumerate(["12/29/2026", "01/25/2027", "02/23/2027", "03/30/2027"])]
    client.instruments.return_value = [ROW, dict(rows[1], UNDERLYING_SCRIP_NAME="BANKNIFTY",
                                               SECURITY_ID="999"), *rows]
    stream, capture = MagicMock(), Mock()
    monkeypatch.setattr(service, "IndependentStream", stream)
    monkeypatch.setattr(service, "capture", capture)
    monkeypatch.setenv("INDMONEY_DEPTH", "0")
    monkeypatch.setenv("INDMONEY_RESEARCH", "0")
    monkeypatch.setenv("INDMONEY_FUTURES_OI", "2026-12-30")
    day = NOW.date().isoformat()
    service.record_session(db, client, day, NOW, NOW+timedelta(minutes=1))
    client.instruments.assert_called_once_with("fno")
    client.login.assert_not_called()
    assert stream.call_args.args[1] == "fixture"
    assert stream.call_args.kwargs["futures"].mapping == {
        "11": "NIFTY-FUT-2027-01-25", "12": "NIFTY-FUT-2027-02-23"}
    assert capture.call_args.args[-2:] == (None, contracts([ROW]))
    client.instruments.return_value.append(dict(rows[1], SECURITY_ID="12"))
    service.record_session(db, client, day, NOW, NOW+timedelta(minutes=1))
    assert "futures unavailable" in capsys.readouterr().out
    service.record_session(db, client, "2026-12-31", NOW+timedelta(days=1), NOW+timedelta(days=1, minutes=1))
    assert stream.call_count == 1 and capture.call_count == 3
    assert client.instruments.call_count == 2


@pytest.mark.parametrize("research,oi,equities", [
    ("1", True, False), ("2026-12-30", False, True), ("0", True, True), ("1", True, True)])
def test_conflicting_pilots_keep_normal_recording(monkeypatch, capsys, research, oi, equities):
    day = NOW.date().isoformat()
    monkeypatch.setenv("INDMONEY_DEPTH", "1")
    monkeypatch.setenv("INDMONEY_RESEARCH", research)
    monkeypatch.setenv("INDMONEY_FUTURES_OI", day if oi else "0")
    monkeypatch.setenv("INDMONEY_CONSTITUENTS", day if equities else "0")
    for name in ("research_capture", "constituent_capture", "FuturesArchive"):
        monkeypatch.setattr(service, name, Mock(side_effect=AssertionError(name)))
    stream, capture, client = MagicMock(), Mock(), Mock()
    monkeypatch.setattr(service, "IndependentStream", stream)
    monkeypatch.setattr(service, "capture", capture)
    db = create_engine("sqlite://")
    end = NOW + timedelta(minutes=1)
    service.record_session(db, client, day, NOW, end)
    capture.assert_called_once_with(db, client, day, NOW, end, stream.return_value.__enter__.return_value, None)
    client.instruments.assert_not_called()
    assert "conflicting pilots disabled " + day in capsys.readouterr().out


@pytest.mark.parametrize("constructor", [True, False])
def test_stream_failure_preserves_http_and_propagates_login_rejection(monkeypatch, capsys, constructor):
    day = NOW.date().isoformat()
    monkeypatch.setenv("INDMONEY_DEPTH", "1")
    monkeypatch.setenv("INDMONEY_RESEARCH", "0")
    monkeypatch.setenv("INDMONEY_FUTURES_OI", "2026-12-31")
    monkeypatch.setenv("INDMONEY_CONSTITUENTS", "2027-01-04")
    stream, capture, client = MagicMock(), Mock(side_effect=LoginRejected("expired")), Mock()
    failing = stream if constructor else stream.return_value.__enter__
    failing.side_effect = RuntimeError("sensitive")
    monkeypatch.setattr(service, "IndependentStream", stream)
    monkeypatch.setattr(service, "capture", capture)
    db = create_engine("sqlite://")
    end = NOW + timedelta(minutes=1)
    with pytest.raises(LoginRejected):
        service.record_session(db, client, day, NOW, end)
    capture.assert_called_once_with(db, client, day, NOW, end, None, None)
    output = capsys.readouterr().out
    assert "continuing HTTP" in output and "sensitive" not in output and "conflicting" not in output


def test_pilot_report_distinguishes_partial_late_and_absent_minutes():
    db = create_engine("sqlite://")
    Base.metadata.create_all(db)
    end = NOW + timedelta(minutes=3)
    front = datetime(2027, 1, 5).date()
    second = front + timedelta(days=7)
    complete = dict(partial=False, strike_count=21, paired_strikes=21)
    history = {"INDIA-VIX": 375, "NIFTY-FUT-2027-01-25": 375, "NIFTY-FUT-2027-02-23": 375}
    with Session(db) as session, session.begin():
        for expiry in (front, second):
            for i in range(3):
                at = NOW + timedelta(minutes=i)
                session.add(ResearchChain(minute=at, expiry=expiry, requested_at=at,
                    observed_at=at+timedelta(milliseconds=500), snapshot=complete))
        for i in range(60):
            at = NOW + timedelta(seconds=i*3)
            session.add(BrokerSnapshot(source="indmoney", requested_at=at, observed_at=at,
                                       snapshot={}, response={}))
    report = metrics.capture_report(db, NOW, end, [front, second], history)
    assert not report["review"] and report["quotes"]["median_seconds"] == 3
    assert report["chains"][str(front)]["p95_latency_ms"] == 500
    with Session(db) as session, session.begin():
        session.get(ResearchChain, (NOW, front)).snapshot = dict(complete, partial=True, missing_fields=["iv"])
        session.get(ResearchChain, (NOW+timedelta(minutes=1), front)).observed_at = NOW+timedelta(minutes=2)
        session.get(ResearchChain, (NOW+timedelta(minutes=2), front)).observed_at = end
        session.query(ResearchChain).filter_by(expiry=second).delete()
        session.query(BrokerSnapshot).filter(BrokerSnapshot.observed_at < NOW+timedelta(seconds=9)).delete()
        session.add(BrokerSnapshot(source="other", requested_at=NOW, observed_at=NOW, snapshot={}, response={}))
    report = metrics.capture_report(db, NOW, end, [front, second], history)
    assert report["review"] == ["chain_coverage", "quote_timing"]
    assert report["quotes"]["gaps_over_6s"] == 1 and report["quotes"]["max_gap_seconds"] == 9
    row = report["chains"][str(front)]
    assert row["partial"] == row["late"] == row["invalid_clock"] == row["missing"] == 1
    assert row["missing_field_minutes"] == {"iv": 1}
    assert row["first_missing_ist"] == ["09:32"]
    assert report["chains"][str(second)]["missing"] == 3
