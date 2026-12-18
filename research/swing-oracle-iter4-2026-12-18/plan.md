# Iteration 4 Plan — Orthogonal Blends (`corr ≈ 0.09–0.14`) & Continuous `ag4h_cont + rm4h_cont_nc`

**Folder:** `research/swing-oracle-iter4-2026-12-18/`
**Benchmark (ex-post ceiling):** 6-coin average `ZigZag(2%)` `1×` 5 bp log-growth: `older = 38.957`, `middle = 22.024`, `recent = 15.955`, `total = 76.936`.
**Offline research only; all 3 windows are in-sample.**

## Motivation from Iteration 3
1. `rm4h_cont_nc` hit **`Calmar 2.51`** (no ML, `+61.22%` CAGR, `−24.36%` DD, `173.9 bp` BE).
2. `ag4h_cont` hit **`Calmar 2.36`** (`−16.09%` DD, `+37.93%` CAGR).
3. `endpoint_risk` and `together_risk` were **positive in all 3 windows** yet nearly **orthogonal** to `rm4h_cont_nc` (`corr = 0.093` and `0.137` across 43 monthly returns!).
4. To minimize overfitting risk as we iterate, all weights are **clean round constants** (`0.5, 0.75, 1.0, 1.25, 1.5, 2.0`) — zero in-sample weight optimization.

## Pre-registered 24 rules (all on `4h` grid `t4`, × 4 cases × 3 windows = 288 accounts, 72 audited `base`)
- **Baselines (3):** `rm4h_cont_nc`, `ag4h_cont`, `blend_ag4_rm4c_add`
- **No-ML scaling & clip (4):** `rm4h_cont_nc_125x`, `rm4h_cont_nc_15x`, `rm4h_cont_nc_2x`, `rm4h_cont_clip20_nc`
- **Orthogonal 2-way blends (6):** `orth_rm4c_end_50`, `orth_rm4c_end_100`, `orth_rm4c_tog_50`, `orth_rm4c_tog_100`, `orth_rm4c_mkt_50`, `orth_rm4c_mkt_100`
- **Continuous `ag4h_cont` + `rm4h_cont_nc` (5):** `ag4c_2x`, `ag4c_nc`, `blend_ag4c_rm4c_50`, `blend_ag4c_rm4c_75`, `blend_ag4c_rm4c_100`
- **3-way orthogonal blends (6):** `tri_rm4c_ag4c_end`, `tri_rm4c_ag4c_tog`, `tri_rm4c_ag4_end`, `tri_rm4c_ag4_tog`, `tri_rm4c_ag4c_mkt`, `tri_rm4c_ag4_end_hi`
