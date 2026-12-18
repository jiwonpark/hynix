# Iteration 5 Plan — Robustness, De-Levering & Zero-Parameter Ablation Audit

**Folder:** `research/swing-oracle-iter5-2026-12-18/`
**Benchmark (ex-post ceiling):** 6-coin average `ZigZag(2%)` `1×` 5 bp log-growth: `older = 38.957`, `middle = 22.024`, `recent = 15.955`, `total = 76.936`.
**Offline research only; all 3 windows are in-sample.**

## Goal: Try to break Iteration 4's `Calmar 3.61–3.76` result
Before building further, test whether the `Calmar 3+` jump survives:
1. **Zero-parameter ablation (no continuous clip, no no-chase):** `room_alone + endpoint_risk` (`1.0×` and `0.5×` gross-matched `~1.3×`), `room_alone + agree_risk + endpoint_risk`, and `rm4h_ema_nc + endpoint_risk`.
2. **De-levered scaling (`~1.1×–2.6×` peak gross):** `orth_rm4c_end_100` at `0.33×, 0.50×, 0.67×, 1.00×`; `tri_rm4c_ag4c_end` at `0.33×, 0.50×, 0.67×, 1.00×`; `tri_rm4c_ag4_end_hi` at `0.50×, 0.67×, 1.00×`.
3. **Leave-one-coin-out (6 subsets):** Zero out each of `BTC, ETH, SOL, XRP, BNB, DOGE` in `orth_rm4c_end_100` (rescaling remaining 5 by `6/5`).
4. **Execution-delay & tighter liquidity caps:** Extra `+4h` signal delay (`t4 + 240`) and `share = 5%` / `10%` of printed taker volume on `orth_rm4c_end_100`.
5. **Fee-stress ladder (`5, 10, 15, 20, 30 bp/side`)** on `orth_rm4c_end_100`, `orth_050x`, `tri_rm4c_ag4c_end`, and `room_plus_end_raw` (printed and saved to `fee_stress.csv`).
