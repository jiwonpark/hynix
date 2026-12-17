# `swing-macd-dh` — Pre-Registered Experimental Plan (MACD Histogram Diff Sign Change)

* **Study ID:** `swing-macd-dh-2026-12-17`
* **Date frozen:** 2026-12-17 KST (before computing or inspecting any simulated return)
* **Base Git revision:** `6773588` (leaves `research/crypto/` and `research/swing-relative-hours-2026-12-17/` intact)
* **Model class:** Fixed, deterministic rules only. No RL, no NNs, no parameter fitting.
* **Status of histories:** In-sample (all histories previously used in research). Offline simulation only; no live credentials, config, or orders.

## 1. Signal definition — MACD(12, 26, 9) histogram diff (`dH`)

Using the repository's exact 249-bar rolling SMA-seeded EMA(12, 26, 9) window from `swing-defaults/macd.cpp`:
* At each completed candle index `i >= 248`, take the trailing 249 closes `v[0..248]`.
* `f = SMA(v[0..11])`, `s = SMA(v[0..25])`, advance `EMA12` (`a = 2/13`) and `EMA26` (`b = 2/27`), `m = f - s`, `z = SMA(m[25..33])` then `EMA9` (`0.2 / 0.8`), `h = m - z`, `prev = h` from `k = 247`, `dH = h - prev`.
* Verify `states[4*(z>=0) + 2*(h>=0) + (h>=prev)]` matches `swing-defaults/macd.so` bit-for-bit across all 6 coins.

Three deterministic, position-independent rules (using completed closes only):
1. **`dh` (primary — when `h diff` changes sign):** persistent strict sign of `dH`: `+1` if `dH > 0`, `-1` if `dH < 0`, retain prior strict side if `dH == 0`. Cross event when sign flips (`+1` long when `dH` turns positive, `-1` short when `dH` turns negative).
2. **`hzero` (control — when `h` crosses zero):** persistent strict sign of `h`: `+1` if `h > 0`, `-1` if `h < 0`, retain prior strict side if `h == 0`.
3. **`dh_turn` (side-filtered `dH` turn):** enter `+1` when `dh` flips to `+1` **and** `h < 0` (bottoming below zero); enter `-1` when `dh` flips to `-1` **and** `h > 0` (topping above zero); otherwise hold the previous signal direction (`0` until the first qualifying turn). Uses only prior signal history, never position or account state.

## 2. Track A — ETH single-asset replay (matching `swing-ma-crosses`)

* **Data & execution:** exact `swing-ma-crosses/inputs.gz` perpetual execution ledger (`order` 1-minute delayed open, `sizes` 20 USDT mark minimum rounded up to 0.001 ETH, `carry` signed historical funding, `0.05%` fee/side, 5× entry cap, 1,000 USDT starting equity, `Reverse` mode).
* **Grid:** 2 feeds (`spot`, `perp`) × 5 intervals (`5m`, `15m`, `1h`, `4h`, `1D`) × 3 rules (`dh`, `hzero`, `dh_turn`) × 4 overlapping windows (`30`, `90`, `365`, `700` days ending `2026-12-14 21:25 KST`) = **120 accounts**.
* **Verification:** exact cash-flow identity (`sum(net) + 1000 == equity`), exact `macd.so` state equivalence, truncation causality check, and comparison against `swing-ma-crosses` `browser.csv` ledger function.

## 3. Track B — Six-market shared portfolio (matching `swing-relative-hours`)

* **Universe & windows:** `BTC, ETH, SOL, XRP, BNB, DOGE` USDT perpetuals, shared account, 1,000 USDT start, `older` (700d), `middle` (335d), `recent` (360d) — 43 complete KST months and 46 complete 30-day blocks.
* **Engine:** unmodified `swing-trim-floor/trim.so`, 25% side-volume cap, 5× entry ceiling, 5 cost cases (`base`, `delay`, `fee`, `joint`, `slippage`).
* **Grid:** 3 timeframes (`1h`, `4h`, `1D`) × 3 rules (`dh`, `hzero`, `dh_turn`) × 2 target gross scales (`g1` = `1/6` per coin, 1× gross; `g4` = `4/6` per coin, 4× gross) = **18 rules** (`18 × 5 × 3 = 270` accounts, `8,010` periods).
* **Decision clock:** each timeframe is evaluated on its own natural completed UTC bar boundary (`step = 60` for `1h`, `240` for `4h`, `1440` for `1D`), `t = np.arange((-first) % step, days * 1440 - 5, step)`, avoiding artificial sub-bar drift rebalancing on `4h` and `1D`.
* **Bounds & audit:** `feasible_joint` block-22 hindsight capacity bounds for all 9 single rules (`3 TFs × 3 rules`) plus `combined_dh`, `combined_all`, and `assets`. Independent `reconcile_trim.verify` minute-level audit on all surviving `base` and `joint` accounts (up to 108 audits).
* **Passing criterion:** `>= +100%` net in all 43 complete KST months and all 46 complete 30-day blocks, zero invalid entry bounds, zero depletions.
