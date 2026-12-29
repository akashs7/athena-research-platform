# External indicators · December 28–29, 2026

**Research decision.** Retain Weighted v1 as the control. All three extra
inputs together improved the two-day simulated total at 0.10, but one call
accounted for the entire gain. At the default 0.60 neither model traded.

## Reproduce the comparison

In Research Lab choose Recorded NIFTY and the two dates. Set the baseline
threshold to 0.10, hold to 90 minutes, stop to ₹250 and spread to ₹1.
Under Parameter Playground choose Historical reconstruction, then Compare
external indicators. For a sixth variant set each external multiplier to 1
and the variant threshold to 0.60. Add that configuration and run the
comparison. Export JSON to preserve the scored inputs and retrieval times.
Reconstruction queries current archives, so headline coverage can change.

The original quotes came from the Groww recorder. A separate temporary Lab
process applied the new scoring and context functions alongside those
recordings. All 750 control minute decisions and all control and EMA fills
matched the earlier 0.10 replay. All portfolio cash flows matched the fee
function. No orders were sent. The results below use a 0.10 threshold
unless indicated. Signals count qualifying minutes before portfolio limits.

| Extra inputs | Signals | Wins / closed | Dec 28 net | Dec 29 net | Combined net |
|---|---:|---:|---:|---:|---:|
| None | 11 | 1 / 3 | ₹2,961.36 | −₹646.81 | ₹2,314.55 |
| US VIX | 55 | 0 / 2 | −₹443.84 | −₹265.98 | −₹709.82 |
| S&P 500 | 84 | 1 / 3 | ₹4,701.22 | — | ₹4,701.22 |
| News | 79 | 0 / 3 | −₹443.84 | −₹500.82 | −₹944.66 |
| Both US indices | 230 | 1 / 5 | ₹5,802.82 | −₹475.71 | ₹5,327.11 |
| All three | 307 | 1 / 3 | ₹8,883.10 | — | ₹8,883.10 |
| All three at 0.60 | 0 | 0 / 0 | — | — | — |

A dash means no closed trade. No portfolio had unresolved exposure.
The combined variant earned ₹9,585.34 on a single 25,150 call bought at
10:06:06 IST on Dec 28 and sold at 11:36:12. Its other trades lost ₹702.24.
Every scored minute on Dec 28 had a positive combined score. On Dec 29 its
peak score was 0.099912, just below the experimental threshold. This
sensitivity makes the result fragile.

| Direction of subsequent NIFTY move | Weighted v1 hits | All three hits |
|---|---:|---:|
| 15 minutes | 304 / 603 | 308 / 603 |
| 30 minutes | 286 / 573 | 315 / 573 |
| 60 minutes | 267 / 513 | 291 / 513 |

This counts all scored minutes with an uninterrupted forward window, including
scores below threshold. Overlapping windows and repeated daily inputs are
correlated. This is two days of evidence, not hundreds of independent tests.

## Inputs and limitations

- [US VIX](https://finance.yahoo.com/quote/%5EVIX/history/) and
  [S&P 500](https://finance.yahoo.com/quote/%5EGSPC/history/) use the two
  preceding available US trading closes. The most recent dates were Dec 24
  and Dec 28. Their returns were −5.485% and +4.116% for VIX, +0.711% and
  −0.161% for the S&P. The experimental inputs use tanh of negative VIX
  percentage change divided by 10 and tanh of S&P percentage change.
- [Google News](https://news.google.com/) NIFTY headline sentiment uses
  VADER on unique titles, a 24-hour window and 12-hour exponential decay.
  Historical reconstruction uses a 15-minute publication lag. Archived
  search selection, revisions and first availability cannot be verified.
  All three inputs were available for each of the 650 scored minutes.
- Each extra input adds its scaled value times its multiplier divided by
  twelve before the final tanh. The signs and scales are exploratory
  assumptions, not fitted coefficients. V1, EMA, worker settings and the
  original option execution rules are unchanged.
- For prospective testing use captured mode. After deployment the validator
  records snapshots about every ten minutes starting ten minutes before the
  session in the existing reports directory. Only snapshots received by the
  decision minute can be used. News expires after 20 minutes without a new
  snapshot. Missing required inputs suppress the variant score and the Lab
  withholds aggregate net if any baseline scoring minute lacks coverage.
  Demo sessions cannot request external inputs. No mock fallback is used.

Freeze the transforms and compare on new captured expiry and non-expiry
sessions before deciding whether any indicator belongs in the paper model.
