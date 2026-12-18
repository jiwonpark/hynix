# 5× Leverage Feasibility & Unified Replay + Distribution (`swing-5x-unified-2026-12-18`)

**Benchmark (ex-post ceiling):** 6-coin average `ZigZag(2%)` `1×` compounded log-growth at `5 bp/side`: `older = 38.957`, `middle = 22.024`, `recent = 15.955`, **`total = 76.936`**.
**Offline research only; all 3 windows are in-sample.**

- **Unified Interactive Replay + Win/Loss Distribution:** [replay.html](replay.html) — combines the **original 3-pane replay chart** (`ETH` `1h` candles, dashed `ZigZag(2%)` oracle, `▲`/`▼`/`◆` direction-change markers, alignment strips, ETH weight bars, exact `trim.so` 6-coin equity curve, zoom/pan/hover with live gross `×`) directly with the **Win/Loss Distribution histograms** (`Daily / Weekly / Monthly / Per-Coin Legs`), **3-window Equity & Underwater Drawdown**, **worst drawdown episodes**, and the **full 20-rule `5×` feasibility table**.
- **Files:** [plan.md](plan.md) · [s5x_run.py](s5x_run.py) · [build_replay.py](build_replay.py) · [summary.csv.gz](summary.csv.gz) · [accounts.csv.gz](accounts.csv.gz) · [audit.csv.gz](audit.csv.gz).

## Key findings (`60` audited `base` accounts at `lev = 5`, `40.2M` mins, `565,541` fills, `max_err = 1.68e-09` USDT, `0` liquidations, `0` invalid, `0` forced trims, `20/20` all-3-pos)

### 1. Why `5×` Is Feasible (and Where the Margin Line Actually Sits)
- `vt65` strategies spend **95% of their time under `2.2×` gross** (`avgGross = 0.54×–0.89×`, `p95Gross = 1.30×–2.16×`), only briefly spiking to `3.0×–4.7×` during peak-conviction, low-vol breakouts.
- **Strict `< 5.0×` realized intraminute drift (`grossMax < 5.0×`):** `vt65_025x` through `vt65_125x_cap45`, `vt65_gsoft_100_cap45`, `tri_c_vt65_cap45`, `vt80_cap45`, and `vt_coin_65/100` all stay strictly below `5.0×` even during intraminute mark-to-market drift between `4h` rebalances.
- **Grazes `5.0×` drift (`grossMax = 5.01×–5.14×`):** `vt65_150x_cap45/48`, `vt65_200x_cap45/48`, `vt100/120_cap45`, `tri_c_vt100_cap45`, and `vt65_gsoft_150_cap45` stay below `4.57×` at entry (`peakBound`) with `0` liquidations and `0` forced trims in `trim.so`, but intraminute drift briefly exceeds `5.0×` — treat those as **too tight for a live `5×` account without extra margin buffer**.
- **Per-coin vs average vol-targeting:** `vt_coin_65_cap45` (`Calmar 4.56`) matches `vt65_100x` (`Calmar 4.60`), so the simpler 6-coin average vol-target is preferred.

### 2. Recommended `5×` Tiers (`base` 1m / 5 bp)

| Tier / Rule | Avg / p95 / Peak Gross | 5× Margin | Recent Cap % | Older / Middle / Recent | CAGR | Worst DD | Calmar | Ulcer | Max UW (d) | BE bp | Joint (5m/10bp) |
|---|---:|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| **Ultra-low DD** · `vt65_025x` | `0.18 / 0.43 / 0.96×` | Strict `< 5×` | 1.99% | `+49.0 / +12.0 / +37.3%` | +24.23% | **−7.45%** | 3.25 | 2.08 | 199 | 81.2 | +21.77% |
| **Low-DD** · `vt65_050x` | `0.36 / 0.86 / 2.01×` | Strict `< 5×` | 4.25% | `+115.5 / +23.2 / +97.0%` | +54.19% | **−15.01%** | 3.61 | 4.44 | 203 | 67.6 | +48.85% |
| **Conservative** · `vt65_075x` | `0.54 / 1.30 / 3.02×` | Strict `< 5×` | 6.51% | `+211.0 / +31.1 / +182.5%` | +89.54% | −21.88% | 4.09 | 6.76 | 219 | 64.1 | +78.64% |
| **Gold Standard** · **`vt65_100x`** | `0.72 / 1.73 / 4.07×` | Strict `< 5×` | 8.35% | `+343.4 / +46.9 / +279.3%` | **+131.42%** | **−28.58%** | **4.60** | 9.06 | 224 | 61.4 | +113.29% |
| **Soft-Ramp** · `vt65_gsoft_100_cap45` | `0.58 / 1.73 / 4.06×` | Strict `< 5×` | 8.61% | `+356.5 / +25.6 / +294.9%` | +126.23% | **−25.93%** | **4.87** | **8.10** | **194** | 67.3 | +110.08% |
| **3-Engine** · `tri_c_vt65_cap45` | `0.72 / 1.92 / 4.64×` | Strict `< 5×` | 9.09% | `+399.2 / +53.5 / +326.3%` | +148.99% | −31.38% | 4.75 | 9.49 | 224 | 63.8 | +127.72% |
| **Max Strict `< 5×`** · **`vt65_125x_cap45`** | `0.89 / 2.16 / 4.67×` | Strict `< 5×` | **10.15%** | `+504.8 / +55.2 / +404.9%` | **+174.44%** | −34.78% | **5.02** | 11.47 | 219 | 58.9 | +146.72% |
| *Tight (drift > 5×)* · `vt65_150x_cap45` | `1.07 / 2.59 / 5.01×` | Grazes `5×` | 11.96% | `+688.1 / +67.7 / +573.9%` | +223.72% | −40.33% | 5.55 | 13.72 | 224 | 57.4 | +185.05% |
| *Extreme (drift > 5×)* · `vt65_200x_cap48` | `1.42 / 3.46 / 5.14×` | Grazes `5×` | 15.18% | `+937.4 / +94.5 / +1026.2%` | +313.57% | −50.77% | 6.18 | 18.59 | 266 | 56.8 | +248.19% |

*(Full 20-rule table in [summary.csv.gz](summary.csv.gz). Note on Calmar: geometric CAGR compounds super-linearly with leverage while DD is bounded at `−100%`, so raw Calmar naturally rises with leverage — choose your tier by worst DD & margin headroom, not Calmar alone. All 3 windows remain in-sample.)*
