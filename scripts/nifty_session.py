"""Run from repository root: python -m scripts.nifty_session record|replay DATE."""
import argparse
import json
from datetime import datetime
from pathlib import Path

from data_platform.groww_client import GrowwClient, nifty_depth_stream
from data_platform.storage.db import init_db, get_session
from research.replay import UTC, replay, session_bounds, store, store_index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["record", "replay"])
    parser.add_argument("day")
    parser.add_argument("--calendar", type=Path, default=Path("config/sessions.json"))
    parser.add_argument("--retain", action="append", default=[])
    args = parser.parse_args()
    calendar = json.loads(args.calendar.read_text())
    if args.day not in calendar:
        parser.error("No approved trading session for this date")
    start, end = session_bounds(args.day, calendar)
    if args.action == "record":
        if not start <= datetime.now(UTC) < end:
            parser.error("Outside approved session")
        init_db()
        for observed, spot, books in nifty_depth_stream(GrowwClient(), start, end, args.retain):
            if Path("/heartbeat").is_dir():
                Path("/heartbeat/pulse").touch()
            if not books:
                print("Waiting for fresh NIFTY index", flush=True)
            with get_session() as session:
                store_index(session, "groww", observed, spot, simulated=False)
                for terms, book in books:
                    store(session, terms, observed, book, simulated=False)
    else:
        init_db()
        with get_session() as session:
            rows = list(replay(session, args.day, calendar, "groww"))
        print(json.dumps(dict(minutes=len(rows), paired=sum(bool(r["pairs"]) for r in rows),
                              eligible=sum(r["eligible"] for r in rows), checkpoints=rows)))


if __name__ == "__main__":
    main()
