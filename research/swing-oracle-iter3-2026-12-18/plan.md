# Iteration 3 Plan — `4h` Continuous Asymmetry, Untested `cap_strict` Signals & Correlation-Driven Blends

**Folder:** `research/swing-oracle-iter3-2026-12-18/`
**Benchmark (ex-post ceiling):** 6-coin average `ZigZag(2%)` `1×` 5 bp log-growth: `older = 38.957`, `middle = 22.024`, `recent = 15.955`, `total = 76.936`.
**Offline research only; all 3 windows are in-sample.**

## Motivation from Iteration 2
1. `rm1h_w24_cont` (continuous asymmetry `(r0−r1)/(r0+r1)`) jumped pure no-ML `Calmar` from `1.75` to **`2.14`** (`+57.07%` CAGR, `−26.71%` DD, `151.87 bp` BE), but `middle` dropped (`+17.74% → +7.87%`) and peak gross rose (`1.29× → 2.09×`).
2. `rm4h_ema_nc` (`room_4h` + `EMA4/12` + `fz24 ≤ 1.0`) strictly dominated `room_alone` at the same `1.30×` gross (`Calmar 1.90` vs `1.75`, `−23.51%` vs `−25.47%` DD, `14%` fewer fills, `161.21 bp` BE).
3. To climb above `Calmar 2.23` without merely turning up leverage, we need either:
   - Better `4h` continuous weighting (recovering `middle` `+17.7%` and isolating pure shape at matched `1.3×` gross),
   - Untested uncorrelated signals inside `cap_strict` (`together`, `tactical`, `endpoint`, `agree_together`),
   - Combining `agree_risk` + `rm4h_ema_nc` / `rm4h_cont` + `tactical_risk` (with explicit 43-month return correlation matrix).

## Pre-registered 24 rules (× 4 cost cases × 3 windows = 288 accounts, 72 audited `base`)
- **Baselines (4):** `agree_risk`, `agree_risk_2x`, `rm4h_ema_nc`, `rm1h_w24_cont`
- **Continuous & gated `room` (7):** `rm4h_cont`, `rm4h_cont_cap10`, `rm4h_cont_nc`, `rm4h_cont_ema_nc`, `rm1h_w48_cont`, `rm1h_w24_cont_ema_nc`, `rm4h_hys10`
- **Enhanced `agree` (2):** `ag4h_nochase`, `ag4h_cont`
- **Untested `cap_strict` signals (4):** `together_risk`, `tactical_risk`, `endpoint_risk`, `agree_together`
- **Trailing-stop exit on `room_4h` (1):** `rm4h_tsl20`
- **Scaled no-ML & blends (6):** `rm4h_ema_nc_15x`, `rm4h_ema_nc_2x`, `blend_ag4_rm4en_add`, `blend_ag4_rm4c_add`, `blend_ag4_rm4en_15x`, `blend_ag4_rm4en_tac`
