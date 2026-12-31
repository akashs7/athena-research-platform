# NIFTY V3 forecast evaluation · 31 December 2026

**Volatility scaling improved total-range forecasts. Directional confidence
remained unreliable.** Continue offline range research and keep paper weights
and entry rules unchanged. These index outcomes provide no evidence of option fills.

## Sample and reproduction

The [matched study](TECHNICAL_STUDY.md#reproduce) used dataset
`1a5dd525e9417da52c16c1e3677ed91ad12b7cac7493702e7dc47ec1d17c98d8`.
The read-only extraction selected the original V1 source digests for 318
dates. All V1 columns matched on 82,500 development rows. Of 250 eligible
dates, 40 seeded training and 180 supplied forward results from 8 December
2025 through 9 November 2026. Refits occurred every five sessions.
The original 30 reserved dates from 11 November through 29 December 2026
were excluded from fitting, calibration, selection and scoring.

The 68 exclusions comprise 64 NSE range discrepancies, two short sessions,
one failed Groww overlap check and one unavailable NSE file. Through the
development cutoff, the median absolute open-to-close move was 37.61 basis
points on 220 accepted dates versus 45.19 on 61 full rejected dates.
This sample may underrepresent larger moves.

## Direction and confidence

Predictions matched V1 at all horizons, with 47,858, 42,465 and 37,073
non-flat outcomes at 60, 90 and 120 minutes. The primary horizon was 90 minutes.

| Model | Accuracy | Balanced | ROC-AUC | Calls at ≥60% raw confidence | Coverage | Accuracy on those calls |
|---|---:|---:|---:|---:|---:|---:|
| Logistic, four inputs | 49.36% | 48.85% | 0.477 | 392 | 0.92% | 44.39% |
| Logistic, twelve inputs | 49.84% | 49.32% | 0.489 | 2,273 | 5.35% | 48.13% |
| Logistic, rolling 60 | 50.14% | 49.27% | 0.485 | 7,073 | 16.66% | 50.76% |
| XGBoost | 49.76% | 49.32% | 0.486 | 4,512 | 10.63% | 46.34% |

The retrospectively highest-confidence tenth of rolling calls averaged
67.94% confidence and 52.86% accuracy (4,247 windows across 136 dates).
The ranking uses the entire evaluation distribution. It cannot set an
entry threshold in advance. The 60% diagnostic uses the predicted class
probability and is separate from the worker conviction score.

### Calibration at 90 minutes

The first five dates supplied the initial calibration history. All methods
were scored on the same subsequent 41,286 calls across 175 dates. Lower
Brier scores are better. Assigning 50% UP probability every time scores 0.25000.

| Model | Raw | Platt | Isotonic |
|---|---:|---:|---:|
| Logistic, four inputs | 0.25162 | 0.25162 | 0.25274 |
| Logistic, twelve inputs | 0.25261 | 0.25140 | 0.25297 |
| Logistic, rolling 60 | 0.25537 | 0.25191 | 0.25384 |
| XGBoost | 0.25614 | 0.25140 | 0.25414 |

Platt scaling reduced the observed error for XGBoost and rolling logistic
regression. None beat the constant 50% reference. Keep calibration exploratory.

### Movement labels

Each majority baseline predicts the most frequent training class for that fold.
The first-hit target predicts upper, lower or neither barrier. It is distinct
from the fixed neutral band of ±0.20% at the end of the window.

| Minutes | Windows | Neutral model | Neutral majority | First hit model | First hit majority |
|---|---:|---:|---:|---:|---:|
| 60 | 47,880 | 72.21% | 72.61% | 42.63% | 39.32% |
| 90 | 42,480 | 63.15% | 63.65% | 41.49% | 38.29% |
| 120 | 37,080 | 56.20% | 57.02% | 41.03% | 36.37% |

There were no ambiguous double hits or skipped eligible windows. At 90 minutes
16,501 windows touched neither barrier. Check class-specific performance
before interpreting first-hit accuracy as evidence of directional skill.

## Range and touch forecasts

Each method scored 37,080 identical windows across 180 dates, requiring
positive trailing volatility and complete outcomes at all three horizons.
This omits later entries. Errors are mean absolute errors of the median
forecast in basis points of entry. One basis point equals 0.01%.

| Minutes | Historical total-range error | Scaled total-range error | Historical 80% coverage | Scaled 80% coverage |
|---|---:|---:|---:|---:|
| 60 | 12.30 | 10.33 | 73.65% | 77.86% |
| 90 | 15.65 | 13.04 | 72.42% | 77.22% |
| 120 | 18.52 | 15.60 | 72.14% | 77.58% |

| 90-minute target | Historical error | Scaled error | Scaled minus historical, 95% interval | Mean pinball loss, historical → scaled |
|---|---:|---:|---:|---:|
| Maximum rise | 12.11 | 11.71 | −0.41 [−0.94, +0.07] | 4.43 → 4.11 |
| Maximum fall | 13.39 | 13.08 | −0.31 [−0.81, +0.17] | 4.83 → 4.71 |
| Total range | 15.65 | 13.04 | −2.61 [−3.98, −1.40] | 5.63 → 4.76 |
| Final return | 19.51 | 19.53 | +0.02 [−0.05, +0.10] | 7.17 → 7.04 |

Intervals use 2,000 paired bootstrap draws of five-session blocks. The
total-range error fell by 16.7%. The mean 90-minute interval width increased
from 37.97 to 39.32 bp as coverage improved. The separate upside and downside error
intervals include zero. These exploratory comparisons share overlapping
windows and are unadjusted for multiple tests.

At 90 minutes the scaled method estimated a 25 bp upward touch on average
25.26% of the time versus 23.47% observed. It estimated a downward touch
27.39% of the time versus 28.35% observed. Brier scores improved from
0.1811 to 0.1634 for rises and 0.2081 to 0.1938 for falls. Touch probabilities
were monotone across distances and horizons. Both sides can be touched.

**Next experiment (ATH-118).** Calibrate the scaled range intervals using
earlier forward errors. Evaluate subsequent coverage together with width
and pinball loss on development dates. Leave the reserved dates out of
selection. Independent feed verification (ATH-006) remains open.
