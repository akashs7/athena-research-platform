"""Point-in-time NIFTY quote replay. Never infer fills from index returns."""
from datetime import datetime, timedelta, timezone
from math import isfinite
from zoneinfo import ZoneInfo

from sqlalchemy import select

import pandas as pd
from data_platform.features.pipeline import technical_vector
from data_platform.storage.models import IndexAnomaly, IndexSample, InstrumentVersion, QuoteSample
from research.quotes import IndexRead, depth_quality, parse_index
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


def store(session, terms, observed, book, *, simulated, start=None):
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
    reason = "absent" if book is None else "malformed"
    try:
        def best(name, choose):
            levels = book[name].values()
            return choose((float(x["price"]), int(x["qty"])) for x in levels)
        bid, bs = best("buyBook", max)
        ask, size = best("sellBook", min)
        event = datetime.fromtimestamp(int(book["tsInMillis"]) / 1000, UTC)
        if start is not None and event < start:
            reason = "before_open"
        elif isfinite(bid) and isfinite(ask):
            reason = None
            values = dict(event_at=event, bid=bid, ask=ask, bid_size=bs, ask_size=size)
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError, OSError):
        pass  # Retain an explicit unusable observation instead of carrying forward.
    session.add(QuoteSample(**key, **values))
    session.flush()
    return reason


def quality(q, at, max_age=10):
    if q is None or q.event_at is None:
        return "missing"
    if not utc(q.event_at) <= utc(q.observed_at) <= at:
        return "future"
    if (at - utc(q.event_at)).total_seconds() > max_age:
        return "stale"
    return depth_quality(q.bid, q.ask, q.bid_size, q.ask_size)


def _json_safe(value):
    # PostgreSQL JSON cannot represent nonfinite floats. Preserve the original wire bytes.
    if isinstance(value, float) and not isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value


def store_index(session, source, observed, spot, *, simulated, start=None, diagnostic=None,
                retried=False):
    if observed.tzinfo is None:
        raise ValueError("observed time requires timezone")
    event, price, reason = parse_index(spot, observed, start)
    if reason:
        read = spot if isinstance(spot, IndexRead) else IndexRead({"NSE": {"CASH": {"NIFTY": spot}}})
        observed = read.invalid_at or observed
        session.add(IndexAnomaly(source=source, simulated=simulated, observed_at=utc(observed),
                                 event_at=event, attempt=read.attempt, retried=retried,
                                 reason=reason, response=_json_safe(read.response),
                                 raw_payload=read.raw_payload))
        if diagnostic:
            diagnostic("index_rejected", reason=reason, observed_at=observed.isoformat(),
                       event_at=event.isoformat() if event else None,
                       age_seconds=(observed-event).total_seconds() if event else None)
        return
    key = dict(source=source, simulated=simulated, observed_at=utc(observed))
    if not session.query(IndexSample).filter_by(**key).first():
        session.add(IndexSample(**key, event_at=event, price=price))
        session.flush()


def signal_at(session, at, bars, simulated, *, session_start=None, opening=None):
    if len(bars) < 50:
        return None
    news = session.info.get("finbert")
    fv = technical_vector(pd.DataFrame(bars[-300:]), "NIFTY", at,
                          session_start=session_start, opening=opening,
                          news_sentiment=news["scaled"] if news else None,
                          news_volume=news["count"] if news else None)
    model = SignalModel._default("NIFTY") if simulated else SignalModel.load(session, "NIFTY", as_of=at)
    if session.info.get("lab_detail"):
        from research.indicators import extract_raw
        session.info["lab_inputs"] = dict(
            raw=extract_raw(fv), bias=model.bias, close=fv.price, atr=fv.atr,
            macd=fv.macd, macd_signal=fv.macd_signal,
            weights={k: dict(weight=w.weight, mean=w.mean, std=w.std) for k,w in model.weights.items()})
    if "finbert" in session.info:
        weight = model.weights.get("news_sentiment")
        if not news or not weight or not weight.weight or not weight.std:
            reason = "Waiting for fresh FinBERT sentiment" if not news else "Model has no active sentiment weight"
            session.info["signal"] = dict(at=at.isoformat(), score=None, bars=len(bars), unavailable=reason,
                                          ema20=fv.ema20, ema50=fv.ema50, adx=fv.adx, rsi=fv.rsi,
                                          technical=fv.research_technical)
            return None
    result = model.score(fv)
    session.info["signal"] = dict(at=at.isoformat(), score=result.score,
        model=result.snapshot_id, contributions=result.contributions, finbert=news,
        technical=fv.research_technical,
        rsi=fv.rsi, ema20=fv.ema20, ema50=fv.ema50, adx=fv.adx)
    return result.score


def replay(session, day, calendar, source, *, simulated=False):
    """Diagnostics at worker minute boundaries, before any paper fills."""
    from paper.broker import Rules
    from paper.readiness import paired_books
    from paper.replay import frames

    spread = Rules().spread
    start, end = session_bounds(day, calendar)
    clock = ((start + i * MINUTE, True) for i in range((end-start)//MINUTE))
    for at, _, spot, score, books, check in frames(session, day, calendar, source,
                                                  simulated, spread, clock):
        pairs = sorted({(b.expiry, b.strike) for b in paired_books(at, spot, books, spread)})
        yield dict(at=at.isoformat(), simulated=simulated, quality=session.info["quality"],
                   pairs=pairs, spot=spot, checks=check["checks"], score=score if pairs else None,
                   eligible=bool(not simulated and check["ok"] and score is not None))
