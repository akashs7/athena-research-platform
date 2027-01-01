# Home-server operator notes

Use the [deployment guide](DEPLOY.md) for application releases. These notes describe the existing home-server installation. Only run recording commands in an isolated environment if the server recorder is already active.

## Forward paper worker

Operator commands run in the home server's ~/athena-postgres/worker directory.
For example: `docker compose exec worker python -B -m paper.worker pause --id review-001`.
Use a unique ID per intent; repeat the identical command and ID to read its
result. Acceptance does not imply an exit filled. Verify cash and exposure.
Pause cancels pending entries but manages exits. Close requests an exit and
pauses. Emergency latches a stop; reset only returns a flat stopped account
to pause. Validate the live feed and calendar before starting. Web Start
requires a verified feed flag on the worker; emergency reset stays server-only.

## Private market monitor

The web service uses Cloudflare Access. Every allowed human identity has paper controls. Keep access restricted to authorized operators. The dashboard checks signed assertions on protected requests. The SSH application's deployment token belongs only on the SSH policy.

## Home-server database maintenance

The home-server stack is separate from the development Compose example.
Run `infra/maintain.ps1` from Windows against the existing Athena PostgreSQL
host. It sends only an explicit file list, not the local environment or broker
credentials. The tools container uses the server's application secret and
private Docker network. Revision 0001 targets a fresh athena_market database;
do not apply it blindly over an unversioned schema. Include future revisions
in the deployment archive before upgrading.

The backup container runs at 16:30 UTC (22:00 IST) daily while online.
It writes compressed custom-format dumps of athena_market, athena_research
and athena_paper under ~/athena-postgres/backups and expires dumps after
30 days. These are same-host backups, not protection against disk failure.
Keep role credentials separately; database dumps do not recreate roles.
The deployment checks restoration in temporary databases, never over originals.

## Broker credentials

Use a private PowerShell terminal at the repository root with the project
virtual environment installed and SSH access to the trusted `home-server` host.
Keep broker values out of GitHub, command arguments and local `.env` files.
Local development defaults to mock data. The recorder loads the production
Groww values from mounted files when it starts.

For existing credentials, check the destination first. These commands check
paths, ownership and permissions without logging in to either broker.

```powershell
.\infra\setup-broker.ps1 -Broker Groww -Update -Check
.\infra\setup-broker.ps1 -Broker INDmoney -Update -Check
```

To change credentials, run only the command for the relevant broker without
`-Check`. Omit `-Update` for a first installation. If PowerShell scripts are
disabled, use `.\.venv\Scripts\python.exe -I infra\setup_broker.py groww --update`
or substitute `indmoney`. Add `--check` for the read-only check.

Enter the Groww API key or INDmoney client ID and the reusable Base32 TOTP
setup key at the hidden prompts. INDmoney requires an MPIN on first setup
and preserves it on update. Type `SAVE` to send the values over SSH stdin.
Press Enter to cancel. Successful storage does not verify broker login.

Under `~/athena-postgres/`, Groww uses `recorder/private/GROWW_API_KEY`
and `recorder/private/GROWW_TOTP_SECRET`. INDmoney uses
`indmoney/private/credentials.json`. Private directories use mode 0700 and
files use 0600. They are unencrypted on disk and accessible to administrators.
Deployments reuse these files. Credential changes require no image rebuild.

Rotate Groww only outside capture hours. While the recorder is on standby,
check the new login and instrument metadata on the server before restarting.

```sh
cd ~/athena-postgres/recorder
docker compose run --rm --no-deps -T recorder --check && docker compose restart recorder
```

## INDmoney recording

Provision INDmoney first using [broker credentials](#broker-credentials). The
recorder Compose project needs the existing `../indmoney/private` directory.
Deploy the recorder and validation images together. Migration `0004` is in the
maintenance bundle. The independent recorder can also create the missing table
before capture. Only its container mounts the INDmoney directory.

The service follows the approved session calendar. Two minutes before open,
it requests a token and downloads the F&O instrument master. Tokens stay in
memory. Restarting during a session generates a replacement, invalidating the
previous TOTP token. Avoid parallel logins. A rejected login suspends attempts
until the credentials change or the process restarts. Check the credentials
before retrying. Rotate outside market hours.

From `~/athena-postgres/recorder`, check `docker compose logs --tail 30 indmoney`.
The service samples every three seconds during continuous trading and backs off
after errors. It tracks three nearby strikes from its own NIFTY index and
retains previous strikes. It also checks the recorded Groww contract terms
every 30 seconds to recover any missed subscriptions. Exact matching requires
NSE NIFTY index options with the same expiry, strike, CE/PE and lot size.
Ambiguous instrument IDs are excluded. The closing auction stays Groww-only.

In `athena_market`, inspect timing and coverage without dumping raw data.

```sql
SELECT observed_at AT TIME ZONE 'Asia/Kolkata' AS received_ist,
       observed_at - requested_at AS latency,
       snapshot->>'spot' AS nifty,
       (SELECT count(*) FROM jsonb_each(snapshot->'books') b
        WHERE b.value <> 'null'::jsonb) AS usable_books
FROM broker_snapshots WHERE source = 'indmoney'
ORDER BY observed_at DESC LIMIT 10;
```

The `response` column holds the full quote JSON. The `snapshot` column maps
contract keys to INDmoney codes and best bid/ask pairs. Missing or crossed
books have a null pair. No quote is carried forward. A failed request leaves a gap.

The validator writes `reconciliation.cross_broker` in the intraday and final
reports. Daily reconciliation displays totals. Download the JSON for up to
20 examples per category with both receipt times and signed Groww minus
INDmoney differences. The nearest receipt must be within 1.5 seconds and
the INDmoney request must take at most 1.5 seconds. Coverage uses valid
Groww observations as the denominator. The initial review thresholds are
5 basis points for NIFTY and the larger of two ticks or 50 basis points for
each option bid, ask and midpoint. Comparisons use integer paise and twice
the midpoint to preserve half-paise values. Equality passes. The options
`outside` count still measures midpoints. `either_outside` counts a book once
when either side fails, and `side_only` counts those missed by the midpoint.
Below 95% coverage is incomplete. No usable snapshots
means unavailable. Discrepancies can reflect timing, and INDmoney does not
provide exchange timestamps in this response. Never use this comparison
alone to set the paper worker's feed verification flag.

Operations groups observations into five-minute intervals. Timing shows the
95th percentile of Groww event age at poll per eligible book, INDmoney request
duration per batch including slow requests, and absolute receipt gap per matched
poll. Price percentages use matched books only. The
[INDmoney WebSocket](https://api-docs.indstocks.com/Websockets/) supports depth
subscriptions. Its send time and last-trade time cannot establish when the best
bid or ask changed. Full HTTP quotes continue independently of the socket.

Migration 0006 adds `groww_depth_events`. During regular hours the recorder
queues Groww protobuf bytes and SDK callback arrival times. A separate writer
stores the event timestamp when decodable and stamps each batch immediately
before insertion. The timestamp excludes commit time. Check `depth_archive`
logs for drops, failed writes and undated payloads. The bounded queue can lose
events under pressure or on abrupt shutdown. Monitor database growth after rollout.

Run `python -m research.freshness YYYY-MM-DD` in the validation container or
set `DATABASE_URL` to the market archive. Each completed session starts with
independent in-memory paper accounts. The nominal three-second clock admits
only independent quotes received by decision time. Option event age at each
step is capped at 1, 2, 3, 5 or 10 seconds for entries and exits. The study
uses archived polling snapshots and the existing model context. It counts
book observations across steps, so a book can recur. Compare ready scored
minutes before interpreting completed trades. Open exposure leaves net
performance undefined. No settings are applied to the worker.

### INDmoney research capture

Off by default. For a one-session pilot, use the approved IST session date,
for example `INDMONEY_RESEARCH=2027-01-04`, in the recorder Compose environment.
`0` disables research and `1` enables every approved session. A dated value
does not repeat on subsequent days. Apply changes **outside recording hours**
before creating the INDmoney container. Do not restart during recording. No second login or token
file is needed: the background collector uses a separate HTTP session with the
recorder's in-memory token and the same F&O instrument list. The
[after-hours check](STATUS.md) verified access to the sampled endpoints.
[INDmoney's published limits](https://api-docs.indstocks.com/conventions/)
list five requests per second and 100,000 per day for each of the data and
quote categories. The two chain calls per minute add 750 data calls per
regular session. Check concurrent traffic and throttling during the pilot.

- During the approved session, request the nearest two NIFTY expiries once
  per minute with `strike_count=10` per side of ATM. Migration `0010` or the
  collector creates `indmoney_research_chains`. Compare counts per expiry
  against the number of session minutes (375 on a regular day). Check
  `snapshot.partial`, `missing_fields`, request-to-receipt delays and the
  independent recorder's three-second cadence. A partial row is not full
  coverage. HTTP 4xx stops chain polling for that run without logging in again.
  The [chain contract](https://api-docs.indstocks.com/utility/) implies 21
  distinct strikes and 21 complete CE/PE pairs. Check `strike_count` and
  `paired_strikes` separately. Inspect `missing_legs` for absent sides and
  `missing_strikes` for gaps inside the returned span against the expiry
  master. Completeness does not establish quote freshness or liquidity.
- Leave the service running through five minutes after a regular close and
  completion of the [history fetch](HISTORICAL_DATA.md#research-context).
  Check `INDmoney research` logs for missing instruments, rejected requests
  and bar counts. Do not run the standalone history CLI concurrently.
- If primary coverage degrades, disable the flag for the next session.
  These observations are not independent fill evidence or paper inputs.

#### One-session pilot checklist

Use only one pilot per session. If multiple switches match the IST date
(including persistent `INDMONEY_RESEARCH=1`), the recorder logs
`conflicting pilots disabled` with their names and skips all matching pilots.
Normal polling and configured depth remain active. If stream startup fails,
`stream unavailable, continuing HTTP` means the HTTP samples can still arrive
while depth and streamed futures OI are unavailable. Review coverage before
advancing to another pilot.

1. Release the reviewed commit using the [guarded rollout](DEPLOY.md) with
   research off. Confirm that the worker is paused and flat, and that the
   existing recorder is in standby. Do not bypass the deployment window.
2. With explicit approval, from `~/athena-postgres/recorder` outside the
   protected window, set the date for just the INDmoney service. For example:

   ```sh
   INDMONEY_RESEARCH=2027-01-04 INDMONEY_FUTURES_OI=0 INDMONEY_CONSTITUENTS=0 docker compose up -d --no-deps --no-build indmoney
   docker compose exec -T indmoney printenv INDMONEY_RESEARCH INDMONEY_FUTURES_OI INDMONEY_CONSTITUENTS
   ```

   This override is not persistent across Compose recreations. Check the date
   again after any release. To cancel before the session, repeat with `0`.
3. Check for the two expected expiries at startup. After the history fetch
   (normally shortly after 15:35 IST), inspect
   `docker compose logs --since 1h indmoney | grep indmoney_research_quality`.
   Missing output is **not** a pass. The JSON `review` list flags:
   - `chain_coverage`: fewer than two expiries, incomplete request minutes
     or receipts crossing the minute boundary. Inspect `missing_field_minutes`,
     `first_missing_ist`, `invalid_clock` and `p95_latency_ms` by expiry.
   - `quote_timing`: fewer than 7,500 receipts in a regular session, gaps
     over six seconds including session edges, or requests outside 0–1.5 s.
   - `history_coverage`: the current fetch did not archive two futures and
     India VIX with 375 bars each. Special sessions skip this fetch.
4. After the closing audit, compare the pilot with the research-off baseline
   using `python -m research.session_quality 2027-01-01 2027-01-04` in the
   validation container. Review both price and event comparisons. An empty
   `review` list alone does not verify prices, market freshness or trading readiness.

### NIFTY futures open interest pilot

Use a separate approved session **after** the option-chain pilot. Leave
`INDMONEY_RESEARCH=0` and keep the normal depth setting. Outside recording
hours, set `INDMONEY_FUTURES_OI` in recorder Compose to that session's exact
`YYYY-MM-DD` IST date. The default `0` is off; `1` does not enable continuous
capture. Follow the same approval, release and recreation checks as for the
one-session pilot. No additional login or price connection is needed.

The recorder resolves the front and next unexpired NIFTY futures from the
daily F&O master. Missing or ambiguous mappings disable futures capture.
It subscribes to [full mode](https://api-docs.indstocks.com/Websockets/)
alongside the existing option depth subscription. Migration `0011` or the
enabled recorder creates `indmoney_futures_ticks`. Each matched in-session
message, including duplicates, goes to its own bounded writer with the raw
payload, expiry-based contract name, token, OI, volume, LTP and four clocks.
`last_trade_at` is the last trade, **not** the OI update time. `sent_at` is
broker send time, `received_at` is the earliest possible local availability,
and `written_at` precedes insertion. Never backdate OI to the last trade.

- Check `indmoney_futures` counts for saved, dropped, queued and failed writes.
  Queue pressure, connection outages or abrupt shutdown can lose ticks.
  Check database growth before a second session.
- `indmoney_futures_quality` reports cumulative processed ticks per contract
  before database commit, not guaranteed saves. Compare missing or invalid
  OI, explicit zero OI, changes between consecutive valid values, missing
  volume and suspect clocks. No changes do not prove the feed is current.
- Verify both contracts in the archive and compare the normal depth and
  quote cadence with the research-off session. A subscription log alone
  does not confirm entitlement, intraday OI updates or price accuracy.

### Prepare a dated NIFTY 50 roster

Run from the project root in the research environment. Use a fresh output
directory outside version control. The first command is suitable for an
external pre-open job; the recorder does not install or run a scheduler.

```sh
python -m research.nifty_roster 2027-01-06 data/rosters
python -m research.nifty_roster 2026-12-30 data/rosters --archive /path/to/dated-members.csv --weights /path/to/dated-weights.csv
```

Without `--archive`, the importer requests the [current Nifty Indices CSV](https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv)
only on the specified approved IST trading date before open. On a timeout,
connection failure (except TLS errors) or HTTP 5xx, it tries the
[NSE archive CSV](https://archives.nseindia.com/content/indices/ind_nifty50list.csv)
once if still before open. Allow time for both requests. Redirects, HTTP 4xx
and invalid membership fail the import. Check the actual URL in `source`.
Schedule it
before the recorder starts two minutes before open. It saves the original
CSV, records receipt time and source hash, and writes `nifty50-YYYY-MM-DD.json`.
Do not assume the undated list reflects a scheduled rebalance. Review the
membership before provisioning the JSON for the [pilot](#nifty-50-constituent-pilot).
Failures do not fall back to yesterday's list. Existing files are not replaced.

- For `--archive`, prepare a reviewed CSV with columns
  `session,available_at,Symbol,Series,ISIN Code`. Use 50 NSE `EQ` rows.
- Either path accepts an optional reviewed `--weights` CSV with columns
  `session,available_at,Symbol,ISIN Code,weight_pct`. Supply percentages as
  numbers, not fractions or percent strings. Partial weights remain unweighted.
- Each dated row needs the exact `YYYY-MM-DD` session and its publication
  timestamp with offset, e.g. `2026-12-29T18:00:00+05:30`. The latest source
  time governs availability. Retain original files; hashes identify the
  versions but cannot verify the declared dates. For dates outside the default
  calendar, supply a reviewed `--calendar` JSON to both commands and the report.

### NIFTY 50 constituent pilot

ATH-018 is off by default. Use a separate approved regular session, not the
option-chain or futures OI pilot. No new login is required. Follow the
[one-session checklist](#one-session-pilot-checklist) for release and timing
guards. Before startup, provide a reviewed UTF-8 JSON roster in the existing
read-only INDmoney mount at `/run/indmoney/nifty50-YYYY-MM-DD.json` and set
`INDMONEY_CONSTITUENTS` to that exact IST session date. `0` and `1` do not
enable capture. Keep the roster outside the repository.

Example **fragment** with synthetic identifiers; the actual file needs 50 members:

```json
{
  "session": "2027-01-06",
  "source": "Dated index publication and revision identifier",
  "available_at": "2027-01-05T17:00:00+05:30",
  "members": [
    {"symbol": "EXAMPLE", "isin": "INE000000001", "weight_pct": 2.15},
    {"symbol": "EXAMPLE2", "isin": "INE000000002"}
  ]
}
```

Use an authoritative roster effective on the session date. `available_at` is
the latest publication time of the included data, with offset, no later than
loading or market open. The recorder checks these declarations, not their
authenticity. Use exact NSE `EQ` symbol and ISIN pairs. Duplicate, missing or
conflicting mappings stop this collector, not independent sampling. Do not
edit the roster mid-session. Omit unknown weights. Any missing weight means
`weighted=false` for the whole session. Complete positive percentages must
sum to 100 within 0.25 percentage points; no weights are imputed or rescaled.

The background collector requests all 50 full quotes once per minute and
requests same-day candles in ten batches of five starting five minutes after
close. Check `indmoney_constituent_quality` in the recorder logs. A complete
regular day has `received=complete=375`, `incomplete_quotes=0`,
`history_bars=18750` and empty `history_gaps`. Inspect `expected - received`
separately: missing batches do not count toward `incomplete_quotes`. Missing
output is not a pass. Verify independent quote timing and review the
[archive rules](HISTORICAL_DATA.md#constituent-observations) before using the data.

## Event comparison and session grades

The INDmoney recorder uses its existing daily token for the price WebSocket.
It subscribes to five levels of depth on the selected NFO option tokens.
The independent index remains on HTTP. No additional credential is needed.
Set `INDMONEY_DEPTH=0` in the recorder Compose environment before recreation
to run HTTP only. The socket reconnects and resubscribes after disconnects
or 60 seconds without depth. A 401 or 403 handshake ends socket retries for
that capture. The HTTP loop continues. Check `indmoney_depth` log counts for
saved, dropped, failed and undated messages. Confirm receipt counts rather
than relying on the subscription request log.

Migration 0007 adds `indmoney_depth_events`. The recorder also creates the
table on startup of a scheduled capture if absent. Each mapped depth packet
preserves its original bytes, instrument token, canonical contract key, broker
send time, local receipt and pre-insert time. Inspect volume after deployment.

The closing report merges the two streams by local receipt time. Each Groww
callback uses the latest INDmoney depth already received for that exact
expiry, strike, option side and lot. The same independent observation can
match multiple updates. A malformed book clears the previous quote. Groww
event age is capped at ten seconds. The INDmoney send time must be within
1.5 seconds of the Groww callback. Both source clocks must fall between the
session open and their respective receipts. Differences can include clock
skew, queueing and broker publishing cadence.

`event_comparison` includes bid and ask tolerance failures, exact quantity
differences, spread differences and the mean absolute spread gap across
matches in paise. The receipt-gap buckets have inclusive upper limits of
100, 250, 500, 1000 and 1500 ms. Each example contains best bid and ask in
paise followed by the two quantities. Liquid agreement requires prices
within tolerance, at least one lot on each side and both spreads inside
the worker limit. A paired minute has such evidence for a call and put at
the same strike, expiry and lot during that minute. This does not imply
simultaneous execution.

The daily view displays `data_quality` after close. The following initial
research rules apply in descending order of severity.

| Grade | Interpretation |
|---|---|
| D | No usable index samples or no liquid paired batches |
| C | Local issues, gaps over six seconds, missing minutes, missing runtime depth or pending contracts |
| B | Local checks passed but independent polling or stream evidence is missing, insufficient or divergent |
| A | Poll comparison within tolerance, no invalid or divergent matched events, and at least 95% event, minute and liquid pair coverage |

Grades describe the capture. Trading controls, replay eligibility and model
weights are unchanged. Older sessions without stream evidence cannot earn A.
For multiple completed dates, run `python -m research.session_quality 2026-12-28 2026-12-29`
in the validation container. It reads the market archive and prints one JSON
record per date without rewriting historical reports.

## News and market context

The validator writes one JSONB object per capture to
`athena_market.public.context_snapshots`. Its key is the trading date and
the timezone-aware capture time. Each object contains US closes, news,
and collection errors. The Lab reads these objects in capture order.
Reconstructed searches never enter this archive.

The validator scores each unique title locally with FinBERT. The observation
time follows inference. For each weighted decision, the worker averages
positive minus negative probabilities over the preceding 24 hours, using
12-hour exponential decay. The existing news weight applies once before
tanh. The default equal-weight model assigns 1/12. A failed refresh can use
the last successful score for up to 20 minutes from its original observation.
An empty successful refresh, expired score or inactive model weight leaves
the weighted signal unavailable. A valid neutral score is zero.

The worker stores the selected snapshot timestamp (or null) in decision
visibility for deterministic audits. Nominal replay preserves the original
technical-only archive through 30 December 2026 for days without FinBERT.
The offline study keeps its technical control. In the Lab, a nonzero news
override substitutes VADER for FinBERT in the experimental variant.

At startup the validator creates the table if needed, grants the monitor
role SELECT and imports existing `/reports/YYYY-MM-DD.context.json` files.
Identical imports are safe to repeat. Conflicts abort the import without
overwriting data. Keep the original files for rollback. Alembic revision
`0003` covers managed installations. Market database backups include the table.

Run this query in `athena_market` to inspect the latest scored headlines.

```sql
SELECT s.trading_day, s.observed_at AT TIME ZONE 'Asia/Kolkata' AS captured_ist,
       (n->>'published')::timestamptz AT TIME ZONE 'Asia/Kolkata' AS published_ist,
       n->>'title' AS headline, n->>'publisher' AS publisher, n->>'url' AS article_url,
       (n->>'score')::double precision AS vader_compound,
       (n->>'finbert_score')::double precision AS finbert_score,
       s.payload->'finbert'->>'revision' AS finbert_revision,
       s.payload->'news_model'->>'version' AS vader_version, n->>'id' AS title_hash
FROM context_snapshots AS s
CROSS JOIN LATERAL jsonb_array_elements(s.payload->'news') AS article(n)
WHERE n ? 'title'
ORDER BY s.observed_at DESC, published_ist DESC
LIMIT 50;
```

The capture time applies to every item in that snapshot. The RSS link may
redirect through Google News. Missing publisher or link fields remain null.
The score uses the stored title, including any publisher suffix. The hash
uses normalized text for deduplication. For a FinBERT comparison, use the
exact stored title and the same capture time, publication window and decay
as VADER. Repeated captures of a headline are observations of the same news.
Older hash-only rows are excluded by the query and remain usable for VADER replay.

## Record and replay NIFTY depth

Inspect the recorder from `~/athena-postgres/recorder` using `docker compose logs --tail 30 recorder`. Use a single recorder per database. Preparation starts two minutes before the approved opening time.

Use a separate DATABASE_URL for real capture, never a development database
with mock-trained weights. From the repo root, using the project environment:

```bash
# Replay an existing recording
python -m scripts.nifty_session replay 2026-12-28
```

For isolated capture, run `python -m scripts.nifty_session record YYYY-MM-DD` during an approved session. Recording requires live Groww credentials. The first run adds three
tables via init_db. Use one recorder per database. It tracks the nearest three
strikes of the nearest expiry and keeps prior subscriptions. Repeat
`--retain SYMBOL` for contracts to restore after restarting.

### Index retries and depth availability

The recorder targets one regular batch every three seconds, including time
spent processing that batch. A rejected index snapshot triggers another read
of the subscribed cache every 200 ms, up to ten retries during the first
three seconds of the session and three retries thereafter. Retries end at
the continuous close. Look for `index_retry` and `index_rejected` in recorder
logs. The first accepted sample can still differ from the published open.

### Investigating invalid index reads

The recorder creates `index_anomalies` at startup. Alembic revision `0002`
supports managed databases. Every failed validation is archived separately,
including retries, optional probes and closing observations. Attempts start
at 1. A row with `retried = true` prompted another read. Repeated event
times are intentional. Only valid prices enter `index_samples`.

The pinned Groww SDK exposes the NIFTY protobuf message in its feed cache.
`raw_payload` stores those bytes and `response` stores the decoded index
response. Missing messages or decoded-only clients have no raw bytes.
Undecodable messages retain their bytes with reason `decode_error`.
An omitted price and zero may serialize identically. Historical logs
cannot restore missing payloads. Keep the archive private.

Use the market database to inspect recent live reads in PostgreSQL.

```sql
SELECT observed_at AT TIME ZONE 'Asia/Kolkata' AS observed_ist,
       event_at AT TIME ZONE 'Asia/Kolkata' AS event_ist,
       source, attempt, retried, reason,
       response #>> '{NSE,CASH,NIFTY,value}' AS price,
       response, encode(raw_payload, 'hex') AS protobuf_hex
FROM index_anomalies
WHERE NOT simulated
ORDER BY observed_at DESC
LIMIT 20;
```

### Depth availability

Fresh quotes with zero price and quantity on one side and positive values
on the other are classified as `no_bid` or `no_ask`. Both remain unavailable
for execution. Inconsistent zero fields remain invalid. Historical reports
retain their original counts. See the [29 December audit](NIFTY_AUDIT_2026-12-29.md).

### Optional one-second index experiment

By default no extra observations are collected. To evaluate one approved
session, set `INDEX_PROBE_DAY=YYYY-MM-DD` in the recorder project's
`.env` before a normal deployment outside recording hours. Use the IST
session date. Subsequent dates automatically skip the experiment.

The same recorder reads the index cache at one and two seconds between
regular polls. Slow cycles skip missed reads. Only the extra ticks use
`groww_index_probe`. They are excluded from signals, paper execution,
regular OHLC, replay and closing verification. An exception during an
extra read or write disables the probe for that process and logs
`index_probe_disabled`.

In Daily reconciliation, expand Feed quality and replay details to compare
distinct events, ranges and maximum observation gaps. The report JSON
also includes sample counts, opening delays and gaps over six seconds under
`reconciliation.local.index_probe`. Compare depth lag and resource use
with ordinary sessions before considering any permanent cadence change.

## Closing window

The [NSE auction FAQ](https://nsearchives.nseindia.com/web/mediaattachment/2026-11/FAQs_for_CM_and_FO_FOR_CAS_2.0_20261109152618.pdf)
describes the index calculation and session timings in questions 10–15.
From 7 December 2026, regular equity closing auctions run from 15:30
to 15:40 IST, followed by matching and confirmation through 15:45.
Index derivatives generally trade to 15:45, with a 15:30 cutoff for
expiring contracts on expiry day. Athena ends all option sampling at
15:30 on regular days, regardless of expiry. This avoids using an assumed
weekday or a contract that has stopped trading.

| Regular session (IST) | Athena behavior |
| --- | --- |
| 09:15–15:30 | Continuous index and option sampling. Paper entry cutoff 15:20, scheduled exit request 15:25. |
| 15:30–15:45 | Index only, stored as `groww_closing_index`. Existing worker, Lab and replay queries exclude this source. |
| 15:47 | Begin replay and daily reconciliation. The separate paper account summary may be available earlier. |

The extension applies only to allowlisted 09:15–15:30 sessions under
the revised rules. Special sessions keep their configured end and a
two-minute reporting delay. Do not extend the strategy calendar to 15:45.

For each regular-session tick, compare its price against the Yahoo Finance
minute low and high using exchange event time, rounded to two decimals.
Missing ranges are counted separately. The original five-basis-point
minute-close test remains in effect. The report records distinct post-close
events and minutes covered. The latest fresh index event from 15:40 up to
15:45 is a candidate, never an assumed auction print. Its price must match
NSE to two decimals. No final tick, a mismatch or an unavailable daily file
requires review. The published daily high or low can differ from the
continuous range if the confirmed close sets that extreme.

Verify the next regular report under Daily reconciliation. Check the
event and receipt timestamps in the JSON, and investigate sparse updates
before concluding that the broker distributes closing auction data.

[Session allowlist](../config/sessions.json) covers Dec 28–31, 2026 and 251
regular sessions in 2027 per [NSE/FAOP/78112](https://nsearchives.nseindia.com/content/circulars/FAOP78112.pdf).
October 29 is excluded pending Muhurat hours. Check subsequent circulars
for changes. Times are IST; unlisted dates are blocked.

During each session the worker checks recent index cadence and freshness
and looks for a liquid CE/PE pair within 100 points of spot, even when paused.
Feed checks measure recorded observations, not the transport connection.
They cannot independently confirm price units or activate trading.
The signal panel uses completed sampled bars and displays signed contributions
before tanh, not probabilities. Readiness and signal panels show the worker's
latest check; the date selector controls the historical chart and depth table.

The portfolio aggregates completed forward trades by option side and entry hour.
Missing ratios are undefined, not zero. After close the worker saves a report
including failed-check episodes even for a monitored, paused session. Alerts
appear on the dashboard and in worker logs, not external messaging services.

Replay reports minute checkpoints and counts of fresh paired quotes and
scoreable minutes. Depth older than 10 seconds is rejected. Technical inputs
are sampled index ticks, not exchange candles; 50 consecutive minutes are
required after a gap. Missing model history uses equal weights. Eligibility
is a data check, not an order, fill or performance result.
