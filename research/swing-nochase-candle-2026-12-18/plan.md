# Plan: Entry-Candle Anti-Chasing (`swing-nochase-candle-2026-12-18`)

**Hypothesis (from inspecting the stop-loss replay):** Most losing entries happen when buying right after a big green (rise) candle or selling right after a big red (fall) candle. Delaying/skipping entry until the entry candle is calm (`fz_1h`, `fz_4h`, or `fz_24h ≤ cap`, using strictly lagged `vol_h`) should cut losing trades and improve Calmar.

**Dimensionless entry-candle size (strictly causal, lagged `vol_h`):**
- `z1h[i] = (close[i] / close[i-1] - 1) / max(vol_h[i-1], 0.0005)`
- `z4h[i] = (close[i] / close[i-4] - 1) / max(vol_h[i-4] * 2, 0.001)`
- `z24h[i] = (close[i] / close[i-24] - 1) / max(vol_h[i] * sqrt(24), 0.005)`
- Favorable entry z-score: `fz = side * z` (`+` = chasing in trade direction, `−` = entering on a pullback bar).

## Part A: Empirical entry-candle diagnostic
For every actual closed signal-trade of `always_tsl20` and `don_dboth` across all 6 coins and 3 windows, bucket by entry-bar `fz_1h` (`<0`, `0..0.5`, `0.5..1.0`, `1.0..1.5`, `1.5..2.0`, `≥2.0σ`) and `fz_24h` (`<0`, `0..0.5`, `0.5..1.0`, `1.0..1.5`, `≥1.5σ`). Report trade count, win rate, mean trade return (bp), and share of total losing trades.

## Part B: Strict `trim.so` grid (20 rules × 4 cost cases × 3 windows = 240 accounts)
Cost cases: `noCommission` (1m/0bp), `base` (1m/5bp), `delay` (5m/5bp), `joint` (5m/10bp). All weights frozen at entry, capped at `2.0×` gross.

- **Anchors (4):** `always_tsl20` (`2.0σ` TSL, 24h cd, Calmar `0.97`), `always_v10`, `don_dboth`, `don_nc24_15`.
- **Entry-candle wait guard on `always_tsl20` (`1h`) (4):** `atsl_nc1h_00` (`≤0.0σ`, only enter on opposite-color bar), `atsl_nc1h_05`, `atsl_nc1h_10`, `atsl_nc1h_15`.
- **Entry wait guard on `always_tsl20` (`4h` / `24h`) (4):** `atsl_nc4h_10`, `atsl_nc4h_15`, `atsl_nc24_10`, `atsl_nc24_15`.
- **Entry-candle skip guard on `don_dboth` (`1h` / `4h`) (4):** `don_nc1h_10`, `don_nc1h_15`, `don_nc1h_20`, `don_nc4h_15`.
- **Combined & `rsize` (4):** `don_nc1h15_nc2415`, `don_nc1h15_nc2415_rsize` (with `1.5σ` SL), `atsl_rsize`, `atsl_nc24_10_rsize`.

## Verification
- Daily SHA-256 digest check on all 6 coins.
- Truncation causality check on `BTC` `atsl_nc1h_10` and `don_nc1h_15`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`, including midpoint truncation causality) on all 60 non-depleted `base` accounts.
- Interactive `replay.html` showing amber `×` delayed/skipped entries, dashed red trailing stop, and the Part A diagnostic table, opened in the user's active tab.
