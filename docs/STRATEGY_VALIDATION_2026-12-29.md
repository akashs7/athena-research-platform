# Strategy Studio validation · 28–29 December 2026

**Decision.** Keep paper entries paused. The weighted model never reached
its entry threshold. Lower thresholds produced trades, but each positive
two-session result depended on one winner. These two sessions are development
data and cannot serve as an untouched holdout.

## Verification and scope

[Deployment #8](https://github.com/akashs7/athena-research-platform/actions/runs/52563991642)
succeeded. The home server reported revision `bfc15ec`, HTTP 200 on the
internal health endpoint and both completed sessions in the Lab. The deployed
index page, Lab module, studio script and favicon matched the tested Git
files by SHA-256. A local Chrome check used the two actual replay responses
to check the comparison, trial list and both 375-minute timelines at 390 px.
The public Cloudflare login path was not part of that check.

Four calls to the deployed Lab used unsimulated Groww inputs, a three-second
replay clock and separate in-memory accounts. Each session began with
₹100,000. Use one lot, ₹1 maximum spread, ₹250 stop trigger, 90-minute
hold, one tick of adverse slippage per fill, the existing estimated fee
schedule and the existing daily limits. All P&L below is simulated, in
rupees after costs. Times are IST.

Both passes reproduced the complete weighted and EMA results and the 0.10
variant exactly, including fills. All portfolio fills and 629 closed trial
results reconciled to the fee function and integer-paise cash flows. No
portfolio ended with open exposure. One independent hypothetical trial did.

The forward worker was paused for every check on both days. The archived
worker audit had 36 differences on December 28 before visibility tracking
and zero on December 29. Repeatability on the nominal clock does not prove
full forward parity. Both sessions carry feed-quality flags. See the
[December 28](NIFTY_AUDIT_2026-12-28.md) and [December 29](NIFTY_AUDIT_2026-12-29.md)
capture audits.

## Why weighted v1 waited

Each day had one opening feed block, 49 unscored warm-up waits, 315 scored
waits below threshold and 10 entry-cutoff blocks. All 325 scored minutes
each day had eligible inputs. The filter is applied to the absolute score.

| Session | Minimum | Maximum | Positive scores | Positive with ADX removed |
|---|---:|---:|---:|---:|
| Dec 28 | −0.05005 | +0.16258 | 240 | 195 |
| Dec 29 | −0.06835 | +0.10700 | 190 | 131 |

All 650 observations used the default model. Only four of twelve registered
inputs contributed, each with weight 1/12, zero mean and unit scale. Missing
inputs were skipped without redistributing weights. Reaching 0.60 requires
a pre-tanh magnitude of about 0.693. The observed peak was about 0.164.
Even tripling all four contributions to give each a quarter weight would
only raise the maximum absolute score to about 0.456.

ADX measures strength in either direction. Adding its positive contribution
increased the number of positive scores from 326 to 430. EMA divergence
averaged just 0.000036 in absolute contribution on each day. Test directional
confirmation and feature scaling separately before changing thresholds.

## Portfolio comparison

The first pass added six thresholds to the weighted and EMA baselines.
Signal counts include qualifying minute scores before portfolio and time
restrictions. A dash means no closed trade. Drawdown is the worst intraday
peak-to-trough equity decline across the two sessions.

| Strategy | Signals | Wins / closed | Dec 28 | Dec 29 | Combined net | Drawdown |
|---|---:|---:|---:|---:|---:|---:|
| Weighted 0.60 | 0 | 0 / 0 | — | — | — | — |
| EMA 20/50 | 650 | 0 / 4 | −558.77 | −411.78 | −970.55 | 990.67 |
| Weighted 0.05 | 156 | 1 / 5 | +4,701.22 | −559.62 | +4,141.60 | 3,552.33 |
| Weighted 0.10 | 11 | 1 / 3 | +2,961.36 | −646.81 | +2,314.55 | 2,857.76 |
| Weighted 0.15 | 2 | 0 / 1 | −307.26 | — | −307.26 | 1,099.63 |
| Weighted 0.20, 0.25, 0.40 (each) | 0 | 0 / 0 | — | — | — | — |

At 0.05 the December 28 10:15:06 call earned ₹5,295.25. The other four
trades lost ₹1,153.65 combined. At 0.10 the December 28 10:18:06 call
earned ₹2,961.36. The two December 29 trades lost ₹646.81 combined.
Both winners came from the same morning move.

### Indicator removal at 0.10

The second pass used a 0.10 control and five variants. Set the specified
multipliers to zero and leave all others at one. The 0.10 control was
chosen after observing sparse scores, so these comparisons are exploratory.

| Removed | Signals | Wins / closed | Dec 28 | Dec 29 | Combined net |
|---|---:|---:|---:|---:|---:|
| None | 11 | 1 / 3 | +2,961.36 | −646.81 | +2,314.55 |
| EMA spread | 11 | 1 / 3 | +2,961.36 | −646.81 | +2,314.55 |
| RSI | 3 | 0 / 1 | −307.26 | — | −307.26 |
| MACD histogram | 0 | 0 / 0 | — | — | — |
| ADX | 6 | 1 / 1 | +1,533.77 | — | +1,533.77 |
| EMA spread and ADX | 6 | 1 / 1 | +1,533.77 | — | +1,533.77 |

## Skipped decisions

The Lab tested each skipped nonzero score separately with a fresh budget.
The trials overlap and share quotes. They cannot be summed into portfolio
returns. The 20 cutoff decisions stayed unfilled.

| Session | Closed | Profitable | Mean net | Median net | Unresolved |
|---|---:|---:|---:|---:|---:|
| Dec 28 | 315 | 43 | −29.64 | −276.60 | 0 |
| Dec 29 | 314 | 27 | −49.73 | −270.75 | 1 |

Only 70 of 629 closed trials were profitable (11.1%). Mean net was −₹39.67
and median net −₹272.36. A loss trigger caused 552 exits. On 409 closed
trials the realised loss exceeded ₹250. The trigger requests an exit and
the next executable bid determines the fill.

- Dec 28, 10:10, score +0.00090. The 25,200 call entered at ₹86.60
  and exited at ₹208.80 for +₹7,867.20 after costs.
- Dec 29, 10:13, score −0.00458. The 25,400 put entered at ₹47.15
  and exited at ₹130.75 for +₹5,369.09 after costs.
- Dec 29, 15:04, score −0.00949. The expiring 25,150 put entered at
  ₹3.10 at 15:04:06. There were 201 missing liquidation marks during the
  position. The December 29 audit confirms zero bids from 15:23:20
  through the last sample, including the 15:25 square-off window.
  The session ended unresolved. No exit or P&L
  was invented. This was a hypothetical trial only.

## Next validation

1. Freeze these runs as a baseline. Separate expiry and non-expiry days.
2. Compare ADX as a strength filter with its existing signed contribution.
   Test input scaling independently, using only earlier sessions for fitting.
3. Measure stop overshoot, unexecutable exits and spread sensitivity on
   further recordings. Review independent option quotes before enabling entries.
4. Reserve later sessions for holdout evaluation. Follow the 60-session
   review milestone in the [delivery plan](DELIVERY_PLAN.md).
