# Take Profit After Big Candle (`swing-tp-bigcandle-2026-12-18`)

Strict minute-level `trim.so` study testing whether exiting (or trimming 50%) right after an unusually large favorable `1h` or `4h` candle improves risk-adjusted performance. **Offline research only; all 3 windows are in-sample.**

- **Interactive replay:** [replay.html](replay.html) (gold `★` TP exit markers, amber `×` skipped-chase markers, live `1h`/`4h` candle z-score pane, `rsize` option, Part A diagnostic table, 43-month heatmap, and 20-rule audited table).
- **Files:** [plan.md](plan.md) · [stp_run.py](stp_run.py) · [build_replay.py](build_replay.py) · [diagnostic.csv](diagnostic.csv) · [summary.csv.gz](summary.csv.gz).

## Key conclusions

1. **Part A diagnostic confirms short-term `BEAR` bounce, but `BULL` continues:**
   - In **`BEAR`**, after a huge favorable `1h` drop (`≥ 3.0σ`, `n = 850`), price **reverses at every horizon** (`−5.9 bp` at `1h`, `−11.2 bp` at `12h`, `−15.4 bp` at `24h`, `−17.9 bp` at `48h`).
   - In **`BULL`**, after a huge favorable `1h` rally (`≥ 3.0σ`, `n = 736`), price dips briefly (`−7.4 bp` at `1h`, `−3.1 bp` at `4h`) and then **continues strongly** (`+34.7 bp` at `12h`, `+58.8 bp` at `24h`, **`+135.4 bp`** at `48h`).
2. **Every single TP rule (`15 / 15`) reduced CAGR and Calmar — and tighter TP was monotonically worse:**
   - On `don_nc15_dboth`: no TP **`+10.86%` (`Calmar 0.80`)** → `4.0σ` `+6.84%` (`0.67`) → `3.0σ` `+3.05%` (`0.27`) → `2.5σ` `+0.26%` (`0.02`) → `2.0σ` `−0.03%` (`0.00`).
   - Same holds at `0 bp` (`+16.35%` → `+8.34%` at `3.0σ`), for `4h` TP (`+4.60%` → `−2.34%`), partial 50% TP (`+5.94%` at `3.0σ`), `BEAR`-only TP (`+7.09%` at `3.0σ` — the best TP variant, trimming losing months from `18 → 17`), and `always_dboth` + TP (`+20.92%` → `+6.23%` at `3.0σ` 12h cooldown).
   - *Why:* Trend-following returns are fat-tailed; the first big candle is frequently the start of a multi-day move, so taking profit cuts off the right tail while keeping the small losing whipsaws.
3. **New best fixed-rule `1h` Donchian (`don_nc15_rsize`):**
   - Combining anti-chasing (`|z24| ≤ 1.5`) + asymmetric tail-risk sizing (`rsize`) without TP reached **`+6.93%` CAGR** (**`+9.35% / +7.23% / +10.16%`**), **`−7.84%` worst DD** (more than halved vs `−15.84%` baseline), **Calmar `0.88`** (up from `0.68`), worst month **`−2.00%`**, `4,641` fills, **`18.53 bp` break-even fee**, peak gross `0.46×`.
   - `don_nc15_tp1h_30_rsize` achieved the lowest raw DD (`−6.11%`, worst month `−1.89%`), at the cost of lower CAGR (`+3.86%`, Calmar `0.63`).
   - `always_dboth_rsize` achieved **`+13.43%` CAGR**, `−15.53%` DD, **Calmar `0.86`**, only `1,847` fills, **`117.20 bp` break-even fee**, `+13.18%` at 5m/10bp.

## Part A: Forward aligned returns (bp) after a `1h` candle (`+` = continuation, `−` = reversal)

| Regime | Favorable `1h` candle size | `n` | `1h` | `4h` | `12h` | `24h` | `48h` | `older` (24h) | `middle` (24h) | `recent` (24h) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `BEAR` | Adverse (`<-1.5σ`) | 4,057 | −3.1 | −7.0 | −7.7 | +9.7 | +13.3 | −25.0 | +29.3 | +37.6 |
| `BEAR` | Normal (`-1.5..+1.5σ`) | 75,144 | +0.3 | +0.8 | +2.5 | +3.9 | +8.3 | −21.3 | +10.1 | +35.1 |
| `BEAR` | BigFav (`1.5..2.0σ`) | 1,939 | +0.7 | −2.5 | −7.7 | +9.8 | +26.0 | −28.7 | +4.4 | +62.3 |
| `BEAR` | BigFav (`2.0..2.5σ`) | 949 | +2.8 | +14.8 | +12.1 | +4.3 | +25.1 | −33.3 | −0.2 | +61.1 |
| `BEAR` | BigFav (`2.5..3.0σ`) | 511 | +5.1 | +20.9 | +15.7 | +24.6 | +52.2 | −45.7 | +35.2 | +92.1 |
| `BEAR` | **HugeFav (`≥3.0σ`)** | 850 | **−5.9** | **−3.4** | **−11.2** | **−15.4** | **−17.9** | −22.7 | +18.2 | −30.6 |
| `BULL` | Adverse (`<-1.5σ`) | 3,883 | +5.2 | +16.2 | +30.2 | +54.1 | +83.6 | +78.9 | +44.0 | −6.7 |
| `BULL` | Normal (`-1.5..+1.5σ`) | 67,654 | +1.0 | +3.5 | +10.1 | +22.0 | +48.8 | +37.0 | +14.4 | −9.7 |
| `BULL` | BigFav (`1.5..2.0σ`) | 1,855 | +1.1 | +11.9 | +36.8 | +67.9 | +100.6 | +77.8 | +83.5 | +18.9 |
| `BULL` | BigFav (`2.0..2.5σ`) | 852 | −1.6 | −5.4 | +18.2 | +31.4 | +71.3 | +36.3 | +33.2 | +14.3 |
| `BULL` | BigFav (`2.5..3.0σ`) | 439 | +1.0 | −8.3 | +51.9 | +104.8 | +182.7 | +157.9 | +59.1 | −27.8 |
| `BULL` | **HugeFav (`≥3.0σ`)** | 736 | **−7.4** | **−3.1** | **+34.7** | **+58.8** | **+135.4** | +48.6 | +142.8 | +6.3 |

## Part B: Strict `trim.so` results (20 rules × 4 cost cases × 3 windows = 240 accounts)

| Rule | Older | Middle | Recent | Base CAGR | Worst DD | Calmar | Lose mo | Worst mo | Fills | BE bp | Peak gross | 0 bp | Delay (5m) | Joint (5m/10bp) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `always_dboth_frz` | +32.84% | +18.90% | +30.86% | **+20.92%** | −22.13% | **0.95** | 22 | −6.65% | 3,244 | 85.94 | 0.90× | +22.42% | +21.40% | +19.94% |
| `don_nc15_rsize` | +9.35% | +7.23% | +10.16% | +6.93% | **−7.84%** | **0.88** | 19 | **−2.00%** | 4,641 | 18.53 | 0.46× | +9.66% | +7.40% | +4.81% |
| `always_dboth_rsize` | +25.71% | +7.79% | +19.46% | +13.43% | −15.53% | 0.86 | 22 | −4.92% | 1,847 | 117.20 | 0.71× | +14.10% | +13.74% | +13.18% |
| `don_nc15_dboth` | +9.54% | +14.46% | +18.29% | +10.86% | −13.50% | 0.80 | 18 | −4.11% | 5,324 | 16.59 | 1.00× | +16.35% | +11.85% | +6.59% |
| `don_dboth_frz` | +6.16% | +17.97% | +18.34% | +10.84% | −15.84% | 0.68 | 18 | −4.61% | 5,495 | 16.43 | 1.02× | +16.47% | +12.02% | +6.75% |
| `don_nc15_tp1h_40` | +4.38% | +10.43% | +11.73% | +6.84% | −10.28% | 0.67 | 18 | −4.29% | 5,168 | 12.18 | 0.84× | +12.23% | +7.67% | +2.80% |
| `don_nc15_tp1h_30_rsize` | +2.96% | +3.52% | +8.43% | +3.86% | **−6.11%** | 0.63 | 18 | **−1.89%** | 4,718 | 12.11 | 0.42× | +6.83% | +4.30% | +1.53% |
| `don_nc15_tpbear_30` | +4.28% | +12.64% | +10.63% | +7.09% | −12.71% | 0.56 | **17** | −4.18% | 5,250 | 12.47 | 0.85× | +12.40% | +7.57% | +2.48% |
| `don_nc15_half1h_30` | +0.54% | +11.87% | +10.83% | +5.94% | −11.99% | 0.50 | **17** | −3.74% | 5,448 | 11.61 | 0.81× | +10.71% | +6.62% | +1.78% |
| `don_nc15_tpbear_25` | +5.05% | +9.04% | +7.58% | +5.62% | −13.53% | 0.41 | **17** | −4.20% | 5,295 | 10.84 | 0.84× | +10.68% | +6.06% | +0.83% |
| `don_nc15_tp4h_30` | −1.97% | +10.47% | +9.67% | +4.60% | −11.52% | 0.40 | **17** | −4.23% | 5,213 | 9.85 | 0.84× | +9.77% | +5.16% | −0.06% |
| `always_tp1h_30_cd12` | −2.58% | +7.59% | +20.17% | +6.23% | −16.18% | 0.38 | 22 | −5.68% | 4,294 | 14.90 | 0.90× | +10.15% | +6.32% | +2.52% |
| `don_nc15_half1h_25` | −0.28% | +9.22% | +8.72% | +4.52% | −12.21% | 0.37 | **17** | −3.57% | 5,512 | 10.06 | 0.85× | +9.21% | +5.24% | +0.31% |
| `always_tp1h_30_cd24` | +0.25% | +6.15% | +15.71% | +5.60% | −15.72% | 0.36 | 22 | −5.48% | 3,761 | 14.79 | 0.91× | +8.38% | +5.55% | +2.46% |
| `don_nc15_tp1h_30` | −2.74% | +7.06% | +7.74% | +3.05% | −11.35% | 0.27 | 20 | −4.07% | 5,230 | 8.22 | 0.84× | +8.34% | +3.63% | −1.45% |
| `always_tp1h_25_cd24` | −3.67% | +2.31% | +11.19% | +2.42% | −15.01% | 0.16 | 21 | −5.83% | 4,498 | 8.48 | 0.91× | +6.01% | +2.13% | −1.72% |
| `don_nc15_tp4h_25` | −7.35% | +2.35% | +8.08% | +0.65% | −12.07% | 0.05 | 21 | −4.67% | 5,341 | 5.82 | 0.84× | +6.26% | +1.44% | −3.45% |
| `don_nc15_tp1h_25` | −5.62% | +2.14% | +4.78% | +0.26% | −11.66% | 0.02 | 21 | −3.91% | 5,399 | 5.34 | 0.84× | +5.83% | +0.76% | −4.31% |
| `don_nc15_tp1h_20` | −3.54% | −0.89% | +4.47% | −0.03% | −9.47% | −0.00 | 21 | −3.78% | 5,705 | 5.01 | 0.83× | +5.80% | +0.37% | −4.77% |
| `don_nc15_tp4h_20` | −12.55% | +0.68% | +3.76% | −2.34% | −15.11% | −0.15 | 23 | −4.69% | 5,656 | 2.95 | 0.84× | +3.11% | −1.67% | −6.56% |

## Verification

- All 6 perpetual 5-minute tapes matched daily SHA-256 digests against `swing-macd-slices/sources.csv`.
- Truncation causality verified on `BTC` `don_nc15_tp1h_25` and `always_tp1h_30_cd24` at index `14,503`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`, including midpoint truncation causality): **60 audited `base` accounts**, **40,176,000 minutes**, **97,039 fills**, max equity error **`1.04e-09` USDT**, **0** invalid entry exposure bounds. `0 / 80` passed 100%/mo doubling; `11 / 20` positive in all 3 windows at `base`.
