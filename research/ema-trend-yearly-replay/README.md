# EMA Trend · 5-Year Yearly Replay Report (2022–2026)

Interactive 5-year audit of the live **Lighter 0-Fee 4H EMA(50/200) + 3-TF MACD 8-State** engine ([`backend/ema_trend_engine.py`](../../backend/ema_trend_engine.py)) modeled on [`research/swing-final-suite-2026-12-18/replay_template.html`](../swing-final-suite-2026-12-18/replay_template.html) and [`research/burst-yearly-replay/`](../burst-yearly-replay/README.md).

- **Live interactive report:** `https://control.jiwonova.com/skhynix/ema-trend-yearly-replay.html` (also linked from the `EMA Trend` tab)
- **Local report:** [replay.html](replay.html) · [Summary CSV](ema_trend_yearly_summary.csv)

## Methodology

- **Data:** Exact continuous Binance Futures public `4h`, `1h`, and `15m` klines (`0` gaps across `183,936` 15m bars per coin) plus historical `8h` funding rates for all 6 coins (`BTC, ETH, SOL, XRP, BNB, DOGE`) from `2021-10-01 00:00 UTC` through `2026-12-30 00:00 UTC` (`92d` true `4H EMA(200)` warmup before `2022-01-01`).
- **Windows:** 5 independent full calendar years (`2022`, `2023`, `2024`, `2025`, `2026` — `1,824` tested days), each starting flat at `1,000 USDT` on Jan 1 `09:00 KST`.
- **Execution & Stress:** Primary CAGR uses `0.0 bp` Lighter perp fee + real Binance Futures `8h` funding. Stress columns re-simulate at `5 bp` and `10 bp` per side + funding. `-6.0%` intrabar hard stops and `~90% / leverage` intrabar liquidations are evaluated on every 15m bar.

## 5-Year Summary (`2022–2026` · `0 bp` Lighter + Real `8h` Funding)

| # | Strategy | Avg/yr | Worst DD | Calmar | 2022 | 2023 | 2024 | 2025 | 2026 | @5bp | @10bp | Tr/mo | Hold | Liq | Loss mo |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | **6-Coin Vol-Target Smooth `3×`** (`ema_port6_vt_3x`) | **+65.0%** | -68.3% | **0.95** | -19.3% | +98.5% | +90.1% | +63.0% | +145.9% | +59.2% | +53.7% | 10.23 | 14.8d | 0 | 32/60 |
| 2 | **BTC Vol-Target Smooth `2×`** (`ema_btc_vt_2x`) | **+50.9%** | -59.3% | **0.86** | -28.6% | +255.7% | +51.6% | +9.8% | +84.9% | +47.7% | +44.5% | 1.18 | 23.3d | 0 | 27/60 |
| 3 | **BTC Vol-Target Smooth `5×`** (`ema_btc_vt_5x`) | +41.1% | -87.4% | 0.47 | -71.5% | +965.1% | +10.1% | -22.3% | +115.2% | +33.3% | +25.8% | 1.18 | 23.3d | 0 | 27/60 |
| 4 | **6-Coin Portfolio `1×`** (`ema_port6_1x`) | +23.1% | -57.0% | 0.41 | -16.9% | +52.1% | +29.2% | +10.8% | +56.3% | +21.0% | +19.0% | 8.78 | 19.0d | 0 | 33/60 |
| 5 | **6-Coin Portfolio `2×`** (`ema_port6_2x`) | +25.4% | -80.5% | 0.32 | -42.4% | +88.0% | +22.1% | +10.3% | +112.8% | +21.1% | +16.9% | 8.78 | 19.0d | 0 | 33/60 |
| 6 | **BTC Aggressive `1×`** (`ema_btc_1x`) | +14.7% | -58.2% | 0.25 | -43.8% | +96.2% | +5.4% | +10.5% | +54.7% | +13.1% | +11.5% | 1.20 | 23.9d | 0 | 29/60 |
| 7 | **BTC Aggressive `2×`** (`ema_btc_2x`) | +10.9% | -84.3% | 0.13 | -73.2% | +215.7% | -11.1% | +9.0% | +104.7% | +7.7% | +4.7% | 1.20 | 23.9d | 0 | 30/60 |
| 8 | **6-Coin Portfolio `3×`** (`ema_port6_3x`) | +11.0% | -91.4% | 0.12 | -66.3% | +105.1% | -7.2% | +0.4% | +161.4% | +5.1% | -0.6% | 8.78 | 19.0d | 0 | 34/60 |
| 9 | **BTC Aggressive `3×`** (`ema_btc_3x`) | -5.3% | -94.7% | -0.06 | -88.9% | +349.5% | -35.8% | -2.2% | +142.3% | -9.4% | -13.4% | 1.20 | 23.9d | 0 | 30/60 |
| 10 | **6-Coin Portfolio `5×`** (`ema_port6_5x`) | -23.6% | -98.7% | -0.24 | -91.8% | +84.6% | -17.1% | -32.6% | +209.7% | -29.7% | -35.0% | 8.78 | 19.0d | 0 | 34/60 |
| 11 | **BTC Aggressive `5×`** (`ema_btc_5x`) | -48.9% | -99.6% | -0.49 | -98.7% | +615.1% | -76.6% | -39.1% | +162.0% | -52.9% | -56.6% | 1.20 | 23.9d | 0 | 31/60 |
| B | **BTC Buy & Hold `1×`** (`btc_bh_1x`) | +0.8% | -67.9% | 0.01 | -64.2% | +155.9% | +121.1% | -6.4% | -45.2% | +0.8% | +0.8% | 0.08 | 364.8d | 0 | 28/60 |

## Key Findings

1. **Unfiltered Aggressive `3×` and `5×` fail over a full 5-year cycle (`-5.3%/yr` to `-48.9%/yr`, `-94.7%` to `-99.6%` DD)** despite looking strong in a 90-day 2026 slice: `-6%` SL × `5×` (`-30%` equity per stop) creates massive geometric variance drag (`ema_btc_5x` had `+81.0%/yr` fixed-base return vs `-48.9%/yr` compounded!).
2. **Vol-Target Smooth (`35%` vol-target + `+8%→+0.3%` BE ratchet + `48h` cooldown + `ADX ≥ 22`) is mandatory:** `ema_btc_vt_2x` jumps from `+10.9%/yr` (`-84.3%` DD) to **`+50.9%/yr` (`-59.3%` DD, Calmar `0.86`)**, and 6-coin `ema_port6_vt_3x` reaches **`+65.0%/yr` (`-68.3%` DD, Calmar `0.95`, `4/5` positive years, `+59.2%/yr` even at `5 bp`)**.
3. **Honest Benchmark Comparison:** Even the strongest `EMA Trend` variant (`Calmar 0.95`, `-68.3%` DD, `32/60` losing months) trails this repository's already-deployed 6-coin `Burst Hold / Confirmed turns` (`-30.5%` DD, `8–9/43` losing months, `+349%–+482%/yr`) and `Final Suite 3-Way Mix` (`+137.7%/yr`, `-22.0%` DD, `Calmar 6.27`).

## Reproduction

```bash
python3 -u research/ema-trend-yearly-replay/fetch_data.py
python3 -u research/ema-trend-yearly-replay/build_replay.py
python3 -m pytest -q tests/test_ema_trend_yearly_replay.py
```
