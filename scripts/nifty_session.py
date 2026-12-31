"""Run from repository root: python -m scripts.nifty_session record|replay DATE."""
import argparse
import json
import os
from datetime import datetime
from pathlib import Path

from data_platform.groww_client import GrowwClient, WARMUP, nifty_depth_stream
from data_platform.storage.db import init_db, get_session
from data_platform.storage.depth_events import DepthArchive
from research.replay import UTC, replay, session_bounds, store, store_index
from research.quotes import AUCTION_SOURCE, PROBE_SOURCE, recording_end


def diagnostic(kind, **fields):
    print(json.dumps(dict(kind=kind, **fields)), flush=True)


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
        stop = recording_end(args.day, calendar, end)
        if not start - WARMUP <= datetime.now(UTC) < stop:
            parser.error("Outside approved session")
        init_db()
        pending, received = {}, set()

        def archive_retry(observed, spot):
            # Commit before the next cache read, even if it recovers or the session ends.
            with get_session() as session:
                store_index(session, "groww", observed, spot, simulated=False, start=start,
                            retried=True)

        def probe(observed, spot):
            with get_session() as session:
                store_index(session, PROBE_SOURCE, observed, spot, simulated=False, start=start)

        def recording():
            with DepthArchive(start, end, get_session, diagnostic) as archive:
                yield from nifty_depth_stream(
                    GrowwClient(), start, end, args.retain, diagnostic=diagnostic, observe_until=stop,
                    on_retry=archive_retry, depth_archive=archive,
                    index_probe=probe if os.getenv("INDEX_PROBE_DAY") == args.day else None)

        for observed, spot, books in recording():
            if Path("/heartbeat").is_dir():
                Path("/heartbeat/pulse").touch()
            with get_session() as session:
                if observed >= end:
                    if observed < stop:
                        store_index(session, AUCTION_SOURCE, observed, spot, simulated=False,
                                    start=end, diagnostic=diagnostic)
                    continue
                store_index(session, "groww", observed, spot, simulated=False,
                            start=start, diagnostic=diagnostic)
                for terms, book in books:
                    symbol = terms["symbol"]
                    reason = store(session, terms, observed, book, simulated=False, start=start)
                    if reason:
                        if symbol not in received:
                            pending.setdefault(symbol, observed)
                        diagnostic("depth_missing", symbol=symbol, observed_at=observed.isoformat(),
                                   reason=reason, awaiting_first=symbol in pending)
                    elif symbol not in received:
                        received.add(symbol)
                        first = pending.pop(symbol, observed)
                        diagnostic("depth_received", symbol=symbol, observed_at=observed.isoformat(),
                                   wait_seconds=(observed-first).total_seconds())
    else:
        init_db()
        with get_session() as session:
            rows = list(replay(session, args.day, calendar, "groww"))
        print(json.dumps(dict(minutes=len(rows), paired=sum(bool(r["pairs"]) for r in rows),
                              eligible=sum(r["eligible"] for r in rows), checkpoints=rows)))


if __name__ == "__main__":
    main()
