"""CLI helper to (re)tune the signal model's indicator weights.

Fits fresh weights per symbol from live/backfilled `FeatureVector` history
against realized forward returns, and stores each result as a new
`ModelWeightSnapshot` row (append-only, so tuning history stays auditable).
Run this periodically (e.g. nightly, or whenever you want to check whether
more live data has changed what the model thinks matters) -- it's a batch
retrain, not an online/continuous update.

Examples:
    python scripts/retrain_model.py                              # all configured symbols
    python scripts/retrain_model.py --symbols NIFTY
    python scripts/retrain_model.py --horizon-minutes 60 --lookback-days 14
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

from config.settings import settings
from data_platform.storage.db import get_session, init_db
from research.tuning import InsufficientDataError, retrain_weights

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main() -> None:
    parser = argparse.ArgumentParser(description="Retrain the signal model's indicator weights")
    parser.add_argument("--symbols", type=str, default=None, help="Comma-separated symbols (defaults to INGESTION_SYMBOLS)")
    parser.add_argument("--horizon-minutes", type=int, default=90, help="Forward-return label horizon in minutes")
    parser.add_argument("--lookback-days", type=int, default=30, help="Training window size in days")
    parser.add_argument("--alpha", type=float, default=1.0, help="Ridge regression L2 regularization strength")
    args = parser.parse_args()

    init_db()
    symbols = [s.strip().upper() for s in args.symbols.split(",")] if args.symbols else settings.symbols

    for symbol in symbols:
        with get_session() as session:
            try:
                snapshot = retrain_weights(
                    session,
                    symbol,
                    horizon_minutes=args.horizon_minutes,
                    lookback_days=args.lookback_days,
                    alpha=args.alpha,
                )
                session.flush()
                print(
                    f"{symbol}: retrained on {snapshot.n_samples} samples, "
                    f"R^2={snapshot.train_score:.3f}, snapshot id={snapshot.id}, "
                    f"training return RMS={next(iter(snapshot.weights_json.values()))['return_rms']:.6g}"
                )
            except InsufficientDataError as e:
                print(f"{symbol}: skipped -- {e}")


if __name__ == "__main__":
    main()
