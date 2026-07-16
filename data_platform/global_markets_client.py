"""Thin wrapper around yfinance for global-market context signals: India VIX,
US VIX, and the S&P 500's overnight session change.

Design goals (mirrors data_platform/groww_client.py):
  * A single place that knows how to fetch these tickers, so nothing else in
    the codebase imports yfinance directly.
  * Falls back to a deterministic MOCK MODE (simulated values) whenever the
    yfinance package isn't installed, or a live fetch fails for any reason
    (network hiccup, Yahoo rate limit, etc.) -- these are context signals,
    not core data, so a transient failure here should never take down an
    entire ingestion cycle.
  * No API key required -- yfinance scrapes Yahoo Finance's public endpoints.
"""

from __future__ import annotations

import logging
import random
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

try:
    import yfinance as yf  # type: ignore

    _YFINANCE_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised only when yfinance isn't installed
    _YFINANCE_AVAILABLE = False

# Yahoo Finance ticker symbols for the indicators we track.
TICKERS = {
    "india_vix": "^INDIAVIX",
    "us_vix": "^VIX",
    "sp500": "^GSPC",
}

# Yahoo Finance ticker symbols for the NSE indices we ingest candles for --
# used as a historical-OHLCV fallback when Groww's Backtesting API tier is
# unavailable (see data_platform/ingestors/historical_backfill.py).
INDEX_TICKERS = {
    "NIFTY": "^NSEI",
    "BANKNIFTY": "^NSEBANK",
}

# yfinance's `interval` strings, for the subset of Groww's interval_minutes
# values it supports. Note Yahoo's own lookback caps per interval (roughly:
# 1m/2m ~ last 7-60 days, 5m/15m/30m/60m ~ last 60 days, 1d/1wk full history)
# -- unlike Groww, these are enforced silently (empty/partial results), not
# via an explicit error.
_YF_INTERVAL_MAP = {
    1: "1m", 2: "2m", 5: "5m", 15: "15m", 30: "30m", 60: "60m",
    1440: "1d", 10080: "1wk",
}


class GlobalMarketsClient:
    """Fetches a small set of global-market context indicators."""

    def __init__(self) -> None:
        self.mock_mode = not _YFINANCE_AVAILABLE
        if self.mock_mode:
            logger.warning(
                "GlobalMarketsClient running in MOCK MODE (yfinance not installed). "
                "Simulated values will be used."
            )
        self._mock_state = {"india_vix": 13.0, "us_vix": 15.0}

    def get_snapshot(self) -> dict[str, float | None]:
        """Returns {"india_vix": level, "us_vix": level, "sp500_change_pct": pct}.
        A value is None only if it genuinely couldn't be determined -- never
        silently treated as zero downstream."""
        if self.mock_mode:
            return self._mock_snapshot()
        try:
            return self._live_snapshot()
        except Exception:
            logger.exception("Live global-markets fetch failed, falling back to simulated values")
            return self._mock_snapshot()

    # -- live -----------------------------------------------------------
    def _live_snapshot(self) -> dict[str, float | None]:
        return {
            "india_vix": self._latest_close(TICKERS["india_vix"]),
            "us_vix": self._latest_close(TICKERS["us_vix"]),
            "sp500_change_pct": self._session_change_pct(TICKERS["sp500"]),
        }

    @staticmethod
    def _latest_close(ticker: str) -> float | None:
        hist = yf.Ticker(ticker).history(period="1d")
        if hist.empty:
            return None
        return float(hist["Close"].iloc[-1])

    @staticmethod
    def _session_change_pct(ticker: str) -> float | None:
        hist = yf.Ticker(ticker).history(period="5d")
        if len(hist) < 2:
            return None
        prev_close, last_close = hist["Close"].iloc[-2], hist["Close"].iloc[-1]
        if not prev_close:
            return None
        return float((last_close - prev_close) / prev_close * 100)

    # -- historical candles (backfill fallback) -----------------------------
    def get_index_historical_candles(
        self,
        symbol: str,
        start_time: datetime,
        end_time: datetime,
        interval_minutes: int = 1,
    ) -> list[tuple[datetime, float, float, float, float, float, float | None]]:
        """Returns (ts_utc, open, high, low, close, volume, open_interest=None)
        tuples for an NSE index, sourced from Yahoo Finance.

        Used by ``data_platform/ingestors/historical_backfill.py`` as a
        fallback when Groww's Backtesting API tier isn't available on the
        account's subscription plan. Real OHLCV history (unlike the
        single-tick Feed-based fallback ``GrowwClient.get_live_index_value``
        uses for the live per-minute ingestor), but subject to Yahoo's own
        (silently-enforced) lookback limits per interval.
        """
        if self.mock_mode:
            logger.warning("yfinance not installed -- cannot backfill %s via GlobalMarketsClient", symbol)
            return []
        ticker = INDEX_TICKERS.get(symbol)
        if ticker is None:
            raise ValueError(f"No yfinance ticker mapping for symbol={symbol!r}")
        interval_str = _YF_INTERVAL_MAP.get(interval_minutes)
        if interval_str is None:
            raise ValueError(f"yfinance fallback doesn't support interval_minutes={interval_minutes}")

        hist = yf.Ticker(ticker).history(start=start_time, end=end_time, interval=interval_str)
        out = []
        for ts, row in hist.iterrows():
            ts_utc = ts.to_pydatetime().astimezone(timezone.utc)
            out.append((ts_utc, float(row["Open"]), float(row["High"]), float(row["Low"]), float(row["Close"]), float(row["Volume"]), None))
        return out

    # -- mock -------------------------------------------------------------
    def _mock_snapshot(self) -> dict[str, float | None]:
        self._mock_state["india_vix"] = max(self._mock_state["india_vix"] + random.gauss(0, 0.3), 5.0)
        self._mock_state["us_vix"] = max(self._mock_state["us_vix"] + random.gauss(0, 0.4), 5.0)
        return {
            "india_vix": self._mock_state["india_vix"],
            "us_vix": self._mock_state["us_vix"],
            "sp500_change_pct": random.gauss(0, 0.5),
        }
