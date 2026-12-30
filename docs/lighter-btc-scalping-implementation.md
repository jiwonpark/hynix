# Lighter BTC lead-lag scalp implementation

This paper-only implementation is mounted inside the Lighter Order-Flow Lab.
It records public Binance USD-M BTCUSDT depth/aggregate trades, Bybit linear
BTCUSDT order-book/public-trade messages, and Lighter BTC depth plus ticker
messages in host availability order. The raw journal is bounded by a write
queue; an overflow is visible as a blocked safeguard.

The strategy uses a causal 50 ms grid. At each grid point it reads only the
latest quote available by the endpoint, measures the preceding 500 ms move,
and emits an independent `entry_signals` stream. Signals are never removed
because a paper position, capacity, balance, or recovery state exists.

The replay simulator applies the plan's paper assumptions:

- regular IOC limits, a 350 ms base delay, and a separate 50 ms fill report;
- visible book walking, partial fills, fixed three-second exits, one retry,
  and explicit unresolved-exit escalation;
- base, moderate, severe, and $250/$5,000 size scenarios;
- one-position paper execution, 10 bp adverse executable-move exit, funding
  blackout, request budget, daily loss, and peak-to-trough drawdown safeguards.

`/api/lighter-btc-research/status`, `/replay`, and `/config` expose the read-only
paper state and authenticated condition edits. The config endpoint cannot arm
orders. Exchange acknowledgement, reconciliation, real queue position, and
actual funding settlement remain live-only checks and are labelled separately
in the terminal.

The original `/api/lighter-btc-scalp/*` routes remain as compatibility aliases.

The collector is controlled by `LIGHTER_BTC_SCALP_CAPTURE_ENABLED` and defaults
to enabled. Set it to `0` to keep the endpoint and replay UI available without
opening the public research sockets. No signing key or order-submission path is
used by this feature.
