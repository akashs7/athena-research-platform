"""Thin wrapper around the Groww Trading API (``growwapi`` python SDK).

Design goals:
  * A single place that knows how Groww's auth/session model works, so the
    rest of the codebase never touches ``growwapi`` directly.
  * Falls back to a deterministic MOCK MODE (simulated random-walk prices +
    synthetic option chain) whenever credentials or the SDK are missing, so
    ingestors, the feature pipeline, and the dashboard are all runnable and
    demoable with zero external dependencies.
  * Normalizes Groww's responses (which use exchange-local timestamp strings)
    into timezone-aware UTC ``datetime`` objects, so nothing downstream has
    to think about IST vs UTC.

Reference: https://groww.in/trade-api/docs/python-sdk
"""

from __future__ import annotations

import logging
import random
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from config.settings import settings

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")

try:
    from growwapi import GrowwAPI, GrowwFeed  # type: ignore
    from growwapi.groww.exceptions import GrowwAPIException  # type: ignore
    import pyotp  # type: ignore

    _GROWW_SDK_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised only when SDK isn't installed
    _GROWW_SDK_AVAILABLE = False

    class GrowwAPIException(Exception):  # type: ignore
        """Stand-in so callers can always `except GrowwAPIException` even when
        the SDK isn't installed (mock mode never raises it in that case)."""

# Maps a candle interval expressed in minutes to the GrowwAPI.CANDLE_INTERVAL_*
# constant name, and the max days of history Groww will serve per single
# get_historical_candles request (per "Backtesting Data Limits" in their docs).
# Full history is available back to 2020, you just have to page through it in
# these chunk sizes -- see data_platform/ingestors/historical_backfill.py.
_INTERVAL_TO_CONST = {
    1: "CANDLE_INTERVAL_MIN_1",
    2: "CANDLE_INTERVAL_MIN_2",
    3: "CANDLE_INTERVAL_MIN_3",
    5: "CANDLE_INTERVAL_MIN_5",
    10: "CANDLE_INTERVAL_MIN_10",
    15: "CANDLE_INTERVAL_MIN_15",
    30: "CANDLE_INTERVAL_MIN_30",
    60: "CANDLE_INTERVAL_HOUR_1",
    240: "CANDLE_INTERVAL_HOUR_4",
    1440: "CANDLE_INTERVAL_DAY",
    10080: "CANDLE_INTERVAL_WEEK",
}

MAX_DAYS_PER_REQUEST = {
    1: 30, 2: 30, 3: 30, 5: 30,
    10: 90, 15: 90, 30: 90,
    60: 180, 240: 180, 1440: 180, 10080: 180,
}


def _parse_groww_timestamp(value: str) -> datetime:
    """Groww returns candle timestamps as 'YYYY-MM-DD HH:mm:ss' or
    'YYYY-MM-DDTHH:mm:ss', in exchange-local (IST) time."""
    naive = datetime.fromisoformat(value.replace(" ", "T"))
    return naive.replace(tzinfo=IST).astimezone(timezone.utc)


class GrowwClient:
    """Auth + the handful of Groww endpoints the data platform needs."""

    def __init__(self) -> None:
        self._api = None
        self._feed = None
        self.mock_mode = not (
            _GROWW_SDK_AVAILABLE and settings.groww_api_key and settings.groww_totp_secret
        )
        if self.mock_mode:
            logger.warning(
                "GrowwClient running in MOCK MODE (missing growwapi SDK or "
                "GROWW_API_KEY/GROWW_TOTP_SECRET). Simulated data will be used."
            )
        self._mock_price_state: dict[str, float] = {}
        self._mock_prev_oi: dict[str, float] = {}

    # -- auth -----------------------------------------------------------
    def _ensure_session(self) -> None:
        """Lazily creates a GrowwAPI session using the TOTP flow.

        Access tokens expire daily at 6 AM IST. Rather than tracking expiry
        ourselves, we simply create one session per process; the ingestion
        entrypoint is invoked as a short-lived job (Cloud Run Job / cron) so a
        fresh process naturally gets a fresh token each run.
        """
        if self.mock_mode or self._api is not None:
            return
        totp = pyotp.TOTP(settings.groww_totp_secret).now()
        access_token = GrowwAPI.get_access_token(api_key=settings.groww_api_key, totp=totp)
        self._api = GrowwAPI(access_token)
        logger.info("Groww session established")

    def _ensure_feed(self):
        """Lazily creates the GrowwFeed websocket client (separate from the
        plain REST session), used only as a fallback -- see
        ``get_live_index_value``."""
        self._ensure_session()
        if self._feed is None:
            self._feed = GrowwFeed(self._api)
        return self._feed

    def get_live_index_value(self, exchange: str, segment: str, index_symbol: str) -> float | None:
        """Fetches the *current* index value via the GrowwFeed websocket.

        Fallback for Trading API subscription plans that exclude "Live Data"
        and "Backtesting APIs" (only Orders/Portfolio/Margin/User/Instruments
        + Feed/WebSocket are included) -- on those plans ``get_quote`` and
        ``get_historical_candles`` always raise ``GrowwAPIException: Access
        forbidden for this request``. Feed only exposes the latest value (no
        history), so callers can only build a single-point synthetic candle
        from it, not a real OHLCV window. Upgrading the subscription to
        include Live Data/Backtesting APIs removes the need for this path.
        """
        if self.mock_mode:
            return None
        feed = self._ensure_feed()
        instruments = [{"exchange": exchange, "segment": segment, "exchange_token": index_symbol}]
        feed.subscribe_index_value(instruments)
        try:
            time.sleep(2)  # give the websocket a moment to receive the first tick
            data = feed.get_index_value()
            if not isinstance(data, dict):
                logger.warning(
                    "%s: Groww Feed returned no index-value payload; no live candle will be created",
                    index_symbol,
                )
                return None
            exchange_data = data.get(exchange)
            segment_data = exchange_data.get(segment) if isinstance(exchange_data, dict) else None
            index_data = segment_data.get(index_symbol) if isinstance(segment_data, dict) else None
            value = index_data.get("value") if isinstance(index_data, dict) else None
            if value is None:
                logger.warning(
                    "%s: Groww Feed payload did not contain the requested index value; "
                    "no live candle will be created",
                    index_symbol,
                )
                return None
            return float(value)
        finally:
            feed.unsubscribe_index_value(instruments)

    # -- live snapshot data ------------------------------------------------
    def get_quote(self, exchange: str, segment: str, trading_symbol: str) -> dict:
        if self.mock_mode:
            return self._mock_quote(trading_symbol)
        self._ensure_session()
        return self._api.get_quote(exchange=exchange, segment=segment, trading_symbol=trading_symbol)

    # -- historical / backtesting candles ----------------------------------
    def get_historical_candles(
        self,
        exchange: str,
        segment: str,
        groww_symbol: str,
        start_time: datetime,
        end_time: datetime,
        interval_minutes: int = 1,
        allow_feed_fallback: bool = True,
    ) -> list[tuple[datetime, float, float, float, float, float, float | None]]:
        """Returns a list of (ts_utc, open, high, low, close, volume, open_interest).

        Used identically by the live ingestor (small recent window, called
        every minute) and the historical backfill job (large chunked
        windows), so live and backtest data always share the exact same
        parsing/normalization logic -- one of the guardrails against
        look-ahead bias / train-serve skew described in the project README.

        ``allow_feed_fallback``: if the account's subscription plan excludes
        Live Data/Backtesting APIs, Groww raises ``GrowwAPIException: Access
        forbidden for this request`` here. When True (the default, used by
        the live per-minute ingestor), that's caught and a single-point
        synthetic candle from the Feed/WebSocket API is returned instead. Set
        to False (used by the bulk historical backfill job) to let the
        exception propagate, so the caller can switch to a real historical
        data source (e.g. yfinance) instead of getting single-tick candles.
        """
        if self.mock_mode:
            return self._mock_candles(groww_symbol, start_time, end_time, interval_minutes)

        self._ensure_session()
        const_name = _INTERVAL_TO_CONST.get(interval_minutes)
        if const_name is None:
            raise ValueError(f"Unsupported interval_minutes={interval_minutes}")
        candle_interval = getattr(self._api, const_name)

        try:
            resp = self._api.get_historical_candles(
                exchange=exchange,
                segment=segment,
                groww_symbol=groww_symbol,
                start_time=start_time.strftime("%Y-%m-%d %H:%M:%S"),
                end_time=end_time.strftime("%Y-%m-%d %H:%M:%S"),
                candle_interval=candle_interval,
            )
        except GrowwAPIException as exc:
            if "forbidden" not in str(exc).lower() or not allow_feed_fallback:
                raise
            logger.warning(
                "%s: REST historical-candles endpoint forbidden (subscription plan "
                "excludes Live Data/Backtesting APIs) -- falling back to a single "
                "live value via the Feed/WebSocket API (no real history available "
                "this way).",
                groww_symbol,
            )
            index_symbol = groww_symbol.split("-")[-1]  # e.g. "NSE-NIFTY" -> "NIFTY"
            value = self.get_live_index_value(exchange, segment, index_symbol)
            if value is None:
                return []
            now_minute = end_time.replace(second=0, microsecond=0)
            return [(now_minute, value, value, value, value, 0.0, None)]

        out = []
        for row in resp.get("candles", []):
            ts_str, o, h, l, c, v, *rest = row
            oi = rest[0] if rest else None
            out.append((_parse_groww_timestamp(ts_str), o, h, l, c, v, oi))
        return out

    def get_expiries(self, exchange: str, underlying_symbol: str) -> list[str]:
        """Note: requires the "Backtesting/Live Data" subscription tier --
        raises ``GrowwAPIException: Access forbidden for this request`` on
        plans that only include Orders/Portfolio/Margin/User/Instruments +
        Feed. There is no Feed-based fallback for option-chain data."""
        if self.mock_mode:
            return [self._mock_next_expiry()]
        self._ensure_session()
        resp = self._api.get_expiries(exchange=exchange, underlying_symbol=underlying_symbol)
        return resp.get("expiries", [])

    def get_option_chain(self, exchange: str, underlying: str, expiry_date: str) -> dict:
        """Same subscription-tier caveat as ``get_expiries`` -- see there."""
        if self.mock_mode:
            return self._mock_option_chain(underlying)
        self._ensure_session()
        return self._api.get_option_chain(exchange=exchange, underlying=underlying, expiry_date=expiry_date)

    # -- mock data generators ----------------------------------------------
    def _mock_quote(self, symbol: str) -> dict:
        price = self._advance_mock_price(symbol)
        return {"last_price": price, "ohlc": {"open": price, "high": price, "low": price, "close": price}}

    def _advance_mock_price(self, symbol: str) -> float:
        base = self._mock_price_state.setdefault(symbol, 52000.0 if "BANK" in symbol else 25000.0)
        new_price = max(base + random.gauss(0, base * 0.0008), 1.0)
        self._mock_price_state[symbol] = new_price
        return new_price

    def _mock_candles(
        self, symbol: str, start_time: datetime, end_time: datetime, interval_minutes: int
    ) -> list[tuple[datetime, float, float, float, float, float, float | None]]:
        candles = []
        ts = start_time
        step = timedelta(minutes=interval_minutes)
        while ts <= end_time:
            o = self._mock_price_state.get(symbol, 25000.0)
            c = self._advance_mock_price(symbol)
            h = max(o, c) + abs(random.gauss(0, 2))
            l = min(o, c) - abs(random.gauss(0, 2))
            vol = random.uniform(1_000, 50_000)
            candles.append((ts.replace(tzinfo=timezone.utc), o, h, l, c, vol, None))
            ts += step
        return candles

    def _mock_next_expiry(self) -> str:
        today = datetime.now(IST).date()
        days_ahead = (3 - today.weekday()) % 7  # next Thursday
        return (today + timedelta(days=days_ahead)).isoformat()

    def _mock_option_chain(self, symbol: str) -> dict:
        underlying_ltp = self._advance_mock_price(symbol)
        step = 50 if "BANK" not in symbol else 100
        atm = round(underlying_ltp / step) * step
        strikes = {}
        prev_total_oi = self._mock_prev_oi.get(symbol, 0.0)
        total_oi = 0.0
        for i in range(-10, 11):
            strike = atm + i * step
            moneyness = abs(strike - underlying_ltp)
            ce_oi = max(random.uniform(500, 5000) * (1 + moneyness / 500), 0)
            pe_oi = max(random.uniform(500, 6000) * (1 + moneyness / 500), 0)
            total_oi += ce_oi + pe_oi
            iv = random.uniform(11, 18)
            strikes[str(strike)] = {
                "CE": {
                    "trading_symbol": f"{symbol}{strike:.0f}CE",
                    "ltp": max(underlying_ltp - strike, 0) + random.uniform(5, 50),
                    "open_interest": ce_oi,
                    "volume": random.uniform(100, 5000),
                    "greeks": {"iv": iv},
                },
                "PE": {
                    "trading_symbol": f"{symbol}{strike:.0f}PE",
                    "ltp": max(strike - underlying_ltp, 0) + random.uniform(5, 50),
                    "open_interest": pe_oi,
                    "volume": random.uniform(100, 5000),
                    "greeks": {"iv": iv},
                },
            }
        self._mock_prev_oi[symbol] = total_oi
        return {"underlying_ltp": underlying_ltp, "strikes": strikes}

WARMUP = timedelta(minutes=2)


def _index_snapshot(feed, attempt=1):
    """Decode the same immutable NIFTY bytes we archive, never a second cache read."""
    from research.quotes import IndexRead

    if _GROWW_SDK_AVAILABLE and isinstance(feed, GrowwFeed):
        from google.protobuf.message import DecodeError
        from growwapi.groww.constants import FeedConstants
        from growwapi.groww.proto.proto_parser import get_data_dict

        # growwapi 1.5.0 exposes only decoded data through get_index_value().
        topic = FeedConstants.get_live_index_topic("CASH", "NSE", "NIFTY")
        station = getattr(feed, "_feed_station", None)
        cached = station.get_feed(topic.get_topic()) if station else None
        if cached is not None:
            payload = cached.get_data()
            raw = bytes(payload) if payload is not None else None
            try:
                spot = get_data_dict(raw, FeedConstants.LIVE_INDEX)
            except DecodeError:
                return IndexRead(None, raw, attempt, decode_error=True)
            return IndexRead({"NSE": {"CASH": {"NIFTY": spot}}}, raw, attempt)
    return IndexRead(feed.get_index_value(), attempt=attempt)


def _read_index(feed, start, end, diagnostic, on_retry=None):
    """Retry the subscribed cache, never resubscribe or accept a pre-open event."""
    from research.quotes import parse_index

    began = datetime.now(timezone.utc)
    attempts = 10 if began < start+timedelta(seconds=3) else 3
    for retry in range(attempts+1):
        spot = _index_snapshot(feed, retry+1)
        now = datetime.now(timezone.utc)
        event, _, reason = parse_index(spot, now, start)
        if not reason:
            return spot
        if retry == attempts or now+timedelta(milliseconds=200) >= end:
            return replace(spot, invalid_at=now)
        if on_retry:
            on_retry(now, spot)
        if diagnostic:
            diagnostic("index_retry", reason=reason, attempt=retry+1,
                       observed_at=now.isoformat(), event_at=event.isoformat() if event else None)
        delay = (now + timedelta(milliseconds=200) - datetime.now(timezone.utc)).total_seconds()
        if delay > 0:
            time.sleep(delay)
        if datetime.now(timezone.utc) >= end:
            return None


def nifty_depth_stream(client, start, end, retained=(), *, diagnostic=None, observe_until=None,
                       index_probe=None, on_retry=None, depth_archive=None):
    """Prepare the index early, then select strikes only from in-session ticks."""
    from research.quotes import parse_index

    began = time.monotonic()

    def stage(name):
        if diagnostic:
            diagnostic("startup", stage=name, elapsed_seconds=round(time.monotonic()-began, 3),
                       at=datetime.now(timezone.utc).isoformat())

    if client.mock_mode:
        raise RuntimeError("Live recording requires Groww credentials")
    stage("starting")
    client._ensure_session()
    stage("authenticated")
    frame = client._api.get_all_instruments()
    day = start.astimezone(IST).date().isoformat()
    contracts = {}
    for r in frame[(frame.underlying_symbol == "NIFTY") & (frame.exchange == "NSE")
                   & frame.instrument_type.isin(["CE", "PE"])].itertuples():
        expiry = str(r.expiry_date)[:10]
        if expiry >= day:
            contracts[r.trading_symbol] = dict(
                symbol=r.trading_symbol, source="groww", token=str(int(r.exchange_token)),
                side=r.instrument_type, expiry=expiry, strike=float(r.strike_price),
                lot=int(r.lot_size), tick=float(r.tick_size))
    if not contracts or not set(retained).issubset(contracts):
        raise ValueError("Missing NIFTY contract metadata")
    expiry = min(c["expiry"] for c in contracts.values())
    front = [c for c in contracts.values() if c["expiry"] == expiry]
    strikes = sorted({c["strike"] for c in front})
    stage("instruments_ready")
    feed = client._ensure_feed()
    stage("feed_ready")
    if depth_archive is not None:
        depth_archive.feed = feed
    index = [dict(exchange="NSE", segment="CASH", exchange_token="NIFTY")]
    active = {}
    feed.subscribe_index_value(index)
    try:
        stage("index_subscribed")
        while (remaining := (start - datetime.now(timezone.utc)).total_seconds()) > 0:
            time.sleep(min(remaining, 5))
        stage("sampling")
        stop = observe_until or end
        while start <= datetime.now(timezone.utc) < stop:
            cycle = datetime.now(timezone.utc)
            spot = _read_index(feed, start, end, diagnostic, on_retry) if cycle < end else _index_snapshot(feed)
            wanted = set(retained)
            now = datetime.now(timezone.utc)
            if now >= end:
                if active:
                    feed.unsubscribe_market_depth(list(active.values()))
                    active.clear()
                if end <= cycle and now < stop:
                    yield now, spot, []
                    time.sleep(3)
                continue
            _, price, reason = parse_index(spot, now, start)
            if not reason:
                near = sorted(strikes, key=lambda k: abs(k - price))[:3]
                wanted.update(c["symbol"] for c in front if c["strike"] in near)
            new = {s: dict(exchange="NSE", segment="FNO", exchange_token=contracts[s]["token"])
                   for s in sorted(wanted - active.keys())}
            if new:
                options = {}
                if depth_archive is not None:
                    depth_archive.register(new)
                    options["on_data_received"] = depth_archive.callback
                feed.subscribe_market_depth(list(new.values()), **options)
                active.update(new)
            depth = feed.get_market_depth() if active else {}
            for key in ("NSE", "FNO"):
                depth = depth.get(key) if isinstance(depth, dict) else None
            if not isinstance(depth, dict):
                depth = {}
            seen = datetime.now(timezone.utc)
            if start <= seen < end:
                yield seen, spot, [(contracts[s], depth.get(i["exchange_token"])) for s, i in active.items()]
            # Retry time and optional index-only reads share the existing wait.
            # Do not run catch-up polls after a slow write.
            for offset in ((1, 2, 3) if index_probe else (3,)):
                target = min(cycle+timedelta(seconds=offset), end)
                remaining = (target-datetime.now(timezone.utc)).total_seconds()
                if remaining <= 0:
                    continue
                time.sleep(remaining)
                if offset < 3 and index_probe and datetime.now(timezone.utc) < end:
                    try:
                        extra = _index_snapshot(feed)
                        observed = datetime.now(timezone.utc)
                        if observed < end:
                            index_probe(observed, extra)
                    except Exception as exc:
                        # An optional experiment must not interrupt regular recording.
                        index_probe = None
                        if diagnostic:
                            diagnostic("index_probe_disabled", error=type(exc).__name__)
    finally:
        if active:
            feed.unsubscribe_market_depth(list(active.values()))
        feed.unsubscribe_index_value(index)
