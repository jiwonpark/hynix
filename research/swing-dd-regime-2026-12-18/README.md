# Concentrated Drawdown Anatomy & Regime Scaling (`swing-dd-regime-2026-12-18`)

**Offline research only; all 3 windows are in-sample.**

- **Unified Interactive Replay + Win/Loss Distribution:** [replay.html](replay.html) (original 3-pane ETH/`ZigZag(2%)` replay + `▲`/`▼`/`◆` markers + Win/Loss histograms + 3-window Underwater Drawdown + worst DD episodes + full 18-rule table).
- **Files:** [inspect_dd.py](inspect_dd.py) · [sdr_run.py](sdr_run.py) · [build_replay.py](build_replay.py) · [summary.csv.gz](summary.csv.gz) · [audit.csv.gz](audit.csv.gz).

## 1. Why `vt65_100x`'s Worst Drawdowns Were Concentrated (`inspect_dd.py`)

Three specific episodes accounted for almost all drawdown pain:
1. **`2023-01-30 → 2023-08-15` (`−26.41%`, `197d`):** **`XRP` alone was `−21.5%` out of `−26.4%`** (July 2023 SEC ruling spike; `2023-07-14` alone `−8.6%`). The other 5 coins combined were **`+1.3%`** (`EndVT −21.3%`, `RoomVT −6.9%`).
2. **`2024-05-02 → 2024-10-04` (`−23.09%`, `155d`):** Broad low-efficiency summer sideways chop (`BTC +4.1%`, all 6 coins bleeding `−0.1%` to `−4.9%`, `RoomVT −17.5%`).
3. **`2026-06-06 → 2026-06-16` (`−20.01%`, `10d`):** All 6 coins **short (`NetWt −1.35×`)** squeezed by a `+16.7%` ETH bounce right after a `−24.8%` 30d BTC crash (`vol = 0.84`, `Absorb = 0.87`, `2026-06-15` alone `−8.3%`).

**Three structural fingerprints across all 9 worst episodes:**
- **9/9** occurred when 7-day Kaufman Efficiency Ratio **`ER168 ≤ 0.10`** (`ER168 > 0.11` quartile earned `+0.633%/day`, Sharpe `3.90`, vs Sharpe `0.92–1.67` below `0.11`).
- **`vol` remained monotonically negative even after `1/vol`:** `vol > 0.72` dropped to Sharpe `0.95` vs `2.81` when `vol < 0.49`.
- **High cross-coin absorption (`absorb > 0.80`)** accompanied 4 of the worst episodes (Sharpe `1.22–1.85` vs `3.07` when `absorb < 0.64`).

## 2. Regime-Scaling Audit (`54` audited `base` accounts, `36.2M` mins, `508,860` fills, `max_err = 1.55e-09` USDT, `0` dead, `0` invalid, `18/18` all-3-pos)

| Rule | Rec Cap % | Older / Middle / Recent | CAGR | Worst DD | Calmar | Ulcer | Max UW | % UW>10% | Avg / Peak Gr | Lose mo | BE bp | Joint (5m/10bp) |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`kelly_p20`** *(1/σ², cleanest)* | 8.93% | `+335.6 / +50.7 / +315.7%` | **+137.55%** | **−28.53%** | **4.82** | **8.67** | 219d | 23.4% | `0.73 / 4.13×` | 18 | 58.7 | +118.29% |
| **`kelly_p15`** *(1/σ^1.5)* | 8.78% | `+344.3 / +49.1 / +305.7%` | +136.59% | −28.64% | **4.77** | 8.87 | 219d | 23.5% | `0.73 / 4.13×` | 18 | 59.9 | +117.08% |
| **`kelly_p15_hi20`** *(cap 2× up)* | **9.64%** | `+380.9 / +58.8 / +365.6%` | **+154.56%** | −31.27% | **4.94** | 9.18 | 212d | 23.0% | `0.78 / 4.63×` | 17 | 59.5 | +129.99% |
| **`vt_er_shrink`** *(best DD cut)* | 6.67% | `+314.1 / +33.3 / +190.0%` | +106.58% | **−23.13%** | **4.61** | **7.39** | **208d** | **21.0%** | `0.54 / 4.07×` | 17 | 50.3 | +89.79% |
| `kel15_er` | 8.65% | `+483.3 / +39.7 / +297.3%` | +148.39% | −29.94% | **4.96** | 8.76 | **208d** | 29.2% | `0.62 / 4.63×` | 16 | 47.6 | +124.77% |
| `kel15_er_ab` | 7.59% | `+488.4 / +41.6 / +235.5%` | +139.02% | −30.07% | 4.62 | 8.20 | **208d** | 26.1% | `0.58 / 4.63×` | **15** | 47.7 | +118.19% |
| `kel15_er_ab_125x` | 9.33% | `+605.8 / +51.7 / +342.9%` | +174.47% | −31.94% | 5.46 | 10.28 | **208d** | 36.0% | `0.73 / 4.90×` | 16 | 45.4 | +143.47% |
| `vt65_100x` *(baseline)* | 8.35% | `+343.4 / +46.9 / +279.3%` | +131.42% | −28.58% | 4.60 | 9.06 | 224d | 25.9% | `0.72 / 4.07×` | 18 | **61.4** | +113.29% |
| `vt65_050x` *(low-DD baseline)* | 4.25% | `+115.5 / +23.2 / +97.0%` | +54.19% | **−15.01%** | 3.61 | **4.44** | **203d** | **4.5%** | `0.36 / 2.01×` | **15** | **67.6** | +48.85% |

- **Cleanest, lowest-turnover upgrade:** **`kelly_p20`** (exact Kelly `1/σ²`, `BE bp = 58.7` vs `61.4`) beats `vt65_100x` on CAGR, DD, Calmar, Ulcer, `% uw > 10%`, and `5m/10bp` joint without adding a single new indicator. **`kelly_p15`** beats `vt65_100x` in all 3 windows.
- **Best true DD reduction at `1×`:** **`vt_er_shrink`** (`clip(er168 / 0.10, 0.50, 1.00)`) cuts worst DD from `−28.6% → −23.1%` and Ulcer by `18%` (`9.06 → 7.39`) while keeping `Calmar 4.61` and `+106.6%` CAGR.
- **Honest timing-sensitivity note:** `kel15_er_ab` + `ER168` adds turnover (`BE bp` drops `61.4 → 47.7 bp`), and its `+4h` delay variant `kel15_er_ab_del4h` jumped `older` from `+488% → +633%` (`Calmar 5.62`) because a 4h shift happened to dodge part of the 2023 XRP spike — showing `ER168`/`absorb` has higher bar-timing sensitivity than plain `kelly_p15`/`kelly_p20`.
- **Irreducible duration floor:** `max_uw_d` stays around `198–224d` across all 18 rules because `2023` and `2024` were genuine multi-month sideways summers. Turning those flat months profitable requires a genuinely orthogonal 3rd engine (e.g., funding-rate carry or delta-neutral mean reversion).
