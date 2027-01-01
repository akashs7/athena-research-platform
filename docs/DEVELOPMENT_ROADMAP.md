# Athena development roadmap

**1 January 2027** · [First 15 items](DELIVERY_PLAN.md#first-15-items) · [Ten-sprint plan](DELIVERY_PLAN.md#sprint-sequence) · [Release checks](DELIVERY_PLAN.md#milestone-sequence)

Can Athena identify NIFTY opportunities that remain profitable after realistic
execution costs, and abstain when the evidence is weak? The [technical study](TECHNICAL_STUDY.md)
found no reliable directional advantage: the best 90-minute accuracy was
50.14%, with 49.27% balanced accuracy. Test whether confidence separates
useful predictions from noise before investing in more complex models.

| Phase | Work | Decision |
|---|---|---|
| [1](#phase-1-research-baseline) | Model confidence and data integrity | Are higher-confidence predictions more reliable? |
| [2](#phase-2-data-collection) | Independent market data, starting alongside phase 1 | Which inputs can be reproduced at decision time? |
| [3](#phase-3-market-features) | Feature groups and market conditions | What does each source add on comparable dates? |
| [4](#phase-4-models-and-opportunity-selection) | Direction, [range forecasts](#range-and-touch-forecasts), volatility and trade selection | How far could the index move, and when should the model abstain? |
| [5](#phase-5-economic-validation-and-paper-trading) | Execution-aware replay and forward paper evaluation | Does the advantage survive costs, uncertainty and outages? |
| [6](#phase-6-expansion-and-advanced-research) | Other instruments and architectures | Does the approach generalize? |

**Priority:** P0 start immediately; P1 next development cycle; P2 after the
foundations; P3 advanced capabilities; P4 exploratory. IDs identify work, not
execution order. Estimates are engineering days, excluding provider delays and
market observation time. Phase 6 is unsized. Existing capabilities should be
extended or verified, not rebuilt. Record results and blockers in [STATUS.md](STATUS.md).

## Phase 1: Research baseline

| ID | Priority | Development item | Days |
|---|---|---|---:|
| ATH-001 | P0 | Save out-of-sample class probabilities alongside decisions, model version and training cutoff. | 0.5 |
| ATH-002 | P0 | Report accuracy, sample size and coverage by confidence band and top-ranked subset. | 1 |
| ATH-003 | P0 | Compare raw probabilities with Platt and isotonic calibration fitted on earlier out-of-sample predictions only. | 1 |
| ATH-004 | P0 | Add Brier score, log loss, ROC-AUC and reliability diagrams. | 1 |
| ATH-005 | P0 | Investigate all 68 excluded historical dates and quantify selection bias without overwriting the original sample. | 2 |
| ATH-006 | P0 | Resolve index feed failures, verify recovery and independently confirm index and option observations. | 2–4 |
| ATH-007 | P0 | Compare UP/DOWN/NEUTRAL labels against binary direction using predefined movement thresholds. | 1 |
| ATH-008 | P0 | Label the first volatility-adjusted upper, lower or time barrier hit. Flag ambiguous intrabar crossings. | 2 |
| ATH-009 | P0 | Break down performance by time of day, volatility and movement magnitude. Use realized moves for diagnostics only. | 1 |
| ATH-010 | P0 | Version experiments, including data hashes, code revision, splits, parameters, seeds and negative results. | 1–2 |
| ATH-011 | P0 | Test for look-ahead, late features and immature labels. Future observations must not change past predictions. | 2 |
| ATH-012 | P1 | Generate multi-timeframe features from completed candles only. | 2 |

**Deliverable:** a reproducible confidence report against simple benchmarks.
Keep 90 minutes primary and 60/120 minutes secondary. Report coverage including
abstentions, uncertainty by session block and performance on non-overlapping
opportunities. The [paper score](ML_DATASET.md#score-scale) is not a probability.
Do not lower the paper threshold to generate trades.

## Phase 2: Data collection

ATH-014–017 are in progress. The [INDmoney pilot](OPERATIONS.md#indmoney-research-capture)
targets live option chains and same-day futures and India VIX candles after
close. Verify field coverage and recording cadence before feature experiments.
The [futures OI pilot](OPERATIONS.md#nifty-futures-open-interest-pilot)
is implemented but awaits live verification. Live VIX and derived intraday
option OI changes remain open.

ATH-018 has a [date-limited collector](OPERATIONS.md#nifty-50-constituent-pilot).
The [roster importer](OPERATIONS.md#prepare-a-dated-nifty-50-roster) and
[ATH-037 reports](HISTORICAL_DATA.md#breadth-reports-ath-037) are implemented.
The NSE archive passed a schema check on 1 January 2027. Verify effective
membership, equity mappings and session coverage before V4.3.
Unweighted sessions cannot support weighted breadth.

Start recording authorized sources now, without waiting for phase 1 results.
If budget or API capacity is limited, prioritize futures volume and open interest
(OI), option chains, constituents, India VIX, independently verified index history,
expired options, depth, global markets, economic events and news, in that order.

### Market and derivatives data

| ID | Priority | Development item | Days |
|---|---|---|---:|
| ATH-013 | P0 | Extend and revalidate NIFTY index history toward 3–5 years. | 2–4 |
| ATH-014 | P0 | Capture NIFTY futures OHLC, volume and OI with contract identifiers. | 2 |
| ATH-015 | P0 | Collect historical and real-time India VIX observations. | 1 |
| ATH-016 | P0 | Extend the options recorder with near-ATM chain snapshots across strikes and expiries. | 2–3 |
| ATH-017 | P0 | Record option OI, OI changes, volume and implied volatility where available. | 2 |
| ATH-018 | P0 | Collect one-minute NIFTY 50 constituent data with dated membership and weights. | 2–3 |
| ATH-019 | P0 | Expand the expired option archive; distinguish historical candles from executable quotes. | 2–4 |
| ATH-020 | P1 | Start BANKNIFTY index and futures recording for later research. | 1–2 |
| ATH-021 | P1 | Record BANKNIFTY constituent data and membership history. | 1 |
| ATH-022 | P1 | Extend order-book depth capture and validate coverage and quote quality. | 2 |
| ATH-023 | P1 | Evaluate an independent historical provider for accuracy, retention rights, coverage and cost. | 2 |

### External and economic data

| ID | Priority | Development item | Days |
|---|---|---|---:|
| ATH-024 | P1 | Extend global market integrations with point-in-time history. | 2 |
| ATH-025 | P1 | Capture GIFT NIFTY, S&P 500 futures and Nasdaq futures. | 2 |
| ATH-026 | P1 | Capture USD/INR, crude oil, gold and the dollar index. | 1–2 |
| ATH-027 | P1 | Ingest scheduled economic events with release times and revisions. | 2 |
| ATH-028 | P2 | Record FII/DII activity with actual publication times. | 1 |
| ATH-029 | P2 | Extend FinBERT research with relevance, novelty and duplicate detection. | 3 |
| ATH-030 | P2 | Collect major constituent earnings and corporate events. | 2 |

### Shared data infrastructure

| ID | Priority | Development item | Days |
|---|---|---|---:|
| ATH-031 | P0 | Standardize event, observation and first usable timestamps across sources. | 2 |
| ATH-032 | P0 | Join features as of the decision time, excluding delayed observations and later revisions. | 2–3 |
| ATH-033 | P0 | Extend automated completeness, freshness and cross-source consistency checks. | 2 |
| ATH-034 | P1 | Show source-level coverage, missing intervals and quality failures on the dashboard. | 2 |
| ATH-035 | P1 | Partition historical Parquet datasets and query them with DuckDB. | 2 |
| ATH-036 | P1 | Introduce a shared instrument and contract registry. | 2 |

**Deliverable:** a versioned source inventory with usable dates, gaps and
availability rules. Keep [historical backfills](HISTORICAL_DATA.md) separate
from live observations. Missing quotes, latency and sentiment cannot be
reconstructed from index candles.

## Phase 3: Market features

| ID | Priority | Development item | Days |
|---|---|---|---:|
| ATH-037 | P1 | Measure breadth, constituent participation and concentration. | 2 |
| ATH-038 | P1 | Calculate futures basis, relative volume, VWAP distance and OI changes. | 2 |
| ATH-039 | P1 | Calculate put-call ratios, OI concentration and distance to major strikes. | 2 |
| ATH-040 | P1 | Derive implied volatility, skew and term structure. | 3 |
| ATH-041 | P1 | Derive ATM straddle premium and implied movement. | 2 |
| ATH-042 | P1 | Compare realized and implied volatility on matching horizons and units. | 2 |
| ATH-043 | P1 | Add price action and market structure features such as gaps, prior levels and breakouts. | 2 |
| ATH-044 | P1 | Validate rule-based regime labels for use as decision-time research features. | 2 |
| ATH-045 | P1 | Derive order-book imbalance, spread and liquidity features. | 2 |
| ATH-046 | P1 | Add time of day, time to expiry and session context. | 1 |
| ATH-047 | P2 | Measure intermarket correlations and divergences using fresh observations. | 2 |
| ATH-048 | P2 | Compare hidden Markov regimes using filtered, not future-smoothed, state probabilities. | 3 |
| ATH-049 | P2 | Derive event proximity and post-release surprise features. | 2 |
| ATH-050 | P1 | Automate feature-group additions and ablations on comparable evaluation dates. | 2 |
| ATH-051 | P1 | Measure feature redundancy, stability and drift. | 2 |

**Deliverable:** compare A technical baseline, B multi-timeframe, C breadth,
D futures and volume, E options positioning, F volatility, G order flow and
liquidity, H global markets, I economic events and J news sentiment. For each
group, report incremental performance on the same minutes and coverage lost
across all eligible minutes.

## Phase 4: Models and opportunity selection

### Forecasts

| ID | Priority | Development item | Days |
|---|---|---|---:|
| ATH-052 | P1 | Standardize the model training, prediction and evaluation interface. | 2 |
| ATH-053 | P1 | Compare rolling and expanding training windows for every baseline on identical dates. | 1 |
| ATH-054 | P1 | Add LightGBM classification and regression. | 2 |
| ATH-055 | P1 | Add CatBoost classification and regression. | 2 |
| ATH-056 | P0 | Forecast peak upside, downside, total range and terminal return separately. | 2 |
| ATH-057 | P0 | Establish a trailing-volatility benchmark, then compare HAR-RV and GARCH forecasts. | 3 |
| ATH-058 | P0 | Benchmark empirical quantiles before testing LightGBM quantile regression on matched dates. | 2 |
| ATH-059 | P2 | Evaluate regime-aware models against a single pooled baseline. | 3 |
| ATH-060 | P2 | Tune hyperparameters within nested chronological validation splits. | 2 |
| ATH-061 | P2 | Add SHAP explanations for model predictions. | 2 |
| ATH-062 | P2 | Compare calibrated ensembles with their individual models. | 2–3 |
| ATH-063 | P2 | Quantify prediction uncertainty and disagreement between models. | 2 |

### Trade selection

| ID | Priority | Development item | Days |
|---|---|---|---:|
| ATH-064 | P1 | Define explicit TRADE / NO-TRADE decisions and rejection reasons. | 2 |
| ATH-065 | P1 | Label historical trade outcomes with executable option prices and the actual exit policy. | 3–5 |
| ATH-066 | P1 | Train a trade-selection model using only out-of-sample primary forecasts and matured outcomes. | 3 |
| ATH-067 | P1 | Calculate expected net profit after execution costs. | 2 |
| ATH-068 | P2 | Rank opportunities across eligible option contracts. | 2 |
| ATH-069 | P0 | Forecast adverse movement for each index direction. Evaluate actual option exposure separately. | 3 |
| ATH-070 | P2 | Abstain when uncertainty or data quality fails predefined limits. | 2 |

**Deliverable:** feed decision-time features and regime context into direction,
magnitude and volatility models. Combine their forecasts with execution context
to estimate net returns. Data quality and independent risk checks can veto
any proposed paper trade. A neutral market label and a decision to skip a
trade are distinct.

## Phase 5: Economic validation and paper trading

| ID | Priority | Development item | Days |
|---|---|---|---:|
| ATH-071 | P0 | Verify isolation of experiments, deployed weights and trading controls from the first sprint onward. | 1 |
| ATH-072 | P1 | Integrate ML predictions with isolated paper replay. | 3 |
| ATH-073 | P1 | Define a shared prediction contract with probability, horizon, decision time and model version. | 2 |
| ATH-074 | P1 | Validate entries and exits against recorded executable bid/ask quotes and available size. | 3 |
| ATH-075 | P1 | Extend the existing fee, latency and slippage simulation. | 2 |
| ATH-076 | P1 | Enforce position and capital constraints in historical strategy comparisons. | 2 |
| ATH-077 | P1 | Report profitability, drawdown and risk-adjusted performance. | 3 |
| ATH-078 | P1 | Compare strategies under identical execution assumptions. | 2 |
| ATH-079 | P2 | Stress-test higher costs, wider spreads, delays and missing fills. | 2 |
| ATH-080 | P2 | Bootstrap net returns and drawdowns in session blocks. | 2 |
| ATH-081 | P2 | Version candidates and compare them with the pinned production baseline. | 2 |
| ATH-082 | P2 | Record shadow predictions without affecting paper decisions. | 3 |
| ATH-083 | P2 | Alert on prediction drift and deteriorating performance. | 2 |
| ATH-084 | P2 | Show confidence, explanations and abstention reasons in the monitor. | 3 |
| ATH-085 | P2 | Evaluate the untouched holdout once against frozen selection criteria. | 1 |
| ATH-086 | P2 | Observe at least 60 additional forward paper sessions; extend if trades are sparse. | 60+ market sessions |
| ATH-087 | P2 | Complete outage, restart, reconciliation and risk-control drills. | 3 |

### Evidence for the promotion review

| Area | Report |
|---|---|
| Prediction and confidence | Balanced accuracy, precision and recall by direction, ROC-AUC, Brier score, log loss and calibration error |
| Opportunity | Coverage, abstention rate and opportunities per session |
| Profitability | Net P&L, expectancy after costs and profit factor |
| Risk | Maximum drawdown, expected shortfall and consecutive losses |
| Execution | Fill rate, spread, slippage, latency, missed fills and unresolved exits |
| Stability | Rolling, monthly, expiry and regime performance; concentration in a few sessions |
| Reliability | Feed availability, stale quotes, missing observations and independent verification |

Freeze the baseline, selection rules, minimum coverage, improvement and risk
limits before opening the final 30 dates. The technical holdout cannot establish
option profitability without independently verified execution data. Reserve
separate unseen recorded sessions for that test. Retuning requires fresh dates.

Require positive net expectancy with credible uncertainty bounds after accounting
for repeated experiments, stability across periods, acceptable drawdown under
stress, verified feeds and successful forward paper evaluation. If evidence is
insufficient, retain the baseline or stop. [M7](DELIVERY_PLAN.md#m7--evaluate-before-risking-capital)
is a review, not permission to submit orders.

## Phase 6: Expansion and advanced research

### Multi-instrument support

| ID | Priority | Development item |
|---|---|---|
| ATH-088 | P2 | Normalize features across instruments using returns, volatility and relative measures. |
| ATH-089 | P2 | Support exchange-specific trading calendars and sessions. |
| ATH-090 | P2 | Apply instrument-specific lot sizes, tick sizes and expiry rules. |
| ATH-091 | P2 | Train and evaluate BANKNIFTY models independently. |
| ATH-092 | P3 | Evaluate BANKNIFTY in autonomous paper trading. |
| ATH-093 | P3 | Manage portfolio risk across instruments. |
| ATH-094 | P3 | Limit correlated exposures and concentration. |
| ATH-095 | P3 | Integrate MCX commodity market data. |
| ATH-096 | P3 | Build GOLD and CRUDEOIL research datasets. |
| ATH-097 | P3 | Compare pooled and instrument-specific models. |
| ATH-098 | P3 | Rank opportunities across instruments. |

### Advanced models

| ID | Priority | Development item |
|---|---|---|
| ATH-099 | P3 | Benchmark a temporal convolutional network (TCN). |
| ATH-100 | P3 | Compare LSTM and GRU sequence models. |
| ATH-101 | P3 | Evaluate advanced regime-switching models. |
| ATH-102 | P3 | Evaluate a mixture of experts against simpler regime features. |
| ATH-103 | P4 | Evaluate a Temporal Fusion Transformer. |
| ATH-104 | P4 | Evaluate PatchTST for time-series representation learning. |
| ATH-105 | P4 | Evaluate multimodal financial news embeddings. |
| ATH-106 | P4 | Explore reinforcement learning for execution in simulation only. |

### Separate live-readiness review

| ID | Priority | Development item |
|---|---|---|
| ATH-107 | P3 | Review applicable broker, exchange and regulatory automation requirements. |
| ATH-108 | P3 | Design an isolated live adapter with explicit authorization, outside paper services. |
| ATH-109 | P3 | Verify independent hard risk limits and emergency shutdown. |
| ATH-110 | P3 | Reconcile broker-side orders and positions. |
| ATH-111 | P3 | Prevent duplicate orders and verify restart recovery. |
| ATH-112 | P3 | Complete a separate operational readiness and controlled deployment review. |

These are not v1 dependencies. [M8](DELIVERY_PLAN.md#m8--separate-future-release-disabled-by-default)
requires separate approval. The paper deployment must never have a live order path.

## Range and touch forecasts

This extension belongs to phases 1 and 4, starting in sprint 2. IDs continue
the existing sequence, not the delivery order.

**Progress:** ATH-113 and the empirical benchmark for ATH-114 have
[matched historical results](V3_FORECASTS_2026-12-31.md). ATH-056/057/058/069
have baseline estimates only. The volatility
adjustment uses recent observations, not a fitted volatility model. LightGBM,
HAR-RV, GARCH, option-level risk and ATH-115–118 remain planned.
See [validation status](STATUS.md) for test evidence and outstanding work.

| ID | Priority | Development item | Days |
|---|---|---|---:|
| ATH-113 | P0 | Derive normalized upside, downside, range and time of each extreme from subsequent highs and lows. | 1 |
| ATH-114 | P0 | Forecast two-sided touch probabilities at multiple distances; check consistency across levels and horizons. | 2 |
| ATH-115 | P1 | Compare asymmetric target/stop first-hit outcomes; report ambiguous crossings separately. | 2 |
| ATH-116 | P1 | Forecast time to target, retaining windows where the target was never hit. | 2 |
| ATH-117 | P1 | Visualize quantiles and touch probabilities in returns and index points at a supplied decision price. | 2 |
| ATH-118 | P1 | Calibrate predicted intervals on prior forward errors and validate coverage and width on later dates. | 2 |

Use the [range study](TECHNICAL_STUDY.md#range-forecasts) as the benchmark.
Compare median error, pinball loss, interval coverage and width, and touch
Brier scores. A touch is not a first hit or an executable trade.
