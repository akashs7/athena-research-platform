"""Read-only NIFTY 50 breadth, from either receipts or reconstructed candles."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
import math
from pathlib import Path

import pandas as pd
from sqlalchemy import select

from data_platform.features.technical import vwap
from data_platform.storage.models import ConstituentSnapshot, HistoricalSession
from research.article_study import market_engine
from research.nifty_roster import read_roster
from research.replay import MINUTE, UTC, session_bounds, utc


def top_five(moves):
    total = sum(abs(move) for move in moves)
    return sum(sorted(map(abs, moves), reverse=True)[:5])/total if total else None


def summarize(members, moves, above):
    advances = sum(r > 0 for r in moves.values())
    declines = sum(r < 0 for r in moves.values())
    complete = len(moves) == len(members)
    weighted = all(m["weight_pct"] is not None for m in members.values())
    result = dict(covered=len(moves), missing=sorted(members.keys()-moves.keys()),
                  advances=advances, declines=declines, unchanged=len(moves)-advances-declines,
                  advance_decline_ratio=advances/declines if complete and declines else None,
                  net_breadth=(advances-declines)/len(members) if complete else None,
                  top5_abs_move_share=top_five(moves.values()) if complete else None,
                  weighted_net_pct=None, top5_abs_contribution_share=None,
                  vwap_covered=len(above), above_vwap_fraction=None)
    if complete and weighted:
        result["weighted_net_pct"] = sum(members[s]["weight_pct"]*((r > 0)-(r < 0))
                                         for s, r in moves.items())
        result["top5_abs_contribution_share"] = top_five(
            [r*members[s]["weight_pct"] for s, r in moves.items()])
    if len(above) == len(members):
        result["above_vwap_fraction"] = sum(above)/len(members)
    return result


def live_rows(conn, start, end, meta, members):
    table = ConstituentSnapshot
    query = select(table.__table__).where(table.minute >= start, table.minute < end).order_by(table.observed_at)
    for row in conn.execute(query):
        requested, observed = utc(row.requested_at), utc(row.observed_at)
        if not (start <= requested <= observed < end
                and requested.replace(second=0, microsecond=0) == utc(row.minute)):
            raise ValueError("Invalid constituent receipt clock")
        quotes = row.snapshot["quotes"]
        if (row.roster_digest != meta["roster_digest"] or row.snapshot["roster_digest"] != row.roster_digest
                or quotes.keys() != members.keys()):
            raise ValueError("Unexpected live roster")
        moves = {}
        for symbol, q in quotes.items():
            if q["isin"] != members[symbol]["isin"] or q["weight_pct"] != members[symbol]["weight_pct"]:
                raise ValueError("Changed constituent identity or weight")
            price, previous = q["live_price"], q["prev_close"]
            if price is not None and previous is not None:
                if not (0 < price < math.inf and 0 < previous < math.inf):
                    raise ValueError("Invalid constituent price")
                moves[symbol] = price/previous-1
        yield dict(at=observed.isoformat(), requested_at=requested.isoformat(),
                   **summarize(members, moves, []))


def historical_rows(conn, start, end, meta, members):
    table = HistoricalSession
    day = datetime.fromisoformat(meta["session"]).date()
    query = select(table.__table__).where(table.trading_day == day, table.instrument.like("NSE-EQ-%"))
    clock = range(int(start.timestamp()), int(end.timestamp()), 60)
    sources = {}
    series = {}
    for row in conn.execute(query):
        audit = row.audit
        if audit.get("roster_digest") != meta["roster_digest"]:
            continue
        symbol = audit["symbol"]
        raw = json.dumps([row.candles, audit], sort_keys=True, allow_nan=False).encode()
        if (sha256(raw).hexdigest() != row.digest or audit["purpose"] != "nifty50_constituent"
                or symbol not in members or symbol in sources or audit["isin"] != members[symbol]["isin"]
                or row.instrument != "NSE-EQ-"+audit["isin"] or audit["weight_pct"] != members[symbol]["weight_pct"]):
            raise ValueError("Ambiguous or inconsistent constituent archive")
        sources[symbol] = row.digest
        bars = {bar["ts"]: bar for bar in row.candles}
        if len(bars) != len(row.candles) or not bars.keys() <= set(clock):
            raise ValueError("Unexpected constituent candle times")
        if clock[0] not in bars:
            continue
        opening = bars[clock[0]]["o"]
        if not 0 < opening < math.inf:
            raise ValueError("Invalid session open")
        frame = pd.DataFrame.from_dict(bars, orient="index").reindex(clock).rename(
            columns={"h": "high", "l": "low", "c": "close", "v": "volume"})
        # A missing bar invalidates cumulative VWAP for the rest of that session.
        estimate = vwap(frame).where(frame["close"].notna().cummin())
        series[symbol] = {ts: (bar["c"]/opening-1, bool(bar["c"] > estimate[ts])
                               if pd.notna(estimate[ts]) else None) for ts, bar in bars.items()}
    if not sources:
        raise ValueError("No historical data for this roster")
    for ts in clock:
        moves, above = {}, []
        for symbol, bars in series.items():
            if ts in bars:
                move, higher = bars[ts]
                moves[symbol] = move
                if higher is not None:
                    above.append(higher)
        yield dict(at=(datetime.fromtimestamp(ts, UTC)+MINUTE).isoformat(),
                   **summarize(members, moves, above))


def report(conn, raw, start, end, mode):
    meta, members = read_roster(raw, start)
    if mode == "live":
        reference = "previous_close"
        rows = list(live_rows(conn, start, end, meta, members))
    elif mode == "historical":
        reference = "session_open"
        rows = list(historical_rows(conn, start, end, meta, members))
    else:
        raise ValueError("Expected live or historical")
    if not rows:
        raise ValueError("No observations for this roster")
    return dict(**meta, mode=mode, reference=reference, expected=(end-start)//MINUTE,
                received=len(rows), complete=sum(row["covered"] == 50 for row in rows), rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roster", type=Path)
    parser.add_argument("mode", choices=("live", "historical"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--calendar", type=Path, default=Path("config/sessions.json"))
    args = parser.parse_args()
    raw = args.roster.read_bytes()
    start, end = session_bounds(json.loads(raw)["session"], json.loads(args.calendar.read_text()))
    with market_engine(parser).connect() as conn:
        data = report(conn, raw, start, end, args.mode)
    encoded = json.dumps(data, allow_nan=False)
    with args.output.open("x", encoding="utf8") as file:
        file.write(encoded)


if __name__ == "__main__":
    main()
