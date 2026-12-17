# `swing-relative-hours` — Isolated Hourly Adjacent Moving Averages & Cross-Sectional Relative Strength

**Status on 17 December 2026 — 0 of 230 comparisons passed the target. 0 of 230 comparisons finished positive across all three histories.**

**Fixed, deterministic rules with no reinforcement learning (RL), no neural networks (NNs), and no parameter fitting.** All accounts are offline simulations over previously studied histories (in-sample for strategy selection). No live credentials, account configuration, production deployment, or orders are involved. The frozen handoff in `research/crypto/` is untouched.

[Pre-registered plan](plan.md) · [Parameters](parameters.csv) · [Summary (230 runs)](summary.csv.gz) · [All 690 accounts](accounts.csv.gz) · [All 20,470 periods](periods.csv.gz) · [Minute-level audits](audit.csv.gz) · [Block-22 bounds](bounds.csv.gz) · [Episode summaries](episode_summary.csv) · [Daily tail summaries](daily_summary.csv) · [Long/short breakdown](closed_sides.csv) · [Coin attribution](coin_attribution.csv)

---

## 1. Headline findings

1. **Stringent target failed (0 / 230).** Across 46 pre-registered rules × 5 cost scenarios × 3 histories (690 accounts, 20,470 complete period rows), zero comparisons doubled all 43 complete KST months or all 46 complete 30-day blocks. The highest doubling count at base cost was **3 months and 1 block** (`raw_128_256_g4`), which simultaneously returned **−84.25%, −89.78%, +6.38%** with **−98.34%** worst drawdown (its November 2024 and July 2025 doublings started from 57.98 USDT and 157.87 USDT after prior collapse).
2. **No rule was profitable in all three windows (0 / 230).** Even ignoring the doubling target completely, not a single rule–cost combination finished above 1,000 USDT in all three windows.
3. **Every individual hourly rule is mathematically excluded by the block-22 capacity bound (23 / 23).** Under the exact `feasible_joint` hindsight relaxation on `older` block 22 (`2024-09-22 09:00` to `2024-10-22 09:00` KST — unlimited leverage, optimal sizing, inherited positions, mandatory reduction when unsupported, 25% side-volume & open-interest limits, 5 bp fee), the highest single-rule initial equity ceiling is **830.81 USDT** (`relratio_128_256`), strictly below the **1,000.00 USDT** starting balance. Switching freely across all 7 timescales (`combined_raw` = 1,079.67, `combined_rel` = 1,105.95, `combined_all` = 1,107.58) is not excluded solely because unioning 7 frequencies grants near-bidirectional permission (close to the unrestricted `assets` ceiling of 1,109.98 USDT).
4. **Dollar-neutral relative strength reduced risk and funding drag, not regime failure.** Compared with `raw` at 1× gross (`worst_dd` −50.08% to −53.82%), `relrank_128_256_g1` cut worst drawdown to **−30.67%** and worst single KST day to **−5.96%** (vs. −11.09% on `raw_64_128_g1`), flipped `older` funding from **−74.16 USDT** paid (`raw_128_256_g1`) to **+23.63 USDT** earned, and reduced 4×-target 5×-brake events from 21 (`raw_128_256_g4`) to **1** (`relrank_128_256_g4`). Yet `relrank_128_256_g1` still returned **+9.38%, +29.58%, −16.04%** (losing 18 months and 21 blocks).
5. **The ETH 128/256 result from `swing-ma-crosses` did not generalize across windows.** Inside `raw_128_256_g1`, the ETH leg earned **+141.36 USDT** in `recent` (overlapping the 365-day `swing-ma-crosses` window), but lost **−117.36 USDT** in `older` and **−46.04 USDT** in `middle`.

---

## 2. Study setup and deviation note

The experiment follows [plan.md](plan.md) (frozen before running or inspecting any replay) with **one non-semantic filename change**: `signals.py`, `replay.py`, `episodes.py`, and `verify.py` were prefixed as `srh_signals.py`, `srh_replay.py`, `srh_episodes.py`, and `srh_verify.py` so `verify.py` would not shadow an upstream `verify` module imported via `PYTHONPATH`. Additionally, `srh_episodes.py` computes per-episode sums via exact prefix-sum vectorization (keeping identical accounting assertions and formatting KST strings only for the 7 saved sample-detail ledgers). No signal definition, weight formula, execution parameter, or evaluation rule was changed.

* **Environment:** Python 3.9.6, NumPy 1.26.4, pandas 2.2.1, SciPy 1.13.0, `VECLIB_MAXIMUM_THREADS=1`.
* **Base Git revision:** `8451a9251c712803314227d7485433663f1cb279`.
* **Engine:** unmodified `swing-trim-floor/trim.so` (SHA-256 `9eda7a155ebae1e58f7cf2729d1e43c6a99b3c7718e921fd3c6da0b50a46316a`), wrapped by `execute60` asserting `np.diff(t) == 60`.
* **Decisions:** 16,800 (`older`, 700d) + 8,040 (`middle`, 335d) + 8,640 (`recent`, 360d) = **33,480** exact UTC hourly boundaries (`t = np.arange((-first) % 60, days * 1440 - 5, 60)`).
* **Raw hourly crosses:** **113,352** total across 6 coins and 7 pairs (56,726 on `2/4`; 28,926 on `4/8`; 14,279 on `8/16`; 7,135 on `16/32`; 3,589 on `32/64`; 1,847 on `64/128`; 850 on `128/256`).

---

## 3. Results — base cost (1m lag, 5 bp/side, 0 bp extra slip, 25% side participation)

All 690 runs finished with `invalid == 0` (max `peakBound = 4.814×` across all 690 accounts) and `dead == -1` (zero permanent depletions to 0.00). **Note on trapped accounts:** fast leveraged rules (e.g. `raw_2_4_g4`, `relrank_2_4_g4`) bleed down to **~7.4 USDT** (below the minimum order notional floor for all coins), after which no new orders can open and remaining months record exact `0.00%` returns. Those trapped zero months artificially lower `month_loss` in a blind `month_loss` sort and are flagged below.

### Non-trapped base rules (min ending equity ≥ 100 USDT across all 3 windows, sorted by predeclared rank)

| Rule | Older (%) | Middle (%) | Recent (%) | Worst DD (%) | Losing mo | Pass mo | Losing blk | Pass blk | Min end (USDT) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `raw_64_128_g1` | +109.51 | −15.00 | −23.65 | −53.82 | 17 | 0 | 20 | 0 | 763.49 |
| `relrank_128_256_g1` | +9.38 | +29.58 | −16.04 | −30.67 | 18 | 0 | 21 | 0 | 839.57 |
| `relrank_128_256_g4` | −19.55 | +103.22 | −54.83 | −79.81 | 18 | 0 | 22 | 0 | 451.71 |
| `raw_128_256_g1` | +22.78 | −10.76 | +43.59 | −53.13 | 20 | 0 | 22 | 0 | 892.38 |
| `raw_32_64_g1` | +60.39 | +32.16 | −6.52 | −50.08 | 22 | 0 | 23 | 0 | 934.76 |
| `relratio_128_256_g1` | +17.77 | −6.36 | −18.32 | −37.40 | 22 | 0 | 26 | 0 | 816.80 |
| `relrank_64_128_g1` | +9.46 | −26.14 | −2.63 | −32.10 | 23 | 0 | 24 | 0 | 738.57 |
| `raw_128_256_g4` | −84.25 | −89.78 | +6.38 | −98.34 | 23 | 3 | 24 | 1 | 102.18 |
| `relrank_64_128_g4` | −29.22 | −77.19 | −14.97 | −83.62 | 24 | 0 | 31 | 0 | 228.12 |
| `relrank_16_32_g1` | +3.65 | −26.72 | −27.12 | −35.90 | 25 | 0 | 28 | 0 | 728.77 |
| `raw_16_32_g1` | −40.63 | −42.99 | −0.74 | −68.51 | 25 | 0 | 29 | 0 | 570.07 |
| `relratio_128_256_g4` | −23.13 | −38.35 | −62.19 | −87.84 | 26 | 0 | 26 | 0 | 378.13 |
| `raw_32_64_g4` | −61.56 | −55.79 | −82.91 | −98.53 | 27 | 1 | 27 | 1 | 170.90 |
| `relratio_64_128_g1` | +4.58 | −16.20 | −15.71 | −29.55 | 27 | 0 | 31 | 0 | 837.97 |
| `relrank_32_64_g1` | +13.15 | −19.68 | −26.89 | −33.42 | 28 | 0 | 28 | 0 | 731.14 |

All 46 rules (including the 16 fast/leveraged rules with at least one account trapped below 50 USDT, such as `raw_2_4_g4` at −99.25% / −99.27% / −99.25% with 22 exact-zero trapped months and 0 positive months) are preserved in [summary.csv.gz](summary.csv.gz).

### Cost stress on selected rules (net return %)

| Rule | `base` (1m/5bp) | `delay` (5m/5bp) | `fee` (1m/10bp) | `joint` (5m/10bp) | `slippage` (1m/5+5bp) |
|---|---|---|---|---|---|
| `raw_64_128_g1` | +109.51 / −15.00 / −23.65 | +110.25 / −15.34 / −25.18 | +79.88 / −22.79 / −29.08 | +80.62 / −22.71 / −29.68 | +79.88 / −22.79 / −29.08 |
| `raw_128_256_g1` | +22.78 / −10.76 / +43.59 | +26.53 / −11.13 / +43.76 | +13.95 / −13.98 / +35.88 | +14.57 / −14.89 / +37.20 | +13.95 / −13.98 / +35.88 |
| `raw_32_64_g1` | +60.39 / +32.16 / −6.52 | +63.75 / +38.36 / −6.17 | +19.92 / +14.48 / −19.49 | +23.47 / +19.67 / −19.13 | +19.90 / +14.48 / −19.49 |
| `raw_128_256_g4` | −84.25 / −89.78 / +6.38 | −83.05 / −89.98 / +14.41 | −89.45 / −92.30 / −24.71 | −88.96 / −92.46 / −17.22 | −89.36 / −92.10 / −24.71 |
| `relrank_128_256_g1` | +9.38 / +29.58 / −16.04 | +9.32 / +28.10 / −15.97 | +1.09 / +23.75 / −19.93 | +1.22 / +22.22 / −19.20 | +1.09 / +23.75 / −19.93 |
| `relrank_128_256_g4` | −19.55 / +103.22 / −54.83 | −19.73 / +94.61 / −54.52 | −51.21 / +55.57 / −66.38 | −51.40 / +50.18 / −64.21 | −51.21 / +55.57 / −66.37 |
| `relratio_128_256_g1` | +17.77 / −6.36 / −18.32 | +15.79 / −5.64 / −18.78 | +1.90 / −11.97 / −22.74 | +1.80 / −11.52 / −23.16 | +1.90 / −11.97 / −22.74 |

---

## 4. Episode, tail-risk, leverage, and concentration diagnostics

### Pooled closed episodes across all 3 windows (1,395 days, base cost)

| Rule | Closed ep | Ep / day | Win rate | Net / ep (USDT) | Worst ep | Best ep | Mins > 5× | Max run > 5× | Peak gross | Brakes |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `raw_2_4_g1` | 42,361 | 30.37 | 31.39% | −0.06 | −22.10 | +59.70 | 0 | 0 | 1.09× | 0 |
| `raw_32_64_g1` | 3,589 | 2.57 | 35.47% | +0.22 | −38.06 | +171.99 | 0 | 0 | 1.14× | 0 |
| `raw_64_128_g1` | 1,847 | 1.32 | 36.44% | +0.32 | −50.41 | +266.32 | 0 | 0 | 1.17× | 0 |
| `raw_128_256_g1` | 850 | 0.61 | 37.53% | +0.16 | −100.50 | +157.93 | 0 | 0 | 1.17× | 0 |
| `raw_64_128_g4` | 1,839 | 1.32 | 33.93% | −1.08 | −283.11 | +604.93 | 16 | 1 | 5.71× | 16 |
| `raw_128_256_g4` | 891 | 0.64 | 32.32% | −2.43 | −239.67 | +488.85 | 21 | 1 | 5.36× | 21 |
| `relrank_64_128_g1` | 2,126 | 1.52 | 46.00% | −0.13 | −63.09 | +125.63 | 0 | 0 | 1.11× | 0 |
| `relrank_128_256_g1` | 1,058 | 0.76 | 44.71% | −0.00 | −86.64 | +200.96 | 0 | 0 | 1.12× | 0 |
| `relrank_128_256_g4` | 1,058 | 0.76 | 44.61% | −0.41 | −319.80 | +561.50 | 1 | 1 | 5.09× | 1 |
| `relratio_128_256_g1` | 836 | 0.60 | 45.22% | −0.27 | −74.13 | +298.54 | 0 | 0 | 1.11× | 0 |
| `raw_eq7_g1` | 18,813 | 13.49 | 20.44% | −0.06 | −11.98 | +42.96 | 0 | 0 | 1.07× | 0 |
| `relratio_eq7_g1` | 19,019 | 13.63 | 34.08% | −0.13 | −47.50 | +104.87 | 0 | 0 | 1.22× | 0 |

Across all 138 base accounts, 28 accounts ever exceeded 5× close-marked gross (all `g4`), with a maximum of **9 total minutes** in any single window (`raw_128_256_g4` and `raw_64_128_g4` in `older`), maximum consecutive excursion of **1 minute**, and peak gross **5.708×** (`raw_64_128_g4` in `older`). The mandatory trim-floor brake cleared every breach on the immediately following minute (max 4 forced full closes in any single window).

### Coin attribution (pooled net USDT across 3 independent windows, base cost)

| Rule | BTC | ETH | SOL | XRP | BNB | DOGE | Sum |
|---|---:|---:|---:|---:|---:|---:|---:|
| `raw_32_64_g1` | +97.48 | +248.73 | +71.16 | +40.11 | −10.80 | +413.64 | +860.33 |
| `raw_64_128_g1` | +124.80 | +50.65 | +149.50 | +155.57 | +44.89 | +183.23 | +708.65 |
| `raw_128_256_g1` | +96.51 | −22.04 | +331.03 | −30.02 | +82.26 | +98.27 | +556.01 |
| `raw_128_256_g4` | +50.12 | −376.19 | +761.30 | −1,042.98 | −5.28 | −1,063.51 | −1,676.55 |
| `relrank_128_256_g1` | +41.35 | +139.69 | +100.17 | +73.83 | +2.07 | −127.99 | +229.11 |
| `relrank_128_256_g4` | −70.75 | +368.34 | +280.40 | +270.92 | −159.09 | −401.43 | +288.40 |
| `relratio_128_256_g1` | +46.11 | +71.10 | +217.67 | +39.45 | −115.52 | −327.92 | −69.10 |

*(Independent window nets cannot be interpreted as a compounded 1,395-day account; each window resets to 1,000 USDT.)*

---

## 5. Failure analysis

1. **Weak gross edge and regime sign flips.** Only 7 of 46 rules (`raw_8_16_g1`, `raw_32_64_g1`, `raw_eq7_g1`, `relrank_8_16_g1`, `relrank_8_16_g4`, `relrank_16_32_g1`, `relratio_8_16_g4`) even generated positive raw price PnL (before fees and funding) in all three histories. On `raw_32_64_g1`, raw price PnL was `+942.45` / `+494.70` / `+98.69` USDT, but fees (`154.74`) and funding (`−9.19`) in `recent` turned `+98.69` into `−65.24` net.
2. **Turnover and hourly rebalance drift.** Fast pairs (`2/4`, `4/8`, `8/16`) paid 80–99% of starting equity in commissions (e.g. `raw_2_4_g1` paid 906.52 / 784.03 / 907.24 USDT in fees on 35,749 / 23,606 / 26,517 fills). Even slow pairs incurred extra fills from hourly target-weight drift rebalancing (`raw_128_256_g1` executed 5,282 fills in `older` despite only ~448 sign flips).
3. **Volatility drag and leverage amplification.** Scaling `raw` or `relratio` from 1× to 4× destroyed almost every positive window: `raw_32_64` fell from `+60.39% / +32.16% / −6.52%` to `−61.56% / −55.79% / −82.91%`; `raw_64_128` fell from `+109.51% / −15.00% / −23.65%` to `+0.54% / −91.33% / −90.14%`; `raw_128_256` fell from `+22.78% / −10.76% / +43.59%` to `−84.25% / −89.78% / +6.38%`.
4. **Directional asymmetry on `raw` rules.** In the 2023–2024 `older` bull window, `raw_128_256_g1` closed longs made `+1,001.30` USDT while closed shorts lost `−1,029.85` USDT (29.78% win rate on 225 shorts), and `raw_64_128_g1` longs made `+1,994.14` vs shorts `−990.44`. In `recent`, the sign reversed (`raw_128_256_g1` shorts `+419.07` vs longs `−135.63`).
5. **Relative-strength `relratio` vs `relrank`.** Equal-slot `relrank` (top-3/bottom-3, capped at `G/6` per coin) consistently outperformed `relratio` (demeaned persistent cross on `P_j / I_t`, which allows up to `G/2` concentration on a 5-vs-1 outlier coin and incurs higher turnover when the cross-sectional vote sum shifts). On both relative families, `DOGE` was the largest losing leg (`−127.99` on `relrank_128_256_g1`, `−401.43` on `relrank_128_256_g4`, `−327.92` on `relratio_128_256_g1`).
6. **Hard capacity ceiling on the doubling objective.** Even with perfect hindsight, zero directional mistakes within a rule's permission, and unlimited leverage, none of the 23 individual hourly rules can double 2,097,152,000 USDT in `older` block 22 (ceilings 662.31–830.81 USDT vs. 1,000.00 USDT required). Tuning leverage, stop-losses, or sizing on any single hourly SMA pair cannot meet the monthly doubling contract.

---

## 6. Block-22 hindsight capacity bounds (5 bp fee, 25% side share)

Full table in [bounds.csv.gz](bounds.csv.gz) and per-coin permissions in [permissions.csv.gz](permissions.csv.gz).

| Rule | Initial USDT ceiling | Excluded (`< 1,000`) |
|---|---:|---|
| `assets` (unrestricted 6 coins) | 1,109.98 | False |
| `combined_all` (all 23 rules) | 1,107.58 | False |
| `combined_rel` (15 relative rules) | 1,105.95 | False |
| `combined_raw` (8 raw rules) | 1,079.67 | False |
| `relratio_128_256` (highest single) | 830.81 | **True** |
| `relratio_64_128` | 805.64 | **True** |
| `relrank_128_256` | 787.66 | **True** |
| `relratio_32_64` | 775.95 | **True** |
| `raw_32_64` | 775.34 | **True** |
| `raw_128_256` | 668.17 | **True** |
| `raw_64_128` (lowest single) | 662.31 | **True** |

---

## 7. Verification & reproduction

Every check below passed after generating the final artifacts:
* Upstream hashes (`swing-trim-floor/manifest.sha256`, `filters.json`, `marks0/1.npz`, `swing-ma-crosses/entry_signals.csv.gz`, `swing-macd-slices/sources.csv`, `swing-side-prints/trades.sha256`).
* All 6 perpetuals loaded (529,781 contiguous 5-minute bars each) with matching daily SHA-256 digests.
* Exact match of all **9,509** overlapping 1h ETH perpetual raw crosses against `swing-ma-crosses/entry_signals.csv.gz`.
* Independent direct integer sum checks (walking back through exact ties) across all 6 coins.
* Truncation causality checks at hourly indices `15103` and `20703` (1/3 and 2/3 of `older`): bit-identical `raw`, `relratio`, and `relrank` votes.
* Signal-independence check verifying `srh_signals.py` runs without importing execution code and that varying `share`/`case` in `execute60` leaves weights identical.
* `reconcile_trim.verify` independent minute-level reconstruction on all **276** `base` and `joint` surviving accounts: **184,809,600** audited minutes, **4,087,645** audited fills, max equity error **`5.59e-10` USDT**, max fill participation **`0.2500000000000016`**, zero entry-bound violations.
* `srh_verify.py`: verified all 113,352 raw crosses, 690 accounts, 20,470 periods (43 months + 46 blocks per comparison, continuity and exact arithmetic), 230 summary rows, 138 base episode/daily/coin decompositions, and 27 block-22 bounds.

### Exact commands

```sh
# Verify saved artifacts and manifest hashes (requires local RESEARCH_ROOT & STUDY_ROOT)
bash research/swing-relative-hours-2026-12-17/run.sh verify

# Full re-run from raw verified archives (compares outputs with --check)
bash research/swing-relative-hours-2026-12-17/run.sh reproduce
```

---

## 8. Where to resume (open note)

Because **every single isolated hourly adjacent SMA rule** is both empirically negative across the three windows and mathematically excluded by the block-22 capacity bound (≤ 830.81 USDT), further tuning of isolated hourly SMA crossover pairs or their leverage/stops is not justified. Two distinct follow-up tracks remain open:
1. **Execution-drift control (diagnostic, not a fix for the doubling target):** test cross-only rebalancing (no hourly weight-drift trims between sign flips) on `raw_32_64_g1`, `raw_64_128_g1`, and `relrank_128_256_g1` to quantify how much of the 5,282–7,989 fills came from drift vs. true signal flips.
2. **Untouched forward data / objective revision:** if evaluating the best prior control (`swing-signal-capacity/strict.md` at +47.15% / +15.77% / +54.54%, 15.20% DD) or a new family, freeze the candidate and collect untouched post-`2026-12-14` forward data under a realistic risk-adjusted objective (given the proven block-22 liquidity/drawdown bounds on 100%/month compounding).
