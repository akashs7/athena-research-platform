# NIFTY 50 reconciliation · 28 December 2026

The daily comparison mixes a three-second sample of continuous trading with
official index values that include the closing process. The 37.55-point
difference does not measure the error in the final captured tick.

| Field | Athena | Yahoo Finance 09:15–15:29 | NSE daily | Athena minus NSE |
| --- | ---: | ---: | ---: | ---: |
| Open | 25,295.10 | 25,280.05 | 25,280.80 | +14.30 |
| High | 25,372.85 | 25,373.55 | 25,390.65 | −17.80 |
| Low | 25,164.25 | 25,163.55 | 25,163.55 | +0.70 |
| Last / close | 25,353.10 | 25,351.20 | 25,390.65 | −37.55 |

All times IST. The first Groww event was at 09:15:18.423 and the final one
at 15:29:58.226. The delayed first sample cannot recover the opening price.
The sample high at 11:22:33.423 and low at 10:06:01.423 fell in the same
minutes as the corresponding extrema in the continuous reference series.

A separate Yahoo Finance row labelled 15:30 had open, high, low and close
all equal to 25,390.65. Its inclusion accounts for the entire change from
the reference intraday high and last minute close to the daily values.
The provider's regular-market timestamp was 15:41:03. The row label is
not proof that the final price was available to a strategy at 15:30.

## Verification

- Read the [NSE daily CSV](https://nsearchives.nseindia.com/content/indices/ind_close_all_28122026.csv)
  for Nifty 50 and 28-12-2026. The stored reconciliation matched the raw row.
- Select real Groww index samples observed from 09:15 inclusive to 15:30
  exclusive. All 7,284 event timestamps were distinct and ordered.
- Fetch [Yahoo Finance ^NSEI](https://finance.yahoo.com/quote/%5ENSEI/) one-minute
  data through 16:05. Group each captured tick by its exchange event minute.
  All 7,284 prices fell inside the corresponding low/high range rounded to
  two decimals. All 375 minute-close comparisons passed the 5 bp threshold.
  Maximum absolute difference was 3.092 bp. This checks consistency, not
  completeness between samples, option book accuracy or feed independence.
- [NSE closing auction FAQ, questions 10 and 12](https://nsearchives.nseindia.com/web/mediaattachment/2026-11/FAQs_for_CM_and_FO_FOR_CAS_2.0_20261109152618.pdf)
  distinguishes continuous index values from the closing calculation and
  specifies the 15:30–15:40 auction window. The final index was not
  reconstructed from individual constituent executions.

## Follow-up

In paper/reconciliation.py, keep continuous-session diagnostics separate from
official daily differences. Store the reference's observation and retrieval
times separately. Preserve the raw differences and the opening and cadence
incidents. Never backfill a final daily price into a pre-close signal or fill.
The worker remains paused pending independent option verification and an
uninterrupted acceptance session.
