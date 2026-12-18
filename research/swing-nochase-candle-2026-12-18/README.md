# Entry-Candle Anti-Chasing (`swing-nochase-candle-2026-12-18`)

Strict minute-level `trim.so` study testing whether delaying/skipping entries when buying right after a big rise candle or selling right after a big fall candle improves returns and Calmar (`20` rules × `4` cost cases × `3` windows = **`240` accounts**). **Offline research only; all 3 windows are in-sample.**

- **Interactive replay:** [replay.html](replay.html) (amber `×` delayed/skipped entries, dashed red trailing-stop line, red `✖` stop-out markers, live entry-filter z-score pane, `rsize` option, Part A diagnostic table, 43-month heatmap, and 20-rule audited table).
- **Files:** [plan.md](plan.md) · [snc_run.py](snc_run.py) · [build_replay.py](build_replay.py) · [diagnostic.csv](diagnostic.csv) · [summary.csv.gz](summary.csv.gz).

## Key conclusions

1. **All `20 / 20` rules finished positive in all 3 windows at `base` (5 bp) AND at `joint` (5m / 10 bp).**
2. **Broke `Calmar 1.00` — up to `1.14` — with a pure fixed rule (no ML / no ridge):**
   - **`atsl_nc24_10_rsize`** (`Always in 1D dboth` + `2.0σ` TSL, 24h cd + **wait while `fz_24h > 1.0σ`** + `rsize`): **`+11.31%` CAGR** (`+20.75% / +3.65% / +20.34%`), **`−9.90%` DD**, **Calmar `1.14`**, worst month **`−3.43%`**, `2,630` fills, **`53.48 bp` break-even fee**, peak gross `0.54×`, `+10.29%` at 5m/10bp.
   - **`atsl_nc24_10`** (best balanced `v10`): **`+15.45%` CAGR** (**`+16.01% / +18.79% / +25.66%`** — improved **all 3 windows** over `always_tsl20`), **`−14.03%` DD**, **Calmar `1.10`** (up from `0.97`), losing months `20 → 19`, `40.06 bp` break-even fee, `+13.32%` at 5m/10bp.
   - **`atsl_nc1h_00`** (wait until an opposite-color `1h` bar — red in BULL, green in BEAR): **`+14.45%` CAGR**, **`−14.28%` DD**, **Calmar `1.01`** (up from `0.97`).
3. **Also set a new `1h` Donchian `v10` record (`don_nc1h_15`, Calmar `0.86`):**
   - Skipping `Don(24/12h)` entries when the entry `1h` bar `fz_1h > 1.5σ` cut DD from `−15.84%` → **`−11.96%`**, cut fills `5,495 → 4,607`, lifted `older` from `+6.16%` → **`+13.12%`**, and raised Calmar from `0.68` → **`0.86`** (`+10.34%` CAGR, `17` losing months).
   - Combining both guards (`don_nc1h15_nc2415`) dropped DD to **`−11.05%`** with **`16` losing months**; adding `rsize` + `1.5σ` SL (`don_nc1h15_nc2415_rsize`) gave **`−6.63%` DD**, **worst month `−1.73%`**, **Calmar `0.87`** (`+5.75%` CAGR).
4. **Why it works (Part A):** On `always_tsl20`, entering on a **pullback `1h` bar (`fz_1h < 0σ`, `n = 547`)** averages **`+102.9 bp`** (`38.8%` win rate, **`+562.9%`** total sum — the bulk of all profits), whereas entering on a chasing `1.0..1.5σ` bar (`n = 58`) averages **`−190.2 bp`** (`25.9%` win rate, `−110.3%` total loss). Note: the very smallest tail (`fz_1h ≥ 2.0σ`, `n = 33`) actually wins `51.5%` (`+174.6 bp`), so on `always_tsl20` **waiting** (rather than permanently skipping) captures better fill prices without missing the trend!

## Part B: Strict `trim.so` results (20 rules × 4 cost cases × 3 windows = 240 accounts)

| Rule | Older | Middle | Recent | Base CAGR | Worst DD | Calmar | Lose mo | Worst mo | Fills | BE bp | Peak gross | 0 bp | Delay (5m) | Joint (5m/10bp) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`atsl_nc24_10_rsize`** | +20.75% | +3.65% | +20.34% | +11.31% | **−9.90%** | **1.14** | 20 | −3.43% | 2,630 | 53.48 | 0.54× | +12.40% | +11.62% | +10.29% |
| **`atsl_nc24_10`** | **+16.01%** | **+18.79%** | **+25.66%** | **+15.45%** | −14.03% | **1.10** | 19 | −6.37% | 3,200 | 40.06 | 0.86× | +18.10% | +15.75% | **+13.32%** |
| `atsl_rsize` | +18.66% | +3.71% | +20.48% | +10.85% | −9.92% | 1.09 | 22 | −3.45% | 2,607 | 50.01 | 0.61× | +12.21% | +11.18% | +9.81% |
| **`atsl_nc1h_00`** | +13.62% | +18.41% | +24.52% | +14.45% | −14.28% | **1.01** | 20 | −6.57% | 3,181 | 38.05 | 0.83× | +17.04% | +14.71% | +12.32% |
| `atsl_nc24_15` | +14.29% | +17.30% | +24.60% | +14.37% | −14.25% | 1.01 | 20 | −6.34% | 3,235 | 37.15 | 0.83× | +16.91% | +14.70% | +12.15% |
| `atsl_nc1h_05` | +12.73% | +18.04% | +24.15% | +14.04% | −14.36% | 0.98 | 21 | −6.48% | 3,234 | 36.94 | 0.83× | +16.58% | +14.50% | +12.02% |
| `always_tsl20` *(anchor)* | +11.78% | +18.02% | +25.44% | +14.09% | −14.55% | 0.97 | 20 | −6.43% | 3,182 | 37.46 | 0.84× | +16.51% | +14.51% | +11.93% |
| `atsl_nc1h_10` | +11.99% | +17.94% | +24.56% | +13.91% | −14.44% | 0.96 | 20 | −6.49% | 3,211 | 37.01 | 0.84× | +16.35% | +14.31% | +11.61% |
| `atsl_nc1h_15` | +11.82% | +17.91% | +24.64% | +13.88% | −14.51% | 0.96 | 20 | −6.48% | 3,188 | 36.88 | 0.84× | +16.34% | +14.28% | +11.64% |
| `atsl_nc4h_15` | +11.27% | +18.13% | +24.66% | +13.79% | −14.52% | 0.95 | 21 | −6.34% | 3,162 | 36.81 | 0.83× | +16.51% | +14.14% | +11.44% |
| `always_v10` *(anchor)* | +32.84% | +18.90% | +30.86% | +20.92% | −22.13% | 0.95 | 22 | −6.65% | 3,244 | 85.94 | 0.90× | +22.42% | +21.40% | +19.94% |
| `atsl_nc4h_10` | +10.23% | +17.73% | +25.78% | +13.68% | −14.49% | 0.94 | 20 | −6.39% | 3,179 | 36.46 | 0.83× | +16.30% | +14.04% | +11.23% |
| **`don_nc1h15_nc2415_rsize`** | +6.72% | +6.48% | +8.98% | +5.75% | **−6.63%** | 0.87 | 18 | **−1.73%** | 3,703 | 18.89 | 0.47× | +7.86% | +5.90% | +4.02% |
| **`don_nc1h_15`** | +13.12% | +15.83% | +11.16% | +10.34% | −11.96% | **0.86** | 17 | −4.04% | 4,607 | 17.66 | 1.01× | +14.55% | +11.03% | +6.70% |
| **`don_nc1h15_nc2415`** | +11.48% | +13.45% | +10.92% | +9.26% | −11.05% | 0.84 | **16** | −3.93% | 4,291 | 17.19 | 1.00× | +13.35% | +9.96% | +5.93% |
| `don_nc1h_20` | +8.50% | +16.02% | +14.19% | +9.96% | −12.22% | 0.81 | 18 | −4.65% | 4,895 | 16.38 | 0.96× | +14.74% | +10.83% | +5.86% |
| `don_nc24_15` *(anchor)* | +9.54% | +14.46% | +18.29% | +10.86% | −13.50% | 0.80 | 18 | −4.11% | 5,324 | 16.59 | 1.00× | +16.35% | +11.85% | +6.59% |
| `don_nc4h_15` | +8.92% | +12.84% | +13.26% | +9.04% | −12.10% | 0.75 | 17 | −6.17% | 4,533 | 16.14 | 0.96× | +13.35% | +9.90% | +5.19% |
| `don_dboth` *(anchor)* | +6.16% | +17.97% | +18.34% | +10.84% | −15.84% | 0.68 | 18 | −4.61% | 5,495 | 16.43 | 1.02× | +16.47% | +12.02% | +6.75% |
| `don_nc1h_10` | +10.41% | +7.85% | +9.27% | +7.13% | −11.49% | 0.62 | 22 | −4.01% | 3,774 | 15.71 | 1.01× | +10.82% | +7.80% | +4.19% |

## Verification

- All 6 perpetual 5-minute tapes matched daily SHA-256 digests against `swing-macd-slices/sources.csv`.
- Truncation causality verified on `BTC` `atsl_nc1h_10` and `don_nc1h_15` at index `14,503`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`, including midpoint truncation causality): **60 audited `base` accounts**, **40,176,000 minutes**, **73,875 fills**, max equity error **`1.04e-09` USDT**, **0** invalid entry exposure bounds. `0 / 80` passed 100%/mo doubling; **`20 / 20`** positive in all 3 windows at `base`.
