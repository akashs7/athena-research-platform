from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from data_platform.indmoney import Client, INDEX, LoginRejected, contracts, normalize
from data_platform.storage.models import Base, BrokerSnapshot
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
