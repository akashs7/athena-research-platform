# Optional research tools

For offline NIFTY forecasts, start with the [V3 archive export](HISTORICAL_DATA.md#derived-parquet-export)
and [direction and range studies](TECHNICAL_STUDY.md#reproduce). The mock
ingestion quickstart below does not generate their training dataset.

These notes cover the local Streamlit pipeline and historical infrastructure proposals. For the deployed FastAPI dashboard and NIFTY recorder, see the [project overview](../README.md). Run commands from the repository root using a dedicated development database. Provider plans and limits below are historical assumptions and may change.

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

## Using real Groww data

1. Subscribe to the Trading API from your Groww profile → Trading APIs.
2. Go to https://groww.in/trade-api/api-keys → generate a **TOTP token**
   key (recommended: no daily manual approval needed, unlike the
   API-key-and-secret flow).
3. Use the [broker setup utility](OPERATIONS.md#broker-credentials) to provision
   the home server. Keep production broker credentials out of local `.env`
   files. Development defaults to mock data.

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

## Deploying to GCP

Historical alternative for the ingestion pipeline. Athena currently runs on a home server.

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
