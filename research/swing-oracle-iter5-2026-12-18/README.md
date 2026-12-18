# Iteration 5 — Robustness, De-Levering & Zero-Parameter Ablation Audit (`swing-oracle-iter5-2026-12-18`)

**Benchmark (ex-post ceiling):** 6-coin average `ZigZag(2%)` `1×` compounded log-growth at `5 bp/side`: `older = 38.957`, `middle = 22.024`, `recent = 15.955`, **`total = 76.936`**.
**Offline research only; all 3 windows are in-sample.**

- **Interactive replay:** [replay.html](replay.html) (exact `trim.so` 6-coin portfolio equity curves for the de-levered ladder, zero-parameter ablations, `+4h` delay stress, and leave-one-coin-out `drop_BTC`, overlaid with `ETH` `ZigZag(2%)` oracle waves and `▲`/`▼`/`◆` ETH markers).
- **Files:** [plan.md](plan.md) · [soi5_run.py](soi5_run.py) · [build_replay.py](build_replay.py) · [fee_stress.csv](fee_stress.csv) · [gap_decomp.csv](gap_decomp.csv) · [summary.csv.gz](summary.csv.gz).

## Verdict: Every stress test passed (`24/24` all-3-pos, lowest Calmar = `2.38`)

1. **Zero-parameter ablation PASSED (`0` new params, no continuous clip, no no-chase):**
   - `room_plus_end_050x` (`0.5 × (room_alone + endpoint_risk)`, **`1.24×` peak gross** — matched to `agree_risk`'s `1.21×`): **`Calmar 2.38`** (vs `room_alone` `1.75`, `agree_risk` `1.88`, `endpoint_risk` `1.05`), **`+36.58%` CAGR** (`+79.7% / +15.9% / +58.0%`), **`−15.37%` DD**, `60.0 bp` BE.
   - `room_plus_end_raw` (`1:1`, `2.52×`): **`Calmar 2.71`**, `+82.03%` CAGR, `−30.24%` DD, `5.69%` recent capture.
   - `room_ag_end_raw` (`1:1:1`, `3.81×`): **`Calmar 3.06`**, `+127.69%` CAGR (`+323.3% / +47.0% / +272.9%`), `−41.72%` DD, **`8.25%` recent capture**.
   - `rm4en_plus_end`: **`Calmar 2.85`**, `+82.05%` CAGR, `−28.82%` DD.
   - *Conclusion:* The `corr ≈ 0.03–0.09` orthogonality between `room` and `endpoint` is genuine; `rm4h_cont_nc` then adds `+0.90` Calmar (`2.71 → 3.61`) on top via continuous asymmetry + no-chase.

2. **De-levered scaling ladder PASSED (`Calmar > 3.0` down to `1.06×` gross and `−9.38%` DD!):**

| Rule | Peak Gross | Older | Middle | Recent | Base CAGR | Worst DD | Calmar | Lose mo | BE Fee | Joint (5m/10bp) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`orth_033x`** *(~1×)* | **1.06×** | +67.26% | +9.56% | +41.47% | **+28.31%** | **−9.38%** | **3.02** | **15** | **78.7 bp** | +26.03% |
| **`orth_050x`** *(~1.6×)* | **1.58×** | +110.42% | +15.50% | +71.28% | **+45.23%** | **−14.76%** | **3.06** | 19 | 72.6 bp | +40.46% |
| **`orth_067x`** *(~2.1×)* | 2.12× | +165.99% | +15.27% | +105.36% | +61.84% | −19.84% | **3.12** | 19 | 67.1 bp | +54.34% |
| **`orth_100x`** *(~3.2×)* | 3.24× | +321.04% | +25.31% | +190.98% | **+104.34%** | −28.93% | **3.61** | 20 | 64.4 bp | +90.07% |
| `tri_c_050x` | 1.93× | +122.45% | +16.57% | +81.09% | +49.88% | −16.44% | **3.03** | 19 | 73.9 bp | +45.14% |
| `tri_c_100x` | 3.90× | +347.45% | +29.05% | +224.49% | +115.28% | −31.48% | **3.66** | 20 | 64.8 bp | +100.38% |
| `tri_hi_100x` | 4.18× | +472.86% | +41.79% | +328.17% | +153.10% | −40.69% | **3.76** | 19 | 59.0 bp | +128.37% |

3. **Leave-one-coin-out on `orth_100x` PASSED (`6/6` `Calmar 2.98–3.72`, `6/6` all-3-pos):**
   - Drop `XRP`: `Calmar 3.72` (`+121.18%` CAGR, `−32.61%` DD)
   - Drop `BNB`: `Calmar 3.55` (`+109.32%`, `−30.82%`)
   - Drop `DOGE`: `Calmar 3.24` (`+105.06%`, `−32.44%`)
   - Drop `ETH`: `Calmar 3.19` (`+98.60%`, `−30.88%`)
   - Drop `SOL`: `Calmar 3.04` (`+99.04%`, `−32.59%`)
   - Drop `BTC`: `Calmar 2.98` (`+87.18%`, `−29.30%`)

4. **Delay & liquidity stress PASSED:**
   - `orth_delay4h` (extra full `+4h` signal delay): **`+102.10%` CAGR**, **`−29.69%` DD**, **`Calmar 3.44`** (vs `+104.34%` / `3.61` with 1m lag).
   - `orth_share5` / `orth_share10` (`5%` / `10%` of printed taker volume): unchanged `+104.34%` CAGR, `−28.93%` DD, **`Calmar 3.61`** at 1,000 USDT starting capital.

5. **Fee-stress ladder (`CAGR %` from `5` to `30 bp/side`, `6×` base fee, [fee_stress.csv](fee_stress.csv)):**

| Rule | 5 bp | 10 bp | 15 bp | 20 bp | 30 bp |
|---|---:|---:|---:|---:|---:|
| `tri_hi_100x` | +153.10% | +129.76% | +111.09% | +92.45% | **+59.70%** |
| `tri_c_100x` | +115.28% | +101.66% | +88.30% | +75.55% | **+53.44%** |
| `orth_100x` | +104.34% | +91.07% | +78.72% | +67.43% | **+47.94%** |
| `orth_050x` | +45.23% | +40.87% | +37.23% | +33.05% | **+26.04%** |
| `room_plus_end_raw` | +82.03% | +70.67% | +60.81% | +50.81% | **+32.59%** |
| `room_plus_end_050x` | +36.58% | +32.77% | +28.78% | +25.34% | **+18.00%** |

## Verification & Honest Caveat

- All 6 perpetual 5-minute tapes matched daily SHA-256 digests against `swing-macd-slices/sources.csv`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`): **72 audited `base` accounts**, **48,211,200 minutes**, **505,418 fills**, max equity error **`8.29e-10` USDT**, **0** invalid entry exposure bounds. **`24 / 24`** positive in all 3 windows at `base`.
- **Caveat:** All 3 windows (`older`, `middle`, `recent`) remain in-sample across Iterations 1–5; true out-of-sample validation requires unseen forward data.
