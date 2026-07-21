# Project Status

Living tracker for what's done, what's next, what's blocked, and the
alternatives under consideration. Update this file whenever a task
completes, a blocker appears/resolves, or priorities shift — treat it as
the source of truth for "where are we" rather than re-deriving it from chat
history. See [README.md](../README.md) for setup/usage and
[ARCHITECTURE.md](./ARCHITECTURE.md) for design rationale.

_Last updated: 2026-07-20_

See also: [ARCHITECTURE.md](./ARCHITECTURE.md) (component design) and
[LOW_LEVEL_DESIGN.md](./LOW_LEVEL_DESIGN.md) (per-function reference +
data-flow diagrams).

## Current status

### Phase 0 — Data platform + dashboard: ✅ Done
- `GrowwClient` (single touchpoint for the Groww SDK) with MOCK MODE
  fallback when credentials are absent.
- Ingestors: `market_data.py` (live 1-min candles), `option_chain.py`
  (PCR/max pain/ATM IV), `historical_backfill.py` (bulk backfill),
  `global_markets.py` (India VIX/US VIX/S&P 500 via yfinance).
- Storage: SQLAlchemy models, SQLite by default (Postgres/TimescaleDB
  swap-in via `DATABASE_URL`).
- Streamlit monitoring dashboard (`dashboard/app.py`) with Guided View, Raw
  Data, Ingestion Health, and Information tabs; full-cycle and selective
  source triggers; separate UTC-correct candle/signal freshness; auditable
  run history; and stale-data confidence penalties that preserve a labeled
  paper-trading bias when conviction remains sufficient.
- Full pytest suite passing (41 tests as of 2026-07-21).

### Phase 1 — Weighted signal model: 🚧 In progress
- `research/indicators.py` (extensible registry), `research/signal_model.py`
  (`SignalModel.load(session, symbol).score(fv)`), `research/tuning.py`
  (`retrain_weights()`, ridge regression, needs ≥30 labeled samples).
- Dashboard has a "Retrain weights now" button + composite score display.
- Not yet built: rule-based strategy engine, event-driven backtester with
  transaction costs/slippage, first hypothesis tests.

### Phase 3 — Global markets + sentiment: 🚧 Partially started
- India VIX / US VIX / S&P 500 change wired into `FeatureVector` via
  `GlobalMarketsClient` (yfinance).
- MarketAux pre-calculated article/entity scores are the primary sentiment
  source when its API token is configured; Google News RSS + local VADER title
  scoring remains the no-key/outage fallback. Provider results are persisted
  in auditable per-symbol `SentimentSnapshot` rows and reused for 10 minutes
  to stay within the free plan's 100-request daily allowance. Recency-weighted
  `news_sentiment` and `news_volume` flow into feature version `v3`; current
  sentiment is never attached to an old candle when market data does not
  advance.
- Still pending: GIFT Nifty, US futures, source-quality weighting, and the
  tabled Athena-owned GCP NLP sentiment model evaluation.

### Groww data-source access — resolved for candles, blocked for options
- Root cause (confirmed by user): current Groww subscription is "Access to
  Groww Cloud and all APIs except Live Data and Backtesting APIs." This
  makes `get_quote`, `get_historical_candles`, `get_expiries`,
  `get_option_chain` raise `GrowwAPIException: Access forbidden for this
  request` — expected per-plan behavior, not a bug.
- **Live candles**: fixed. `GrowwClient.get_historical_candles()` catches
  the forbidden error and falls back to a single live tick via the
  `GrowwFeed` websocket (`get_live_index_value()`, still permitted on this
  plan). Verified end-to-end with a live ingestion cycle (real NIFTY/
  BANKNIFTY values written to `Candle` table).
- **Historical backfill**: fixed. `historical_backfill.py` calls Groww with
  `allow_feed_fallback=False`; on the forbidden error it switches to
  `GlobalMarketsClient.get_index_historical_candles()` (yfinance, NIFTY/
  BANKNIFTY only), tried once per symbol rather than retried every chunk.
  Trade-off: real OHLCV, but Yahoo's own (shorter, silently-enforced)
  per-interval lookback limits apply instead of Groww's explicit day caps.
- **Options chain (PCR / max pain / ATM IV)**: ❌ still blocked. No
  Feed/websocket equivalent exists for options data on this plan, and no
  fallback has been implemented yet. See Blockers below.

## Remaining work / next up

- [ ] Live smoke-test the yfinance historical-backfill fallback against a
      real forbidden-Groww response (unit tests with mocked clients pass;
      not yet run against the live account).
- [ ] Decide on and implement an options-chain data source (see
      Alternatives below) — currently the only fully-blocked data gap.
- [ ] Phase 1: rule-based strategy engine + event-driven backtester.
- [ ] Phase 2: ML layer (XGBoost/LightGBM, purged walk-forward CV,
      triple-barrier labeling, SHAP ablations) — not started.
- [ ] Phase 3 remainder: GIFT Nifty, US futures, sentiment source-quality
  weighting, and the tabled Athena-owned GCP NLP model.
- [ ] Phase 4 (LLM reasoning layer), Phase 5 (paper-trading engine),
      Phase 6 (production hardening) — not started.

## Blockers

| Blocker | Impact | Status |
|---|---|---|
| Groww subscription plan excludes options-chain data (no REST, no Feed equivalent) | No PCR / max pain / ATM IV features can be computed from Groww on this plan | Open — user is evaluating a different broker API to fill this gap specifically (see Alternatives) |

## Alternatives under consideration

### Options-chain data source (the open blocker)
- **NSE India public endpoint** (`nseindia.com` unofficial JSON API) —
  previously the tentatively-selected option; free, no auth, but
  unofficial/rate-limited/fragile (session-cookie scraping, ToS risk for
  automated polling).
- **A different broker's API** — user evaluated INDmoney/INDstocks
  (`api-docs.indstocks.com`) on 2026-07-16 but reverted the integration
  (its `/option-chain`/`/option-chain-symbols`/`/greeks` endpoints are
  documented "Coming Soon" upstream — would not have solved this blocker
  anyway — and its access-token auth kept failing in practice). Other
  candidates not yet narrowed down; examples raised in discussion: Upstox,
  Angel One, Fyers, Dhan. Once a broker is chosen, plan is to wire it in as
  a second single-touchpoint client (same pattern as `GrowwClient`/
  `GlobalMarketsClient`) — this would also require updating
  `docs/ARCHITECTURE.md`'s current non-goal statement ("Groww is the sole
  broker/market-data integration").
- **Decision status**: not finalized. Do not implement either path until
  the user names a specific broker/source to proceed with.

### Historical backfill (resolved, noting alternatives for completeness)
- Considered: retrying Groww indefinitely (rejected — guaranteed to keep
  failing on this plan), waiting for a plan upgrade (no timeline), yfinance
  (chosen — free, real OHLCV, shorter lookback window than Groww offers on
  unrestricted plans).
