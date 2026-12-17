# Plan: Pullback-with-Regime vs Breakout (`swing-pullback-regime-2026-12-18`)

**Hypothesis (from inspecting the `1h` Donchian + Daily Regime chart):**
1. In a `BEAR` daily regime, shorting *after a big fall* (chasing) underperforms, while shorting *after a big rise* (selling the rip) outperforms.
2. Symmetrically, in a `BULL` daily regime, longing *after a big rise* underperforms, while longing *after a big fall* (buying the dip) outperforms.

## Two-part test

### Part A: Empirical conditional forward-return diagnostic (6 coins, 1h bars)
Bucket every completed `1h` bar by `(daily regime ∈ {BULL, BEAR})` × `(trailing 24h return z-score: <-1.5, -1.5..-0.5, -0.5..+0.5, +0.5..+1.5, >+1.5)` using causal 168h hourly vol. Report mean **regime-aligned** forward `12h`, `24h`, and `48h` returns (in bp, i.e. `+ret` in BULL, `−ret` in BEAR) overall and separately across `older`, `middle`, and `recent`. Also check `BULL` and `BEAR` **separately** to test whether the two sides really are symmetric!

### Part B: Strict `trim.so` head-to-head (20 rules × 4 cost cases × 3 windows = 240 accounts)
All rules use `1h` bars, `v10` sizing (causal 168h vol, `1/√6`, frozen at entry, capped `2.0×` gross) unless noted. Cost cases: `noCommission` (1m/0bp), `base` (1m/5bp), `delay` (5m/5bp), `joint` (5m/10bp).

- **Anchors (3):** `don_dboth_frz`, `don_dMA32g_frz`, `always_dboth_frz` (always `+1` in BULL, `−1` in BEAR, `0` in MIXED — exposes whether pullback beats just staying in the regime).
- **Anti-chasing Donchian (3):** `don_nochase_15_dboth`, `don_nochase_20_dboth`, `don_nochase_25_dboth` (skip `Don(24/12)` entry if trailing 24h return z-score in trade direction `> 1.5 / 2.0 / 2.5`).
- **Flipped-Donchian pullback (4):** `pb_don_24_12_dboth`, `pb_don_24_24_dboth`, `pb_don_12_12_dboth`, `pb_don_24_12_dMA32g`.
- **Z-score pullback (6):** `pb_z24_10_00_dboth`, `pb_z24_15_00_dboth`, `pb_z24_20_00_dboth`, `pb_z48_15_00_dboth`, `pb_z24_15_10_dboth` (exit at `+1.0σ` with-trend), `pb_z24_15_none` (unfiltered control).
- **Fixed-hold pullback, `rsize`, & blend (4):** `pb_ret24_15_h24_dboth`, `pb_ret24_15_h48_dboth`, `pb_z24_15_00_dboth_rsize`, `pb_blend_don_50_50`.

## Verification
- Daily SHA-256 digest check on all 6 coins against `swing-macd-slices/sources.csv`.
- Truncation causality check on `BTC` `pb_z24_15_00` and `pb_don_24_12`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`, including midpoint truncation causality) on all 60 non-depleted `base` accounts.
