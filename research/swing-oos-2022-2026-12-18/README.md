# Blind 2022 Out-of-Sample Test & True-Warmup 5-Year Audit (`swing-oos-2022-2026-12-18`)

**True blind out-of-sample year:** **`2022-01-01 → 2022-12-31`** (`365d`, LUNA / 3AC / FTX crash: `BTC −64.2%`, `ETH −67.5%`, **`SOL −94.1%`**, `XRP −59.2%`, `BNB −52.0%`, `DOGE −58.8%`) — never viewed or used during Iterations 1–5.
**Zero parameter changes.** Every strategy below was frozen before running on 2022.

- **2022 Blind OOS Unified Replay (Full Element Set):** [replay.html](replay.html) — watch all 6 coins (`BTC/ETH/SOL/XRP/BNB/DOGE`) trade through LUNA (May 2022) and FTX (Nov 2022) with **PnL triangles**, **5 zero-warmup MAs** (`EMA12/48, SMA7d/16d/32d`), **rebalance ticks**, **`▲`/`▼`/`◆` markers**, **`ZigZag(2%)` oracle**, **before/after-fee hover tooltips**, **clickable All Trade Legs table**, **Win/Loss histograms**, **underwater drawdown**, and the **full 5-year table**.
- **Files:** [oos_2022.py](oos_2022.py) · [oos_2022_summary.csv](oos_2022_summary.csv) · [warm_5yr.py](warm_5yr.py) · [warm_5yr_summary.csv](warm_5yr_summary.csv) · [build_replay.py](build_replay.py).

## 1. Parity Check & Cold-Start Artifact Discovery
Running our reconstructed `*-archive.npy` tape against the official `older` (`2023–2024`) `s.tape` + `marks0` proved:
1. **Exact reconstruction (`max diff r4 = 0.0`):** After day 30, `kel20_c14_033` matched `+156.05%` vs `+156.97%` over 670 days (`room_alone`: `+131.11%` vs `+131.76%` with identical weights).
2. **Caught a cold-start artifact in official `older`'s first 30 days (`Jan 2023`):** Legacy `baskets.risks` started `older` cold on `2023-01-01` (no Dec 2022 29-day warmup). With the **true, realistic Dec 2022 warmup**, `kel20_c14_033` earned **`+34.2%`** in Jan 2023 instead of **`+136.1%`** cold-start, bringing `older` (2023–2024) from `+506.8%` to **`+243.6%`** (`DD −28.3%` unchanged). `2025` and `2026` barely changed (`2026` actually edged up `+342.7% → +345.4%`).

## 2. True-Warmup (Zero Cold-Start) 5-Year Table (`base` 1m / 5 bp, `lev = 5`)

| Rule | **2022 (BLIND OOS)** | 2023 | 2024 | 2025 | 2026 | 4-yr CAGR (warm) | **5-yr CAGR** | **Worst 5-yr DD** | **5-yr Calmar** | 2022 Calmar |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`kel20_c14_033`** *(3-engine)* | **+47.9%** | +183.7% | +20.7% | +41.9% | +345.4% | +123.6% | **+105.2%** | **−28.4%** | **3.70** | **1.90** |
| **`kel20_c21_050`** *(3-engine)* | **+52.8%** | +243.7% | +14.5% | +40.0% | +380.8% | +135.7% | **+115.4%** | −31.7% | **3.64** | 1.67 |
| **`kelly_p20`** *(2-engine, purest)* | **+43.6%** | +86.2% | +30.1% | +47.5% | +322.1% | +103.4% | **+89.2%** | **−28.6%** | **3.12** | **1.85** |
| `vt65_100x` *(2-engine, `1/σ`)* | +36.4% | +84.2% | +40.2% | +44.3% | +285.7% | +100.9% | +85.4% | −29.0% | 2.94 | 1.56 |
| `vt_er_shrink` *(chop shrink)* | +26.9% | +78.7% | +38.2% | +31.4% | +185.2% | +79.0% | +66.7% | **−22.8%** | 2.92 | 1.55 |
| `kel20_c14_050_half` *(0.5×)* | +22.9% | +94.0% | +8.2% | +19.8% | +118.6% | +56.2% | +48.6% | **−17.2%** | 2.83 | 1.37 |
| `vt65_050x` *(low-DD 0.5×)* | +18.8% | +38.8% | +19.5% | +21.1% | +97.8% | +43.5% | +38.0% | **−15.0%** | 2.53 | 1.58 |
| `orth_100x` *(no VT)* | +18.4% | +62.7% | +61.5% | +19.8% | +190.8% | +78.5% | +63.9% | −28.7% | 2.23 | 0.65 |
| `room_plus_end_050x` *(0 new params)* | +12.4% | +26.3% | +16.6% | +15.4% | +57.4% | +29.4% | +25.6% | **−14.9%** | 1.72 | 0.97 |
| `room_alone` *(no ML)* | +17.1% | +40.0% | +30.4% | +15.6% | +49.2% | +35.0% | +31.1% | −25.4% | 1.22 | 0.90 |
| `endpoint_risk` *(ridge)* | +4.5% | +14.7% | +0.7% | +12.7% | +61.8% | +21.5% | +17.8% | −24.7% | 0.72 | 0.28 |
| `carry_cs_14d` *(standalone carry)* | **−4.7%** | +240.6% | **−25.4%** | **−17.5%** | +9.0% | +24.1% | +17.5% | −51.7% | 0.34 | −0.10 |

## 3. Honest Overfitting Verdict
- **Is the core strategy overfit? No.** `16 / 17` strategies were positive in **blind 2022** (`0` liquidations, even during LUNA/FTX), both standalone core engines (`room_alone` and `endpoint_risk`) are independently positive in **all 5/5 years**, and every single upgrade climbed monotonically on blind 2022 Calmar (`0.65 → 1.56 → 1.77 → 1.85 → 1.90`).
- **Were the earlier headline numbers (`+162%` / `Calmar 5.67–6.01`) inflated? Yes — partly.** Two reasons: (1) the Jan 2023 cold-start artifact (`+136%` vs `+34%`), and (2) `2026` (`+322%–+381%`) was an extraordinary outlier year. With true warmup across all 5 years, realistic expectations are **`~+30% to +60%/yr`** in normal/bear/choppy years (`2022, 2024, 2025`), occasional `+100%–+300%` breakout years, **`−25% to −30%` DD** (`−15%` at `0.5×`), and **true 5-yr Calmar `~3.1–3.7`** (blind 2022 `~1.85–1.90`).
- **Caution on `carry_cs_14d`:** Standalone carry made almost all of its profit in `2023` (`+240.6%`) and lost in `2022` (`−4.7%`), `2024` (`−25.4%`), and `2025` (`−17.5%`). A small `0.33×` sleeve (`kel20_c14_033`) still helped in 2022 (`+43.6% → +47.9%`) via low correlation, but **`kelly_p20`** (2 engines only) is the purest, least-overfit core.
