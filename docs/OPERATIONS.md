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
