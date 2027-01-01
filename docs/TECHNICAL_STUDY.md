# NIFTY training and prediction report

**Logistic regression · Rolling 60-session walk-forward · 50.14% accuracy at 90 minutes**

This was the highest primary-horizon accuracy. Balanced accuracy was 49.27%.
The results do not establish a reliable edge. The final holdout remains unscored.

[Logistic regression charts](../reports/2026-12-31-logistic-regression-rolling60-walk-forward-90m-50.14pct.html) · [Reproduction steps](#reproduce)

[XGBoost · Expanding walk-forward · 49.76% accuracy at 90 minutes](../reports/2026-12-31-xgboost-expanding-walk-forward-90m-49.76pct.md) · [XGBoost charts](../reports/2026-12-31-xgboost-expanding-walk-forward-90m-49.76pct.html)

This laptop-only comparison uses [INDmoney technical features](HISTORICAL_DATA.md).
The 90-minute direction is primary. The 60- and 120-minute results are
secondary. No strategy weights, worker settings or trading controls are written.

## December 31, 2026 results

Dataset `1d09569615aacc1a79520e43025da58cd97a167a0e2d29410b35f3b4c13e6502`
contains 66,500, 59,000 and 51,500 eligible windows respectively. All 30 pilot
index sessions matched their earlier derived rows. Of 250 accepted sessions,
40 seeded training, 180 supplied forward predictions from December 8, 2025
through November 9, 2026, and 30 from November 11 through December 29, 2026
were reserved. Refit count was 36 per horizon.

| Model | Walk-forward training | 60 min | 90 min | 120 min | 90 min balanced |
|---|---|---:|---:|---:|---:|
| Training majority | Expanding | 49.23% | 46.73% | 49.23% | 45.61% |
| Ridge | Expanding | 48.84% | 47.92% | 48.16% | 47.21% |
| Logistic regression, 4 indicators | Expanding | 49.66% | 49.36% | 50.03% | 48.85% |
| Logistic regression, 12 indicators | Expanding | 50.05% | 49.84% | 50.21% | 49.32% |
| Logistic regression, 12 indicators | Rolling, up to 60 sessions | 50.18% | **50.14%** | 50.90% | 49.27% |
| XGBoost | Expanding | 50.70% | 49.76% | 50.02% | 49.32% |
| Scored minutes | | 47,858 | 42,465 | 37,073 | |
| Flat minutes excluded | | 22 | 15 | 7 | |

At 90 minutes, 20,292 outcomes rose and 22,173 fell. The training majority
changed between folds. Always predicting down would have scored 52.21% on
this sample with 50% balanced accuracy. None of the candidates demonstrated
a reliable directional advantage. Keep paper weights unchanged.

Adding eight inputs gained 0.48 percentage points on a session-average basis
(95% interval −1.56 to +2.42). Opening range breakout contributed +0.52
points and realized volatility +0.47 in individual ablations, both uncertain.
Ten-minute rate of change contributed +0.27 points (+0.10 to +0.44) before
adjusting for multiple comparisons. Retest on new dates before selection.

On the same 100 later evaluation sessions, twelve-feature logistic models
trained on 30, 60, 90, 120 and all prior dates scored 50.54%, 50.32%,
50.26%, 49.15% and 50.03% respectively by session. More training history
did not consistently improve direction. Check the impact of excluded days
and compare decision-time context on independently verified recordings.

## Reproduce

From the repository root, activate a Python 3.12 virtual environment and
install the offline dependencies with `python -m pip install -r requirements-ml.txt`.
Prepare the [V3 export](HISTORICAL_DATA.md#derived-parquet-export) once.
For a matched rerun, retain the original V1 dataset and report and use two
fresh output directories. Run this from the repository root.

```sh
python -m research.matched_study data/ml/indmoney-250-20261231-v1 data/ml/technical-study-v1/report.json data/ml/indmoney-v3 data/ml/technical-study-v3 data/ml/range-study-v1
```

This command compares the source digests, audit records and window counts
for every index date before loading V3. It verifies the original development,
excluded and reserved dates and compares all V1 columns on development rows
exactly before fitting. It then checks both reports against the verified split.

For independent runs without the V1 comparison, the two commands are

```sh
python -m research.technical_study data/ml/indmoney-v3 data/ml/technical-study-v3
python -m research.range_study data/ml/indmoney-v3 data/ml/range-study-v1
```

| Study | Outputs | First check |
|---|---|---|
| Direction and calibration | `report.html`, `report.json`, `predictions-{h}.parquet` | Compare raw and calibrated Brier scores on matched rows. |
| Range and touch probabilities | `range-report.html`, `range-report.json`, `range-predictions.parquet` | Compare both methods at 90 minutes on identical windows. |

Verify that `dataset_id`, `development` and `reserved` agree across reports.
Window counts can differ **between** studies: the direction baseline excludes
flat returns, while the range study requires positive volatility and eligibility
at all three horizons.

To revisit the dated direction baseline, use the original
`data/ml/indmoney-250-20261231-v1` input with the technical study only.
V1 has no intrawindow extrema. Never overwrite the published reports.

## Raw probability diagnostics (ATH-001, ATH-002, ATH-004)

New runs add `train_through` and `p_up_logistic_4`, `p_up_logistic_12`,
`p_up_rolling60`, `p_up_xgboost` to each horizon's prediction Parquet file.
Join the model name and training cutoff to that run's fold metadata, dataset
ID, package versions and script hash. The DOWN probability is `1 - p_up`.
Ridge predicts a return, not a class probability. Hard calls remain unchanged.

Open **Raw forecast confidence** in `report.html` or inspect `confidence`
under each horizon in `report.json`. Compare mean confidence with observed
accuracy, call counts, unique sessions and coverage. Confidence is the larger
class probability. Bands include their lower endpoint and only the final band
includes its upper endpoint. Coverage uses all scored non-flat windows, not
all market minutes. Top 1/5/10/20% groups use the full evaluation ranking
including cutoff ties, so they may be larger than requested. They are
retrospective diagnostics, not thresholds available at prediction time.

Brier score and log loss measure UP probability error (lower is better).
ROC-AUC measures ranking and is unavailable for a single observed class.
Empty bands have no accuracy estimate. These uncalibrated probabilities are
not the paper score or the chance of a profitable option trade. The dated
reports above have not been regenerated.

## Calibration, exclusions and movement targets

The [historical exporter](HISTORICAL_DATA.md#derived-parquet-export) and
study accept existing v1 datasets. Use v2 or later for first-hit targets
and session movement comparisons. Keep the original reports for comparison.

- **ATH-003:** `platt_<model>` and `isotonic_<model>` give calibrated UP
  probabilities. Each refit uses only prior forward predictions with mature
  labels. Until both classes have appeared, calibrated columns are null.
  Compare raw, logistic scaling of clipped log odds and isotonic regression
  using Brier score and log loss on identical rows under `calibration`.
  No calibration method is selected automatically.
- **ATH-005:** `selection_audit` counts all exclusion flags (possibly overlapping).
  It compares median absolute open-to-close moves only on full sessions through
  the last development date. It reports how many have measurements; missing
  v1 movement metadata is not zero. This diagnoses selection, not causation.
- **ATH-007:** the movement study labels returns within ±0.20% inclusive
  neutral, including flat windows. Larger moves use their direction.
- **ATH-008:** v2 starts at the decision close. The symmetric distance is
  `close × realized_vol_30 / 100 × sqrt(horizon_minutes / 30)`. Examine the
  next candle through the horizon inclusive. The first upper/lower touch wins;
  neither touch means neutral. Exclude same-minute double hits, nonpositive
  or missing volatility and incomplete paths. `barrier_minutes_*` measures
  elapsed minutes, not an executable fill time. Use the full horizon for
  training maturity even on early hits.

For each target the study fits expanding logistic regression with and without
neutral training rows and compares accuracy on the **same** eligible evaluation
rows including neutral outcomes. The binary model cannot predict neutral.
`movement` includes class counts, skipped calls when training lacks both
directions and excluded windows. These scores are not directly comparable with
the original conditional non-flat accuracy or with option P&L.

## Range forecasts

Run the [V3 study commands](#reproduce) above. The examples below describe
field meanings, not measured performance.

For 60, 90 (primary) and 120 minutes, measure the maximum rise and fall
from the entry close using subsequent candle highs and lows, including the
last minute. Both magnitudes start at zero. Ties use the first minute,
including entry at minute zero. Range is their sum. Final return is signed.
All are fractional returns: multiply by the entry price to obtain points.
An ambiguous first hit does not invalidate the observed high and low.

The runner uses the existing 30-date holdout, 40-date warm-up and five-date
refits. It compares **historical** quantiles in the same half-hour UTC slot
with **volatility_scaled** quantiles of past movements divided by their own
trailing 30-minute volatility and multiplied by current trailing volatility.
Both methods use only windows eligible at all horizons with positive volatility.
This excludes late entries even for the shorter horizons. A common historical
sample keeps touch probabilities consistent across horizons and distances.

`range-predictions.parquet` contains one row per decision and method, with
training cutoff, historical sample count, realized targets and forecast
quantiles (10/25/50/75/90%). Touch probabilities count moves at least
10, 25, 50, 75 or 100 basis points in each direction. Both sides can be
touched; these are neither first-hit probabilities nor trade outcomes.
`range-report.json` compares mean absolute error of the median forecast,
pinball losses, coverage and width of the nominal
80% interval and per-level Brier scores. `touch_rates` gives the average
predicted probability and observed frequency at each distance.
`scaled_minus_historical` pairs the same decisions across methods and compares
session-average absolute errors and mean pinball losses across five quantiles.
Negative differences favor scaling. Intervals use 2,000 circular bootstrap
draws of five consecutive sessions. These intervals quantify uncertainty in
the comparison. The 80% forecast interval describes the predicted price move.
Overlapping windows cannot establish profitability.

For example, at an entry price of 25,000, `max_up_return_90_q50 = 0.004`
means a median maximum rise of 100 points. `max_down_return_90_q50 = 0.002`
means a median maximum fall of 50 points. Neither is a closing-price forecast.
Use `return_90_q50` for that. The two marginal medians need not add up to
`future_range_90_q50`. `max_up_return_90_touch_25bp` estimates the chance
of reaching at least 62.5 points above entry during the window.

In `results`, compare `historical` and `volatility_scaled` under `horizons`
→ `90` → `max_up_return` or `max_down_return`. Lower `median_mae`, `pinball`
and `touch_brier` are better. Read `coverage80` alongside `width80`: an
interval can cover more observations simply by getting wider.

## V4 feature comparisons

[V4.1, V4.2 and an exploratory combined run](V4_FORECASTS_2027-01-01.md)
are complete. V4.3–V4.6 remain planned. Each of
V4.1–V4.5 adds **one group** to the original technical inputs, not to the
previous experiment. Keep model settings, labels and refit dates fixed within
each pair. Retain the unchanged V3 range forecasts as separate benchmarks.

| Experiment | Additional inputs | Required evidence |
|---|---|---|
| V4.1 | Futures relative volume and spot basis | Contract expiry, roll rule and aligned bars |
| V4.2 | India VIX level, changes and volatility regime | Verified instrument and complete bars |
| V4.3 | [Breadth and concentration](HISTORICAL_DATA.md#breadth-reports-ath-037) | Compare receipt-based previous-close breadth separately from reconstructed open-relative breadth and VWAP |
| V4.4 | Put-call ratios, OI concentration and intraday changes | Same-contract observations and documented strike coverage |
| V4.5 | ATM IV, skew, term structure, spreads and displayed size | Matched expiries, valid quotes and receipt times |
| V4.6 | Groups selected on earlier development sessions | Freeze selection before evaluating on later, unused dates |

Rerun the baseline on each group's exact training and evaluation windows.
Report lost sessions and minutes, paired session-block uncertainty and results
by market regime. Do not rank groups scored on different cohorts by raw score.
Treat backfilled bars as reconstruction only; use completed bars and disclose
assumed latency. For prospective studies, require observations available by
decision time. Never backfill missing option snapshots from later quotes.
Keep the 30 reserved V3 dates outside these experiments.

At 90 minutes, exploratory targets are directional accuracy above both 54%
and the majority baseline, ROC-AUC above 0.55, and mean absolute errors below
10.5 bp for maximum rise and 11.5 bp each for maximum fall and total range.
For nominal 80% intervals, examine 78–82% coverage alongside width and pinball
loss. These are research goals, not trading thresholds or evidence of profit.

## Evaluation protocol

1. Verify the manifest and file hashes. Select only accepted 375-minute
   index dates. Reserve the latest 30 before reading development features.
   Require at least 80 eligible dates to start. Reject mismatched clocks,
   nonfinite inputs and late or inconsistent labels.
2. Use whole sessions. Begin with 40 training dates and predict the next
   five. Add those dates only after their labels mature and refit. Same-day
   labels and the overnight boundary keep training outcomes outside each
   evaluation block. Fit standardization on training rows only.
3. Compare the training majority, ridge regression on returns, logistic
   direction models with four and twelve inputs, and a 60-tree depth-three
   XGBoost classifier. The first four inputs are EMA spread, centered RSI,
   normalized MACD histogram and ADX strength. A rolling logistic model
   uses up to the most recent 60 training dates. For learning curves compare
   30, 60, 90, 120 and expanding windows on the same later sessions.
4. Score non-flat labels only. Coverage is the fraction of eligible
   windows with non-flat labels. This is conditional directional accuracy.
   Flat outcomes cannot be predicted away at decision time. Compare balanced
   accuracy as a check against a persistent up or down bias.
5. For the primary horizon refit without each indicator in turn. Positive
   differences favor including it. Average paired differences across
   sessions, with 2,000 circular bootstrap draws of five-date blocks.
   Intervals are exploratory and unadjusted for multiple comparisons.
   Minute labels overlap heavily. They cannot be counted as independent bets.

These results exclude sentiment, broker latency, spreads, fill timing,
slippage and costs. Historical selection depends on whole-day validation.
The 30 dates reserved here are outside this experiment's fitting and scoring.
Some were previously examined for feed quality. Before any model promotion,
freeze selection rules, confirm performance on new observations, and
test execution separately with independently validated option quotes.
