# 4h Quant Trader · 5-Year Yearly Replay Report (2022–2026)

Interactive 5-year audit of the live **Lighter DEX (0-Fee) 4h Causal Ridge + Completed 1d MA20 Trend Filter** engine ([`backend/causal_ridge.py`](../../backend/causal_ridge.py)) modeled on [`research/ema-trend-yearly-replay/`](../ema-trend-yearly-replay/README.md) and [`research/swing-final-suite-2026-12-18/replay_template.html`](../swing-final-suite-2026-12-18/replay_template.html).

- **Live interactive report:** `https://control.jiwonova.com/skhynix/forecast-trader-yearly-replay.html` (also linked directly from Tab 11 `4h Quant Trader`)
- **Local report:** [replay.html](replay.html) · [Summary CSV](forecast_trader_yearly_summary.csv)

## Methodology

- **Data:** Exact continuous Binance Futures public `4h` (`12,228` bars/coin, `0` gaps) and `1d` (`2,038` bars/coin) klines plus historical `8h` funding rates for the 5-coin Tab 11 universe (`BTC, ETH, SOL, XRP, DOGE`) from `2021-06-01 00:00 UTC` through `2026-12-30 00:00 UTC` (`214d` = `1,284` completed 4h bars of full `1,000`-sample Causal Ridge warmup before `2022-01-01`).
- **Windows:** 5 independent full calendar years (`2022`, `2023`, `2024`, `2025`, `2026` — `1,824` tested days), each starting flat at `1,000 USDT` on Jan 1 `09:00 KST`.
- **Execution & Stress:** Signals evaluate strictly on completed 4h closes (`target_index <= source_index`) gated by strictly completed `1d MA20` closes (`daily_close_time <= bar_close_time`), filling on `next_bar_open` with `hold_same_direction=True`. Primary column uses `0.0 bp` Lighter DEX perp fee + real Binance Futures `8h` funding. Stress columns re-simulate at `2 bp/side` (conservative Lighter spread) and `10 bp/side` (Binance taker) + funding. Conservative intrabar checks evaluate liquidation (`~90% / leverage`), then Stop-Loss before Take-Profit on every 4h bar.

## 5-Year Summary (`2022–2026` · `0 bp` Lighter + Real `8h` Funding)

| # | Strategy | Avg/yr | Worst DD | Calmar | 2022 | 2023 | 2024 | 2025 | 2026 | @2bp | @10bp | Tr/mo | Hold | Liq | Loss mo |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | **BTC 2× · TP 4% Only (`c≥45`)** (`ridge_btc_2x_tp4`) | **+92.3%** | -51.6% | **1.79** | +40.2% | +16.9% | +87.2% | +59.2% | +436.5% | +44.9% | -53.3% | 29.5 | 0.3d | 0 | 19/60 |
| 2 | **BTC 1× · TP 4% Only (`c≥45`)** (`ridge_btc_1x_tp4`) | **+44.9%** | -28.3% | **1.58** | +27.6% | +10.9% | +44.1% | +30.3% | +140.0% | +25.8% | -28.6% | 29.5 | 0.3d | 0 | 19/60 |
| 3 | **BTC 2× · No TP/SL (`c≥45`)** (`ridge_btc_2x_base`) | +78.7% | -52.2% | 1.51 | +25.0% | +22.2% | +60.8% | +49.3% | +396.1% | +35.2% | -55.8% | 29.1 | 0.3d | 0 | 19/60 |
| 4 | **BTC 3× · TP 4% / SL 3% (`c≥45`)** (`ridge_btc_3x_tp4_sl3`) | +98.1% | -69.1% | 1.42 | -6.2% | +20.3% | +76.7% | +86.0% | +721.9% | +25.3% | -80.1% | 31.9 | 0.3d | 0 | 22/60 |
| 5 | **BTC 2× · TP 6% / SL 3% (`c≥45`)** (`ridge_btc_2x_tp6_sl3`) | +75.6% | -54.5% | 1.39 | +6.2% | +16.7% | +63.6% | +62.4% | +405.5% | +29.6% | -61.6% | 31.7 | 0.3d | 0 | 20/60 |
| 6 | **ETH 2× · TP 3% Only (`c≥49`)** (`ridge_eth_2x_tp3`) | +59.7% | -43.5% | 1.37 | +46.2% | +2.6% | +61.9% | +18.1% | +261.3% | +39.1% | -19.9% | 14.4 | 0.2d | 0 | 24/60 |
| 7 | **BTC 2× · TP 4% / SL 3% (`c≥45`)** (`ridge_btc_2x_tp4_sl3`) | +71.2% | -52.8% | 1.35 | +9.3% | +18.1% | +61.4% | +60.8% | +338.4% | +26.2% | -62.9% | 31.9 | 0.3d | 0 | 21/60 |
| 8 | **BTC+ETH 50/50 2× · TP 4% / SL 3%** (`ridge_btceth_2x_tp4_sl3`) | +55.4% | -42.8% | 1.29 | +11.8% | +11.1% | +56.0% | +35.0% | +246.2% | +24.0% | -49.7% | 47.0 | 0.3d | 0 | 20/60 |
| 9 | **BTC 1× · TP 4% / SL 3% (`c≥45`)** (`ridge_btc_1x_tp4_sl3`) | +36.3% | -30.1% | 1.20 | +11.6% | +11.1% | +33.4% | +30.8% | +117.3% | +17.0% | -36.5% | 31.9 | 0.3d | 0 | 20/60 |
| 10 | **ETH 1× · TP 4% / SL 3% (`c≥49`)** (`ridge_eth_1x_tp4_sl3`) | +17.3% | -27.1% | 0.64 | +6.6% | +0.3% | +19.8% | +5.0% | +65.3% | +9.1% | -18.4% | 15.2 | 0.2d | 0 | 22/60 |
| 11 | **ETH 2× · TP 4% / SL 3% (`c≥49`)** (`ridge_eth_2x_tp4_sl3`) | +30.1% | -47.5% | 0.63 | +2.7% | +0.0% | +35.6% | +3.8% | +157.6% | +12.5% | -37.2% | 15.2 | 0.2d | 0 | 22/60 |
| 12 | **5-Coin Portfolio 2× · TP 4% / SL 3%** (`ridge_port5_2x_tp4_sl3`) | +16.2% | -60.8% | 0.27 | -51.2% | +7.5% | +110.6% | -24.4% | +153.2% | -17.0% | -78.4% | 175.2 | 0.3d | 0 | 28/60 |
| B | **BTC Buy & Hold `1×`** (`btc_bh_1x`) | +0.8% | -67.8% | 0.01 | -64.2% | +155.9% | +121.1% | -6.4% | -45.2% | +0.8% | +0.8% | 0.1 | 364.8d | 0 | 28/60 |

## Key Findings

1. **Zero-fee venue (Lighter DEX) is decisive:** At `10 bp/side` (`20 bp` round-trip Binance taker), every single 4h variant loses money (`-18.4%/yr` to `-80.1%/yr`) because average holding duration is `0.2–0.3d`. On `0 bp` Lighter DEX (+ real `8h` funding), **all BTC and ETH 1×/2× variants are profitable in 5 out of 5 calendar years** with `0` liquidations, and remain positive even under `2 bp/side` (`4 bp` RT) spread stress.
2. **Take-Profit improves both return and drawdown:** Adding a `4%` TP on BTC (`ridge_btc_2x_tp4`: `+92.3%/yr`, `-51.6%` DD, Calmar `1.79`; `ridge_btc_1x_tp4`: `+44.9%/yr`, `-28.3%` DD, Calmar `1.58`) outperforms both no-TP (`+78.7%/yr`) and tight SL (`-3%` SL clips rebounds but caps single-trade tail risk). Similarly, `ridge_eth_2x_tp3` reaches `+59.7%/yr` (`-43.5%` DD, Calmar `1.37`, `+39.1%/yr` @2bp).
3. **Focus on BTC & ETH:** Expanding to the 5-coin altcoin universe (`SOL/XRP/DOGE`) drops Calmar from `1.29–1.79` down to `0.27` (`-17.0%/yr` @2bp).

## Reproduction

```bash
python3 -u research/forecast-trader-yearly-replay/fetch_data.py
python3 -u research/forecast-trader-yearly-replay/build_replay.py
python3 -m pytest -q tests/test_forecast_trader_yearly_replay.py
```
