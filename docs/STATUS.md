# Project Status

**26 December 2026 | Deployed, paper worker paused.** The recorder is in
standby for 28 December at 09:15 IST. The dashboard and worker passed
health checks. No closed forward trades or validated returns yet.

| Workstream | Verified | Still open |
|---|---|---|
| A: readiness | 251 regular 2027 sessions, automated checks while paused, scheduled backups and three restore tests | Live quote units, timestamps, liquidity, coverage and real-session replay |
| B: intelligence | Signal explanations, trade analytics, dashboard alerts and post-close summaries deployed | Observe first real report; external notifications not configured |
| C: research | Research Lab, two strategies, isolated experiments and JSON export | First real recording and replay reconciliation |
| D: operations | Cloudflare Access sign-in confirmed | Phone acceptance, recovery drills and resource checks; CI/CD deferred |

**Next market session:** keep entries paused. Verify the index and one
near-ATM call/put pair against the broker, then replay the recorded session
twice and reconcile it with the report. Passing feed checks does not start
the worker. See the [task checklist](DELIVERY_PLAN.md).

Living tracker for what's done, what's next, what's blocked, and the
alternatives under consideration. Update this file whenever a task
completes, a blocker appears/resolves, or priorities shift — treat it as
the source of truth for "where are we" rather than re-deriving it from chat
history. See [README.md](../README.md) for setup/usage and
[ARCHITECTURE.md](./ARCHITECTURE.md) for design rationale.

## Research Lab — 26 December 2026

Open [Research Lab](https://athena.s7labs.dev/#lab) and run the synthetic
demo or select a range of completed Groww recordings. Only dates with real
index observations are listed; absent dates are not included in totals.
No historical Groww API subscription or broker credentials are used by the Lab.
This is a replay of stored observations, not an index-return approximation.

Each session starts two fresh in-memory ledgers with ₹1,00,000 each.
Weighted v1 uses point-in-time model snapshots (or default weights); EMA
20/50 v1 takes the sign of the difference, waiting on ties. The score
threshold applies to the weighted model. Hold time, spread and stop apply
to both. The Lab samples every three seconds rather than reproducing the
worker's actual clock. Use the validation report for exact-clock comparison.
Net is the sum of closed trades after fees, not compounded portfolio growth.
Drawdown uses available marks and is reported as the worst individual day.
Zero eligible minutes or an unresolved position withholds aggregate net.
JSON exports use paise for monetary values and UTC timestamps.

83 tests passed locally, including synthetic repeatability, account isolation,
index-only data, invalid parameters, authentication and concurrent runs.
The synthetic demo is not performance evidence.

## Replay parity and post-close validation — 26 December 2026

Deployed the shared worker/replay input and entry checks and a separate
post-close validator. Both containers passed health checks; worker confirmed
paused before and after. The worker stores its cycle timestamps, decisions,
index, score, readiness checks and a depth fingerprint in paper_observations.
The validator replays twice on those timestamps with isolated in-memory ledgers.
It compares the market inputs, not hypothetical P&L against a paused account.
Missing worker samples trigger a labelled nominal-clock replay, not a match.

80 local tests passed. A separate synthetic full day reproduced the same
digest twice (7,500 cycles, 7,499 ready, 325 scored and ready minutes).
The first tick alone cannot establish cadence. This is not market evidence.

After close + 2 minutes, check the home server under
`~/athena-postgres/worker/reports/YYYY-MM-DD.json`. Allow time for both runs.
Review worker gaps, failed checks, coverage_matches, differences,
deterministic, unresolved and the forward summary. A gap can indicate a
missing worker cycle even when the recorded checks all agree. Investigate
differences including late commits. Verify prices, size units, timestamps and
contract terms separately with Groww. No report enables entries.
To recompute without overwriting the saved file, from the server worker
directory run `docker compose exec -T validation python -B -m paper.validation --day YYYY-MM-DD`.

## Phase A/B — 2026-12-26

77 tests passed. Calendar extended per NSE/FAOP/78112; no special session
assumed for October 29. Paused monitoring checks index cadence and paired
depth, records outage episodes and emits post-close summaries. The dashboard
shows indicator contributions and closed-trade analytics. Still pending:
validate real quote units, compare first real replay with forward observations,
and observe the first automatic report. No simulated results count as performance.

## M5 authentication — 2026-12-26

Owner confirmed successful Cloudflare Access sign-in to the deployed dashboard.
The origin loaded the team's signing keys and rejected unsigned requests to
the dashboard, APIs and legacy login. Phone-specific testing remains open.

## M5 evidence — 2026-12-25

Operator login and paper commands deployed. 72 tests pass locally. Over
Tailscale, anonymous access returned 401, authenticated reads worked,
two identical Pause requests produced one acknowledgement, and logout
revoked access. Worker remains paused. Web Start is blocked by the database
until real feed validation. Phone acceptance remains open; Cloudflare sign-in was confirmed December 26.

## M4 evidence — 2026-12-25

Worker deployed paused; PostgreSQL heartbeat verified. 69 local tests passed, including simulated restart with
an open position, duplicate commands, latched stop, failed transaction,
missing exit, session summary and future-tick exclusion. Real-session
operation and failure drills on the server
remain outstanding. Do not infer live feed quality from a worker heartbeat.

## M3 evidence — 2026-12-25

64 tests passed locally, including persisted restart state, duplicate rejection,
loss lockout, missing exits and an end-to-end scripted fixture. The hand-priced
profitable test nets ₹255.26; the unchanged-quote fixture nets −₹101.55.
These are fixtures using per-fill retail NSE charge estimates, not strategy results.
The PostgreSQL nifty-forward account opened with ₹1,00,000 virtual cash.
The private portfolio tab reads a filtered view; no scripted trades were seeded.
Pending: live depth validation and recorded replay.

## M2 evidence — 2026-12-25

Early M5 monitor deployed on loopback and Tailscale port 3100. Browser
verified session selection, database reads and the recorder heartbeat.
No market samples yet. Owner verified Cloudflare Tunnel routing.
Cloudflare Access policy verification remains pending. No orders or mutation endpoints.

Home server: athena_market migrated to 0001 (10 application tables).
ORM insert/read/rollback and Alembic drift check passed. Initial compressed
backups of market, paper and research restored in scratch databases.
Daily 22:00 IST same-host backups configured with 30-day retention.
Scheduled dumps confirmed Dec 25 at 16:30 UTC for all three databases.
Fresh Dec 26 backups restored into scratch databases. The initial host permission failure
left an empty restore_test_athena_market_* database; subsequent tests used
container-side reads and removed their temporary databases.

52 tests passed locally. A synthetic 375-minute session replayed identically;
the injected missing put blocked eligibility. The CLI rejected Christmas
and reported zero paired minutes on an empty database. See the
[recorder instructions](../README.md#m2-record-and-replay-nifty-depth).
Home-server recorder deployed in standby. Verified PostgreSQL reads, Groww
login and NIFTY CE/PE discovery with mock mode disabled. First allowed
session: Dec 28, 09:15 IST. M2.2 remains open for actual quote capture,
price units, timestamp freshness and repeat replay of a full session.
The calendar now covers regular sessions through December 2027. No live P&L.

## M1 evidence — 2026-12-25

- **1.1 passed.** Windows Python 3.12.14, [dependency snapshot](../requirements-windows-py312.lock).
  Reproduce with Python 3.12: `python -m venv .venv`, then
  `.venv/Scripts/python.exe -m pip install -r requirements-windows-py312.lock`
  and `.venv/Scripts/python.exe -m pytest -q`. Pip check passed.
  Initially 40 passed, one failure: sentiment test assumed a configured token.
  Tested both token states without changing runtime behaviour. **43 passed**,
  including a NIFTY cycle using in-memory SQLite, simulated market inputs
  and stubbed sentiment. This is not evidence of live broker access.
- **1.2 partial.** Direct Yahoo fallback client: 1,500 NIFTY minute bars,
  Dec 21–24, first 03:45 UTC, last 09:59 UTC (09:15–15:29 IST).
  Zero duplicate timestamps or within-day minute gaps. Not a test of a
  real Groww denial or of individual candle accuracy.
- **1.2/1.3 broker checks, after hours.** Groww TOTP authentication and
  instrument discovery succeeded. REST returned forbidden for NIFTY quotes,
  historical candles (feed fallback disabled), expiries, chain and both
  individual 29 Dec 2026 NIFTY 25,000 options (lot 65, tick ₹0.05).
  GrowwFeed depth subscriptions returned without error but both values
  were empty after four seconds. Retest current near-ATM contracts during
  market hours for fresh timestamps, bid/ask and sizes before selecting a
  provider. Empty after-hours data does not establish a feed restriction.
- **1.4 provisional alternatives.** [Upstox full quotes](https://upstox.com/developer/api-documentation/get-full-market-quote/)
  supports 500 instruments per request; [Kite quotes](https://kite.trade/docs/connect/v3/market-quotes/)
  include depth and an instrument master; [Kite Connect](https://zerodha.com/products/api/)
  lists ₹500/month for streaming and historical data. Confirm account costs,
  NIFTY coverage, rate limits, historical depth and recording rights before selection.
  No provider change yet. M2 can begin with labelled fixtures only.

See also: [ARCHITECTURE.md](./ARCHITECTURE.md) (component design) and
[LOW_LEVEL_DESIGN.md](./LOW_LEVEL_DESIGN.md) (per-function reference +
data-flow diagrams).

## Historical research baseline (predates milestones M1-M8)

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

## Remaining research backlog

- Test the automatic fallback from a denied Groww request to Yahoo in one run.
- Confirm live depth before choosing an alternative provider. Individual quotes
  are distinct from full-chain access for PCR, max pain and implied volatility.
- Later research: walk-forward ML evaluation, additional market and sentiment
  sources, feature ablation and optional LLM explanations.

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
