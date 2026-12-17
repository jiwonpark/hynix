# `swing-macd-regime` — Pre-Registered MACD Combo & Wider-Timeframe Regime Study

* **Study ID:** `swing-macd-regime-2026-12-17`
* **Date frozen:** 2026-12-17 KST (before running or inspecting any combo return)
* **Base Git revision:** `d5eb315` (leaves `research/crypto/`, `swing-relative-hours-2026-12-17/`, and `swing-macd-dh-2026-12-17/` intact)
* **Model class:** Fixed, deterministic rules only. No RL, no NNs, no continuous parameter tuning.
* **Multiple-testing disclosure:** All three histories (`older`, `middle`, `recent`) have already been studied extensively and are **in-sample**. Scanning ~380 combos on the same histories creates selection bias. To isolate regime stability from hindsight cherry-picking, we explicitly test **`older`-only selection** (ranking strictly on 2023–2024 and evaluating untouched on `middle` 2025 and `recent` 2026) separately from full-sample inspection.
* **Live scope:** Offline simulation only. No credentials, config, deployment, or orders.

## 1. Signal components (strictly closed candles, position-independent entry signals)

MACD(12, 26, 9) uses the exact 249-bar rolling SMA-seeded EMA (`swing-macd-dh-2026-12-17/dh_macd.cpp`, verified bit-identical to `swing-defaults/macd.so`): `MACD`, `S` (signal), `H = MACD − S`, `dH = H[t] − H[t−1]`.

* **Entry timeframes:** `1h` (`60m`), `4h` (`240m`), `1D` (`1440m`).
* **Entry signals (4):**
  * `dh`: persistent strict sign of `dH` flips (`+1` up, `−1` down).
  * `dh_turn`: `dH` flips up while `H < 0` (`+1`); `dH` flips down while `H > 0` (`−1`).
  * `hzero`: `H` crosses zero (`+1` up, `−1` down).
  * `dh_pullback`: `dH` flips up while `S > 0` and `H < 0` (`S6`, `+1`); `dH` flips down while `S < 0` and `H > 0` (`S8`, `−1`).
* **Exit rules (5):** `reverse` (opposite qualifying entry), `dh_flip` (`dH` flips against position), `dh_2` (2 consecutive bars of `dH` against position), `h_zero` (`H` crosses zero / `S` turns against position), `ma8` (close crosses `SMA8` against position).
* **Wider-timeframe regime gates (strictly latest completed candle `<= t`):**
  * `none`: both long and short allowed.
  * `htf_s`: wider-TF (`4h` for `1h` entry, `1D` for `4h` entry) `S > 0` → long only, `S < 0` → short only.
  * `htf_h`: wider-TF `H > 0` → long only, `H < 0` → short only.
  * `htf_dh`: wider-TF `dH > 0` → long only, `dH < 0` → short only.
  * `d_sh`: Daily `S > 0` and `H > 0` → long only; `S < 0` and `H < 0` → short only; mixed → flat (no new entries).
  * `d_ma16_32`: Daily `SMA16 > SMA32` → long only; `<` → short only.
  * `d_ma32_64`: Daily `SMA32 > SMA64` → long only; `<` → short only.
  * `d_c_ma32`: Daily `close > SMA32` → long only; `<` → short only.
  * *Gate mode:* `entry` (blocks new entries against the regime; an open trade exits via its `exit` rule or an opposing entry). For `1D` entry, only `none`, `d_ma16_32`, `d_ma32_64`, `d_c_ma32` are tested (skipping redundant `htf_*`).
* **Total combos:** `160 (1h) + 160 (4h) + 60 (1D) = 380` combos.

## 2. Two-stage evaluation

1. **Track A — ETH perpetual 3-window scan (`1×` all-in/all-out):**
   * Windows: `older` (700d, 2023-01-01 to 2024-12-01 KST), `middle` (335d, 2025-01-13 to 2025-12-14 KST), `recent` (360d, 2025-12-14 to 2026-12-09 KST).
   * Execution: exact `m + 1` perpetual minute open from verified `s.accounts()` ETH array `z`, 0.001 ETH step, 20 USDT min notional, signed historical funding, tested at **5 bp**, **2 bp**, and **0 bp** per side (380 × 3 × 3 = 3,420 runs).
   * Report: total combos positive in all 3 windows (at 5 bp, 2 bp, 0 bp), **`older`-only top-10** forward performance on `middle` & `recent`, and overall top-10 by worst-window return (diagnostic only).
2. **Track B — Six-market shared portfolio (`trim.so`):**
   * Evaluate 5 pre-registered baseline controls + top 5 `older`-only ETH combos + top 5 3-window ETH combos (deduplicated) across all 6 perpetuals (`BTC, ETH, SOL, XRP, BNB, DOGE`), at `g1` (`1×` gross) and `g4` (`4×` gross), 5 cost cases (`base, delay, fee, joint, slippage`), 25% side-volume participation, 5× entry cap, 43 complete KST months & 46 complete 30-day blocks.
   * Run independent `reconcile_trim.verify` minute-level audit on all surviving `base` and `joint` accounts, plus `feasible_joint` block-22 capacity bounds.
