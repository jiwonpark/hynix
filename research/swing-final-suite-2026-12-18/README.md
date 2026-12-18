# Final Strategy Suite — Risk Menu, Stress Audit, New Ideas & Paper-Bot Spec (`2026-12-18`)

Strictly **offline** crypto perpetuals research (`BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT, BNBUSDT, DOGEUSDT`, Binance USDⓈ-M cross-margin, max `5×` leverage, true 29-day warmup, **blind 2022 OOS** `LUNA/3AC/FTX`). No live credentials, no deployment, no live orders.

- **Interactive Master Replay:** `replay.html` (8 strategies, 1h candles, shaded PnL triangles, 5 zero-warmup MAs, `ZigZag(2%)` ex-post oracle, cursor-anchored round `%` & `Δt` gridlines, before/after-fee tooltips, 4-window equity & underwater drawdown, clickable trade-leg table, top 10 worst drawdown episodes).
  - Local viewer URL: `http://127.0.0.1:8743/swing-final-suite-2026-12-18/replay.html`
- **Paper-Trading Spec & Reference Code:** [BOT_SPEC.md](BOT_SPEC.md) · [paper_signal_engine.py](paper_signal_engine.py)

---

## 0. Master Replay Lineup (`5 bp/side`, `0` forced trims, `0` dead)

Source: [final_suite_summary.csv](final_suite_summary.csv)

| Strategy | What It Is | 2022 OOS (DD) | 2023 | 2024 | 2025 | 2026 | 5-Yr Avg (2bp / 5bp) | Worst 5-Yr DD | Calmar | Peak Gross | BE Fee |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`hyb_3way_mn`** *(default)* | `45%` No-Chase Burst + `35%` `kelly_p20` + `20%` Market-Neutral (`mn_mom_7d`) | **`+73.4%`** (`-20.1%`) | `+202.8%` | `+160.1%` | `+97.8%` | `+141.0%` | `+155.0%` / **`+137.7%`** | **`-22.0%`** | **`6.27`** | **`2.49×`** | `48.7 bp` |
| `tp8_b_05_30` | No-Chase Burst (`0.5–3.0σ` past `EMA48`, `+8%` TP / `48h`, `0` ML) | `+103.6%` (`-36.7%`) | `+477.8%` | `+380.6%` | `+163.7%` | `+123.4%` | `+269.9%` / `+233.5%` | `-38.7%` | `6.04` | `3.58×` | `56.1 bp` |
| `hyb_tp8_kel50` | `50%` `tp_8p_1m` + `50%` `kelly_p20` | `+88.8%` (`-21.9%`) | `+187.9%` | `+130.1%` | `+140.7%` | `+212.3%` | `+177.2%` / `+156.6%` | `-26.8%` | `5.84` | `3.31×` | `44.4 bp` |
| `tp_8p_1m` | Short-Burst Sniper (`+8%` 1m TP / `48h`, `0` ML) | **`+145.9%`** (`-31.1%`) | `+348.4%` | `+284.0%` | `+267.3%` | `+123.1%` | `+277.0%` / **`+236.4%`** | `-41.5%` | `5.70` | `3.73×` | `44.5 bp` |
| `hyb_tp8_05x` | Half-size `hyb_tp8_kel50` (`0.50×`) | `+39.1%` (`-11.4%`) | `+75.4%` | `+53.9%` | `+58.1%` | `+82.3%` | `+69.6%` / `+63.9%` | **`-14.1%`** | `4.53` | `1.54×` | `47.1 bp` |
| `tp8_033x` | One-third size `tp_8p_1m` (`0.33×`) | `+37.0%` (`-11.0%`) | `+69.4%` | `+60.5%` | `+57.3%` | `+39.2%` | `+60.3%` / `+54.5%` | **`-14.7%`** | `3.72` | **`0.98×`** | `43.7 bp` |
| `mn_mom_7d` | Market-Neutral Top-2 / Bottom-2 7d momentum (rebal 3d, `0` ML) | `+67.2%` (`-27.5%`) | `+56.1%` | `+103.9%` | `+44.0%` | `-15.6%` | `+54.3%` / `+47.3%` | `-33.7%` | `1.40` | `2.12×` | `36.5 bp` |
| `kelly_p20` | Prior baseline trend/regime blend | `+43.6%` (`-23.6%`) | `+86.2%` | `+30.1%` | `+47.5%` | `+322.1%` | `+99.2%` / `+89.2%` | `-28.6%` | `3.12` | `3.81×` | `58.7 bp` |

> **Honest caveat:** `hyb_3way_mn` achieves the lowest full-size drawdown (`-22.0%`) and highest Calmar (`6.27`), using only `2.49×` peak gross. However, on blind 2022 alone, the simpler `tp_8p_1m` (`+145.9%`) and `hyb_tp8_kel50` (`+88.8%`) stayed ahead because adding the `EMA48` no-chase band trimmed 2022's extreme crash moves.

---

## 1. Track 1 — Risk-Sizing Menu, Long/Short Split & Stress Audit

Script: [risk_and_stress.py](risk_and_stress.py) (all runs: `0` forced trims, `0` dead).

### Risk-Sizing Menu (`5 bp/side`) — [risk_sizing.csv](risk_sizing.csv)
32 configs tested (`0.20×` to `1.00×` across 4 strategies). Selected comfort tiers:

| Target Worst Drop | Strategy & Size | 5-Yr Avg/Yr | Worst 5-Yr DD | 2022 OOS | Peak Gross | Calmar |
|---|---|---:|---:|---:|---:|---:|
| `~ -10%` | `hyb_b0525_kel50 @ 0.40×` | `+47.7%` | `-10.7%` | `+27.1%` | `1.21×` | `4.45` |
| `~ -10%` | `hyb_tp8_kel50 @ 0.33×` | `+38.9%` | `-9.7%` | `+24.8%` | `1.01×` | `4.02` |
| `~ -10%` | `tp8_b_05_30 @ 0.25×` | `+38.2%` | `-10.9%` | `+21.2%` | `0.69×` | `3.52` |
| `~ -14%` | `hyb_b0525_kel50 @ 0.50×` | `+63.8%` | `-13.3%` | `+35.0%` | `1.52×` | `4.78` |
| `~ -14%` | `hyb_tp8_kel50 @ 0.50×` | `+63.9%` | `-14.1%` | `+39.1%` | `1.54×` | `4.53` |
| `~ -14%` | `tp_8p_1m @ 0.33×` | `+54.5%` | `-14.7%` | `+37.0%` | `0.98×` | `3.72` |
| `~ -20%` | `hyb_b0525_kel50 @ 0.80×` | `+116.5%` | `-20.8%` | `+61.2%` | `2.51×` | `5.60` |
| `~ -20%` | `tp8_b_05_30 @ 0.50×` | `+89.8%` | `-20.7%` | `+46.3%` | `1.55×` | `4.34` |
| `~ -20%` | `tp_8p_1m @ 0.50×` | `+91.6%` | `-21.8%` | `+60.7%` | `1.58×` | `4.20` |
| Full (`1.00×`) | `hyb_b0525_kel50` | `+155.9%` | `-25.5%` | `+79.4%` | `3.19×` | `6.12` |
| Full (`1.00×`) | `hyb_tp8_kel50` | `+156.6%` | `-26.8%` | `+88.8%` | `3.31×` | `5.84` |
| Full (`1.00×`) | `tp8_b_05_30` | `+233.5%` | `-38.7%` | `+103.6%` | `3.58×` | `6.04` |
| Full (`1.00×`) | `tp_8p_1m` | `+236.4%` | `-41.5%` | `+145.9%` | `3.73×` | `5.70` |

### Long vs. Short Split (`5 bp/side`) — [long_vs_short.csv](long_vs_short.csv)
Nearly dead-even ~50/50 contribution from both sides:
- `tp_8p_1m`: `long_only` **`+84.1%/yr`** (`4/5` pos, 2026 `-13.3%`, DD `-43.5%`) · `short_only` **`+79.0%/yr`** (**`5/5` pos**, DD `-39.1%`).
- `tp8_b_05_30`: `long_only` **`+87.7%/yr`** (`4/5` pos, 2026 `-2.7%`, DD `-31.6%`) · `short_only` **`+75.9%/yr`** (**`5/5` pos**, DD `-40.9%`).
- `hyb_tp8_kel50`: `long_only` **`+64.4%/yr`** (**`5/5` pos**, DD `-28.3%`) · `short_only` **`+54.7%/yr`** (**`5/5` pos**, DD `-26.2%`).

### Exact Fee Ladder (`0 → 20 bp/side`) — [fee_ladder.csv](fee_ladder.csv)
- `tp_8p_1m`: `0bp +307.5%` · `2bp +277.0%` · `5bp +236.4%` · `10bp +179.0%` · `15bp +130.2%` · `20bp +89.6%` (`Cal 1.65`).
- `tp8_b_05_30`: `5bp +233.5%` · `10bp +181.8%` · `20bp +99.6%` (`Cal 1.89`, `5/5` pos even at `20 bp`!).
- `hyb_tp8_kel50`: `5bp +156.6%` · `10bp +125.3%` · `20bp +73.8%` (`Cal 2.36`, `5/5` pos).
- `hyb_b0525_kel50`: `5bp +155.9%` · `10bp +127.0%` · `20bp +79.9%` (`Cal 2.59`, `5/5` pos).

### Execution Delay Ladder (`+1m → +4h`, `5 bp/side`) — [delay_ladder.csv](delay_ladder.csv)
- `tp_8p_1m`: `+1m +236.4%` · `+5m +230.9%` · `+15m +223.0%` · `+1h +218.0%` · **`+4h +161.9%`** (`2022 +120.8%`).
- `tp8_b_05_30`: `+1m +233.5%` · `+1h +207.5%` · **`+4h +160.4%`** (`2022 +89.3%`).
- `hyb_tp8_kel50`: `+1m +156.6%` · `+1h +149.2%` · **`+4h +126.0%`** (`2022 +77.0%`).

### Leave-One-Coin-Out (`6/6` positive, `5/5` yrs) — [loo_audit.csv](loo_audit.csv)
- `tp_8p_1m`: dropping any single coin leaves **`+155.7%`** (`-BTC`) to **`+235.2%`** (`-XRP`) per year (`2022`: `+83.3%` to `+141.7%`).
- `tp8_b_05_30`: **`+154.5%`** (`-BTC`) to **`+239.6%`** (`-XRP`) per year (`2022`: `+64.9%` to `+99.9%`).

---

## 2. Track 2 — Two New Ideas: 15-Minute Breakouts & Market-Neutral Relative Strength

Script: [new_ideas.py](new_ideas.py) · Full table: [new_ideas_5yr.csv](new_ideas_5yr.csv) (24 rules).

1. **Market-Neutral Cross-Coin Relative Strength (`sum(w) == 0`, zero net market bet):**
   - **`mn_mom_7d`** (long top-2 winners, short bottom-2 losers over prior 7d, rebalance every 3d, gross `1.5×`, zero ML/room_1h): **`2022 +67.2%`**, `+56.1%`, `+103.9%`, `+44.0%`, `-15.6%` → **`5-yr +47.3%/yr`** (`+54.3%` @ 2bp), `DD -33.7%`, `Calmar 1.40`, `BE 36.5 bp`, **`corr(tp_8p_1m) = +0.206`**.
   - **`mn_vmom_7d`** (volatility-adjusted `ret7d/vol`): **`5/5` positive** (`+39.1%, +19.5%, +61.3%, +73.8%, +1.6%`), `5-yr +38.1%/yr`, `DD -35.6%`, `Calmar 1.07`, `BE 27.4 bp`, `corr = +0.111`.
   - Reversed mean-reversion (`mn_rev_7d`): **`-50.4%/yr`** (`-45.9%` @ 0bp) — confirms cross-sectional momentum, not reversion.
2. **15-Minute Fast Breakouts:**
   - `4h` holds (`m15_1bar_4h`, `m15_1h_4h`) fail after fees: `+6.4%` / `-2.0%` even at `2 bp` maker (`-18.3%` / `-26.2%` @ 5bp).
   - `24h` (`m15_1h_24h`) works at `2 bp` (`+111.9%`, `+75.3%` @ 5bp) but suffers `-65.4%` DD and `+0.731` correlation with `tp_8p_1m`.
   - `48h` (`m15_1h_48h`) hits `+153.9%/yr` @ 5bp (`-64.6%` DD, `Cal 2.38`, `corr 0.781`) — strictly worse than the 1-hour `tp_8p_1m` engine.

---

## 3. Track 3 — Paper-Trading Bot Spec & Reference Engine

- [BOT_SPEC.md](BOT_SPEC.md): Exact mathematical rules for `tp_8p_1m` and `tp8_b_05_30` plus mandatory execution safeguards (stale-data guard, `4.0×` hard gross ceiling, kill-switch, idempotent `clientOrderId`, 5-minute reconciliation, atomic restarts).
- [paper_signal_engine.py](paper_signal_engine.py): Standalone, strictly offline pure `numpy`/`pandas` signal engine.
  - Verified exact parity against `nc_scan.py`:
    - `PARITY OK [tp_8p_1m]: 604 events, max_weight_diff = 0.00e+00`
    - `PARITY OK [tp8_b_05_30]: 548 events, max_weight_diff = 0.00e+00`

---

## 4. Integrity
All files are hashed in `manifest.sha256` (`shasum -a 256 -c manifest.sha256`).
