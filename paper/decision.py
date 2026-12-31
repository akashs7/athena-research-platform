"""Shared point-in-time inputs and paper execution policy."""
from hashlib import sha256

from data_platform.features.pipeline import opening_range

from paper.readiness import paired_books
from paper.broker import Book, paise
from research.replay import MINUTE, quality, signal_at, utc


def inputs(session, now, decide, ticks, rows, simulated, *, validation=None, session_start=None):
    session.info.pop("signal", None)
    bars, spot = [], None
    opening = None
    recent = []
    boundary = now.replace(second=0, microsecond=0)
    for tick in ticks:
        seen, event = utc(tick.observed_at), utc(tick.event_at)
        if not 0 <= (seen-event).total_seconds() <= 10:
            continue
        if (now-seen).total_seconds() <= 10:
            recent.append((seen, event))
        if (now-event).total_seconds() <= 10:
            spot = tick.price
        minute = seen.replace(second=0, microsecond=0)
        if not decide or minute >= boundary or event < minute:
            continue
        if not bars or bars[-1]["ts"] != minute:
            if len(bars) == 15 and bars[0]["ts"] == session_start:
                opening = opening_range(bars, session_start)
            if bars and (minute-bars[-1]["ts"] != MINUTE or bars[-1]["event"].second < 50):
                bars.clear()
            bars.append(dict(ts=minute, open=tick.price, high=tick.price, low=tick.price, volume=0))
        bar = bars[-1]
        bar.update(close=tick.price, high=max(tick.price, bar["high"]),
                   low=min(tick.price, bar["low"]), event=event)
    score = None
    if bars and bars[-1]["ts"] == boundary-MINUTE and bars[-1]["event"].second >= 50:
        score = signal_at(session, now, bars, simulated, session_start=session_start, opening=opening)
    latest = {}
    session.info["quality"] = {}
    for q, c in rows:
        latest.pop(c.symbol, None)
        if validation is not None and not validation.book(q, c, now):
            session.info["quality"][c.symbol] = "unverified"
            continue
        session.info["quality"][c.symbol] = quality(q, now)
        if session.info["quality"][c.symbol] == "ok":
            try:
                book = Book(c.symbol, c.side, c.expiry, c.strike, c.lot, paise(c.tick),
                            paise(q.bid), paise(q.ask), q.bid_size, q.ask_size, utc(q.event_at))
                if book.valid(now):
                    latest[c.symbol] = book
            except ValueError:
                pass
            if c.symbol not in latest:
                session.info["quality"][c.symbol] = "invalid terms or price"
    session.info["bars"] = len(bars) if bars and bars[-1]["ts"] == boundary-MINUTE and bars[-1]["event"].second >= 50 else 0
    session.info["ticks"] = recent
    return spot, score, list(latest.values())


def advance(broker, now, start, end, books, spot, score, check, decide, mode, signal):
    state = broker.state
    if not ((decide and mode == "run") or state["position"] or state["pending"]):
        return
    if not state["position"]:
        books = paired_books(now, spot, books, broker.r.spread)
        if mode == "run" and (not check["ok"] or not books):
            mode = "feed gap"
    return broker.step(now, start, end, books, score=score, spot=spot,
                       explanation=signal if decide else None, control=mode)


def observation(decide, spot, score, books, check):
    # Include executable depth: an unchanged index and score can hide a different fill.
    depth = sorted((b.symbol, b.side, b.expiry, float(b.strike), b.lot, b.tick,
                    b.bid, b.ask, b.bid_size, b.ask_size, b.event.isoformat()) for b in books)
    return dict(decide=decide, spot=spot, score=score, checks=check["checks"],
                depth=sha256(repr(depth).encode()).hexdigest())
