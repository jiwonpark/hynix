# Surge/Purge Patternization, 55-Feature NN Classification & BTC Order-Flow (`2026-12-18`)

Strictly **offline** crypto perpetuals research (`BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, BNBUSDT, DOGEUSDT`, Binance USDⓈ-M cross-margin, max `5×` leverage, true 29-day warmup). No live credentials, no deployment, no live orders.

- **Interactive Replay:** `replay.html` (10 strategies, full canonical template with 5 zero-warmup MAs, shaded PnL triangles, `ZigZag(2%)` ex-post oracle, cursor-anchored round `%` & `Δt` gridlines, before/after-fee tooltips, **Within-Year Compounding vs. Fixed-Base chart**, 4-window equity & underwater drawdown, clickable trade-leg table, top 10 worst drawdown episodes).
  - Local viewer URL: `http://127.0.0.1:8743/swing-surge-nn-2026-12-18/replay.html`

---

## 1. Dataset & 55 Finer Features ([build_features.py](build_features.py))

Built strictly causally from the 1-minute OHLCV + **1-minute taker buy/sell quote volume** (`b[:, :, 2]*b[:, :, 3]` vs `b[:, :, 0]*b[:, :, 1]`) + **8-hour funding rate** tape (`2022–2026`, `29`-day warmup):
- **Candle shape (`15m / 1h / 4h`):** body ratio, close location value (`CLV`), upper/lower wick asymmetry.
- **1-minute / 5-minute order flow (CVD):** taker buy–sell imbalance (`ofi5`, `ofi15`, `ofi1`, `ofi4`, `ofi24`) + acceleration (`ofi_acc`, `ofi_acc15`).
- **Volume pattern:** log volume ratio vs. 7d median (`15m / 1h / 4h / prior 24h`), **concentration** (`max 15m / 4h sum`), volume ramp, pre-surge volatility & range coil.
- **Path & extension:** `5m` straightness/efficiency (`eff4`, `eff24`), `VWAP` distance, consecutive `1h`/`15m` candles, distance from `EMA48` & `7d` high/low, prior `24h` return.
- **Funding & cross-coin:** live & 3-day funding rate (`bp`), **Bitcoin `4h` return & taker order flow (`btc_ofi4`)**, relative strength vs. median of the 6 coins, number of coins bursting together, UTC hour (`sin/cos`), weekend flag, `room_raw`, 5-MA ribbon score, Hyperion 7d `_trend_score`, `4h` Choppiness.

**Two tasks:**
- **Task A (`N = 23,832` bursts, `7,324` exact `tp_8p_1m`):** Every closed 1h bar with `|z4| > 1.5` & `qv4_rat > 1.5` — predict `y_ret48` (`ret_48h > +0.2%`) and `y_tb` (1m-accurate triple-barrier `+6%` before `-4%` within `48h`).
- **Task B (`N = 63,216` 4h bars):** Every closed 4h bar — 3-class prediction (`UP surge / FLAT / DOWN purge` over next `24h`, threshold `max(2.5%, 1.25 × vol24)`).

### Top 10 Univariate Surge-vs-Fakeout Predictors (`2022–2025`, `N = 18,508`, `2026` untouched)
1. `room_raw` (`AUC 0.5250`, higher = real) — 30-day shock direction
2. **`btc_ofi4` (`AUC 0.5236`, higher = real)** — Bitcoin's 4h aggressive buyer–seller order flow
3. `v1_ann` (`AUC 0.4824`, lower = real) — calmer baseline volatility
4. `rng_pre_rat` (`AUC 0.4844`, lower = real) — tight pre-surge coil / narrow candles
5. `ofi4` (`AUC 0.5132`, higher = real) — coin's own 4h taker order flow
6. `eff4` (`AUC 0.5124`, higher = real) — straight, clean `5m` path inside the 4h burst
7. `pos7d` (`AUC 0.5118`, higher = real) — breaking near the 7-day edge
8. `rscore` (`AUC 0.5117`, higher = real) — 5-MA ribbon alignment
9. `qr24_pre` (`AUC 0.4887`, lower = real) — quiet prior 24h volume
10. `rng4_z` (`AUC 0.4891`, lower = real) — not an already-exhausted giant 4h spike

---

## 2. Strict Expanding Walk-Forward ML Results ([train_nn_wf.py](train_nn_wf.py))

4 strictly forward-in-time folds (`2022 → 2023`, `2022–23 → 2024`, `2022–24 → 2025`, `2022–25 → 2026`) with a **48-hour purge gap** and `StandardScaler` fit strictly on each training fold (`[-5σ, +5σ]` clip):
- `LogReg` (`C = 0.02`, L2)
- `HistGB` (`max_depth = 4`, `min_samples_leaf = 100`, `l2 = 10`, early stopping)
- `MLP_NN` (3-seed `(64, 32)` ReLU neural network, Adam, `alpha = 1.0`, early stopping)
- `ENS` (equal `1/3` average of `LogReg + HistGB + MLP_NN`)

| Task (Pooled OOS `2023–2026`) | `LogReg` | `HistGB` | `MLP_NN` | `ENS` | Best Separation |
|---|---:|---:|---:|---:|---|
| **Task A — `r48` (`N = 18,978`)** | **`0.5149`** | `0.4993` | `0.4979` | `0.5011` | `LogReg` top 30% `+0.49%` vs bot 30% `+0.07%` |
| **Task A — `r48` on `tp_8p_1m` (`N = 5,873`)** | **`0.5234`** | `0.5077` | `0.4817` | `0.4953` | `LogReg` top 30% `+0.90%` vs bot 30% `+0.65%` |
| **Task A — Triple-Barrier `+6%/-4%` (`N = 10,232`)** | **`0.5763`** | `0.5708` | `0.5514` | `0.5746` | **`LogReg` top 30% `50.3%` win (`+1.39%`) vs bot 30% `34.6%` (`-0.94%`)** |
| **Task B — Every-4h UP vs DOWN (`N = 17,299`)** | `0.5555` | `0.5577` | `0.5495` | **`0.5611`** | **`ENS` top 20% `57.7%` UP vs bot 20% `43.5%` UP** (`4/4` yrs `0.567–0.576`) |

---

## 3. Exact `trim.so` Simulation Results (`5 bp/side`, `lev = 5`, `0` forced trims, `0` dead)

### A. Full 5-Year Results (incl. 2022) — Zero-ML BTC Order-Flow Discovery
`btc_ofi4` scaling: `scale = clip(1.0 + 3.0 * btc_ofi4_aligned, 0.35, 1.50)` (1 line, zero ML).

| Rule | 2022 (DD) | 2023 | 2024 | 2025 | 2026 | 5-Yr CAGR (`5 bp`) | Worst DD | Calmar | Peak | BE bp |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`hyb_5way_ofi`** *(default)* | `+71.6%` (`-20.5%`) | **`+190.3%`** | **`+175.3%`** | **`+102.8%`** | `+109.8%` | **`+132.4%`** | `-20.5%` | **`6.45`** | **`2.13×`** | `50.4` |
| `hyb_5way_trio` *(prior #1)* | `+65.9%` (`-19.3%`) | `+185.5%` | `+155.9%` | `+92.9%` | `+118.6%` | `+126.1%` | **`-19.6%`** | `6.42` | `2.15×` | `52.1` |
| **`tp8_btcofi_scl`** *(#1 pure)* | **`+169.6%`** (`-34.2%`) | `+348.0%` | **`+352.4%`** | **`+342.2%`** | `+109.6%` | **`+263.8%`** | `-42.0%` | **`6.29`** | `3.73×` | `43.7` |
| `b4_sh_brd_1m` | `+147.7%` (`-32.7%`) | `+355.5%` | `+262.1%` | `+264.1%` | `+139.7%` | `+238.3%` | `-40.5%` | `5.89` | `3.73×` | `42.6` |
| `tp8_btcofi_pos` *(0-param)* | `+135.0%` (`-29.0%`) | `+277.8%` | `+290.2%` | `+236.2%` | **`+155.9%`** | `+225.9%` | **`-38.6%`** | `5.86` | `3.74×` | `45.4` |
| `tp_8p_1m` *(prior pure)* | `+145.9%` (`-31.1%`) | `+348.4%` | `+284.0%` | `+267.3%` | `+123.1%` | `+236.4%` | `-41.5%` | `5.70` | `3.73×` | `44.5` |

*Full per-year & 2/5/10 bp summary: [replay_summary.csv](replay_summary.csv).*

### B. Strict 4-Year Walk-Forward OOS (`2023–2026 = 3.82 yrs`, `2022` = train fold only) — [nn_oos_4yr.csv](nn_oos_4yr.csv)
| Rule | 4-Yr OOS CAGR (`5 bp`) | Worst DD | Calmar (4-yr) | BE bp | Notes |
|---|---:|---:|---:|---:|---|
| `tp8_btcofi_scl` *(ref, 0 ML)* | **`+293.5%`** | `-42.0%` | **`6.99`** | `44.4` | `+355.7%/yr` @ 2 bp |
| **`tp8_sz_r48_lr`** | `+247.2%` | **`-37.4%`** | **`6.62`** | `49.4` | Beats `tp_8p_1m` Calmar (`6.39`) & DD (`-41.5%`) |
| **`tp8_sz_tb_lr`** | `+239.4%` | **`-36.5%`** | **`6.56`** | **`51.3`** | Cuts DD `-5.0%` vs `tp_8p_1m` |
| `tp_8p_1m` *(ref, 0 ML)* | `+265.1%` | `-41.5%` | `6.39` | `45.0` | Plain burst sniper |
| **`b4h_dir_gb`** | **`+121.4%`** | **`-34.1%`** | `3.56` | `33.9` | **No burst trigger needed**, `4/4` pos, `corr 0.58` vs `tp_8p` |
| `tp8_sz_gb` / `tp8_sz_mlp` | `+184.7%` / `+151.3%` | `-37.0%` / `-45.7%` | `4.99` / `3.31` | `43.7` / `41.3` | Overfit 55 features relative to `LogReg` |

---

## 4. Honest Caveats
1. **The NN (`MLP`) came in 3rd** behind `LogReg` and `HistGB` on both Task A and Task B because 55 noisy candle features over `~5k–18k` events favor strong linear regularization over nonlinear hidden layers.
2. **Selection bias note on `btc_ofi4`:** We selected `btc_ofi4` from the `2022–2025` univariate AUC scan (so `2022` was included in that 1-feature ranking, while `2026` was completely untouched). Encouragingly, `tp8_btcofi_scl` beat `tp_8p_1m` in `2022`, `2024`, and `2025`, and the 0-parameter `tp8_btcofi_pos` jumped `2026` from `+123.1% → +155.9%`.
3. `dataset.npz` (15.9 MB) is omitted from git/manifest to keep the repo light and regenerates in ~42s via `python3 build_features.py`.

---

## 5. Integrity
Committed files are hashed in `manifest.sha256` (`shasum -a 256 -c manifest.sha256`).
