# `swing-donchian-1h` — Pre-Registered Intraday Breakout & Daily Regime Audit

* **Study ID:** `swing-donchian-1h-2026-12-17`
* **Date frozen:** 2026-12-17 KST (before running any `trim.so` replay)
* **Base Git revision:** `c29a078`
* **Purpose:** Test whether the preliminary close-to-close gains of `1h Donchian + Daily SMA32` survive **real minute-level execution** (`swing-trim-floor/trim.so`: 1m & 5m delay, taker side-VWAP fills, 25% side-volume participation, Binance step/min-notional filters, signed historical funding, 5× entry cap, mandatory trim brake, and simultaneous intraminute adverse drawdown).
* **Model class:** Fixed, deterministic rules only. No RL, no NNs, no optimization on returns.
* **In-sample disclosure:** All three histories (`older` 700d, `middle` 335d, `recent` 360d) have already been studied extensively. Nothing here is independent out-of-sample validation. No live credentials, config, or orders.

## 1. Signal & sizing rules (22 rules)

* **Hourly bars:** exact completed UTC hourly boundaries (`t % 60 == 0`) built from verified contiguous 5-minute perpetual closes (`four_state.perp`, daily SHA-256 digests verified against `sources.csv`). `hi` / `lo` are the max/min of the 12 constituent 5-minute closes in each hour (`don_c` control uses only the single hourly close).
* **Donchian breakout `(n_ent, n_ex)`:** enter `+1` when `close[t] > max(hi[t-n_ent : t])`, `-1` when `close[t] < min(lo[t-n_ent : t])`; exit to `0` when long and `close[t] < min(lo[t-n_ex : t])` or short and `close[t] > max(hi[t-n_ex : t])`. Strictly causal (`t` exclusive on channel). Speeds: `12_6`, `24_12`, `48_24`, plus `ens` (equal-weight mean of the 3 speeds).
* **Daily regime (strictly latest completed UTC daily close `<= t`):**
  * `none`: unfiltered.
  * `dMA32` (hard): daily `close > SMA32` allows `+1`, `<` allows `-1`; opposing or flat closes existing trade.
  * `dMA32g` (entry gate): blocks new entries against daily `close vs SMA32`; open trades finish via their Donchian exit.
  * `dMA16_32` (hard): daily `SMA16 > SMA32` (robustness control).
  * `dboth` (hard): daily `close > SMA32` AND `SMA16 > SMA32` (else flat).
* **Sizing (strictly causal, uses data `<= t` only):**
  * `v05`, `v10`, `v15`: annualized volatility target `5%`, `10%`, `15%` (`wt_j = sig_j * target / (vol_j * sqrt(6))`, `vol_j` = 168h trailing hourly return std × `sqrt(8760)`, floored at `0.15`, capped at `2.0×` gross).
  * `frz` suffix: freeze each coin's target weight `wt_j` at signal entry/change (no hourly drift rebalancing while `sig_j` stays constant).
  * `risk`: asymmetric trailing adverse-excursion allowance inspired by `swing-step-orders` (30 trailing non-overlapping 24h windows ending at `t`, 90th percentile of downside/upside excursion `e`, `allowance = min(1, 0.006 / (e + 0.002))`, scaled by `1/6` per coin, capped at `2.0×` gross).

## 2. Execution & verification

* **Decision clock:** `t = np.arange((-first) % 60, days * 1440 - 5, 60)` (exact UTC hour closes, 33,480 decisions across 3 windows).
* **Cost cases (6):** `base` (1m/5bp), `delay` (5m/5bp), `fee` (1m/10bp), `joint` (5m/10bp), `slippage` (1m/5+5bp), `noCommission` (1m/0bp — diagnostic reference only).
* **Audit:** `reconcile_trim.verify` minute-level reconstruction on all surviving `base` and `joint` accounts (up to 132 audits), plus `feasible_joint` block-22 capacity bounds and per-coin attribution.
