# Streaks Over ±2% (`swing-streaks-2pct-2026-12-18`)

Identifies and visualizes **every `≥ 2%` up or down streak** across all 6 perpetuals (`BTC`, `ETH`, `SOL`, `XRP`, `BNB`, `DOGE`) on the `recent` 360-day `1h` window (`2025-12-14 – 2026-12-09 KST`), comparing:
1. **ZigZag swings (`≥ 2%` reversal threshold)** — **EX-POST / HINDSIGHT** pivot-to-pivot waves (with the exact first causal confirmation bar `conf_i` shown alongside).
2. **Consecutive same-color `1h` candle streaks (`≥ 2%` cumulative)** — uninterrupted close-to-close runs.

- **Interactive viewer:** [replay.html](replay.html) (switch coin, mode, threshold `1%–8%`, `1h close` vs `high/low`, `◉` confirmation markers, `%` labels, hover tooltips, streak-size histogram, and full clickable streak table).
- **Files:** [analyze.py](analyze.py) · [build_replay.py](build_replay.py) · [summary.csv](summary.csv) · [eth_zigzag_2pct.csv](eth_zigzag_2pct.csv) (`321` ETH ZigZag legs).

## 6-coin summary (`recent` 360 days, `1h` closes, `θ = 2%`)

| Coin | ZigZag legs | Up / Down | Per day | Med `\|move\|` | Med bars | Hindsight sum *(ex-post)* | Causal gross *(1×, confirm)* | Causal net *(5 bp/side)* | Causal win % | Consec `1h` streaks | Up / Down |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `BTC` | 240 | 120 / 120 | 0.67 | 3.99% | 23.5h | +1,165.2% | −20.6% | −44.4% | 33.2% | 215 | 106 / 109 |
| `ETH` | 321 | 161 / 160 | 0.89 | 4.04% | 18.0h | +1,657.4% | +37.3% | +5.4% | 38.9% | 355 | 161 / 194 |
| `SOL` | 397 | 199 / 198 | 1.10 | 4.25% | 15.0h | +2,034.1% | +6.9% | −32.6% | 36.7% | 449 | 212 / 237 |
| `XRP` | 364 | 182 / 182 | 1.01 | 4.24% | 16.0h | +1,932.5% | +47.5% | +11.3% | 37.0% | 419 | 197 / 222 |
| `BNB` | 232 | 116 / 116 | 0.64 | 4.12% | 25.0h | +1,154.3% | +56.5% | +33.5% | 42.2% | 224 | 107 / 117 |
| `DOGE` | 429 | 214 / 215 | 1.19 | 4.01% | 14.0h | +2,162.8% | −20.8% | −63.5% | 35.8% | 477 | 223 / 254 |

## Why the hindsight sum looks huge (`+1,657%`) while causal trading is near zero (`+5.4%`)

For a `δ = 2%` ZigZag threshold, every single coin's median wave size is **`~4.0%`** (`3.99%–4.25%`, matching the random-walk theoretical median `2δ`). Because you cannot confirm a bottom until price rises `2%` and cannot confirm a top until price drops `2%`, the `2%` entry lag + `2%` exit lag consumes the entire `4%` median wave — before even paying `10 bp` round-trip taker fees. Only waves significantly larger than `4%` (the right tail) generate positive causal profit.
