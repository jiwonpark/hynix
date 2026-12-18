# Stop-Loss & Trailing Stop Study (`swing-stoploss-2026-12-18`)

Strict minute-level `trim.so` study testing fixed initial stop-losses and trailing stop-losses on `1h` Donchian (`don_nc15`) and `Always in 1D dboth` (`20` rules × `4` cost cases × `3` windows = **`240` accounts**). **Offline research only; all 3 windows are in-sample.**

- **Interactive replay:** [replay.html](replay.html) (live dashed red stop-loss / trailing-stop line during every trade, red `✖` stop-out markers, distance-to-stop pane in daily `σ`, MAE diagnostic table, 43-month heatmap, and 20-rule audited table).
- **Files:** [plan.md](plan.md) · [ssl_run.py](ssl_run.py) · [build_replay.py](build_replay.py) · [diagnostic.csv](diagnostic.csv) · [summary.csv.gz](summary.csv.gz).

*Execution note:* Stops are evaluated strictly causally on **completed `1h` closes** relative to the signal-entry close (or peak favorable close since signal entry) and executed at `m + lag` (`1m` or `5m` after the `1h` close), independent of simulated fill prices or balances (not intraminute stop-market orders).

## Key conclusions

1. **All `20 / 20` rules finished positive in all 3 windows at `base` (5 bp) AND at `joint` (5m / 10 bp).**
2. **A `2.0σ` (~6.3%) trailing stop *improved* `Always in 1D dboth` — new #1 fixed-rule daily-regime Calmar (`0.97`):**
   - `always_tsl_20_cd24` (`2.0σ` trailing stop, 24h cooldown): **`+14.09%` CAGR** (`+11.78% / +18.02% / +25.44%`), **`−14.55%` DD** (cut DD by **34%** vs `−22.13%`), **Calmar `0.97`** (up from `0.95`), losing months `22 → 20`, fewer fills (`3,182` vs `3,244`), **`37.46 bp` break-even fee**, `+11.93%` at 5m/10bp.
   - `always_tsl_20_reg` (stay flat until `1D dboth` flips): **`+7.84%` CAGR** (`+11.92% / +8.16% / +10.24%`), **`−8.40%` DD** (cut DD by **62%**!), **Calmar `0.93`**, only **`1,375` fills**, worst month **`−3.34%`**, `40.16 bp` break-even fee.
   - *Why:* `always_v10` previously had **no** stop-loss, so the `2.0σ` trailing stop cut large reversals before `1D SMA16/32` flipped.
3. **On `don_nc15` (`1h` Donchian), the `12h` Donchian exit channel already acts as a soft trailing stop:**
   - **`don_nc15_rsize_sl15`** (`1.5σ` ≈ `−4.7%` initial stop on `don_nc15_rsize`) is **virtually free catastrophe insurance**: `+6.90%` vs `+6.93%` CAGR, identical **`−7.84%` DD**, identical **Calmar `0.88`**, identical **`−2.00%` worst month**.
   - **`don_nc15_rsize_tsl15`** (`1.5σ` trailing stop): **`+6.79%` CAGR**, **`−7.88%` DD**, **Calmar `0.86`**, cutting losing months **`19 → 17`** and worst month to **`−1.97%`**.
   - Tight stops (`0.5σ` / `2%` fixed / `1.0σ` trailing) slightly hurt CAGR (`10.86% → 9.48% / 9.38% / 7.23%`) by clipping normal noise before the `12h` Donchian exit.
   - `don_24_48_tsl_15` achieved the **fewest losing months (`16 / 43`)** of all 20 rules (`+11.98%` CAGR, `3,289` fills, `28.09 bp` BE fee).

## Part A: MAE diagnostic (`2,389` `don_nc15` signal-trades: `862W / 1,527L`, median `vol24 = 3.16%`)

| Stop distance | Winners stopped | Losers stopped | Ratio (L / W) |
|---|---:|---:|---:|
| `0.5σ` daily | 7.8% | 49.8% | 6.41× |
| **`1.0σ` daily** | **0.5%** | **10.4%** | **22.44×** |
| **`1.5σ` daily** | **0.0%** | **2.2%** | **22.27×** |
| `2.0σ` daily | 0.0% | 0.4% | 3.93× |
| `1.0%` fixed | 17.3% | 68.6% | 3.97× |
| `2.0%` fixed | 5.0% | 34.6% | 6.93× |
| `3.0%` fixed | 1.9% | 14.3% | 7.69× |
| `5.0%` fixed | 0.5% | 2.8% | 5.93× |

## Part B: Strict `trim.so` results (20 rules × 4 cost cases × 3 windows = 240 accounts)

| Rule | Older | Middle | Recent | Base CAGR | Worst DD | Calmar | Lose mo | Worst mo | Fills | BE bp | Peak gross | 0 bp | Delay (5m) | Joint (5m/10bp) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`always_tsl_20_cd24`** | +11.78% | +18.02% | +25.44% | +14.09% | −14.55% | **0.97** | 20 | −6.43% | 3,182 | 37.46 | 0.84× | +16.51% | +14.51% | +11.93% |
| `always_v10` | +32.84% | +18.90% | +30.86% | **+20.92%** | −22.13% | 0.95 | 22 | −6.65% | 3,244 | 85.94 | 0.90× | +22.42% | +21.40% | +19.94% |
| **`always_tsl_20_reg`** | +11.92% | +8.16% | +10.24% | +7.84% | **−8.40%** | 0.93 | 21 | −3.34% | **1,375** | 40.16 | 0.73× | +8.95% | +7.93% | +6.98% |
| `don_nc15_rsize` | +9.35% | +7.23% | +10.16% | +6.93% | **−7.84%** | **0.88** | 19 | −2.00% | 4,641 | 18.53 | 0.46× | +9.66% | +7.40% | +4.81% |
| **`don_nc15_rsize_sl15`** | +9.28% | +7.23% | +10.12% | +6.90% | **−7.84%** | **0.88** | 19 | −2.00% | 4,652 | 18.47 | 0.46× | +9.58% | +7.34% | +4.74% |
| `always_rsize` | +25.71% | +7.79% | +19.46% | +13.43% | −15.53% | 0.86 | 22 | −4.92% | 1,847 | 117.20 | 0.71× | +14.10% | +13.74% | +13.18% |
| **`don_nc15_rsize_tsl15`** | +8.93% | +9.69% | +7.59% | +6.79% | −7.88% | 0.86 | **17** | **−1.97%** | 4,600 | 18.17 | 0.46× | +9.36% | +7.33% | +4.43% |
| `don_nc15_rsize_sl10` | +7.92% | +6.93% | +10.37% | +6.53% | −8.03% | 0.81 | 19 | −2.00% | 4,649 | 17.76 | 0.46× | +9.16% | +7.03% | +4.27% |
| `don_sl_20` | +9.54% | +14.46% | +18.29% | +10.86% | −13.50% | 0.80 | 18 | −4.11% | 5,324 | 16.59 | 1.00× | +16.35% | +11.85% | +6.59% |
| `don_nc15_v10` | +9.54% | +14.46% | +18.29% | +10.86% | −13.50% | 0.80 | 18 | −4.11% | 5,324 | 16.59 | 1.00× | +16.35% | +11.85% | +6.59% |
| `always_tsl_15_cd24` | +5.85% | +23.82% | +14.70% | +11.26% | −14.07% | 0.80 | 21 | −6.50% | 3,994 | 24.24 | 0.93× | +14.59% | +11.31% | +7.68% |
| `don_sl_15` | +8.82% | +14.46% | +18.23% | +10.66% | −13.50% | 0.79 | 18 | −4.11% | 5,329 | 16.39 | 1.00× | +16.24% | +11.78% | +6.50% |
| `don_tsl_20` | +11.49% | +16.63% | +12.06% | +10.35% | −13.19% | 0.79 | 18 | −4.25% | 5,306 | 16.03 | 0.99× | +15.56% | +11.37% | +5.96% |
| `don_sl_10` | +8.54% | +14.19% | +18.26% | +10.52% | −13.82% | 0.76 | 18 | −4.12% | 5,323 | 16.26 | 1.00× | +16.14% | +11.55% | +6.49% |
| `don_tsl_15` | +9.80% | +18.49% | +9.33% | +9.66% | −12.92% | 0.75 | **17** | −4.14% | 5,280 | 15.32 | 0.99× | +15.11% | +11.00% | +5.49% |
| `don_sl_pct5` | +7.59% | +14.13% | +18.27% | +10.26% | −13.91% | 0.74 | 18 | −4.11% | 5,315 | 16.00 | 1.00× | +15.91% | +11.31% | +6.24% |
| `don_sl_05` | +6.76% | +13.57% | +16.58% | +9.48% | −13.67% | 0.69 | **17** | −4.12% | 5,472 | 14.77 | 1.00× | +15.28% | +10.77% | +5.26% |
| `don_24_48_tsl_15` | +8.69% | +26.83% | +11.80% | +11.98% | −17.55% | 0.68 | **16** | −6.15% | 3,289 | 28.09 | 0.99× | +14.97% | +12.31% | +9.16% |
| `don_sl_pct2` | +4.48% | +15.05% | +17.17% | +9.38% | −14.61% | 0.64 | **17** | −4.10% | 5,394 | 15.02 | 1.00× | +14.90% | +10.29% | +5.40% |
| `don_tsl_10` | +5.49% | +16.85% | +5.94% | +7.23% | −12.28% | 0.59 | 18 | −3.99% | 5,297 | 12.75 | 0.90× | +12.61% | +8.44% | +3.18% |

## Verification

- All 6 perpetual 5-minute tapes matched daily SHA-256 digests against `swing-macd-slices/sources.csv`.
- Truncation causality verified on `BTC` `don_sl_10` and `don_tsl_15` at index `14,503`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`, including midpoint truncation causality): **60 audited `base` accounts**, **40,176,000 minutes**, **88,837 fills**, max equity error **`1.04e-09` USDT**, **0** invalid entry exposure bounds. `0 / 80` passed 100%/mo doubling; **`20 / 20`** positive in all 3 windows at `base`.
