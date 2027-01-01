# Project Status

## 1 January 2027 · Recorder and roster preflight (ATH-006, ATH-014–018)

Conflicting pilots now skip all optional collection for that session. A
failed stream start leaves HTTP polling available and a failed reader start
stops the writer. Regression tests cover both paths and login rejection.

Both laptop and recorder timed out on the primary roster URL. The
[NSE fallback](OPERATIONS.md#prepare-a-dated-nifty-50-roster) returned HTTP
200 with 50 unique EQ symbols and 50 unique ISINs on both hosts, with the
same SHA-256 prefix `f5ba4027d935`. This checks format and connectivity only.
Review a new pre-open file for the approved constituent session.

Read-only preflight found both recorder services running, pilot switches
off or unset and the paper worker paused and flat with no queued commands.
Local package preview and SQLite migration round trip passed. No deployment
or pilot activation. Recheck all guards at rollout, release with pilots off
and request a single option-chain session before futures or equity pilots.

## 1 January 2027 · Roster preparation and breadth (ATH-018, ATH-037)

Implemented [pre-open and archived roster preparation](OPERATIONS.md#prepare-a-dated-nifty-50-roster)
and separate [breadth reports](HISTORICAL_DATA.md#breadth-reports-ath-037).
Offline fixtures verified publication cutoffs, weight matching, receipt times,
missing bars and unchanged earlier features after adding later bars. Public
CSV requests timed out; live schema and availability remain unverified.
No automatic weight feed, scheduled task, deployment or V4.3 result. Next
review a sourced 50-member file and validate coverage on an approved session.

## 1 January 2027 · NIFTY 50 constituent collection (ATH-018)

Implemented a [one-session collector](OPERATIONS.md#nifty-50-constituent-pilot)
for live equity snapshots and separate after-close one-minute candles.
Offline tests simulated 375 requests, including a partial quote batch, a
response at the closing cutoff, and missing history. Migration `0012` passed
an in-memory SQLite upgrade and rollback. No deployment or live equity check.
Next obtain a dated roster, verify all 50 NSE mappings and measure coverage
on an approved session. Missing weights preclude weighted analysis.

## 1 January 2027 · Futures open interest capture (ATH-014)

Implemented an opt-in, date-limited [futures WebSocket pilot](OPERATIONS.md#nifty-futures-open-interest-pilot).
Offline tests verified shared depth and full subscriptions across reconnects,
raw duplicate retention, zero versus missing OI, and separate storage.
Migration `0011` passed an in-memory SQLite upgrade and rollback check.
Not deployed. Confirm account support, actual update frequency and storage
growth on a separate session after the chain pilot. No historical OI inferred.

## 1 January 2027 · Track A pilot preparation (ATH-006, ATH-016/017, ATH-033)

Added a [one-session setting and automated coverage report](OPERATIONS.md#one-session-pilot-checklist)
for the proposed 4 January pilot. Local checks: 215 Python tests passed,
session metrics and rollout shell syntax passed, and the deployment preview
built without SSH. These checks do not establish server state or live coverage.
Compare with the 1 January research-off baseline after the pilot. Keep
futures WebSocket OI and constituent subscriptions separate from this first test.

## 1 January 2027 · Matched V4 development results

[ATH-032/050 comparison](V4_FORECASTS_2027-01-01.md) reproduced V3 and
tested futures, India VIX and both on 180 forward dates. No eligible
development windows were lost. The original 30 reserved dates remain unscored.
XGBoost with VIX reached 51.20% at 90 minutes, but the paired improvement
interval included zero. None of the added inputs improved the technical
tree's total range or first-hit accuracy at the primary horizon.

Verified predictions, calibration rows, original range metrics and training
cutoffs. The suite passed 212 tests with one skip. Keep the paper score
unchanged. Next evaluate ATH-118 and verify prospective capture (ATH-006).

## 1 January 2027 · V4 futures and India VIX backfill

ATH-014/015 and ATH-033. The [context archive](HISTORICAL_DATA.md#v4-context-backfill)
matched all 250 eligible V3 sessions from September 18, 2025 to December 29,
2026. The server stored 281,242 one-minute candles in 750 instrument-days.
The derived laptop dataset ID is
`3b250b45da99ea5ae6d72a1c41f7c3c81ed3362a6c1b23e072a45ee925d1c74a`.

| Series | Bars | Full dates | Positive volume minutes |
|---|---:|---:|---:|
| Front NIFTY future | 93,750 | 250 | 93,750 |
| Next NIFTY future | 93,750 | 250 | 89,943 |
| India VIX | 93,742 | 242 | Not applicable |

The eight absent VIX observations were all at 09:15 IST in 2026 on July 17,
August 6, 17 and 21, and September 1, 4, 15 and 18. They remain missing.
All six features were present after warm-up on 58,520 / 51,920 / 45,320
eligible development windows at 60 / 90 / 120 minutes. Checks covered source
digests, monthly rolls, file hashes, and exact clocks on all 82,500
development rows. The 30 reserved sessions were packaged but not scored.

Next compare V4.1 and V4.2 separately on matched dates. Historical OHLCV
has no futures OI or receipt times. The live chain pilot and ATH-006 remain open.

## 1 January 2027 · After-hours INDmoney capability check

ATH-006 and ATH-014–017. At 20:03 IST the read-only probe used one login
after checking the recorder was idle. No raw responses were persisted.
Today's independent recorder had 7,500 snapshots, a median interval of
3.0 seconds and no consecutive gap over six seconds with research off.
This measures cadence only. Independent price reconciliation remains open.

| Probe | Result |
|---|---|
| NIFTY chains expiring January 5 and 12 | 21 matched call-put pairs each. All 84 legs had nonzero OI, volume, IV, delta, gamma, theta, vega and top bid and ask prices. |
| January 1 futures expiring January 25 and February 23 | 375 one-minute candles each, with positive volume in 375 and 359 minutes respectively. |
| Expired NIFTY September 30, 2025 future on September 18, 2025 | 375 one-minute bars, all with positive volume. |
| India VIX on January 1, 2027 and September 18, 2025 | 375 one-minute bars each. The unique NSE master match was `NIDX_40000107`. Volume was zero. |

The sampled candles had no `oi` field. Historical futures volume and VIX
are candidates for V4.1 and V4.2. Verify coverage by contract and date
before expanding. After-hours chain snapshots do not establish intraday
freshness, reliable Greeks, executable prices or concurrent rate capacity.

The pair check passed on both API samples. An additional check for skipped
interior strikes was tested on fixtures after the probe. No collector rollout,
database migration, account setting change or paper activation occurred.
Next run the [controlled pilot](OPERATIONS.md#indmoney-research-capture).

## 1 January 2027 · INDmoney research capture (ATH-014–017)

Implemented [opt-in collection](OPERATIONS.md#indmoney-research-capture) for
live option chains and same-day futures and India VIX candles after close.
Offline fixtures and SQLite verified the shared login path, partial data,
receipt cutoffs and history retrieval after a denied option-chain request.
Migration `0010` passed an in-memory upgrade and rollback check.

The collector remains undeployed. See the subsequent after-hours check above
for endpoint access. Verify concurrent collection in an approved session.

## 31 December 2026 · V3 historical evaluation

[Matched results](V3_FORECASTS_2026-12-31.md) for ATH-001–005, ATH-007/008
and ATH-113/114 used V3 dataset
`1a5dd525e9417da52c16c1e3677ed91ad12b7cac7493702e7dc47ec1d17c98d8`.
All 318 source versions matched V1. The split retained 40 initial training,
180 forward evaluation, 30 reserved and 68 excluded dates. V1 directional
predictions matched exactly across all horizons. No calibrated 90-minute
model beat constant 50% probability on matched Brier score.

On 37,080 common windows, historical versus scaled 90-minute mean absolute
errors were 12.11 versus 11.71 bp for maximum rise, 13.39 versus 13.08 bp
for maximum fall and 15.65 versus 13.04 bp for total range. Evaluate interval
calibration next (ATH-118). ATH-006 remains open. No worker changes.

Checks passed for source and split identity, earlier training cutoffs,
calibration rows, direction replay and touch monotonicity. The full suite
passed 203 tests with one skip and one Starlette deprecation warning.

## 31 December 2026 · Main review through d59b2e8

PR #15 has the same Git tree as `38b94bc`. PR #16 added the roadmap and
handoff instructions. PR #17 added offline confidence, calibration, movement
and range studies. The research changes leave paper execution and recording
code unchanged. This review did not check the running server.

The [study loader](../research/technical_study.py) verified the local V1
manifest and file hashes for dataset
`1d09569615aacc1a79520e43025da58cd97a167a0e2d29410b35f3b4c13e6502`.
It retained 220 development dates, 30 reserved dates and 68 exclusions.
V1 supports direction, calibration and fixed neutral labels. It lacks
first-hit and range labels, and has no movement measurements for the 220
development or 61 full excluded sessions through November 9. The new models
and diagnostics were not evaluated on market data in this review.

The focused tests passed (18). The full Python suite passed 202 tests with
one skip and one Starlette deprecation warning. The session metrics test
and rollout shell syntax check also passed.

Next, follow the [range comparison plan](DELIVERY_PLAN.md#range-forecasting)
and verify ATH-006 independently. Preserve the original holdout. No paper
controls, weights or deployments changed.

## 31 December 2026 · Offline forecasts and V3 export

**Implementation tested; market evaluation pending.** The historical export
was unavailable locally. The [published results](TECHNICAL_STUDY.md) remain
the direction-only baseline. No range model has been selected or deployed.

| Work | Available locally | Still open |
|---|---|---|
| ATH-001–005 | Forward probabilities, confidence bands, matched calibration and selection audit | Measure calibration and exclusion effects on archived sessions |
| ATH-007/008 | Neutral and first-hit comparisons | Evaluate ambiguous crossings and usable coverage |
| ATH-031 | Export checks for spot, sentiment and verified quote timestamps | Standardize availability across remaining sources |
| ATH-113/114 | V3 excursion labels, historical and volatility-scaled quantiles, two-sided touch estimates | Run the [range benchmark](TECHNICAL_STUDY.md#range-forecasts) on real history |

**Local checks:** `python -m pytest -q tests/test_technical_study.py tests/test_indmoney_history.py`
passed 16 tests. They cover export compatibility, future-data isolation,
extreme timing, calibration and touch consistency. This was not a full-suite
run or a test of the deployed feed.

**Next:** [export V3 from archived candles](HISTORICAL_DATA.md#derived-parquet-export),
run [both studies](TECHNICAL_STUDY.md#reproduce) on the same dataset and
record the dataset ID, date split, exclusions and 90-minute results. Keep
the final 30 eligible sessions reserved. Compare baselines before LightGBM.

ATH-006 remains open. Offline anomaly tests cannot verify feed recovery or
independent option prices. Check later recorded sessions before reconsidering
paper entries. No deployment, threshold or model snapshot change.

## 30 December 2026 · REVIEW

**Paper entries remain paused.** The session ended flat with no fills or
queued commands. The current Operations snapshot passed seven of eight
checks. Independent feed verification is still outstanding. Live order
execution is disabled.

[Deployment #9](https://github.com/akashs7/athena-research-platform/actions/runs/52579753188)
succeeded. The server confirmed revision `8c507d4` with
[external indicators](https://github.com/akashs7/athena-research-platform/pull/6)
and [interactive signal charts](https://github.com/akashs7/athena-research-platform/pull/7).
The review concerns the market data and readiness checks.

### Failed worker checks

Of 7,339 checks, 6,871 passed (93.62%). The remaining 468 occurred in
two incidents. The worker stayed responsive throughout. Times are IST.

| Failed cycles | Count | Evidence |
| --- | ---: | --- |
| 09:15:01–09:15:04 | 2 | Two near-ATM pair failures and one cadence failure during warm-up. The first valid index sample arrived 0.405 seconds after open. |
| 15:00:05–15:23:53 | 466 | All 466 failed cadence. In 463 cycles there was no fresh index, so uniqueness and near-ATM pairing also failed. |

Individual checks overlap. The uniqueness test requires a nonempty list
of timestamps. Its failure with an empty list does not establish duplicates.
Near-ATM pairing requires an index price even if depth is available.

- **Index gap.** Accepted prices stopped at 14:59:59.414 and resumed at
  15:23:53.580, a gap of 1,434.167 seconds. The recorder logged 1,431 retries
  and 477 final rejections for nonpositive prices. The rejected events had
  timestamps within 2.86 seconds of receipt. The logs establish the rejection
  reason, but cannot distinguish the upstream feed from SDK handling.
- **Depth continued.** All 11,448 rows across 477 batches in that gap had
  fresh timestamps, positive sizes and positive uncrossed quotes. The full
  session had 139,508 depth rows and no missing depth minutes. All 24 missing
  first reads resolved. This does not independently verify quote accuracy.
- **Replay.** Both audit runs agreed with zero worker mismatches and 296
  eligible minutes. A reproducible gap is still a gap. Exclude this session
  from complete-day performance comparisons and preserve the raw samples.
- **References.** All 7,023 accepted index ticks were within their respective
  reference ranges. All 352 matched minutes passed the 5 bp limit. Yahoo had
  all 375 minutes, but with 23 missing local minutes only 93.87% could be
  compared, below the 95% requirement. The 17:18 report recorded a closing
  candidate of 25,078.65 at 15:41:11. NSE still returned HTTP 404 on a
  separate check around 17:37. The official close remains unverified.
- **Pre-open heartbeat.** At 09:14:39 the recorder pulse was 98 seconds old
  against a 30-second limit. Startup logs show preparation began at 09:13:02
  and sampling began on time. The recorder waits for open without updating
  the pulse. The latest snapshot showed a two-second-old pulse.
- **External context.** 34 of 37 snapshots had all sources. News sentiment
  was unavailable at 12:05, 12:16 and 13:39. These are separate from
  Groww readiness checks.

### Index investigation · 30 December

The NIFTY cache kept updating during the gap. The first failed read at
15:00:02.409 carried a 15:00:02.323 event. The last rejection at 15:23:51.183
carried a 15:23:50.121 event. Across the 477 failed cycles, all 1,908 reads
returned nonpositive prices with 1,792 distinct event timestamps and no
backward steps. In 474 cycles the timestamp advanced during the three
200 ms retries. A single frozen cache entry cannot explain the outage.
The existing subscription recovered without a restart. Three later
nonpositive reads at 15:27:05, 15:27:41 and 15:29:41 cleared on retry.

The separate 15:30–15:45 closing observation window had 242 nonpositive
rejections, including 35 with epoch-zero timestamps. None of the 1,908
failed regular-session reads had an epoch-zero timestamp. Keep these
windows separate when measuring coverage.

**Decoder test.** Locally and inside the deployed recorder, synthetic
`stocksLiveIndices` messages passed through Groww 1.5.0's `get_data_dict`
with protobuf 5.29.6 and then through `research.quotes.parse_index`.
With a fresh timestamp, omitting the price and assigning zero produced
identical serialized bytes and decoded as `0.0`. A negative price also
triggered `nonpositive`. Both positive controls passed unchanged. The logs
retain only the rejection reason. We cannot identify which case occurred
on Dec 30 or attribute the fault to Groww's publisher or the SDK.

**Pending deployment.** The recorder now archives invalid reads and retries
in [index_anomalies](OPERATIONS.md#investigating-invalid-index-reads) with
the decoded response and available protobuf bytes. Verify the first live
rows after rollout. Dec 30 payloads cannot be recovered from reason codes.

### P0 development priority

[Data capture and model accuracy](DELIVERY_PLAN.md#p0--data-capture-and-model-accuracy)
come first. Alongside the index investigation, verify headline capture and
add publisher summaries and permitted article text to PostgreSQL. Article
scoring and divergence analysis are planned. Compare them against headline-only
FinBERT on held-out sessions before changing the weighted model.

### Next checks

1. On the next session, distinguish decoded zero from negative prices and
   log event time, receipt time and recovery. Compare with an independent
   time-matched NIFTY quote around 15:00. If available, compare a second
   subscription before testing index-only resubscription. Keep depth running,
   reject invalid prices and leave gaps intact. Decoded zero alone cannot
   distinguish an omitted field from an explicit zero.
2. Check the next NSE publication retry and compare the closing candidate.
   Verify a time-matched near-ATM call and put against independent broker
   prices and sizes before marking the feed verified.
3. Distinguish recorder warm-up from a lost heartbeat. Verify news refresh
   diagnostics after rollout. Telegram and broader operational enhancements
   remain deferred.

### News sentiment investigation · 30 December

The validator recorded exceptions at 12:05:03, 12:16:04 and 13:39:30 IST.
It recorded no exception details. Each surrounding successful snapshot had
26 eligible headlines. The old Lab lookup immediately dropped sentiment on
any refresh failure, even if the previous snapshot was still within 20 minutes.

Local replay of the 37 saved snapshots on the Lab's 375-minute clock raised
availability from 344 (91.73%) to 364 (97.07%). The remaining 11 missing
minutes, 12:16–12:26 inclusive, exceeded the freshness limit. This measures
input coverage only. No additional fetches were assumed and the source
reports were unchanged.

Pending deployment, the Lab marks reused news and preserves the original
observation time. A successful empty response ends reuse. The validator
records news status, exception class and available HTTP status in the
PostgreSQL snapshot. A transient failure gets one early retry after two minutes,
then the normal ten-minute schedule resumes. Check the next failure for
`news_error`, `news_http_status` and `news_retry_due`.

**Context storage.** All 37 Dec 30 snapshots were imported into PostgreSQL
and matched the saved report. The 1,324 headline observations include
repeats and lack original text. After deployment, new captures will retain
the [headline and both sentiment scores](OPERATIONS.md#news-and-market-context).
The pending worker requires FinBERT for its weighted score. VADER remains
available for research comparisons. Paper entries remain paused.

**Offline sentiment study.** The [paired replay](SENTIMENT_STUDY.md) ran
with real FinBERT weights on synthetic fixtures. The 37 archived snapshots
have zero original titles. Directional accuracy and option performance on
captured news remain unmeasured. The installed VADER lexicon assigns a
positive weight to the word “nifty”. Keep the recorded scores intact.

### Research baseline · 28–29 December

The [two-session comparison](STRATEGY_VALIDATION_2026-12-29.md) found zero
weighted entries at 0.60 in 650 scored minutes. The
[external-input experiment](EXTERNAL_INDICATORS_2026-12-29.md) used
reconstructed data. One winning call dominated the 0.10 result. Keep the
baseline unchanged and collect more sessions. See the
[December 28](NIFTY_AUDIT_2026-12-28.md) and
[December 29](NIFTY_AUDIT_2026-12-29.md) audits for earlier capture evidence.
The December 29 closing observation matched NSE exactly and replay had
zero worker differences. See the [delivery plan](DELIVERY_PLAN.md).

## Historical deployment notes

## Recorder, validator and dashboard deployed — 28 December 2026

98 local tests passed. The recorder passed database, Groww login and NIFTY
contract discovery checks and entered standby for 29 December. Validator and
dashboard health checks passed. All five tested unsigned routes returned 401.
The paper worker remained paused without a restart.

A read-only rescan of 7,284 index and 98,090 depth observations confirmed
18.543 s to first index, one runtime gap over six seconds (6.191 s), 14
missing first reads, zero later missing books and zero pending contracts.
The mean first-book wait was 3.159 s. The original published report was
left intact.

The recorder prepares authentication, contract metadata and the index
subscription starting two minutes before each approved open. Sampling waits
for the open. Strike selection requires a fresh in-session index event.
Recorder JSON logs include startup milestones, index rejection reasons and
event age, missing depth reasons and time to first populated book. No raw
feed payloads are logged.

Reconciliation keeps all original totals and flags. Opening delay runs from
the scheduled open to the first accepted index tick. Runtime gaps include the
interval from the last tick to the reporting cutoff. For each contract,
missing rows before its first populated book count as startup, including
contracts added later in the day. This classification describes timing only.
First-book waits are measured from the first observation, with pending
contracts counted separately. Historical reports remain readable.

Compare the next uninterrupted session with 28 December.
Confirm pre-open subscription timing, first accepted tick, first usable pair,
pending contracts and any rejection logs against the closing report. Keep
the six-second cadence limit and independent verification requirements.

## Recorder gap investigation — 28 December 2026

Evidence from recorder container logs, deployed source and read-only market
database queries. Times are IST. Keep the original readiness failures.

- **Opening.** The five-second standby loop entered recording at 09:15:03.635.
  Initialization (including login, instrument discovery and feed setup) and
  the first poll took another 11.901 s. At 09:15:15.536 the recorder was
  still waiting for a fresh index. The next poll at 09:15:18.543 stored an
  event stamped 09:15:18.423. Individual setup steps were not timed.
  Prepare the session before open, gate writes and event timestamps at the
  session boundary, and measure each startup stage.
- **Depth.** All 14 null event timestamps in 98,090 rows occurred on the
  first observation of each of 14 contracts. Both sides at strikes 25250,
  25300 and 25350 first appeared at 09:15:18, then 25200 at 09:15:24,
  25150 at 09:15:55, 25100 at 09:31:09 and 25400 at 10:38:46. All had
  timestamps on the next poll (3.05–3.25 s later, rounded). The sampler
  reads depth immediately after subscribing. This strongly suggests startup
  latency per subscription. Distinguish absent from malformed books in logs
  and keep unavailable books ineligible. Never backfill from the next poll.
- **Afternoon.** Of 7,285 depth batches, only 15:20:39.367673 lacked a
  matching index row. All 14 books had event times from 15:20:38.186 to
  15:20:39.222. Index observations at 15:20:36.267470 and 15:20:42.458481
  were 6.191011 s apart, exceeding the six-second limit for two rolling
  checks. The recorder kept sampling. The deployed store_index silently
  skips missing, malformed, nonpositive, nonfinite, future or stale inputs.
  No raw rejected sample or reason was retained. Add rejection codes and
  event age before attributing this to a provider or changing thresholds.

## First closing audit — 28 December 2026

The web app returned the 15:32 report. All 375 Yahoo Finance minute
comparisons were within 5 bp (maximum 3.092 bp). NSE daily CSV still
returned 404 at 15:59 IST. 7,284 index and 98,090 depth observations;
7,283/7,285 batches had a liquid pair. Fourteen missing depth rows across
five batches, last at 10:38:46. Seven failed checks during the 18.543 s
opening delay and two cadence failures after a 6.191 s gap at 15:20:36.
The separate 14.055 s worker gap at 11:24 coincided with the rollout.

Both replay digests matched. The 36 differences were all before visibility
tracking. Replay had 325 eligible minutes, 364 waits and 11 blocks, no
entries. Forward ledger paused throughout, no fills, positions, pending
commands or unresolved exposure. Feed verification unset. No performance claim.

Living tracker for what's done, what's next, what's blocked, and the
alternatives under consideration. Update this file whenever a task
completes, a blocker appears/resolves, or priorities shift — treat it as
the source of truth for "where are we" rather than re-deriving it from chat
history. See [README.md](../README.md) for setup/usage and
[ARCHITECTURE.md](./ARCHITECTURE.md) for design rationale.

## Daily report publication — 28 December 2026

[Market monitor → Daily reconciliation](https://athena.s7labs.dev/#reconciliation)
reads the validator's reports through a read-only mount. The authenticated
endpoint serves only scheduled, closed sessions with a full reconciliation
section. Intraday, temporary and previous-retry files are not published.
The latest close is selected automatically; choose a date to inspect an
older session or download its JSON. The monitor checks every minute for
publication and revised reference values, independently of live quote refresh.

The first run is due two minutes after the scheduled close (15:32 IST for
regular sessions). Publication follows the two replays and reference checks;
the monitor marks missing reports delayed ten minutes after the scheduled run.
89 local tests passed; first real end-of-day publication still pending.

## Market reconciliation — 28 December 2026

Validator-only rollout; worker and recorder start times unchanged. 88 tests
passed. The first automatic report covered 09:15–11:34 IST. All 140 sampled
NIFTY closes matched Yahoo Finance ^NSEI minutes within 5 basis points
(maximum 3.092 bp). 2,718 of 2,719 batches had a liquid pair. REVIEW:
18.543 seconds to first index observation and 14 missing option records.
The previous trading day's NSE archive parsed successfully. Today's official
daily report is not yet due.

The validator writes an atomic `YYYY-MM-DD.intraday.json` snapshot every
15 minutes under `~/athena-postgres/worker/reports/`, excluding the unfinished
minute. At close + 2 minutes the existing `YYYY-MM-DD.json` replay audit
gets a reconciliation section, including NSE daily OHLC. Missing daily data
or less than 95% minute comparison coverage retries every 30 minutes for up
to 24 hours without rerunning the audit. A provider outage is not a match.
See [reconciliation.py](../paper/reconciliation.py) for diagnostic thresholds.

Minute comparisons use the last valid sampled tick by exchange event time;
deviations are sampled minus reference. Three-second observations may miss
extremes and the last tick is not an official closing calculation. INDEX_MATCH
is not approval of the option feed: depth, tick, lot and spread tests check
internal consistency only. No report changes worker mode or verification flags.

## Recorder commit timing fix — 28 December 2026

From 11:24:37 IST the worker uses a single PostgreSQL repeatable-read
snapshot per cycle and records the highest visible index and quote IDs.
This relies on the single append-only recorder. Replay applies those limits
at the original decision time. Earlier observations remain timestamp-only;
the audit retains total differences and separates legacy_differences from
visibility_differences. The rollout interrupted worker sampling briefly,
not the recorder. No earlier records were rewritten.

84 tests passed. The first 11 new cycles matched twice (one decision).
At 11:25:48 a controlled read-only snapshot held across a recorder commit
reproduced spot, readiness and depth drift with timestamp-only replay;
applying the recorded limits matched all fields. Review the full audit
after close before accepting the session.

## First intraday check — 28 December 2026

- 2,474 of 2,481 checks passed through 11:21:29 IST. All seven failures
  occurred at startup through 09:15:18. First index record 09:15:18.543;
  maximum subsequent interval 3.346 seconds (rounded up).
- 30,526 depth rows through the follow-up query, 14 missing, none crossed,
  stale at observation, future-dated or off-lot. Expiry 29 Dec, lot 65,
  tick ₹0.05. At 11:20:05 IST NIFTY 25,358.15; 25,350 CE bid/ask
  ₹104.90/105.10 and PE ₹58.75/58.85. Not independently broker-verified.
- Two input replays through 11:20:55 matched each other (76 eligible
  minutes), not the worker: 33 depth and 31 spot differences, no score
  or readiness differences. Through 11:21:29 all 33 affected cycles
  (two decision cycles) matched the preceding batch. Newest samples were
  only 4–94 ms old, consistent with uncommitted recorder writes. Capture
  the last visible batch per worker read and replay that cutoff. Review
  the full post-close audit separately. No trading controls changed.

## Research Lab — 26 December 2026

Open [Research Lab](https://athena.s7labs.dev/#lab) and run the synthetic
demo or select a range of completed Groww recordings. Only dates with real
index observations are listed; absent dates are not included in totals.
No historical Groww API subscription or broker credentials are used by the Lab.
This is a replay of stored observations, not an index-return approximation.

Each session starts two fresh in-memory ledgers with ₹1,00,000 each.
Weighted v1 uses point-in-time model snapshots (or default weights); EMA
20/50 v1 takes the sign of the difference, waiting on ties. The score
threshold applies to the weighted model. Hold time, spread and stop apply
to both. The Lab samples every three seconds rather than reproducing the
worker's actual clock. Use the validation report for exact-clock comparison.
Net is the sum of closed trades after fees, not compounded portfolio growth.
Drawdown uses available marks and is reported as the worst individual day.
Zero eligible minutes or an unresolved position withholds aggregate net.
JSON exports use paise for monetary values and UTC timestamps.

83 tests passed locally, including synthetic repeatability, account isolation,
index-only data, invalid parameters, authentication and concurrent runs.
The synthetic demo is not performance evidence.

## Replay parity and post-close validation — 26 December 2026

Deployed the shared worker/replay input and entry checks and a separate
post-close validator. Both containers passed health checks; worker confirmed
paused before and after. The worker stores its cycle timestamps, decisions,
index, score, readiness checks and a depth fingerprint in paper_observations.
The validator replays twice on those timestamps with isolated in-memory ledgers.
It compares the market inputs, not hypothetical P&L against a paused account.
Missing worker samples trigger a labelled nominal-clock replay, not a match.

80 local tests passed. A separate synthetic full day reproduced the same
digest twice (7,500 cycles, 7,499 ready, 325 scored and ready minutes).
The first tick alone cannot establish cadence. This is not market evidence.

After close + 2 minutes, check the home server under
`~/athena-postgres/worker/reports/YYYY-MM-DD.json`. Allow time for both runs.
Review worker gaps, failed checks, coverage_matches, differences,
deterministic, unresolved and the forward summary. A gap can indicate a
missing worker cycle even when the recorded checks all agree. Investigate
differences including late commits. Verify prices, size units, timestamps and
contract terms separately with Groww. No report enables entries.
To recompute without overwriting the saved file, from the server worker
directory run `docker compose exec -T validation python -B -m paper.validation --day YYYY-MM-DD`.

## Phase A/B — 2026-12-26

77 tests passed. Calendar extended per NSE/FAOP/78112; no special session
assumed for October 29. Paused monitoring checks index cadence and paired
depth, records outage episodes and emits post-close summaries. The dashboard
shows indicator contributions and closed-trade analytics. Still pending:
validate real quote units, compare first real replay with forward observations,
and observe the first automatic report. No simulated results count as performance.

## M5 authentication — 2026-12-26

Owner confirmed successful Cloudflare Access sign-in to the deployed dashboard.
The origin loaded the team's signing keys and rejected unsigned requests to
the dashboard, APIs and legacy login. Phone-specific testing remains open.

## M5 evidence — 2026-12-25

Operator login and paper commands deployed. 72 tests pass locally. Over
Tailscale, anonymous access returned 401, authenticated reads worked,
two identical Pause requests produced one acknowledgement, and logout
revoked access. Worker remains paused. Web Start is blocked by the database
until real feed validation. Phone acceptance remains open; Cloudflare sign-in was confirmed December 26.

## M4 evidence — 2026-12-25

Worker deployed paused; PostgreSQL heartbeat verified. 69 local tests passed, including simulated restart with
an open position, duplicate commands, latched stop, failed transaction,
missing exit, session summary and future-tick exclusion. Real-session
operation and failure drills on the server
remain outstanding. Do not infer live feed quality from a worker heartbeat.

## M3 evidence — 2026-12-25

64 tests passed locally, including persisted restart state, duplicate rejection,
loss lockout, missing exits and an end-to-end scripted fixture. The hand-priced
profitable test nets ₹255.26; the unchanged-quote fixture nets −₹101.55.
These are fixtures using per-fill retail NSE charge estimates, not strategy results.
The PostgreSQL nifty-forward account opened with ₹1,00,000 virtual cash.
The private portfolio tab reads a filtered view; no scripted trades were seeded.
Pending: live depth validation and recorded replay.

## M2 evidence — 2026-12-25

Early M5 monitor deployed on loopback and Tailscale port 3100. Browser
verified session selection, database reads and the recorder heartbeat.
No market samples yet. Owner verified Cloudflare Tunnel routing.
Cloudflare Access policy verification remains pending. No orders or mutation endpoints.

Home server: athena_market migrated to 0001 (10 application tables).
ORM insert/read/rollback and Alembic drift check passed. Initial compressed
backups of market, paper and research restored in scratch databases.
Daily 22:00 IST same-host backups configured with 30-day retention.
Scheduled dumps confirmed Dec 25 at 16:30 UTC for all three databases.
Fresh Dec 26 backups restored into scratch databases. The initial host permission failure
left an empty restore_test_athena_market_* database; subsequent tests used
container-side reads and removed their temporary databases.

52 tests passed locally. A synthetic 375-minute session replayed identically;
the injected missing put blocked eligibility. The CLI rejected Christmas
and reported zero paired minutes on an empty database. See the
[recorder instructions](OPERATIONS.md#record-and-replay-nifty-depth).
Home-server recorder deployed in standby. Verified PostgreSQL reads, Groww
login and NIFTY CE/PE discovery with mock mode disabled. First allowed
session: Dec 28, 09:15 IST. M2.2 remains open for actual quote capture,
price units, timestamp freshness and repeat replay of a full session.
The calendar now covers regular sessions through December 2027. No live P&L.

## M1 evidence — 2026-12-25

- **1.1 passed.** Windows Python 3.12.14, [dependency snapshot](../requirements-windows-py312.lock).
  Reproduce with Python 3.12: `python -m venv .venv`, then
  `.venv/Scripts/python.exe -m pip install -r requirements-windows-py312.lock`
  and `.venv/Scripts/python.exe -m pytest -q`. Pip check passed.
  Initially 40 passed, one failure: sentiment test assumed a configured token.
  Tested both token states without changing runtime behaviour. **43 passed**,
  including a NIFTY cycle using in-memory SQLite, simulated market inputs
  and stubbed sentiment. This is not evidence of live broker access.
- **1.2 partial.** Direct Yahoo fallback client: 1,500 NIFTY minute bars,
  Dec 21–24, first 03:45 UTC, last 09:59 UTC (09:15–15:29 IST).
  Zero duplicate timestamps or within-day minute gaps. Not a test of a
  real Groww denial or of individual candle accuracy.
- **1.2/1.3 broker checks, after hours.** Groww TOTP authentication and
  instrument discovery succeeded. REST returned forbidden for NIFTY quotes,
  historical candles (feed fallback disabled), expiries, chain and both
  individual 29 Dec 2026 NIFTY 25,000 options (lot 65, tick ₹0.05).
  GrowwFeed depth subscriptions returned without error but both values
  were empty after four seconds. Retest current near-ATM contracts during
  market hours for fresh timestamps, bid/ask and sizes before selecting a
  provider. Empty after-hours data does not establish a feed restriction.
- **1.4 provisional alternatives.** [Upstox full quotes](https://upstox.com/developer/api-documentation/get-full-market-quote/)
  supports 500 instruments per request; [Kite quotes](https://kite.trade/docs/connect/v3/market-quotes/)
  include depth and an instrument master; [Kite Connect](https://zerodha.com/products/api/)
  lists ₹500/month for streaming and historical data. Confirm account costs,
  NIFTY coverage, rate limits, historical depth and recording rights before selection.
  No provider change yet. M2 can begin with labelled fixtures only.

See also: [ARCHITECTURE.md](./ARCHITECTURE.md) (component design) and
[LOW_LEVEL_DESIGN.md](./LOW_LEVEL_DESIGN.md) (per-function reference +
data-flow diagrams).

## Historical research baseline (predates milestones M1-M8)

### Phase 0 — Data platform + dashboard: ✅ Done
- `GrowwClient` (single touchpoint for the Groww SDK) with MOCK MODE
  fallback when credentials are absent.
- Ingestors: `market_data.py` (live 1-min candles), `option_chain.py`
  (PCR/max pain/ATM IV), `historical_backfill.py` (bulk backfill),
  `global_markets.py` (India VIX/US VIX/S&P 500 via yfinance).
- Storage: SQLAlchemy models, SQLite by default (Postgres/TimescaleDB
  swap-in via `DATABASE_URL`).
- Streamlit monitoring dashboard (`dashboard/app.py`) with Guided View, Raw
  Data, Ingestion Health, and Information tabs; full-cycle and selective
  source triggers; separate UTC-correct candle/signal freshness; auditable
  run history; and stale-data confidence penalties that preserve a labeled
  paper-trading bias when conviction remains sufficient.
- Full pytest suite passing (41 tests as of 2026-07-21).

### Phase 1 — Weighted signal model: 🚧 In progress
- `research/indicators.py` (extensible registry), `research/signal_model.py`
  (`SignalModel.load(session, symbol).score(fv)`), `research/tuning.py`
  (`retrain_weights()`, ridge regression, needs ≥30 labeled samples).
- Dashboard has a "Retrain weights now" button + composite score display.
- Not yet built: rule-based strategy engine, event-driven backtester with
  transaction costs/slippage, first hypothesis tests.

### Phase 3 — Global markets + sentiment: 🚧 Partially started
- India VIX / US VIX / S&P 500 change wired into `FeatureVector` via
  `GlobalMarketsClient` (yfinance).
- MarketAux pre-calculated article/entity scores are the primary sentiment
  source when its API token is configured; Google News RSS + local VADER title
  scoring remains the no-key/outage fallback. Provider results are persisted
  in auditable per-symbol `SentimentSnapshot` rows and reused for 10 minutes
  to stay within the free plan's 100-request daily allowance. Recency-weighted
  `news_sentiment` and `news_volume` flow into feature version `v3`; current
  sentiment is never attached to an old candle when market data does not
  advance.
- Still pending: GIFT Nifty, US futures, source-quality weighting, and the
  tabled Athena-owned GCP NLP sentiment model evaluation.

### Groww data-source access — resolved for candles, blocked for options
- Root cause (confirmed by user): current Groww subscription is "Access to
  Groww Cloud and all APIs except Live Data and Backtesting APIs." This
  makes `get_quote`, `get_historical_candles`, `get_expiries`,
  `get_option_chain` raise `GrowwAPIException: Access forbidden for this
  request` — expected per-plan behavior, not a bug.
- **Live candles**: fixed. `GrowwClient.get_historical_candles()` catches
  the forbidden error and falls back to a single live tick via the
  `GrowwFeed` websocket (`get_live_index_value()`, still permitted on this
  plan). Verified end-to-end with a live ingestion cycle (real NIFTY/
  BANKNIFTY values written to `Candle` table).
- **Historical backfill**: fixed. `historical_backfill.py` calls Groww with
  `allow_feed_fallback=False`; on the forbidden error it switches to
  `GlobalMarketsClient.get_index_historical_candles()` (yfinance, NIFTY/
  BANKNIFTY only), tried once per symbol rather than retried every chunk.
  Trade-off: real OHLCV, but Yahoo's own (shorter, silently-enforced)
  per-interval lookback limits apply instead of Groww's explicit day caps.
- **Options chain (PCR / max pain / ATM IV)**: ❌ still blocked. No
  Feed/websocket equivalent exists for options data on this plan, and no
  fallback has been implemented yet. See Blockers below.

## Remaining research backlog

- Test the automatic fallback from a denied Groww request to Yahoo in one run.
- Confirm live depth before choosing an alternative provider. Individual quotes
  are distinct from full-chain access for PCR, max pain and implied volatility.
- Later research: walk-forward ML evaluation, additional market and sentiment
  sources, feature ablation and optional LLM explanations.

## Blockers

| Blocker | Impact | Status |
|---|---|---|
| Groww subscription plan excludes options-chain data (no REST, no Feed equivalent) | No PCR / max pain / ATM IV features can be computed from Groww on this plan | Open — user is evaluating a different broker API to fill this gap specifically (see Alternatives) |

## Alternatives under consideration

### Options-chain data source (the open blocker)
- **NSE India public endpoint** (`nseindia.com` unofficial JSON API) —
  previously the tentatively-selected option; free, no auth, but
  unofficial/rate-limited/fragile (session-cookie scraping, ToS risk for
  automated polling).
- **A different broker's API** — user evaluated INDmoney/INDstocks
  (`api-docs.indstocks.com`) on 2026-07-16 but reverted the integration
  (its `/option-chain`/`/option-chain-symbols`/`/greeks` endpoints are
  documented "Coming Soon" upstream — would not have solved this blocker
  anyway — and its access-token auth kept failing in practice). Other
  candidates not yet narrowed down; examples raised in discussion: Upstox,
  Angel One, Fyers, Dhan. Once a broker is chosen, plan is to wire it in as
  a second single-touchpoint client (same pattern as `GrowwClient`/
  `GlobalMarketsClient`) — this would also require updating
  `docs/ARCHITECTURE.md`'s current non-goal statement ("Groww is the sole
  broker/market-data integration").
- **Decision status**: not finalized. Do not implement either path until
  the user names a specific broker/source to proceed with.

### Historical backfill (resolved, noting alternatives for completeness)
- Considered: retrying Groww indefinitely (rejected — guaranteed to keep
  failing on this plan), waiting for a plan upgrade (no timeline), yfinance
  (chosen — free, real OHLCV, shorter lookback window than Groww offers on
  unrestricted plans).
