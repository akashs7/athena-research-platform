# Athena Research Platform

Athena researches whether technical, options-chain and sentiment signals
predict market moves over the next 1–2 hours. Orders are simulated only.

## Paper trading and research

- **Market:** NIFTY intraday long calls and puts only. BANKNIFTY comes later.
- **Account:** ₹1,00,000 virtual starting capital. Do not submit broker orders.
- **Hosting:** run the bot as an independent service on a home server, not
  inside a browser session. Use a private web app to monitor performance,
  inspect decisions, and start, pause or stop the bot.
- **Web access:** route `https://athena.s7labs.dev` through Cloudflare Tunnel
  to the web app's private HTTP listener. Protect the hostname with Cloudflare
  Access before publishing the route. Serve the UI and API under the same
  hostname; keep the worker and database private. No router port forwarding
  is needed. This inbound tunnel does not provide a static outbound broker IP.
- **Evaluation:** record contract quotes, simulated fills, costs, exits and
  drawdown. If real option quotes are missing or stale, skip the entry;
  never count mock data or index returns as option performance.
- **Future live trading:** separate from the paper release. Require manual
  approval for each order initially. Restricted automation comes later,
  only after evaluation and explicit capital, quantity and loss limits.

The private FastAPI dashboard includes a market monitor, paper portfolio
and [Research Lab](https://athena.s7labs.dev/#lab). Choose **Synthetic demo**
to test the comparison without market data, or **Recorded NIFTY** to replay
completed sessions from the recorder. Each experiment compares the weighted
signal with an EMA baseline using separate virtual accounts. The demo is
not evidence of trading performance. Streamlit remains available for diagnostics.

See [docs/STATUS.md](docs/STATUS.md) for a living tracker of current
status, remaining work, blockers, and alternatives under consideration.
See [docs/LOW_LEVEL_DESIGN.md](docs/LOW_LEVEL_DESIGN.md) for a function-level
reference of every module plus end-to-end data-flow diagrams.

## Architecture

> Full design doc (data model, data flow, deployment topology, decisions):
> [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

```mermaid
flowchart LR
    Groww[Groww Trading API] --> Ingestors
    subgraph DataPlatform [Data Platform]
        Ingestors --> Storage[(SQLite / Postgres / TimescaleDB)]
        Storage --> FeaturePipeline[Feature Pipeline]
        FeaturePipeline --> Storage
    end
    Storage --> Dashboard[Streamlit Dashboard]
    Storage -.future.-> ResearchPlatform[Research Platform: backtests, ML, LLM]
```

* **`data_platform/groww_client.py`** — the only file that talks to Groww.
  Falls back to simulated data (MOCK MODE) if `GROWW_API_KEY` /
  `GROWW_TOTP_SECRET` aren't set, so everything else is runnable with zero
  external dependencies.
* **`data_platform/global_markets_client.py`** — the only file that talks to
  Yahoo Finance (via `yfinance`): India VIX, US VIX, S&P 500 overnight change.
  No API key required; falls back to simulated values (MOCK MODE) if
  `yfinance` isn't installed or a live fetch fails.
* **`data_platform/sentiment_client.py`** — the only file that fetches news
  sentiment. Uses MarketAux's pre-calculated article/entity scores when
  `MARKETAUX_API_TOKEN` is configured, with Google News RSS + local VADER
  title scoring as a no-key fallback. Preserves scored article metadata for
  audit and reuses API snapshots for 10 minutes to respect free-tier quotas.
* **`data_platform/ingestors/`** — `market_data.py` (1-min candles),
  `option_chain.py` (PCR/OI/max pain/IV), `global_markets.py` (India
  VIX/US VIX/S&P 500 change, once per cycle), `historical_backfill.py` (bulk
  historical load; falls back to yfinance for symbols/intervals Groww's
  plan forbids, chunked per Groww's per-request limits).
* **`data_platform/features/`** — causal (no look-ahead) technical,
  options, global-market, and news-sentiment features. `pipeline.py` assembles one
  `FeatureVector` row per symbol per cycle — the single function that both
  live ingestion and (later) backtesting will call, so features are computed
  identically in both contexts.
* **`data_platform/storage/`** — SQLAlchemy models + engine. Works against
  SQLite (local, zero setup) or Postgres/TimescaleDB/Cloud SQL by changing
  `DATABASE_URL`.
* **`data_platform/scheduler/run_ingestion.py`** — the entrypoint invoked
  once per cycle (every 1 min during market hours) by a scheduler.
* **`dashboard/app.py`** — Streamlit monitoring dashboard with guided,
  raw-data, ingestion-health, and source-lineage views. Supports full-cycle
  ingestion, independently triggered external sources, and model retraining.
* **`research/`** — the weighted signal model: `indicators.py` is an
  extensible registry of technical/options/global-market indicators,
  `signal_model.py` combines them into one bounded composite score using
  tuned weights, and `tuning.py` fits those weights (ridge regression)
  against realized forward returns from live/backfilled data. See
  [Signal model](#signal-model) below.

## Quickstart (local, mock data)

```bash
cd athena-research-platform
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # leave GROWW_* blank to run in mock mode

# Generate a few cycles of simulated data
python -m data_platform.scheduler.run_ingestion --force
python -m data_platform.scheduler.run_ingestion --force   # run a couple times to build history

# Launch the dashboard
streamlit run dashboard/app.py
```

Run tests:

```bash
pytest
```

## M3: offline paper replay

Run `python -m scripts.paper_replay --account demo-001` from the repository
root. This uses synthetic quotes and a **scripted** +0.8 signal after warmup,
not a prediction. A round trip at unchanged quotes loses ₹101.55 including
spread, slippage and illustrative charges. Each replay needs a fresh account.
Use `--day 2026-12-28` only with actual observations for that date in
DATABASE_URL. Recorded runs use the model, never the scripted signal.

The separate ledger defaults to data/paper.db. Set PAPER_DATABASE_URL in
the process environment to target a dedicated paper database. The single
writer stores decisions and resulting balances in paper_events; all money
is integer paise. No broker API or order credentials are needed for replay.

Baseline nifty-long-v1.1 considers a call at scores ≥0.60 and a put at ≤−0.60,
nearest strike within the nearest paired expiry, spread ≤₹1. It limits the
₹1,00,000 account to one lot, one position, ₹10,000 deployed, three entries
and two consecutive losses per session. ₹250 position and ₹500 daily loss
triggers are not guaranteed caps. Stop entering ten minutes before close;
request exit after 90 minutes or five minutes before close, whichever comes
first. Orders wait at least one second for new depth; buys expire after
30 seconds. Use one adverse tick per fill and estimate standard retail
[Groww NSE options charges](https://groww.in/pricing/futures-and-options)
for sessions from April 2026: ₹20 brokerage, exchange, SEBI, IPFT, GST,
buy stamp duty and sell STT. Round each component to paise per fill.
Contract-note rounding, exercise and broker force-close fees can differ.
A missing exit stays open
for reconciliation. No live trading or automatic execution is enabled.

## Forward paper worker

After deploying the recorder and portfolio, run `python infra/deploy_worker.py`
from the project root. The worker uses PostgreSQL observations only, with
no Groww credential mounts or broker execution API. The first boot is paused.
Subsequent boots restore the saved mode, positions, pending orders and limits.
The portfolio displays heartbeat freshness and the latest report.

Operator commands run in the home server's ~/athena-postgres/worker directory.
For example: `docker compose exec worker python -B -m paper.worker pause --id review-001`.
Use a unique ID per intent; repeat the identical command and ID to read its
result. Acceptance does not imply an exit filled. Verify cash and exposure.
Pause cancels pending entries but manages exits. Close requests an exit and
pauses. Emergency latches a stop; reset only returns a flat stopped account
to pause. Validate the live feed and calendar before starting. Web Start
requires a verified feed flag on the worker; emergency reset stays server-only.

## Private market monitor

Run `python infra/deploy_monitor.py --web-only` to update the existing
monitor after worker and ledger setup. First setup restarts the recorder to mount
heartbeat support; deploy outside trading hours. The monitor reads three
market tables and a filtered forward-paper view, not broker secrets. It refreshes every 15 seconds.
The recorder heartbeat indicates process activity, not valid quotes.
For Cloudflare-only login, protect the entire athena.s7labs.dev hostname
with a self-hosted Access application and allow only the owner. Every allowed
human identity has paper controls. Set CF_ACCESS_TEAM (team hostname, no scheme)
and CF_ACCESS_AUD (Athena application audience, not SSH) in the monitor
server's Compose .env. Recreate the web container. Signed Access assertions
are checked on each protected request; direct Tailscale and operator-key login
are disabled in this mode. Verify the public login and anonymous API rejection.

Until Access is configured, sign in with the operator key in the ignored data/athena-operator.key
file. Store it privately; only its digest is deployed. Sessions last one hour
and end on logout or web restart. Commands require same-origin requests and
are audited separately from fills. The dashboard cannot reset emergency stops.
Use port 3100 over Tailscale or via host-local loopback. Restrict Tailscale ACLs and protect the entire hostname
with Cloudflare Access before routing the tunnel to http://127.0.0.1:3100.

## Home-server database maintenance

The home-server stack is separate from the development Compose example.
Run `infra/maintain.ps1` from Windows against the existing Athena PostgreSQL
host. It sends only an explicit file list, not the local environment or broker
credentials. The tools container uses the server's application secret and
private Docker network. Revision 0001 targets a fresh athena_market database;
do not apply it blindly over an unversioned schema. Include future revisions
in the deployment archive before upgrading.

The backup container runs at 16:30 UTC (22:00 IST) daily while online.
It writes compressed custom-format dumps of athena_market, athena_research
and athena_paper under ~/athena-postgres/backups and expires dumps after
30 days. These are same-host backups, not protection against disk failure.
Keep role credentials separately; database dumps do not recreate roles.
The deployment checks restoration in temporary databases, never over originals.

## M2: record and replay NIFTY depth

The home-server worker is managed by Docker Compose in
`~/athena-postgres/recorder`. Inspect it there with `docker compose logs
--tail 30 recorder`. Do not start a second recorder against the same DB.
Redeploy from the project root with `python infra/deploy_recorder.py --reuse-secrets`
to retain server credentials. Omitting the flag sends the two local Groww
credentials over SSH. Restart the worker after updating its calendar.

Use a separate DATABASE_URL for real capture, never a development database
with mock-trained weights. From the repo root, using the project environment:

```bash
python -m scripts.nifty_session record 2026-12-28
python -m scripts.nifty_session replay 2026-12-28
```

Start record during the approved session. It requires live Groww credentials,
never submits orders and stops sampling at close. The first run adds three
tables via init_db. Use one recorder per database. It tracks the nearest three
strikes of the nearest expiry and keeps prior subscriptions. Repeat
`--retain SYMBOL` for contracts to restore after restarting.

[Session allowlist](config/sessions.json) covers Dec 28–31, 2026 and 251
regular sessions in 2027 per [NSE/FAOP/78112](https://nsearchives.nseindia.com/content/circulars/FAOP78112.pdf).
October 29 is excluded pending Muhurat hours. Check subsequent circulars
for changes. Times are IST; unlisted dates are blocked.

During each session the worker checks recent index cadence and freshness
and looks for a liquid CE/PE pair within 100 points of spot, even when paused.
Feed checks measure recorded observations, not the transport connection.
They cannot independently confirm price units or activate trading.
The signal panel uses completed sampled bars and displays signed contributions
before tanh, not probabilities. Readiness and signal panels show the worker's
latest check; the date selector controls the historical chart and depth table.

The portfolio aggregates completed forward trades by option side and entry hour.
Missing ratios are undefined, not zero. After close the worker saves a report
including failed-check episodes even for a monitored, paused session. Alerts
appear on the dashboard and in worker logs, not external messaging services.

Replay reports minute checkpoints and counts of fresh paired quotes and
scoreable minutes. Depth older than 10 seconds is rejected. Technical inputs
are sampled index ticks, not exchange candles; 50 consecutive minutes are
required after a gap. Missing model history uses equal weights. Eligibility
is a data check, not an order, fill or performance result.

## Using real Groww data

1. Subscribe to the Trading API from your Groww profile → Trading APIs.
2. Go to https://groww.in/trade-api/api-keys → generate a **TOTP token**
   key (recommended: no daily manual approval needed, unlike the
   API-key-and-secret flow).
3. Put the API key and TOTP secret in `.env`:
   ```
   GROWW_API_KEY=...
   GROWW_TOTP_SECRET=...
   ```

### MarketAux pre-calculated sentiment (recommended)

Create a free API token at https://www.marketaux.com/register. MarketAux
provides the primary article/entity sentiment score; when it is unavailable or
not configured, Athena automatically falls back to Google News RSS + local
VADER title scoring.

On macOS, store the token in Keychain rather than plaintext `.env`:

```bash
security add-generic-password -U -s athena-research-platform -a MARKETAUX_API_TOKEN -w
```

Enter the token at the secure prompt. Athena reads it automatically. The free
plan allows 100 requests/day and three articles/request, so the default
`SENTIMENT_REFRESH_MINUTES=10` reuses recent snapshots and keeps two tracked
symbols within the daily allowance. See `.env.example` for optional article
limit and publisher-domain settings.

4. Backfill history (chunked automatically per Groww's per-request limits;
   full history is available back to 2020):
   ```bash
   python scripts/backfill.py --interval 1          # 1-min candles
   python scripts/backfill.py --interval 15 --days 400
   ```
5. Run `run_ingestion` on a schedule (every minute, market hours only —
   `is_market_hours()` already guards this):
   ```bash
   python -m data_platform.scheduler.run_ingestion --loop
   ```

**Important limitation to plan around:** Groww cheerfully serves years of
*1-minute* history, but only in request-sized chunks (30 days per request for
1-5 min intervals, 90 days for 10-30 min, 180 days for 60min+). That's a
`get_historical_candles` page-through, already handled by
`historical_backfill.py` — just be aware a full 1-min backfill since 2020 is
~65 requests and will take a few minutes due to rate limits (Non-Trading
tier: 20 req/s, 500 req/min).

**Subscription-tier gating (Backtesting/Live Data APIs):** on plans that
exclude Groww's Live Data/Backtesting APIs, `get_historical_candles` (and
`get_quote`) raise `GrowwAPIException: Access forbidden for this request`.
The live per-minute ingestor (`market_data.py`) transparently falls back to
a single live tick via the `GrowwFeed` websocket (still allowed on all
plans) so live ingestion keeps working. `historical_backfill.py` instead
falls back to Yahoo Finance (`GlobalMarketsClient.get_index_historical_candles`,
NIFTY/BANKNIFTY only) for real OHLCV history, once Groww returns the
forbidden error for the first chunk — subject to Yahoo's own (shorter,
silently-enforced) lookback limits per interval, so a full backfill on this
tier will be much shorter than the ~2020-present Groww offers on unrestricted
plans.

## Avoiding look-ahead bias (built in, not bolted on)

* `data_platform/features/technical.py` functions are **causal**: value at
  row *i* never depends on rows after *i*. `tests/test_technical_features.py`
  enforces this — appending future rows must not change a past indicator
  value.
* `FeatureVector.feature_version` + `ingested_at` (distinct from the event
  time `ts`) are stored on every row, so later backtests can detect which
  exact feature logic produced a row and never mix versions silently.
* The same `compute_feature_vector()` function will be used by both live
  ingestion and the (future) backtester — one code path, not two
  reimplementations that can drift apart.

## Signal model

`research/` combines every indicator into one bounded composite score in
`[-1, 1]` (positive = bullish, negative = bearish), with **weights fit from
data, not hand-picked**:

* **`research/indicators.py`** — an extensible registry. To add a new
  indicator/feature later, write an extractor function
  (`FeatureVector -> float | None`) and call `register_indicator(...)` once;
  the next retrain automatically fits it a weight, no other code changes.
* **`research/signal_model.py`** — `SignalModel.load(session, symbol)` loads
  the latest tuned weights (or an equal-weight fallback if the symbol hasn't
  been retrained yet) and `.score(feature_vector)` produces the composite
  score plus a per-indicator contribution breakdown for explainability.
* **`research/tuning.py`** — `retrain_weights(...)` fits a ridge regression
  of realized forward return (default horizon 90 min) against standardized
  indicator values over a rolling lookback window, and stores the result as
  a new, append-only `ModelWeightSnapshot` row — so tuning history stays
  auditable and old weights are never lost.

Retrain on demand from the CLI:

```bash
python scripts/retrain_model.py                              # all configured symbols
python scripts/retrain_model.py --symbols NIFTY --horizon-minutes 60 --lookback-days 14
```

or from the dashboard's "Retrain weights now" button once enough live
feature-vector history has accumulated (at least 30 labeled samples). This is
a **periodic batch retrain**, not continuous online learning — re-run it as
often as you like (e.g. nightly) as more live data comes in.

## Roadmap

Follow the [delivery plan and task checklist](docs/DELIVERY_PLAN.md) for
the home-server paper bot. Start with quote access and historical replay,
then build the simulator, worker, private web app and deployment. Evaluate
forward results before considering any live release.

### Research workstreams (legacy phase numbers, not delivery order)

1. **Phase 0 (this repo)** — data platform + monitoring dashboard, mock or
   live Groww data.
2. **Phase 1 (in progress)** — weighted signal model (`research/`, see
   above) plus a rule-based strategy engine and event-driven backtester with
   realistic transaction costs/slippage; first hypothesis tests (e.g. "does
   PCR + RSI beat RSI alone?").
3. **Phase 2** — ML layer: XGBoost/LightGBM, purged walk-forward CV,
   triple-barrier labeling, SHAP-based feature ablation studies.
4. **Phase 3** — news/sentiment ingestion, global-markets features
   (GIFT Nifty, US futures, VIX), re-run ablations.
5. **Phase 4** — LLM reasoning layer (structured features in, explanation
   out — never raw data to the LLM).
6. **Phase 5** — live paper-trading engine, daily evaluation reports.
7. **Phase 6** — production hardening: data-quality monitoring, retraining
   pipeline, drift detection, Grafana/Streamlit ops dashboard.

---

## Optional alternative: deploying to GCP

Two viable paths depending on how much you want to spend/manage. Recommended:
**start with Path A**, move to Path B only once you outgrow it (bigger data
volumes, need BigQuery-scale analytics, multiple contributors, etc).

### Do you need object storage AND a database?

Yes, but they play different roles — don't try to make one do both jobs:

| Storage | Role | Why |
|---|---|---|
| **Database** (Postgres/TimescaleDB, or Cloud SQL) | Structured, queryable `Candle`/`FeatureVector`/`OptionChainSnapshot` rows. What the dashboard and research code query directly. | Point-in-time queries, joins, indexing — this repo's models already assume this. |
| **Object storage** (GCS) | Raw, immutable API responses (JSON) as a replayable archive. | If you ever change a feature's calculation logic, you can *reprocess* raw history into new `FeatureVector` rows instead of having permanently lost the original API payloads. Cheap, append-only, disaster-recovery friendly. |

For an MVP, the database alone (Path A) is enough to get moving; add the GCS
raw archive when you start caring about reprocessability (Phase 1-2).

### Is ingestion streaming or API requests?

**API requests**, on a schedule — not Kafka/streaming. Your prediction
horizon is 1–2 hours and prediction frequency is 1–5 minutes, so there is no
latency requirement that justifies streaming infrastructure. A **scheduled
poller invoked once a minute during market hours** (exactly what
`run_ingestion.py` does) is the right amount of infrastructure. Groww's
`GrowwFeed` websocket client exists for genuinely real-time tick-level needs,
but you don't need it here — save that complexity for if/when you explore
sub-minute strategies.

### Path A — Cheapest / simplest (recommended to start)

Everything on one small, mostly-free-tier Compute Engine VM:

```
┌─────────────────────────────────────────────┐
│  Compute Engine e2-small (free-tier eligible) │
│  ┌───────────────┐   ┌─────────────────────┐ │
│  │ Postgres       │   │ cron: run_ingestion │ │
│  │ (or Timescale) │◄──┤ every 1 min,        │ │
│  │  container     │   │ market hours only   │ │
│  └───────────────┘   └─────────────────────┘ │
│  ┌───────────────────────────────────────┐   │
│  │ Streamlit dashboard (systemd service) │   │
│  └───────────────────────────────────────┘   │
└─────────────────────────────────────────────┘
```

Services used: **Compute Engine** only (+ **Secret Manager** for the Groww
API key/TOTP secret, + **Cloud Monitoring/Logging**, which are free at this
scale). Data volume for a couple of 1-min index series over a few years is a
few GB at most — trivially handled by a single small Postgres instance, no
BigQuery needed yet.

Setup sketch:
```bash
gcloud compute instances create research-platform \
  --machine-type=e2-small --zone=asia-south1-a \
  --image-family=debian-12 --image-project=debian-cloud

# on the VM: install docker, run Postgres/Timescale via infra/docker-compose.yml,
# set up a cron entry (crontab -e):
#   * 9-15 * * 1-5 cd /opt/app && .venv/bin/python -m data_platform.scheduler.run_ingestion
# and a systemd unit for `streamlit run dashboard/app.py --server.port=8080`
```

Cost: roughly free (e2-small is close to the always-free tier limits) to
~$15/month depending on disk size and whether you keep it running 24/7 vs.
just market hours.

### Path B — Production-grade / scalable

Once you outgrow a single VM (heavier ML training, multiple data sources,
BigQuery-scale ablation studies across years of minute bars):

```mermaid
flowchart TB
    Scheduler[Cloud Scheduler\nevery 1 min, market hours] --> Job[Cloud Run Job: ingestor]
    Job --> GCS[(Cloud Storage\nraw JSON archive)]
    Job --> SQL[(Cloud SQL Postgres\noperational: trades, runs)]
    Job --> BQ[(BigQuery\ncurated feature store)]
    Secrets[Secret Manager\nGroww API key/TOTP] --> Job
    BQ --> Notebook[Vertex AI Workbench\nbacktests, ML training]
    SQL --> Dashboard[Cloud Run service: Streamlit]
    BQ --> Dashboard
    MLflow[MLflow on Cloud Run\n+ GCS artifact store] -.tracks.-> Notebook
```

| Service | Purpose |
|---|---|
| **Cloud Scheduler** | Triggers ingestion every 1 min during market hours (cron expression, IST-aware). |
| **Cloud Run Jobs** | Runs `run_ingestion.py` per invocation, stateless, scales to zero — you pay only for the ~seconds it runs each cycle. |
| **Cloud Storage (GCS)** | Raw immutable API response archive (JSON/Parquet), partitioned by date/source. Reprocessable if feature logic changes. |
| **BigQuery** | Curated, partitioned-by-date feature-vector warehouse for large-scale backtests/ablation studies. Serverless, cheap at this data scale (free tier: 10GB storage + 1TB queries/month is likely enough for a solo project). |
| **Cloud SQL (Postgres)** | Operational store: paper trades, strategy run metadata, model registry pointers — data that needs row-level updates, which BigQuery isn't built for. |
| **Secret Manager** | Groww API key + TOTP secret; the ingestion job's service account gets read-only access to exactly this secret. |
| **Cloud Run (service)** | Hosts the Streamlit (or later FastAPI/React) dashboard; scales to zero, cheap HTTPS. |
| **Vertex AI Workbench / Training** | Managed notebooks for backtesting and ML experiments; Vertex AI Experiments or self-hosted MLflow (Cloud Run + GCS artifacts) for tracking. |
| **Cloud Monitoring/Logging** | Alerts if a scheduled ingestion cycle fails (e.g. Groww token refresh error, market-data gap). |

This is more moving parts and more to pay for — don't start here. Migrate
incrementally: add GCS raw archiving first (cheap insurance), then BigQuery
once your ablation/backtest queries actually get slow on a single Postgres
instance, then Cloud Run Jobs once you want the ingestor off your laptop/VM
permanently.

### Either path: don't forget

* **Secret Manager** for the Groww API key/TOTP secret in both paths — never
  commit `.env` (already gitignored here).
* **Least-privilege service accounts** — the ingestion job's identity should
  only be able to read the one secret and write to its own storage, nothing else.
* Groww's access-token model (daily expiry, TOTP-regenerated) is why
  `GrowwClient` creates one session per process rather than trying to persist
  a token — this maps naturally onto both a Cloud Run Job (new process per
  invocation) and a VM cron entry (new process per cron tick).
