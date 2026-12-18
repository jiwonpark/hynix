# Oracle Gap Decomposition & Iteration 1 (`swing-oracle-iter1-2026-12-18`)

**Benchmark (ex-post ceiling):** 6-coin average `ZigZag(2%)` `1×` compounded log-growth at `5 bp/side`: `older = 38.957`, `middle = 22.024`, `recent = 15.955`, **`total = 76.936`**.
**Offline research only; all 3 windows are in-sample.**

- **Interactive replay:** [replay.html](replay.html) (exact `trim.so` 6-coin portfolio equity curves overlaid with `ETH` `ZigZag(2%)` oracle waves, exact `▲`/`▼`/`◆` signals, Oracle-vs-Strategy direction alignment strips, Part A gap decomposition, and full 20-rule table).
- **Files:** [plan.md](plan.md) · [soi_run.py](soi_run.py) · [build_replay.py](build_replay.py) · [gap_decomp.csv](gap_decomp.csv) · [summary.csv.gz](summary.csv.gz).

## Key findings (Iteration 1)

1. **Crossed the `5%` `recent` Oracle Capture milestone (via `2×` scaling on `agree_risk`):**
   - **`agree_risk_2x`** *(ridge + fixed, `grossMax 2.46×`)*: **`5.45%`** `recent` capture (`2.50%` 3-win), **`+65.27%` CAGR** (**`+112.44% / +34.56% / +138.66%`**), **`−29.24%` DD**, **Calmar `2.23`**, **`16` losing months**, `47.82 bp` BE fee, **`+55.51%`** at `5m/10bp`.
   - **`room_1h_2x`** *(actually `2× room_alone`, pure fixed-rule NO ML, `grossMax 2.68×`)*: **`3.35%`** 3-win capture (**`4.61%`** `recent`), **`+96.24%` CAGR** (**`+380.63% / +31.14% / +108.67%`**), **`−46.14%` DD** *(high leverage DD!)*, **Calmar `2.09`**, **`121.04 bp` BE fee**, **`+88.55%`** at `5m/10bp`.
   - **`blend_agree_room_add`** *(`agree_risk + 0.5 room_alone`, `grossMax 1.89×`)*: **`3.95%`** `recent` capture (`2.14%` 3-win), **`+53.78%` CAGR** (`+120.81% / +24.83% / +87.92%`), **`−27.06%` DD**, **Calmar `1.99`**, **`16` losing months**, `63.33 bp` BE fee, **`+47.81%`** at `5m/10bp`.
   - **Best low-DD pure fixed-rule (no ML):** `room_plus_atsl_50_50` (**`+24.68%` CAGR**, `−17.04%` DD, **Calmar `1.45`**, `94.20 bp` BE fee, `grossMax 0.89×`) and `room_plus_atsl_add` (**`+55.85%` CAGR**, `−33.41%` DD, **Calmar `1.67`**, `85.38 bp` BE fee).
   - *Note:* `agree_risk_2x` and `room_1h_2x` reach `4.6%–5.5%` capture by scaling gross exposure to `~2.5×–2.7×` (well inside `trim.so`'s `5×` cap), NOT by doubling directional accuracy — so drawdowns scale proportionally (`−29%` / `−46%`).
2. **Part A Oracle Gap Decomposition — the next big clue for Iteration 2:**
   - Un-smoothed `room_1h_ema` hit **`56.6%` directional accuracy when active** (`4.53%` pre-fee oracle capture, vs `51.1%` for `room_4h`) and `room_1h` hit `5.20%` pre-fee capture — yet both lost in `trim.so` (`+4.84%` / `+3.43%`) strictly because `1h` `room` flips too fast (`BE bp = 7.24 / 5.95`), whereas `room_4h` (`room_alone`) uses `4h` `'wait'` smoothing (`BE bp = 147.88`)!
   - **Iteration 2 hypothesis:** Combine `room_4h`'s ultra-low-churn smoothed direction with `EMA4/12` rollover confirmation and `agree_risk` at `1×–1.5×` gross to harvest the `56.6%` hit rate *without* paying `1h` churn fees!

## Part A: Oracle Gap Decomposition (`recent` 360d, 6 coins, `ZigZag(2%)` bars)

| Signal | Right-side hrs | Wrong-side hrs | Flat hrs | **Hit rate when active** | **Pre-fee net % of oracle** |
|---|---:|---:|---:|---:|---:|
| **`room_1h_ema`** | 40.5% | 31.0% | 28.5% | **`56.6%`** | `4.53%` |
| **`wave_ema_tsl15`** | 36.9% | 31.4% | 31.7% | **`54.1%`** | `3.86%` |
| `atsl_nc24_10` | 36.9% | 33.8% | 29.3% | `52.2%` | `3.48%` |
| `1D_dboth` | 41.7% | 38.9% | 19.4% | `51.8%` | `4.15%` |
| `room_1h` | 50.6% | 47.5% | 1.9% | `51.6%` | **`5.20%`** |
| `agree_4h` | 40.4% | 38.1% | 21.5% | `51.5%` | **`5.60%`** |
| `room_4h` | 48.9% | 46.9% | 4.2% | `51.1%` | `3.50%` |

## Part B: Full 20-rule table (sorted by 3-window Oracle Capture %)

| Rule | 3-win Cap % | Recent Cap % | Older | Middle | Recent | Base CAGR | Worst DD | Calmar | Lose mo | BE bp | Peak gross | Joint (5m/10bp) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `room_1h_2x` *(2× room 4h)* | **3.35%** | **4.61%** | +380.63% | +31.14% | +108.67% | **+96.24%** | −46.14% | 2.09 | 17 | 121.04 | 2.68× | +88.55% |
| **`agree_risk_2x`** | **2.50%** | **5.45%** | +112.44% | +34.56% | +138.66% | **+65.27%** | −29.24% | **2.23** | **16** | 47.82 | 2.46× | +55.51% |
| `room_plus_atsl_add` | 2.20% | 3.53% | +157.95% | +20.34% | +75.63% | +55.85% | −33.41% | 1.67 | 20 | 85.38 | 1.78× | +50.76% |
| `room_plus_wave_add` | 2.16% | 3.38% | +151.46% | +22.65% | +71.42% | +54.60% | −33.34% | 1.64 | 22 | 71.09 | 1.77× | +49.36% |
| **`blend_agree_room_add`** | 2.14% | 3.95% | +120.81% | +24.83% | +87.92% | +53.78% | −27.06% | **1.99** | **16** | 63.33 | 1.89× | +47.81% |
| `room_alone` | 1.83% | 2.52% | +131.76% | +17.74% | +49.40% | +44.44% | −25.47% | 1.75 | **16** | 147.88 | 1.29× | +42.71% |
| `blend_agree_atsl_add` | 1.70% | 3.82% | +69.29% | +19.11% | +83.92% | +40.91% | −23.94% | 1.71 | 19 | 47.57 | 1.53× | +35.53% |
| `blend_agree_room_50_50` | 1.52% | 2.59% | +82.13% | +17.43% | +51.14% | +35.93% | −20.27% | 1.77 | 19 | 81.38 | 1.24× | +33.08% |
| `agree_risk` | 1.25% | 2.74% | +46.32% | +15.81% | +54.75% | +28.69% | −15.28% | 1.88 | 17 | 52.19 | 1.21× | +24.97% |
| `room_plus_atsl_50_50` | 1.10% | 1.69% | +64.47% | +7.80% | +31.03% | +24.68% | −17.04% | 1.45 | 20 | 94.20 | 0.89× | +23.01% |
| `atsl_nc24_10_rsize_2x` | 0.93% | 2.29% | +36.78% | +4.03% | +44.14% | +20.68% | −21.36% | 0.97 | 20 | 44.06 | 1.04× | +17.73% |
| `wave_ema_tsl15_rsize_2x` | 0.87% | 1.91% | +29.86% | +11.13% | +35.60% | +19.20% | −19.77% | 0.97 | 24 | 31.27 | 1.03× | +15.39% |
| `atsl_nc24_10` | 0.69% | 1.43% | +13.89% | +18.84% | +25.70% | +14.92% | −14.00% | 1.07 | 19 | 38.69 | 0.83× | +13.16% |
| `atsl_nc24_10_rsize` | 0.53% | 1.16% | +20.75% | +3.65% | +20.34% | +11.31% | −9.90% | 1.14 | 20 | 53.48 | 0.54× | +10.29% |
| `wave_ema_tsl15_rsize` | 0.47% | 0.88% | +17.16% | +6.40% | +15.10% | +9.91% | −8.85% | 1.12 | 23 | 35.87 | 0.53× | +8.17% |

*(5 remaining `room_1h` / `room_gate_dboth` rows in [summary.csv.gz](summary.csv.gz): `0.04%–0.42%` 3-win capture.)*

## Verification

- All 6 perpetual 5-minute tapes matched daily SHA-256 digests against `swing-macd-slices/sources.csv`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`, including midpoint truncation causality): **60 audited `base` accounts**, **40,176,000 minutes**, **281,813 fills**, max equity error **`8.11e-10` USDT**, **0** invalid entry exposure bounds. `16 / 20` positive in all 3 windows at `base`.
