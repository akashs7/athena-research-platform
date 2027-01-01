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

## Constituent observations

The [ATH-018 pilot](OPERATIONS.md#nifty-50-constituent-pilot) uses migration
`0012` or creates `indmoney_constituents` on first use. Each live batch
records its request minute, request and receipt times, roster SHA-256,
publication metadata and per-member identifiers, weights, price, previous
close and reported volume. Join only after `observed_at`, not at the request
minute. Quote volume is not a one-minute bar. Missing fields are null, not zero.

After-close OHLCV is archived separately in `indmoney_history_1m` under
`NSE-EQ-<ISIN>`, with `eligible=false`, the source roster digest, symbol,
broker code, weight status and gap audit. These bars do not repair missing
live observations. Do not use a current roster for historical dates or
calculate weighted breadth from a partially weighted session.

### Breadth reports (ATH-037)

Use the exact [dated JSON](OPERATIONS.md#prepare-a-dated-nifty-50-roster) used
by the collector. With `DATABASE_URL` pointing to the market archive, run
the read-only report in a research environment with pandas and a fresh output file:

```sh
python -m research.breadth data/rosters/nifty50-2027-01-06.json live data/breadth-live.json
python -m research.breadth data/rosters/nifty50-2027-01-06.json historical data/breadth-history.json
```

- **Live** compares each observed price with its reported previous close.
  `at` is receipt time. Missing batches are absent; compare `received` with
  `expected`. No live VWAP is inferred from cumulative volume.
- **Historical** compares minute closes with that session's first bar open,
  not the previous close. `at` is the reconstructed bar close, not proof of
  receipt. Missing opening bars exclude the stock for that session. A gap
  invalidates the stock's cumulative VWAP for the rest of the day. The estimate
  uses volume-weighted `(high + low + close) / 3` from completed bars only.
  Conflicting archive versions for a member and roster require review.
- Counts describe covered members. Net breadth is `(advances - declines)/50`;
  the advance/decline ratio is null without declines. The top-five share
  measures concentration of absolute returns and is null for a flat basket.
  Full membership is required for these aggregate features. Published weights
  enable signed net breadth in percentage points and top-five absolute
  contribution share. Above-VWAP participation requires 50 valid estimates.
  Never pool the two reference definitions as one feature.

## Research context

The [opt-in recorder](OPERATIONS.md#indmoney-research-capture) requests only
the completed regular session, not an older backfill. It resolves the nearest
two unexpired NIFTY futures from the session's F&O master and India VIX by
unique NSE index name. It archives returned one-minute OHLCV under
`NIFTY-FUT-YYYY-MM-DD` (contract expiry) and `INDIA-VIX` in `indmoney_history_1m`.
The audit retains the broker code, gap count and `eligible=false` to exclude
these rows from the NIFTY technical dataset. No historical OI is inferred.
Bar timestamps mark the open, not receipt. After-close data cannot establish
intraday availability, and index volume is not traded futures volume.

Live option chains are stored separately. Use `observed_at` as the earliest
possible availability, never the request minute. `previous_oi` is a broker
field, not the preceding minute's observation. Compare matching contract keys
and check for gaps before calculating intraday changes.

## V4 context backfill

The [January 1 run](STATUS.md) used the original V3 eligible dates and index
digests. For each date the nearest two monthly contracts include the expiring
future through the expiry session. Roll on the following session. Resolve
[expired contracts](https://api-docs.indstocks.com/contracts/) by trading
symbol and active contracts from the F&O master. Reject a missing monthly
expiry. Use [one-minute candles](https://api-docs.indstocks.com/historicalData/)
and keep missing bars absent. A zero-volume candle remains an observation.

After deploying the updated recorder, run in a UTF-8 shell on the laptop
after 16:00 IST with no active recorder or other login. The store command
uses one login. Export reads PostgreSQL without accessing INDmoney. Choose a
fresh output folder and keep the original dataset unchanged.

```sh
set -eo pipefail
inventory() {
  python -m research.v4_context data/ml/indmoney-v3 data/ml/technical-study-v3/report.json
}
inventory | ssh -T home-server 'cd ~/athena-postgres/recorder && docker compose exec -T indmoney python -B -m scripts.indmoney_backfill store'
inventory | ssh -T home-server 'cd ~/athena-postgres/recorder && docker compose exec -T indmoney python -B -m scripts.indmoney_backfill export' |
  python -m research.v4_context data/ml/indmoney-v3 data/ml/technical-study-v3/report.json --output data/ml/indmoney-context-review
```

The original laptop folder is `data/ml/indmoney-context-v1`. Each Parquet
file joins to V3 on the exact UTC bar close. For each future, basis in bp is
10,000 times (future close / spot close − 1). Relative volume divides the
current minute by the mean of the preceding 30 consecutive minutes of that
contract. Missing history or a zero denominator yields null. VIX is the
index level divided by 100 and its fractional ten-minute return requires an
unbroken window. No training, scaling or scoring occurs during export.
Do not use audit fields, future expiry outcomes or reserved dates as inputs.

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

`indmoney-technical-v2` adds first-barrier labels, elapsed minutes and exclusion
reasons to the derived rows, plus absolute first-open to last-close movement
in basis points to session metadata. `indmoney-technical-v3` also exports
`max_up_return_*`, `max_down_return_*` (both nonnegative), `future_range_*`
and minutes to the first high and low (`time_to_high_*`, `time_to_low_*`).
These are targets only. The original twelve features are unchanged.
The packager accepts a v1, v2 or v3 stream, never a mixture. Use the updated
historical extractor and a fresh output directory for v3. No new broker
download is needed if the OHLC archive is already complete. Historical `at`
is the bar close, not the time the broker delivered the candle. `fetched_at`
is the archive retrieval time, not proof of decision-time availability.

For the full historical comparison, the server's `validation` container must
include the V3 extractor. From the laptop repository root, use a UTF-8 shell
with `pipefail`, the [study dependencies](TECHNICAL_STUDY.md#reproduce) and
an unused, Git-ignored output directory. This reads the archive, not a live feed.

```sh
set -o pipefail
ssh -T home-server 'cd ~/athena-postgres/worker && docker compose exec -T validation python -B -m research.historical_dataset 2025-09-18 2026-12-31' | python -m research.historical_parquet data/ml/indmoney-v3
```

Check that the pipeline succeeded and `manifest.json` reports
`indmoney-technical-v3`, source `indmoney` and the expected dates. The folder
name alone does not establish the version. The studies require at least 80
eligible index dates, including 30 reserved dates. Compare the inventory
against the [December archive](#december-31-expansion); investigate changes
before comparing scores. If the server returned an older schema, regenerate
from the archived candles using the V3 extractor, not by renaming the export.

For a separate option export pass the date twice and append
`--instrument NIFTY26AUG2523950CE` to the remote command. With a direct
database connection set `DATABASE_URL` to the read-only market archive.
The stream contains derived rows and validation metadata. Verify command
success, the requested dates, manifest hashes and exclusions before use.
Split by entire trading dates and keep future targets outside training inputs.
Overlapping labels represent correlated observations.
