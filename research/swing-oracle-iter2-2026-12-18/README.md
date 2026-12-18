# Iteration 2 — Harvesting `1h` `room` & `EMA4/12` Hit Rate Without Churn (`swing-oracle-iter2-2026-12-18`)

**Benchmark (ex-post ceiling):** 6-coin average `ZigZag(2%)` `1×` compounded log-growth at `5 bp/side`: `older = 38.957`, `middle = 22.024`, `recent = 15.955`, **`total = 76.936`**.
**Offline research only; all 3 windows are in-sample.**

- **Interactive replay:** [replay.html](replay.html) (exact `trim.so` 6-coin portfolio equity curves overlaid with `ETH` `ZigZag(2%)` oracle waves, `▲`/`▼`/`◆` ETH direction-change markers, Oracle-vs-Strategy alignment strips, Part A gap decomposition, and full 24-rule table).
- **Files:** [plan.md](plan.md) · [soi2_run.py](soi2_run.py) · [build_replay.py](build_replay.py) · [gap_decomp.csv](gap_decomp.csv) · [summary.csv.gz](summary.csv.gz).

## Key findings (Iteration 2)

1. **Confirmed why `room_1h` bled fees in Iteration 1 — 24× jump in break-even fee:**
   - Raw `room_1h` flipped `7.5%` of every hour (`BE bp = 5.95`, `+3.43%` CAGR in Iter 1). Applying `cap_strict`'s exact `rolling(24h)` mean + `'wait'` deadband (`width × 5/18`) on the `1h` grid (`rm1h_w24`) jumped break-even fee to **`140.82 bp`** (`+42.57%` CAGR, `Calmar 1.72`); `rm1h_w48` hit **`167.97 bp` BE** and only **`15` losing months** (`Calmar 1.80`).
2. **Three genuine pure fixed-rule (NO ML) breakthroughs:**
   - **`rm1h_w24_cont`** *(continuous asymmetry `(r0−r1)/(r0+r1)` `rolling(24h)` + `wait`, no ML, `2.09×` peak gross)*: **`Calmar 2.14`** (up from `1.75` for `room_alone`!), **`+57.07%` CAGR** (`+218.07% / +7.87% / +63.67%`), **`−26.71%` DD**, **`2.24%` 3-win / `3.09%` recent capture**, **`151.87 bp` BE fee**, **`+54.52%` at `5m/10bp`**. *(Caveat: `middle` dropped from `+17.74%` to `+7.87%`, and peak gross rose from `1.29×` to `2.09×`.)*
   - **`rm4h_ema_nc`** *(`room_alone` + `EMA4/12` + `fz24 ≤ 1.0` entry-only gate, no ML, `1.30×` peak gross)*: **strictly dominated `room_alone` at the same gross exposure** — **`+44.76%` CAGR** vs `+44.44%`, **`−23.51%` DD** vs `−25.47%` (`−1.96%` lower DD), **`Calmar 1.90`** vs `1.75` *(beats `agree_risk`'s `1.88` without any ML!)*, **`5,439` fills** (`14%` fewer trades), **`161.21 bp` BE fee**, balanced across all 3 windows (`+131.28% / +17.96% / +50.73%`).
   - **`rm4h_nochase`** *(`room_alone` + `fz24 ≤ 1.0` entry-only gate alone, `1.29×`)*: beat `room_alone` in **all 3 windows** (`+133.97% / +18.06% / +49.75%`, `+44.99%` CAGR, `−24.95%` DD, `Calmar 1.80`, **`15` losing months**).
   - **`rm1h_hys10_w24`** *(hysteresis deadzone `τ = 0.10`, no ML, `1.33×` peak gross)*: **`Calmar 2.02`**, cut DD to **`−18.56%`** (`+37.54%` CAGR, **`167.54 bp` BE fee**). *(Caveat: `middle` dropped to `+4.53%`; `τ = 0.15/0.20` went slightly negative in `middle`.)*
3. **Pure ridge common factor (`market_risk`) & `agree_risk`:**
   - `market_risk` hit the **highest `~1×` recent capture (`3.21%`, `+67.01%` recent at `1.24×` gross)**, though weaker in `older` (`+26.22%`, `Calmar 1.42`).
   - `agree_risk_2x` remains the top overall Calmar (`2.23`, `5.45%` recent capture, `−29.24%` DD, `2.46×` gross). On `agree_risk` (`1×`), `EMA4/12` gating lowered DD (`−15.28% → −14.54%`) but slightly trimmed CAGR (`+28.69% → +26.13%`).
   - Note: `gate_only` only blocks *new entries*, so unlike Iter 1's `room_1h_ema` (which also exited on `1.5σ` TSL), it preserves holding periods (`BE bp = 161.21`) rather than spiking active-bar hit rate to `56.6%`.

## Part A: Oracle Gap Decomposition (`recent` 360d, 6 coins, `ZigZag(2%)` bars)

| Signal | Right-side hrs | Wrong-side hrs | Flat hrs | Hit rate (active) | Pre-fee net % of oracle |
|---|---:|---:|---:|---:|---:|
| `ag1h_w24_ema` | 38.8% | 35.0% | 26.3% | **52.6%** | 5.73% |
| `ag4h_ema` | 37.5% | 34.3% | 28.2% | 52.3% | 5.08% |
| `rm1h_w24_ema` | 49.3% | 46.5% | 4.2% | 51.5% | 3.39% |
| `agree_risk` | 40.4% | 38.1% | 21.5% | 51.5% | 5.60% |
| `ag1h_w24` | 42.3% | 39.8% | 17.9% | 51.5% | **6.14%** |
| `rm1h_w24` | 49.6% | 47.0% | 3.5% | 51.3% | 3.48% |
| `rm4h_ema` | 48.6% | 46.1% | 5.3% | 51.3% | 3.54% |
| `rm1h_w48` | 49.3% | 46.9% | 3.8% | 51.2% | 3.35% |
| `room_alone` | 48.9% | 46.9% | 4.2% | 51.1% | 3.50% |
| `rm1h_hys15_w24` | 41.3% | 39.8% | 18.9% | 51.0% | 3.68% |
| `market_risk` | 46.3% | 45.8% | 7.9% | 50.3% | 5.07% |

## Part B: Top 15 of 24 rules (`base` 1m / 5 bp, sorted by Calmar)

| Rule | 3-win Cap % | Recent Cap % | Older | Middle | Recent | Base CAGR | Worst DD | Calmar | Lose mo | Fills | BE bp | Peak gross | Joint (5m/10bp) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`agree_risk_2x`** *(baseline)* | **2.50%** | **5.45%** | +112.44% | +34.56% | +138.66% | **+65.27%** | −29.24% | **2.23** | 16 | 14,474 | 47.82 | 2.46× | +55.51% |
| `ag1h_w24_2x` | 2.42% | 5.31% | +111.56% | +30.47% | +133.43% | +62.82% | −28.95% | 2.17 | 16 | 40,410 | 44.93 | 2.59× | +52.76% |
| **`rm1h_w24_cont`** *(no ML)* | 2.24% | 3.09% | +218.07% | +7.87% | +63.67% | +57.07% | −26.71% | **2.14** | 18 | 18,408 | 151.87 | 2.09× | **+54.52%** |
| `blend_ag1h_rm1h_add` | 2.11% | 3.83% | +122.99% | +23.51% | +84.25% | +52.95% | −25.99% | 2.04 | 17 | 31,560 | 66.97 | 1.97× | +47.75% |
| **`rm1h_hys10_w24`** *(no ML)* | 1.58% | 2.29% | +124.52% | +4.53% | +44.07% | +37.54% | **−18.56%** | **2.02** | 18 | 10,455 | **167.54** | 1.33× | +35.75% |
| `blend_ag4_ema_rm4_ema_add` | 2.05% | 3.79% | +119.65% | +20.00% | +82.99% | +50.94% | −25.60% | 1.99 | 17 | 11,442 | 73.70 | 1.85× | +46.26% |
| `rm1h_hys15_w24` | 1.38% | 2.06% | +108.96% | −0.01% | +38.87% | +32.14% | −16.32% | 1.97 | 22 | 8,114 | 182.85 | 1.30× | +31.17% |
| **`rm4h_ema_nc`** *(no ML)* | 1.84% | 2.57% | +131.28% | +17.96% | +50.73% | +44.76% | −23.51% | **1.90** | 17 | **5,439** | **161.21** | 1.30× | +42.93% |
| `agree_risk` *(baseline)* | 1.25% | 2.74% | +46.32% | +15.81% | +54.75% | +28.69% | **−15.28%** | 1.88 | 17 | 10,478 | 52.19 | 1.21× | +24.97% |
| **`rm4h_nochase`** *(no ML)* | 1.85% | 2.53% | +133.97% | +18.06% | +49.75% | +44.99% | −24.95% | 1.80 | **15** | 5,962 | 151.59 | 1.29× | +43.23% |
| `ag4h_ema` | 1.15% | 2.45% | +46.64% | +12.12% | +47.71% | +26.13% | −14.54% | 1.80 | 19 | 8,248 | 55.74 | 1.20× | +22.82% |
| `rm1h_w48` | 1.74% | 2.17% | +134.37% | +15.35% | +41.28% | +42.00% | −23.38% | 1.80 | **15** | 11,866 | 167.97 | 1.34× | +40.63% |
| `rm1h_w36` | 1.76% | 2.28% | +136.73% | +13.89% | +43.87% | +42.57% | −23.71% | 1.80 | 17 | 18,176 | 104.14 | 1.35× | +39.68% |
| `rm4h_ema` | 1.83% | 2.56% | +129.25% | +18.60% | +50.48% | +44.58% | −24.97% | 1.79 | 17 | 5,798 | 156.27 | 1.28× | +42.48% |
| `room_alone` *(baseline)* | 1.83% | 2.52% | +131.76% | +17.74% | +49.40% | +44.44% | −25.47% | 1.75 | 16 | 6,317 | 147.88 | 1.29× | +42.71% |

*(Remaining 9 rows in [summary.csv.gz](summary.csv.gz), including `market_risk` at `Calmar 1.42`, `+67.01%` recent / `3.21%` recent capture.)*

## Verification

- All 6 perpetual 5-minute tapes matched daily SHA-256 digests against `swing-macd-slices/sources.csv`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`): **72 audited `base` accounts**, **48,211,200 minutes**, **349,990 fills**, max equity error **`7.91e-10` USDT**, **0** invalid entry exposure bounds. **`22 / 24`** positive in all 3 windows at `base`.
