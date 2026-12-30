# NIFTY paper replay · 30 December 2026

**No entries, no fees and ₹0 realised P&L.** The isolated paper account
started and ended at ₹100,000 with no pending orders or open positions.
The forward ledger and production controls were unchanged.

The replay used recorded Groww index and option books from 09:15 to 15:30
IST, a nominal three-second clock, minute decisions and the default ±0.60
threshold. Of 375 decision points, 351 passed feed checks and 296 had
enough completed bars. The afternoon index gap remains intact.

| Input availability | Scored minutes | Orders | Interpretation |
| --- | ---: | ---: | --- |
| As captured | 0 | 0 | No stored FinBERT scores. The updated model withheld the signal on all 296 minutes. |
| Reconstructed subset | 285 | 0 | The 11 remaining minutes lacked fresh sentiment. |

The reconstruction used Google News RSS candidates matched against normalized
title hashes, publication timestamps and stored VADER scores. Matches covered
48 of 67 distinct eligible article keys and 801 of 935 repeated observations.
All 34 nonempty snapshots were incomplete. One search returned HTTP 429.
FinBERT was applied retrospectively at the original snapshot times without
additional inference delay. Original letter case cannot be verified from a
normalized hash. Search results can change. The reconstructed inputs were
temporary and never entered the recorded archive.

The reconstructed score peaked at +0.11277 at 11:50 and reached −0.04845 at
12:14 IST. Sentiment changed the sign on 26 of 285 scored minutes. These
figures describe a partial reconstruction and cannot establish predictive value.

## Entry threshold check

A separate read-only replay confirmed 296 technical scores from −0.054907
to +0.099642 and no fitted weight snapshot. The default news weight was
1/12 with zero mean and unit standard deviation. Given a technical score
`s` and FinBERT aggregate `f` in [−1, 1], the updated score is
`tanh(atanh(s) + f/12)`. Across those minutes the possible range was
−0.137421 to +0.181281. Even with complete headlines the recorded prices
could not have produced an entry at ±0.60 under these rules.
