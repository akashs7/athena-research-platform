"""Opt-in NIFTY research capture using the recorder's in-memory authorization."""
from contextlib import contextmanager
from datetime import date, datetime, timedelta
import json
import math
from threading import Event, Thread

import requests
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError

from data_platform.indmoney import Client, INDEX, LoginRejected
from data_platform.storage.models import HistoricalSession, ResearchChain
from research.indmoney_quality import STRIKE_COUNT, capture_report
from research.replay import IST, MINUTE, UTC
from scripts.indmoney_history import archive, bounds, parse_candles

CAPTURE_ERRORS = (requests.RequestException, SQLAlchemyError, ValueError, KeyError, TypeError,
                  IndexError, AttributeError, OverflowError)
GREEKS = ("delta", "gamma", "theta", "vega")


def discover_futures(rows, day):
    futures = {}
    for row in rows:
        expiry = datetime.strptime(row["EXPIRY_DATE"].split()[0], "%m/%d/%Y").date()
        if expiry < day:
            continue
        code = row["SECURITY_ID"].strip()
        if not code.isdigit() or int(code) <= 0 or futures.setdefault(expiry, "NFO_"+code) != "NFO_"+code:
            raise ValueError("Invalid or conflicting futures identifier")
    if len(set(futures.values())) != len(futures):
        raise ValueError("Repeated futures identifier")
    return {f"NIFTY-FUT-{expiry}": futures[expiry] for expiry in sorted(futures)[:2]}


def chain_snapshot(payload, expiry, expected):
    data = payload["data"]
    if payload["status"] != "success" or data["expiry"] != expiry.isoformat():
        raise ValueError("Unexpected option chain")
    spot = data["underlying_ltp"]
    if type(spot) not in (int, float) or not math.isfinite(spot) or spot <= 0:
        raise ValueError("Invalid underlying")
    legs = []
    seen = set()
    missing = set()
    strikes = set()
    missing_legs = []
    paired = 0
    for key, pair in data["strikes"].items():
        strike = float(key)
        if not math.isfinite(strike) or strike <= 0:
            raise ValueError("Invalid strike")
        if strike in strikes:
            raise ValueError("Duplicate strike")
        strikes.add(strike)
        if pair.get("ce") and pair.get("pe"):
            paired += 1
        for side in ("ce", "pe"):
            leg = pair.get(side)
            if not leg:
                missing_legs.append(dict(strike=strike, side=side.upper()))
                continue
            code = "NFO_" + str(leg["security_id"])
            contract = expected.get((strike, side.upper()))
            if not contract or contract["code"] != code or code in seen:
                raise ValueError("Unmatched or repeated option identifier")
            seen.add(code)
            fields = {name: leg.get(name) for name in (
                "oi", "previous_oi", "volume", "iv", "last_price", "previous_close_price",
                "top_bid_price", "top_ask_price", "top_bid_quantity", "top_ask_quantity")}
            greeks = leg.get("greeks") or {}
            fields.update({name: greeks.get(name) for name in GREEKS})
            for name, value in fields.items():
                if value is None:
                    missing.add(name)
                elif (type(value) not in (int, float) or not math.isfinite(value)
                      or (value < 0 and name not in GREEKS)):
                    raise ValueError("Invalid chain measurement")
            legs.append(dict(**contract, strike=strike, side=side.upper(),
                             trading_symbol=leg.get("trading_symbol"), **fields))
    if not any(leg[k] is not None for leg in legs for k in ("oi", "iv", "volume")):
        raise ValueError("No option research metrics")
    required = 2 * STRIKE_COUNT + 1
    # An extra outer strike must not conceal a hole in the returned ladder.
    low, high = min(strikes), max(strikes)
    missing_strikes = sorted({strike for strike, _ in expected if low < strike < high} - strikes)
    partial = bool(missing or missing_strikes) or len(strikes) != required or paired != required
    return dict(underlying_ltp=spot, legs=legs, partial=partial, missing_fields=sorted(missing),
                strike_count=len(strikes), paired_strikes=paired, missing_legs=missing_legs,
                missing_strikes=missing_strikes)


def capture_chain(engine, client, expiry, expected, start, end):
    requested = datetime.now(UTC)
    if not start <= requested < end:
        return
    response = client.get("option-chain", {"exchange": "NSE", "segment": "INDEX",
        "underlying-scrip": INDEX.split("_")[1], "expiry": expiry.isoformat(),
        "strike_count": STRIKE_COUNT}, 4)
    observed = datetime.now(UTC)
    if observed >= end or observed < requested:
        print("INDmoney research chain outside session", expiry)
        return
    snapshot = chain_snapshot(response.json(), expiry, expected)
    insert = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
    with engine.begin() as conn:
        conn.execute(insert(ResearchChain).values(minute=requested.replace(second=0, microsecond=0),
            expiry=expiry, requested_at=requested, observed_at=observed,
            snapshot=snapshot).on_conflict_do_nothing())


def after_close(engine, client, day, futures, start, end):
    counts = {}
    if datetime.now(UTC) < end or (start, end) != bounds(day):
        print("INDmoney research history skipped: not a completed regular session", day)
        return counts
    instruments = {}
    try:
        instruments.update(discover_futures(futures, day))
    except CAPTURE_ERRORS as exc:
        print("INDmoney research futures discovery failed", type(exc).__name__)
    if not instruments:
        print("INDmoney research: NIFTY futures unavailable")
    try:
        codes = {row["SECURITY_ID"].strip() for row in client.instruments("index")
                 if row["EXCH"] == "NSE" and row["SEGMENT"].replace(" ", "").upper() == "INDIAVIX"}
        if len(codes) == 1 and next(iter(codes)).isdigit() and int(next(iter(codes))) > 0:
            instruments["INDIA-VIX"] = "NIDX_" + codes.pop()
        else:
            print("INDmoney research: India VIX not uniquely resolved")
    except (LoginRejected, *CAPTURE_ERRORS) as exc:
        print("INDmoney research index discovery failed", type(exc).__name__)
    if not instruments:
        print("INDmoney research history unavailable", day)
        return counts
    HistoricalSession.__table__.create(engine, checkfirst=True)
    payload = client.get("historical/1minute", {"scrip-codes": ",".join(instruments.values()),
        "start_time": int(start.timestamp()*1000), "end_time": int(end.timestamp()*1000)}, 20).json()
    for name, code in instruments.items():
        try:
            outside = {}
            bars = parse_candles(payload, code, day, day, outside).get(day, [])
            if not bars:
                print("INDmoney research history missing", name, day)
                continue
            audit = dict(eligible=False, purpose="research_context", code=code, count=len(bars),
                         flags=[] if len(bars) == 375 else ["missing_minutes"],
                         missing=375-len(bars), outside_session=sorted(outside.get(day, [])))
            saved = archive(engine, day, name, bars, audit)
            counts[name] = len(bars)
            print("INDmoney research history", name, day, len(bars), "inserted", saved)
        except CAPTURE_ERRORS as exc:
            print("INDmoney research history invalid", name, day, type(exc).__name__)
    return counts


def chain_expiries(master, day):
    return sorted({date.fromisoformat(c["expiry"]) for c in master.values()
                   if c["expiry"] >= day.isoformat()})[:2]


def record_chains(engine, client, start, end, stop, master):
    day = start.astimezone(IST).date()
    expiries = chain_expiries(master, day)
    expected = {expiry: {} for expiry in expiries}
    for key, item in master.items():
        expiry = date.fromisoformat(item["expiry"])
        if expiry in expected:
            side = key.split("/")[2]
            pair = item["strike"], side
            if pair in expected[expiry]:
                raise ValueError("Ambiguous contract lot")
            expected[expiry][pair] = dict(code=item["code"], contract_key=key)
    print("INDmoney research", day, "expiries", *expiries, flush=True)
    ResearchChain.__table__.create(engine, checkfirst=True)
    due = start
    while expiries and due < end:
        if stop.wait(max(0, (due-datetime.now(UTC)).total_seconds())):
            return
        if datetime.now(UTC) >= end:
            break
        for expiry in expiries:
            if stop.is_set():
                return
            try:
                capture_chain(engine, client, expiry, expected[expiry], start, end)
            except requests.HTTPError as exc:
                status = getattr(exc.response, "status_code", None)
                print("INDmoney research chain HTTP failure", expiry, status)
                if status is not None and 400 <= status < 500:
                    return
            except CAPTURE_ERRORS as exc:
                print("INDmoney research chain failed", expiry, type(exc).__name__)
        due = datetime.now(UTC).replace(second=0, microsecond=0)+MINUTE


def research_capture(engine, token, start, end, master, futures):
    def collect(client, stop):
        try:
            record_chains(engine, client, start, end, stop, master)
        except (LoginRejected, *CAPTURE_ERRORS) as exc:
            print("INDmoney research chains stopped", type(exc).__name__)
        due = end + timedelta(minutes=5)
        if stop.wait(max(0, (due-datetime.now(UTC)).total_seconds())):
            return
        day = start.astimezone(IST).date()
        counts = {}
        try:
            counts = after_close(engine, client, day, futures, start, end)
        except (LoginRejected, *CAPTURE_ERRORS) as exc:
            print("INDmoney research history stopped", type(exc).__name__)
        try:
            report = capture_report(engine, start, end, chain_expiries(master, day), counts)
            print(json.dumps(report, allow_nan=False), flush=True)
        except CAPTURE_ERRORS as exc:
            print("INDmoney research report failed", day, type(exc).__name__, flush=True)

    return background_capture(token, end, "research", collect)


@contextmanager
def background_capture(token, end, label, collect):
    stop = Event()

    def worker():
        # Do not share the live requests.Session across threads or initiate a second login.
        with requests.Session() as http:
            client = Client(http)
            client.token = token
            try:
                collect(client, stop)
            except (LoginRejected, OSError, *CAPTURE_ERRORS) as exc:
                print("INDmoney", label, "stopped", type(exc).__name__, flush=True)

    thread = Thread(target=worker, name="indmoney-"+label, daemon=True)
    thread.start()
    try:
        yield
    finally:
        if datetime.now(UTC) < end:
            stop.set()
        thread.join(timeout=10 if stop.is_set() else 420)
        if thread.is_alive():
            stop.set()
            print("INDmoney", label, "shutdown timed out")
