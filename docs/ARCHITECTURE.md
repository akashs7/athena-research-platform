# Athena Research Platform — Architecture & Design

> **Maintenance note:** This document is the single source of truth for
> system design. Update it in the same PR/commit whenever you add a
> component, change a data model, change the deployment topology, or
> complete a roadmap phase. If this doc and the code disagree, the code
> wins, but treat that as a bug — fix the doc.
>
> Offline research path updated 2026-12-31. The earlier pipeline diagrams
> describe the optional ingestion stack. See the [project overview](../README.md)
> for the deployed recorder, paper worker and monitor.

## 1. Purpose & scope

Athena is a **research platform**, not an auto-trader: it exists to test
whether combinations of market signals (technicals, options chain,
sentiment) have predictive power over a **1–2 hour horizon** on
Nifty/Bank Nifty, using **paper trading only**. There is no live order
execution anywhere in this codebase.

### Non-goals
- Real-money order placement/execution.
- Sub-minute / tick-level HFT strategies.
- General-purpose trading platform for arbitrary instruments/brokers.

### Offline NIFTY research

```mermaid
flowchart LR
    Archive[INDmoney candle archive] --> Export[Derived V3 Parquet and manifest]
    Export --> Split[Verify dataset and reserve final 30 dates]
    Split --> Direction[Direction and calibration study]
    Split --> Range[Quantiles and touch probabilities]
    Direction --> Reports[Local reports and predictions]
    Range --> Reports
```

Both studies read the same versioned export. Forward labels are outcomes,
never model inputs. The [range study](TECHNICAL_STUDY.md#range-forecasts)
uses only earlier session outcomes, time of day and observed trailing
volatility. Neither study writes worker weights, orders or account state.
Execution research requires [recorded sessions](ML_DATASET.md) with independent
option quote evidence; historical candles cannot supply that evidence.

## 2. High-level architecture

```mermaid
flowchart LR
    Groww[Groww Trading API] --> Ingestors
    Yahoo[Yahoo Finance via yfinance] --> Ingestors
    MarketAux[MarketAux entity sentiment] --> Ingestors
    News[Google News RSS + VADER fallback] --> Ingestors
    subgraph DataPlatform [Data Platform]
        Ingestors --> Storage[(SQLite / Postgres / TimescaleDB)]
        Storage --> FeaturePipeline[Feature Pipeline]
        FeaturePipeline --> Storage
    end
    Storage --> SignalModel[research/: Signal Model]
    SignalModel --> Storage
    Storage --> Dashboard[Streamlit Dashboard]
    SignalModel --> Dashboard
    Storage -.future.-> ResearchPlatform[Backtester / ML / LLM reasoning]
```

The system is organized as a **layered pipeline**, not microservices:
ingest → store → compute features → score → observe. Every stage reads
and writes the same relational store; there is no message bus or cache
layer, which is intentional given the 1-minute polling cadence (see §6).

## 3. Components

| Component | Path | Responsibility |
|---|---|---|
| Groww client | `data_platform/groww_client.py` | **Only** file that talks to the Groww SDK. Falls back to simulated random-walk data (MOCK MODE) when `GROWW_API_KEY`/`GROWW_TOTP_SECRET` are unset, so the rest of the stack needs zero external deps/credentials to run. The recorder loads its private server files into the process environment. Local settings ignore broker keys in `.env` and retain the optional macOS Keychain fallback. See [broker credentials](OPERATIONS.md#broker-credentials). On subscription plans that exclude Groww's Live Data/Backtesting APIs, `get_quote`/`get_historical_candles`/`get_expiries`/`get_option_chain` raise `GrowwAPIException: Access forbidden for this request`; `get_historical_candles` catches this (when `allow_feed_fallback=True`, the default) and substitutes a single live tick via the still-permitted `GrowwFeed` websocket (`get_live_index_value()`) — see the Ingestors row below for how the bulk backfill job instead switches to Yahoo Finance. |
| Global markets client | `data_platform/global_markets_client.py` | **Only** file that talks to `yfinance`/Yahoo Finance. Fetches India VIX, US VIX, and the S&P 500's overnight session change — no API key required. Falls back to simulated values (MOCK MODE) if `yfinance` isn't installed, and per-call on any live-fetch exception (network hiccup, rate limit), so a transient failure here never blocks an ingestion cycle. Also provides `get_index_historical_candles()` (NIFTY/BANKNIFTY only) used by `historical_backfill.py` as a real-OHLCV fallback when Groww's Backtesting API is forbidden for the account's plan — subject to Yahoo's own (shorter, silently-enforced) lookback limits per interval, unlike Groww's explicit day caps. |
| News sentiment client | `data_platform/sentiment_client.py` | **Only** file that talks to news providers. MarketAux is primary when `MARKETAUX_API_TOKEN` is configured: its pre-calculated entity scores are relevance- and recency-weighted into `[-1, 1]`, with similar stories grouped by the provider. The free-plan-compatible default returns three articles and persisted snapshots are reused for 10 minutes. Google News RSS plus local VADER title scoring remains the no-key/outage fallback. Article titles, publishers, links, publication times, provider scores, and entity counts remain available for audit. |
| Ingestors | `data_platform/ingestors/` | `market_data.py` — recent 1-min candles. `option_chain.py` — per-strike snapshot → PCR/OI/max-pain/IV aggregates. `historical_backfill.py` — bulk historical load, chunked to Groww's per-request day caps; calls `get_historical_candles(..., allow_feed_fallback=False)` so a forbidden error propagates instead of returning single-tick candles, and on that error switches the rest of the run to `GlobalMarketsClient.get_index_historical_candles()` (tried once per symbol, not retried every chunk). `global_markets.py` — India VIX/US VIX/S&P 500 snapshot, run once per cycle. `sentiment.py` — per-symbol news aggregate plus auditable headline snapshot. |
| Feature pipeline | `data_platform/features/` | `technical.py` (causal/no-lookahead indicators, enforced by tests), `options.py` (options-derived features), `pipeline.py` — `compute_feature_vector()`, the **single function** both live ingestion and the future backtester call, so features can never drift between live and backtest code paths. |
| Storage | `data_platform/storage/` | `models.py` — SQLAlchemy models (see §4). `db.py` — engine/session factory; swapping `DATABASE_URL` moves between SQLite (local) and Postgres/TimescaleDB/Cloud SQL with no code changes. |
| Scheduler | `data_platform/scheduler/run_ingestion.py` | Entrypoint invoked once per cycle. Stateless "invoke → exit" shape (`run_once()`) so it maps cleanly onto both a cron/VM loop (`--loop`) and a Cloud Run Job triggered by Cloud Scheduler. Guards against running outside market hours (`is_market_hours()`), overridable with `--force`. `run_source()` exposes independently safe global-market, sentiment, market-data, and options triggers while preserving `IngestionRun` observability. |
| Signal model | `research/` | `indicators.py` — extensible registry (`register_indicator()`) of `FeatureVector -> float\|None` extractors. `signal_model.py` — `SignalModel.load(session, symbol).score(fv)` combines every registered indicator into one bounded composite score in `[-1, 1]` plus a per-indicator contribution breakdown, using tuned weights (or equal-weight fallback if untrained). `tuning.py` — `retrain_weights()` fits ridge regression of realized forward return vs. standardized indicators, appends an immutable `ModelWeightSnapshot`. |
| Dashboard | `dashboard/app.py` | Streamlit UI with guided interpretation, raw charts, dedicated ingestion health/history and selective source controls, plus source-lineage information. Shows UTC-correct candle/signal freshness separately, applies a stale-data confidence penalty without discarding the directional paper-trading bias, and exposes full-cycle ingestion and model retraining. |
| Config | `config/settings.py` | Single `Settings` (pydantic-settings) object loaded from env/`.env`. Every tunable lives here so the same code runs unchanged across local/Docker/GCP — only environment variables differ. |
| Scripts | `scripts/` | `backfill.py` (historical data CLI), `retrain_model.py` (signal-model retrain CLI). |

## 4. Data model

SQLAlchemy tables (`data_platform/storage/models.py`) are keyed by the
appropriate timestamp/symbol identity:

| Table | Key columns | Purpose |
|---|---|---|
| `Candle` | `ts, symbol, interval_minutes` (unique) | Raw OHLCV — immutable ground truth. |
| `OptionChainSnapshot` | `ts, symbol, expiry, strike, option_type` | Per-strike option chain snapshot (LTP, OI, volume, IV). |
| `GlobalMarketSnapshot` | `ts, indicator` (unique) | Generic key/value raw global-market values (India VIX, US VIX, S&P 500 change, etc.) — new indicators can be added without a schema migration; only ones wired into `FeatureVector` flow into the signal model. |
| `SentimentSnapshot` | `ts, symbol, source` (unique) | Aggregate news score/counts plus the scored source headlines, links, and publication timestamps used to produce it. |
| `FeatureVector` | `ts, symbol, feature_version` (unique) | One computed row per new candle: technicals + options aggregates + global-market context + aligned `news_sentiment` and `news_volume`. Consumed directly by `research/`. |
| `ModelWeightSnapshot` | `symbol, created_at` | Append-only fitted signal-model weights (ridge regression coefficients, per-indicator mean/std for standardization, horizon, sample count, train score). Never overwritten — keeps tuning history auditable. |
| `IngestionRun` | `source, started_at` | Observability: success/failure + message per ingestion step per cycle. |

### Anti-look-ahead-bias design (built in, not bolted on)
- `technical.py` indicator functions are **causal**: value at row *i*
  never depends on rows after *i*. Enforced by
  `tests/test_technical_features.py` (appending future rows must not
  change a past indicator value).
- `FeatureVector.feature_version` + `ingested_at` (distinct from event
  time `ts`) let later backtests detect exactly which feature logic
  produced a row, so versions are never silently mixed.
- `compute_feature_vector()` is the one code path used by both live
  ingestion and the future backtester.

## 5. Data flow (one ingestion cycle)

```mermaid
sequenceDiagram
    participant Sched as Scheduler (run_once)
    participant Groww as GrowwClient
    participant Yahoo as GlobalMarketsClient
    participant News as MarketAux / RSS fallback
    participant DB as Storage
    participant Feat as Feature Pipeline
    participant Model as SignalModel

    Sched->>Yahoo: get_snapshot() (India VIX, US VIX, S&P 500 change)
    Yahoo-->>DB: write GlobalMarketSnapshot rows (once per cycle, shared)
    loop per configured symbol
      Sched->>News: fetch/reuse recent pre-calculated entity sentiment
      News-->>DB: write SentimentSnapshot with article audit trail
        Sched->>Groww: get recent candles
        Groww-->>DB: upsert Candle rows
        Sched->>Groww: get option chain (nearest expiry)
        Groww-->>DB: upsert OptionChainSnapshot rows + derive pcr/max_pain/atm_iv
        Sched->>Feat: compute_feature_vector(..., news_sentiment, news_volume)
        Feat->>DB: read recent Candles (ts <= now only)
        Feat-->>DB: write FeatureVector only when a new candle arrived
        Sched->>DB: record IngestionRun status (SUCCESS/SKIPPED/FAILED)
    end
    Note over Model: Dashboard/CLI loads latest FeatureVector + SignalModel.load() on demand
```

Each step is wrapped individually (`_record_run`) so a failure in, say,
the option-chain fetch doesn't prevent candle ingestion or feature
computation from being attempted/recorded separately.

## 6. Key design decisions

- **Polling, not streaming.** Prediction horizon (1–2h) and cadence
  (1–5 min) don't justify Kafka/websocket infrastructure. A scheduled
  poller invoked once a minute during market hours is the right amount
  of infrastructure; Groww's `GrowwFeed` websocket exists but is
  deliberately unused here.
- **One relational store, no cache/queue layer.** Every component reads
  and writes the same DB; simplicity over premature scaling.
- **Stateless ingestion entrypoint.** `run_once()` does one cycle and
  returns/exits — same function works under a `--loop` sleep-60s wrapper
  locally or a Cloud Run Job triggered by Cloud Scheduler, with no
  persisted in-process token/session state (Groww's access token expires
  daily anyway, so a new session per process is natural, not a workaround).
- **Config centralization.** `config/settings.py` is the only place
  reading env vars — swapping `DATABASE_URL` is the entire diff between
  local SQLite and Cloud SQL/TimescaleDB.
- **Mock-mode-first development.** `GrowwClient` simulates data with zero
  credentials so the full pipeline (ingest → features → dashboard) is
  runnable and testable without any external account.
- **Append-only model weights.** `ModelWeightSnapshot` rows are never
  updated in place — auditability of how tuning drifts over time matters
  more than storage cost at this scale.
- **News sentiment is causal and auditable.** Only articles already published
  at fetch time are accepted. Current sentiment is attached only
  when a new candle arrives, never retroactively to an old candle. Raw
  scored article metadata and provider identity are retained in
  `SentimentSnapshot`. A material change from local title scoring to
  MarketAux article/entity scores starts feature schema `v3`.

## 7. Deployment

### Path A — single VM (current recommendation, ~free–$15/mo)
```
Compute Engine e2-small
├── Postgres/TimescaleDB (container)
├── cron: run_ingestion every 1 min, market hours only
└── systemd: streamlit run dashboard/app.py
```
Plus Secret Manager (Groww credentials) and Cloud Monitoring/Logging
(free at this scale). See `infra/docker-compose.yml`,
`infra/Dockerfile.ingestor`, `infra/Dockerfile.dashboard`.

### Path B — scalable (future, once outgrowing Path A)
```mermaid
flowchart TB
    Scheduler[Cloud Scheduler] --> Job[Cloud Run Job: ingestor]
    Job --> GCS[(GCS raw JSON archive)]
    Job --> SQL[(Cloud SQL Postgres)]
    Job --> BQ[(BigQuery feature store)]
    Secrets[Secret Manager] --> Job
    BQ --> Notebook[Vertex AI Workbench]
    SQL --> Dashboard[Cloud Run: Streamlit]
    BQ --> Dashboard
```
Migrate incrementally: GCS raw archiving first (cheap insurance for
reprocessing if feature logic changes), then BigQuery once ablation
queries get slow on Postgres, then Cloud Run Jobs once the ingestor
needs to leave a personal machine/VM permanently. Full service-by-service
rationale lives in the [research notes](RESEARCH.md#deploying-to-gcp).

## 8. Roadmap / phase status

| Phase | Status | Scope |
|---|---|---|
| 0 | ✅ Done | Data platform + monitoring dashboard (mock or live Groww data). |
| 1 | 🚧 In progress | Weighted signal model (`research/`, §3–4 above) + rule-based strategy engine + event-driven backtester with transaction costs/slippage; first hypothesis tests (e.g. PCR+RSI vs RSI alone). |
| 2 | Not started | ML layer: XGBoost/LightGBM, purged walk-forward CV, triple-barrier labeling, SHAP ablations. |
| 3 | 🚧 Partially started | MarketAux pre-calculated entity sentiment with RSS/VADER fallback, India VIX, US VIX, and S&P 500 change are implemented. GIFT Nifty, US futures, source-quality weighting, and owned finance-specific language models remain. |
| 4 | Not started | LLM reasoning layer — structured features in, explanation out; never raw data to the LLM. |
| 5 | Not started | Live paper-trading engine, daily evaluation reports. |
| 6 | Not started | Production hardening: data-quality monitoring, retraining pipeline, drift detection, ops dashboard. |

## 9. Testing strategy

- `tests/test_technical_features.py` — enforces causality of technical
  indicators (no look-ahead).
- `tests/test_options_features.py` — options-derived feature correctness.
- `tests/test_signal_model.py` — signal model scoring/weight-loading
  behavior, including the untrained equal-weight fallback path.
- `tests/test_sentiment.py` — RSS recency filtering, headline scoring,
  and sentiment-to-feature wiring without external network calls.
- Run via `pytest` from repo root; no external services required (mock
  mode covers Groww, SQLite covers storage).
