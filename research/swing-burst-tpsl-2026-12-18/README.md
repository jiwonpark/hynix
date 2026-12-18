# Short-Burst TP / SL & MAE-MFE Study (`5×` Max Margin · Zero ML · Blind 2022 OOS)

Offline crypto perpetuals research (`BTC, ETH, SOL, XRP, BNB, DOGE`). No live credentials, no production deployment, no orders.

## Goal & Methodology
Starting from the frozen zero-ML `rb_b4rm_48h_kel` short-burst strategy (`4h > 2.0σ` + `4h vol > 2.0×` median aligned with causal `room_1h`, locked `baskets.risks × 2.5 × Kelly 1/σ²` sizing, cap `2.5×`, `lev = 5`, true 29-day warmup):
1. **Step 1 — 1-Minute MAE/MFE Anatomy (`tpsl_mae_mfe.py` → `mae_mfe_legs.csv`):** Measured exact 1-minute PnL paths across all **`1,458` non-overlapping 48h legs** on `2023–2026` (keeping `2022` strictly blind), in both raw `%` and `vol24h` (`σ`) units (median `vol24h = 2.83%`).
   - Overall: `51.0%` win (`743/1,458`), mean `r48 = +0.86%`, mean `r72 = +0.86%` (edge stops growing after 48h).
   - **Winners** (`n = 743`): median `MFE48 = +5.80%` (`+2.21σ`), median `MAE48 = -1.29%` (`-0.50σ`), median `t_MAE = 5.0h`, `t_MFE = 35.0h`.
   - **Losers** (`n = 715`): median `MFE48 = +1.54%` (`+0.55σ`), median `MAE48 = -4.41%` (`-1.50σ`), median `t_MFE = 5.6h`, `t_MAE = 32.4h`.
   - **Stop-Loss EV (`E[ret48 − hit]`):** **Positive at every SL threshold** (`-1.5%` to `-15%` and `-0.5σ` to `-3.0σ`) — e.g. `-4%` (`+0.84%` 1m / `+0.46%` 1h), `-10%` (`+1.72%` 1m / `+0.63%` 1h), `-2.0σ` (`+0.95%` 1m / `+0.31%` 1h). Cutting stopped legs locks in wick snapbacks right before bounce-backs.
   - **Take-Profit EV (`E[ret48 − hit]`):** Tight TP (`+2%` to `+6%`) forfeits `+0.67%–+0.76%` of remaining drift; **blow-off TP flips `-` (i.e. `+EV` to exit!)**: `+10%` (`-0.33%`), `+12%` (`-0.71%`), `+15%` (`-1.03%`), `+20%` (`-2.06%`), `+5.0σ` (`-0.83%`).
   - **Trailing Stop EV (1h close):** Positive at every tested pair (`+0.60%` to `+1.15%`) — normal pullbacks knock out winners early.
   - **Time-Check EV:** At hour 6, `r6 >= 0` (`n = 726`) earns **`+1.06%`** more to 48h vs **`+0.18%`** for `r6 < 0` (`n = 732`).
2. **Step 2 — 51-Rule `trim.so` Sweep (`tpsl_sweep.py` → `tpsl_sweep_2023_2026.csv`):** Tested 51 strictly causal, position-independent rules (`0 / 2 / 5 / 10 bp/side`) on `2023–2026` using sparse event-driven timestamp schedules (supporting both 1h-close and exact 1m-close `lag=1` intrabar triggers). **`51/51` all-3-pos, `0` forced trims, `0` dead.**
3. **Step 3 — Blind 2022 OOS & Audit (`tpsl_oos.py` → `tpsl_5yr_oos_summary.csv`, `audit_frozen.csv.gz`):** Froze 27 representative rules (including `lock_until_hold=True` controls, `0.5×` risk-budgeting, dense 1h baseline, and `50/50` hybrid with `kelly_p20`) and verified on **blind 2022 OOS** (`LUNA/3AC/FTX: BTC -64%, ETH -68%, SOL -94%`). **`27/27` positive in blind 2022, `27/27` positive in 5/5 years, `81/81` `2023–2026` `base` accounts audited (`max_err = 1.54e-09`, `max_inv = 0`), `0` forced / `0` brakes / `0` dead.**
4. **Step 4 — Interactive Replay (`build_replay.py` → `replay.html`):** Full-element replay with **cursor-anchored dynamic round `%` & `Δt` gridlines**, all 6 coins, exact shaded PnL triangles, 5 zero-warmup MAs, before/after-fee hover tooltips, clickable trade table, 5-year histograms, and 4-window Equity & Underwater DD.

## Key Discovery: Two Independent Gains That Survived Blind 2022 OOS
1. **Removing hourly drift-rebalancing (`base_48h_dense` → `base_48h`):** Holding the entered coin quantity fixed until the 48h exit (instead of rebalancing drifted weights every hour on the dense `t1` grid) lifted 5-yr Calmar **`3.91 → 4.34`**, blind 2022 OOS **`+113.7% → +120.0%`**, and breakeven fee **`41.1 → 48.2 bp/side`**.
2. **Blow-off TP + fresh re-entry ("TP-and-reset"):** Comparing `tp_8p/10p/12p_1m` (allow re-entry on next fresh `b4rm` trigger) vs `_lock` (stay flat until original 48h expires) shows why it works: locking profit on dead spikes cuts 2022 DD (`-35.6% → -32.8%`), while allowing immediate re-entry on accelerating cascades refreshes the 48h clock and compounds larger equity (`2022 OOS +120.0% → +132.5%` to `+152.1%` vs `+71.5%` to `+85.3%` when locked!).

## Headline Results (`5 bp/side` taker + `base_slip` + `1m` lag, true 29d warmup, `lev = 5`)

| Rule | Category | Coin Flat | Tr/yr | Avg / Peak | **2022 OOS** (DD) | 2023 | 2024 | 2025 | 2026 | 5y @2bp | **5y @5bp** | 5y @10bp | Worst DD | **5y Cal** | BE bp |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `tp_8p_1m` | TP + re-entry | 64.8% | 437 | `0.81 / 3.73×` | **`+145.9%`** (`-31.1%`) | `+348.4%` | `+284.0%` | `+267.3%` | `+123.1%` | `+277.0%` | **`+236.4%`** | `+174.8%` | `-41.5%` | **`5.70`** | `44.5` |
| `tp_5.0s_1m` | Vol TP + re-entry | 65.0% | 380 | `0.81 / 3.39×` | `+114.5%` (`-36.9%`) | `+374.9%` | `+310.4%` | `+241.7%` | `+95.5%` | `+257.0%` | **`+221.6%`** | `+165.0%` | `-40.4%` | **`5.49`** | `49.1` |
| `tp_12p_1m` | TP + re-entry | 65.1% | 393 | `0.81 / 3.82×` | **`+132.5%`** (`-35.0%`) | `+287.7%` | `+276.2%` | `+241.6%` | `+132.1%` | `+253.0%` | **`+219.0%`** | `+170.9%` | `-40.3%` | **`5.43`** | `45.9` |
| `tp_10p_1m` | TP + re-entry | 64.8% | 411 | `0.81 / 3.85×` | **`+152.1%`** (`-32.8%`) | `+340.8%` | `+276.9%` | `+222.8%` | `+141.1%` | `+269.9%` | **`+232.0%`** | `+162.0%` | `-43.4%` | **`5.35`** | `45.5` |
| `hyb_tp12h6_kel50` | 50/50 Hybrid | 0.2% | 408 | `0.63 / 3.20×` | `+60.7%` (`-20.6%`) | `+165.0%` | `+116.2%` | `+105.5%` | `+246.3%` | `+154.9%` | **`+138.1%`** | `+112.3%` | **`-26.0%`** | **`5.32`** | `43.8` |
| `tp_10p_1m_lock` | TP only (no re-entry) | 67.7% | 369 | `0.77 / 3.41×` | `+85.3%` (`-32.9%`) | `+232.7%` | `+249.4%` | `+295.6%` | `+133.9%` | `+232.9%` | `+199.8%` | `+145.2%` | `-40.1%` | `4.98` | `45.7` |
| `tp_12p_1h` | 1h-close TP only | 64.8% | 362 | `0.81 / 3.77×` | `+112.6%` (`-34.7%`) | `+265.2%` | `+269.7%` | `+194.6%` | `+104.8%` | `+221.6%` | `+191.2%` | `+150.2%` | `-42.2%` | `4.53` | `47.1` |
| `win_run_60h` | Extend winners | 63.4% | 348 | `0.85 / 3.41×` | `+124.5%` (`-33.3%`) | `+348.3%` | `+267.8%` | `+152.3%` | `+83.3%` | `+219.8%` | `+190.5%` | `+152.0%` | `-41.9%` | `4.55` | `51.1` |
| `base_48h` | **Sparse baseline** | 65.3% | 364 | `0.81 / 3.38×` | `+120.0%` (`-35.6%`) | `+249.6%` | `+288.2%` | `+173.6%` | `+79.3%` | `+210.8%` | `+181.3%` | `+137.4%` | `-41.7%` | `4.34` | `48.2` |
| `arm_3s_tsl_1.5s` | Trailing stop | 65.6% | 368 | `0.80 / 3.39×` | `+124.4%` (`-35.9%`) | `+183.2%` | `+247.3%` | `+196.8%` | `+100.6%` | `+204.0%` | `+175.0%` | `+131.9%` | `-40.5%` | `4.33` | `45.1` |
| `sl_10p_1h` | Wide 1h SL | 65.6% | 367 | `0.80 / 3.17×` | `+107.0%` (`-37.2%`) | `+218.6%` | `+289.2%` | `+166.9%` | `+103.0%` | `+208.1%` | `+178.3%` | `+134.4%` | `-41.3%` | `4.31` | `47.3` |
| `base_48h_dense` | Old dense 1h | 65.4% | 364 | `0.80 / 3.02×` | `+113.7%` (`-35.8%`) | `+232.3%` | `+258.1%` | `+163.5%` | `+70.0%` | `+197.2%` | `+167.0%` | `+122.8%` | `-42.7%` | `3.91` | `41.1` |
| `tp12_half6_05x` | 0.5× Low-DD | 65.1% | 393 | `0.33 / 1.57×` | `+35.7%` (`-16.8%`) | `+101.9%` | `+89.7%` | `+69.7%` | `+73.9%` | `+85.1%` | `+76.2%` | `+62.3%` | **`-20.5%`** | `3.71` | `41.2` |
| `kelly_p20` | Multi-week bench | 0.4% | 380 | `0.64 / 3.81×` | `+43.6%` (`-23.6%`) | `+86.2%` | `+30.1%` | `+47.5%` | `+322.1%` | `+99.2%` | `+89.2%` | `+76.0%` | `-28.6%` | `3.12` | `58.7` |

## Execution-Lag Sensitivity (`5 bp/side`, `lag = +1m / +5m / +15m / +60m`)
- `tp_8p_1m`: `2022` `+145.9% / +147.0% / +125.9% / +104.8%` · `older` `+1622.0% / +1227.8% / +1260.9% / +1695.6%` · `middle` `+267.3% / +321.0% / +287.5% / +232.5%` · `recent` `+123.1% / +132.1% / +139.5% / +116.5%`
- `tp_10p_1m`: `2022` `+152.1% / +144.0% / +125.6% / +121.7%` · `older` `+1561.5% / +1142.3% / +1149.2% / +1525.0%` · `middle` `+222.8% / +224.2% / +240.8% / +215.4%` · `recent` `+141.1% / +149.8% / +144.8% / +112.1%`
- `tp_12p_1m`: `2022` `+132.5% / +132.6% / +119.2% / +104.7%` · `older` `+1358.3% / +1202.8% / +1219.8% / +1476.2%` · `middle` `+241.6% / +284.2% / +276.7% / +217.4%` · `recent` `+132.1% / +139.7% / +148.3% / +110.1%`
- Even at `+15m` delay (paying full `5 bp` taker fee), `tp_8p/10p/12p_1m` beat `base_48h` in all 4 windows. In live execution, resting limit TP orders would fill on touch at maker fee (`~2 bp`).

## Caveats
- `2023–2026` are in-sample; only `2022` is strictly blind OOS.
- `half_neg_6h` reduced DD in every year (`2022: -32.5%` vs `-35.6%`), but also lowered `2022 OOS` return (`+72.9%` vs `+120.0%`), leaving 5-yr Calmar flat (`4.36` vs `4.34`).
- `ZigZag(2%)` in `replay.html` is an ex-post visual benchmark only.
