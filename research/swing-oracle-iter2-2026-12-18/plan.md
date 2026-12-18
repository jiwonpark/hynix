# Iteration 2 Plan — Harvesting `1h` `room` & `EMA4/12` Hit Rate Without Churn

**Folder:** `research/swing-oracle-iter2-2026-12-18/`
**Benchmark (ex-post ceiling):** 6-coin average `ZigZag(2%)` `1×` 5 bp log-growth: `older = 38.957`, `middle = 22.024`, `recent = 15.955`, `total = 76.936`.
**Offline research only; all 3 windows are in-sample.**

## Why Iteration 2? (Key discovery from Iteration 1 + `cap_strict` inspection)
1. In Iteration 1, un-smoothed `room_1h_ema` had the **highest directional hit rate when active (`56.6%`)**, and raw `room_1h` had **`5.20%` pre-fee oracle capture** (vs `3.50%` for `room_4h`), yet both broke near-even after fees (`BE bp = 7.24 / 5.95`) because `room_1h` flipped `7.5%` of every hour (`~650 flips/yr/coin`).
2. Inspecting `priced.position` + `priced.schedule` + `cap_strict.schedule` revealed *why* `room_alone` (`room_4h`) has `BE bp = 147.88`: it computes a **`rolling(6)` on `4h` (= 24h rolling mean)** of `sign(r0 - r1) * r_side / 2` and applies a **`'wait'` deadband** (`width * 5/18`). `cap_strict.schedule` also supports **entry-only gating `(allowed, slow)`** where `allowed` restricts *new entries / increases* without forcing premature exits.
3. **Hypothesis:** Applying the exact `rolling(K)` + `'wait'` deadband on the **1h** grid (reacting in 1h instead of waiting up to 4h), adding **hysteresis** (`|r0-r1|/(r0+r1) > τ`), and gating entries with **`EMA4/12`** and **`fz24 ≤ 1.0`** via `(allowed, slow)` will increase **unlevered `~1×` oracle capture and Calmar** (reducing drawdown without merely turning up leverage).

## Pre-registered 24 rules (× 4 cost cases × 3 windows = 288 accounts, 72 audited `base`)
- **Group A — Baselines (3):** `room_alone`, `agree_risk`, `agree_risk_2x`
- **Group B — 1h `room` + `rolling(K)` + `wait` deadband (5):** `rm1h_w12`, `rm1h_w24`, `rm1h_w36`, `rm1h_w48`, `rm1h_w24_cont`
- **Group C — 1h `room` hysteresis + `rolling(24h)` + `wait` (3):** `rm1h_hys10_w24`, `rm1h_hys15_w24`, `rm1h_hys20_w24`
- **Group D — `(allowed, slow)` entry-gating (`EMA4/12`, `fz24 ≤ 1.0`) (6):** `rm1h_w24_ema`, `rm4h_ema`, `rm4h_nochase`, `rm4h_ema_nc`, `ag4h_ema`, `ag4h_ema_nc`
- **Group E — `market` & 1h-updated `agree` (4):** `market_risk`, `ag1h_w24`, `ag1h_w24_ema`, `ag1h_w48`
- **Group F — Blends & scaled (3):** `blend_ag1h_rm1h_add`, `blend_ag4_ema_rm4_ema_add`, `ag1h_w24_2x`

## Verification plan
- Daily SHA-256 digest verification of all 6 perp tapes against `swing-macd-slices/sources.csv`.
- Strict `trim.so` execution (25% printed taker volume cap, signed funding, intraminute adverse stress DD) and full minute-level ledger reconstruction (`reconcile_trim.verify`) on all 72 `base` accounts.
- Part A Oracle Gap Decomposition on the new smoothed/gated signals (recent 360d).
- Interactive `replay.html` (exact `trim.so` 6-coin equity, `ETH` `ZigZag(2%)` overlay, `▲`/`▼`/`◆` direction-change markers, alignment strips, Part A & Part B tables), verified in browser.
