# NIFTY research dataset and signal units

## Score scale

The original trainer fitted fractional forward returns. With a 0.60 absolute
entry threshold, applying tanh directly required a predicted return of about
69.3%. New ridge fits divide training labels by their root mean square (RMS)
before fitting. The intercept and coefficients now share that unit. Recording
`return_rms` alongside each coefficient preserves compatibility with the flat
snapshot format. Multiply the pre-tanh raw score by that value to recover the
predicted fractional return. No mean is subtracted from the target, so a zero
return stays neutral. A 0.60 score now corresponds to about 0.693 training RMS.

This is a conviction scale, not a probability. Historical snapshots retain
their stored values. The fallback, direction-only article study, FinBERT
requirement and paper threshold are unchanged. The existing retrain command
persists a new snapshot visible to the worker. Do not use it for an offline
comparison. The exporter never retrains, writes snapshots or starts trading.

## Technical indicators in nifty-minute-v2

Eight additional inputs use completed one-minute bars and require no volume
or broker history subscription. They appear in the Signals guide, worker
readings, replay chart selector and Parquet feature list. Migration 0008 adds
the nullable `feature_vectors.research_technical` JSON column. Older vectors
retain missing values. Signal snapshots only use features with fitted weights.
The original twelve fallback weights remain 1/12 each.

| Feature | Definition | Interpretation |
|---|---|---|
| `atr_pct` | 100 × Wilder average true range (14) / close | Typical range relative to price |
| `bb_width` | 100 × band width / mean over 20 closes | Compression or expansion |
| `bb_percent_b` | (close − lower band) / band width | 0 at the lower band, 1 at the upper band |
| `roc_10` | 100 × (close / close ten minutes ago − 1) | Signed momentum in percent |
| `di_spread` | +DI minus −DI, Wilder smoothing over 14 periods | Directional pressure in index indicator points |
| `efficiency_ratio` | Absolute ten-minute move / sum of absolute one-minute moves | Near 1 for a consistent trend in either direction |
| `orb_15` | Percentage above the opening high or below the opening low, zero inside | Signed breakout after the first 15 complete minutes |
| `realized_vol_30` | 100 × square root of the sum of 30 squared one-minute log returns | Unannualized realized volatility |

Bollinger bands use two population standard deviations on each side of
the mean. Undefined ratios remain null. Rolling lookbacks restart after
missing minutes. The worker preserves a complete opening range through
later gaps and beyond its 300-bar rolling history. A partial opening
range stays unavailable. These readings appear after the existing
50-bar signal warm-up. Percentage fields use 0.25 for a quarter percent.

Keep v1 and v2 exports separate. Generate a fresh v2 export from the
original observations. The v1 files lack the highs and lows needed to
reconstruct all eight readings.

## Generate the archive

Recorded exports normalize timestamps to UTC. A recorded spot requires
`spot_event <= spot_received <= at`. FinBERT must be available by the decision.
Verified quotes require
`event <= groww_at <= at` and independent evidence `indmoney_at <= at`;
the verified pair is usable only after both receipts. Label maturity is a
future outcome timestamp, not a decision-time input.

Use the project Python environment with PyArrow installed. Set `DATABASE_URL`
to a read-only market database and run from the repository root.

```sh
python -m research.ml_dataset 2026-12-28 2026-12-29 2026-12-30 --output data/ml/dec-sample
```

For a deployed validator containing this code, a laptop can package the JSON
stream directly. Run from a shell that preserves UTF-8. Check the SSH exit
status and that the manifest includes every requested date before use.

```sh
ssh -T home-server 'cd ~/athena-postgres/worker && docker compose exec -T validation python -B -m research.ml_dataset 2026-12-28 2026-12-29 2026-12-30' | python -m research.ml_parquet data/ml/dec-sample
```

Output must be a new directory. Keep it under the Git-ignored `data/` tree.
The manifest records version, ordered feature names, dates, grades, exclusions,
indicator counts, horizon coverage, file SHA-256 digests and a dataset ID.
Use the same dates and feature version across experiments. Freeze split dates
separately before fitting. No credentials, raw news or broker payloads are exported.

## Data contract

- **Rows** contain one nominal UTC decision timestamp per regular-session minute,
  excluding the close. The clock reconstructs receipt-time availability from
  non-simulated Groww observations. It does not reproduce worker commit visibility.
  Features use completed bars and archived FinBERT scores available at that time.
  Missing features stay null. Exclude warm-up and unavailable inputs explicitly.
- **Predictors** are only the indicator columns in the manifest's `features` list.
  Fit transformations on training dates only. Never feed grades, eligibility,
  outcomes, exclusions or baseline scores into the model.
- **Targets** use the observed spot at the decision and exactly 60, 90 or 120
  minutes later. Returns are fractional. Direction is −1, 0 or +1. A missing spot,
  receipt interruption over six seconds in the target interval, or a target at
  or beyond the close leaves the label null. Require `matures_90` at or before
  the training cutoff for a 90-minute fit. Split by whole sessions.
- **Eligibility** requires A or B capture quality, warm indicators, fresh FinBERT
  and a complete target window. Filter on `eligible_90` for the primary direction
  study. Technical counts are diagnostic. Grade C and D rows remain review-only.
  Use A days and independently verified entry and exit evidence for execution studies.
- **Quotes** contain liquid paired options at decision minutes with event and
  receipt times, terms, paise prices and Groww quantities. Both prices must pass
  the independent HTTP check using responses received by the decision. Quantities
  are not independently confirmed by this export. These rows cannot establish
  fills between minutes. Use the original replay archive for execution tests.

The December 28–30, 2026 **v1** export has 1,125 rows, 749/659/569 technical windows at
60/90/120 minutes, four populated technical indicators, no fresh FinBERT input
and no matched option pairs. All three sessions are grade C. Use it to test the
pipeline while collecting more sessions.
