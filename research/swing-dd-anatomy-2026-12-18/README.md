# Win/Loss Distribution & Drawdown Minimization (`swing-dd-anatomy-2026-12-18`)

**Offline research only; all 3 windows (`older` 700d, `middle` 335d, `recent` 360d) are in-sample.**

- **Interactive dashboard / replay:** [replay.html](replay.html) (daily/weekly/monthly/per-coin-leg win-loss histograms with hover bins & tail stats, 3-window equity + underwater drawdown curve, top worst drawdown episodes, and full audited tables).
- **Files:** [diag.py](diag.py) · [sdd_run.py](sdd_run.py) · [vt_scale.py](vt_scale.py) · [build_replay.py](build_replay.py) · [summary.csv.gz](summary.csv.gz) · [vt_scale.csv.gz](vt_scale.csv.gz).

## Key findings

### 1. Win / Loss Distribution (`orth_050x`, `base` 1m / 5 bp)
Classic convex trend-following shape — **below-50% win rate on individual legs, massive positive skew**:
- **Per-coin directional legs (`1,206` legs, median `39h` hold):** `44.4%` win, avg win **`+0.45%`** vs avg loss **`−0.11%`** (**`3.90 : 1` payoff**, **PF `3.12`**, skew **`+7.26`**, `min −5.06%` / `max +14.20%`).
- **Daily (`1,395` days):** `49.4%` win, avg win `+0.67%` vs avg loss `−0.44%` (`1.51 : 1`, PF `1.48`, skew `+2.20`, `min −3.81%` / `max +9.95%`).
- **Weekly (`198` weeks):** `52.5%` win, avg win `+2.49%` vs avg loss `−1.10%` (`2.27 : 1`, PF `2.51`, skew `+4.80`, `min −4.46%` / `max +33.50%`).
- **Monthly (`43` months):** `55.8%` win, avg win **`+6.40%`** vs avg loss **`−2.04%`** (`3.14 : 1`, PF **`3.96`**, skew `+1.27`, `min −6.49%` / `max +20.49%`).

### 2. Two Distinct Drawdown Regimes (from `diag.py` on `orth_100x`)
- **Slow sideways-chop bleeds (`~70%` of worst DDs):** `2023-02 → 2023-08` (`193d`, `−27.7%`, `XRP` alone `−18.2%`), `2024-05 → 2024-10` (`155d`, `−27.9%`), `2025-02 → 2025-05` (`67d`, `−20.1%`). All occurred at low-to-medium gross (`0.37×–0.51×`) and flat vol (`vol_ratio ≈ 1.03`).
- **Sharp 1–10d post-spike V-reversals:** `2026-06-06 → 2026-06-16` (`9.5d`, `−25.0%`, `vol_ratio = 1.66`), `2026-02-06 → 2026-02-15` (`9.4d`, `−19.9%`, `vol_ratio = 1.73`, `agree = 0.15`), `2024-03-05 → 2024-03-06` (`0.8d`, `−13.9%`, `vol_ratio = 2.04`).

### 3. Surprise #1 Winner: Classic Volatility Targeting (`Calmar 3.61 → 4.60`)
`orth_vtarget_naive` (`clip(0.65 / vol_ann_avg, 0.25, 1.5)`) beat every other DD-reduction lever and improved **all 3 windows** simultaneously (`+343.4% / +46.9% / +279.3%`, **`+131.42%` CAGR**, **`−28.58%` DD**, **`Calmar 4.60`**, Ulcer **`9.06`**, UPI **`14.50`**, Sortino **`3.07`**, `max_uw 224d` vs `261d`). It sizes up during quiet trend starts and shrinks after vol spikes.

| Rule | Peak Gross | Older | Middle | Recent | Base CAGR | Worst DD | Calmar | Ulcer | Max UW (d) | Lose mo | BE Fee | Joint (5m/10bp) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`vt65_025x`** *(sub-1×)* | **0.96×** | +48.99% | +12.03% | +37.28% | **+24.23%** | **−7.45%** | **3.25** | **2.08** | 199 | 16 | **81.2 bp** | +21.77% |
| `vt65_033x` | 1.32× | +66.42% | +15.42% | +57.09% | +33.50% | −10.78% | 3.11 | 2.99 | 219 | 17 | 74.2 bp | +30.68% |
| **`vt65_050x`** *(sweet spot)* | **2.01×** | +115.49% | +23.23% | +97.05% | **+54.19%** | **−15.01%** | **3.61** | **4.44** | 203 | **15** | 67.6 bp | +48.85% |
| `vt65_067x` | 2.68× | +175.43% | +28.66% | +151.05% | +77.16% | −20.44% | 3.77 | 6.06 | 219 | 18 | 65.7 bp | +68.44% |
| **`vt65_100x`** | 4.07× | +343.40% | +46.89% | +279.25% | **+131.42%** | −28.58% | **4.60** | 9.06 | 224 | 18 | 61.4 bp | +113.29% |
| `vt65_100x_gsoft` | 4.06× | +356.52% | +25.63% | +294.91% | +126.23% | −25.93% | **4.87** | 8.10 | **194** | 18 | 67.3 bp | +110.08% |
| `vt80_100x` | 4.18× | +442.37% | +48.02% | +343.20% | +154.61% | −33.21% | **4.66** | 11.16 | 266 | 18 | 59.7 bp | +132.68% |
| `vt65_hi10` *(shrink only)* | 3.24× | +265.25% | +36.75% | +197.59% | +102.62% | −27.04% | **3.79** | 8.52 | 261 | 18 | 63.7 bp | +89.47% |
| `vt50_100x` *(0.50 target)* | 3.58× | +252.07% | +32.28% | +198.74% | +99.15% | −24.12% | **4.11** | 7.07 | 200 | 18 | 63.8 bp | +86.30% |
| `vt65_delay4h` *(+4h delay)* | 4.01× | +352.26% | +44.44% | +242.59% | +125.52% | −32.23% | **3.89** | 9.68 | 259 | 19 | 59.6 bp | +107.18% |
| `vt65_drop_BTC` | 3.25× | +218.87% | +53.69% | +245.35% | +109.62% | −30.37% | **3.61** | 9.33 | 260 | 18 | 59.9 bp | +93.60% |
| `vt65_drop_XRP` | 4.11× | +495.94% | +44.43% | +318.72% | +155.47% | −31.73% | **4.90** | 9.51 | 213 | **14** | 61.6 bp | +134.79% |

### 4. What Did Not Work
- **Filtering out `room`/`endpoint` disagreement** (`orth_agree_coin` `2.32`, `agree_cnt3` `1.90`, `agree_cnt4` `1.11`, `hivol_dis` `2.76`) hurt because it destroyed the `corr = 0.093` diversification.
- **Hard gross cliffs** (`gmin_05/07/09`) wiped out `middle` (`0.00%–6.15%`). Smooth ramp `gsoft_08` was slightly better (`Calmar 3.75`, `−26.27%` DD, Ulcer `8.95`).
- **Hard per-coin weight caps** (`ccap_040/030`) cut upside tails (`Calmar 3.05 / 2.89`) without lowering DD (`−28.96%`).

## Verification

- `sdd_run.py`: **60 audited `base` accounts**, **40,176,000 minutes**, **368,592 fills**, max equity error **`7.37e-10` USDT**, **0** invalid entry exposure bounds (`19/20` all-3-pos).
- `vt_scale.py`: **36 audited `base` accounts**, max equity error **`8.27e-10` USDT**, **0** invalid entry exposure bounds (`12/12` all-3-pos).
