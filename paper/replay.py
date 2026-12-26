"""Merge recorded depth updates with minute decisions; no network calls."""
from datetime import datetime
from itertools import groupby

from sqlalchemy import select

from data_platform.storage.models import InstrumentVersion, QuoteSample
from paper.broker import Book, paise
from research.replay import quality, replay, session_bounds, utc


def run_session(session, broker, day, calendar, source, *, fixture_score=None):
    simulated = broker.config["simulated"]
    if fixture_score is not None and not simulated:
        raise ValueError("Scripted signals require synthetic inputs")
    start, end = session_bounds(day, calendar)
    signals = iter(replay(session, day, calendar, source, simulated=simulated))
    sql = select(QuoteSample, InstrumentVersion).join(InstrumentVersion).where(
        QuoteSample.observed_at >= start, QuoteSample.observed_at < end,
        QuoteSample.simulated == simulated, InstrumentVersion.source == source
    ).order_by(QuoteSample.observed_at, QuoteSample.id)
    batches = iter(groupby(session.execute(sql), key=lambda row: utc(row[0].observed_at)))
    batch = next(batches, None)
    latest = {}
    for signal in signals:
        at = datetime.fromisoformat(signal["at"])
        while batch and batch[0] <= at:
            seen, rows = batch
            for q, c in rows:
                latest.pop(c.symbol, None)
                if quality(q, seen) == "ok":
                    latest[c.symbol] = Book(c.symbol, c.side, c.expiry, c.strike, c.lot,
                                            paise(c.tick), paise(q.bid), paise(q.ask),
                                            q.bid_size, q.ask_size, utc(q.event_at))
            if seen < at and (broker.state["pending"] or broker.state["position"]):
                broker.step(seen, start, end, latest.values())
            batch = next(batches, None)
        score = signal["score"]
        if fixture_score is not None and score is not None:
            score = fixture_score
        books = latest.values()
        if not (broker.state["pending"] or broker.state["position"]):
            books = [q for q in books if (q.expiry, q.strike) in signal["pairs"]]
        broker.step(at, start, end, books, spot=signal["spot"],
                    score=score if signal["pairs"] else None)
    broker.step(end, start, end, [])
    return broker.state
