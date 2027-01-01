# Athena delivery plan

**First release:** run a NIFTY intraday long-option paper bot on the home server with ₹1,00,000 virtual cash. From a phone or laptop, see why it traded or waited, inspect net results, and stop it safely. Closing the browser must not stop the worker. The paper deployment must have no broker order path.

## Current priorities · 1 January 2027

**Next release: reliable recordings, forecast confidence and intraday range estimates.** Use the
[six-phase development roadmap](DEVELOPMENT_ROADMAP.md) for scope, priority
and estimates (ATH-001 through ATH-118). Use this plan for execution order
and release checks. Record evidence and blockers in [STATUS.md](STATUS.md).

Paper entries remain paused. The [December 31 deployment](https://github.com/akashs7/athena-research-platform/actions/runs/52920265397)
stopped at the recording-window guard. Verify production capture after rollout
of [event reconciliation and grading](https://github.com/akashs7/athena-research-platform/pull/13).
Do not publish research weights or change entry thresholds during these experiments.

### P0 — Data capture and model accuracy

Run two tracks in parallel: restore independently verified capture and test
whether the [existing technical models](TECHNICAL_STUDY.md) are more accurate
when they are more confident. Start recording independent inputs immediately.
Do not wait for model selection to begin collecting data.

### First 15 items

The original starting queue is below. The [V3 comparison](V3_FORECASTS_2026-12-31.md)
is complete. Next validate [INDmoney research capture](OPERATIONS.md#indmoney-research-capture)
alongside ATH-006. Futures and India VIX comparisons are complete. Calibrate
the original scaled intervals while collecting prospective option data.
Compare positioning against unchanged V3 benchmarks on matched windows.
Keep reserved dates out of model selection.

| Order | ID | Work | Evidence to collect |
|---:|---|---|---|
| 1 | ATH-006 | Resolve feed failures | Recovery on a later session and independent price checks |
| 2 | ATH-001 | Save out-of-sample probabilities | Probabilities linked to prediction time and training cutoff |
| 3 | ATH-002 | Compare confidence and accuracy | Accuracy, coverage and session counts by band |
| 4 | ATH-005 | Audit excluded dates | Reasons and selection impact for all 68 dates |
| 5 | ATH-031 | Standardize timestamps | Distinct event, observation and availability times |
| 6 | ATH-014 | Record NIFTY futures | Volume, OI and contract coverage |
| 7 | ATH-015 | Record India VIX | Historical and live data quality |
| 8 | ATH-016 | Extend option chain capture | Near-ATM strike and expiry coverage |
| 9 | ATH-018 | Record NIFTY constituents | One-minute coverage by dated membership |
| 10 | ATH-003 | Calibrate probabilities | Raw versus calibrated results on later sessions |
| 11 | ATH-004 | Extend evaluation metrics | Brier score, log loss, ROC-AUC and reliability diagrams |
| 12 | ATH-007 | Add neutral labels | Three-class versus binary comparison |
| 13 | ATH-008 | Add triple-barrier labels | First-hit outcomes and ambiguous cases |
| 14 | ATH-011 | Test for leakage | Past decisions unchanged by future data |
| 15 | ATH-012 | Add multi-timeframe features | Completed bars only, compared against the baseline |

The queue is not a dependency chain. Enforce isolation (ATH-071), experiment
tracking (ATH-010) and leakage checks from the first run. Require point-in-time
joins and quality checks (ATH-032/033) before evaluating combined sources.

### INDmoney rollout and V4 work order

1. **Verify the pilot (ATH-006, ATH-014–017).** Deploy with collection off.
   Follow the [one-session checklist](OPERATIONS.md#one-session-pilot-checklist)
   to enable collection for one approved date outside recording hours. Check both
   expiries, field availability, rate limits and the three-second quote
   cadence. Confirm the after-close fetch before scheduling further sessions.
2. **Build coverage reports and backfills (ATH-014/015, ATH-033).** Report
   missing instruments, minutes, stale fields and rejected rows by session.
   The [January 1 backfill](HISTORICAL_DATA.md#v4-context-backfill) covered
   the original 250 V3 dates. [V4.1 and V4.2](V4_FORECASTS_2027-01-01.md)
   were evaluated separately on 220 development dates. Keep the 30 reserved
   dates out of selection and proceed with ATH-118 alongside live capture checks.
3. **Extend prospective capture (ATH-014, ATH-018).** Run the separate
   [futures OI pilot](OPERATIONS.md#nifty-futures-open-interest-pilot) and verify
   per-contract updates, storage growth and depth continuity. Collect
   [constituent observations](OPERATIONS.md#nifty-50-constituent-pilot) in a
   separate session. Verify the [dated roster](OPERATIONS.md#prepare-a-dated-nifty-50-roster),
   minute coverage and weight availability. Run the [ATH-037 reports](HISTORICAL_DATA.md#breadth-reports-ath-037)
   separately for receipts and candles. Never substitute today's constituents for past ones.
4. **Compare feature groups (ATH-032, ATH-050).** Run the
   [V4 study](TECHNICAL_STUDY.md#v4-feature-comparisons) as sources qualify.
   Do not delay historical comparisons while waiting for live chain history.
   Revisit model architecture after the remaining comparisons.

### Range forecasting

The [matched V3 run](V3_FORECASTS_2026-12-31.md) completed the ATH-113
export and historical and volatility-scaled comparisons for ATH-056/057/058/069/114.
Use the [matched runner](TECHNICAL_STUDY.md#reproduce) for repeats. It checks
the original source versions, development rows, exclusions and holdout dates.
The last 30 eligible dates must stay outside model selection.

1. **ATH-118** — Calibrate the scaled 80% intervals using only earlier forward
   errors. Compare later coverage, width and pinball loss against both original
   methods. The scaled 90-minute total-range interval covered 77.22%.
2. **ATH-115–117** — Compare asymmetric first hits and time to target, retaining
   ambiguous and untouched windows. Add index-point views at a supplied price.
3. **Future model comparison** — Require lower out-of-sample pinball loss than
   both benchmarks before adopting LightGBM. Report interval width, coverage,
   touch calibration and paired session-block uncertainty. Validate option
   returns separately in sprint 7.

### Sprint sequence

| Sprint | Focus | Deliverable |
|---:|---|---|
| 1 | Confidence and integrity | Confidence report, exclusion audit and feed verification status |
| 2 | Prediction targets | Neutral and first-hit comparisons, range quantiles and touch benchmarks |
| 3 | Market data | Validated futures, VIX, options and constituent datasets collected since sprint 1 |
| 4 | Feature engineering | Point-in-time dataset and incremental contribution by feature group |
| 5 | Forecast models | Matched LightGBM, CatBoost, volatility, quantile and baseline comparisons |
| 6 | Opportunity selection | Out-of-sample meta-labels, net expectancy and explicit abstention |
| 7 | Execution validation | Cost-adjusted option replay with realistic fills and capital limits |
| 8 | Shadow deployment | Versioned forward predictions, monitoring and baseline parity checks |
| 9 | Multi-instrument research | Independent BANKNIFTY evaluation without changing the NIFTY baseline |
| 10 | Operational validation | Forward paper review, stress tests and recovery evidence |

**First decision:** report whether confidence improves accuracy at useful
coverage, whether movement labels help and whether exclusions bias the sample.
A negative or inconclusive result is valid. Preserve the 30 reserved technical
sessions until selection rules are frozen. Follow the [promotion criteria](DEVELOPMENT_ROADMAP.md#evidence-for-the-promotion-review)
before any candidate progresses beyond isolated evaluation. Sprint numbers
do not replace the [release milestones](#milestone-sequence) or shorten the
forward observation period.

**Effort allocation:** data acquisition and quality 25%, feature engineering
20%, targets and models 20%, statistical validation 15%, execution and risk
15%, monitoring 5%. Defer deep learning, reinforcement learning, large tuning
sweeps, GPU or distributed infrastructure, extra broker integrations and major
dashboard redesigns until justified by evidence. Live trading is outside v1.

### P2 — Article sentiment research (ATH-029)

Maintain existing capture. After structured market inputs have been evaluated,
use headline-only FinBERT as the control for the article-content comparison.

#### Capture news as it becomes available

The [article study](SENTIMENT_STUDY.md#full-article-study) is implemented
for full-text RSS feeds. No publishers are configured. Production capture,
independent quote coverage and held-out results remain unverified.

- [ ] Verify that PostgreSQL receives original headlines, publisher, URL, publication time, capture time and both sentiment scores. Confirm replay can reproduce each decision from stored inputs.
- [x] Capture RSS summaries and publisher-supplied article bodies independently of market recording. Preserve headlines when full text is missing.
- [x] Store summaries and article versions in PostgreSQL with the source URL, content hash, retrieval time, extraction status and failure reason. Record when each score became available. Never use a later revision in an earlier decision.
- [ ] Identify syndicated and duplicate stories across publishers. Report unique stories, extraction success, missing content and time to first usable score by publisher.

#### Measure the value of article content

- [x] Score paragraphs with FinBERT, splitting long passages within the model's token limit. Save individual scores, model revision and the aggregation method. Keep summary-only observations distinct from full articles.
- [x] Track headline sentiment, content sentiment and divergence independently. Define divergence as content minus headline sentiment for the same story. Flag opposite signs and leave divergence missing when either score is unavailable.
- [x] Fit research-only candidate weights using earlier sessions and compare indicator contributions on later sessions with independently confirmed prices.
- [ ] Extend the [sentiment study](SENTIMENT_STUDY.md) to compare headline-only, content-only, combined and divergence variants on the same eligible decision minutes. Report coverage across all minutes, including missed signals from delayed or unavailable articles.
- [ ] Measure directional accuracy, abstentions and sample counts at both horizons. Compare paper trade count, net P&L after costs and drawdown under identical execution rules. Check whether results depend on a single publisher, session or duplicate story.

**Decision before changing weights** — Define success criteria before testing
on held-out sessions. Record whether any accuracy gain persists after accounting
for capture delays, coverage and trading costs. Keep headline-only scoring in
place if the evidence is inconclusive.

### P0 — Market capture and validation (ATH-006)

- [x] Compare recorded worker observations with deterministic replay. December 29 and 30 had zero differences.
- [x] Verify a separate post-close observation against NSE on December 29.
- [x] Investigate the December 30 failures and distinguish index availability from missing option depth.
- [ ] Identify why nonpositive index values persisted after 15:00 and verify recovery on a later session.
- [ ] Confirm the December 30 NSE daily reference when published. Preserve missing intraday samples.
- [ ] Verify a simultaneous call and put independently and review the pre-open heartbeat before enabling entries.

### Research Lab and dashboard

- [x] Deploy the Athena favicon, Signals guide, decision timeline, score charts and feed overview.
- [x] Compare isolated weighted and EMA accounts, explore thresholds, remove indicators and save experiments.
- [x] Evaluate US VIX, S&P 500 and headline sentiment separately and together on two reconstructed sessions.
- [ ] Evaluate captured external inputs on new complete sessions and quantify missing coverage before changing weights.
- [ ] Keep phone acceptance and recovery drills open. Broader operations work and Telegram remain on hold.

## Signal weight experiments and ML training

**Goal.** Learn how much each signal contributes to NIFTY direction over 90 minutes.
Evaluate 60 and 120 minutes as secondary horizons. Separately measure whether those
predictions improve simulated option results after costs. These are planning
estimates for a small regularized model. No session count guarantees an edge.

| Milestone | Evidence to collect | Deliverable |
|---|---|---|
| Now | Every completed session | Build the dataset export, baseline replay and training pipeline |
| 30 recorded sessions | First weight comparison, even if some days are incomplete | Publish the inclusion report, fixed-weight results and limitations |
| 60–90 usable sessions | Roughly 3–4.5 trading months at 20 usable days per month | Working prototype with automatically refitted weights and out-of-sample predictions |
| 120–180 usable sessions | Roughly 6–9 trading months, including a new untouched final block of 30 | Assess a frozen training recipe for server paper evaluation |
| 60 additional forward sessions | New observations after deployment, tracked separately from historical testing | M7 review against the unchanged baseline. Extend if trades are sparse |

### 1. Build the session inventory and run the first comparison

- [x] [Pilot historical data ingestion](HISTORICAL_DATA.md) with 30 regular
  NIFTY sessions and one expired call sample. Verify the historical candle
  archive against NSE and overlapping Groww observations. Keep backfills
  separate from decision-time news and paper execution data.
- [x] Expand [historical coverage](HISTORICAL_DATA.md) to 250 eligible sessions.
  Retain all 68 excluded dates and validation evidence. Keep the final 30 apart.
- [ ] Investigate opening discrepancies on 55 dates, including differences
  between the official open and the first recorded minute. Review the 12 high
  and three low discrepancies independently. Recheck the December 31 NSE file
  after publication. Compare archived technical inputs against live-derived ones.
- [x] Implement the [technical-only study](TECHNICAL_STUDY.md) with automatic
  five-session refits, rolling and expanding logistic regression, ridge,
  XGBoost, matched history lengths and per-indicator ablations. Keep the
  recorded-session and option execution milestones independent.
- [x] Add eight price-based technical indicators to the [v2 dataset](ML_DATASET.md),
  worker readings and replay charts while preserving baseline weights.
- [ ] Verify v2 availability on recorded sessions and compare incremental value
  by indicator family before promoting any fitted model.
- [x] [Export point-in-time research data](ML_DATASET.md) with indicator availability,
  session grades, quote evidence, horizon-specific labels and exclusion counts.
  The December 28–30 sample has 659 diagnostic 90-minute technical windows and
  no full-model training windows. All three dates require capture review.
- [ ] Count unique completed, non-simulated trading dates after closing audits. On the
  30th recorded date, run one reproducible comparison keyed by the dataset and
  experiment versions. Display recorded, direction-eligible and execution-eligible
  counts separately. The 30-row guard in [tuning.py](../research/tuning.py) does
  not measure days. Backfills and repeated runs must not inflate the recorded count.
- [ ] For direction research, require complete index windows, decision-time features,
  fresh archived FinBERT when required, and matured labels within the same session.
  Record exclusions and missing signal coverage. Grade A days are candidates for
  execution testing, subject to quote validation at every entry and exit. Keep
  grade B diagnostic results separate. Review C and D days for capture issues.
  Do not fill gaps with future data. Report insufficient evidence when needed.
- [ ] Freeze the current model snapshot as the control. Compare equal weights,
  equal shares by signal family, and one-at-a-time 0.5× and 1.5× weight changes
  with the same total absolute weight. Preserve the FinBERT requirement and
  missing-input policy. Hold entry thresholds, costs and execution rules fixed.
  Report contribution, coverage, abstentions and changes in decisions per indicator.
- [ ] If all 30 days qualify, use the earliest 15 for development, the next 5
  for selection and the last 10 for an exploratory test. If fewer qualify,
  report descriptive comparisons and defer that split until 30 qualify.
  Retire inspected test dates from future final holdouts.

### 2. Learn and update weights automatically

- [x] Correct the fractional-return scale for new ridge fits. Preserve stored
  scores, the equal-weight fallback and the paper entry threshold. Validate
  the new scale on held-out sessions before considering promotion.
- [ ] Extend [ridge fitting](../research/tuning.py) and the [as-of scorer](../research/signal_model.py)
  with a recorded-session dataset. Predict 90-minute forward returns and score
  direction. Fit scaling, missing-value handling and coefficients on earlier
  training data only. Save bias, per-signal weight, mean, standard deviation,
  feature order, horizon, training cutoff and data version.
- [ ] Use [chronological splits](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html)
  grouped by whole trading dates. At 60 usable dates start with 40 training,
  10 validation and 10 test dates. Advance the cutoff in five-session blocks.
  Refit automatically after every five new usable sessions, using only labels
  known at the cutoff. Compare expanding history with a rolling 60-session window
  once available. Select the recipe on validation dates. Simulate the same update
  schedule in historical tests without looking at later outcomes.
- [ ] Treat overlapping minute labels as correlated. Report directional accuracy,
  balanced accuracy, call count, abstentions, signal coverage and session-block
  uncertainty. Compare paired differences by session, expiry proximity, trend
  and volatility. Plot learning curves at 30, 60, 90 and 120+ eligible dates.
  Expand the sample when confidence intervals are wide or a few days dominate.
- [ ] Before opening the final 30-session holdout, freeze the update rule,
  baseline, required improvement, acceptable drawdown and minimum trade coverage.
  Compare net expectancy, fees, slippage, missed fills, unresolved exits and
  drawdown under identical execution assumptions. Require reproducible replay,
  no unresolved exposure and improvement that survives realistic costs. Keep
  the baseline if results are inconclusive. Use new dates after any retuning.

### 3. Train separately on the laptop

- [x] Export a read-only, versioned dataset from the home server over SSH.
  Include Parquet features, availability times, contract terms, validated quotes,
  labels, session grades and a manifest with hashes and session dates. Exclude
  credentials and raw publisher content unless transfer is permitted.
- [ ] Freeze chronological split dates when enough eligible sessions exist.
- [ ] Create a separate training environment and command on the RTX 5070 Ti
  laptop (about 12 GB VRAM). Run a CUDA smoke test and record package versions,
  GPU memory use, seed, commit and dataset hash. Keep CPU ridge as the reference.
  Benchmark GPU batches for FinBERT and a small regularized neural candidate
  only when learning curves support more complexity. Compare on identical dates.
- [ ] Trigger a local training job when a new eligible export is available.
  Resume after laptop downtime without blocking capture. Produce a versioned
  candidate, metrics, weight changes and reference predictions. Keep training
  dependencies out of the recorder and paper worker images.

### 4. Serve approved weights on the home server

- [ ] Transfer the candidate and manifest to staging. Verify integrity, feature
  version, training cutoff, finite coefficients, positive scales, active sentiment
  weight and laptop/server prediction parity. Import compatible linear weights
  into a separate candidate registry. The existing scorer selects the newest
  snapshot, so publishing unapproved candidates there would change the baseline.
  A nonlinear model needs a separately tested inference path.
- [ ] Pin the approved snapshot before market open. Log its ID and contributions
  with every decision. Run a shadow comparison, then use an isolated paper
  account with the existing risk controls and no live order path. Record every
  model update and support rollback to the previous approved version. Automate
  candidate generation while keeping promotion subject to review. Start the
  [M7 forward review](#m7--evaluate-before-risking-capital) on new sessions.

### 5. Evaluate Groww historical data

- [ ] Verify access, retention rights and actual date coverage before budgeting.
  [Groww pricing](https://groww.in/trade-api) advertises up to three months of
  history. The [backtesting API](https://groww.in/trade-api/docs/curl/backtesting)
  describes data from 2020 and a 30-day request window for one-minute candles.
  Test a recent date, a date older than three months and an expired NIFTY option.
  Record what the account can retrieve.
- [ ] Import candles into a separate historical dataset for technical pretraining,
  market regime coverage and indicator warm-up. Compare against local candles on
  overlapping dates and measure the incremental benefit on untouched recorded
  sessions. Never use backfilled candles as original quotes, depth, broker
  receipt times or decision-time news. Keep the same recorded-session milestones
  for the full model and paper execution.

## Milestone sequence

| Phase | Milestone | Depends on | Estimated developer days |
|---|---|---|---:|
| M1 | Reproducible setup and quote-access decision | Existing repository | 2–3 |
| M2 | Record and replay a NIFTY session | M1, authorised feed for real capture | 4–6 |
| M3 | Simulate a complete trade with enforced limits | M1; M2 for real replay | 5–8 |
| M4 | Run unattended and recover after interruption | M2 + M3 | 4–6 |
| M5 | Monitor and control the worker privately | M4; UI can start against M3 fixtures | 4–7 |
| M6 | Release v1 on the home server | M4 + M5 | 2–4 |
| M7 | Evaluate forward results | M6 | Measured in market sessions |
| M8 | Consider supervised live trading | M7 review and separate approval | Not scheduled |

**Planning estimate:** 21–34 developer days through v1 for one developer, excluding provider delays and observation time. Re-estimate after M1. Track tasks here; record test evidence, dates and blockers in [STATUS.md](STATUS.md). Milestone IDs are independent of the earlier research phase numbers.

## M1 — Verify the foundation

- [x] 1.1 Create an isolated Python environment, install pinned or recorded dependencies, run pytest and a mock ingestion cycle against a disposable database. Record failures and versions.
- [ ] 1.2 Test real NIFTY candles and the historical fallback. Check timezone, gaps, duplicates and whether a row represents a complete candle or a single tick.
- [ ] 1.3 During market hours, resolve one call and one put. Verify expiry, strike, lot size, tick size, timestamp, bid, ask and available size. Document history depth and feed limits.
- [ ] 1.4 If unavailable, compare authorised alternatives by coverage, storage rights, cost and reliability. Continue M2/M3 with labelled fixtures; do not report fixture performance.

**Exit:** publish a test baseline and a feed decision with redacted sample records or a named blocker. Real-data milestones remain open until a feed passes.

## M2 — Build the replay dataset

- [x] 2.1 Add database migrations for instrument versions and quote snapshots. Store source, event time, observed time and simulation flag. Make repeated ingestion idempotent.
- [x] 2.2 Start a read-only recorder on the home server. Capture eligible strikes and keep tracking open contracts even when the nearest strike changes.
- [x] 2.3 Apply the exchange calendar in Asia/Kolkata; store UTC. Flag stale, crossed, missing and invalid quotes. Report usable coverage by session.
- [x] 2.4 Add an as-of cutoff to feature and model loading. Use only inputs available by decision time and weights fitted on matured labels. Keep incomplete end-of-day labels out of training.

**Exit:** replay one recorded session twice with identical decisions. Appending future data must not change past signals. Inject a quote gap and verify the entry is rejected.

## M3 — Build the strategy, risk checks and paper broker

- [x] 3.1 Version one baseline: bullish → consider buying a call, bearish → consider buying a put, otherwise wait. Specify thresholds, expiry, strike, spread limits, holding period and closing cutoff before testing.
- [x] 3.2 Set configurable premium, lot, open-position, daily loss and trade-count limits. Start paper tests with at most one lot and one position. Reject missing limits or an unaffordable minimum lot. No short options, futures or overnight entries.
- [x] 3.3 Simulate buys at the next eligible ask and exits at the next eligible bid. Model latency, available size, slippage and dated fees. Never invent an exit when quotes disappear; flag unresolved exposure.
- [x] 3.4 Persist decisions, rejection reasons, orders, fills, cash and positions. Separate realised and unrealised P&L. Use the same strategy and risk checks for replay and forward simulation.

**Exit:** reconcile a hand-calculated round trip including fees. Test no-trade, insufficient cash, stale data, day-end exit, missing exit quote and daily lockout. Replay real contracts before claiming option results.

## M4 — Run the bot independently

- [x] 4.1 Implement a single active worker, heartbeat, exchange-session scheduling and durable command IDs. Default to paused on first boot.
- [x] 4.2 Define controls: pause blocks entries but manages exits; close-all requests simulated exits; emergency stop also cancels pending entries and latches the lockout until reviewed.
- [x] 4.3 Restore positions and risk counters after restart. Block new entries on feed loss, inconsistent state or database failure. Alert on stale data and unconfirmed exits.
- [x] 4.4 Generate a daily summary of decisions, skipped trades, fills, costs, drawdown, open exposure and incidents.

**Exit:** interrupt the worker mid-position, restart and replay a duplicate command. Verify no duplicate fills, no reset of risk limits and no silent loss of exposure.

## M5 — Deliver the private web app

- [x] 5.1 Add a FastAPI service for account, heartbeat, decisions, positions, performance and commands. Record operator, timestamp, request and worker acknowledgement.
- [x] 5.2 Build a responsive dashboard with persistent PAPER label, feed age, equity curve, net P&L, fees, drawdown and trade details. Keep Streamlit for diagnostics.
- [x] 5.3 Add start, pause, close-all and emergency stop. Show pending, confirmed and failed states; never display success just because a request was sent.
- [x] 5.4 Protect all routes with authenticated access, server-side authorisation and request-forgery protection. Test direct API access, expired sessions and repeated clicks.

**Exit:** from a phone and laptop, inspect a decision and stop the worker. Verify unauthorised commands fail and closing the browser leaves the worker running.

## M6 — Deploy and accept v1

- [ ] 6.1 Package UI, API, worker and PostgreSQL in Docker Compose with persistent volumes, private networking, secrets outside Git, health checks and bounded logs.
- [x] 6.2 Verify port 3100 is free and reachable from the existing tunnel connector. Use loopback for a host connector or a private Docker network for a container connector. Protect athena.s7labs.dev with Cloudflare Access before routing UI and API. Do not publish database or worker ports.
- [ ] 6.3 Configure backups, test restore and document rollback. Measure memory and CPU alongside existing containers. Test network loss, reboot and missed heartbeat alerts.
- [ ] 6.4 Run a full market session unattended. Compare the dashboard, ledger and daily report. Verify no live order capability and no unreported open position.

**Exit:** demonstrate authenticated remote access, recovery and a reconciled session report. A no-trade session is valid; use a separate replay to verify the fill path.

## M7 — Evaluate before risking capital

- [ ] 7.1 Freeze strategy and cost assumptions. Predefine acceptable drawdown, loss and operational failure limits. Keep development, historical holdout and forward results separate.
- [ ] 7.2 Compare the weighted signal with a simple technical baseline on the same eligible quotes. Report sessions, trade count, net expectancy, drawdown, spread sensitivity, missed fills and unresolved trades.
- [ ] 7.3 Schedule a first review after 60 trading sessions. Extend observation if evidence is sparse. Report results by expiry proximity and volatility; assess whether a few trades dominate returns.

**Exit:** document continue, revise or stop. Material strategy changes start a new evaluation cohort. Elapsed time or positive paper P&L never enables live orders automatically.

## M8 — Separate future release, disabled by default

- [ ] 8.1 Recheck broker requirements, outbound IP, permissions and connectivity. Cloudflare Tunnel handles inbound access only. Agree explicit real-money capital, lot and loss ceilings separately from virtual cash.
- [ ] 8.2 Test shadow orders without submission, broker reconciliation, partial fills, timeouts, duplicate requests and emergency shutdown. Keep live credentials out of paper services.
- [ ] 8.3 Require manual approval tied to the exact contract, side, quantity, price limit and expiry of each proposed order. Recheck risk at submission and reject changed or expired approvals.

**Exit:** separate owner decision on supervised use. Restricted automation requires a later review and explicit opt-in. BANKNIFTY, futures, advanced ML and LLM explanations are independent backlog items, not v1 dependencies.
