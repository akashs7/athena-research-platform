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

For isolated capture, run `python -m scripts.nifty_session record YYYY-MM-DD` during an approved session. Recording requires live Groww credentials and stops at close. The first run adds three
tables via init_db. Use one recorder per database. It tracks the nearest three
strikes of the nearest expiry and keeps prior subscriptions. Repeat
`--retain SYMBOL` for contracts to restore after restarting.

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
