"""Grade completed historical sessions from the market archive without external requests."""
import argparse
from datetime import datetime
import json
from pathlib import Path

from sqlalchemy.orm import Session

from paper.cross_broker import Comparison
from paper.event_quality import event_report, grade
from paper.reconciliation import scan, MIN_COVERAGE
from research.article_study import market_engine
from research.quotes import report_due
from research.replay import UTC, session_bounds


def evaluate(session, day, calendar):
    start, end = session_bounds(day, calendar)
    comparison = Comparison(session, start, end)
    local, _ = scan(session, start, end, comparison=comparison)
    cross = comparison.report()
    events = event_report(session, start, end)
    return dict(day=day, data_quality=grade(local, cross, events, MIN_COVERAGE),
                poll_state=cross["state"], event_comparison=events)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("days", nargs="+")
    days = sorted(set(parser.parse_args().days))
    calendar = json.loads(Path("config/sessions.json").read_text())
    if any(d not in calendar or datetime.now(UTC) < report_due(d, calendar,
            session_bounds(d, calendar)[1]) for d in days):
        parser.error("Expected completed sessions after their closing audit time")
    engine = market_engine(parser)
    for day in days:
        with Session(engine) as session:
            print(json.dumps(evaluate(session, day, calendar), allow_nan=False))


if __name__ == "__main__":
    main()
