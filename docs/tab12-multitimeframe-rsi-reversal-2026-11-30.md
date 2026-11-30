# Tab 12 multi-timeframe RSI swing reversal — 2026-11-30 KST

Superseded on the Tab 12 screen by the 1-minute fade skim in
`docs/tab12-eth-1m-skim-2026-11-30.md`. This file remains the record of the
low-turnover RSI swing. It is research
evidence—not authorization for live execution, guaranteed profit, or leverage.

## Exact causal rule

Every completed ETHUSDT 4h decision candle independently emits a long entry
signal when all enabled predicates pass:

1. A newly completed daily candle crosses into oversold territory:
   previous daily Wilder RSI(2) > 20 and current daily RSI(2) <= 20.
2. The newest completed hourly Wilder RSI(5) is <= 40.
3. The newest completed weekly Wilder RSI(3) is >= 30.

All source candles satisfy `source close_time <= decision close_time`. The
entry evaluator does not inspect paper position, balance, margin, capacity, or
recovery state. Every match remains in `entry_signals`; the one-position paper
simulation may independently skip overlapping fills.

Paper fills use the following 4h open. A filled position exits at the following
4h open after daily RSI(2) reaches 60, or at the close of the 84th held 4h bar.
The optional percentage stop is real but defaults OFF. Results include 20 bp
round-trip cost and compound at 1x.

Every period, threshold, enable switch, horizon, stop, and cost shown in the UI
recomputes the entry stream, fills, exits, equity, and metrics. There is no
classifier or hidden probability gate: the rule has zero trainable parameters.

## Selection and chronological evidence

The high-turnover RSI classifier and return Ridge formulations were rejected
because they failed later chronological periods after cost. A bounded search of
daily-cross, hourly-confirmation, weekly-regime, RSI-exit, horizon, and stop
rules used five discovery folds. Two later folds were reserved for confirmation.
The final six months had already been inspected by earlier Tab 12 work and are
therefore labeled exploratory rather than a pristine holdout.

At the frozen defaults, seven half-year development/confirmation folds produced:

- 59 independent entry signals and 53 simulated fills
- +87.24% compounded return at 1x after 20 bp cost
- +0.0493% geometric daily compound return
- 2.02 profit factor
- 19.87% maximum drawdown
- 5 of 7 positive folds
- fold returns: +7.95%, -6.36%, +15.72%, +11.44%, +5.64%, +43.87%, -5.49%

The already-inspected six-month exploratory period produced:

- 9 independent entry signals and 8 simulated fills
- 7 wins (87.5%)
- +23.00% compounded return at 1x after 20 bp cost
- +0.1138% geometric daily compound return
- 5.62% maximum drawdown

The exploratory profit factor is unusually high because there is only one very
small losing fill. It must not be treated as a stable population estimate.

## Neighborhood check and decision

A 648-variant neighborhood varied the entry, hourly, weekly, exit, holding, and
stop settings around the frozen rule. Of those, 163 had at least five positive
development folds, and 104 of those also remained positive in the exploratory
period. This reduces concern that the displayed result depends on one exact
decimal threshold, but it does not remove search and regime-selection bias.

The rule is historically profitable across the displayed chronological tests,
but it is not a validated live system. The small trade count, two negative
development folds, exploratory-period inspection, absent funding/slippage-tail
model, and long-only exposure block leverage and live promotion. Tab 12 remains
`RESEARCH ONLY` and has no account or order path.

Reproduce the artifact with `scripts/research_eth_rsi_swing.py`. It reads saved
public candles and has no exchange client or order endpoint.
