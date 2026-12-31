# XGBoost | Expanding walk-forward | 49.76% accuracy at 90 minutes

[HTML report with charts](2026-12-31-xgboost-expanding-walk-forward-90m-49.76pct.html) | [Study protocol and all models](../docs/TECHNICAL_STUDY.md)

Athena NIFTY training and prediction report | 31 December 2026

XGBoost correctly classified 21,129 of 42,465 non-flat 90-minute moves. Balanced accuracy was 49.32%. The paired interval against the training majority includes zero at every horizon. The results do not establish a reliable directional advantage.

Training started with 40 validated sessions and expanded every five sessions for 36 rounds. Evaluation covered 180 dates from 8 December 2025 through 9 November 2026. The last 30 eligible dates remain reserved.

Each horizon used a separate XGBoost 3.5.0 classifier with 12 technical indicators, 60 trees, maximum depth 3, learning rate 0.05, histogram training and seed 42. Standardization used training rows only.

## Forward predictions

| Minutes | Calls | Accuracy | Balanced accuracy | Gain (pp) | 95% interval (pp) |
| --- | --- | --- | --- | --- | --- |
| 60 | 47,858 | 50.70% | 50.59% | +1.47 | -1.92 to +4.90 |
| 90 | 42,465 | 49.76% | 49.32% | +3.03 | -0.78 to +7.15 |
| 120 | 37,073 | 50.02% | 49.40% | +0.79 | -2.72 to +4.29 |

Accuracy counts individual predictions. Gain compares session-average accuracy against the majority direction learned from earlier dates. Intervals use 2,000 paired bootstrap draws of five-session blocks. Overlapping minutes are correlated.

## 90-minute outcomes

| Actual direction | Predicted down | Predicted up |
| --- | --- | --- |
| Down | 13,100 | 9,073 |
| Up | 12,263 | 8,029 |

The model recognized 59.08% of downward moves and 39.57% of upward moves. Fifteen flat outcomes were excluded. Predictions do not represent executable option trades.

## 90-minute accuracy by 30-session block

| First date | Last date | XGBoost | Training majority |
| --- | --- | --- | --- |
| 2025-12-08 | 2026-02-05 | 47.87% | 41.09% |
| 2026-02-06 | 2026-04-22 | 51.47% | 48.05% |
| 2026-04-23 | 2026-06-18 | 47.59% | 42.60% |
| 2026-06-19 | 2026-08-06 | 50.36% | 48.20% |
| 2026-08-07 | 2026-09-21 | 50.45% | 48.86% |
| 2026-09-22 | 2026-11-09 | 50.78% | 51.56% |

Dataset 1d09569615aacc1a79520e43025da58cd97a167a0e2d29410b35f3b4c13e6502
