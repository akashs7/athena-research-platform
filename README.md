# Athena Research Platform

Athena records NIFTY index prices and option order books, replays market sessions, and simulates intraday trades in long calls and puts. The home server runs the recorder, paper worker, validator and private FastAPI dashboard independently of the browser. **All orders are simulated.** The worker has no broker order path.

[Project status](docs/STATUS.md) · [Deployment guide](docs/DEPLOY.md) · [Private monitor](https://athena.s7labs.dev/) · [Research Lab](https://athena.s7labs.dev/#lab) · [Closing reports](https://athena.s7labs.dev/#reconciliation)

For contributors and AI assistants: [Working on Athena](AGENTS.md) · [Decision log](DECISIONS.md)

## Offline research · 1 January 2027

Athena now estimates **how far NIFTY might rise or fall**, separately from
where it might close. The [range study](docs/TECHNICAL_STUDY.md#range-forecasts)
compares historical and volatility-scaled forecasts over 60, 90 and 120 minutes.
It reports price-movement quantiles and the probability of touching each level.
These are index forecasts, not option prices or trade recommendations.

**[V3 walk-forward results](docs/V3_FORECASTS_2026-12-31.md).** Volatility
scaling reduced 90-minute total-range error from 15.65 to 13.04 basis points.
The nominal 80% interval covered 77.22% of outcomes. The best 90-minute
directional accuracy remained 50.14%. All 30 reserved dates remain unscored.
See the [matched study instructions](docs/TECHNICAL_STUDY.md#reproduce).

**[V4 feature comparisons](docs/TECHNICAL_STUDY.md#v4-feature-comparisons)**

[V4 walk-forward dashboard](reports/2027-01-01-v4-walk-forward-xgboost-india-vix-90m-51.20pct.html) ·
XGBoost with India VIX reached 51.20% at 90 minutes. The improvement over
technical XGBoost was inconclusive.

The [INDmoney collector](docs/OPERATIONS.md#indmoney-research-capture) can
sample live NIFTY option chains and request futures and India VIX candles
after close using one recorder login. It is off by default. The
[after-hours account check](docs/STATUS.md) returned both option expiries,
current and expired futures and India VIX. The [historical backfill](docs/HISTORICAL_DATA.md#v4-context-backfill)
covered the 250 eligible V3 dates. The [matched V4 experiments](docs/V4_FORECASTS_2027-01-01.md)
found no reliable advantage from adding futures or India VIX. Live coverage remains open.

**V4.3 preparation: NIFTY 50 breadth.** [Prepare a dated roster](docs/OPERATIONS.md#prepare-a-dated-nifty-50-roster)
before the [constituent pilot](docs/OPERATIONS.md#nifty-50-constituent-pilot).
The [breadth reports](docs/HISTORICAL_DATA.md#breadth-reports-ath-037) compare
live prices with the previous close and historical candles with the session
open. They report weighted results only with all 50 weights. The official CSV
download still needs live verification; V4.3 has not been scored.

## Last reported server status · 30 December 2026

**Paper worker paused · Feed under review.** [Deployment #9](https://github.com/akashs7/athena-research-platform/actions/runs/52579753188)
succeeded. The home server runs revision `8c507d4`, including the
[Signals tab](https://athena.s7labs.dev/#signals), interactive charts and
optional US market and news indicators.

**Pending rollout.** The weighted paper score now requires fresh FinBERT
sentiment. The validator scores captured headlines on the server and the
worker uses their recency-weighted mean in the registered news slot.
The Signals tab shows its contribution. [Deployment](docs/DEPLOY.md#finbert-inference)
installs the model automatically.

- **Capture:** 6,871 of 7,339 checks passed. Nonpositive index readings
  left a 23-minute 54-second gap. Option depth continued throughout.
- **Reconciliation:** Replay matched the worker. All 352 comparable minutes
  passed the price tolerance, but coverage fell below 95%. The official
  close was pending at the last check.
- **Research:** Three sessions have been recorded. The first two are
  development samples. Keep December 30 separate from full-session
  comparisons. Profitability remains unproven.

See the [failed-check investigation](docs/STATUS.md) and
[external-indicator comparison](docs/EXTERNAL_INDICATORS_2026-12-29.md).

## How the deployed system works

```mermaid
flowchart LR
    G[Groww index and option feed] --> R[Session recorder]
    I[INDmoney full quotes] --> B[Independent recorder]
    B --> M
    R --> M[(Market PostgreSQL)]
    M --> W[Paper worker]
    W --> P[(Paper ledger and observations)]
    M --> V[Replay and validation]
    P --> V
    X[Yahoo Finance and NSE references] --> V
    V --> F[Daily reports]
    M --> D[FastAPI monitor and Research Lab]
    P --> D
    F --> D
    D --> C[Paper control queue]
    C --> W
    U[Operator] --> A[Cloudflare Access]
    A --> D
```

- **Recorder** — [service](scripts/recorder_service.py) and [feed sampler](data_platform/groww_client.py). On a regular session, preparation begins around 09:13 IST and recording starts at 09:15. The [calendar](config/sessions.json) governs special sessions and holidays. The recorder follows calls and puts at the nearest three strikes of the front expiry and retains earlier subscriptions.
- **Paper worker** — [worker](paper/worker.py), [decision logic](paper/decision.py) and [broker simulator](paper/broker.py). Even while paused, it checks index freshness, sampling cadence and paired liquidity. Passing these checks never starts trading. The worker restores persisted account state after a restart.
- **Validator** — [validation](paper/validation.py) and [reconciliation](paper/reconciliation.py). It checks completed minutes, replays the session twice after close, compares recorded decisions and publishes a daily report. Missing reference data stays visible for review.
- **Private monitor** — [FastAPI application](monitor/app.py) and [Research Lab](monitor/lab.py). Compare the weighted signal with an EMA baseline on synthetic or recorded sessions using isolated virtual accounts. The separate [Streamlit dashboard](dashboard/app.py) supports local ingestion diagnostics and model research.

## Cross-broker checks

The [INDmoney recorder](scripts/indmoney_service.py) samples NIFTY and front-expiry
options in a separate container. It stores full quote responses and normalized
prices in PostgreSQL. [Reconciliation](paper/cross_broker.py) compares the index
and option bids, asks and midpoints with Groww. Operations charts show five-minute
timing and divergence trends. The Groww recorder archives raw depth callbacks in
`groww_depth_events` alongside the existing three-second snapshots. The independent
recorder stores option depth messages in `indmoney_depth_events`. The closing
report compares prices, quantities and spreads and assigns a capture grade.
These checks use receipt times. They never supply prices to the paper worker or
enable trading. See [setup and diagnostics](docs/OPERATIONS.md#indmoney-recording).

Run `python -m research.freshness YYYY-MM-DD` against a completed market session
to compare paper outcomes at five quote-age limits with independent verification.
Use `python -m research.session_quality YYYY-MM-DD` to grade archived sessions
without fetching external data. See [how grades work](docs/OPERATIONS.md#event-comparison-and-session-grades).

## Closing index reconciliation

The [recording schedule](docs/OPERATIONS.md#closing-window) keeps regular
trading and replay at 09:15–15:30 IST. An index-only window follows until
15:45. The final audit is scheduled for 15:47. It retains sampled prices,
passive observations and the NSE daily reference separately. A missing final
update requires review. No official price is substituted into historical fills.

## Operations and session analytics

Open **Operations** in the private monitor.
The validator samples Linux CPU, memory, load, report disk space, database
access and service heartbeats about once a minute. The page also shows the
last release verified by the rollout script. Stale snapshots are flagged.
No Docker socket or external notification service is required.

- **Before open** refreshes during the last 15 minutes before each scheduled
  session. The last snapshot is retained. An unverified feed requires review.
- **After close** summarizes the forward account once the worker publishes its
  report. The separate reconciliation page compares replay and market data.
- **Decision timeline** combines minute checkpoints with actual broker events.
  Filter by action, inspect signal scores and failed checks, or export the
  selected session as JSON. OBSERVE means no corresponding ledger action.
  Paused observations never count as rejected orders. The validator builds
  timelines for today and the preceding scheduled session, retaining earlier
  files. New reports never fabricate historical pre-open checks.
- **Research Lab** compares the weighted and EMA strategies across selected
  recordings. Active days have at least one closed trade. Daily net results
  are added without compounding. Close drawdown uses session-end balances,
  while worst daily drawdown uses intraday marks. Period returns are withheld
  if either strategy has unresolved exposure or a session lacks eligible data.

### Research with recorded sessions

In **Research Lab**, select **Recorded NIFTY**, choose completed dates and
click **Run comparison**. The recorder supplies the historical data. Neither
the synthetic demo nor external reference prices enter these two views.

- **Signal Explorer** shows the distribution of weighted scores and the
  mean signed and absolute contributions before scaling. Filter forward
  moves by threshold, new crossing or neutral direction. A crossing requires
  consecutive scores with continuous index coverage. The first score of a
  session cannot count as a crossing. Individual moves are raw NIFTY points.
  Aggregate moves reverse the sign for negative scores. A hit requires a
  strictly positive aligned move. Missing or interrupted 5, 15, 30, 60 and
  120 minute windows are excluded individually.
- **Opportunity Analyzer** groups skipped decisions by the weighted broker's
  reason or failed feed checks. Each nonzero score while flat without an
  outstanding order that produced WAIT or BLOCK gets a separate trial. Each
  trial starts with fresh capital and daily limits, using the sign even below
  threshold. The usual paired depth, liquidity, latency, risk checks, one
  tick per fill, fees and exits apply. An exact zero has no direction.
  Only closed trials contribute to mean net and win rate. Excursions start
  at zero and use observed after-cost liquidation values after entry,
  including the exit fill. Missing marks can understate excursions.

Trials can overlap and share quotes. Their outcomes describe individual
decisions and cannot be summed into achievable portfolio returns. The JSON
export includes individual observations and trial amounts in paise.

### Explain decisions and compare settings

**External comparisons.** In Parameter Playground, select a recorded
session and use **Compare external indicators** to add US VIX changes,
S&P 500 returns or test VADER in place of FinBERT. Captured mode uses snapshots
available at each decision time. See [PostgreSQL news snapshots](docs/OPERATIONS.md#news-and-market-context)
for the storage format and a query for individual headlines. Historical reconstruction uses dated
archives and is for exploratory comparisons only. See the
[two-session comparison and scoring assumptions](docs/EXTERNAL_INDICATORS_2026-12-29.md).

The [offline sentiment study](docs/SENTIMENT_STUDY.md) compares stored VADER
scores with FinBERT on the same captured titles, then measures 60- and
120-minute NIFTY direction and simulated option performance.

1. Choose a completed recording in **Research Lab**. Open **Parameter Playground**
   and add up to six weighted alternatives. The threshold, holding period and
   stop can vary by alternative. Each uses the same spread limit and recorded
   inputs as the original weighted and EMA strategies. The synthetic demo
   exercises the controls independently.
2. Multiply individual model weights by a value from −5 to 5. Zero removes
   that term without redistributing its weight. The score retains the model
   bias and applies tanh after adjustment. The removal and threshold presets
   use the baseline settings in effect when added.
3. Run the comparison and select a strategy name to open **Signals**. Choose
   a day and minute to review the market, available depth, score calculation,
   decision and simulated fills. Select a point on the NIFTY or score chart
   to move both cursors together. Dashed lines show the entry thresholds.
   With a regime filter the nearest matching minute is selected. Signed
   bars show contributions before tanh. If removing the strongest driver
   would change the signal category, the explanation shows the recalculated
   score for that minute, holding all other terms constant.
   Forward moves are shown separately and only calculated for recordings.
   The latest paper worker observation is labelled separately from replay.
4. Use the regime filter to examine the same strategy in different conditions.
   The labels are exploratory. ATR(14) at least 0.15% of the last completed
   close takes priority as volatile. Otherwise ADX(14) of 25 or higher means
   trending, with lower values classified as sideways. Missing inputs yield
   an unavailable label. These rules do not change entries or exits.
5. Experiment history saves the latest 20 settings and summaries in this
   browser. Restoring settings requires a new replay. Use **Export JSON**
   for the full timeline, price observations at decisions and fill details.
   Experiment settings never modify the paper worker or train the model.

## Run a local paper demo

From the repository root, use Python 3.12 and a fresh virtual environment. The demo requires no broker credentials, SSH connection or home-server database.

```powershell
# Windows PowerShell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m scripts.paper_replay --account demo-001
```

```bash
# Linux or macOS
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
python -m scripts.paper_replay --account demo-001
```

Expect `SYNTHETIC DEMO`, simulated transactions and a closing ledger in paise. The demo uses a scripted signal after warmup. Its result tests execution and accounting. Use a fresh account ID for each replay because existing ledger history is immutable. The paper ledger defaults to `data/paper.db` unless `PAPER_DATABASE_URL` is set.

For a recorded session, point `DATABASE_URL` at the real market store and use a separate paper ledger. Run `python -m scripts.paper_replay --account replay-001 --day 2026-12-28` only if that session is present. Recorded runs use the signal model. Keep development data separate from real observations.

## Paper rules and controls

The [default rules](paper/broker.py) start with ₹1,00,000 in virtual cash. They allow one position of one lot, up to ₹10,000 deployed, and at most three entries per session. The simulator accounts for spread, slippage, latency and [estimated fees](paper/fees.py). Loss triggers cannot guarantee an exit price. Unfilled exits remain visible for reconciliation.

**Pause** cancels pending entries while the worker manages exits. **Close** requests an exit and pauses. **Emergency** latches a stop that requires a server-side reset. Confirm the resulting position and cash in the ledger. An accepted command alone does not establish a fill.

## Deploy to the home server

The [Deploy Athena workflow](.github/workflows/deploy.yml) runs manually from `main`. Pushing changes alone will not restart any service. It targets an existing installation with Docker Compose, PostgreSQL, Cloudflare SSH and server-side credentials.

1. Enable GitHub Actions and create the **home-server** environment. Restrict deployments to the `main` branch and configure reviewers.
2. Create a Cloudflare service token for the SSH application and authorize it with a **Service Auth** policy.
3. Create a dedicated deployment SSH key, install its public half on the server and verify the server host key.
4. Add the six environment secrets listed in the [setup guide](docs/DEPLOY.md#enable-github-actions-once). Keep Groww and database credentials on the server.
5. With the paper worker paused and flat, open [Actions → Deploy Athena](https://github.com/akashs7/athena-research-platform/actions/workflows/deploy.yml), select **Run workflow → main** and approve the tested revision. Check the log for **Verified release** and the commit SHA.

The script blocks deployment from 30 minutes before open until 30 minutes after the strategy close. It builds two images on the server, recreates the recorder, worker, validator and web containers, checks health and attempts rollback on failure. PostgreSQL and backups stay running.

To preview locally, run `python infra/deploy.py` from an activated environment. Use `python infra/deploy.py --apply` to release a committed checkout via the `home-server` SSH alias. See [deployment and recovery](docs/DEPLOY.md) for details.

## Next acceptance checks

The [ML training plan](docs/DELIVERY_PLAN.md#signal-weight-experiments-and-ml-training)
starts the first signal-weight comparison after 30 recorded sessions and
separates laptop training from home-server paper evaluation.
See [ML dataset export and score units](docs/ML_DATASET.md) for the Parquet
schema, eligibility rules and ridge scaling change.
The v2 export adds eight price-based research indicators, including volatility,
directional movement and the opening range breakout. Compare them against
NIFTY in the Signals replay charts.

The [INDmoney historical archive](docs/HISTORICAL_DATA.md) provides 250 validated
technical-only sessions from 318 captured dates. The [walk-forward study](docs/TECHNICAL_STUDY.md)
compares four and twelve indicators with 30 sessions reserved. Backfills never count toward
the recorded-session milestone or establish simulated option fills.

**[Training and prediction report · 31 December 2026](docs/TECHNICAL_STUDY.md)**
Logistic regression with a rolling 60-session walk-forward strategy achieved
50.14% directional accuracy at 90 minutes and 49.27% balanced accuracy.
The final 30 sessions remain reserved.

[XGBoost report · Expanding walk-forward · 49.76% accuracy at 90 minutes](reports/2026-12-31-xgboost-expanding-walk-forward-90m-49.76pct.md)

**Start with [feed reliability and model confidence](docs/DELIVERY_PLAN.md#first-15-items).**
Audit excluded sessions and test whether higher-confidence predictions are
more accurate. Record futures, India VIX, option chains and constituents in
parallel. See the [development roadmap](docs/DEVELOPMENT_ROADMAP.md) for all
six phases and the [sprint sequence](docs/DELIVERY_PLAN.md#sprint-sequence)
for delivery order.

1. Confirm startup timing, first usable option pair and full-session replay agreement without a mid-session rollout.
2. Review closing observations and independently verify option prices, sizes and contract terms before enabling paper entries.
3. Test recovery, alerts and phone controls. Freeze strategy and cost assumptions before forward evaluation.
4. Review the first 60 trading sessions against a baseline, extending the observation period if trades are sparse. Live execution remains outside this release.

See the [delivery checklist](docs/DELIVERY_PLAN.md) for acceptance criteria, [operator notes](docs/OPERATIONS.md) for recording and maintenance, and [research notes](docs/RESEARCH.md) for the optional data pipeline, model training and earlier hosting alternatives.
