# Plan: Strict `trim.so` Co-Audit — `1h` Donchian Upgrades & Multi-Sleeve Blends (`swing-blend-strict-2026-12-17`)

**Questions:**
1. Can we upgrade our best fixed-rule intraday strategy (`m60_24_12_dboth_v10_frz`, `+10.82%` CAGR, `−15.79%` DD, Calmar `0.69`) using the archive's fixed, no-ML tail-risk allowance (`room` / `risk` from `swing-inventory-cost/travel.py`)?
2. What happens when we combine our `1h` Donchian sleeve with `room` (fixed, no ML), `agree_risk` (`Market & risk agree`, supervised ridge + fixed), and `agree_swap` (`Agreement with smaller opposite allowance`) inside a **single** strict `trim.so` account (true weight-level netting so opposing legs cancel out and save fees)?

## Pre-registered grid (18 rules × 5 cost cases × 3 windows = 270 accounts)

- **Standalone fixed-rule (no ML) sleeves (7):**
  1. `don_dboth_frz` — `1h Don(24/12h)` + `1D dboth` hard gate, `v10`, frozen
  2. `don_dMA32g_frz` — `1h Don(24/12h)` + `1D SMA32` entry-gate, `v10`, frozen
  3. `don_room_frz` — `1h Don(24/12h)` hard-gated by `room = sign(risk_long − risk_short)` (strictly causal prior `:05`), `v10`, frozen
  4. `don_dboth_room_frz` — `1h Don(24/12h)` hard-gated by `1D dboth` AND `room` agreeing, `v10`, frozen
  5. `don_dboth_rsize_frz` — `1h Don(24/12h)` + `1D dboth`, sized by `risk[:,:,0/1] / 6` (asymmetric tail-risk allowance, gross capped at `2.0×`), frozen
  6. `room_alone` — `Risk allowance direction` (4h, `swing-signal-capacity/strict.py` `schedule('room','risk','wait')`, `prior` un-gated `trim.so`)
  7. `room_half` — `0.5 × room_alone`
- **Standalone supervised-ridge + fixed sleeves (3):**
  8. `agree_risk` — `Market and risk agree` (4h, `schedule('agree','risk','wait')`)
  9. `agree_swap` — `Agreement with smaller opposite allowance` (4h, `schedule('agree','swap','wait')`)
  10. `agree_swap_half` — `0.5 × agree_swap`
- **Single-account fixed-rule blends (no ML, weight-level netting on `t_union`, gross capped at `5.0×`) (3):**
  11. `blend_don_room_50_50`
  12. `blend_don_room_70_30`
  13. `blend_don_room_30_70`
- **Single-account hybrid blends (fixed `1h` Donchian + ridge/fixed `agree`, weight-level netting on `t_union`) (5):**
  14. `blend_don_agree_50_50` (`0.5 don_dboth_frz + 0.5 agree_risk`)
  15. `blend_don_aswap_50_50` (`0.5 don_dboth_frz + 0.5 agree_swap`)
  16. `blend_don_aswap_30_70` (`0.3 don_dboth_frz + 0.7 agree_swap`)
  17. `blend_dong_aswap_50_50` (`0.5 don_dMA32g_frz + 0.5 agree_swap`)
  18. `blend_eq3_don_aswap_room` (`(don_dboth_frz + agree_swap + room_alone) / 3`)

- **Cost cases (5):** `noCommission` (1m/0bp), `base` (1m/5bp), `delay` (5m/5bp), `joint` (5m/10bp), `slippage` (1m/5bp+5bp adverse).
- **Note on `strict.md`:** `room_alone`, `agree_risk`, and `agree_swap` use the exact `strict.schedule` target weights evaluated via standard `trim.so` (matching `strict.py`'s `prior` policy, which differs by at most ~0.8 pp from the vote-gated policy in `strict.md`).
- **Verification:**
  - All 6 perpetual 5m tapes verified via daily SHA-256 against `swing-macd-slices/sources.csv`.
  - Full minute-level ledger reconstruction (`reconcile_trim.verify`, including midpoint truncation causality check) on all 54 non-depleted `base` accounts.
  - 43-month Pearson correlation matrix across the 5 core standalone sleeves.
  - All 3 windows (`older` 700d, `middle` 335d, `recent` 360d) are in-sample.
