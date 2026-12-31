# INDmoney historical archive

Use these candles for technical research only. The archive is separate from
the observed Groww index, broker diagnostics, strategy ledger, training
snapshots and session counter. Backfills do not reproduce news availability,
receipt delays, order book depth or executable option quotes.

## December 31 expansion

The server archive covers September 18, 2025 through December 31, 2026.
It contains 118,631 one-minute index candles across 318 returned dates,
including 250 sessions with 375 bars each that passed the checks below.
The separate expired option pilot remains outside this index dataset.
This is an inventory of returned dates, without a claim of calendar completeness.

| Outcome | Dates |
|---|---:|
| Eligible | 250 |
| Outside NSE open, high or low tolerance | 64 |
| Short sessions on October 21, 2025 and November 8, 2026 | 2 |
| Insufficient Groww overlap on December 30, 2026 | 1 |
| NSE reference unavailable on December 31, 2026 | 1 |

Among range failures, 49 involved only the open, seven only the high,
two only the low, five both open and high, and one both open and low.
Every discrepant high was below NSE and every discrepant low was above it.
The median absolute first-open to last-close change was 38.1 basis points
for accepted days and 45.9 for the 66 rejected full days. Exclusions
may bias the [technical study](TECHNICAL_STUDY.md). Preserve the original
snapshot when revalidating dates.

## Ingest after close

After deploying this revision, run from `~/athena-postgres/recorder` on the
server. Each invocation authenticates with the existing mounted credentials.
[INDmoney token rules](https://api-docs.indstocks.com/faq) allow one current
TOTP token. Run outside the recorder window and allow at least 60 seconds
between logins. Never generate another token while recording.

```sh
docker compose exec -T indmoney python -B -m scripts.indmoney_history 2026-11-18 --through 2026-12-31 --store
```

To expand backwards to a target within a bounded date range, use
`2025-09-01 --through 2026-12-31 --store --target 250` as the arguments.
This counts the latest eligible version of each index date, skips already
archived dates except those missing the NSE report, and fails if the range
runs out. Use an explicit date without the target to recheck a failed day.
For the expanded export use `2025-09-18 2026-12-31` in the worker command below.

Omit `--store` for an availability probe of up to seven days. Stored requests
page in seven-calendar-day windows. For expired options use an exact
[expired trading symbol](https://api-docs.indstocks.com/contracts/), for example
`2026-08-24 --option NIFTY26AUG2523950CE --store`. The
[history API](https://api-docs.indstocks.com/historicalData/) takes epoch
milliseconds in requests and returns candle opens in seconds.

Migration 0009 creates `indmoney_history_1m`. The importer can also create
this table when absent. Each row holds one instrument-day of normalized
one-minute candles, retrieval time, validation results and a SHA-256 digest.
Reimporting the same content and audit is idempotent. Changed candles or
audits create a new version. Exports select the latest version and pin its
digest in the manifest. A failed request can be resumed by rerunning the
range. Review the list of returned dates against the exchange calendar.
Missing whole days cannot be inferred from an empty broker response.

## Eligibility

- Regular NIFTY sessions use 09:15 inclusive to 15:30 exclusive in IST.
  Discard and log out-of-session times. Special sessions require separate
  review. Reject invalid OHLC, negative volume and duplicate minute stamps.
- Require 375 valid candles. Compare open, high and low to the NSE daily
  report at five basis points. Report the last continuous candle against
  the official closing calculation separately. Missing NSE evidence blocks
  eligibility. Recheck by importing that date after publication.
- Where Groww samples exist, require at least 95% matched minutes, no sampled
  minute close beyond five basis points and no ticks outside the corresponding
  historical range. Preserve excluded dates in the manifest.
- A historical direction label uses the exact close 60, 90 or 120 minutes
  after the feature close. Missing intermediate minutes invalidate labels.
  A fresh sequence needs 50 bars of warm-up. Use only the manifest feature
  list and filter on the horizon's eligibility flag. No FinBERT, reconstructed
  sentiment or fabricated volume goes into these twelve technical inputs.
  The expired option sample is diagnostic and excluded from index training.

## Derived Parquet export

With the updated worker deployed, run this pipeline in a shell that preserves
UTF-8 on the laptop. Keep the output in an unused Git-ignored directory.

```sh
set -o pipefail
ssh -T home-server 'cd ~/athena-postgres/worker && docker compose exec -T validation python -B -m research.historical_dataset 2026-11-18 2026-12-31' | python -m research.historical_parquet data/ml/indmoney-review
```

For a separate option export pass the date twice and append
`--instrument NIFTY26AUG2523950CE` to the remote command. With a direct
database connection set `DATABASE_URL` to the read-only market archive.
The stream contains derived rows and validation metadata. Verify command
success, the requested dates, manifest hashes and exclusions before use.
Split by entire trading dates and keep future targets outside training inputs.
Overlapping labels represent correlated observations.
