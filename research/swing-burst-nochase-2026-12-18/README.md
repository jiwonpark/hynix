# No-Chase Short-Burst Study (`EMA48` Band · Zero ML · Blind 2022 OOS)

Offline crypto perpetuals research (`BTC, ETH, SOL, XRP, BNB, DOGE`). No live credentials, no production deployment, no orders.

## Goal
Test adding a distance filter from the 48-hour moving average (`EMA48`, measured in units of normal daily volatility `vol24h` `σ`, plus raw `%`) on top of `tp_8p_1m` to skip:
1. Noisy dead-cat bounces still stuck near `EMA48` (`< 0.5σ`), and
2. Extreme already-stretched blow-offs (`> 2.0σ–3.0σ`).

Also ships **5 chart/UI fixes** across the last 4 replays (`swing-vol-burst`, `swing-burst-tpsl`, `swing-vol-breakout`, `swing-burst-exit`) and this new replay:
1. Mouse-wheel zoom clears the `14d/30d/90d/Full` button highlight.
2. Top readout syncs with the end-of-view MA legend when not hovering.
3. Header & MA legend moved into a dedicated strip *above* the candles (no overlap).
4. Bottom equity baseline (`kelly_p20`) rebases to the start of the zoomed window so the blue line isn't compressed flat.
5. Trade table columns tightened so `Before / After / Eq%` fit without horizontal clipping at `~1015px`.

## Headline Results (`5 bp/side` taker, `lev = 5`, true 29d warmup, `20/20` blind 2022 pos, `20/20` 5/5 pos, `60/60` audited `max_err = 2.25e-09`, `0` forced, `0` dead)

| Rule | Plain-English Filter | Coin Flat | **2022 OOS** (DD) | 2023 | 2024 | 2025 | 2026 | **5y @5bp** | Worst DD | **5y Cal** | Peak | BE bp |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`hyb_b0525_kel50`** | `50% Band 0.5–2.5σ + 50% Kel` | `0.2%` | `+79.4%` (`-24.7%`) | `+224.3%` | `+160.4%` | `+105.8%` | `+198.0%` | **`+155.9%`** | **`-25.5%`** | **`6.12`** | `3.19×` | `51.5` |
| `hyb_b0530_kel50` | `50% Band 0.5–3.0σ + 50% Kel` | `0.2%` | `+73.1%` (`-24.8%`) | `+225.8%` | `+156.5%` | `+103.8%` | `+212.6%` | `+155.5%` | **`-25.5%`** | **`6.10`** | `3.20×` | `49.7` |
| **`tp8_b_05_30`** | **Band `0.5–3.0σ` (0 ML)** | `68.2%` | `+103.6%` (`-36.7%`) | `+477.8%` | `+380.6%` | `+163.7%` | `+123.4%` | **`+233.5%`** | **`-38.7%`** | **`6.04`** | `3.58×` | `56.1` |
| `tp8_b_05_25` | Band `0.5–2.5σ` (0 ML) | `69.0%` | `+122.3%` (`-36.1%`) | `+467.8%` | `+412.2%` | `+169.3%` | `+101.2%` | **`+237.1%`** | `-40.3%` | `5.88` | `3.40×` | **`61.1`** |
| `hyb_tp8_kel50` | Simpler `50% TP8 + 50% Kel` | `0.2%` | **`+88.8%`** (`-21.9%`) | `+187.9%` | `+130.1%` | `+140.7%` | `+212.3%` | `+156.6%` | `-26.8%` | `5.84` | `3.31×` | `44.4` |
| `tp_8p_1m` | Baseline TP `+8%` *(no MA filter)* | `64.8%` | **`+145.9%`** (`-31.1%`) | `+348.4%` | `+284.0%` | `+267.3%` | `+123.1%` | `+236.4%` | `-41.5%` | `5.70` | `3.73×` | `44.5` |
| `tp8_min05_hgt2` | Min `0.5σ` + half size `> 2σ` | `67.8%` | `+83.2%` (`-35.0%`) | `+331.2%` | `+294.1%` | `+189.7%` | `+120.9%` | `+199.8%` | **`-37.3%`** | `5.35` | `3.42×` | `52.1` |
| `tp8_b_1_8p` | Simple `1%–8%` band | `70.5%` | `+88.3%` (`-32.2%`) | `+269.6%` | `+330.3%` | `+208.5%` | `+137.3%` | `+205.8%` | `-39.3%` | `5.24` | `3.41×` | `51.7` |
| **`tp8_b0530_05x`** | **Half-size Band `0.5–3.0σ`** | `68.2%` | `+46.3%` (`-19.6%`) | `+148.4%` | `+126.3%` | `+68.4%` | `+58.8%` | **`+89.8%`** | **`-20.7%`** | `4.34` | `1.55×` | `50.9` |

## Honest Caveats
- On **blind 2022 OOS** specifically, plain `tp_8p_1m` (`+145.9%`, `-31.1%` DD) and `hyb_tp8_kel50` (`+88.8%`, `-21.9%` DD) still beat the `0.5–3.0σ` band (`+103.6%` and `+73.1%`), because 2022 had extreme runaway panic moves where staying in paid off. The band filter mainly improved `2023–2024`, raised fee cushion (`44.5 → 56.1–61.1 bp`), and reduced worst 5-year drop (`-41.5% → -38.7%`).
- Delaying or waiting for pullbacks on `> 2σ` entries (`tp8_del*`, `tp8_pb*`) all underperformed (`Calmar 4.30–4.83` in-sample), and a strict `max 2.0σ` alone hurt (`Calmar 3.31` 5-yr).
