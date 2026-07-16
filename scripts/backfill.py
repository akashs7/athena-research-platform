"""CLI helper for historical backfill.

Examples:
    python scripts/backfill.py                      # 1-min candles, max available history
    python scripts/backfill.py --interval 5 --days 90
    python scripts/backfill.py --symbols NIFTY
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

from config.settings import settings
from data_platform.groww_client import GrowwClient
from data_platform.ingestors.historical_backfill import backfill_symbol
from data_platform.storage.db import init_db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill historical candles from Groww")
    parser.add_argument("--interval", type=int, default=1, help="Candle interval in minutes")
    parser.add_argument("--days", type=int, default=None, help="Total days of history (defaults to Groww's max for the interval)")
    parser.add_argument("--symbols", type=str, default=None, help="Comma-separated symbols (defaults to INGESTION_SYMBOLS)")
    args = parser.parse_args()

    init_db()
    client = GrowwClient()
    symbols = [s.strip().upper() for s in args.symbols.split(",")] if args.symbols else settings.symbols

    for symbol in symbols:
        inserted = backfill_symbol(client, symbol, interval_minutes=args.interval, total_days=args.days)
        print(f"{symbol}: inserted {inserted} new candles")


if __name__ == "__main__":
    main()
