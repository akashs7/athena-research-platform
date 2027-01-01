# NIFTY futures and India VIX experiments · 1 January 2027

[Download the HTML comparison dashboard](../reports/2027-01-01-v4-walk-forward-xgboost-india-vix-90m-51.20pct.html)
and open it locally to explore all four feature sets and three horizons.

**Keep V3 as the reference.** The best observed 90-minute direction result was
51.20% for XGBoost with India VIX. Accuracy fell to 44.59% when raw confidence
was at least 60%. No feature group demonstrated a dependable improvement in
direction, probability calibration, first-hit prediction or total range.

## Matched development sample

The [V3 study](V3_FORECASTS_2026-12-31.md) and [context backfill](HISTORICAL_DATA.md#v4-context-backfill)
supply the two immutable inputs. The runner checked dataset hashes, source
digests, split identity and exact UTC close times. All 220 development dates
and eligible windows were retained. The first 40 dates seeded training.
The next 180 supplied 36 five-session evaluation blocks. The original 30
reserved dates were excluded from development, calibration and scoring.
All original direction calls, probabilities and both range benchmarks reproduced.

| Experiment | Inputs |
|---|---|
| V3 | 12 technical indicators |
| V4.1 | V3 plus front and next futures basis and trailing relative volume |
| V4.2 | V3 plus India VIX level and ten-minute return |
| Combined | All 18 inputs, exploratory only |

Backfilled bars assume availability immediately after their close. These
experiments cannot establish real-time availability or executable option
returns. The combined experiment used the same development dates. It does
not qualify as the later V4.6 selection test.

## Direction

| XGBoost inputs | 60 min | 90 min | 120 min | 90 min balanced | 90 min ROC-AUC |
|---|---:|---:|---:|---:|---:|
| Technical | 50.70% | 49.76% | 50.02% | 49.32% | 0.486 |
| + Futures | 51.30% | 50.52% | 51.09% | 50.25% | 0.499 |
| + India VIX | 50.38% | 51.20% | 51.87% | 50.27% | 0.503 |
| + Both | 51.10% | 50.51% | 53.04% | 49.78% | 0.492 |
| Non-flat predictions | 47,858 | 42,465 | 37,073 | | |

At 90 minutes, V4.2 gained 1.44 percentage points over technical XGBoost
(95% interval −1.52 to +4.41). It scored 51.56% in lower volatility and
50.91% in higher volatility, split by each fold's training median of trailing
30-minute realized volatility. Down moves accounted for 52.21% of all calls.

The combined 120-minute result gained 3.02 points over technical XGBoost
(−0.35 to +6.89). Always predicting down scored 52.79%. This secondary
result needs confirmation on fresh dates. Intervals pair session-average
differences over 2,000 circular bootstrap samples of five-session blocks.
They are exploratory and unadjusted for multiple comparisons.

| 90-minute inputs | Ridge | Logistic | Rolling logistic | Neutral | First hit |
|---|---:|---:|---:|---:|---:|
| Technical | 47.92% | 49.84% | 50.14% | 63.15% | 41.49% |
| + Futures | 48.34% | 49.65% | 49.84% | 63.22% | 41.24% |
| + India VIX | 48.50% | 50.19% | 50.21% | 62.54% | 41.42% |
| + Both | 49.87% | 50.56% | 50.04% | 62.18% | 41.33% |

The last two columns use three-class logistic models on 42,480 windows,
including flat outcomes. The training majority scored 63.65% for neutral
and 38.29% for first hit. The added features did not improve first-hit accuracy.

## Confidence and calibration

| 90-minute XGBoost | ≥60% coverage | Accuracy on those calls | Raw Brier | Platt | Isotonic |
|---|---:|---:|---:|---:|---:|
| Technical | 10.63% | 46.34% | 0.25614 | 0.25140 | 0.25414 |
| + Futures | 30.36% | 50.32% | 0.26102 | 0.25409 | 0.25960 |
| + India VIX | 11.84% | 44.59% | 0.25326 | 0.25144 | 0.25334 |
| + Both | 31.96% | 49.53% | 0.25969 | 0.25141 | 0.25359 |

Only earlier out-of-sample calls fit each calibrator. Scores use the same
41,286 calls over 175 dates. Lower is better. None of the 90-minute
classifiers beat the constant 50% probability reference of 0.25000.

## Range forecasts

The V3 benchmarks do not take extra predictors. A separate multi-output
tree of depth four with at least 500 training windows per leaf grouped
similar inputs. Each leaf used earlier empirical distributions for all
targets and horizons, keeping the same samples across touch distances.
This exploratory model had identical settings for all four feature sets.

| 90-minute method | Rise MAE (bp) | Fall MAE (bp) | Total range MAE (bp) | 80% coverage |
|---|---:|---:|---:|---:|
| Historical | 12.11 | 13.39 | 15.65 | 72.42% |
| Volatility scaled | 11.71 | 13.08 | 13.04 | 77.22% |
| Technical tree | 11.77 | 13.00 | 12.99 | 73.70% |
| + Futures | 11.95 | 13.22 | 13.30 | 72.87% |
| + India VIX | 11.88 | 13.20 | 13.23 | 73.19% |
| + Both | 12.01 | 13.49 | 13.43 | 72.37% |

Each method used 37,080 matched windows. The technical tree reduced total
range error by only 0.05 bp versus volatility scaling (−0.52 to +0.45 bp)
and covered fewer outcomes. Prioritize interval calibration on the unchanged
scaled benchmark (ATH-118) and prospective V4 data quality.

## Reproduce locally

Use Python 3.12 with `requirements-ml.txt` and a fresh output directory.

```sh
python -m research.v4_study data/ml/indmoney-v3 data/ml/indmoney-context-v1 data/ml/technical-study-v3 data/ml/v4-experiments-v1
python -m research.v4_report data/ml/v4-experiments-v1
```

Open `report.html` for all horizons or inspect `report.json` for input IDs,
code hashes, versions, uncertainty, regime scores, touch rates and calibration.
The prediction Parquet files stay in the ignored output directory.
