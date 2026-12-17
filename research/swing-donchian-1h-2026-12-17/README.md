# `swing-donchian-1h` — Strict Minute-Level Audit of Intraday 1h Donchian + Daily Regime

**Status on 17 December 2026 — 0 / 132 passed the 100%/month doubling target. However, 13 / 22 pre-registered rules finished positive across all three full histories at strict `base` cost (1m lag, 5 bp/side, taker VWAP, signed funding, 25% side-volume cap, simultaneous intraminute adverse DD) — and 1 / 22 (`don_24_12_dMA32g_v10`) stayed positive across all three windows even at 5m delay + 10 bp/side double fees.**

**Fixed, deterministic rules only (no RL, no NNs, no ML/ridge, no optimization on returns).** All histories (`older` 700d, `middle` 335d, `recent` 360d) are **in-sample** (previously studied in prior research) and **do not constitute independent out-of-sample validation**. No live credentials, config, deployment, or orders are involved.

[Pre-registered plan](plan.md) · [Summary (132 runs)](summary.csv.gz) · [All 396 accounts](accounts.csv.gz) · [All 11,748 periods](periods.csv.gz) · [Minute-level audits](audit.csv.gz) · [Coin legs](legs.csv.gz)

---

## 1. Headline results (strict `trim.so`, `base`: 1m lag, 5 bp/side, 25% side share)

Compare against prior studies on the exact same `trim.so` harness:
* `swing-relative-hours`: **0 / 46** positive all 3 windows
* `swing-macd-dh`: **0 / 18** positive all 3 windows
* `swing-macd-regime`: **1 / 30** positive all 3 windows (and it lost on 3/6 coins and failed 10 bp stress)
* **`swing-donchian-1h`: `13 / 22` positive all 3 windows** (`0 / 3` unfiltered `none` controls passed; **13 / 19** daily-regime-filtered rules passed!)

| Rule | Older | Middle | Recent | ~CAGR | Worst DD | Calmar | Lose mo | Worst mo |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`don_24_12_dboth_v10`** *(hard `c>SMA32` & `SMA16>SMA32`)* | **+5.93%** | **+18.04%** | **+14.70%** | **+9.89%** | **−15.13%** | **0.65** | **19** | **−4.57%** |
| **`don_24_12_dMA32g_v10`** *(entry-gate `c>SMA32` only)* | **+10.30%** | **+12.69%** | **+17.25%** | **+10.36%** | **−16.95%** | **0.61** | **19** | **−5.64%** |
| **`don_24_12_dMA32_v05_frz`** *(5% vol, frozen wt)* | **+3.13%** | **+5.95%** | **+11.23%** | +5.24% | **−10.25%** | 0.51 | 20 | **−2.47%** |
| `don_24_12_dMA32_v10_frz` *(10% vol, frozen wt)* | +6.12% | +9.93% | +25.33% | +10.45% | −20.60% | 0.51 | 22 | −5.51% |
| `don_24_12_dMA32_v10` *(hard `c>SMA32`)* | +8.50% | +11.51% | +16.42% | +9.38% | −19.20% | 0.49 | 22 | −5.55% |
| `don_c_24_12_dMA32_v10_frz` *(1h-close-only control)* | +6.93% | +13.97% | +15.48% | +9.35% | −20.82% | 0.45 | 19 | −6.45% |
| `don_ens_dMA32g_v10` *(3-speed blend `12/24/48h`)* | +4.54% | +12.74% | +11.73% | +7.47% | −18.69% | 0.40 | 21 | −5.57% |
| `don_48_24_dMA32_v10` | +5.15% | +16.95% | +12.59% | +8.89% | −26.60% | 0.33 | 24 | −7.36% |
| *`don_12_6_dMA32_v10`* *(too fast for 5 bp)* | −4.71% | +7.66% | +7.56% | +2.61% | −19.61% | 0.13 | 23 | −7.74% |
| *`don_24_12_none_v10`* *(unfiltered control)* | −16.57% | +5.65% | +8.08% | −1.26% | −29.91% | −0.04 | 21 | −9.13% |

---

## 2. Cost stress & 5-minute delay improvement

Waiting **5 minutes** after the `HH:00` candle close (`delay`) actually **improved** both return and drawdown across all top rules (avoiding top-of-hour breakout taker spikes):

| Rule | `noCommission` (1m/0bp) | `base` (1m/5bp) | `delay` (5m/5bp) | `fee` (1m/10bp) | `joint` (5m/10bp) |
|---|---|---|---|---|---|
| **`don_24_12_dboth_v10`** | **+15.41%** CAGR · −12.32% DD (Cal **1.25**) | +9.89% · −15.13% (0.65) | **+11.46%** · **−13.91%** (**0.82**, 16L) | +4.89% · −17.45% | +6.11% · −16.23% |
| **`don_24_12_dMA32g_v10`** | **+16.48%** CAGR · −13.99% DD (Cal **1.18**) | +10.36% · −16.95% (0.61) | **+11.77%** · **−16.01%** (**0.74**, 19L) | +4.16% · −19.91% | **+5.46%** · −18.83% *(all 3 pos!)* |
| **`don_24_12_dMA32_v05_frz`** | +8.18% CAGR · −8.60% DD (Cal 0.95) | +5.24% · −10.25% (0.51) | +5.82% · −9.68% (0.60) | +2.31% · −11.82% | +2.98% · −11.25% |

*(On `don_24_12_dMA32g_v10`, `joint` returned `+1.25% / +7.24% / +12.83%`. On `don_24_12_dboth_v10`, `delay` returned `+10.07% / +17.29% / +17.26%`, only 16 losing months out of 43.)*

---

## 3. Broad-coin diversification & low leverage

Both `don_24_12_dMA32g_v10` and `don_24_12_dMA32_v05_frz` were **profitable on all 6 of 6 coins** (pooled net USDT across the 3 independent windows, `base` cost):

| Rule | BTC | ETH | SOL | XRP | BNB | DOGE | Peak gross | Mins > 5× |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`don_24_12_dMA32g_v10`** | **+76.6** | **+45.8** | **+87.3** | **+5.4** | **+90.9** | **+96.3** | **1.05×** | **0** |
| **`don_24_12_dMA32_v05_frz`** | **+25.7** | **+43.1** | **+46.6** | **+1.0** | **+39.6** | **+47.1** | **0.52×** | **0** |
| **`don_24_12_dboth_v10`** | +51.1 | +39.2 | +123.0 | −15.1 | +98.4 | +90.0 | **0.94×** | **0** |

Funding drag was small (`−11.86 / −4.42 / −4.47` USDT across the 3 windows on `dMA32g_v10`). Fees accounted for `~35%` of gross price PnL (`229.27` USDT fees vs `652.41` USDT gross price PnL on `dMA32g_v10`).

---

## 4. Verification & caveats

* Daily SHA-256 perpetual digests verified for all 6 coins against `swing-macd-slices/sources.csv`.
* Truncation causality verified bit-identically at index `14503`; daily regime lookups asserted `dt <= bt` (strictly completed daily closes).
* All **132** `base` and `joint` accounts reconstructed minute-by-minute via `reconcile_trim.verify`: **88,387,200** minutes, **571,821** fills, max equity error **`2.94e-10` USDT**, **0** invalid entry bounds.
* *Plan note:* block-22 capacity bounds were omitted because every `v10`/`v05` rule targets `~5–10%` CAGR (far below the 100%/month doubling contract) with peak gross `≤ 1.05×`.
* *Key limitation:* **in-sample** — all 3 windows were used in prior research (including `dMA32` selection). Freeze `don_24_12_dMA32g_v10` / `don_24_12_dboth_v10` and evaluate on **untouched post-2026-12-14 forward data** before any live consideration.
