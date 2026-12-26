"""Point-in-time NIFTY quote replay. Never infer fills from index returns."""
from datetime import datetime, timedelta, timezone
from math import isfinite
from zoneinfo import ZoneInfo

from sqlalchemy import select

import pandas as pd
from data_platform.features.pipeline import technical_vector
from data_platform.storage.models import IndexSample, InstrumentVersion, QuoteSample
from research.signal_model import SignalModel

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc
MINUTE = timedelta(minutes=1)


def utc(value):
    # SQLite strips the offset from UTC timestamps.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def session_bounds(day, calendar):
    """Explicit approved dates only; supports special sessions and holidays."""
    opening, closing = calendar[day]
    start, end = [datetime.fromisoformat(f"{day}T{t}").replace(tzinfo=IST).astimezone(UTC)
                  for t in (opening, closing)]
    if end <= start:
        raise ValueError("invalid session")
    return start, end


def store(session, terms, observed, book, *, simulated):
    if observed.tzinfo is None:
        raise ValueError("observed time requires timezone")
    observed = utc(observed)
    instrument = session.query(InstrumentVersion).filter_by(**terms).one_or_none()
    if instrument is None:
        instrument = InstrumentVersion(**terms)
        session.add(instrument)
        session.flush()
    key = dict(instrument_id=instrument.id, observed_at=observed, simulated=simulated)
    if session.query(QuoteSample).filter_by(**key).first():
        return
    values = {}
    try:
        def best(name, choose):
            levels = book[name].values()
            return choose((float(x["price"]), int(x["qty"])) for x in levels)
        bid, bs = best("buyBook", max)
        ask, size = best("sellBook", min)
        event = datetime.fromtimestamp(int(book["tsInMillis"]) / 1000, UTC)
        if isfinite(bid) and isfinite(ask):
            values = dict(event_at=event, bid=bid, ask=ask, bid_size=bs, ask_size=size)
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError, OSError):
        pass  # Retain an explicit unusable observation instead of carrying forward.
    session.add(QuoteSample(**key, **values))
    session.flush()


def quality(q, at, max_age=10):
    if q is None or q.event_at is None:
        return "missing"
    if not utc(q.event_at) <= utc(q.observed_at) <= at:
        return "future"
    if (at - utc(q.event_at)).total_seconds() > max_age:
        return "stale"
    if min(q.bid, q.ask, q.bid_size, q.ask_size) <= 0:
        return "invalid"
    return "crossed" if q.bid > q.ask else "ok"


def store_index(session, source, observed, spot, *, simulated):
    if observed.tzinfo is None:
        raise ValueError("observed time requires timezone")
    try:
        event = datetime.fromtimestamp(int(spot["tsInMillis"]) / 1000, UTC)
        price = float(spot["value"])
    except (KeyError, ValueError, TypeError, OverflowError, OSError):
        return
    if not isfinite(price) or price <= 0 or not 0 <= (observed-event).total_seconds() <= 10:
        return
    key = dict(source=source, simulated=simulated, observed_at=utc(observed))
    if not session.query(IndexSample).filter_by(**key).first():
        session.add(IndexSample(**key, event_at=event, price=price))
        session.flush()


def signal_at(session, at, bars, simulated):
    if len(bars) < 50:
        return None
    fv = technical_vector(pd.DataFrame(bars[-300:]), "NIFTY", at)
    model = SignalModel._default("NIFTY") if simulated else SignalModel.load(session, "NIFTY", as_of=at)
    result = model.score(fv)
    session.info["signal"] = dict(at=at.isoformat(), score=result.score,
        model=result.snapshot_id, contributions=result.contributions,
        rsi=fv.rsi, ema20=fv.ema20, ema50=fv.ema50, adx=fv.adx)
    return result.score


def replay(session, day, calendar, source, *, simulated=False):
    """One decision checkpoint per minute. A missing side blocks the pair."""
    start, end = session_bounds(day, calendar)
    stmt = select(QuoteSample, InstrumentVersion).join(InstrumentVersion).where(
        QuoteSample.observed_at >= start, QuoteSample.observed_at < end,
        QuoteSample.simulated == simulated, InstrumentVersion.source == source,
    ).order_by(QuoteSample.observed_at, QuoteSample.id)
    ticks = iter(session.scalars(select(IndexSample).where(
        IndexSample.source == source, IndexSample.simulated == simulated,
        IndexSample.observed_at >= start, IndexSample.observed_at < end,
    ).order_by(IndexSample.observed_at)))
    tick = next(ticks, None)
    bars = []
    rows = iter(session.execute(stmt))
    row = next(rows, None)
    at = start + MINUTE - timedelta(microseconds=1)
    while at < end:
        prices = []
        last_event = None
        while tick and utc(tick.observed_at) <= at:
            if utc(tick.event_at) > at - MINUTE:
                prices.append(tick.price)
                last_event = utc(tick.event_at)
            tick = next(ticks, None)
        if prices and (at - last_event).total_seconds() <= 10:
            bars.append(dict(ts=at.replace(second=0, microsecond=0), open=prices[0],
                             high=max(prices), low=min(prices), close=prices[-1], volume=0))
        else:
            bars.clear()
        books = {}
        while row and utc(row[0].observed_at) <= at:
            quote, contract = row
            books[contract.symbol] = (contract, quote)
            row = next(rows, None)
        states = {k: quality(q, at) for k, (_, q) in books.items()}
        sides = {(c.expiry, c.strike, c.side) for c, q in books.values()
                 if states[c.symbol] == "ok" and c.expiry >= day}
        pairs = sorted((exp, strike) for exp, strike, side in sides
                       if side == "CE" and (exp, strike, "PE") in sides)
        score = signal_at(session, at, bars, simulated) if pairs else None
        yield dict(at=at.isoformat(), simulated=simulated, quality=states, pairs=pairs,
                   spot=bars[-1]["close"] if bars else None,
                   score=score, eligible=bool(not simulated and pairs and score is not None))
        at += MINUTE
