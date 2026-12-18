# Short-Burst Volatility Sniper (`5×` Max Margin · Zero ML · Blind 2022 OOS)

Offline crypto perpetuals research (`BTC, ETH, SOL, XRP, BNB, DOGE`). No live credentials, no production deployment, no orders.

## Why this study
Our earlier multi-week blends (`kelly_p20`, `kel20_c14_033`) drifted into slow 30–75 day trend holds when optimizing after `5 bp/side` fees. This study directly targets **short bursts of volatility** (`24h–48h` holds, flat `65%–78%` of the time per coin) under exact `trim.so` simulation (`lev = 5`, true 29-day warmup with zero cold-start artifact, `base` = `1m` lag + `5 bp/side` taker fee + `base_slip`), keeping **2022 (`LUNA / 3AC / FTX`: BTC −64%, ETH −68%, SOL −94%) strictly blind out-of-sample**.

## Pipeline
1. **`burst_diag.py` → `burst_diag.csv`**: Scanned 72 strictly causal `1h` volatility-burst triggers (`18` triggers × `4` regimes: raw, `sma7d`, `dboth`, `room_1h`) on `2023–2026`.
   - Raw `burst4h_20` (`4h > 2.0σ` + `4h vol > 2.0×` 7d median) averaged `+4.1 bp` at `+24h`. Gating by causal regime jumped edge `5×–8×`: `burst4h_20__room` (`n = 5,613`) `+21.9 bp` (`t = 3.55`) at `+24h` and `+80.2 bp` (`t = 9.32`) at `+48h`; `burst4h_20__dboth` (`n = 4,121`) `+33.4 bp` (`t = 4.51`) at `+24h` and `+94.3 bp` (`t = 9.01`) at `+48h`.
   - Counter-trend `sync5_fade__dboth` (`n = 3,394`) averaged `+32.1 bp` (`54.1%` win, `t = 4.68`) at `+24h`.
2. **`burst_run.py` → `burst_summary.csv`, `audit.csv.gz`**: Audited 20 raw fixed-weight (`0.75–1.00/coin`, cap `4.0×`) burst strategies (`60` `base` accounts, `max_err = 5.17e-10`, `max_inv = 0`, `0` dead). `b4_rm_48h` hit `+176.3%` CAGR @ 5 bp (`35.5 bp` BE), but un-scaled `4.0×` weights on 6 correlated coins during flash moves pushed peak gross to `5.39×` and caused `−81.7%` stress DD (`0/20` all-3-pos).
3. **`burst_risk_sized.py` → `burst_risk_summary.csv`**: Replaced fixed weights with strictly causal `baskets.risks` (30d p90 tail-shock inverse sizing) + `1/σ` or Kelly `1/σ²` vol-targeting locked at entry (zero intra-trade churn), capped at `1.8×–3.0×` target gross. Jumped to **`21/27` all-3-pos**, `0` dead, `0` trims, `gmax ≤ 2.96×`, with `rb_b4rm_48h_kel` reaching `+183.0%` CAGR @ 5 bp (`−42.7%` DD, `Calmar 4.29`, `41.7 bp` BE) on `2023–2026`.
4. **`burst_oos.py` → `burst_5yr_oos_summary.csv`, `audit_frozen.csv.gz`**: Froze all parameters and ran **blind 2022 OOS** (`2022-01-01 → 2022-12-31`, 29d Dec 2021 warmup) + full 5-year true-warmup calendar audit (`57/57` `base` accounts verified, `max_err = 1.10e-09`, `max_inv = 0`, `0` dead).
5. **`check_robustness.py`**: Confirmed `0` forced trims, `0` brakes, `0` invalid, `0` dead across all `76` (`19 × 4`) accounts, plus `+1h/+2h/+4h` execution-delay and 6-coin Leave-One-Out (LOO) checks.
6. **`build_replay.py` → `replay.html`**: Full-element interactive replay (all 6 coins, exact shaded PnL triangles, 5 zero-warmup MAs, rebalance ticks, `▲/▼/◆` markers, `ZigZag(2%)` ex-post oracle, before/after-fee tooltips, clickable All Trade Legs table, 5-year Win/Loss histograms, 4-window Equity & Underwater DD including blind 2022 OOS, worst DD episodes, and full 5-year summary table).

## Headline Results (`5 bp/side` taker + `base_slip` + `1m` lag, true 29d warmup, `lev = 5`)

| Rule | ML? | Coin Flat | Tr/yr | Avg / Peak Gross | **2022 OOS** (DD) | 2023 | 2024 | 2025 | 2026 | 5-yr @ 2bp | **5-yr @ 5bp** | 5-yr @ 10bp | Worst 5y DD | **5-yr Calmar** | BE bp |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `hybrid_burst_kel50` | 50% | 0.2% | 397 | `0.70 / 3.20×` | **`+78.8%`** (`−22.7%`) | `+152.8%` | `+119.4%` | `+105.2%` | `+178.1%` | `+149.0%` | **`+130.9%`** | `+103.9%` | `−27.4%` | **`4.78`** | `43.7` |
| `rb_b4rm_48h_kel` | **0** | **65.4%** | 364 | `0.80 / 3.02×` | **`+113.7%`** (`−35.8%`) | `+232.3%` | `+258.1%` | `+163.5%` | `+70.0%` | `+197.2%` | **`+167.0%`** | `+122.8%` | `−42.7%` | **`3.91`** | `41.1` |
| `rb_b4rm_48h_kel_05x` | **0** | **65.4%** | 364 | `0.40 / 1.40×` | **`+51.4%`** (`−19.3%`) | `+91.2%` | `+98.2%` | `+67.6%` | `+42.0%` | `+80.9%` | **`+72.0%`** | `+58.2%` | `−22.3%` | **`3.23`** | `41.9` |
| `kelly_p20_ref` *(bench)* | Yes | 0.4% | 380 | `0.64 / 3.81×` | `+43.6%` (`−23.6%`) | `+86.2%` | `+30.1%` | `+47.5%` | `+322.1%` | `+99.2%` | `+89.2%` | `+76.0%` | `−28.6%` | `3.12` | `58.7` |
| `rb_blend_rm_s5_k` | **0** | 41.7% | 527 | `0.69 / 2.96×` | `+43.8%` (`−26.4%`) | `+207.5%` | `+119.1%` | `+123.3%` | `+70.2%` | `+130.8%` | `+111.2%` | `+82.2%` | `−36.2%` | `3.07` | `35.2` |
| `rb_b4rm_24h_kel` | **0** | **78.0%** | 451 | `0.59 / 2.93×` | `+59.5%` (`−31.5%`) | `+93.5%` | `+115.5%` | `+94.6%` | `+22.3%` | `+105.6%` | `+77.3%` | `+39.5%` | `−49.4%` | `1.57` | `20.1` |
| `rb_b4rm_48h_2x` *(no Kelly)* | **0** | 65.4% | 364 | `0.57 / 2.86×` | `+36.5%` (`−41.8%`) | `+74.6%` | `+153.8%` | `+74.9%` | `+35.5%` | `+86.2%` | `+73.7%` | `+57.0%` | `−48.4%` | `1.52` | `36.2` |
| `rb_b4rm_12h` *(12h hold)* | **0** | 86.9% | 545 | `0.22 / 2.83×` | `−26.4%` (`−45.5%`) | `+27.6%` | `+68.6%` | `+25.4%` | `−17.8%` | `+21.7%` | `+10.7%` | `−2.2%` | `−45.5%` | `0.24` | `10.8` |

- **16/19 positive in blind 2022 OOS @ 5 bp; 15/19 positive in all 5/5 calendar years.**
- **Daily return correlation (`n = 1,760d`):** `corr(rb_b4rm_48h_kel, kelly_p20_ref) = 0.568`, `corr(rb_b4rm_48h_kel, rb_s5db_48h) = 0.391`.
- **Execution delay on `rb_b4rm_48h_kel` (`+1m / +1h / +2h / +4h`, 5 bp):**
  - `2022 OOS`: `+113.7% / +104.9% / +115.5% / +127.1%`
  - `older`: `+1090.3% / +1193.0% / +980.0% / +686.8%`
  - `middle`: `+163.5% / +178.5% / +159.7% / +142.5%`
  - `recent`: `+70.0% / +63.2% / +88.5% / +92.6%`
- **Leave-One-Coin-Out (`rb_b4rm_48h_kel`, 5 bp):** `24/24` positive across all 4 windows and all 6 dropped coins (2022 OOS ranges from `+67%` without DOGE to `+109%` without BTC).

## Exact Rule (`rb_b4rm_48h_kel`, strictly causal & position-independent)
- **Trigger (1h closed bar):** `|ret4h| / (vol168h × 2) > 2.0` AND `vol4h > 2.0 × 4 × median168h(vol1h)`.
- **Regime filter:** Direction matches `room_1h = sign(r_long − r_short)` from `baskets.risks` (30d p90 downside vs upside daily tail-shock).
- **Hold:** Fixed `48h` non-overlapping per coin (ignores new signals while active; no reliance on account equity/fills/positions).
- **Entry risk-size (locked at entry):** `r_dir × 2.5 × clip((0.65 / vol_ann_avg)², 0.10, 2.0)`, portfolio gross capped at `2.5×`.

## Caveats & Negative Findings
- `2023–2026` are in-sample; only `2022` is strictly blind OOS.
- `12h` holds (`rb_b4rm_12h`) failed in blind 2022 (`−26.4%`) and 2026 (`−17.8%`) after `5 bp/side` fees (`BE = 10.8 bp`).
- `dboth`-gated (`1D SMA16/SMA32`) variants lagged sudden reversals in 2022 (`rb_b4db_48h`: `−8.4%`, `rb_s5db_48h`: `−15.4%`).
- `ZigZag(2%)` in `replay.html` is an ex-post (hindsight) visual benchmark only.
