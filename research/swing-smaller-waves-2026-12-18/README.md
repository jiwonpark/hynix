# Trading Smaller Waves (`swing-smaller-waves-2026-12-18`)

Strict minute-level `trim.so` study testing whether we can capture smaller `11h–89h` waves inside the trend (vs `atsl_20_cd24_nc24`'s `128h` / ~5.3-day hold) across `20` rules × `5` cost cases (`0 bp`, `2 bp` maker*, `5 bp` base, `5m/5bp` delay, `5m/10bp` joint) × `3` windows = **`300` accounts**. **Offline research only; all 3 windows are in-sample.**

- **Interactive replay:** [replay.html](replay.html) (all entry `▲`/`▼` and exit `◆` signals, `EMA4`/`EMA12` overlay, dashed red trailing stop, amber `×` delayed entries, clickable signal log, `rsize` option, 43-month heatmap, and 20-rule audited table).
- **Files:** [plan.md](plan.md) · [ssw_run.py](ssw_run.py) · [build_replay.py](build_replay.py) · [summary.csv.gz](summary.csv.gz).

## Key conclusions

1. **Yes — the `3.7-day` `EMA4/12` wave rider nearly tied our `#1` Calmar with even lower drawdown:**
   - **`wave_roll_ema_tsl15_rsize`** (`EMA4/12` alignment inside `1D dboth` + `1.5σ` TSL + `fz24 ≤ 1.0` + `rsize`): **`66.9` trades/yr/coin** (`+40%` more active than `47.7`), **`88.8h` avg hold** (`31%` shorter than `128.3h`), **`+9.91%` CAGR** (**`+17.16% / +6.40% / +15.10%`** — nearly 2× stronger in `middle` than `atsl_20_cd24_nc24_rsize`'s `+3.65%`), **`−8.85%` worst DD** (lower than `−9.90%`), **Calmar `1.12`**, **`35.87 bp` break-even fee**, `+8.17%` at 5m/10bp.
2. **Even `11h` waves (`315.5` trades/yr/coin) have real pre-fee edge — the wall is purely taker fees:**
   - **`wave_roll_ema_only`** (`EMA4/12` cross inside `1D dboth`, no TSL) posted the **highest `0 bp` CAGR in the entire table (`+18.27%`)**, and **`+12.13%`** at `2 bp` maker* — but because its break-even fee is only **`6.27 bp/side`**, `5 bp` taker fees knock it down to **`+2.87%`** (`−9.11%` at `10 bp`).
3. **Full wave-size frontier at `5 bp` taker (`14 / 20` positive in all 3 windows):**
   - `128h` (`48 tr/yr`): `atsl_20_cd24_nc24_rsize` (`Calmar 1.14`, `+11.31%`, `−9.90%` DD) / `v10` (`Calmar 1.10`, `+15.45%`, `−14.03%` DD).
   - `89h` (`67 tr/yr`): `wave_roll_ema_tsl15_rsize` (**`Calmar 1.12`**, `+9.91%`, **`−8.85%` DD**).
   - `85h` (`73 tr/yr`): `atsl_15_cd12_nc24` (`Calmar 0.84`, `+12.34%`, `−14.64%` DD).
   - `48h` (`116 tr/yr`): `atsl_10_cd12_nc24` (`Calmar 0.67`, `+10.87%`, `−16.12%` DD, all 3 positive).
   - `25h` (`88 tr/yr`): `don_nc1h15` (`Calmar 0.86`, `+10.19%`, `−11.82%` DD, `17` losing months).
   - `11h–18h` (`123–316 tr/yr`): profitable at `0–2 bp`, eroded by `5 bp` taker fees (`BE bp = 6.27–11.12`).

## Full 20-rule table (sorted by `base` Calmar)

| Rule | `tr/yr` | Hold (h) | Older | Middle | Recent | Base CAGR | Worst DD | Calmar | Lose mo | BE bp | 0 bp | 2 bp* | Delay | Joint (10bp) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`atsl_20_cd24_nc24_rsize`** | 47.7 | 128.3 | +20.75% | +3.65% | +20.34% | +11.31% | −9.90% | **1.14** | 20 | 53.48 | +12.40% | +11.97% | +11.62% | +10.29% |
| **`wave_roll_ema_tsl15_rsize`** | **66.9** | **88.8** | +17.16% | +6.40% | +15.10% | +9.91% | **−8.85%** | **1.12** | 23 | 35.87 | +11.71% | +11.07% | +9.99% | +8.17% |
| **`atsl_20_cd24_nc24`** | 47.7 | 128.3 | +16.01% | +18.79% | +25.66% | **+15.45%** | −14.03% | 1.10 | 19 | 40.06 | +18.10% | +16.95% | +15.75% | **+13.32%** |
| **`don_nc1h15`** | 88.1 | 25.2 | +13.03% | +15.21% | +11.28% | +10.19% | −11.82% | 0.86 | **17** | 17.70 | +14.32% | +12.76% | +10.96% | +6.61% |
| `atsl_15_cd12_nc24` | 72.5 | 84.9 | +8.63% | +20.91% | +18.77% | +12.34% | −14.64% | 0.84 | 20 | 24.18 | +16.51% | +14.72% | +12.09% | +8.26% |
| `atsl_15_cd06_nc24` | 78.3 | 82.4 | +8.66% | +21.42% | +18.76% | +12.47% | −16.78% | 0.74 | 19 | 22.69 | +16.62% | +15.04% | +12.43% | +8.36% |
| `wave_roll_ema_tsl15` | 66.9 | 88.8 | +3.55% | +16.56% | +19.16% | +9.97% | −14.10% | 0.71 | 21 | 22.03 | +13.97% | +12.13% | +9.93% | +6.98% |
| `reg_12h_16_32_tsl15_rsize` | 86.5 | 70.8 | +16.29% | +0.36% | +15.94% | +8.24% | −11.90% | 0.69 | 20 | 26.00 | +10.47% | +9.48% | +8.25% | +6.26% |
| `atsl_10_cd12_nc24` | 116.3 | 47.7 | +0.13% | +24.49% | +19.01% | +10.87% | −16.12% | 0.67 | 20 | 16.20 | +16.37% | +14.03% | +10.95% | +5.07% |
| `wave_roll_tsl15_pb0` | 81.5 | 80.6 | +4.30% | +19.21% | +18.98% | +10.79% | −16.96% | 0.64 | 20 | 19.97 | +15.11% | +13.54% | +11.03% | +6.51% |
| `don_16_8_nc1h15` | 122.9 | 17.7 | +12.18% | +11.44% | +2.05% | +6.58% | −12.64% | 0.52 | 21 | 11.12 | +12.81% | +10.17% | +7.53% | +1.72% |
| `atsl_10_cd06_nc24` | 130.6 | 46.3 | −7.03% | +26.39% | +21.55% | +9.78% | −19.17% | 0.51 | 22 | 14.40 | +16.23% | +13.59% | +10.11% | +3.67% |
| `reg_12h_16_32_tsl15` | 86.5 | 70.8 | +15.75% | +3.19% | +17.77% | +9.34% | −18.81% | 0.50 | 19 | 17.05 | +13.78% | +12.15% | +9.45% | +5.67% |
| `wave_roll_tsl10_pb0` | 138.5 | 45.5 | −7.17% | +24.12% | +19.87% | +8.82% | −20.02% | 0.44 | 23 | 12.95 | +15.69% | +12.84% | +8.62% | +2.13% |
| `don_12_6_nc1h15` | 151.7 | 14.1 | +7.44% | +8.00% | +3.46% | +4.90% | −12.65% | 0.39 | 22 | 8.69 | +12.48% | +9.35% | +5.99% | −1.10% |
| `reg_d8_16_tsl15` | 83.3 | 73.7 | +10.15% | +4.38% | +17.12% | +8.10% | −22.14% | 0.37 | 19 | 15.94 | +11.99% | +10.27% | +8.01% | +4.38% |
| `atsl_075_cd06_nc24` | 179.7 | 31.4 | −10.89% | +16.05% | +14.52% | +4.53% | −18.92% | 0.24 | 20 | 8.32 | +12.75% | +9.35% | +4.53% | −3.04% |
| `reg_12h_16_32_tsl10` | 145.3 | 41.1 | −0.83% | +6.72% | +17.25% | +5.81% | −25.30% | 0.23 | 20 | 9.79 | +12.53% | +9.40% | +5.76% | −0.40% |
| `wave_roll_ema_only` | **315.5** | **11.0** | −9.81% | +16.85% | +5.73% | +2.87% | −18.18% | 0.16 | 22 | 6.27 | **+18.27%** | +12.13% | +3.89% | −9.11% |
| `reg_4h_16_32_tsl10` | 205.0 | 29.9 | +15.87% | +7.35% | −10.04% | +2.98% | −24.98% | 0.12 | 20 | 6.91 | +12.68% | +8.43% | +3.30% | −5.28% |

*\*`2 bp` (`maker2`) is an optimistic lower-bound proxy (instant taker-VWAP fill, no queue miss or adverse selection).*

## Verification

- All 6 perpetual 5-minute tapes matched daily SHA-256 digests against `swing-macd-slices/sources.csv`.
- Truncation causality verified on `BTC` `wave_roll_tsl15_pb0` and `wave_roll_ema_tsl15` at index `14,503`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`, including midpoint truncation causality): **60 audited `base` accounts**, **40,176,000 minutes**, **120,005 fills**, max equity error **`6.10e-10` USDT**, **0** invalid entry exposure bounds. `0 / 100` passed 100%/mo doubling; `14 / 20` positive in all 3 windows at `base`.
