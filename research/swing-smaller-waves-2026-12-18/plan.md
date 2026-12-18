# Plan: Trading Smaller Waves (`swing-smaller-waves-2026-12-18`)

**Question:** `atsl_nc24_10` (`Calmar 1.10` / `1.14` w/ `rsize`) only takes ~37 trades/year/coin (avg hold ~7 days). Can we capture **smaller `12h–72h` waves** inside the trend (more trades/year, shorter holds) using tighter trailing stops, bounce-rollover re-entries, `EMA4/12` crosses, or faster regimes (`12h`/`4h`), while staying strictly profitable after costs?

## Pre-registered grid (20 rules × 5 cost cases × 3 windows = 300 accounts)
Cost cases: `noCommission` (1m/0bp), `maker2` (1m/2bp — optimistic lower-bound proxy, instant taker-VWAP fill), `base` (1m/5bp), `delay` (5m/5bp), `joint` (5m/10bp). All weights frozen at entry, capped at `2.0×` gross.

- **Anchors (3):** `atsl_20_cd24_nc24` (~7d hold, `Calmar 1.10`), `don_nc1h15` (~1d hold, `Calmar 0.86`), `atsl_20_cd24_nc24_rsize` (`Calmar 1.14`).
- **Tighter TSL + shorter cooldown on `1D dboth` (5):** `atsl_15_cd12_nc24`, `atsl_15_cd06_nc24`, `atsl_10_cd12_nc24`, `atsl_10_cd06_nc24`, `atsl_075_cd06_nc24`.
- **Bounce-rollover & EMA wave riders on `1D dboth` (4):**
  - `wave_roll_tsl15_pb0`, `wave_roll_tsl10_pb0` (after stop-out, wait for a `1h` pullback bar `fz1h < 0`, then re-enter on the first `1h` turn-back bar `fz1h > 0` with `fz24 ≤ 1.0`).
  - `wave_roll_ema_tsl15` (enter when `EMA4 > EMA12` in BULL / `EMA4 < EMA12` in BEAR, `fz24 ≤ 1.0`, exit on `1.5σ` TSL or regime flip).
  - `wave_roll_ema_only` (`EMA4 / EMA12` cross inside `1D dboth`, no TSL).
- **Faster regime + TSL + `nc24` (4):** `reg_d8_16_tsl15` (`1D SMA8/16`), `reg_12h_16_32_tsl15` (`12h SMA16/32`), `reg_12h_16_32_tsl10`, `reg_4h_16_32_tsl10` (`4h SMA16/32`).
- **Shorter Donchian waves with `nc1h_15` (2):** `don_12_6_nc1h15`, `don_16_8_nc1h15`.
- **`rsize` variants (2):** `wave_roll_ema_tsl15_rsize`, `reg_12h_16_32_tsl15_rsize`.

## Verification
- Daily SHA-256 digest check on all 6 coins.
- Truncation causality check on `BTC` `wave_roll_tsl15_pb0` and `wave_roll_ema_tsl15`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`, including midpoint truncation causality) on all 60 non-depleted `base` accounts.
- Interactive `replay.html` with all entry (`▲`/`▼`) and exit (`◆`) signal markers, clickable signal log, and `rsize` option, opened in the user's active tab.
