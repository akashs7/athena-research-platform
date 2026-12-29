# NIFTY 50 root-cause study · 29 December 2026

All times are IST. Evidence comes from the home server's recorder logs, unsimulated
Groww samples in Athena's market database, the 17:48 reconciliation report,
the [NSE daily file](https://nsearchives.nseindia.com/content/indices/ind_close_all_29122026.csv)
and [Yahoo Finance NIFTY 50](https://finance.yahoo.com/quote/%5ENSEI/) minute bars.
The worker was paused for all 7,343 checks. This is a data audit.

| Measure | Continuous sample | NSE daily | Sample minus NSE |
|---|---:|---:|---:|
| First sample / open | 25,358.20 | 25,401.30 | −43.10 |
| High | 25,426.20 | 25,428.95 | −2.75 |
| Low | 25,142.45 | 25,141.80 | +0.65 |
| Last sample / close | 25,218.30 | 25,274.85 | −56.55 |
| Separate closing observation | 25,274.85 | 25,274.85 | 0.00 |

## 1. All 168 invalid depth rows had no executable bid

Of 108,188 depth observations, 168 (0.155%) had bid price and quantity both
zero and a positive ask and ask quantity. They span 129 batches. All three
contracts expired that day and were out of the money at the affected times.

| Contract | Rows | First to last observation | Ask (₹) | Concurrent NIFTY range |
|---|---:|---|---:|---:|
| NIFTY26DEC25150PE | 129 | 15:23:20–15:29:57 | 0.05 | 25,191.60–25,218.70 |
| NIFTY26DEC25100PE | 37 | 15:28:05–15:29:57 | 0.05 | 25,202.85–25,218.70 |
| NIFTY26DEC25350CE | 2 | 15:29:50–15:29:54 | 0.05–0.10 | 25,218.05–25,218.70 |

[Storage and quality checks](../research/replay.py) select the maximum buy
level and flag any nonpositive price or size as invalid. An absent or empty
book produces missing fields. These rows contained explicit zeros. The
pattern is consistent with disappearing expiry-day bids. Top-of-book storage
alone cannot distinguish an empty exchange bid side from provider placeholders.

Every affected batch retained a different qualifying CE/PE pair within 100
points, with at least one lot on both sides, quotes at most 10 seconds old
and spreads at most ₹1. The first affected batch followed the 15:20 entry
cutoff. The replay had 364 waits, 11 blocks, zero orders and zero unresolved
positions. A different strike cannot close an existing position. A hypothetical
holder of an affected contract could still have been unable to sell.

**Action.** Separate no-bid and no-ask counts from malformed data. Preserve
the raw fields and the execution block. Test that a missing bid prevents
selling, invalidates earlier bids and leaves exposure unresolved if necessary.
Verify against simultaneous independent depth before attributing zeros to NSE.

The 18 missing first reads and two stale NIFTY26DEC25400CE observations
(14:08:39 and 14:09:01) are separate categories. No runtime depth rows were
classified as missing.

## 2. Why the first accepted price was delayed

The recorder subscribed at 09:13:11.985 and started sampling at 09:15:00.000328.
The read at 09:15:00.001527 returned a 09:14:59.926 event. The
[index validator](../research/quotes.py) correctly rejected it as before open.
The [poll loop](../data_platform/groww_client.py) then slept three seconds.
The first accepted event was at 09:15:02.526, observed at 09:15:03.010.
The first reference minute spanned 25,333.25–25,398.80. The timing explains
the blind interval. We cannot reconstruct the 43.10-point move from that bar
or assume a faster poll would have matched the official open.

**Action.** Test short, bounded retries for fresh index events at the open.
Keep the pre-open guard. Show the published open with its retrieval time
beside the first observed price. Never use later publications in earlier decisions.

## 3. Sampling cadence and extremes

Median observation spacing was 3.089 s (95th percentile 3.125 s).
The recorder sleeps after processing a batch, adding processing time to
the target interval. All 7,281 distinct event prices were inside their
reference minute ranges. All 375 minute closes passed the 5 bp check
(maximum 2.266 bp). This checks consistency at sampled times only.

| Extreme | Athena event | Reference minute extreme | Sample minus reference |
|---|---|---:|---:|
| High | 09:50:33.433 | 25,428.85 at 09:50 | −2.65 |
| Low | 15:01:48.239 | 25,141.90 at 15:01 | +0.55 |

Both extrema occurred in the same minutes as the reference extrema.
Intra-minute sampling is a likely contributor. The reference itself differs
from NSE by 0.10 points at each extreme. The exact missed path is unknown.

The single 6.201 s gap ran from 15:20:57.806 to 15:21:04.006. The intervening
read at 15:21:00.905 was rejected for a nonpositive index value. It preceded
the zero-bid cluster. The rejected price itself was not logged.

**Action.** Compare a one-second index-only stream with a three-second
subsample on the same sessions. Measure distinct events, time to first
fresh price, extremes, gaps, processing cost and any change in depth lag.
Keep the existing replay clock and depth schedule during evaluation.

## 4. Why the dashboard shows a closing difference

The final continuous event was at 15:29:57.039. The separate closing source
recorded 20 observations of 25,223.45 during 15:30, then 99 observations of
25,274.85 from 15:40:01.445 through 15:44:59.752. Only six of 15 minutes
contained accepted updates. The final candidate matched NSE exactly.

[Reconciliation](../paper/reconciliation.py) retains the continuous delta
but flags only the open for daily review. The [dashboard](../monitor/index.html)
places the verified match in a separate panel. The overall REVIEW also
reflects feed issues.

**Action.** Place the final continuous price and verified closing observation
on adjacent rows with timestamps and source labels. Show a missing or
unverified close explicitly. Keep post-close data out of strategy replay.
