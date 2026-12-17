# Pullback-with-Regime vs Breakout (`swing-pullback-regime-2026-12-18`)

Strict minute-level `trim.so` study testing whether:
1. In `BEAR` (`1D SMA16/32`), avoiding shorting after a big fall and shorting after a big rise outperforms breakout-chasing.
2. Symmetrically, in `BULL`, buying dips (after a big fall) outperforms buying rips (after a big rise).

**Offline research only; all 3 windows are in-sample.** See [plan.md](plan.md), [spr_run.py](spr_run.py), and [diagnostic.csv](diagnostic.csv).

## Key conclusions

1. **The two halves of the hypothesis are asymmetric:**
   - **`BEAR` (short regime):** Confirmed in `middle` (`+101.5 bp`) and `recent` (`+44.6 bp`), reversed in `older` (`−42.4 bp`). Overall, shorting after a **Big Rise (`>+1.5σ`)** is the best 24h/48h short bucket (`+24.9 bp` / `+45.4 bp` aligned), while shorting after a **Big Fall (`<-1.5σ`)** is only `+5.0 bp` / `−9.4 bp`.
   - **`BULL` (long regime):** Opposite of symmetric. Longing after a **Big Rise (`>+1.5σ`)** is *far* stronger (`+87.3 bp` over 24h, **`+173.3 bp`** over 48h) than longing after a **Big Fall (`<-1.5σ`)** (`+10.3 bp` / `+12.6 bp`, and `−61.1 bp` in `recent`).
2. **All `13 / 13` pure pullback-with-regime rules lost money at `base` (5 bp)** (best was `pb_ret24_15_h24_dboth` at `−0.94%` CAGR; unfiltered `pb_z24_15_none` lost `−31.09%`/yr, `−19.32%` even at `0 bp`). Even at `0 bp`, the best pullback rule made only `+2.85%` CAGR because capping winners at mean-reversion (`z=0` / `HH12`) while staying exposed to regime flips flips skew against you.
3. **The "don't chase big moves" filter *did* improve `Don(24/12h)` monotonically:** skipping entries when trailing 24h move `|z24| > 2.5 → 2.0 → 1.5` monotonically cut worst DD from `−15.79% → −15.28% → −14.71% → −13.44%` while holding CAGR at `~10.8%`. **`don_nochase_15_dboth`** reached **`+10.86%` CAGR, `−13.44%` DD, Calmar `0.81`** (new best `v10` `1h` Donchian Calmar, up from `0.69`), with fewer fills (`5,321` vs `5,490`) and higher break-even fee (`16.58 bp`).
4. **Biggest benchmark takeaway — `always_dboth_frz` beat every `1h` Donchian variant:** simply holding `+1` in `BULL`, `−1` in `BEAR`, and `0` in `MIXED` (with `v10` frozen sizing, no `1h` Donchian entry/exit) earned **`+20.92%` CAGR** (`+32.84% / +18.90% / +30.86%`), `−22.13%` DD, **Calmar `0.95`**, only `3,244` fills, **`85.94 bp` break-even fee**, and **`+19.94%`** at 5m/10bp. Most of the `1h` Donchian's profit came from the daily `SMA16/32` regime itself; the `1h` timer mainly reduced time-in-market at the cost of extra turnover.

## Part A: Forward returns (bp) by `(regime, trailing 24h z-score)`

`raw12/24/48` are plain forward price returns (bp). `aln24` is regime-aligned (`+ret` in `BULL`, `−ret` in `BEAR`, so positive = with regime).

| Regime | Trailing 24h z-score | Obs (`n`) | `raw12` | `raw24` | `raw48` | `aln24` (all) | `older` | `middle` | `recent` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `BEAR` | `1_BigFall (<-1.5)` | 6,094 | +1.7 | −5.0 | +9.4 | +5.0 | +31.8 | −58.5 | +30.0 |
| `BEAR` | `2_Fall (-1.5..-0.5)` | 18,316 | −6.2 | −11.7 | −15.2 | +11.7 | −35.3 | +15.9 | +63.2 |
| `BEAR` | `3_Flat (-0.5..+0.5)` | 39,759 | +2.1 | +1.7 | −9.9 | −1.7 | −26.9 | +10.2 | +27.3 |
| `BEAR` | `4_Rise (+0.5..+1.5)` | 15,576 | −7.4 | −5.5 | +1.2 | +5.5 | −7.1 | +11.5 | +19.9 |
| `BEAR` | `5_BigRise (>+1.5)` | 3,705 | −4.4 | −24.9 | −45.4 | **+24.9** | −42.4 | +101.5 | +44.6 |
| `BULL` | `1_BigFall (<-1.5)` | 2,803 | +16.2 | +10.3 | +12.6 | +10.3 | +41.2 | +17.2 | −61.1 |
| `BULL` | `2_Fall (-1.5..-0.5)` | 15,255 | +15.8 | +29.2 | +40.8 | +29.2 | +44.7 | −0.2 | +19.3 |
| `BULL` | `3_Flat (-0.5..+0.5)` | 34,716 | +2.3 | +9.8 | +29.7 | +9.8 | +28.7 | −21.2 | −13.8 |
| `BULL` | `4_Rise (+0.5..+1.5)` | 16,118 | +17.2 | +34.7 | +76.5 | +34.7 | +47.0 | +51.2 | −16.8 |
| `BULL` | `5_BigRise (>+1.5)` | 6,527 | +44.7 | +87.3 | +173.3 | **+87.3** | +85.1 | +161.1 | −7.0 |

## Part B: Strict `trim.so` results (20 rules × 4 cost cases × 3 windows = 240 accounts)

| Rule | Older | Middle | Recent | Base CAGR | Worst DD | Calmar | Lose mo | Worst mo | Fills | BE bp | 0 bp | Delay (5m) | Joint (5m/10bp) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `always_dboth_frz` | +32.84% | +18.90% | +30.86% | **+20.92%** | −22.13% | **0.95** | 22 | −6.65% | 3,244 | 85.94 | +22.42% | +21.40% | +19.94% |
| `don_nochase_15_dboth` | +9.53% | +14.46% | +18.29% | +10.86% | **−13.44%** | **0.81** | 18 | −4.11% | 5,321 | 16.58 | +16.36% | +11.88% | +6.72% |
| `don_nochase_20_dboth` | +6.80% | +17.19% | +18.13% | +10.77% | −14.71% | 0.73 | 18 | −4.16% | 5,493 | 16.36 | +16.60% | +12.15% | +6.92% |
| `don_nochase_25_dboth` | +6.10% | +17.88% | +18.34% | +10.80% | −15.28% | 0.71 | 18 | −4.17% | 5,480 | 16.40 | +16.49% | +12.15% | +6.78% |
| `don_dboth_frz` | +6.09% | +17.97% | +18.34% | +10.82% | −15.79% | 0.69 | 18 | −4.61% | 5,490 | 16.41 | +16.48% | +12.02% | +6.77% |
| `don_dMA32g_frz` | +7.66% | +11.21% | +25.56% | +11.26% | −18.34% | 0.61 | 21 | −5.65% | 6,600 | 14.87 | +18.20% | +12.68% | +5.88% |
| `pb_blend_don_50_50` | −2.09% | +6.95% | +1.93% | +1.72% | −10.52% | 0.16 | 24 | −4.97% | 9,312 | 7.10 | +6.30% | +2.14% | −2.11% |
| `pb_ret24_15_h48_dboth` | −8.03% | +0.47% | +3.56% | −1.14% | −11.42% | −0.10 | 25 | −4.78% | 1,829 | 1.66 | +0.40% | −0.84% | −2.39% |
| `pb_ret24_15_h24_dboth` | −2.35% | +0.45% | −1.67% | −0.94% | −8.21% | −0.11 | 23 | −3.95% | 1,889 | 2.26 | +0.72% | −0.88% | −2.51% |
| `pb_don_24_24_dboth` | +4.06% | −6.77% | −3.48% | −1.71% | −13.39% | −0.13 | 22 | −5.73% | 4,148 | 2.78 | +1.93% | −2.21% | −5.90% |
| `pb_don_24_12_dMA32g` | +1.83% | −0.99% | −11.61% | −2.97% | −21.24% | −0.14 | 23 | −8.20% | 6,500 | 2.63 | +2.85% | −3.62% | −9.08% |
| `pb_don_24_12_dboth` | +1.32% | −3.81% | −6.81% | −2.49% | −14.93% | −0.17 | 21 | −5.00% | 4,976 | 2.30 | +1.98% | −2.71% | −7.32% |
| `pb_z24_15_00_dboth_rsize` | +0.80% | −0.78% | −7.46% | −2.00% | −11.53% | −0.17 | 24 | −2.30% | 6,279 | 2.24 | +1.57% | −2.10% | −5.47% |
| `pb_z24_20_00_dboth` | −0.74% | −4.65% | −10.35% | −4.21% | −16.13% | −0.26 | 29 | −4.37% | 5,209 | 0.69 | +0.72% | −4.61% | −9.15% |
| `pb_z48_15_00_dboth` | −11.50% | −4.08% | −3.11% | −4.99% | −15.61% | −0.32 | 28 | −4.96% | 4,131 | −1.55 | −1.25% | −5.27% | −8.85% |
| `pb_don_12_12_dboth` | −19.24% | −5.02% | −6.50% | −8.33% | −24.13% | −0.35 | 30 | −6.98% | 6,807 | −1.87 | −2.02% | −9.03% | −13.93% |
| `pb_z24_15_10_dboth` | −13.97% | −4.01% | −7.09% | −6.70% | −18.18% | −0.37 | 26 | −6.45% | 5,846 | −1.45 | −1.35% | −6.75% | −11.71% |
| `pb_z24_15_00_dboth` | −12.57% | −4.57% | −12.49% | −7.90% | −18.95% | −0.42 | 32 | −6.63% | 7,020 | −1.20 | −1.31% | −8.07% | −14.03% |
| `pb_z24_10_00_dboth` | −20.88% | −4.59% | −14.13% | −10.72% | −23.34% | −0.46 | 31 | −7.44% | 9,132 | −1.52 | −2.36% | −11.43% | −18.51% |
| `pb_z24_15_none` | −44.38% | −27.68% | −40.11% | −31.09% | −45.71% | −0.68 | 34 | −19.47% | 16,794 | −6.02 | −19.32% | −32.85% | −42.11% |

## Verification

- All 6 perpetual 5-minute tapes matched daily SHA-256 digests against `swing-macd-slices/sources.csv`.
- Truncation causality verified on `BTC` `pb_z24_15_00` and `pb_don_24_12` at index `14,503`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`, including midpoint truncation causality): **60 audited `base` accounts**, **40,176,000 minutes**, **121,500 fills**, max equity error **`1.04e-09` USDT**, **0** invalid entry exposure bounds. `0 / 80` passed 100%/mo doubling; `6 / 20` positive in all 3 windows at `base`.
