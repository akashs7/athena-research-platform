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

From the repository root in a Python 3.12 environment, with the expanded
export under the ignored `data/ml` directory, run

```powershell
python -m pip install -r requirements-ml.txt
python -m research.technical_study data/ml/indmoney-250-20261231-v1 data/ml/technical-study-v1
```

Use a fresh output directory for each run. Open `report.html` locally.
The JSON report records the dataset and script hashes, package versions,
training cutoffs, feature order, refitted twelve-feature logistic weights,
bias and scaling, dates, exclusions and paired intervals. Each horizon has
a Parquet file with out-of-sample calls and realized directions. The ML
packages are optional for recording and paper operation.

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
