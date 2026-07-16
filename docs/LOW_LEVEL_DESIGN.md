# Low-Level Design: Functions & Data Flow

Detailed, function-level reference for every module in the codebase, plus
the end-to-end data flow through the system. This complements the other
docs rather than replacing them:

- [README.md](../README.md) — setup, usage, "why" behind design choices.
- [ARCHITECTURE.md](./ARCHITECTURE.md) — component-level design, tables, non-goals.
- [STATUS.md](./STATUS.md) — current status, blockers, alternatives.
- **This file** — every function/class, its signature, purpose, and how data
  moves between modules. Update it whenever a function is added, removed,
  renamed, or its signature/behavior changes materially.

_Last updated: 2026-07-16_

---

## 1. End-to-end data flow

### 1.1 Ingestion cycle (one call to `run_once()`)

```mermaid
sequenceDiagram
    participant Sched as run_ingestion.run_once()
    participant Groww as GrowwClient
    participant Yahoo as GlobalMarketsClient
    participant DB as SQLite/Postgres
    participant Pipeline as features.pipeline

    Sched->>Yahoo: ingest_global_markets(client)
    Yahoo->>Yahoo: get_snapshot() [india_vix, us_vix, sp500_change_pct]
    Yahoo->>DB: INSERT GlobalMarketSnapshot (per indicator)

    loop for each symbol in settings.symbols
        Sched->>Groww: ingest_recent_candles(client, symbol)
        Groww->>Groww: get_historical_candles(..., allow_feed_fallback=True)
        Note over Groww: forbidden? -> get_live_index_value() via GrowwFeed
        Groww->>DB: UPSERT Candle rows (last ~15 min)

        Sched->>Groww: _resolve_nearest_expiry(client, symbol)
        Groww->>Groww: get_expiries("NSE", symbol)
        Sched->>Groww: ingest_option_chain(client, symbol, expiry)
        Groww->>Groww: get_option_chain(...)
        Groww->>DB: INSERT OptionChainSnapshot rows (per strike/leg)
        Groww-->>Sched: {pcr, max_pain, atm_iv, oi_change}

        Sched->>Pipeline: compute_feature_vector(session, symbol, **option_features, **global_features)
        Pipeline->>DB: SELECT recent Candle rows (lookback=300)
        Pipeline->>Pipeline: technical.ema/rsi/macd/atr/adx/vwap
        Pipeline->>DB: INSERT FeatureVector row
    end

    Sched->>DB: INSERT IngestionRun row per step (SUCCESS/FAILED)
```

Every step above is wrapped by `_record_run()`, which writes an
`IngestionRun` row before and after each labeled step (`global_markets`,
`market_data:{symbol}`, `option_chain:{symbol}`, `feature_pipeline:{symbol}`)
so a failure in one step (e.g. options forbidden) doesn't block the others
and is independently visible in the dashboard's "Ingestion health" table.

### 1.2 Historical backfill (`scripts/backfill.py`)

```mermaid
flowchart LR
    CLI[scripts/backfill.py] --> BF[historical_backfill.backfill_symbol]
    BF -->|allow_feed_fallback=False| Groww[GrowwClient.get_historical_candles]
    Groww -->|forbidden exception| Switch{use_yfinance_fallback=True}
    Switch --> Yahoo[GlobalMarketsClient.get_index_historical_candles]
    Groww -->|success| Upsert[Candle upsert loop]
    Yahoo --> Upsert
    Upsert --> DB[(candles table)]
```

Pages backwards in `MAX_DAYS_PER_REQUEST`-sized chunks from now to
`EARLIEST_AVAILABLE` (2020-01-01) or `--days` back. Once Groww raises a
forbidden error for one chunk, the function stops calling Groww entirely for
the remaining chunks of that symbol (avoids repeated guaranteed failures)
and switches to Yahoo Finance for the rest of the run.

### 1.3 Signal scoring & tuning

```mermaid
flowchart LR
    FV[FeatureVector] --> Extract[indicators.extract_raw]
    Extract --> Score[SignalModel.score]
    Snap[(ModelWeightSnapshot)] -.load latest.-> Score
    Score --> Result[SignalResult: score, contributions]

    Candles[(Candle)] --> Labels[tuning._forward_return_labels]
    FVs[(FeatureVector history)] --> Labels
    Labels --> Fit[tuning._fit_ridge]
    Extract --> Fit
    Fit --> Snap
```

`compute_feature_vector()` is the single function both the live scheduler and
any future backtester call — this guarantees live and backtest features are
computed identically (the project's main defense against look-ahead bias /
train-serve skew).

---

## 2. `config/settings.py`

| Function/Class | Signature | Purpose |
|---|---|---|
| `_read_keychain_secret` | `(account: str) -> str \| None` | Reads a secret from the macOS Keychain (service `athena-research-platform`) via the `security` CLI. Returns `None` on any failure (non-macOS, missing item, timeout) so callers fall back silently. |
| `Settings` | `pydantic_settings.BaseSettings` | Central config, loaded from env vars / `.env`. Fields: `environment`, `database_url`, `groww_api_key`, `groww_api_secret`, `groww_totp_secret`, `ingestion_symbols`, `feature_version`. |
| `Settings._fill_groww_secrets_from_keychain` | model_validator (after) | If `groww_api_key`/`groww_totp_secret` are unset after env/`.env` loading, fills them from the Keychain as a local-dev convenience. |
| `Settings.symbols` | `@property -> list[str]` | Parses `ingestion_symbols` ("NIFTY,BANKNIFTY") into an uppercased list. |
| `settings` | module-level singleton | The one `Settings()` instance every other module imports. |

---

## 3. `data_platform/groww_client.py`

Single touchpoint for the `growwapi` SDK. Module-level constants:
`IST` (tzinfo), `_INTERVAL_TO_CONST` (interval_minutes → Groww candle-interval
constant name), `MAX_DAYS_PER_REQUEST` (interval_minutes → max days Groww
serves per request). `GrowwAPIException` is always importable from this
module (real one from the SDK when installed; a plain `Exception` subclass
stand-in otherwise), so callers can safely `except GrowwAPIException`
regardless of whether the SDK is present.

| Function/Method | Signature | Purpose |
|---|---|---|
| `_parse_groww_timestamp` | `(value: str) -> datetime` | Parses Groww's `"YYYY-MM-DD HH:mm:ss"`/ISO timestamp strings (IST) into tz-aware UTC `datetime`. |
| `GrowwClient.__init__` | `() -> None` | Sets `mock_mode = True` unless the SDK is installed AND both `GROWW_API_KEY`/`GROWW_TOTP_SECRET` are set. Initializes mock-state dicts. |
| `GrowwClient._ensure_session` | `() -> None` | Lazily creates a `GrowwAPI` session via the TOTP auth flow (`pyotp.TOTP(secret).now()` → `GrowwAPI.get_access_token()`). One session per process (tokens expire daily at 6 AM IST; short-lived job processes naturally get a fresh one). No-op in mock mode or if already established. |
| `GrowwClient._ensure_feed` | `() -> GrowwFeed` | Lazily creates the `GrowwFeed` websocket client (separate from the REST session). |
| `GrowwClient.get_live_index_value` | `(exchange, segment, index_symbol) -> float \| None` | Subscribes to an index's live value via `GrowwFeed.subscribe_index_value`, sleeps 2s, reads via `get_index_value()`, unsubscribes. Fallback path for subscription plans excluding Live Data/Backtesting APIs. Returns `None` in mock mode. |
| `GrowwClient.get_quote` | `(exchange, segment, trading_symbol) -> dict` | Live quote/LTP + OHLC. Mock mode returns a simulated quote. **Not currently called by any ingestor** (reserved for future use); raises forbidden on restricted plans. |
| `GrowwClient.get_historical_candles` | `(exchange, segment, groww_symbol, start_time, end_time, interval_minutes=1, allow_feed_fallback=True) -> list[tuple[datetime, float, float, float, float, float, float\|None]]` | Core candle-fetch used by both live ingestion and backfill. Mock mode → `_mock_candles()`. Live mode calls `self._api.get_historical_candles(...)`. On `GrowwAPIException` containing "forbidden": if `allow_feed_fallback` is True, returns a single-point synthetic candle from `get_live_index_value()`; if False, re-raises (so `historical_backfill.py` can switch to yfinance). Returns tuples `(ts_utc, open, high, low, close, volume, open_interest)`. |
| `GrowwClient.get_expiries` | `(exchange, underlying_symbol) -> list[str]` | Available option-expiry dates. Mock mode → next Thursday. Raises forbidden on restricted plans (no Feed fallback exists for this). |
| `GrowwClient.get_option_chain` | `(exchange, underlying, expiry_date) -> dict` | Full option chain `{"underlying_ltp": ..., "strikes": {...}}`. Mock mode → `_mock_option_chain()`. Same forbidden-error caveat as `get_expiries`. |
| `GrowwClient._mock_quote` / `_advance_mock_price` | internal | Random-walk price simulation per symbol (`_mock_price_state`), gaussian step of `base * 0.0008`. |
| `GrowwClient._mock_candles` | `(symbol, start_time, end_time, interval_minutes) -> list[tuple]` | Generates simulated OHLCV candles at the requested interval by repeatedly calling `_advance_mock_price`. |
| `GrowwClient._mock_next_expiry` | `() -> str` | Next Thursday's ISO date (typical NSE weekly expiry day). |
| `GrowwClient._mock_option_chain` | `(symbol) -> dict` | Builds a synthetic 21-strike (±10 from ATM) option chain with plausible OI/IV/LTP skew by moneyness; tracks `_mock_prev_oi` so `compute_oi_change` has something to diff against across calls. |

---

## 4. `data_platform/global_markets_client.py`

Single touchpoint for `yfinance`. Module-level constants: `TICKERS`
(india_vix/us_vix/sp500 → Yahoo ticker), `INDEX_TICKERS` (NIFTY/BANKNIFTY →
Yahoo ticker), `_YF_INTERVAL_MAP` (interval_minutes → yfinance interval
string, only a subset of Groww's intervals are supported).

| Function/Method | Signature | Purpose |
|---|---|---|
| `GlobalMarketsClient.__init__` | `() -> None` | `mock_mode = True` if `yfinance` isn't installed. Initializes `_mock_state` (india_vix=13.0, us_vix=15.0). |
| `GlobalMarketsClient.get_snapshot` | `() -> dict[str, float\|None]` | Returns `{"india_vix", "us_vix", "sp500_change_pct"}`. Mock mode or any exception during live fetch → `_mock_snapshot()` (never raises; a transient failure here must not block ingestion). |
| `GlobalMarketsClient._live_snapshot` | `() -> dict` | Calls `_latest_close`/`_session_change_pct` for each ticker. |
| `GlobalMarketsClient._latest_close` | `@staticmethod (ticker: str) -> float\|None` | `yf.Ticker(ticker).history(period="1d")["Close"].iloc[-1]`; `None` if empty. |
| `GlobalMarketsClient._session_change_pct` | `@staticmethod (ticker: str) -> float\|None` | % change between the last two closes of a 5-day history window. |
| `GlobalMarketsClient.get_index_historical_candles` | `(symbol, start_time, end_time, interval_minutes=1) -> list[tuple]` | Historical-backfill fallback for NIFTY/BANKNIFTY. Mock mode → `[]` (logged warning). Raises `ValueError` for unmapped `symbol` or unsupported `interval_minutes`. Otherwise fetches `yf.Ticker(ticker).history(start=, end=, interval=)` and returns `(ts_utc, open, high, low, close, volume, None)` tuples, matching `GrowwClient`'s candle tuple shape. Subject to Yahoo's own silently-enforced lookback limits per interval (not an explicit error like Groww's day caps). |
| `GlobalMarketsClient._mock_snapshot` | `() -> dict` | Gaussian-perturbs `_mock_state`, returns simulated snapshot dict. |

---

## 5. `data_platform/storage/models.py` & `db.py`

SQLAlchemy 2.0 declarative models (all inherit `Base`). No standalone
functions on the models themselves beyond SQLAlchemy's ORM machinery.

| Table (class) | Key columns | Unique constraint | Purpose |
|---|---|---|---|
| `Candle` | `ts, symbol, interval_minutes, open, high, low, close, volume` | `(ts, symbol, interval_minutes)` | Immutable ground-truth OHLCV. |
| `OptionChainSnapshot` | `ts, symbol, expiry, strike, option_type, ltp, open_interest, volume, iv` | — | Per-strike/per-leg option chain snapshot at a point in time. |
| `FeatureVector` | `ts, symbol, price, vwap, ema20, ema50, rsi, macd, macd_signal, atr, adx, pcr, oi_change, max_pain, atm_iv, india_vix, us_vix, sp500_change_pct, feature_version, ingested_at` | `(ts, symbol, feature_version)` | The computed row the signal model/research consumes. `feature_version` + `ingested_at` (distinct from event `ts`) support leakage/drift auditing. |
| `GlobalMarketSnapshot` | `ts, indicator, value` | `(ts, indicator)` | Generic key/value store for raw global-market indicators — new indicators need no schema migration. |
| `ModelWeightSnapshot` | `symbol, bias, weights_json, horizon_minutes, n_samples, train_score, feature_version, created_at` | — (append-only) | One fitted signal-model weight set per retrain; `SignalModel.load()` always takes the latest per symbol. |
| `IngestionRun` | `source, started_at, finished_at, status, message` | — | Observability: one row per ingestion step per cycle. |

| Function | Signature | Purpose |
|---|---|---|
| `init_db` | `() -> None` | `Base.metadata.create_all(engine)` — safe to call on every process start. |
| `get_session` | `@contextmanager () -> Iterator[Session]` | Yields a `Session`; commits on success, rolls back on exception, always closes. The standard "with get_session() as session:" pattern used everywhere. |

---

## 6. `data_platform/ingestors/market_data.py`

| Function | Signature | Purpose |
|---|---|---|
| `SYMBOL_CONFIG` | module-level dict | `{"NIFTY": {"exchange": "NSE", "segment": "CASH", "groww_symbol": "NSE-NIFTY"}, "BANKNIFTY": {...}}`. Shared with `historical_backfill.py`. |
| `ingest_recent_candles` | `(client: GrowwClient, symbol: str, lookback_minutes: int = 15) -> int` | Re-pulls the last `lookback_minutes` of 1-min candles (self-healing overlap, not just "the latest one") and upserts new rows into `Candle` (checks existence by `(ts, symbol, interval_minutes)` before inserting). Returns count inserted. |

## 7. `data_platform/ingestors/option_chain.py`

| Function | Signature | Purpose |
|---|---|---|
| `_reconstruct_chain_shape` | `(session, symbol, expiry_date, ts) -> dict` | Rebuilds a minimal `{"strikes": {...}}` shape from previously-stored `OptionChainSnapshot` rows at a given timestamp, just enough for `compute_oi_change`'s previous-snapshot comparison. |
| `ingest_option_chain` | `(client: GrowwClient, symbol: str, expiry_date: str) -> dict` | Fetches `client.get_option_chain(...)`, finds the previous stored snapshot's timestamp (for OI-change comparison), writes one `OptionChainSnapshot` row per strike/leg, and returns `{"pcr", "max_pain", "atm_iv", "oi_change"}` computed via `data_platform/features/options.py`. |

## 8. `data_platform/ingestors/historical_backfill.py`

| Function | Signature | Purpose |
|---|---|---|
| `EARLIEST_AVAILABLE` | constant | `datetime(2020, 1, 1, tzinfo=utc)` — floor for backfill regardless of `total_days`. |
| `backfill_symbol` | `(client: GrowwClient, symbol: str, interval_minutes: int = 1, total_days: int \| None = None) -> int` | Pages backwards from now to `earliest` in `MAX_DAYS_PER_REQUEST`-sized chunks. Calls Groww with `allow_feed_fallback=False`; on the first `GrowwAPIException` containing "forbidden", sets `use_yfinance_fallback = True` and instantiates one `GlobalMarketsClient` for the rest of the symbol's run (never retries Groww again this call). Any other exception propagates. Upserts into `Candle` per chunk (existence check by `(ts, symbol, interval_minutes)`), logs progress per chunk, returns total inserted. |

## 9. `data_platform/ingestors/global_markets.py`

| Function | Signature | Purpose |
|---|---|---|
| `ingest_global_markets` | `(client: GlobalMarketsClient) -> dict` | Calls `client.get_snapshot()`, writes one `GlobalMarketSnapshot` row per non-`None` indicator at the current minute-truncated timestamp, returns the snapshot dict for the feature pipeline. Runs once per cycle (shared across all symbols), not once per symbol. |

---

## 10. `data_platform/features/technical.py`

All functions are **causal** (no look-ahead — only use data at/before the
current row); this is what lets the identical function serve both live and
(future) backtest code paths.

| Function | Signature | Purpose |
|---|---|---|
| `ema` | `(series: pd.Series, span: int) -> pd.Series` | Exponential moving average (`ewm(span=..., adjust=False)`). |
| `rsi` | `(series, period=14) -> pd.Series` | Wilder's-smoothed RSI. |
| `macd` | `(series, fast=12, slow=26, signal=9) -> pd.DataFrame` | Columns `macd`, `signal`, `hist`. |
| `true_range` | `(df: pd.DataFrame) -> pd.Series` | Max of (high-low), \|high-prev_close\|, \|low-prev_close\|. |
| `atr` | `(df, period=14) -> pd.Series` | Wilder's-smoothed Average True Range. |
| `adx` | `(df, period=14) -> pd.Series` | Average Directional Index (trend strength, 0–100), via +DI/-DI. |
| `vwap` | `(df: pd.DataFrame) -> pd.Series` | Session VWAP — caller must pass only current-session rows (doesn't reset on wall-clock day boundaries itself). |

## 11. `data_platform/features/options.py`

Inputs are the raw dict shape from `GrowwClient.get_option_chain` /
`GrowwClient._mock_option_chain`: `{"underlying_ltp": ..., "strikes": {"<strike>": {"CE": {...}, "PE": {...}}}}`.

| Function | Signature | Purpose |
|---|---|---|
| `compute_pcr` | `(option_chain: dict) -> float \| None` | Put-Call Ratio by aggregate open interest (`put_oi / call_oi`); `None` if `call_oi == 0`. |
| `compute_max_pain` | `(option_chain: dict) -> float \| None` | Strike minimizing aggregate option-writer payout at expiry, searched over all listed strikes. |
| `compute_atm_iv` | `(option_chain: dict, underlying_ltp: float \| None) -> float \| None` | Average of CE/PE implied vol at the strike nearest `underlying_ltp`. |
| `_total_oi` | `(option_chain: dict) -> float` | Sum of CE+PE open interest across all strikes. |
| `compute_oi_change` | `(current: dict, previous: dict \| None) -> float \| None` | `_total_oi(current) - _total_oi(previous)`; `None` if no previous snapshot. Caller must ensure `previous` is chronologically earlier. |

## 12. `data_platform/features/pipeline.py`

| Function | Signature | Purpose |
|---|---|---|
| `_load_recent_candles` | `(session, symbol, interval_minutes, lookback=300) -> pd.DataFrame` | Loads the most recent `lookback` `Candle` rows (oldest→newest order) for a symbol/interval into a DataFrame. Empty DataFrame (not an exception) if no data. |
| `compute_feature_vector` | `(session, symbol, pcr=None, max_pain=None, atm_iv=None, oi_change=None, india_vix=None, us_vix=None, sp500_change_pct=None) -> FeatureVector \| None` | **The single feature-assembly entrypoint** used by both live ingestion and any future backtester. Loads recent candles, computes `ema20/ema50/rsi/macd/macd_signal/atr/adx/vwap` via `technical.py`, builds and `session.add()`s a `FeatureVector` row (not committed — caller's transaction), stamps `feature_version` from `settings` and `ingested_at = now()`. Returns `None` if there's no candle data yet. |
| `_safe_float` | `(value) -> float \| None` | Converts pandas `NaN`/`None` to `None`, else `float(value)`. |

---

## 13. `data_platform/scheduler/run_ingestion.py`

| Function | Signature | Purpose |
|---|---|---|
| `is_market_hours` | `(now_ist: datetime \| None = None) -> bool` | `True` iff weekday and `09:15 <= time <= 15:30` IST. |
| `_resolve_nearest_expiry` | `(client: GrowwClient, symbol: str) -> str \| None` | Fetches expiries, returns the earliest one `>= today` (falls back to the first listed expiry if all are in the past, or `None` if the list is empty). |
| `_record_run` | `(source: str, fn: Callable[[], None]) -> None` | Wraps one ingestion step: writes an `IngestionRun` row (`RUNNING`), calls `fn()`, catches **any** exception (logs it), then updates the row to `SUCCESS`/`FAILED` + message + `finished_at`. This is what makes each step's failure independent/observable. |
| `run_once` | `(force: bool = False) -> None` | One full ingestion + feature cycle for all `settings.symbols`. Skips entirely outside market hours unless `force=True`. Order: `init_db()` → `ingest_global_markets` (once) → per symbol: `ingest_recent_candles` → resolve expiry + `ingest_option_chain` → `compute_feature_vector` (merging global + option features). Every step goes through `_record_run`. |
| `__main__` block | — | CLI: `--loop` (sleep to keep a steady 60s cadence, accounting for elapsed run time) or single-shot; `--force` to bypass market-hours gating. |

---

## 14. `research/indicators.py`

| Function/Class | Signature | Purpose |
|---|---|---|
| `Indicator` | `@dataclass(frozen=True) {name, extractor, description}` | One registered indicator definition. |
| `register_indicator` | `(name: str, extractor: Extractor, description: str = "") -> None` | Registers (or replaces) an indicator by name in the module-level `_REGISTRY` dict. |
| `indicators` | `() -> list[Indicator]` | All registered indicators, in insertion order. |
| `extract_raw` | `(fv: FeatureVector) -> dict[str, float \| None]` | Runs every registered extractor against one `FeatureVector`; `None` for unavailable data (never coerced to 0). |
| `_ema_cross`, `_price_vs_vwap`, `_rsi_centered`, `_macd_hist_norm`, `_adx_strength`, `_pcr`, `_oi_change_norm`, `_atm_iv`, `_india_vix`, `_us_vix`, `_sp500_change_pct` | `(fv: FeatureVector) -> float \| None` | The 11 built-in extractors, each derived from existing `FeatureVector` fields (see table below). Registered at module import time via `register_indicator(...)` calls at the bottom of the file. |

Built-in indicator registry (name → formula):

| Name | Formula | Notes |
|---|---|---|
| `ema_cross` | `(ema20 - ema50) / price` | `None` if either EMA or price missing/zero. |
| `price_vs_vwap` | `(price - vwap) / vwap` | `None` if vwap missing/zero. |
| `rsi_centered` | `(rsi - 50) / 50` | Scales RSI to roughly [-1, 1]. |
| `macd_hist` | `(macd - macd_signal) / atr` | ATR-normalized MACD histogram; `None` if atr missing/zero. |
| `adx_strength` | `adx / 100` | Scales to [0, 1]. |
| `pcr` | `fv.pcr` (passthrough) | |
| `oi_change` | `oi_change / 1_000_000` | Crude scale-down; standardization in `tuning.py` does the rest. |
| `atm_iv` | `fv.atm_iv` (passthrough) | |
| `india_vix` | `fv.india_vix` (passthrough) | |
| `us_vix` | `fv.us_vix` (passthrough) | |
| `sp500_change_pct` | `fv.sp500_change_pct` (passthrough) | |

To add a new indicator: write a `FeatureVector -> float | None` function and
call `register_indicator()` once at import time — `research.tuning.retrain_weights()`
automatically fits it a weight on the next retrain, no other code changes.

## 15. `research/signal_model.py`

| Function/Class | Signature | Purpose |
|---|---|---|
| `IndicatorWeight` | `@dataclass(frozen=True) {weight, mean, std}` | One indicator's fitted weight + standardization params. |
| `SignalResult` | `@dataclass(frozen=True) {score, raw, contributions, snapshot_id, trained_at, n_indicators_used}` | Output of `SignalModel.score()`. `score` ∈ [-1, 1] (tanh-squashed), `raw` = pre-squash bias + weighted z-sum, `contributions` = per-indicator `weight * z` for explainability. |
| `SignalModel.__init__` | `(symbol, bias, weights: dict[str, IndicatorWeight], snapshot_id=None, trained_at=None)` | Plain constructor. |
| `SignalModel.load` | `@classmethod (session, symbol) -> SignalModel` | Loads the latest `ModelWeightSnapshot` for `symbol` (by `created_at desc`); falls back to `_default()` if none exists yet. |
| `SignalModel._default` | `@classmethod (symbol) -> SignalModel` | Equal-weight (`1/n`), unstandardized (`mean=0, std=1`) fallback model — used until the first successful retrain for a symbol. |
| `SignalModel.is_tuned` | `@property -> bool` | `True` iff loaded from a real snapshot (`snapshot_id is not None`). |
| `SignalModel.score` | `(fv: FeatureVector) -> SignalResult` | For each registered indicator with a non-`None` raw value and a known weight (`std != 0`): standardizes (`z = (raw - mean) / std`), multiplies by weight, sums into `total` (starting from `bias`). Final `score = tanh(total)`. |

## 16. `research/tuning.py`

| Function/Class | Signature | Purpose |
|---|---|---|
| `MIN_TRAINING_SAMPLES` | constant `= 30` | Minimum labeled rows required to retrain; below this, raises `InsufficientDataError`. |
| `DEFAULT_RIDGE_ALPHA` | constant `= 1.0` | Default L2 regularization strength. |
| `InsufficientDataError` | `RuntimeError` subclass | Raised when there isn't enough labeled history yet. |
| `_load_feature_vectors` | `(session, symbol, since: datetime) -> list[FeatureVector]` | All `FeatureVector` rows for `symbol` at the current `settings.feature_version`, `ts >= since`, ascending. |
| `_load_candles` | `(session, symbol, since: datetime) -> list[Candle]` | All 1-min `Candle` rows for `symbol`, `ts >= since`, ascending. |
| `_forward_return_labels` | `(feature_vectors, candles, horizon_minutes, max_gap_minutes=15) -> list[float \| None]` | For each `FeatureVector`, finds the first candle at/after `ts + horizon_minutes` within `max_gap_minutes` tolerance (avoids bogus labels across overnight/weekend gaps) and computes `(candle.close / fv.price) - 1`. `None` where no valid future candle exists (label not yet available). |
| `_fit_ridge` | `(X: np.ndarray, y: np.ndarray, alpha: float) -> np.ndarray` | Closed-form ridge regression `w = (XᵀX + αI)⁻¹Xᵀy`, with the intercept column (column 0) left unregularized. |
| `retrain_weights` | `(session, symbol, horizon_minutes=90, lookback_days=30, alpha=1.0) -> ModelWeightSnapshot` | Loads feature vectors + candles for the lookback window, computes forward-return labels, drops rows with any missing indicator or label, standardizes each indicator column (mean/std, guarding against `std == 0`), fits ridge regression, computes R², builds and `session.add()`s a new `ModelWeightSnapshot` (not committed — caller's transaction). Raises `InsufficientDataError` if fewer than `MIN_TRAINING_SAMPLES` usable rows. |

---

## 17. `scripts/backfill.py` & `scripts/retrain_model.py`

| Script | Function | Purpose |
|---|---|---|
| `backfill.py` | `main()` | Argparse CLI (`--interval`, `--days`, `--symbols`). Calls `init_db()`, constructs one `GrowwClient`, then `backfill_symbol()` per symbol; prints inserted counts. |
| `retrain_model.py` | `main()` | Argparse CLI (`--symbols`, `--horizon-minutes`, `--lookback-days`, `--alpha`). Calls `init_db()`, then per symbol opens a session, calls `retrain_weights()`, commits, prints `n_samples`/R²/snapshot id, or prints a skip message on `InsufficientDataError`. |

---

## 18. `dashboard/app.py`

Not organized into functions — a top-to-bottom Streamlit script, executed
fresh on every UI interaction (Streamlit's rerun model). Logical sections,
in execution order:

1. **Setup**: `init_db()`, warns if running in mock mode (no Groww creds).
2. **Sidebar controls**: symbol selector (`settings.symbols`), candle lookback slider, feature-version caption.
3. **Data load** (one `get_session()` block): last `lookback` `Candle` rows, last `lookback` `FeatureVector` rows, the latest `OptionChainSnapshot` batch (by most recent `ts` for the symbol), last 10 `IngestionRun` rows.
4. **Column 1**: candlestick chart (Plotly) from candles; line charts for EMA20/EMA50, RSI, MACD/signal from feature vectors.
5. **Column 2**: latest feature-vector metrics (price, VWAP, RSI, PCR, max pain, ATM IV, India VIX, US VIX, S&P 500 change); **Signal model** section — `SignalModel.load()` + `.score()` on the latest feature vector, contribution breakdown table, and a "Retrain weights now" button that calls `retrain_weights()` directly and commits on success (or shows the `InsufficientDataError` message); **Ingestion health** table from `IngestionRun` rows.
6. **Bottom**: pivoted option-chain table (strike × {CE, PE} → ltp/OI/IV) for the nearest expiry.

---

## Maintenance note

This file is meant to be kept current. When you add/remove/rename a
function, change a signature, or alter a module's role in the data flow:
update the relevant table/diagram here in the same change. If a whole new
module or ingestion/data source is added (e.g. a second broker API for
options-chain data), add a new section for it and update the diagrams in
§1.
