# Strict `trim.so` Co-Audit: `1h` Donchian Upgrades & Multi-Sleeve Blends (`swing-blend-strict-2026-12-17`)

True single-account, minute-level `trim.so` co-audit of 18 pre-registered sleeves and weight-level blends (`18` rules × `5` cost cases × `3` windows = **`270` accounts**). **Offline research only; all 3 windows are in-sample.**

See [plan.md](plan.md) and [sbs_run.py](sbs_run.py).

## Key findings

- **`17 / 18` rules finished positive in all 3 windows at `base` (`1m` delay, `5 bp/side`)**; `0 / 90` passed the 100%/mo doubling target.
- **Standalone fixed-rule champions (no ML / no ridge):**
  - `room_alone` (`Risk allowance direction`, 4h, from `swing-signal-capacity/strict.py`, balanced long/short `41.6%–51.0%` long): **`+44.44%` CAGR** (`+131.76% / +17.74% / +49.40%`), **`−25.47%` DD**, **Calmar `1.75`**, `16` losing months, **`147.88 bp` break-even fee**, **6/6 coins positive** (`+42.71%` at 5m/10bp, `+43.08%` under 5 bp adverse slippage).
  - `room_half` (`0.5× room_alone`): **`+20.28%` CAGR**, **`−12.75%` DD**, **Calmar `1.59`**, worst month **`−3.90%`**, **`167.18 bp` break-even fee**, `+19.07%` at 5m/10bp, peak gross `0.67×`.
- **Upgrading our `1h` Donchian (fixed-rule, no ML):**
  - **`don_dboth_rsize_frz`** (replacing symmetric 168h vol sizing with asymmetric tail-risk allowance sizing): **new best `1h` Donchian Calmar (`0.77` vs `0.68`)**, cuts worst DD by **42%** (`−9.21%` vs `−15.79%`), cuts worst month to **`−2.67%`**, reduces fills (`4,751` vs `5,492`), raises break-even fee (`18.47 bp` vs `16.37 bp`), and delivers evenly balanced returns across all 3 windows (**`+8.55% / +8.33% / +10.57%`**, `+7.11%` CAGR, peak gross `0.58×`, 5/6 coins positive: XRP `−12.6`).
  - Using `room` as a *hard entry/exit gate* on `1h` Donchian (`don_room_frz` / `don_dboth_room_frz`) **hurt** because it multiplied fill churn (`20,139` / `9,315` fills). `room` works for **sizing** and as its own **4h sleeve**, not as a `1h` Donchian gate.
- **Standalone supervised-ridge + fixed champions:**
  - `agree_risk` (`Market & risk agree`): **`+28.69%` CAGR**, **`−15.28%` DD**, **Calmar `1.88`**, `17` losing months, `52.19 bp` break-even fee, **6/6 coins positive** (`+24.97%` at 5m/10bp).
  - `agree_swap` (`Agreement with smaller opposite allowance`): **`+16.35%` CAGR**, **`−10.82%` DD**, **Calmar `1.51`**, `15` losing months, worst month **`−3.42%`**, **6/6 coins positive**.
  - `agree_swap_half` (`0.5× agree_swap`): **`+6.86%` CAGR**, **`−5.29%` DD**, **Calmar `1.30`**, worst month **`−1.66%`**, peak gross `0.29×`.
- **Single-account weight-level blends (true `trim.so` netting on `t_union`):**
  - Low correlation between `don_dMA32g_frz` / `don_dboth_frz` and `room_alone` (`0.389` / `0.470` across 43 months).
  - `blend_don_room_50_50` (pure fixed-rule, no ML): **`+25.49%` CAGR** (`+55.17% / +15.91% / +32.41%`), **`−17.79%` DD**, **Calmar `1.43`**, **6/6 coins positive**, `+22.57%` at 5m/10bp.
  - `blend_don_aswap_30_70`: **`+14.92%` CAGR**, **`−10.46%` DD** (lower DD & worst month `−3.25%` than `agree_swap` alone), **Calmar `1.43`**.
  - `blend_don_agree_50_50`: **`+19.59%` CAGR**, **`−12.67%` DD**, **Calmar `1.55`**, `16` losing months, worst month `−4.12%`.
  - **Note on blending vs scaling:** Because `agree_risk` (`Calmar 1.88`) and `room_alone` (`Calmar 1.75`) already have much higher Calmar than `don_dboth_frz` (`0.68`) and `0.47–0.68` correlation with it, mixing `don_dboth_frz` in slightly **lowers** in-sample Calmar relative to simply scaling down `agree_swap` / `room_half`, though it does boost `middle`-window return (`+16%–17%` vs `+7.62%` for `room_half`) and provides structural model diversity.

## Full 18-rule table (sorted by `base` Calmar)

| Rule | Type | Older | Middle | Recent | Base CAGR | Worst DD | Calmar | Lose mo | Worst mo | Fills | BE bp | Peak gross | Delay (5m) | Joint (5m/10bp) | Slip (5bp+5bp) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `agree_risk` | ridge+fix | +46.32% | +15.81% | +54.75% | **+28.69%** | −15.28% | **1.88** | 17 | −5.01% | 10,478 | 52.19 | 1.21× | +28.34% | +24.97% | +25.47% |
| `room_alone` | **fixed** | +131.76% | +17.74% | +49.40% | **+44.44%** | −25.47% | **1.75** | 16 | −8.07% | 6,317 | 147.88 | 1.29× | +44.11% | +42.71% | +43.08% |
| `room_half` | **fixed** | +54.88% | +7.62% | +21.52% | +20.28% | −12.75% | 1.59 | 19 | −3.90% | 3,468 | 167.18 | 0.67× | +20.07% | +19.07% | +19.33% |
| `blend_don_room_30_70` | **fixed** | +81.73% | +16.40% | +39.16% | +32.64% | −20.92% | 1.56 | 20 | −6.45% | 9,651 | 66.41 | 0.97× | +32.80% | +29.80% | +29.49% |
| `blend_don_agree_50_50` | hybrid | +25.01% | +17.10% | +35.32% | +19.59% | −12.67% | 1.55 | 16 | −4.12% | 13,202 | 30.98 | 0.95× | +20.06% | +16.19% | +15.64% |
| `agree_swap` | ridge+fix | +19.06% | +12.70% | +32.95% | +16.35% | −10.82% | 1.51 | **15** | −3.42% | 8,638 | 48.39 | 0.63× | +16.12% | +14.11% | +14.22% |
| `blend_eq3_don_aswap_room` | hybrid | +44.24% | +16.38% | +31.99% | +23.14% | −15.33% | 1.51 | 18 | −4.59% | 11,770 | 47.06 | 0.88× | +23.45% | +20.74% | +20.27% |
| `blend_don_room_50_50` | **fixed** | +55.17% | +15.91% | +32.41% | +25.49% | −17.79% | 1.43 | 18 | −5.01% | 9,047 | 43.21 | 0.98× | +25.94% | +22.57% | +21.67% |
| `blend_don_aswap_30_70` | hybrid | +16.70% | +13.72% | +28.19% | +14.92% | −10.46% | 1.43 | 16 | −3.25% | 12,280 | 33.56 | 0.72× | +15.32% | +11.85% | +11.61% |
| `agree_swap_half` | ridge+fix | +8.51% | +5.61% | +12.44% | +6.86% | **−5.29%** | 1.30 | 16 | **−1.66%** | 6,264 | 52.44 | 0.29× | +6.77% | +6.06% | +6.11% |
| `blend_don_room_70_30` | **fixed** | +30.85% | +16.59% | +26.26% | +18.71% | −14.45% | 1.29 | 18 | −4.73% | 8,152 | 28.19 | 0.99× | +19.68% | +14.92% | +14.23% |
| `blend_don_aswap_50_50` | hybrid | +13.55% | +14.08% | +25.37% | +13.53% | −10.90% | 1.24 | 20 | −3.32% | 11,622 | 26.36 | 0.81× | +14.22% | +10.13% | +9.54% |
| `blend_dong_aswap_50_50` | hybrid | +15.42% | +10.93% | +28.23% | +13.85% | −11.50% | 1.20 | 21 | −3.43% | 12,780 | 24.01 | 0.87× | +14.63% | +10.50% | +9.67% |
| `don_dboth_rsize_frz` | **fixed 1h** | +8.55% | +8.33% | +10.57% | +7.11% | **−9.21%** | **0.77** | 19 | −2.67% | 4,751 | 18.47 | 0.58× | +7.66% | +4.84% | +4.20% |
| `don_dboth_frz` | **fixed 1h** | +6.09% | +17.85% | +18.34% | +10.79% | −15.79% | 0.68 | 18 | −4.61% | 5,492 | 16.37 | 1.00× | +12.03% | +6.78% | +5.44% |
| `don_dMA32g_frz` | **fixed 1h** | +7.66% | +11.21% | +25.56% | +11.26% | −18.34% | 0.61 | 21 | −5.65% | 6,597 | 14.87 | 1.12× | +12.69% | +5.89% | +4.60% |
| `don_dboth_room_frz` | **fixed 1h** | +4.50% | +9.48% | +13.36% | +7.04% | −14.04% | 0.50 | 20 | −4.64% | 9,315 | 9.03 | 0.92× | +8.06% | −1.28% | −2.00% |
| `don_room_frz` | **fixed 1h** | −5.37% | −3.15% | +9.30% | +0.05% | −17.17% | 0.00 | 21 | −5.20% | 20,139 | 5.05 | 0.94× | +1.27% | −16.49% | −17.43% |

## 43-month Pearson correlation matrix (`base`)

| | `don_dboth_frz` | `don_dMA32g_frz` | `don_room_frz` | `room_alone` | `agree_risk` | `agree_swap` |
|---|---:|---:|---:|---:|---:|---:|
| `don_dboth_frz` | 1.000 | 0.907 | 0.836 | 0.470 | 0.644 | 0.675 |
| `don_dMA32g_frz` | 0.907 | 1.000 | 0.824 | 0.389 | 0.678 | 0.714 |
| `don_room_frz` | 0.836 | 0.824 | 1.000 | 0.540 | 0.721 | 0.747 |
| `room_alone` | 0.470 | 0.389 | 0.540 | 1.000 | 0.762 | 0.693 |
| `agree_risk` | 0.644 | 0.678 | 0.721 | 0.762 | 1.000 | 0.984 |
| `agree_swap` | 0.675 | 0.714 | 0.747 | 0.693 | 0.984 | 1.000 |

## Per-coin net P&L across all 3 windows (USDT, `base`)

| Rule | BNB | BTC | DOGE | ETH | SOL | XRP |
|---|---:|---:|---:|---:|---:|---:|
| `room_alone` | +348.3 | +422.5 | +302.0 | +366.8 | +374.4 | +175.0 |
| `agree_risk` | +146.7 | +226.8 | +220.0 | +263.8 | +232.3 | +79.2 |
| `blend_don_room_50_50` | +221.1 | +175.5 | +184.4 | +178.0 | +232.2 | +43.6 |
| `agree_swap` | +80.3 | +120.6 | +135.8 | +140.0 | +116.2 | +54.3 |
| `don_dboth_rsize_frz` | +66.3 | +64.4 | +51.4 | +25.9 | +79.1 | −12.6 |

## Verification

- All 6 perpetual 5-minute tapes matched daily SHA-256 digests against `swing-macd-slices/sources.csv`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`, including midpoint truncation causality check on every audited account): **54 audited `base` accounts**, **36,158,400 minutes**, **169,963 fills**, max equity error **`8.47e-10` USDT**, **0** invalid entry exposure bounds.
