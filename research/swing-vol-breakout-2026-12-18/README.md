# Classic Volatility Breakout Study (6 Families · Zero ML · Blind 2022 OOS)

Offline crypto perpetuals research (`BTC, ETH, SOL, XRP, BNB, DOGE`). No live credentials, no production deployment, no orders.

## Goal
Test **50 completely independent, textbook Volatility Breakout strategies** — **zero ML, zero `room_1h`, zero `baskets.risks`, zero `b4rm`** (pure OHLC + ATR/std + EMA/SMA, sparse event-only holds, `lev = 5`, true 29-day warmup, `0 / 2 / 5 / 10 bp/side`) — across 6 families:
- **A. Larry Williams Daily Range Breakout (LWB):** `O_d ± k × R_{d-1}` (`k = 0.4/0.5/0.6` & adaptive 20d noise-ratio `k`, UTC & KST opens, optional `SMA5d/10d`, `24h/48h`/overnight-trend, long+short & long-only).
- **B. TTM Squeeze & BBW Quantile Breakout:** `BB(20,2) < KC(20,1.5)` or bottom-25% `BBW` (`1h` & `4h`).
- **C. Keltner / ATR Channel Breakout:** `EMA ± m × ATR` with midline or Chandelier exit.
- **D. Opening Range Breakout (ORB):** `4h / 6h` UTC opening range, optional narrow-range filter.
- **E. Crabel NR7 / NR4 / Inside-Day Breakout:** breakout of previous day's `H/L`.
- **F. Classic Turtle Dual-Donchian:** enter on `N`-bar `H/L`, exit flat on `(N/2)`-bar opposite `H/L` (`24/12h` to `336/168h`).

## Pipeline
1. **`vb_scan.py` → `vb_scan_2023_2026.csv`**: Scanned all 50 rules on `2023–2026` (keeping `2022` strictly blind). Only **`5/50`** were positive in all 3 windows at `5 bp/side` (`0` forced, `0` dead).
2. **`vb_oos.py` → `vb_5yr_oos_summary.csv`, `audit_frozen.csv.gz`**: Froze 24 representative rules (properly risk-sized to match `tp_8p_1m`'s `~0.6–0.8×` avg gross budget, plus `room_1h` ablation, daily return correlation vs `tp_8p_1m` & `kelly_p20`, and orthogonal hybrids) and verified on **blind 2022 OOS** (`LUNA/3AC/FTX: BTC -64%, ETH -68%, SOL -94%`). **`18/24` positive in blind 2022; `15/24` positive in 5/5 years; `72/72` `2023–2026` `base` accounts audited (`max_err = 1.36e-09`, `max_inv = 0`), `0` forced, `0` dead.**
3. **`build_replay.py` → `replay.html`**: Full-element replay with **cursor-anchored dynamic round `%` & `Δt` gridlines**.

## Headline Results (`5 bp/side` taker + `base_slip` + `1m` lag, true 29d warmup, `lev = 5`)

| Rule | Family / Type | Coin Flat | Tr/yr | Avg / Peak | **2022 OOS** (DD) | 2023 | 2024 | 2025 | 2026 | 5y @2bp | **5y @5bp** | Worst DD | **5y Cal** | BE bp |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`hyb_tp8_kel50`** | `50% TP8 + 50% kelly_p20` | 0.2% | 410 | `0.70 / 3.31×` | **`+88.8%`** (`-21.9%`) | `+187.9%` | `+130.1%` | `+140.7%` | `+212.3%` | `+177.2%` | **`+156.6%`** | **`-26.8%`** | **`5.84`** | `44.4` |
| `tp_8p_1m` | Burst Sniper *(bench)* | 64.8% | 437 | `0.81 / 3.73×` | `+145.9%` (`-31.1%`) | `+348.4%` | `+284.0%` | `+267.3%` | `+123.1%` | `+277.0%` | `+236.4%` | `-41.5%` | `5.70` | `44.5` |
| `hyb_tri_burst` | `50% TP8 + 25% Kel + 25% LWB` | 0.2% | 604 | `0.65 / 2.55×` | `+87.5%` (`-23.3%`) | `+159.1%` | `+159.6%` | `+134.4%` | `+150.6%` | `+168.4%` | `+144.2%` | **`-26.4%`** | **`5.46`** | `38.5` |
| `hyb_tp8_lwb30` | Zero-ML `70% TP8 + 30% LWB` | 42.8% | 629 | `0.72 / 2.79×` | `+106.7%` (`-28.6%`) | `+197.5%` | `+232.6%` | `+172.7%` | `+112.0%` | `+199.4%` | `+169.1%` | `-34.6%` | `4.89` | `38.6` |
| `sqzq_room_48h` | BBW Squeeze + `room_1h` | 58.9% | 440 | `0.70 / 3.06×` | `+23.2%` (`-21.7%`) | `+54.9%` | `+35.9%` | `+84.8%` | `+112.2%` | `+76.0%` | `+61.8%` | `-39.6%` | `1.56` | `25.4` |
| **`lwb_ma5_48h`** | Pure LWB `k=0.5` + `SMA5d` 48h | 61.5% | 533 | `1.15 / 3.72×` | **`+71.8%`** (`-48.1%`) | `+8.6%` | `+325.7%` | `+12.7%` | `+157.8%` | `+131.9%` | **`+91.7%`** | `-69.9%` | `1.31` | `18.5` |
| **`lwb_ma5_48h_05x`** | Pure LWB `0.5×` *(0 ML)* | 61.5% | 533 | `0.57 / 1.49×` | **`+39.7%`** (`-26.8%`) | `+11.0%` | `+119.9%` | `+18.5%` | `+73.5%` | `+64.9%` | **`+49.7%`** | `-41.1%` | `1.21` | `19.5` |
| `vb_combo_pure` | Pure `50% LWB + 50% Squeeze` | 33.0% | 697 | `0.59 / 1.40×` | **`+28.9%`** (`-17.7%`) | `+13.6%` | `+90.9%` | `+31.6%` | `+50.1%` | `+56.4%` | `+42.5%` | `-35.6%` | `1.20` | `17.6` |
| `sqz_7d_48h_045` | Pure TTM Squeeze + `SMA7d` | 43.6% | 609 | `0.73 / 1.73×` | `+31.1%` (`-29.5%`) | `+16.5%` | `+43.4%` | `+28.4%` | `+49.1%` | `+50.3%` | `+34.6%` | `-43.4%` | `0.80` | `13.7` |
| `turt_336_168_04x` | Pure Turtle 14d/7d | 27.5% | 107 | `0.83 / 1.26×` | **`+62.6%`** (`-36.0%`) | `+39.5%` | `+41.1%` | `-17.6%` | `+76.5%` | `+40.0%` | `+37.6%` | `-47.7%` | `0.79` | `70.2` |
| `lwb_lo_ma5_24h` | Long-only LWB `24h` | 91.4% | 330 | `0.28 / 2.93×` | **`-45.0%`** (`-54.1%`) | `+53.6%` | `+95.8%` | `+3.2%` | `+39.8%` | `+34.9%` | `+19.8%` | `-54.1%` | `0.37` | `12.7` |
| `orb_4h_nar_05x` | Opening Range Breakout | 46.0% | 707 | `0.73 / 1.63×` | **`-61.2%`** (`-63.4%`) | `-12.7%` | `-23.5%` | `+17.4%` | `-5.0%` | `-12.5%` | `-22.7%` | `-63.4%` | `-0.36` | `0.6` |
| `lwb_raw_24h` | Unfiltered LWB `24h` | 67.0% | 1264 | `0.85 / 3.29×` | **`-47.6%`** (`-70.1%`) | `-66.2%` | `+3.4%` | `-63.4%` | `-21.6%` | `-25.5%` | `-45.7%` | `-83.6%` | `-0.55` | `-0.7` |

## Daily Return Correlation (`2022–2026`, `n = 1,760d`, `5 bp`)
- `lwb_ma5_48h_05x`: `corr(tp_8p) = +0.594`, `corr(kelly_p20) = +0.370`
- `sqzq_7d_48h_045`: `corr(tp_8p) = +0.449`, `corr(kelly_p20) = +0.339`
- `turt_336_168_04x`: `corr(tp_8p) = +0.515`, `corr(kelly_p20) = +0.510`
- `lwb_lo_ma10t_05x`: `corr(tp_8p) = +0.243`, `corr(kelly_p20) = +0.236`

## Caveats
- `lwb_room_48h` (`2,100 tr/yr`) and `nr4_room_48h` (`1,208 tr/yr`) in `vb_oos.py` accidentally masked the held position every hour by `room_w` instead of gating at entry only; ignore those two ablation rows (`sqzq_room_48h` properly gated at entry and lifted Calmar `0.67 → 1.56`).
- `2023–2026` are in-sample; only `2022` is strictly blind OOS.
