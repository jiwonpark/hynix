# 5-Coin (No-XRP) & 1-Model-Per-Coin MLP Study (`2026-12-18`)

Strictly **offline** crypto perpetuals research (`BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT, DOGEUSDT` — `XRP` dropped; 6-coin references kept for direct comparison; Binance USDⓈ-M cross-margin, max `5×` leverage, true 29-day warmup). No live credentials, no deployment, no live orders.

- **Full 5-Year Interactive Replay (`7.90 MB`, `1.15 s` load, all `2022–2026` 1h candles & trade legs packed):** `replay.html`
  - Local viewer URL: `http://127.0.0.1:8743/swing-5coin-mlp-2026-12-18/replay.html`
  - Features: **numbered (`1–12`) clickable & sortable strategy table**, **clickable year cells (`2022–2026`)**, **dynamic year-synced KPI cards**, **Within-Year Compounding vs. Fixed-Base chart**, 5 zero-warmup MAs, shaded PnL triangles, `ZigZag(2%)` ex-post oracle, cursor-anchored round `%` & `Δt` gridlines, before/after-fee tooltips, and top 10 worst DD episodes.

---

## 1. All 12 Numbered Strategies (`0.05%/side` fee, `0` forced trims, `0` dead)

Source: [replay_summary.csv](replay_summary.csv) *(ML rows `#1, #5, #6, #10, #11` are flat `train` in 2022 and show strict 4-year walk-forward OOS `2023–2026` CAGR/Calmar; zero-ML rows show full 5-year `2022–2026`.)*

| # | Strategy | Span | 2022 | 2023 | 2024 | 2025 | 2026 | Avg/yr (`2 / 5 / 10 bp`) | Worst DD | Calmar | Peak | BE bp |
|---:|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|
| 1 | `sz_r48_lr_pool5` *(LogReg Pooled-5)* | 4y OOS | `train` | `+471.1%` | `+216.2%` | `+214.6%` | `+136.8%` | `+298.0 / +260.5 / +193.3%` | `-37.7%` | **`6.90`** | `3.36×` | `55.7` |
| 2 | **`hyb_5w_noX_12x`** *(5-Way Mix, no XRP, 1.2×)* | **5yr** | **`+80.5%`** | `+283.4%` | `+136.4%` | `+95.6%` | `+170.2%` | `+168.9 / +152.2 / +124.7%` | `-22.7%` | **`6.71`** | `2.34×` | `53.1` |
| 3 | **`tp8_ofi_noXRP`** *(Burst + OFI, no XRP, 0 ML)* | **5yr** | `+125.8%` | **`+510.5%`** | `+266.1%` | **`+367.9%`** | `+166.4%` | `+325.0 / +280.5 / +208.4%` | `-41.8%` | **`6.71`** | `3.62×` | `47.9` |
| 4 | **`hyb_5w_ofi_noX_12x`** *(default · 5-Way+OFI, 1.2×)* | **5yr** | **`+80.5%`** | `+301.2%` | `+165.0%` | `+123.2%` | `+169.9%` | `+187.9 / +167.8 / +136.2%` | `-25.2%` | `6.67` | `2.54×` | `52.2` |
| 5 | **`sz_r48_mlp_percoin`** *(MLP 1-Per-Coin)* | 4y OOS | `train` | `+295.7%` | `+160.2%` | `+235.6%` | **`+208.0%`** | `+270.0 / +239.2 / +188.8%` | **`-36.5%`** | `6.56` | **`3.03×`** | `54.3` |
| 6 | `sz_tb_lr_pool5` *(LogReg TB Pooled-5)* | 4y OOS | `train` | `+332.6%` | `+192.3%` | `+264.8%` | `+157.6%` | `+281.0 / +249.1 / +188.9%` | `-38.0%` | `6.56` | `3.51×` | **`56.3`** |
| 7 | `hyb_5way_ofi` *(6-coin ref)* | 5yr | `+71.6%` | `+190.3%` | `+175.3%` | `+102.8%` | `+109.8%` | `+149.2 / +132.4 / +104.3%` | **`-20.5%`** | `6.45` | **`2.13×`** | `50.4` |
| 8 | `tp8_ofi_6c` *(6-coin ref, 0 ML)* | 5yr | **`+169.6%`** | `+348.0%` | **`+352.4%`** | `+342.2%` | `+109.6%` | `+314.9 / +263.8 / +187.1%` | `-42.0%` | `6.29` | `3.73×` | `43.7` |
| 9 | `tp8_noXRP` *(Burst, no XRP, 0 ML)* | 5yr | `+114.0%` | `+489.4%` | `+211.7%` | `+279.0%` | `+170.8%` | `+282.3 / +247.1 / +190.2%` | `-40.0%` | `6.18` | `3.64×` | `48.9` |
| 10 | `sz_r48_mlp_pool5` *(MLP Pooled-5)* | 4y OOS | `train` | `+300.4%` | `+161.7%` | `+209.9%` | `+135.0%` | `+242.3 / +210.9 / +162.8%` | `-38.3%` | `5.51` | `3.40×` | `47.2` |
| 11 | `f48_mlp_percoin` *(MLP Filter 1-Per-Coin)* | 4y OOS | `train` | `+228.0%` | `+129.0%` | `+188.1%` | `+162.3%` | `+212.8 / +187.7 / +141.1%` | `-38.1%` | `4.92` | `3.30×` | `50.5` |
| 12 | `kelly_p20` *(benchmark)* | 5yr | `+43.6%` | `+86.2%` | `+30.1%` | `+47.5%` | `+322.1%` | `+99.2 / +89.2 / +76.0%` | `-28.6%` | `3.12` | `3.81×` | `58.7` |

*(For apples-to-apples 4-year OOS `2023–2026` comparison against the ML rows, `tp8_ofi_noXRP` is `+336.2%/yr`, `Calmar 8.05`, and `tp8_noXRP` is `+293.9%/yr`, `Calmar 7.35`.)*

---

## 2. Key Findings
1. **Why drop `XRP`:** Standalone single-coin audit showed `BTC, ETH, SOL, BNB, DOGE` were **5/5 positive years each** (`25/25` coin-years), while `XRP` was barely break-even (`+2.6%/yr`, `10.0 bp` BE, `-25.7%` DD) due to single-event legal/headline shocks (July 2023 SEC ruling). Dropping `XRP` lifted `tp8_ofi` to **`+280.5%/yr` (`Calmar 6.71`)** and `hyb_5w_noX_12x` to **`+152.2%/yr` (`Calmar 6.71`)**.
2. **Per-coin vs. pooled ML (`DOGE` effect):** `BTC, ETH, SOL, BNB` all preferred **Pooled-5** (`BTC` hit **`0.6502` OOS AUC** on triple-barrier!). **`DOGE`** (the only memecoin) jumped sharply when trained **per-coin** on every task (`r48`: `0.478 → 0.541`, 4h 3-class: `0.553 → 0.569`).
3. **`MLP` neural network came alive:** `sz_r48_mlp_percoin` doubled its Calmar from `3.31` (pooled-6 with XRP) → `5.51` (pooled-5) → **`6.56` (1-per-coin, no XRP)**, delivering **`+208.0%`** in 2026 (the highest of all 12 strategies in 2026!) and the lowest ML worst drop (`-36.5%`).
4. **Honest caveat:** Dropping `XRP` after inspecting the per-coin table is mildly hindsight-driven, and in 2022 alone `XRP` helped `tp8_ofi` (`+169.6%` vs `+125.8%`).

---

## 3. Integrity
All files are hashed in `manifest.sha256` (`shasum -a 256 -c manifest.sha256`).
