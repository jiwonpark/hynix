# `swing-macd-dh` — MACD(12, 26, 9) Histogram Diff (`dH`) Sign-Change Study

**Status on 17 December 2026 — 0 of 90 six-market portfolio comparisons passed the target (0 positive across all three windows). 0 of 15 ETH single-asset rules finished positive across all four overlapping windows (30/90/365/700d).**

**Fixed, deterministic rules with no reinforcement learning (RL), no neural networks (NNs), and no parameter fitting.** All accounts are offline simulations over previously studied (in-sample) histories. No live credentials, configuration, or orders are involved.

[Pre-registered plan](plan.md) · [Interactive ETH replay](replay.html) · [ETH 120-account ledger](eth_results.csv) · [Portfolio summary](port_summary.csv.gz) · [Portfolio accounts](port_accounts.csv.gz) · [Portfolio periods](port_periods.csv.gz) · [Minute-level audits](port_audit.csv.gz) · [Block-22 bounds](port_bounds.csv)

---

## 1. Signal definition

Uses the repository's exact 249-bar rolling SMA-seeded EMA(12, 26, 9) window (`swing-defaults/macd.cpp`, re-implemented in [dh_macd.cpp](dh_macd.cpp) and verified bit-identical to `swing-defaults/macd.so` across all coins and intervals): `H = MACD − Signal`, `dH = H[t] − H[t−1]`.

* **`dh` (primary):** persistent strict sign of `dH` (`+1` when `dH > 0`, `−1` when `dH < 0`, tie keeps prior strict side). Reverses whenever `dH` changes sign.
* **`dh_turn`:** enter `+1` on an upward `dH` flip only while `H < 0`; enter `−1` on a downward `dH` flip only while `H > 0`; hold until the opposite qualifying turn.
* **`hzero` (control):** persistent strict sign of `H` (zero-cross).

---

## 2. Track A — ETH single-asset replay (matches `swing-ma-crosses`)

Exact `swing-ma-crosses/inputs.gz` perpetual execution ledger (`1,000` USDT start, minimum ~20 USDT lot rounded up to `0.001` ETH, 1m delay, `0.05%` fee/side, signed funding, 5× cap, `Reverse` mode, windows ending `2026-12-14 21:25 KST`).

### ETH Spot — 365-day breakdown

| TF | Rule | Signals (▲/▼) | Closed | Win rate | Gross price ($) | Fees ($) | Net ($) | Net % | Max DD |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `5m` | `dh` | 14,456 / 14,456 | 28,834 | 21.07% | −24.16 | 607.85 | −632.02 | −63.20% | −63.21% |
| `5m` | `dh_turn` | 3,291 / 3,292 | 6,570 | 41.10% | −15.37 | 138.58 | −154.03 | −15.40% | −15.47% |
| `5m` | `hzero` | 4,217 / 4,217 | 8,411 | 25.34% | −1.23 | 177.31 | −178.53 | −17.85% | −17.89% |
| `15m` | `dh` | 4,777 / 4,777 | 9,524 | 24.53% | −5.85 | 200.76 | −206.56 | −20.66% | −20.69% |
| `15m` | `dh_turn` | 1,076 / 1,076 | 2,143 | 46.52% | +1.97 | 45.14 | −43.19 | −4.32% | −4.69% |
| `15m` | `hzero` | 1,400 / 1,400 | 2,789 | 28.11% | −2.16 | 58.77 | −60.89 | −6.09% | −6.31% |
| `1h` | `dh` | 1,155 / 1,155 | 2,301 | 28.81% | +5.26 | 48.46 | −43.20 | −4.32% | −4.68% |
| `1h` | `dh_turn` | 270 / 270 | 537 | 54.19% | −0.17 | 11.31 | −11.31 | −1.13% | −2.73% |
| `1h` | `hzero` | 328 / 328 | 653 | 31.24% | −8.59 | 13.78 | −22.60 | −2.26% | −2.61% |
| `4h` | `dh` | 270 / 270 | 538 | 32.90% | +18.92 | 11.36 | +7.30 | **+0.73%** | −1.16% |
| `4h` | `dh_turn` | 67 / 68 | 134 | 58.21% | +7.24 | 2.83 | +4.36 | **+0.44%** | −1.21% |
| `4h` | `hzero` | 87 / 87 | 173 | 28.90% | −11.59 | 3.65 | −15.45 | −1.54% | −2.35% |
| `1D` | `dh` | 48 / 47 | 94 | 27.66% | −4.56 | 1.98 | −6.61 | −0.66% | −2.14% |
| `1D` | `dh_turn` | 10 / 9 | 18 | 44.44% | −6.55 | 0.38 | −7.02 | −0.70% | −1.96% |
| `1D` | `hzero` | 11 / 11 | 21 | 38.10% | +3.22 | 0.45 | +2.72 | +0.27% | −1.00% |

* **Across all 4 overlapping ETH Spot windows (30 / 90 / 365 / 700d):**
  * `4h dh`: `+0.37% / −0.04% / +0.73% / −0.05%`
  * `4h dh_turn`: `+0.42% / +0.18% / +0.44% / −1.24%`
  * `1h dh_turn`: `+0.53% / +0.15% / −1.13% / −0.99%`
  * `1h dh`: `−0.68% / −1.55% / −4.32% / −5.10%` (nearly identical to `MA 2/4` at `−4.44%` over 365d)
  * `ETH perp` tracks `ETH spot` closely (`4h dh` `+0.73%`, `4h dh_turn` `+0.47%` with `58.96%` win rate).

---

## 3. Track B — Six-market shared portfolio (base cost, 1m / 5 bp, 25% share)

Unmodified `swing-trim-floor/trim.so`, evaluated on each timeframe's natural completed UTC bar close (`60` / `240` / `1440` min). **0 of 90 comparisons passed; 0 of 90 finished positive across all three histories.**

| Rule (1× `g1`) | Older | Middle | Recent | Worst DD | Loss mo | Pass mo | Block-22 cap (USDT) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `hzero_1d_g1` | +121.71% | −47.53% | −1.07% | −60.48% | 19 | 0 | 498.27 (excl.) |
| `hzero_4h_g1` | −32.76% | +9.91% | −43.07% | −66.59% | 24 | 0 | 810.53 (excl.) |
| `dh_1d_g1` | +72.20% | −19.94% | −25.52% | −52.32% | 25 | 0 | 834.22 (excl.) |
| `dh_turn_1d_g1` | −32.25% | −21.29% | −51.71% | −62.25% | 28 | 0 | 1,060.14 (not excl.*) |
| `dh_turn_4h_g1` | −70.64% | −46.99% | +0.97% | −76.02% | 28 | 0 | 698.36 (excl.) |
| `dh_4h_g1` | −85.05% | −26.11% | −10.88% | −87.32% | 29 | 0 | 756.60 (excl.) |
| `hzero_1h_g1` | −81.39% | +3.29% | −51.85% | −86.01% | 33 | 0 | 704.01 (excl.) |
| `dh_turn_1h_g1` | −84.50% | −65.27% | −59.92% | −86.27% | 33 | 0 | 626.08 (excl.) |
| `dh_1h_g1` | −97.01% | −77.52% | −90.19% | −97.22% | 41 | 0 | 650.59 (excl.) |

*\*`dh_turn_1d` is not excluded solely because its ~50/50 long/short split happened to flip in sync with the late-Sep / early-Oct 2024 swing under unlimited hindsight leverage; causally it lost money in every window (−32.25% / −21.29% / −51.71% at 1×, −96.82% / −91.72% / −98.56% at 4×). All 8 other single rules are mathematically excluded (498.27–834.22 USDT < 1,000).*

---

## 4. Verification

* `dh_macd.so` 8-state output matched `swing-defaults/macd.so` bit-for-bit across all 5 ETH intervals (spot & perp) and all 6 perpetuals (`1h`, `4h`, `1D`).
* Truncation causality verified bit-identically at midpoint for `state`, `H`, and `dH`.
* Daily SHA-256 perpetual digests verified against `swing-macd-slices/sources.csv`.
* All **108** `base` and `joint` portfolio accounts reconstructed minute-by-minute via `reconcile_trim.verify`: **72,316,800** minutes, **735,435** fills, max equity error **`4.83e-10` USDT**, **0** invalid entry-bound violations.
* `replay.html` embedded JS syntax validated with `node --check`.
