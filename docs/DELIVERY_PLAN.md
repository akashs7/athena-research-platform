# Athena delivery plan

**First release:** run a NIFTY intraday long-option paper bot on the home server with ₹1,00,000 virtual cash. From a phone or laptop, see why it traded or waited, inspect net results, and stop it safely. Closing the browser must not stop the worker. The paper deployment must have no broker order path.

## Current priorities · 30 December 2026

[Deployment #9](https://github.com/akashs7/athena-research-platform/actions/runs/52579753188)
is running on the home server. Paper entries remain paused. See the
[session review](STATUS.md) for the failed checks and their timing.

### P0 — Data capture and model accuracy

Prioritize reliable NIFTY recordings and news capture together. Use the
headline-only FinBERT model as the baseline for measuring whether article
content improves 60- and 120-minute forecasts.

#### Capture news as it becomes available

The [article study](SENTIMENT_STUDY.md#full-article-study) is implemented
for full-text RSS feeds. No publishers are configured. Production capture,
independent quote coverage and held-out results remain unverified.

- [ ] Verify that PostgreSQL receives original headlines, publisher, URL, publication time, capture time and both sentiment scores. Confirm replay can reproduce each decision from stored inputs.
- [x] Capture RSS summaries and publisher-supplied article bodies independently of market recording. Preserve headlines when full text is missing.
- [x] Store summaries and article versions in PostgreSQL with the source URL, content hash, retrieval time, extraction status and failure reason. Record when each score became available. Never use a later revision in an earlier decision.
- [ ] Identify syndicated and duplicate stories across publishers. Report unique stories, extraction success, missing content and time to first usable score by publisher.

#### Measure the value of article content

- [x] Score paragraphs with FinBERT, splitting long passages within the model's token limit. Save individual scores, model revision and the aggregation method. Keep summary-only observations distinct from full articles.
- [x] Track headline sentiment, content sentiment and divergence independently. Define divergence as content minus headline sentiment for the same story. Flag opposite signs and leave divergence missing when either score is unavailable.
- [x] Fit research-only candidate weights using earlier sessions and compare indicator contributions on later sessions with independently confirmed prices.
- [ ] Extend the [sentiment study](SENTIMENT_STUDY.md) to compare headline-only, content-only, combined and divergence variants on the same eligible decision minutes. Report coverage across all minutes, including missed signals from delayed or unavailable articles.
- [ ] Measure directional accuracy, abstentions and sample counts at both horizons. Compare paper trade count, net P&L after costs and drawdown under identical execution rules. Check whether results depend on a single publisher, session or duplicate story.

**Decision before changing weights** — Define success criteria before testing
on held-out sessions. Record whether any accuracy gain persists after accounting
for capture delays, coverage and trading costs. Keep headline-only scoring in
place if the evidence is inconclusive.

#### Market capture and validation

- [x] Compare recorded worker observations with deterministic replay. December 29 and 30 had zero differences.
- [x] Verify a separate post-close observation against NSE on December 29.
- [x] Investigate the December 30 failures and distinguish index availability from missing option depth.
- [ ] Identify why nonpositive index values persisted after 15:00 and verify recovery on a later session.
- [ ] Confirm the December 30 NSE daily reference when published. Preserve missing intraday samples.
- [ ] Verify a simultaneous call and put independently and review the pre-open heartbeat before enabling entries.

### Research Lab and dashboard

- [x] Deploy the Athena favicon, Signals guide, decision timeline, score charts and feed overview.
- [x] Compare isolated weighted and EMA accounts, explore thresholds, remove indicators and save experiments.
- [x] Evaluate US VIX, S&P 500 and headline sentiment separately and together on two reconstructed sessions.
- [ ] Evaluate captured external inputs on new complete sessions and quantify missing coverage before changing weights.
- [ ] Keep phone acceptance and recovery drills open. Broader operations work and Telegram remain on hold.

## Milestone sequence

| Phase | Milestone | Depends on | Estimated developer days |
|---|---|---|---:|
| M1 | Reproducible setup and quote-access decision | Existing repository | 2–3 |
| M2 | Record and replay a NIFTY session | M1, authorised feed for real capture | 4–6 |
| M3 | Simulate a complete trade with enforced limits | M1; M2 for real replay | 5–8 |
| M4 | Run unattended and recover after interruption | M2 + M3 | 4–6 |
| M5 | Monitor and control the worker privately | M4; UI can start against M3 fixtures | 4–7 |
| M6 | Release v1 on the home server | M4 + M5 | 2–4 |
| M7 | Evaluate forward results | M6 | Measured in market sessions |
| M8 | Consider supervised live trading | M7 review and separate approval | Not scheduled |

**Planning estimate:** 21–34 developer days through v1 for one developer, excluding provider delays and observation time. Re-estimate after M1. Track tasks here; record test evidence, dates and blockers in [STATUS.md](STATUS.md). Milestone IDs are independent of the earlier research phase numbers.

## M1 — Verify the foundation

- [x] 1.1 Create an isolated Python environment, install pinned or recorded dependencies, run pytest and a mock ingestion cycle against a disposable database. Record failures and versions.
- [ ] 1.2 Test real NIFTY candles and the historical fallback. Check timezone, gaps, duplicates and whether a row represents a complete candle or a single tick.
- [ ] 1.3 During market hours, resolve one call and one put. Verify expiry, strike, lot size, tick size, timestamp, bid, ask and available size. Document history depth and feed limits.
- [ ] 1.4 If unavailable, compare authorised alternatives by coverage, storage rights, cost and reliability. Continue M2/M3 with labelled fixtures; do not report fixture performance.

**Exit:** publish a test baseline and a feed decision with redacted sample records or a named blocker. Real-data milestones remain open until a feed passes.

## M2 — Build the replay dataset

- [x] 2.1 Add database migrations for instrument versions and quote snapshots. Store source, event time, observed time and simulation flag. Make repeated ingestion idempotent.
- [x] 2.2 Start a read-only recorder on the home server. Capture eligible strikes and keep tracking open contracts even when the nearest strike changes.
- [x] 2.3 Apply the exchange calendar in Asia/Kolkata; store UTC. Flag stale, crossed, missing and invalid quotes. Report usable coverage by session.
- [x] 2.4 Add an as-of cutoff to feature and model loading. Use only inputs available by decision time and weights fitted on matured labels. Keep incomplete end-of-day labels out of training.

**Exit:** replay one recorded session twice with identical decisions. Appending future data must not change past signals. Inject a quote gap and verify the entry is rejected.

## M3 — Build the strategy, risk checks and paper broker

- [x] 3.1 Version one baseline: bullish → consider buying a call, bearish → consider buying a put, otherwise wait. Specify thresholds, expiry, strike, spread limits, holding period and closing cutoff before testing.
- [x] 3.2 Set configurable premium, lot, open-position, daily loss and trade-count limits. Start paper tests with at most one lot and one position. Reject missing limits or an unaffordable minimum lot. No short options, futures or overnight entries.
- [x] 3.3 Simulate buys at the next eligible ask and exits at the next eligible bid. Model latency, available size, slippage and dated fees. Never invent an exit when quotes disappear; flag unresolved exposure.
- [x] 3.4 Persist decisions, rejection reasons, orders, fills, cash and positions. Separate realised and unrealised P&L. Use the same strategy and risk checks for replay and forward simulation.

**Exit:** reconcile a hand-calculated round trip including fees. Test no-trade, insufficient cash, stale data, day-end exit, missing exit quote and daily lockout. Replay real contracts before claiming option results.

## M4 — Run the bot independently

- [x] 4.1 Implement a single active worker, heartbeat, exchange-session scheduling and durable command IDs. Default to paused on first boot.
- [x] 4.2 Define controls: pause blocks entries but manages exits; close-all requests simulated exits; emergency stop also cancels pending entries and latches the lockout until reviewed.
- [x] 4.3 Restore positions and risk counters after restart. Block new entries on feed loss, inconsistent state or database failure. Alert on stale data and unconfirmed exits.
- [x] 4.4 Generate a daily summary of decisions, skipped trades, fills, costs, drawdown, open exposure and incidents.

**Exit:** interrupt the worker mid-position, restart and replay a duplicate command. Verify no duplicate fills, no reset of risk limits and no silent loss of exposure.

## M5 — Deliver the private web app

- [x] 5.1 Add a FastAPI service for account, heartbeat, decisions, positions, performance and commands. Record operator, timestamp, request and worker acknowledgement.
- [x] 5.2 Build a responsive dashboard with persistent PAPER label, feed age, equity curve, net P&L, fees, drawdown and trade details. Keep Streamlit for diagnostics.
- [x] 5.3 Add start, pause, close-all and emergency stop. Show pending, confirmed and failed states; never display success just because a request was sent.
- [x] 5.4 Protect all routes with authenticated access, server-side authorisation and request-forgery protection. Test direct API access, expired sessions and repeated clicks.

**Exit:** from a phone and laptop, inspect a decision and stop the worker. Verify unauthorised commands fail and closing the browser leaves the worker running.

## M6 — Deploy and accept v1

- [ ] 6.1 Package UI, API, worker and PostgreSQL in Docker Compose with persistent volumes, private networking, secrets outside Git, health checks and bounded logs.
- [x] 6.2 Verify port 3100 is free and reachable from the existing tunnel connector. Use loopback for a host connector or a private Docker network for a container connector. Protect athena.s7labs.dev with Cloudflare Access before routing UI and API. Do not publish database or worker ports.
- [ ] 6.3 Configure backups, test restore and document rollback. Measure memory and CPU alongside existing containers. Test network loss, reboot and missed heartbeat alerts.
- [ ] 6.4 Run a full market session unattended. Compare the dashboard, ledger and daily report. Verify no live order capability and no unreported open position.

**Exit:** demonstrate authenticated remote access, recovery and a reconciled session report. A no-trade session is valid; use a separate replay to verify the fill path.

## M7 — Evaluate before risking capital

- [ ] 7.1 Freeze strategy and cost assumptions. Predefine acceptable drawdown, loss and operational failure limits. Keep development, historical holdout and forward results separate.
- [ ] 7.2 Compare the weighted signal with a simple technical baseline on the same eligible quotes. Report sessions, trade count, net expectancy, drawdown, spread sensitivity, missed fills and unresolved trades.
- [ ] 7.3 Schedule a first review after 60 trading sessions. Extend observation if evidence is sparse. Report results by expiry proximity and volatility; assess whether a few trades dominate returns.

**Exit:** document continue, revise or stop. Material strategy changes start a new evaluation cohort. Elapsed time or positive paper P&L never enables live orders automatically.

## M8 — Separate future release, disabled by default

- [ ] 8.1 Recheck broker requirements, outbound IP, permissions and connectivity. Cloudflare Tunnel handles inbound access only. Agree explicit real-money capital, lot and loss ceilings separately from virtual cash.
- [ ] 8.2 Test shadow orders without submission, broker reconciliation, partial fills, timeouts, duplicate requests and emergency shutdown. Keep live credentials out of paper services.
- [ ] 8.3 Require manual approval tied to the exact contract, side, quantity, price limit and expiry of each proposed order. Recheck risk at submission and reject changed or expired approvals.

**Exit:** separate owner decision on supervised use. Restricted automation requires a later review and explicit opt-in. BANKNIFTY, futures, advanced ML and LLM explanations are independent backlog items, not v1 dependencies.
