# Lighter BTC lead-lag scalp implementation

This paper-only implementation is mounted inside the Lighter Order-Flow Lab.
It records public Binance USD-M BTCUSDT depth/aggregate trades, Bybit linear
BTCUSDT order-book/public-trade messages, and Lighter BTC depth plus ticker
messages in host availability order. An overflow of the bounded write queue
is visible as a blocked safeguard.

## BTC research log retention

The daemon rotates `backend/lighter_btc_scalp_events.jsonl` before a record
would take it past 64 MiB. Three closed generations are kept, with `.1`
newest and `.3` oldest, for a 256 MiB limit. The writer handles rotation
itself, so no cron job, copy-truncate or service restart is needed. On the
first write after an upgrade, an oversized legacy file is split into up to
three recent archives at whole-line boundaries. An incomplete final record
is discarded on reopen.

The writer checks available space at least every five seconds of activity or
1 MiB of new data. Below a 512 MiB reserve it stops appending raw events
and checks again after five seconds. During a write outage it drains the
queue and counts lost events. Check `recorder.journal_writer_alive`,
`journal_error`, `journal_last_write_ms`, `journal_rotations` and
`dropped_raw_events` on `/api/lighter-btc-research/status`. Counters reset
with the process.

Raw event archives are separate from the in-memory quote frames used for
the BTC replay. The learned model's `lighter_micro_online_events.jsonl` is
an independent data source with its own row-based compaction. Leave that
tape, model weights and account checkpoints in place during log cleanup.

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
