# Tab 12 multi-timeframe RSI reversal experiment — 2026-11-30 KST

This report replaces the mixed-feature Reversal Transformer UI with a smaller,
auditable RSI-only experiment. It is research evidence, not authorization for
live execution or leverage.

## Input sequence

Every completed ETHUSDT 4h decision evaluates a long and a short candidate from
four completed-candle RSI histories:

| Timeframe | Past values | Wilder RSI periods | Approximate span |
|---|---:|---|---:|
| 5m | 24 | 5, 14, 28 | 2 hours |
| 1h | 24 | 5, 14, 28 | 24 hours |
| 1d | 16 | 5, 14, 28 | 16 days |
| 1w | 12 | 5, 14, 28 | 12 weeks |

This produces 228 model values. Every source candle must satisfy
`source close_time <= 4h decision close_time`. A short candidate uses raw RSI;
a long candidate uses `100 - RSI`. Values are normalized as
`(direction-aligned RSI - 50) / 50`, so high values always represent momentum
stretched against the candidate reversal direction. The higher of the long and
short probabilities becomes that completed candle's position-independent model
signal. Position state is consulted only by the paper fill simulation.

ATR is not a model input. It is used only to define the outcome and paper risk:
the positive label reaches a 1.5 ATR target before a 1.0 ATR stop within six
completed 4h bars. Same-candle ambiguity assumes the stop occurs first. Paper
fills use the next 4h open and include 20 bp round-trip cost.

## Model and bounded parameter choice

The original hidden-feature and attention stack was removed. The final model is
a deterministic L2-regularized logistic classifier:

`[B, 228] -> Linear(228, 1) -> sigmoid`

It has 229 trainable parameters and is fitted from zero with full-batch L-BFGS,
so initialization seeds cannot manufacture a favorable result. The development
comparison was bounded to RSI period sets `5/14/28`, `6/14/28`, and `7/14/28`.
The first set ranked best in the initial single-seed diagnostic, but the
deterministic refit removed that apparent edge.

## Validation result

Seven chronological half-year development folds follow an initial training
year. The probability gate must produce at least 100 total trades and at least
10 trades in every fold; this prevents a high threshold from appearing safe by
silently stopping in later regimes. The resulting 40% gate produced:

- 657 simulated development fills
- 2 of 7 positive folds
- -58.43% compounded return at 1x
- -0.0689% geometric daily compound return
- 0.87 profit factor
- 66.67% maximum drawdown

Development fold returns were `-16.44%`, `-40.17%`, `-7.35%`, `+3.71%`,
`+15.16%`, `-16.00%`, and `-12.00%`.

The six-month window was inspected while iterating the preceding neural model,
so it is labeled an **exploratory holdout**, not a pristine promotion test. The
deterministic RSI model recorded 10 fills, -3.10% return, -0.0173% daily compound
return, 0.70 profit factor, and 8.79% maximum drawdown there.

## Decision

The compact RSI input is feasible and substantially easier to audit, but this
formulation is not profitable or stable. It fails the development gate before
the exploratory holdout is considered. No leverage test or live promotion is
justified. The tab remains useful for inspecting completed-source timestamps,
probabilities, independent signal markers, and replay sensitivity.

Reproduce public inputs with `scripts/fetch_public_binance_klines.py` and the
walk-forward experiment with `scripts/research_eth_rsi_fusion.py`. Both scripts
are offline/public-data research utilities with no order endpoint.
