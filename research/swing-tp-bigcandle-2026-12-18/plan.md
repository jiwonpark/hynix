# Plan: Take Profit After Big Candle (`swing-tp-bigcandle-2026-12-18`)

**Hypothesis:** When holding a position aligned with the `1D dboth` regime, taking profit (exiting to flat or trimming 50%) right after an unusually large favorable `1h` or `4h` candle locks in spike gains before short-term mean reversion.

**Dimensionless candle size (strictly causal, using lagged `vol_h[i-1]` so the candle does not inflate its own denominator):**
- `z_1h[i] = (close[i] / close[i-1] - 1) / max(vol_h[i-1], 0.0005)`
- `z_4h[i] = (close[i] / close[i-4] - 1) / max(vol_h[i-4] * sqrt(4), 0.001)`

## Part A: Empirical diagnostic
Conditioned on `(daily regime ∈ {BULL, BEAR})` × `(favorable 1h candle z-score: normal <1.5, 1.5..2.0, 2.0..2.5, 2.5..3.0, >=3.0)` (and `4h` impulse), measure mean **regime-aligned** forward `1h`, `4h`, `12h`, `24h`, and `48h` returns (bp) overall and per window.

## Part B: Strict `trim.so` grid (20 rules × 4 cost cases × 3 windows = 240 accounts)
All rules use `1h` bars, `v10` sizing (causal 168h vol, `1/√6`, frozen at entry/change, capped `2.0×` gross) unless noted. Cost cases: `noCommission` (1m/0bp), `base` (1m/5bp), `delay` (5m/5bp), `joint` (5m/10bp).

- **Anchors (3):** `don_dboth_frz`, `don_nc15_dboth`, `always_dboth_frz`.
- **Full TP on big `1h` candle on `don_nc15_dboth` (4):** `tp1h_20`, `tp1h_25`, `tp1h_30`, `tp1h_40` (thresholds `2.0, 2.5, 3.0, 4.0σ`).
- **Full TP on big `4h` impulse on `don_nc15_dboth` (3):** `tp4h_20`, `tp4h_25`, `tp4h_30`.
- **Partial TP (trim `1.0 → 0.5`, let rest ride) on `don_nc15_dboth` (2):** `half1h_25`, `half1h_30`.
- **Asymmetric TP (BEAR only — lock in panic-dump drops, let BULL rips run) (2):** `tpbear_25`, `tpbear_30`.
- **TP + cooldown on `always_dboth_frz` (3):** `always_tp1h_30_cd12`, `always_tp1h_30_cd24`, `always_tp1h_25_cd24`.
- **Asymmetric tail-risk sizing (`rsize`) (3):** `don_nc15_rsize` (control), `don_nc15_tp1h_30_rsize`, `always_dboth_rsize`.

## Verification
- Daily SHA-256 digest check on all 6 coins.
- Truncation causality check on `BTC` `don_nc15_tp1h_25` and `always_tp1h_30_cd24`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`, including midpoint truncation causality) on all 60 non-depleted `base` accounts.
- Interactive `replay.html` with gold `★` TP exit markers and live TP threshold selector.
