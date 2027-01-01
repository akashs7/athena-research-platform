# Athena decision log

Use this file for choices that should survive a change of assistant or
maintainer. See [AGENTS.md](AGENTS.md) for working instructions, the
[delivery plan](docs/DELIVERY_PLAN.md) for sequencing and [STATUS.md](docs/STATUS.md)
for dated observations. Dates below indicate when decisions were recorded.

## D001: Keep the paper deployment separate from live execution

**Accepted · 2026-12-31** · [Release boundaries](docs/DELIVERY_PLAN.md#m8--separate-future-release-disabled-by-default)

The home server records real observations but simulates orders. Keep live
order submission and live trading credentials out of paper services. A model
update, a profitable replay or elapsed observation time must never enable
real orders. Supervised execution would require a separate release, explicit
approval and independent risk and recovery checks.

## D002: Distinguish historical candles from recorded trading opportunities

**Accepted · 2026-12-31** · [Historical archive](docs/HISTORICAL_DATA.md) · [Replay evidence](docs/PAPER_REPLAY_2026-12-30.md)

Backfilled candles can support technical studies but do not reconstruct what
the worker knew, which quotes were executable or when news arrived. Keep
backfills, reconstructed diagnostics and forward observations separate.
Validate quotes independently at entry and exit. Matching a replay verifies
reproducibility, not feed correctness.

## D003: Evaluate forecasts chronologically

**Accepted · 2026-12-31** · [Technical study](docs/TECHNICAL_STUDY.md) · [Promotion criteria](docs/DEVELOPMENT_ROADMAP.md#evidence-for-the-promotion-review)

Use whole-session walk-forward splits, training-only preprocessing and matured
labels. The primary direction horizon is 90 minutes; 60 and 120 are secondary.
Overlapping minute windows are correlated, so estimate uncertainty in session
blocks. Freeze selection criteria before scoring the reserved 30 technical
sessions. After retuning, use fresh dates. The separate forward paper review
requires at least 60 new sessions and more if trades are sparse.

## D004: Separate forecast probabilities from the paper score

**Accepted · 2026-12-31** · [Score units](docs/ML_DATASET.md#score-scale) · [Training and serving](docs/DELIVERY_PLAN.md#signal-weight-experiments-and-ml-training)

The paper threshold of 0.60 is on a conviction scale, not a 60% probability
of success. Evaluate candidate probabilities offline and calibrate only on
earlier out-of-sample forecasts. Keep candidates outside the worker's snapshot
store until reviewed. Do not lower the threshold merely to produce fills.

## D005: Prioritize evidence before model complexity

**Planned · 2026-12-31** · [First 15 items](docs/DELIVERY_PLAN.md#first-15-items) · [Study results](docs/TECHNICAL_STUDY.md)

The best 90-minute model scored 50.14% accuracy and 49.27% balanced accuracy;
the study did not establish a directional advantage. First verify feed
reliability, audit excluded dates and measure accuracy versus coverage. Record
futures, India VIX, option chains and constituents in parallel because missing
decision-time observations cannot be recovered later. Compare feature groups
on matched dates before prioritizing more complex models. BANKNIFTY and
commodities are research extensions, not evidence that NIFTY results transfer.

## D006: Benchmark range forecasts before fitting more complex models

**Accepted · 2026-12-31** · [Range study](docs/TECHNICAL_STUDY.md#range-forecasts) · [ATH-113–118](docs/DEVELOPMENT_ROADMAP.md#range-and-touch-forecasts)

Direction alone cannot describe the path to the close. Measure maximum rise,
maximum fall, total range and terminal return separately. Compare empirical
forecasts within the same time-of-day slot, with and without volatility scaling.
Use common windows so horizon comparisons do not reflect different samples.
This excludes some late-session decisions. Evaluate LightGBM against both
benchmarks before adding it to the prediction path. A touch probability does
not establish which barrier was hit first or whether an option could be traded.

## D007: Share recorder authentication for INDmoney research

**Accepted · 2027-01-01** · [Research capture](docs/OPERATIONS.md#indmoney-research-capture)

A second login can invalidate the recorder's token. Use one login owner and
separate HTTP sessions for independent quotes and optional research. Keep
history requests after close and never retry authentication from research.
Test these additional inputs on matched dates before changing architecture.

## D008: Keep live and reconstructed breadth separate

**Accepted · 2027-01-01** · [Dated rosters](docs/OPERATIONS.md#prepare-a-dated-nifty-50-roster) · [ATH-037](docs/HISTORICAL_DATA.md#breadth-reports-ath-037)

Use membership known by the session open. Today's list cannot establish past
membership. Keep unweighted observations when weights are missing, but never
estimate missing weights or redistribute them across the remaining stocks.

Live quotes include the previous close; archived one-minute candles do not.
Measure live advances at receipt against the previous close and reconstructed
advances at bar close against the session open. These answer different
questions, especially after an overnight gap. Evaluate them separately.
Estimate session VWAP only from consecutive completed bars.

## Updating this log

Append the next stable `D###` with a title, status, date, reason, consequence
and links to evidence or the relevant `ATH-###` item. Use **Planned** for a
proposal and **Accepted** for an agreed constraint. When a decision changes,
mark the old entry **Superseded by D###** and link the replacement back to it.
Keep the original rationale; do not turn this log into a task tracker.
