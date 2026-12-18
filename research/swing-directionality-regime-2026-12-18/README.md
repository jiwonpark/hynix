# Hyperion Directionality Regime Study (`2026-12-18`)

Strictly **offline** crypto perpetuals research (`BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, BNBUSDT, DOGEUSDT`, Binance USDⓈ-M cross-margin, max `5×` leverage, true 29-day warmup, **blind 2022 OOS** `LUNA/3AC/FTX`). No live credentials, no deployment, no live orders.

- **Interactive Replay:** `replay.html` (10 strategies, full canonical template with 5 zero-warmup MAs, shaded PnL triangles, `ZigZag(2%)` ex-post oracle, cursor-anchored round `%` & `Δt` gridlines, before/after-fee tooltips, 4-window equity & underwater drawdown, clickable trade-leg table, top 10 worst drawdown episodes).
  - Local viewer URL: `http://127.0.0.1:8743/swing-directionality-regime-2026-12-18/replay.html`

---

## 1. What We Tested

1. **Hyperion Green / Red / Sideways Trend Regime** (`backend/lighter_strategy.py::classify_trend_series`):
   - `score = 0.45 * tanh(2 * slope / return_std) + 0.35 * tanh((ma7 - maW) / price_std) + 0.20 * ((P[-1] - P[0]) / sum(|ΔP|))`
   - Hysteresis state machine: enter `±0.20`, exit to `SIDEWAYS` at `±0.05`, 2-bar confirmation.
   - Tested on `1h` (`W=24, 72, 168`), `4h` (`W=24, 42`), `1d` (`W=14, 24`), strict hysteresis (`0.35/0.10`), multi-TF (`1h+4h+1d`), and **6-coin breadth**.
2. **Hyperion MACD Histogram Acceleration Regime** (`backend/lighter_strategy.py::macd_histogram_acceleration_regime_series`):
   - `hist < 0 & slope > 0 → BULL`, `hist > 0 & slope < 0 → BEAR`, else `NEUTRAL`, 2-bar confirm (`1h`, `4h`, `20/60/9`, and inverted check).
3. **Classic Trend-vs-Chop Gauges:** `ADX(14)` + `±DI`, **Choppiness Index (`CHOP 14`)**, **Kaufman Efficiency Ratio (`ER`)**.
4. **Market-Neutral Cross-Coin Directionality (`sum(w) == 0`):** Top-2 highest vs. bottom-2 lowest Hyperion `_trend_score` / signed `ER` (rebal `24h / 48h / 72h`).
5. **Gates & Size-Shrinkers on `+8%` Burst Sniper (`tp_8p_1m`):** Strict trend gate, Hyperion's exact `_macro_trend_aligned` (block counter-trend, allow `SIDEWAYS`), chop/ADX/ER/breadth size-shrinkers, and an "only trade inside chop" sanity check (`b4_onlychop_1m`).

**Protocol:**
- **Phase 1 ([dir_scan.py](dir_scan.py)):** 61 variants (+ 2 benchmarks) scanned strictly on **2023–2026** (`older`, `middle`, `recent`) at `5 bp/side` — blind 2022 untouched. Full table: [dev_scan.csv](dev_scan.csv).
- **Phase 2 ([dir_oos.py](dir_oos.py)):** 18 frozen candidates (including failed Hyperion classics for honest baseline comparison) + 6 benchmarks + 3 pre-specified blends evaluated across **all 5 years including blind 2022 OOS** at exact `0 / 2 / 5 / 10 bp/side` (`lag = 1m`, `lev = 5`, exact 1m TP for burst gates, `0` forced trims, `0` dead across all 27 rules). Full table: [oos_5yr_summary.csv](oos_5yr_summary.csv).

---

## 2. Frozen 5-Year OOS Results (`5 bp/side`, `0` forced trims, `0` dead)

| Rule | What It Is | 2022 OOS (DD) | 2023 | 2024 | 2025 | 2026 | 5-Yr Avg (0 / 2 / 5 / 10 bp) | Worst DD | Calmar | Peak | BE bp | Corr vs `tp_8p` |
|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|
| **`hyb_5way_trio`** *(default)* | `40% b30 + 30% kel + 10% mn_mom + 10% rib_mn + 10% dir_mn` | `+65.9%` (`-19.3%`) | `+185.5%` | `+155.9%` | `+92.9%` | `+118.6%` | `+150.8 / +140.9 / +126.1 / +103.4%` | **`-19.6%`** | **`6.42`** | **`2.15×`** | `52.1` | `0.91` |
| `hyb_3way_mn` | Prior #1 (`45% b30 + 35% kel + 20% mn_mom_7d`) | `+73.4%` (`-20.1%`) | `+202.8%` | `+160.1%` | `+97.8%` | `+141.0%` | `+167.0 / +155.0 / +137.7 / +111.5%` | `-22.0%` | `6.27` | `2.49×` | `48.7` | `0.92` |
| `hyb_4way_ribmn` | Prior 4-Way (`+15% rib_mn_72h`) | `+69.7%` (`-18.6%`) | `+178.4%` | `+156.9%` | `+97.6%` | `+110.1%` | `+150.5 / +140.1 / +125.4 / +102.2%` | `-20.0%` | `6.27` | `2.14×` | `49.8` | `0.91` |
| **`b4_sh_brd_1m`** | Burst `+8%` + **6-coin breadth size** (`1.15/0.80/0.40×`, `0` ML) | **`+147.7%`** (`-32.7%`) | `+355.5%` | `+262.1%` | `+264.1%` | `+139.7%` | `+311.3 / +280.3 / +238.3 / +178.5%` | `-40.5%` | **`5.89`** | `3.73×` | `42.6` | `0.99` |
| `tp_8p_1m` | Prior pure burst sniper (`+8%` 1m TP / `48h`, `0` ML) | `+145.9%` (`-31.1%`) | `+348.4%` | `+284.0%` | `+267.3%` | `+123.1%` | `+307.5 / +277.0 / +236.4 / +179.0%` | `-41.5%` | `5.70` | `3.73×` | `44.5` | `1.00` |
| `b4_sh_chop_1m` | Burst `+8%` + 4h chop-shrink (`1.15/0.80/0.40×`, `0` ML) | `+140.3%` (`-27.2%`) | `+395.1%` | `+230.3%` | `+184.6%` | `+115.0%` | `+269.0 / +244.6 / +211.7 / +164.1%` | `-39.6%` | `5.35` | `3.73×` | `45.6` | `0.98` |
| `ht_1h168_kel` | Hyperion `1h W=168` (7d) regime, opp exit, Kelly (`0` ML) | `+52.2%` (`-24.7%`) | `+111.0%` | `+143.3%` | `+47.5%` | `+98.4%` | `+103.3 / +99.0 / +91.4 / +80.3%` | `-46.1%` | `1.98` | `2.96×` | `73.8` | `0.65` |
| `ht_4h42_kel` | Hyperion `4h W=42` (7d) regime, opp exit, Kelly (`0` ML) | `+61.6%` (`-23.4%`) | `+109.5%` | `+72.9%` | `+38.2%` | `+156.9%` | `+97.6 / +93.0 / +87.6 / +78.1%` | `-44.5%` | `1.97` | `2.95×` | `73.3` | `0.60` |
| `ht_1h168_hkel` | Same as `ht_1h168_kel`, flat in `SIDEWAYS` (`0` ML) | `+75.6%` (`-32.4%`) | `+141.7%` | `+235.5%` | `+33.6%` | `+80.8%` | `+133.1 / +123.4 / +108.3 / +86.2%` | `-58.1%` | `1.86` | `2.98×` | `54.6` | `0.67` |
| `adx4_25_opp` | 4h `ADX >= 25` + `±DI`, opp exit, Kelly (`0` ML) | `+22.4%` (`-31.6%`) | `+123.6%` | `+32.0%` | `+24.9%` | `+103.1%` | `+68.5 / +64.8 / +58.3 / +50.6%` | `-33.4%` | `1.75` | `2.84×` | `48.8` | `0.61` |
| **`mn_trio_eq`** | Equal `1/3` `mn_mom_7d + rib_mn_72h + dir_mn_1d14_72` (`0` BTC bet) | `+48.0%` (`-23.4%`) | `+67.0%` | `+104.0%` | `+45.2%` | `-16.5%` | `+52.9 / +50.2 / +45.6 / +38.7%` | **`-29.9%`** | **`1.52`** | **`1.87×`** | **`54.4`** | **`0.15`** |
| `dir_mn_1d14_72` | Market-Neutral Hyperion 14d `_trend_score`, 3d rebal (`0` ML) | `+18.5%` (`-34.9%`) | `+108.6%` | `+78.7%` | `+26.1%` | `-8.8%` | `+48.7 / +45.3 / +40.1 / +33.0%` | `-36.9%` | `1.09` | `2.38×` | `51.8` | **`0.10`** |
| `b4_onlychop_1m` | Sanity check: burst **only** when `chop4 > 55` (`0` ML) | `+20.0%` (`-15.6%`) | `+7.1%` | `+16.3%` | `+69.1%` | `+101.9%` | `+46.5 / +44.0 / +40.2 / +34.1%` | `-36.4%` | `1.10` | `2.73×` | `49.1` | `0.51` |
| `ht_4h42_opp` | Hyperion `4h W=42`, plain inv-vol (no Kelly) | `+6.7%` (`-57.1%`) | `+65.6%` | `+84.2%` | `-6.0%` | `+37.0%` | `+44.8 / +40.3 / +34.6 / +26.1%` | `-57.1%` | `0.61` | `2.19×` | `33.3` | `0.46` |
| `ht_1h24_hold` | Exact Hyperion `1h W=24` (too short!) | `-28.3%` (`-66.1%`) | `-51.5%` | `-2.3%` | `-61.5%` | `+42.6%` | `+16.5 / -4.9 / -29.4 / -56.6%` | `-74.9%` | `-0.39` | `1.79×` | `2.2` | `0.37` |
| `mh_4h_kel` | Hyperion MACD hist acceleration (`4h`) | `-59.6%` (`-65.7%`) | `-54.5%` | `-57.0%` | `-57.5%` | `-16.2%` | `-47.2 / -49.9 / -52.3 / -57.1%` | `-81.7%` | `-0.64` | `5.01×` | `-22.9` | `-0.34` |
| `mh_1h_hold` | Hyperion MACD hist acceleration (`1h`) | `-86.4%` (`-87.9%`) | `-72.9%` | `-74.2%` | `-73.2%` | `-77.4%` | `-17.4 / -53.7 / -78.7 / -91.9%` | `-93.2%` | `-0.84` | `1.68×` | `-0.1` | `-0.07` |

---

## 3. Key Takeaways
1. **New #1 All-Time Overall (`hyb_5way_trio`):** `40%` No-Chase Burst + `30%` Trend + `10%` each of our 3 market-neutral engines (`mn_mom_7d`, `rib_mn_72h`, `dir_mn_1d14_72`) hits **Calmar `6.42`** (new record), **`-19.6%` worst 5-yr DD** (first full-size strategy under `-20%`!), **`2.15×` peak leverage**, **`52.1 bp` BE**, and **5/5 positive years** (`+65.9%` in blind 2022).
2. **New #1 Pure Zero-ML Standalone (`b4_sh_brd_1m`):** Scaling our `+8%` burst sniper by 6-coin Hyperion 4h trend breadth (`1.15×` when `≥4` agree, `0.80×` mixed, `0.40×` dead-even `0` net) beats `tp_8p_1m` on return (`+238.3%` vs `+236.4%`), blind 2022 (`+147.7%` vs `+145.9%`), DD (`-40.5%` vs `-41.5%`), and Calmar (`5.89` vs `5.70`) — a modest, clean `+0.19` Calmar lift.
3. **Why hard chop filters hurt:** `b4_onlychop_1m` (trading *only* when `chop4 > 55`) was **5/5 positive** (`+40.2%/yr`, `BE 49.1 bp`). Volume bursts breaking out of sideways chop are profitable — **sizing down** in low breadth helps; **turning off** hurts.
4. **Best Pure Market-Neutral (`mn_trio_eq`):** Combining our 3 orthogonal, zero-ML, dollar-neutral engines (`sum(w) == 0`) beat every single one individually on Calmar (`1.52`), worst DD (`-29.9%`), peak leverage (`1.87×`), and break-even fee (`54.4 bp`), with only `0.15` correlation to `tp_8p_1m`.
5. **What failed:** Hyperion's 24-hour window (`ht_1h24_hold`: `-29.4%/yr`, needs `7d` = `168h` / `42 × 4h` to shine!) and `macd_histogram_acceleration_regime_series` (`mh_*`: `-52%` to `-79%/yr`, `0/5` positive, negative even at `0 bp`).

---

## 4. Integrity
All files are hashed in `manifest.sha256` (`shasum -a 256 -c manifest.sha256`).
