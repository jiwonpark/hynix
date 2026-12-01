# Tab 12 ETH 5m / 1h / 1D alignment — 2026-12-01 KST

Tab 12 shows this research replay. It is not authorization for live orders,
leverage, or a claim of profit. The 1-minute fade remains in
`docs/tab12-eth-1m-skim-2026-11-30.md`.

## Exact causal rule

The rule was written down before this tape was scored. The MA length was the
chart default of 20. It was not searched. The latest six months, from
2026-06-01 00:00 UTC, were not used to change the rule.

Public Binance ETHUSDT 1-minute candles are resampled to completed 5-minute,
1-hour, and 1-day bars. A bucket is kept only when every constituent minute is
present. Direction is the close versus the SMA of that timeframe's completed
closes, including the current bar: +1 above, −1 below, otherwise 0. A 1-hour
or 1-day bar is used only after its close time is at or before the 5-minute
decision close.

A completed 5-minute bar emits a long signal when 5m, 1h, and 1d are all +1,
and a short signal when all three are −1. Mixed signs and any zero emit
nothing. The paper fill is the next 5-minute open. The position exits at the
next 5-minute open after a completed 5-minute sign disagrees with it. The
daily sign blocks the opposite entry and does not itself close the trade. One
fill is open at a time. Signals on later aligned bars are still recorded. A
flip that is also the opposite signal reverses at that next open. A trade
still open at the end of a slice exits at the last close.

The shipped cost is 0.5 bp round trip. That is a conservative all-in
allowance, not a Lighter queue fill and not a Binance taker fee. Gross results
remove that cost. Funding is not modeled.

## Tape

The public 1-minute file runs from 2023-01-01 through 2026-11-30 and is not
committed. The scored resample is 411,668 complete 5-minute bars. The browser
artifact keeps 45 days of warmup plus the last 30 days, so the on-screen MA
matches the full-history signs inside that window. Fold and holdout rows stay
frozen when the controls change.

## Score

Development, before 2026-06-01: 97,267 signals, 12,637 fills, 70.94 per week,
win rate 22.39%, gross +0.80 bp, net +0.30 bp, return +17.15%, max drawdown
42.92%. Five of seven folds were positive.

| Fold | Fills | /week | Gross bp | Net bp | Return % |
| --- | ---: | ---: | ---: | ---: | ---: |
| H1 | 1726 | 66.39 | −0.94 | −1.44 | −23.35 |
| H2 | 1902 | 73.16 | −0.31 | −0.81 | −15.20 |
| H3 | 1873 | 72.04 | +1.89 | +1.39 | +25.48 |
| H4 | 1894 | 72.85 | +0.83 | +0.33 | +2.17 |
| H5 | 1794 | 69.00 | +1.40 | +0.90 | +11.73 |
| H6 | 1889 | 72.66 | +1.92 | +1.42 | +25.73 |
| H7 | 1561 | 70.50 | +0.68 | +0.18 | +0.12 |
| HOLDOUT | 1986 | 76.22 | −0.70 | −1.20 | −23.63 |

The untouched holdout is 182.4 days: 15,349 signals, 1,986 fills, 76.22 per
week, win rate 22.36%, gross −0.70 bp, net −1.20 bp, return −23.63%, max
drawdown 41.28%. The rule fails that holdout.

The loaded 30-day window is inside that holdout. It has 2,663 signals, 315
fills, 73.5 per week, and net +1.69 bp. It is the chart window, not a
confirmation.
