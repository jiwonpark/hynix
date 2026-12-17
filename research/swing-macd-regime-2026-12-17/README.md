# `swing-macd-regime` — MACD Entry × Exit × Wider-Timeframe Regime Study

**Status on 17 December 2026 — 0 of 150 six-market portfolio comparisons passed the doubling target.**

**Fixed, deterministic rules with no RL, no NNs, and no continuous tuning.** All histories (`older` 700d, `middle` 335d, `recent` 360d) are **in-sample** (previously studied). No live credentials, config, deployment, or orders are involved.

[Pre-registered plan](plan.md) · [ETH 400-combo scan](eth_combo_scan.csv.gz) · [Portfolio summary](port_summary.csv.gz) · [Portfolio accounts](port_accounts.csv.gz) · [Portfolio periods](port_periods.csv.gz) · [Minute-level audits](port_audit.csv.gz) · [Coin legs](port_legs.csv.gz) · [Block-22 bounds](port_bounds.csv)

*(Plan deviation note: included `dh_pullback` on `1D` for symmetry, giving `160 + 160 + 80 = 400` total combos instead of 380.)*

---

## 1. Headline takeaways

1. **Adding a daily (`1D`) regime filter helped dramatically on ETH.** Out of 400 combos scanned on ETH perpetual (`1×` all-in, 5 bp/side, `m + 1` open):
   * **0 / 60** unfiltered (`none`) combos finished positive in all 3 windows (median `−61.0% / −36.4% / −20.5%`, DD `−71.5%`).
   * **18 / 400** (4.5%) finished positive in all 3 windows at 5 bp (`24` at 2 bp, `67` at 0 bp) — and **all 18** used a daily regime filter (`12` used `d_ma32_64`, `3` used `d_c_ma32`, `1` `d_ma16_32`, `1` `d_sh`, `1` `4h` with `htf_s` = Daily `S`).
   * `9` of those `18` had `≤ 25` total trades (`reverse + d_ma32_64`, essentially following Daily `SMA32/64` directly); `9` were genuinely active (`44–319` trades).
2. **Pseudo-OOS selection failed (selection bias is strong).** Picking the top 10 ETH combos strictly on `older` (2023–2024) produced a median of **`+122.4%`** on `older`, **`−37.1%`** on `middle` (2025), and **`−25.1%`** on `recent` (2026) — **0 / 10** were positive in all 3 windows.
3. **On the full 6-market shared portfolio (`trim.so`, 15 selected combos × 2 scales × 5 cost cases = 150 comparisons):**
   * **0 / 150** passed the 100%/month doubling target. **13 / 15** single rules are excluded by the block-22 capacity bound (`108.93–972.82 USDT < 1,000`).
   * **1 / 30** base rules finished positive in all 3 windows: **`4h_hzero_h_zero_d_sh_g1`** (`+10.79% / +7.97% / +1.57%`, DD `−31.22%`, 24 losing mo), which was chosen from `insample_top5`, turns negative in `recent` under 10 bp fees (`−2.14%`), lost on 3 of 6 coins (`XRP`, `BNB`, `BTC`), and sits flat ~85% of the time (block-22 cap `108.93 USDT`).
   * The two cleanest **daily-regime MACD** combos (`1d_dh_ma8_d_c_ma32_g1` and `1d_dh_dh_2_d_c_ma32_g1`) were **profitable on 5 of 6 coins** (`BTC, ETH, SOL, BNB, DOGE`; only `XRP` lost) and barely budged under 5m delay + 10 bp fees, yet both dipped `−15%` to `−19%` in choppy `middle` (2025) and remained below the prior best control in `TRIALS.md` (`swing-signal-capacity/strict.md`: `+47.15% / +15.77% / +54.54%`, `15.20%` DD).
   * The disguised Daily `SMA32/64` baseline (`4h_dh_reverse_d_ma32_64_g1`), which looked strong on ETH alone (`+30.1% / +71.9% / +19.0%`), **lost in all three 6-market windows** (`−28.17% / −28.52% / −15.37%`).

---

## 2. Track A — ETH 400-combo scan breakdown (`1×` all-in, 5 bp/side)

### By regime filter (median return across combos)

| Regime (strictly completed HTF candle `<= t`) | Combos | All-3 pos | Med older | Med mid | Med rec | Med DD |
|---|---:|---:|---:|---:|---:|---:|
| `d_ma32_64` (Daily SMA32 > SMA64) | 60 | **12** | −14.0% | +3.9% | −2.3% | −52.1% |
| `d_c_ma32` (Daily close > SMA32) | 60 | **3** | −47.6% | +17.8% | +19.4% | −60.6% |
| `d_ma16_32` (Daily SMA16 > SMA32) | 60 | **1** | −43.6% | +13.3% | −8.2% | −57.9% |
| `d_sh` (Daily S & H same sign) | 40 | **1** | −38.9% | +17.1% | +18.6% | −55.0% |
| `htf_s` (4h/1D Signal S sign) | 40 | **1** | −52.3% | +4.3% | −10.3% | −63.2% |
| `htf_dh` (4h/1D dH sign) | 40 | 0 | −21.3% | −19.3% | −9.3% | **−40.8%** |
| `htf_h` (4h/1D H sign) | 40 | 0 | −52.7% | −5.7% | −14.3% | −64.5% |
| `none` (unfiltered) | 60 | 0 | −61.0% | −36.4% | −20.5% | −71.5% |

### By entry timeframe

| Entry TF | Combos | All-3 pos | Med older | Med mid | Med rec | Med DD |
|---|---:|---:|---:|---:|---:|---:|
| `1d` | 80 | **8** | +11.3% | −22.8% | +3.3% | **−44.2%** |
| `4h` | 160 | **6** | −45.1% | +2.8% | +15.9% | −60.9% |
| `1h` | 160 | **4** | −52.9% | −2.0% | −26.4% | −65.9% |

---

## 3. Track B — Six-market shared portfolio (`trim.so`, `g1` = `1×` gross, base 1m / 5 bp)

| Rule (`1×` `g1`) | Source | Older | Middle | Recent | Worst DD | Loss mo | B22 cap (USDT) |
|---|---|---:|---:|---:|---:|---:|---:|
| `4h_hzero_h_zero_d_sh_g1` | `insample_top5` | **+10.79%** | **+7.97%** | **+1.57%** | −31.22% | 24 | 108.93 (excl.) |
| `1d_dh_ma8_d_c_ma32_g1` | `insample_top5` | +107.66% | −15.25% | +35.18% | −38.28% | 19 | 407.51 (excl.) |
| `1d_dh_dh_2_d_ma16_32_g1` | `older_top5` | +75.93% | −15.37% | −10.06% | −42.89% | 24 | 619.21 (excl.) |
| `1d_hzero_h_zero_d_ma32_64_g1` | `insample_top5` | +51.48% | −17.88% | +8.63% | −39.23% | 22 | 217.63 (excl.) |
| `1d_dh_dh_2_d_c_ma32_g1` | `insample_top5` | +90.57% | −18.51% | +22.21% | −38.86% | 18 | 404.50 (excl.) |
| `4h_hzero_dh_flip_d_ma32_64_g1` | `base` | −22.35% | −12.31% | −10.83% | −34.90% | 26 | 161.79 (excl.) |
| `4h_dh_reverse_d_ma32_64_g1` | `base` | −28.17% | −28.52% | −15.37% | −58.30% | 26 | 967.76 (excl.) |
| `1h_hzero_reverse_htf_h_g1` | `older_top5` | +89.15% | +20.83% | −59.77% | −63.53% | 21 | 740.50 (excl.) |
| `4h_hzero_reverse_none_g1` | `base` | −32.76% | +9.91% | −43.07% | −66.59% | 24 | 810.53 (excl.) |
| `1d_dh_turn_reverse_none_g1` | `older_top5` | −32.25% | −21.29% | −51.71% | −62.25% | 28 | 1,060.14* |

*(All 30 `g1`/`g4` rules and 5 cost cases are in [port_summary.csv.gz](port_summary.csv.gz). At `4×` (`g4`), `1d_dh_ma8_d_c_ma32_g4` returned `+513.11% / −78.18% / +61.59%` (`−91.45%` DD) and `1d_dh_dh_2_d_c_ma32_g4` returned `+394.02% / −79.45% / +25.88%` (`−89.94%` DD). \*Not excluded by unlimited hindsight leverage in block 22, though causally negative in all three windows.)*

### Cost stress & per-coin robustness on top 3 `g1` rules

* **`1d_dh_ma8_d_c_ma32_g1`:** `base` `+107.66% / −15.25% / +35.18%` · `joint` (5m/10bp) `+104.03% / −16.45% / +33.68%`. Pooled coin net (USDT): `SOL +467.5`, `DOGE +418.9`, `BNB +220.9`, `ETH +220.7`, `BTC +120.9`, `XRP −173.0` (5/6 positive).
* **`1d_dh_dh_2_d_c_ma32_g1`:** `base` `+90.57% / −18.51% / +22.21%` · `joint` (5m/10bp) `+84.74% / −21.03% / +19.53%`. Pooled coin net (USDT): `SOL +312.7`, `DOGE +264.2`, `ETH +250.6`, `BNB +138.7`, `BTC +102.6`, `XRP −126.1` (5/6 positive).
* **`4h_hzero_h_zero_d_sh_g1`:** `base` `+10.79% / +7.97% / +1.57%` · `fee` (10bp) `+2.73% / +4.80% / −2.14%` · `joint` `+5.25% / +6.44% / −0.45%`. Pooled coin net (USDT): `DOGE +180.0`, `ETH +126.8`, `SOL +123.3`, `BTC −45.4`, `BNB −53.5`, `XRP −127.9` (3/6 positive).

---

## 4. Verification

* Daily SHA-256 perpetual digests verified for all 6 coins against `swing-macd-slices/sources.csv`.
* Midpoint truncation causality verified on `4h` and `1D` MACD outputs; all HTF regime lookups assert `ts_htf <= t_decision` (strictly completed candles only).
* All **180** `base` and `joint` portfolio accounts reconstructed minute-by-minute via `reconcile_trim.verify`: **120,528,000** minutes, **452,111** fills, max equity error **`6.44e-10` USDT**, **0** invalid entry bounds.
