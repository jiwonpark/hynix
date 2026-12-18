# Iteration 4 — Orthogonal Blends (`corr ≈ 0.09–0.14`) (`swing-oracle-iter4-2026-12-18`)

**Benchmark (ex-post ceiling):** 6-coin average `ZigZag(2%)` `1×` compounded log-growth at `5 bp/side`: `older = 38.957`, `middle = 22.024`, `recent = 15.955`, **`total = 76.936`**.
**Offline research only; all 3 windows are in-sample. Zero in-sample weight fitting — clean round weights (`0.5, 0.75, 1.0, 1.25, 1.5, 2.0`) only.**

- **Interactive replay:** [replay.html](replay.html) (exact `trim.so` 6-coin portfolio equity curves overlaid with `ETH` `ZigZag(2%)` oracle waves, `▲`/`▼`/`◆` ETH direction-change markers, alignment strips, Part A gap decomposition, and full 24-rule table).
- **Files:** [plan.md](plan.md) · [soi4_run.py](soi4_run.py) · [build_replay.py](build_replay.py) · [gap_decomp.csv](gap_decomp.csv) · [summary.csv.gz](summary.csv.gz).

## Key findings (Iteration 4)

**10 strategies beat `Calmar 3.0`, 19/24 beat `Calmar 2.5`, and `24 / 24` were positive in all 3 windows — all balanced (`46.4%–47.2%` long)!**

Combining Iteration 3's two nearly-orthogonal engines (`corr(rm4h_cont_nc, endpoint_risk) = 0.093`, `corr(rm4h_cont_nc, together_risk) = 0.137`) with equal `1:1` weights dramatically boosted return while holding drawdown flat:

1. **`orth_rm4c_end_100` (`rm4h_cont_nc + endpoint_risk`, equal 1:1 — BEST RISK-ADJUSTED 2-ENGINE):**
   - **`Calmar 3.61`**, **`+104.34%` CAGR** (`+321.04% / +25.31% / +190.98%`), **`−28.93%` DD** (`older −28.93% / middle −21.15% / recent −26.25%` — **lower DD than `agree_risk_2x`'s `−29.24%` with `+39%` higher CAGR!**).
   - **`6.69%` recent capture / `3.55%` 3-win capture** (`6.82%` pre-fee `1×` signed log capture in Part A — highest of all).
   - **`64.41 bp` BE fee**, **`+90.07%` at `5m/10bp`**, `47.2%` long, **`3.24×` peak gross**.
2. **`tri_rm4c_ag4c_end` (`0.75 × (rm4h_cont_nc + ag4h_cont + endpoint_risk)`, equal 1:1:1):**
   - **`Calmar 3.66`**, **`+115.28%` CAGR** (`+347.45% / +29.05% / +224.49%`), **`−31.48%` DD** (`−31.48% / −21.88% / −27.33%`), **`7.38%` recent / `3.81%` 3-win capture**, `64.76 bp` BE fee, **`+100.38%` at `5m/10bp`**, `46.9%` long, **`3.90×` peak gross**.
3. **`tri_rm4c_ag4_end_hi` (`rm4h_cont_nc + agree_risk + endpoint_risk`, equal 1:1:1 — NEW CAPTURE RECORD):**
   - **`Calmar 3.76`**, **`9.12%` recent / `4.61%` 3-win capture**, **`+153.10%` CAGR** (`+472.86% / +41.79% / +328.17%`), **`−40.69%` DD** (`−40.69% / −27.25% / −31.59%`), `58.99 bp` BE fee, **`+128.37%` at `5m/10bp`**, `47.1%` long, **`4.18×` peak gross**. *(High leverage DD!)*
4. **`orth_rm4c_end_50` (`rm4h_cont_nc + 0.5 × endpoint_risk` — lower-leverage sweet spot, `2.64×` peak gross):**
   - **`Calmar 3.14`**, **`+82.11%` CAGR** (`+268.68% / +19.37% / +124.61%`), **`−26.17%` DD** (`−26.17% / −16.04% / −25.12%`), **`5.07%` recent capture**, **`91.83 bp` BE fee**, **`+74.96%` at `5m/10bp`**, `17` losing months.
5. **`orth_rm4c_mkt_100` (`rm4h_cont_nc + market_risk` — fewest losing months):**
   - **`Calmar 3.28`**, **`+100.53%` CAGR**, `−30.63%` DD, **`15` losing months**, **`6.70%` recent capture**, `+86.24%` at `5m/10bp`.
6. **Honest caveats:**
   - Top rules run **`3.2×–4.2×` peak gross** (inside `trim.so`'s `5×` cap). Iteration 5 will test **de-levered `0.33×–0.67×` (`~1.1×–2.2×` gross)** versions, **leave-one-coin-out**, **volume-share stress (`5%/10%/25%`)**, and **non-continuous `rm4h_ema_nc + endpoint_risk`** to confirm the `Calmar 3+` jump comes from true `corr ≈ 0.09` orthogonality and survives at low leverage and out-of-coin.

## Part B: Top 16 of 24 rules (`base` 1m / 5 bp, sorted by Calmar)

| Rule | 3-win Cap % | Recent Cap % | Older | Middle | Recent | Base CAGR | Worst DD | Calmar | Lose mo | Long % | BE bp | Peak gross | Joint (5m/10bp) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`tri_rm4c_ag4_end_hi`** | **4.61%** | **9.12%** | +472.86% | +41.79% | +328.17% | **+153.10%** | −40.69% | **3.76** | 19 | 47.1% | 58.99 | 4.18× | **+128.37%** |
| **`tri_rm4c_ag4c_end`** | 3.81% | **7.38%** | +347.45% | +29.05% | +224.49% | **+115.28%** | −31.48% | **3.66** | 20 | 46.9% | 64.76 | 3.90× | **+100.38%** |
| **`orth_rm4c_end_100`** | 3.55% | **6.69%** | +321.04% | +25.31% | +190.98% | **+104.34%** | **−28.93%** | **3.61** | 20 | 47.2% | 64.41 | 3.24× | **+90.07%** |
| `tri_rm4c_ag4_end` | 3.59% | 7.08% | +286.94% | +32.12% | +209.44% | +105.95% | −31.74% | 3.34 | 18 | 47.1% | 62.15 | 3.35× | +90.58% |
| **`orth_rm4c_mkt_100`** | 3.46% | 6.70% | +290.04% | +25.67% | +191.45% | +100.53% | −30.63% | 3.28 | **15** | 46.8% | 58.33 | 3.23× | +86.24% |
| `tri_rm4c_ag4c_mkt` | 3.50% | 6.62% | +305.92% | +26.14% | +187.56% | +102.12% | −31.47% | 3.25 | 20 | 46.6% | 66.81 | 3.59× | +89.43% |
| **`orth_rm4c_end_50`** | 2.98% | 5.07% | +268.68% | +19.37% | +124.61% | +82.11% | **−26.17%** | **3.14** | 17 | 46.6% | **91.83** | 2.64× | +74.96% |
| `blend_ag4c_rm4c_100` | 3.80% | 6.44% | +443.62% | +22.79% | +179.41% | +115.02% | −36.68% | 3.14 | 18 | 46.8% | 97.97 | 4.06× | +105.33% |
| `tri_rm4c_ag4c_tog` | 3.59% | 7.17% | +310.56% | +23.14% | +213.72% | +106.09% | −33.95% | 3.12 | 18 | 46.9% | 55.91 | 3.91× | +90.94% |
| `blend_ag4c_rm4c_75` | 3.33% | 5.79% | +323.37% | +21.86% | +151.93% | +95.63% | −31.68% | 3.02 | 19 | 46.9% | 93.49 | 3.52× | +87.36% |
| `orth_rm4c_mkt_50` | 2.90% | 4.99% | +252.52% | +19.08% | +121.52% | +79.22% | −26.90% | 2.95 | 19 | 46.5% | 84.94 | 2.63× | +73.14% |
| `ag4c_2x` | 3.16% | 6.47% | +215.52% | +28.14% | +180.60% | +88.79% | −30.57% | 2.90 | 21 | 46.6% | 56.46 | 3.98× | +75.88% |
| `orth_rm4c_tog_100` | 3.26% | 6.48% | +269.59% | +18.03% | +181.08% | +92.67% | −31.99% | 2.90 | 18 | 46.8% | 54.86 | 3.24× | +79.98% |
| `tri_rm4c_ag4_tog` | 3.40% | 6.86% | +255.68% | +28.24% | +198.81% | +98.08% | −33.98% | 2.89 | 18 | 47.0% | 53.37 | 3.33× | +83.08% |
| `blend_ag4c_rm4c_50` | 2.82% | 5.10% | +225.79% | +18.62% | +125.72% | +76.25% | −26.80% | 2.85 | 21 | 46.9% | 86.77 | 2.96× | +68.76% |
| `rm4h_cont_nc_2x` *(no ML)* | 4.18% | 5.94% | +757.51% | +12.59% | +157.90% | +131.91% | −46.84% | 2.82 | 18 | 46.5% | **142.49** | 4.17× | +122.77% |

*(Remaining 8 rows in [summary.csv.gz](summary.csv.gz), all positive in all 3 windows.)*

## Verification

- All 6 perpetual 5-minute tapes matched daily SHA-256 digests against `swing-macd-slices/sources.csv`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`): **72 audited `base` accounts**, **48,211,200 minutes**, **462,619 fills**, max equity error **`1.12e-09` USDT**, **0** invalid entry exposure bounds. **`24 / 24`** positive in all 3 windows at `base`.
