# `swing-relative-hours` — Pre-Registered Experimental Plan

* **Study ID:** `swing-relative-hours-2026-12-17`
* **Date frozen:** 2026-12-17 KST (before computing or inspecting any simulated return)
* **Base Git revision:** `8451a9251c712803314227d7485433663f1cb279`
* **Model class:** Fixed, deterministic rules only. No reinforcement learning (RL), no neural networks (NNs), no parameter fitting.
* **Status of histories:** All three evaluation windows have already been studied extensively in prior research (including `swing-ma-crosses` and `swing-cross-portfolio`) and are **in-sample** for strategy selection. No result from this study may be treated as independent out-of-sample validation.
* **Live scope:** Offline simulation only. No credentials, account configuration, production deployment, or live orders are touched. The frozen handoff in `research/crypto/` is left intact.

## 1. Research question

Prior work established two separate facts:
1. `swing-ma-crosses`: on single-pair ETH hourly spot signals with minimum-lot sizing, slower isolated pairs (`128/256`, `64/128`) earned small positive returns over 365 days (+1.45%, +0.71%) with low drawdown.
2. `swing-cross-portfolio`: combining 35 adjacent SMA pairs across 5 timeframes at four-hour boundaries across six perpetuals lost money in all three histories (−80.42%, −87.03%, −59.92% for the primary rule), driven by heavy short losses in the older window and simultaneous directional exposure across all six coins.

Neither experiment tested whether **isolated hourly adjacent SMA pairs** work across the same **shared six-market portfolio**, nor whether **cross-sectional relative-strength normalization** (removing the equal-weight market component) reduces shared directional losses without consuming the edge in fees and funding.

## 2. Verified input provenance

Baseline checks completed before freezing this plan:
* `research/crypto/handoff.py verify` — passed (6,562 snapshot entries, 40,766 external references, 12,976 calendar settings, 560 ETH accounts, 135 shared accounts).
* `research/crypto/handoff.py replay` — passed (rebuilt ETH MA chart, 327,028 crosses, independent accounts and period tables match release manifest).
* `swing-cross-portfolio/run.sh verify` — passed (all 25 upstream manifests, `filters.json`, `marks0/1.npz`, `trades.sha256` external minute archives, `entry_signals.csv.gz`, `sources.csv`, 1,939,636 native crosses, 135 accounts, 4,005 periods, 36,158,400 audited minutes).

Exact SHA-256 digests of shared inputs:

| Artifact | SHA-256 |
|---|---|
| `swing-trim-floor/trim.so` | `9eda7a155ebae1e58f7cf2729d1e43c6a99b3c7718e921fd3c6da0b50a46316a` |
| `swing-trim-floor/trim.cpp` | `e78cc8430cbecc1292a5df4313a42ef7e8a61fc92207ea88c4cd9dde41b0ccc0` |
| `swing-trim-floor/safety.py` | `06654f4039860038084ad23a7ea5581038d30116c50eaa14ac29ffc276cb9393` |
| `swing-macd-slices/sources.csv` | `11e14a03b245cc5cdee2c64b9759f47e5aff2054dc04c9e4668cc4c4448f3fa5` |
| `swing-macd-minimum/filters.json` | `147964b3f389d70003b79dab6b5b3e0481d4208a8ed6f3b65825b16aeca6fc9e` |
| `swing-ma-crosses/entry_signals.csv.gz` | `fc43bb906bd547f2e1894efb68f0ee8ea8c00249e67d4de851edf2ca24b0729e` |
| `swing-side-prints/trades.sha256` | `545b6275f74ee3a9792b200212b96cb028940beacc9bf79cfc37c788a4492ce1` |

Every script run re-verifies `sources.csv` daily perpetual digests for all six coins and the external tape hashes via `run.sh`.

## 3. Universe, evaluation windows, and objective

* **Instruments (fixed order `0..5`):** `BTC`, `ETH`, `SOL`, `XRP`, `BNB`, `DOGE` USDT perpetuals, sharing one account.
* **Starting balance:** `1,000.0` USDT flat at the start of each history. Inventory and marked equity carry continuously across month and block boundaries within each history.
* **Windows:**
  * `older`: `2023-01-01 09:00` to `2024-12-01 09:00` KST (700 days, 22 complete KST months, 23 complete 30-day blocks).
  * `middle`: `2025-01-13 21:25` to `2025-12-14 21:25` KST (335 days, 10 complete KST months, 11 complete 30-day blocks).
  * `recent`: `2025-12-14 21:25` to `2026-12-09 21:25` KST (360 days, 11 complete KST months, 12 complete 30-day blocks).
* **Complete segments:** 43 complete KST calendar months and 46 complete non-overlapping 30-day blocks (89 total overlapping segments). Partial segments are excluded from pass counts. Undefined returns (`first == 0`) are preserved as `NaN`.
* **Stringent passing criterion (unchanged):** earn at least `+100%` net in **all 43** complete KST months **and all 46** complete 30-day blocks, with zero entry-leverage violations (`invalid == 0`, `peakBound <= 5.0`) and zero depletion (`dead < 0`).
* **Predeclared reporting rank (in-sample diagnostic only):** sort by `pass` desc, `(depleted == 0 and invalid == 0)` desc, `month_loss` asc, `block_loss` asc, `worst_dd` desc (less negative), `month_min` desc, `recent` desc.

## 4. Data clock, warmup, missing-data policy, and funding availability

* **Price feed for signals:** completed **1-hour** Binance USDT perpetual closes (`close_minute % 60 == 0`) extracted from `four_state.perp(coin, earlier)`.
* **Exact integer arithmetic:** closes scaled by `1e8` to `int64` (asserted max rounding error `< 0.005`, `min > 0`, cumulative sum `< 2**63`).
* **Missing-data policy:** assert contiguous 5-minute underlying grid (`np.diff(times) == 5`), no missing or non-positive closes, and identical timestamps across all 6 coins. Abort on any gap.
* **Warmup:** require at least 256 completed hourly closes on or before each window's first decision timestamp (`ix.min() >= 255`), so `SMA128/256` is fully formed with no padding. Initial persistent votes inherit the active strict side from pre-window history.
* **Decision clock:** every completed UTC hour boundary inside the window with at least 6 minutes remaining so both `lag = 1` and `lag = 5` execute strictly before the final bar:
  `t = np.arange((-first) % 60, days * 1440 - 5, 60)` (minutes offset from `first`).
  * `older`: `t = 0, 60, ..., 1007940` (16,800 decisions). At `t = 0` (`2023-01-01 00:00 UTC`), the hourly close is already completed; `lag = 1` begins working at `00:01 UTC`.
  * `middle`: `t = 35, 95, ..., 482375` (8,040 decisions).
  * `recent`: `t = 35, 95, ..., 518375` (8,640 decisions).
  * *Relation to prior studies:* `swing-ma-crosses` confirmed hourly crosses at exact `HH:00 UTC` with a 1-minute delay (`HH:01 UTC`). The `delay` (`lag = 5`) stress case begins working at `HH:05 UTC`.
* **Funding availability:** signed historical funding is loaded inside the execution tape `z` and applied to inventory carried into settlement. No funding series is used as a signal input; funding is reported separately in attribution.

## 5. Signal rules and parameter table (46 rules total)

Seven adjacent hourly SMA pairs: `(n, 2n)` for `n in [2, 4, 8, 16, 32, 64, 128]`.

* **Raw persistent vote (`v_{t,j,n}`):** exact sign of `sum(last n hourly integer closes) - sum(prior n hourly integer closes)`. Strict `> 0` → `+1`, strict `< 0` → `-1`, exact tie `0` → retain last strict side. A raw cross event occurs whenever `v_{t,j,n} != v_{t-1,j,n}`.
* **Causal market component (`I_t`):** equal-weight geometric price index across the 6 coins using only completed hourly closes up to `t`, normalized by the first aligned hourly close `P_{0,k}`:
  `I_t = exp((1/6) * sum_{k=0..5} log(P_{t,k} / P_{0,k}))`.
  Note: because `I_t` is multiplicative and `P_{0,k}` is a constant, the ratio of `SMA_n(P_j / I)` to `SMA_{2n}(P_j / I)` is invariant to the arbitrary normalization date `0`.
* **Relative price (`R_{t,j}`):** `P_{t,j} / I_t`.

Three signal constructions per isolated pair `(n, 2n)` (21 base rules) plus 2 equal-weight 7-pair aggregates (23 base rules), each tested at **two target gross scales** (`g4`: `G = 4.0`, matching `swing-cross-portfolio`'s 4× target inside the 5× entry cap; `g1`: `G = 1.0`, unlevered control) → **46 total rules** (`46 × 5 cost cases × 3 windows = 690` account replays):

| Family | Rule ID pattern | Signal definition (causal, uses only closes `<= t`) | Weight mapping at scale `G in {4.0, 1.0}` |
|---|---|---|---|
| Raw control | `raw_{n}_{2n}_{g}` | `v_{t,j,n} in {-1, +1}` | `w_{t,j} = (G / 6) * v_{t,j,n}`. Gross = `G`, max `|w|` = `G/6`. |
| Relative ratio cross (dollar-neutral) | `relratio_{n}_{2n}_{g}` | `q_{t,j,n} = persistent sign(SMA_n(R_j) - SMA_{2n}(R_j))` (float64 with exact-zero check after dividing by `I_t`; ties keep prior strict side). Demean cross-sectionally: `d_{t,j} = q_{t,j,n} - mean_k(q_{t,k,n})`. | If `sum_k |d_{t,k}| == 0`, `w = 0` (flat). Else `w_{t,j} = G * d_{t,j} / sum_k |d_{t,k}|`. Exact `sum_j w = 0`, gross = `G` (or `0`), max `|w| <= G/2` (`<= 2.0` at `G=4`). |
| Relative spread rank (dollar-neutral, equal-slot) | `relrank_{n}_{2n}_{g}` | `s_{t,j,n} = log(SMA_n(P_j) / SMA_{2n}(P_j))`. Market mean `m_t = mean_k(s_{t,k,n})`, residual `r_{t,j} = s_{t,j,n} - m_t`. Rank the 6 coins descending by `r_{t,j}` (ties broken by coin index `0..5`). Top 3 → `+1`, bottom 3 → `-1`. | `w_{t,j} = (G / 6) * u_{t,j}`. Exact `sum_j w = 0`, gross = `G`, max `|w| = G/6` (no single-coin concentration). |
| Raw 7-pair aggregate | `raw_eq7_{g}` | `a_{t,j} = (1/7) * sum_n v_{t,j,n} in [-1, +1]`. | `w_{t,j} = (G / 6) * a_{t,j}`. Gross `<= G`, max `|w| <= G/6`. |
| Relative ratio 7-pair aggregate | `relratio_eq7_{g}` | `a_{t,j} = (1/7) * sum_n q_{t,j,n}`, demeaned `d_{t,j} = a_{t,j} - mean_k(a_{t,k})`. | If `sum_k |d_{t,k}| == 0`, `w = 0`. Else `w_{t,j} = G * d_{t,j} / sum_k |d_{t,k}|`, then if `max_j |w| > G/2` scale down proportionally so `max_j |w| <= G/2`. Exact `sum_j w = 0`. |

**Entry-signal independence:** all `v`, `q`, `u`, `w`, and raw cross events are computed and saved in `signals.py` before importing or reading any account state, balance, position, filter, or fill tape. `entry_signals.csv.gz` records the raw cross events and per-decision signs independently of execution.

## 6. Execution engine, order priority, reduction rules, and cost scenarios

Reuse `swing-trim-floor/trim.so` (unmodified binary) invoked through a thin wrapper that enforces `np.diff(tm) == 60` (matching the hourly decision grid; `trim.cpp` itself takes arbitrary sorted timestamps `t` and contains no hardcoded 240-minute step).

* **Order timing:** at decision `t[a]`, target units are `goal[j] = trunc(w[a, j] * equity[t[a]] / (close[t[a], j] * step[j]))`. The working window starts at minute `t[a] + lag` and stays active until filled or replaced by the next decision or a brake.
* **Reductions and reversals:** reductions (`held * (goal - held) < 0`) are clamped to `-held` (never cross zero in one minute) and are prioritized ahead of additions (never scaled down by the 5× entry cap). A reversal closes the existing position first (full reduce-only closes bypass the minimum-notional floor) and opens the opposite side starting on the following minute.
* **5× entry ceiling:** additions are scaled proportionally so the conservative worst-case intraminute bound `envelope / adverse <= 5.0` without crediting reduction proceeds.
* **Mandatory trim brake:** if open gross exceeds `5 * equity[i]`, target is reduced toward `4 * equity[i]`; any partial mandatory trim smaller than the minimum-notional floor is upgraded to a full reduce-only close (`forced`).
* **Participation & fills:** up to 25% of printed taker quantity on the matching side per minute, filled at the recorded side VWAP (`buy_avg` / `sell_avg`), observed strictly after orders are submitted.
* **End-of-window mark:** open inventory is marked to the final minute close with no fictitious exit fill or exit fee.
* **Cost scenarios (5):**

| Case | Lag (min) | Entry cap | Fee / side | Extra slip / side |
|---|---:|---:|---:|---:|
| `base` | 1 | 5× | 5 bp | 0 bp |
| `delay` | 5 | 5× | 5 bp | 0 bp |
| `fee` | 1 | 5× | 10 bp | 0 bp |
| `joint` | 5 | 5× | 10 bp | 0 bp |
| `slippage` | 1 | 5× | 5 bp | 5 bp |

## 7. Required verification and diagnostics

1. **ETH perpetual cross reconciliation:** compare every overlapping `1h` ETH perpetual raw cross in the 700-day window ending `2026-12-14 21:25 KST` against `swing-ma-crosses/entry_signals.csv.gz` (assert exact set equality).
2. **Direct-sum & truncation causality checks:** verify sampled `raw` votes by direct integer summation (walking back through ties). Truncate raw hourly closes at 1/3 and 2/3 of `older` and assert bit-identical `raw`, `relratio`, and `relrank` votes and weights up to the truncation cut.
3. **Signal-independence check:** verify `signals.py` produces identical `entry_signals` and target weights regardless of balance, participation share, or order filter (and run a tiny check confirming changing `trim.so` `fee` / `share` does not touch saved signals).
4. **Independent Python ledger audit:** run `reconcile_trim.verify` (hourly wrapper) on all surviving `base` and `joint` accounts across all 46 rules and 3 windows, reconstructing every submitted order, fill, fee, funding payment, equity curve, intraminute stress drawdown, peak entry bound, and period start/end.
5. **Hindsight block-22 capacity bound:** compute the exact `feasible_joint` bound on `older` block 22 (`2024-09-22 09:00` to `2024-10-22 09:00` KST) for each isolated pair's hourly directional permission (`raw`, `relratio`, `relrank`) and their `combined` union.
6. **Episode, tail, leverage, and concentration diagnostics:** on all surviving `base` accounts, compute closed-episode count, realized closed episodes per day, win rate, net USDT per episode, long vs short split, worst 1% / worst 5 KST days, worst single episode, total minutes and longest consecutive run above 5× gross (`maxAbove`, `grossMax`, `brakes`, `forced`), top-1 and top-5 day PnL concentration, and per-instrument attribution (price, funding, fees, net).
7. **Deterministic reproducibility & manifest:** record exact commands, Python/library versions, and `manifest.sha256` covering all study code and outputs.
