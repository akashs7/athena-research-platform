"""Compare option event-age limits on independently matched, recorded paper sessions."""
import argparse
from datetime import datetime
import json
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from paper.broker import Broker, Rules
from paper.decision import advance
from paper.readiness import assess
from paper.replay import frames, nominal_clock
from research.article_study import Verified, market_engine, performance
from research.replay import UTC, session_bounds

LIMITS = (1, 2, 3, 5, 10)


def study(session, day, calendar, until=None):
    start, end = session_bounds(day, calendar)
    until = until or end
    if not start < until <= end:
        raise ValueError("Cutoff outside session")
    gate = Verified(session, start, until)
    report = dict(day=day, through_exclusive=until.isoformat(), partial=until < end,
                  batches=len(gate.times), scored_minutes=0, decisions=0)
    if not gate.times:
        return dict(report, status="no independent observations", results=[])
    rules = Rules()
    ledger = create_engine("sqlite://")
    try:
        brokers = {n: Broker(ledger, f"age{n}", rules, simulated=False) for n in LIMITS}
        results = {n: dict(max_seconds=n, book_observations=0, ready_minutes=0,
                           ready_scored_minutes=0) for n in LIMITS}
        for now, decide, spot, score, books, _ in frames(
                session, day, calendar, "groww", False, rules.spread,
                clock=nominal_clock(start, until), validation=gate):
            report["decisions"] += decide
            report["scored_minutes"] += decide and score is not None
            for n, broker in brokers.items():
                fresh = [b for b in books if 0 <= (now-b.event).total_seconds() <= n]
                check = assess(now, spot, fresh, session.info["ticks"], rules.spread)
                row = results[n]
                row["book_observations"] += len(fresh)
                row["ready_minutes"] += decide and check["ok"]
                row["ready_scored_minutes"] += decide and check["ok"] and score is not None
                advance(broker, now, start, end, fresh, spot, score, check, decide, "run", None)
        for n, broker in brokers.items():
            if until == end and (broker.state["position"] or broker.state["pending"]):
                broker.step(end, start, end, [], control="pause")
            with ledger.connect() as conn:
                stats = performance(conn, broker)
            if broker.state["pending"]:
                stats.update(unresolved=True, net_paise=None, drawdown_paise=None)
            results[n].update(stats)
        return dict(report, status="evaluated", results=list(results.values()))
    finally:
        ledger.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("days", nargs="+")
    args = parser.parse_args()
    calendar = json.loads(Path("config/sessions.json").read_text())
    days = sorted(set(args.days))
    if any(d not in calendar or session_bounds(d, calendar)[1] > datetime.now(UTC) for d in days):
        parser.error("Expected completed calendar sessions")
    engine = market_engine(parser)
    for day in days:
        with Session(engine) as session:
            print(json.dumps(study(session, day, calendar), allow_nan=False))


if __name__ == "__main__":
    main()
