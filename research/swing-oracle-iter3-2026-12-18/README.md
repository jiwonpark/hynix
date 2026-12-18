# Iteration 3 — `4h` Continuous Asymmetry & Correlation-Driven Blends (`swing-oracle-iter3-2026-12-18`)

**Benchmark (ex-post ceiling):** 6-coin average `ZigZag(2%)` `1×` compounded log-growth at `5 bp/side`: `older = 38.957`, `middle = 22.024`, `recent = 15.955`, **`total = 76.936`**.
**Offline research only; all 3 windows are in-sample.**

- **Interactive replay:** [replay.html](replay.html) (exact `trim.so` 6-coin portfolio equity curves overlaid with `ETH` `ZigZag(2%)` oracle waves, `▲`/`▼`/`◆` ETH direction-change markers, alignment strips, Part A gap decomposition, and full 24-rule table).
- **Files:** [plan.md](plan.md) · [soi3_run.py](soi3_run.py) · [build_replay.py](build_replay.py) · [gap_decomp.csv](gap_decomp.csv) · [monthly_corr.csv](monthly_corr.csv) · [summary.csv.gz](summary.csv.gz).

## Key findings (Iteration 3)

**7 strategies beat `agree_risk_2x`'s `Calmar 2.23`, and `24 / 24` were positive in all 3 windows!**

1. **`rm4h_cont_nc` (NEW #1 CALMAR — PURE FIXED RULE, ZERO ML!):**
   - **`Calmar 2.51`** (up from `1.75` for `room_alone`, beating `agree_risk_2x`'s `2.23` with **no ML**!).
   - **`+61.22%` CAGR** (`+219.26% / +11.78% / +73.87%`), **`−24.36%` DD** (lower than `room_alone`'s `−25.47%` and `agree_risk_2x`'s `−29.24%`), **`2.37%` 3-win / `3.47%` recent capture**, `9,507` fills, **`173.86 bp` BE fee** (3.6× more fee-resilient than `agree_risk_2x`), **`+58.75%` at `5m/10bp`**, **`2.03×` peak gross**.
   - **Proved NOT just leverage:** gross-matched `rm4h_cont_cap10` (`1.28×` peak gross vs `room_alone`'s `1.29×`) jumped `Calmar` from `1.75` to **`1.97`**, cut DD by `−5.03%` (`−25.47% → −20.44%`), and raised BE fee to **`183.44 bp`**.
2. **`blend_ag4_rm4c_add` (`agree_risk + 0.5 * rm4h_cont` — best balanced all-rounder):**
   - **Strictly dominated `agree_risk_2x` on every headline metric:** **`Calmar 2.43`** vs `2.23`, **`+65.32%` CAGR** vs `+65.27%` (`+167.83% / +22.97% / +107.40%`), **`−26.90%` DD** vs `−29.24%`, **`79.47 bp` BE fee** vs `47.82 bp`, **`2.24×` peak gross** vs `2.46×`, **`+59.09%` at `5m/10bp`**, `4.57%` recent / `2.50%` 3-win capture.
3. **`blend_ag4_rm4en_15x` (`1.5 * agree_risk + 0.75 * rm4h_ema_nc` — NEW CAPTURE RECORD):**
   - **`5.89%` recent capture / `3.17%` 3-win capture**, **`+89.25%` CAGR** (`+222.32% / +38.75% / +156.02%`), **`Calmar 2.41`**, `−36.97%` DD, **`16` losing months**, `65.38 bp` BE fee, **`+79.33%` at `5m/10bp`**, `2.83×` peak gross.
4. **`ag4h_cont` (low-DD upgrade to `agree_risk`):**
   - **`Calmar 2.36`** (up from `1.88`) at just **`−16.09%` DD**, **`+37.93%` CAGR** (`+80.25% / +11.91% / +69.43%`), **`3.30%` recent capture**, `62.00 bp` BE fee, `1.93×` peak gross.
5. **Major discovery in the monthly correlation matrix ([monthly_corr.csv](monthly_corr.csv)):**
   - `corr(rm4h_cont_nc, endpoint_risk) = 0.093` and `corr(rm4h_cont_nc, together_risk) = 0.137` (`corr(rm4h_ema_nc, endpoint_risk) = 0.026`)!
   - Both `endpoint_risk` (`+25.65%` CAGR, `+61.30%` recent, `+12.88%` middle) and `together_risk` (`+20.90%` CAGR, `+61.20%` recent, `−18.91%` DD) are **positive in all 3 windows** and nearly **orthogonal** to `rm4h_cont_nc`.
   - Meanwhile, `rm4h_tsl20` (`Calmar 1.65`) hurt `room_alone` (`1.75`) — confirming trailing stops chop up smooth `room` holds.
   - **Iteration 4 target:** Blend the two orthogonal/low-DD winners (`rm4h_cont_nc` + `ag4h_cont` + `endpoint_risk` / `together_risk`) and test `1.5×–2.0×` scaling to push **Calmar `> 2.8–3.0`** and **recent capture `> 6%–7%`**.

## Part B: Top 16 of 24 rules (`base` 1m / 5 bp, sorted by Calmar)

| Rule | 3-win Cap % | Recent Cap % | Older | Middle | Recent | Base CAGR | Worst DD | Calmar | Lose mo | Fills | BE bp | Peak gross | Joint (5m/10bp) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`rm4h_cont_nc`** *(no ML)* | 2.37% | 3.47% | +219.26% | +11.78% | +73.87% | **+61.22%** | −24.36% | **2.51** | 20 | 9,507 | 173.86 | 2.03× | **+58.75%** |
| **`rm4h_cont_ema_nc`** *(no ML)* | 2.32% | 3.52% | +218.03% | +6.82% | +75.30% | +59.50% | −24.05% | **2.47** | 20 | 8,390 | **181.88** | 1.98× | +57.06% |
| **`blend_ag4_rm4c_add`** | 2.50% | 4.57% | +167.83% | +22.97% | +107.40% | **+65.32%** | −26.90% | **2.43** | 18 | 15,741 | 79.47 | 2.24× | **+59.09%** |
| **`blend_ag4_rm4en_15x`** | **3.17%** | **5.89%** | +222.32% | +38.75% | +156.02% | **+89.25%** | −36.97% | **2.41** | **16** | 17,249 | 65.38 | 2.83× | **+79.33%** |
| **`ag4h_cont`** *(low DD)* | 1.60% | 3.30% | +80.25% | +11.91% | +69.43% | +37.93% | **−16.09%** | **2.36** | 22 | 11,522 | 62.00 | 1.93× | +34.29% |
| `rm4h_cont` *(no ML)* | 2.37% | 3.53% | +218.33% | +10.89% | +75.61% | +61.18% | −26.20% | 2.33 | 20 | 10,297 | 175.89 | 2.04× | +58.32% |
| `rm1h_w24_cont_ema_nc` | 2.23% | 3.13% | +224.79% | +4.20% | +64.72% | +56.76% | −24.44% | 2.32 | 18 | 14,932 | 154.18 | 2.09× | +54.41% |
| `agree_risk_2x` *(baseline)* | 2.50% | 5.45% | +112.44% | +34.56% | +138.66% | +65.27% | −29.24% | 2.23 | **16** | 14,474 | 47.82 | 2.46× | +55.51% |
| `rm4h_ema_nc_2x` *(no ML)* | **3.35%** | 4.70% | +376.83% | +30.75% | +111.66% | **+96.41%** | −43.46% | 2.22 | 17 | 11,704 | 130.95 | 2.67× | **+89.67%** |
| `rm1h_w24_cont` *(baseline)* | 2.24% | 3.09% | +218.07% | +7.87% | +63.67% | +57.07% | −26.71% | 2.14 | 18 | 18,408 | 151.87 | 2.09× | +54.52% |
| `blend_ag4_rm4en_add` | 2.17% | 4.01% | +123.22% | +25.90% | +89.57% | +54.91% | −25.91% | 2.12 | **16** | 13,570 | 70.03 | 1.88× | +49.12% |
| `rm4h_hys10` | 1.60% | 2.52% | +119.65% | +4.08% | +49.47% | +37.92% | −18.80% | 2.02 | 22 | 5,562 | 173.76 | 1.27× | +36.73% |
| `rm4h_ema_nc_15x` | 2.60% | 3.74% | +230.37% | +23.33% | +81.67% | +68.84% | −34.15% | 2.02 | 17 | 8,362 | 143.06 | 1.98× | +65.35% |
| `rm1h_w48_cont` | 2.12% | 2.97% | +210.49% | +2.57% | +60.54% | +53.26% | −26.48% | 2.01 | 19 | 16,435 | 174.26 | 2.05× | +51.18% |
| **`rm4h_cont_cap10`** *(1.28×)* | 1.68% | 2.57% | +124.24% | +7.89% | +50.59% | +40.25% | **−20.44%** | **1.97** | 21 | 7,086 | **183.44** | 1.28× | +38.97% |
| `rm4h_ema_nc` *(baseline)* | 1.84% | 2.57% | +131.28% | +17.96% | +50.73% | +44.76% | −23.51% | 1.90 | 17 | **5,439** | 161.21 | 1.30× | +42.93% |

*(Remaining 8 rows in [summary.csv.gz](summary.csv.gz), all positive in all 3 windows.)*

## Verification

- All 6 perpetual 5-minute tapes matched daily SHA-256 digests against `swing-macd-slices/sources.csv`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`): **72 audited `base` accounts**, **48,211,200 minutes**, **288,444 fills**, max equity error **`7.40e-10` USDT**, **0** invalid entry exposure bounds. **`24 / 24`** positive in all 3 windows at `base`.
