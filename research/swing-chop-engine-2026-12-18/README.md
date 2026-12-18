# 3rd Engine: Dollar-Neutral Funding-Rate Carry (`swing-chop-engine-2026-12-18`)

**Offline research only; all 3 windows are in-sample.**

- **Unified Interactive Replay + Win/Loss Distribution:** [replay.html](replay.html) (original 3-pane ETH/`ZigZag(2%)` replay + `▲`/`▼`/`◆` markers + Win/Loss histograms + 3-window Underwater Drawdown + worst DD episodes + full 20-rule table).
- **Files:** [chop_scan.py](chop_scan.py) · [chop_scan.csv](chop_scan.csv) · [carry_blend.py](carry_blend.py) · [build_replay.py](build_replay.py) · [summary.csv.gz](summary.csv.gz) · [audit.csv.gz](audit.csv.gz).

## 1. Standalone Chop-Engine Scan (`chop_scan.py`, 18 engines at 5 bp)
- **Winner — Dollar-neutral cross-sectional funding-rate carry** (short highest-funding coins, long lowest-funding coins, `sum(w) = 0`, zero ML, zero BTC beta):
  - **`carry_cs_14d`**: `corr = 0.14` vs `kelly_p20`, `+24.14%` CAGR at 5 bp (`34.35 bp` BE, `+19.88%` joint). Inside `kelly_p20`'s 4 worst drawdown spans (`−26.2%, −21.2%, −10.5%, −20.7%` = `−78.6%`), it returned **`−0.1%, +9.8%, +10.0%, +7.3%` (`+27.0%` total)**.
  - **`carry_cs_7d`**: `corr = 0.18`, `+24.87%` CAGR (`22.20 bp` BE), **`+5.3%, +16.6%, +7.3%`** in 2024/2025/2026 DDs.
  - **`carry_cs_3d`**: positive in all 3 windows (`+33.6% / +12.5% / +20.6%`).
- **What failed:** Every cross-sectional mean-reversion engine (`mr_cs_*`) lost `−46%` to `−79%` CAGR (negative even at `0 bp`). Reversing the carry sign (`carry_rev_7d`) lost `−36.2%` (`−33.9 bp` BE), confirming genuine economic edge from 8h funding settlements.

## 2. Audited 3-Engine Blends (`60` audited `base` accounts at `lev = 5`, `40.2M` mins, `591,038` fills, `max_err = 2.62e-09` USDT, `0` dead, `0` invalid, `20/20` all-3-pos)

Three distinct economic engines: (1) `room` tail-risk asymmetry, (2) `endpoint` ridge forecast, (3) `carry_cs` dollar-neutral funding-rate carry.

| Rule | Rec Cap % | Older / Middle / Recent | CAGR | Worst DD | Calmar | Ulcer | Max UW | dd23 / dd24 / dd25 / dd26 | Avg / Peak Gr | BE bp | Joint (5m/10bp) |
|---|---:|---|---:|---:|---:|---:|---:|---|---:|---:|---:|
| **`kel20_c21_050`** *(21d carry)* | **9.69%** | `+590.2 / +45.1 / +369.4%` | **+173.85%** | −28.95% | **6.01** | 9.01 | 215d | `−26.7 / −17.5 / −9.1 / −17.6` | `1.09 / 4.15×` | 52.1 | **+148.12%** |
| **`kel20_c14_033`** *(cleanest)* | 9.32% | `+506.8 / +47.4 / +342.7%` | **+161.83%** | **−28.52%** | **5.67** | **8.43** | 215d | `−25.7 / −18.7 / −7.4 / −18.7` | `0.92 / 4.14×` | **53.7** | +137.79% |
| `kel20_c30_050` *(30d carry)* | 9.30% | `+604.3 / +45.7 / +341.3%` | +171.17% | −30.71% | 5.57 | 10.08 | 224d | `−29.3 / −20.1 / −8.7 / −18.5` | `1.08 / 4.15×` | 53.1 | +147.49% |
| `kel20_c14_050` *(14d carry)* | 9.36% | `+605.2 / +43.8 / +345.0%` | +170.97% | −30.97% | 5.52 | 8.88 | 214d | `−25.9 / −17.3 / −6.7 / −17.6` | `1.09 / 4.15×` | 49.5 | +145.63% |
| `kel20_c14_050_iv` *(inv-vol)* | 9.34% | `+540.7 / +48.1 / +343.7%` | +166.06% | −30.48% | 5.45 | 8.70 | 215d | `−28.1 / −15.7 / −4.6 / −18.5` | `1.09 / 4.17×` | 51.8 | +140.82% |
| **`vter_c14_050`** *(best DD cut)* | 7.15% | `+572.4 / +23.6 / +212.8%` | +134.51% | **−25.93%** | **5.19** | **7.69** | 214d | **`−18.3 / −13.4 / −11.0 / −12.2`** | `0.97 / 4.14×` | 45.4 | +113.33% |
| `kel20_c7_033` *(7d carry)* | 9.42% | `+461.8 / +57.5 / +349.3%` | +162.09% | −32.30% | 5.02 | 9.23 | 254d | `−29.6 / −19.7 / −4.8 / −18.6` | `0.92 / 4.14×` | 52.4 | +138.04% |
| `kelly_p20` *(2-engine baseline)* | 8.93% | `+335.6 / +50.7 / +315.7%` | +137.55% | −28.53% | 4.82 | 8.67 | 219d | `−26.2 / −21.2 / −10.5 / −20.7` | `0.73 / 4.13×` | 58.7 | +118.29% |
| **`kel20_c14_050_half`** *(low DD)* | 4.88% | `+180.5 / +22.1 / +117.9%` | **+69.19%** | **−16.49%** | **4.20** | **4.22** | **154d** | **`−13.0 / −8.0 / −2.9 / −9.1`** | `0.55 / 2.03×` | **62.4** | +61.27% |
| `vt65_050x` *(low-DD baseline)* | 4.25% | `+115.5 / +23.2 / +97.0%` | +54.19% | −15.01% | 3.61 | 4.44 | 203d | `−13.3 / −11.6 / −6.1 / −10.3` | `0.36 / 2.01×` | 67.6 | +48.85% |

## Honest Caveats
- **Over-sizing carry hurts:** `kel20_c14_075` (`−40.9%` DD) and `kel20_c14_100` (`−49.6%` DD) suffered worse altcoin short-squeeze risk. Keep carry at **`0.33×–0.50×`** (`0.50×–0.75×` dollar-neutral gross).
- **`+4h` delay check:** `kel20_c14_050_del4h` kept `+163.4%` CAGR (`Calmar 4.60`), though worst DD widened from `−31.0% → −35.5%`.
- **What carry does vs doesn't prevent:** It **sharply cushions** 2024/2025/2026 chop drawdowns (`vter_c14_050`: `−23% → −13%`, `−20% → −12%`) and drops `max_uw_d` from `203d → 154d` on `0.5×`. It cannot erase a sudden single-coin event shock like the July 2023 SEC ruling on `XRP`.
- All 3 windows remain in-sample across iterations; true out-of-sample confidence requires forward paper/live time.
