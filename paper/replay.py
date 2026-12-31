"""Replay on the recorded worker clock or a nominal three-second clock."""
from collections import deque
from datetime import datetime, timedelta

from sqlalchemy import select

from data_platform.storage.models import IndexSample, InstrumentVersion, QuoteSample
from paper.decision import advance, inputs
from paper.readiness import assess
from research.replay import session_bounds, utc
from research.context import Context
from data_platform.storage.context_store import load_day


def nominal_clock(start, end):
    at = start
    while at < end:
        yield at, at.second == 0
        at += timedelta(seconds=3)


def frames(session, day, calendar, source, simulated, spread, clock=None, *, visibility=None,
           technical_baseline=False, validation=None):
    start, end = session_bounds(day, calendar)
    recorded = source == "groww" and not simulated and not technical_baseline
    rows_context = load_day(session, day) if recorded else []
    context = Context(rows_context)
    # Preserve the pre-inference archive. A new day with no captures must fail closed.
    legacy = day <= "2026-12-30" and not any("finbert" in row for row in rows_context)
    ticks = iter(session.scalars(select(IndexSample).where(
        IndexSample.source == source, IndexSample.simulated == simulated,
        IndexSample.observed_at >= start, IndexSample.observed_at < end
    ).order_by(IndexSample.observed_at).execution_options(yield_per=512)))
    quotes = iter(session.execute(select(QuoteSample, InstrumentVersion).join(InstrumentVersion).where(
        QuoteSample.observed_at >= start, QuoteSample.observed_at < end,
        QuoteSample.simulated == simulated, InstrumentVersion.source == source
    ).order_by(QuoteSample.observed_at, QuoteSample.id).execution_options(yield_per=512)))
    tick, row = next(ticks, None), next(quotes, None)
    history, recent, depth = [], deque(), deque()
    previous = None
    for now, decide in nominal_clock(start, end) if clock is None else clock:
        if not start <= now < end or (previous and now <= previous):
            raise ValueError("Invalid replay clock")
        previous = now
        cutoff = now - timedelta(seconds=10)
        while tick and utc(tick.observed_at) <= now:
            history.append(tick)
            recent.append(tick)
            tick = next(ticks, None)
        while recent and utc(recent[0].observed_at) < cutoff:
            recent.popleft()
        while row and utc(row[0].observed_at) <= now:
            depth.append(row)
            row = next(quotes, None)
        while depth and utc(depth[0][0].observed_at) < cutoff:
            depth.popleft()
        # Keep delayed batches buffered for later cycles. Freshness, completed
        # bars and order latency still use the real decision time, not a delay.
        indices, quotes_at = history if decide else recent, depth
        limits = visibility.get(now) if visibility is not None else None
        if limits is not None:
            indices = (t for t in indices if t.id <= limits["index"])
            quotes_at = (pair for pair in depth if pair[0].id <= limits["depth"])
        session.info.pop("finbert", None)
        if decide and limits is not None and "finbert" in limits:
            # Pin even a missing score. A later commit must not rewrite the decision.
            stamp = limits["finbert"]
            news = context.finbert_at(now, cutoff=datetime.fromisoformat(stamp)) if stamp else None
            session.info["finbert"] = news if news and news["observed"] == stamp else None
        elif decide and recorded and not legacy and limits is None:
            session.info["finbert"] = context.finbert_at(now)
        if validation is not None:
            indices = (t for t in indices if validation.tick(t, now))
        spot, score, books = inputs(session, now, decide, indices, quotes_at, simulated,
                                    validation=validation, session_start=start)
        session.info.pop("finbert", None)
        check = assess(now, spot, books, session.info["ticks"], spread)
        yield now, decide, spot, score, books, check


def run_session(session, broker, day, calendar, source, *, fixture_score=None,
                clock=None, observe=None, visibility=None):
    simulated = broker.config["simulated"]
    if fixture_score is not None and not simulated:
        raise ValueError("Scripted signals require synthetic inputs")
    start, end = session_bounds(day, calendar)
    for now, decide, spot, score, books, check in frames(
            session, day, calendar, source, simulated, broker.r.spread, clock, visibility=visibility):
        if observe:
            observe(now, decide, spot, score, books, check)
        if fixture_score is not None and score is not None:
            score = fixture_score
        advance(broker, now, start, end, books, spot, score, check, decide, "run",
                session.info.get("signal"))
    if broker.state["position"] or broker.state["pending"]:
        broker.step(end, start, end, [], control="pause")
    return broker.state
