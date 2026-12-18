# Plan: Oracle Gap Decomposition & Iteration 1 (`swing-oracle-iter1-2026-12-18`)

**Benchmark (ex-post ceiling):** 6-coin average `ZigZag(2%)` 1× compounded log-growth at `5 bp/side` (`recent` 360d = `15.955`, i.e. `8,493,227×`).
- *Honest boundary:* `100%` capture is mathematically impossible causally (requires seeing future `2%` reversals) and physically impossible due to order-book capacity.
- *Working target:* push causal `Oracle Capture %` from our current `1.16%–2.74%` toward **`5%+`** (`~2.2×`/yr at 1×) while preserving high **Calmar** and **all 3 windows positive** under strict `trim.so` (`1m` lag, `5 bp/side`, signed funding, 25% printed volume cap, intraminute adverse stress DD).

## Part A: Oracle Gap Decomposition (`recent` 360d, 6 coins)
For each `ZigZag(2%)` leg, compare our causal hourly signal (`-1/0/+1`) on every hour inside the leg:
- **Right side** vs **Wrong side** vs **Flat** share of oracle hours and oracle `|log-return|`.
- Also split all `ZigZag(2%)` legs by **With `1D dboth`** vs **Against `1D dboth`** vs **Mixed**.

## Part B: 20 pre-registered strict `trim.so` rules (× 4 cost cases × 3 windows = 240 accounts)
Cost cases: `noCommission` (1m/0bp), `base` (1m/5bp), `delay` (5m/5bp), `joint` (5m/10bp). All 3 windows (`older` 700d, `middle` 335d, `recent` 360d), gross capped `≤ 5.0×` (strategy cap `3.0×`).

- **Baselines (4):** `atsl_nc24_10` (`1.43%` cap), `atsl_nc24_10_rsize` (`1.16%`), `wave_ema_tsl15_rsize` (`0.88%`), `room_alone` (`2.52%`, fixed 4h), `agree_risk` (`2.74%`, ridge+fixed 4h).
- **Scaled fixed-rule `rsize` champions (since `grossMax` is only `0.41×–0.47×`) (2):** `atsl_nc24_10_rsize_2x`, `wave_ema_tsl15_rsize_2x`.
- **Upgrading `room` (fixed 4h, no ML — adding our winning TSL / anti-chase / `EMA4/12` / scaling) (5):**
  - `room_1h_tsl20` (`1h` `room` + `2.0σ` TSL, 24h cd, wait `fz24 ≤ 1.0`, `rsize`)
  - `room_1h_tsl15` (`1.5σ` TSL, 12h cd)
  - `room_1h_ema` (`1h` `room` + `EMA4/12` alignment + `1.5σ` TSL, `rsize`)
  - `room_1h_raw` (`1h` `room` pure, `rsize`, no TSL — control vs 4h `room_alone`)
  - `room_1h_2x` (`2.0×` scaled `room_alone` — check capture vs DD!)
- **New `room` + `1D dboth` fixed-rule combos (no ML) (4):**
  - `room_plus_atsl_50_50` (`0.5 room_alone + 0.5 atsl_nc24_10_rsize`)
  - `room_plus_atsl_eq_2x` (`room_alone + atsl_nc24_10_rsize` — additive `~1.7×` gross!)
  - `room_plus_wave_eq_2x` (`room_alone + wave_ema_tsl15_rsize` — additive!)
  - `room_gate_dboth` (`room_1h_raw` only when `room == 1D dboth`)
- **Hybrid `agree_risk` + `room` + `atsl` blends (ridge + fixed) (4):**
  - `blend_agree_room_50_50`
  - `blend_agree_room_add` (`agree_risk + 0.5 room_alone`)
  - `blend_agree_atsl_add` (`agree_risk + atsl_nc24_10_rsize`)
  - `agree_risk_2x` (`2.0×` `agree_risk`, capped `3.5×` gross)
