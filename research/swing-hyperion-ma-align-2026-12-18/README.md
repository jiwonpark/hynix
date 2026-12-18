# Hyperion MA-Alignment Study (`2026-12-18`)

Strictly **offline** crypto perpetuals research (`BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, BNBUSDT, DOGEUSDT`, Binance USDⓈ-M cross-margin, max `5×` leverage, true 29-day warmup, **blind 2022 OOS** `LUNA/3AC/FTX`). No live credentials, no deployment, no live orders.

- **Interactive Replay:** `replay.html` (10 strategies, full canonical template with 5 zero-warmup MAs, shaded PnL triangles, `ZigZag(2%)` ex-post oracle, cursor-anchored round `%` & `Δt` gridlines, before/after-fee tooltips, 4-window equity & underwater drawdown, clickable trade-leg table, top 10 worst drawdown episodes).
  - Local viewer URL: `http://127.0.0.1:8743/swing-hyperion-ma-align-2026-12-18/replay.html`

---

## 1. What We Tested (All 3 Hyperion MA-Alignment Ideas + Chart Ribbon)

1. **Hyperion Strict MA Stack (`MA7 / MA24 / MA60` — `Price > MA7 > MA24 > MA60` vs `<`)** from `backend/lighter_strategy.py` (`evaluate_ma_stack_signals`) & `backend/server.py` (`exit_ma_alignment`):
   - Both **trend-following** (buy rising stack, short falling stack) and **contrarian / dip-buy** (Hyperion Tab 3/5's original mode: buy bearish stack, exit on bullish stack or `MA7/MA24` cross, plus `MA7 − MA24` inflection hook `check_ma_diff_hook`).
   - Single-TF (`15m`, `1h`, `4h`) and dual-TF (`5m+1h`, `15m+1h`, `1h+4h`, `1h+1d`, `4h+1d`).
   - Exits: hold while intact (`_hold`), hold until opposite stack (`_opp`), `MA7/MA24` cross (`_x724`), and fixed `48h/72h`.
2. **Hyperion Tab 12 Multi-Timeframe Alignment** (`docs/tab12-eth-mtf-alignment-2026-12-01.md`): close vs `SMA20` / `EMA20` agreeing across 3 timeframes (`5m+1h+1d`, `15m+1h+1d`, `1h+4h+1d`).
3. **Hyperion Macro MA Slope (`hourly_macro_alignment`):** consecutive rising/falling `MA60` on `1h` / `4h` and `EMA60` 12-bar slope.
4. **Chart Ribbon Alignment & Burst Gates:** 3/4/5-MA strict ribbons (`EMA12 / EMA48 / SMA7d / SMA16d / SMA28d`), continuous pairwise alignment score, **market-neutral** top-2/bottom-2 ribbon alignment (`rib_mn_24h` / `rib_mn_72h`, `sum(w) == 0`), and using the 3-MA ribbon to gate the `+8%` burst sniper (`b4_gate_rib3_1m` / `b4_rm_rib3_1m`).

**Protocol:**
- **Phase 1 ([ma_align_scan.py](ma_align_scan.py)):** 63 variants scanned strictly on **2023–2026** (`older`, `middle`, `recent`) at `5 bp/side` — blind 2022 was untouched. Full table: [dev_scan_63.csv](dev_scan_63.csv).
- **Phase 2 ([ma_align_oos.py](ma_align_oos.py)):** 18 frozen candidates (including 5 exact Hyperion classics for honest baseline comparison) + 4 benchmarks + 3 pre-specified blends evaluated across **all 5 years including blind 2022 OOS** at exact `0 / 2 / 5 / 10 bp/side` fees (`lag = 1m`, `lev = 5`, `0` forced trims, `0` dead across all 25 rules). Full table: [oos_5yr_summary.csv](oos_5yr_summary.csv).

---

## 2. Frozen 5-Year OOS Results (`5 bp/side`, `0` forced trims, `0` dead)

| Rule | What It Is | 2022 OOS (DD) | 2023 | 2024 | 2025 | 2026 | 5-Yr Avg (0 / 2 / 5 / 10 bp) | Worst DD | Calmar | Peak | BE bp | Corr vs `tp_8p` |
|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|
| **`hyb_4way_ribmn`** *(default)* | `40% tp8_b_05_30 + 30% kelly_p20 + 15% mn_mom_7d + 15% rib_mn_72h` | `+69.7%` (`-18.6%`) | `+178.4%` | `+156.9%` | `+97.6%` | `+110.1%` | `+150.5 / +140.1 / +125.4 / +102.2%` | **`-20.0%`** | **`6.27`** | **`2.14×`** | `49.8` | `0.91` |
| `hyb_3way_mn` | Prior #1 (`45% b30 + 35% kel + 20% mn_mom_7d`) | `+73.4%` (`-20.1%`) | `+202.8%` | `+160.1%` | `+97.8%` | `+141.0%` | `+167.0 / +155.0 / +137.7 / +111.5%` | `-22.0%` | **`6.27`** | `2.49×` | `48.7` | `0.92` |
| `tp_8p_1m` | Prior pure burst sniper (`+8%` 1m TP / `48h`, `0` ML) | **`+145.9%`** (`-31.1%`) | `+348.4%` | `+284.0%` | `+267.3%` | `+123.1%` | `+307.5 / +277.0 / +236.4 / +179.0%` | `-41.5%` | `5.70` | `3.73×` | `44.5` | `1.00` |
| `b4_rm_rib3_1m` | Burst `+8%` + `room_1h` + 3-MA ribbon gate (`0` ML) | `+72.7%` (`-40.2%`) | `+294.8%` | `+197.5%` | `+263.9%` | `+148.8%` | `+239.8 / +221.3 / +194.8 / +156.6%` | `-40.2%` | `4.85` | `3.92×` | `50.5` | `0.92` |
| `b4_gate_rib3_1m` | Burst `+8%` + pure 3-MA ribbon (no `room_1h`!, `0` ML) | `+70.6%` (`-41.6%`) | `+217.4%` | `+294.9%` | `+211.4%` | `+121.9%` | `+233.4 / +211.7 / +181.8 / +138.1%` | `-41.6%` | `4.37` | `3.92×` | `45.0` | `0.87` |
| `ms_1h4h_ema_kel` | Hyperion `1h+4h EMA 7/24/60` (opp exit, Kelly, `0` ML) | `+26.0%` (`-38.1%`) | `+78.1%` | `+134.5%` | `+13.1%` | `+274.0%` | `+97.1 / +94.6 / +90.3 / +83.7%` | `-41.7%` | `2.17` | `3.22×` | **`125.1`** | `0.59` |
| `rib4_kel` | 4-MA chart ribbon `12/48/7d/16d` (Kelly, `0` ML) | **`+85.6%`** (`-29.7%`) | `+43.2%` | `+146.8%` | `+21.7%` | `+127.5%` | `+109.0 / +98.4 / +82.4 / +58.6%` | `-40.3%` | `2.04` | `3.12×` | `30.8` | `0.68` |
| `ms_1h4h_kel` | Hyperion `1h+4h SMA 7/24/60` (opp exit, Kelly, `0` ML) | `+63.7%` (`-28.7%`) | `+71.6%` | `+108.4%` | `+12.6%` | `+163.9%` | `+87.0 / +84.6 / +80.8 / +75.3%` | `-47.9%` | `1.69` | `3.13×` | `108.5` | `0.53` |
| `mtf_1h4h1d_kel` | Tab 12 3-TF moved to `1h+4h+1d` (opp exit, Kelly) | `+41.2%` (`-38.9%`) | `+30.7%` | `+188.7%` | `-13.8%` | `+283.7%` | `+89.3 / +85.9 / +81.3 / +73.7%` | `-51.8%` | `1.57` | `3.00×` | `113.3` | `0.55` |
| **`rib_mn_72h`** | Market-Neutral 5-MA ribbon (rebal 72h, `sum(w)=0`, `0` ML) | **`+53.0%`** (`-30.6%`) | `+29.0%` | `+117.8%` | `+51.4%` | `-29.6%` | `+46.2 / +42.6 / +37.1 / +28.0%` | `-36.0%` | `1.03` | `2.76×` | `39.5` | **`0.08`** |
| `ms_1h4h_ema_opp` | Hyperion `1h+4h EMA 7/24/60` (plain inv-vol, no Kelly) | `-24.4%` (`-65.4%`) | `+33.3%` | `+86.6%` | `+10.8%` | `+94.1%` | `+39.6 / +37.0 / +33.6 / +26.7%` | `-65.4%` | `0.51` | `2.20×` | `47.1` | `0.48` |
| `slope_1h_60` | Exact `hourly_macro_alignment` (`1h MA60` slope) | `-27.0%` (`-61.5%`) | `-78.8%` | `-5.6%` | `-40.0%` | `-68.9%` | `+3.5 / -25.2 / -52.6 / -76.6%` | `-91.8%` | `-0.57` | `1.78×` | `-0.0` | `0.55` |
| `dip_5m1h_opp` | Hyperion contrarian dip-buy `5m+1h` stack | `-61.5%` (`-79.5%`) | `-8.0%` | `-73.7%` | `-54.0%` | `-53.2%` | `-46.4 / -50.0 / -55.6 / -62.2%` | `-80.4%` | `-0.69` | `3.61×` | `-13.0` | `-0.53` |
| `ms_5m1h_hold` | Exact Hyperion `5m+1h` stack (hold while intact) | `-97.5%` (`-97.7%`) | `-96.7%` | `-52.5%` | `-95.6%` | `-96.0%` | `-22.3 / -81.2 / -94.7 / -96.5%` | `-98.4%` | `-0.96` | `1.56×` | `-0.4` | `0.17` |
| `mtf_5m1h1d_tab12` | Exact Hyperion Tab 12 `5m+1h+1d` `SMA20` | `-98.1%` (`-98.1%`) | `-98.1%` | `-20.2%` | `-97.4%` | `-97.8%` | `-15.0 / -87.2 / -96.1 / -96.7%` | `-98.5%` | `-0.98` | `1.73×` | `-0.1` | `0.28` |

---

## 3. Key Takeaways
1. **New lowest full-size drawdown (`-20.0%`):** Adding 15% of the uncorrelated **Market-Neutral 5-MA Ribbon** (`rib_mn_72h`, `corr = 0.08` vs `tp_8p_1m`) yields `hyb_4way_ribmn`: `+125.4%/yr`, **`-20.0%` worst 5-yr DD** (`-18.6%` in 2022), **`2.14×` peak gross**, **`Calmar 6.27`** (tied #1 with `hyb_3way_mn`, which runs slightly hotter at `+137.7%/yr`, `-22.0%` DD, `2.49×` peak).
2. **Hyperion's exact `MA7/24/60` idea works *only* with 3 fixes:** (a) trade **with** the stack instead of buying bearish dips, (b) move up from `5m` to **`1h + 4h`**, and (c) **hold until the opposite stack forms** instead of jumping out every time the stack flickers. With `baskets.risks × Kelly` sizing, `ms_1h4h_ema_kel` hit `+90.3%/yr` (`5/5` pos, **`BE 125.1 bp`** = `25×` normal fees!) with zero ML. Without Kelly sizing (`ms_1h4h_ema_opp`), it still made `+33.6%/yr` over 5 years but lost `-24.4%` in blind 2022.
3. **Burst sniper is not reliant on `room_1h`:** Replacing `room_1h` completely with the 3-MA chart ribbon (`b4_gate_rib3_1m`) still produced `+181.8%/yr` (`5/5` pos, `+70.6%` in blind 2022), though `tp_8p_1m` (`+236.4%/yr`, `+145.9%` in 2022, `Calmar 5.70`) stays ahead.
4. **Original Hyperion 5m & dip-buy stacks fail before fees:** All 4 (`mtf_5m1h1d_tab12`, `ms_5m1h_hold`, `dip_5m1h_opp`, `dip_1h_x724`) were `0/5` positive and lost money even at `0 bp` fees (`-15%` to `-46%/yr`).

---

## 4. Integrity
All files are hashed in `manifest.sha256` (`shasum -a 256 -c manifest.sha256`).
