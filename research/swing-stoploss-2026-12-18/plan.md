# Plan: Stop-Loss & Trailing Stop Study (`swing-stoploss-2026-12-18`)

**Question:** Adding a hard initial stop-loss or a trailing stop-loss to our `1h` Donchian (`don_nc15_dboth`, `don_nc15_rsize`) and `Always in 1D dboth` rules — does it reduce drawdown *and* improve Calmar, or does it mostly get stopped out on normal noise?

**Note on execution:** Previously there was **no hard stop-loss** (only the slow `12h` Donchian exit channel and `1D dboth` regime flips). Here, stops are evaluated strictly causally on **completed `1h` closes** relative to the **signal-entry close** (and running peak close since signal entry), independent of simulated fill prices or account balance, and executed at `m + lag` (`1m` or `5m` after the `1h` close) under strict `trim.so` (not intraminute stop-market orders).

## Part A: MAE (Maximum Adverse Excursion) diagnostic
For every closed `don_nc15_dboth` signal-trade across all 6 coins and 3 windows, record its worst adverse `1h`-close drawdown from signal-entry close (`MAE`, in `%` and in daily-sigma `vol_24` units) and whether the trade finished profitable or losing. Report the exact fraction of **winners** vs **losers** that would have been stopped out at `0.5σ, 1.0σ, 1.5σ, 2.0σ` and `1%, 2%, 3%, 5%, 8%`.

## Part B: Strict `trim.so` grid (20 rules × 4 cost cases × 3 windows = 240 accounts)
Cost cases: `noCommission` (1m/0bp), `base` (1m/5bp), `delay` (5m/5bp), `joint` (5m/10bp). All weights frozen at entry, capped at `2.0×` gross.

- **Anchors (no stop-loss) (4):** `don_nc15_v10`, `don_nc15_rsize`, `always_v10`, `always_rsize`.
- **Initial fixed vol-scaled stop on `don_nc15_v10` (4):** `don_sl_05`, `don_sl_10`, `don_sl_15`, `don_sl_20` (`k × vol_24` from signal-entry close, `vol_24` frozen at entry).
- **Initial fixed `%` stop on `don_nc15_v10` (2):** `don_sl_pct2` (`−2%`), `don_sl_pct5` (`−5%`).
- **Trailing vol-scaled stop on `don_nc15_v10` (3):** `don_tsl_10`, `don_tsl_15`, `don_tsl_20` (`k × vol_24` from peak favorable `1h` close since entry).
- **Wider exit + trailing stop (1):** `don_24_48_tsl_15` (`Don(24/48h)` + `1.5σ` trailing stop).
- **Trailing stop on `always_v10` (3):** `always_tsl_15_cd24` (24h cooldown), `always_tsl_20_cd24` (24h cooldown), `always_tsl_20_reg` (stay flat until `1D dboth` changes).
- **Stop-loss on `don_nc15_rsize` (3):** `don_nc15_rsize_sl10`, `don_nc15_rsize_sl15`, `don_nc15_rsize_tsl15`.

## Verification
- Daily SHA-256 digest check on all 6 coins.
- Truncation causality check on `BTC` `don_sl_10` and `don_tsl_15`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`, including midpoint truncation causality) on all 60 non-depleted `base` accounts.
- Interactive `replay.html` with live **dashed red stop-loss / trailing-stop line** during every trade and red `✖` stop-out markers.
