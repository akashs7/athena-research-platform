"""Extract point-in-time NIFTY research rows from completed, recorded sessions."""
import argparse
from datetime import datetime, timedelta
import json
import math
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from config.settings import settings
from data_platform.storage.context_store import load_day
from data_platform.storage.models import IndexSample
from paper.broker import Rules
from paper.readiness import paired_books
from paper.replay import frames
from research.article_study import Verified, market_engine
from research.context import Context
from research.indicators import indicators
from research.quotes import contract_key, report_due
from research.replay import MINUTE, UTC, session_bounds, utc
from research.session_quality import evaluate

VERSION = "nifty-minute-v2"
HORIZONS = (60, 90, 120)


class BookEvidence(Verified):
    """Keep the index independent of option availability. Only export confirmed books."""
    def __init__(self, session, start, end):
        super().__init__(session, start, end)
        self.timestamps = {}

    def tick(self, tick, now):
        return True

    def book(self, q, terms, now):
        if not super().book(q, terms, now):
            return False
        seen = utc(q.observed_at)
        self.timestamps[terms.symbol] = seen, self.times[self.nearest(seen, now)]
        return True


def interrupted_minutes(session, start, end):
    """Mark intervals overlapping a receipt gap longer than the worker's six seconds."""
    previous = start
    gaps = set()
    query = select(IndexSample.observed_at, IndexSample.event_at, IndexSample.price).where(
        IndexSample.source == "groww", IndexSample.simulated.is_(False),
        IndexSample.observed_at >= start, IndexSample.observed_at < end
    ).order_by(IndexSample.observed_at)

    def mark(left, right):
        if (right-left).total_seconds() > 6:
            # Only invalidate windows once the silence is observable. A gap
            # starting just before maturity cannot retroactively erase a label.
            minute = (left+timedelta(seconds=6)).replace(second=0, microsecond=0)
            while minute < right:
                gaps.add(minute)
                minute += MINUTE

    for observed, event, price in session.execute(query):
        seen = utc(observed)
        if (math.isfinite(price) and price > 0 and start <= utc(event) <= seen
                and (seen-utc(event)).total_seconds() <= 10):
            mark(previous, seen)
            previous = seen
    mark(previous, end)
    return gaps


def labels(rows, gaps):
    """Exact same-day targets. No nearest-after substitutions or overnight labels."""
    for i, row in enumerate(rows):
        for horizon in HORIZONS:
            future = rows[i:i+horizon+1]
            reason = None
            if len(future) <= horizon:
                reason = "past_close"
            elif any(r["spot"] is None or r["at"] != row["at"]+j*MINUTE
                     or (j < horizon and r["at"] in gaps) for j,r in enumerate(future)):
                reason = "index_gap"
            change = None if reason else future[-1]["spot"]/row["spot"]-1
            row[f"return_{horizon}"] = change
            row[f"direction_{horizon}"] = None if reason else int(change > 0)-int(change < 0)
            row[f"matures_{horizon}"] = None if reason else future[-1]["at"]
            row[f"exclude_{horizon}"] = reason


def extract(session, day, calendar, *, as_of):
    start, end = session_bounds(day, calendar)
    if as_of < report_due(day, calendar, end):
        raise ValueError("Wait for the completed session and closing audit window")
    quality = evaluate(session, day, calendar)["data_quality"]
    gate = BookEvidence(session, start, end)
    context = Context(load_day(session, day))
    gaps = interrupted_minutes(session, start, end)
    spread = Rules().spread
    names = [i.name for i in indicators()]
    rows, quotes = [], []
    clock = ((start+i*MINUTE, True) for i in range((end-start)//MINUTE))
    previous = session.info.copy()
    try:
        session.info["lab_detail"] = True
        session.info.pop("lab_inputs", None)
        for now, _, spot, score, books, check in frames(
                session, day, calendar, "groww", False, spread, clock, validation=gate):
            inputs = session.info.pop("lab_inputs", None)
            raw = inputs["raw"] if inputs else {}
            news = context.finbert_at(now)
            observed = next(((seen, event) for seen,event in reversed(session.info["ticks"])
                             if start <= event and now-event <= timedelta(seconds=10)), None)
            if not observed or not spot or not math.isfinite(spot) or spot <= 0:
                spot = None
            reason = ("missing_spot" if spot is None else "insufficient_bars" if not inputs else
                      "missing_finbert" if news is None or raw.get("news_sentiment") is None else None)
            rows.append(dict(day=day, at=now, spot=spot, grade=quality["grade"],
                spot_received=observed[0] if observed else None, spot_event=observed[1] if observed else None,
                bars=session.info["bars"], baseline_score=score, feature_exclusion=reason,
                finbert_at=utc(datetime.fromisoformat(news["observed"])) if news else None,
                finbert_revision=news["revision"] if news else None, verified_pair_ready=check["ok"],
                **{name:raw.get(name) for name in names}))
            for book in sorted(paired_books(now, spot, books, spread), key=lambda b:b.symbol):
                seen, other = gate.timestamps[book.symbol]
                quotes.append(dict(day=day, at=now, symbol=book.symbol,
                    contract=contract_key(book.expiry, book.strike, book.side, book.lot),
                    event=book.event, groww_at=seen, indmoney_at=other, lot=book.lot,
                    tick_paise=book.tick, bid_paise=book.bid, ask_paise=book.ask,
                    bid_size=book.bid_size, ask_size=book.ask_size))
    finally:
        session.info.clear()
        session.info.update(previous)
    labels(rows, gaps)
    for row in rows:
        for h in HORIZONS:
            row[f"eligible_{h}"] = (quality["grade"] in ("A", "B")
                and row["feature_exclusion"] is None and row[f"return_{h}"] is not None)
    counts = {str(h):sum(r["feature_exclusion"] is None and r[f"return_{h}"] is not None
                         for r in rows) for h in HORIZONS}
    return dict(version=VERSION, feature_version=settings.feature_version, features=names,
                day=day, quality=quality, gap_minutes=len(gaps), complete_windows=counts,
                rows=rows, quotes=quotes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("days", nargs="+")
    parser.add_argument("--output", type=Path, help="New Parquet dataset directory. Default is JSON lines.")
    args = parser.parse_args()
    calendar = json.loads(Path("config/sessions.json").read_text())
    cutoff = datetime.now(UTC)
    days = sorted(set(args.days))
    if any(d not in calendar or cutoff < report_due(d, calendar, session_bounds(d, calendar)[1])
           for d in days):
        parser.error("Expected completed calendar sessions after closing audit time")
    engine = market_engine(parser)

    def packets():
        with Session(engine) as session:
            for day in days:
                yield extract(session, day, calendar, as_of=cutoff)

    if args.output:
        from research.ml_parquet import write
        write(packets(), args.output)
    else:
        for packet in packets():
            print(json.dumps(packet, default=datetime.isoformat, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
