# Tab 11 causal reversal neural-model experiment — 2026-11-30 KST

This report records an offline, research-only comparison of a small MLP and a
tiny causal Transformer. It is not authorization to enable Tab 11 live trading.

## Question and label

The experiment asks whether an established ETHUSDT 4h trend will produce a
tradable reversal during the next six completed candles. The trend at signal
time uses only trailing prices and ATR. The training label is positive when a
next-open trade opposite the trend reaches a 1.5 ATR target before a 1.0 ATR
continuation stop. If both barriers occur in one candle, the stop is assumed to
occur first. The future path is used only for the label, never as model input.

Default research settings:

- 32 completed 4h candles of context
- 18-bar trailing trend slope, persistent for 3 bars
- minimum established trend move of 1.0 ATR
- 6-bar outcome horizon
- 1.5 ATR target and 1.0 ATR stop
- next-bar-open paper fills
- 20 bp modeled round-trip cost
- one position at a time, 1x equity compounding

The source contains 11,115 completed candles from November 2021 through
November 2026. It produced 6,296 established-trend events, of which 1,595
(25.3%) reached the reversal target first.

## Validation design

The first year is an initial training period. Seven following half-year folds
are predicted walk-forward using models fitted only on earlier events, with the
six-bar label horizon purged from every training boundary. The newest 1,093
candles (about six months) remain reserved until model training and probability
threshold selection are complete.

Each fold uses a chronological tail for early stopping. Feature standardization
is fitted on the training core only. Entry-condition predictions exist for every
eligible completed candle independently of paper position state; position state
only determines which predicted entries become simulated trades.

The Transformer has two causal-attention layers, 32-dimensional embeddings,
four attention heads, a 64-unit feed-forward layer, dropout, and weight decay.
Because neural initialization materially affects this small dataset, the fixed
experiment was repeated with three seeds. Each seed chose its probability
threshold from 0.50–0.75 using development folds only.

## Results

All daily figures below are geometric compound rates on 1x equity after the
20 bp modeled cost.

| Model / seed | Threshold | Positive development folds | Development return | Development daily compound | Development PF | Reserved trades | Reserved return | Reserved daily compound | Reserved PF |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| MLP / 20261130 | 0.75 | 1 / 7 | −7.30% | −0.0060% | 0.90 | 0 | 0.00% | 0.0000% | 0.00 |
| Transformer / 20261230 | 0.65 | 5 / 7 | +22.39% | +0.0159% | 1.12 | 5 | +1.11% | +0.0061% | 1.24 |
| Transformer / 20261131 | 0.75 | 3 / 7 | +14.74% | +0.0108% | 1.25 | 0 | 0.00% | 0.0000% | 0.00 |
| Transformer / 20261132 | 0.65 | 4 / 7 | +100.50% | +0.0547% | 1.51 | 24 | −4.94% | −0.0280% | 0.76 |

Across the three Transformer seeds, reserved daily compound performance ranged
from **−0.0280% to +0.0061%**, with a **0.0000% median** and **−0.0073% arithmetic
mean**. This is instability, not a reliable positive edge. The one positive
reserved run contained only five trades, while the run with 24 trades lost
money. No run supplied both adequate reserved sample size and PF at least 1.5.

## Decision

The reversal formulation is a useful research direction and the Transformer
occasionally ranks reversal events better than their base rate. It did not pass
the execution gate and must remain out of live Tab 11 trading. Leverage is not
evaluated because the unlevered signal is not stable. A future experiment should
increase independent training data and test a seed-averaged ensemble without
changing the reserved period.

Reproduce with `scripts/research_eth_reversal_nn.py`; install its isolated
dependencies from `scripts/requirements-reversal-nn.txt`. The script reads only
saved public candle JSON and cannot contact an exchange or submit an order.
