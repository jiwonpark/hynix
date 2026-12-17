# Sub-hourly Donchian + Regime Timeframe Scaling (`swing-donchian-fast-2026-12-17`)

Strict minute-level `trim.so` study testing whether moving the `1h` Donchian + regime breakout strategy down to `30m`, `15m`, and `5m` bars increases net compounded growth. **Offline research only; all 3 windows are in-sample.**

See [plan.md](plan.md) for the pre-registered grid and [sdf_run.py](sdf_run.py) for the exact generator and auditor.

## Key conclusion

**No — shortening the breakout timeframe destroys both edge and compounding, even at `0 bp` once you reach `5m`.**

- `0 / 90` rule/cost pairs passed the 100%/month doubling target.
- `4 / 18` rules finished positive in all 3 windows at `base` (`1m` delay, `5 bp/side`) — and **all 4 use a `24h/12h` wall-clock channel** (`m60_24_12_dMA32g`, `m60_24_12_dboth`, `m30_48_24_dMA32g`, `m15_96_48_dMA32g`).
- Scaling the `Don(24/12)` channel down in wall-clock time monotonically collapses gross edge per dollar traded (`15.38 bp` → `6.04 bp` → `1.43 bp` → `−0.28 bp`). Proportionally scaling the regime filter (`sMA32g`: `12h`/`6h`/`2h SMA32`) produces the exact same collapse.
- On `5m` (`2h/1h` channel), **every single variant loses money even at `0 bp` (`noCommission`)** because intraday breakouts are dominated by spread/impact and short-horizon mean reversion.
- Keeping the **same `24h/12h` wall-clock window** on finer bars (`m30_48_24`, `m15_96_48`) preserves profitability, confirming the edge lives in the physical `24h/12h` horizon rather than bar count — though extra whipsaw fills slightly lower `base` CAGR vs `60m` (`+10.64%` / `+8.90%` vs `+11.26%`).

## Results (18 rules × 5 cost cases × 3 windows = 270 accounts)

All rules use `v10` sizing (10% annualized vol target from causal 168h hourly vol, split by `1/√6`, **frozen at entry** so zero fees are spent on drift rebalancing). `maker2` is an **optimistic** lower-bound proxy (`2 bp/side`, instant taker-VWAP fill, no limit-order queue miss or adverse selection). `be_bp` is the exact break-even commission per side `(pnl + funding) / turnover × 10,000`.

### 1. Scaling `Don(24/12)` with `1D SMA32` entry-gate (bar-count fixed)

| Rule | Wall-clock channel | Fills (base) | Gross bp | Break-even bp | Net bp | 0 bp CAGR | `maker2` (2 bp) | Base (1m/5bp) | Delay (5m/5bp) | Joint (5m/10bp) | Worst DD (base) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `m60_24_12_dMA32g_v10_frz` | `24h / 12h` | 6,600 | `15.38` | `14.87` | `9.87` | `+18.20%` | `+15.46%` | `+11.26%` | `+12.68%` | `+5.88%` | `−18.34%` |
| `m30_24_12_dMA32g_v10_frz` | `12h / 6h` | 12,487 | `6.04` | `5.84` | `0.84` | `+14.70%` | `+9.26%` | `+1.54%` | `+2.84%` | `−8.60%` | `−19.54%` |
| `m15_24_12_dMA32g_v10_frz` | `6h / 3h` | 25,441 | `1.43` | `1.37` | `−3.63` | `+7.21%` | `−3.05%` | `−16.18%` | `−15.07%` | `−32.56%` | `−38.06%` |
| `m5_24_12_dMA32g_v10_frz` | `2h / 1h` | 79,202 | `−0.28` | `−0.28` | `−5.28` | `−2.64%` | `−30.12%` | `−55.15%` | `−53.99%` | `−73.76%` | `−78.04%` |

### 2. Full 18-rule table (sorted by `base` CAGR)

| Rule | Fills | Gross bp | BE bp | Net bp | Worst DD | Calmar | 0 bp | 2 bp* | Base (5bp) | Delay (5m/5bp) | Joint (5m/10bp) | Older / Mid / Recent (base) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `m60_24_12_dMA32g_v10_frz` | 6,600 | 15.38 | 14.87 | 9.87 | −18.34% | 0.61 | +18.20% | +15.46% | **+11.26%** | +12.68% | +5.88% | +7.66 / +11.21 / +25.56 |
| `m60_24_12_dboth_v10_frz` | 5,490 | 16.94 | 16.41 | 11.41 | −15.79% | **0.69** | +16.48% | +13.84% | **+10.82%** | +12.02% | +6.77% | +6.09 / +17.97 / +18.34 |
| `m30_48_24_dMA32g_v10_frz` | 7,544 | 13.64 | 13.18 | 8.18 | −18.13% | 0.59 | +18.47% | +15.45% | **+10.64%** | **+13.18%** | +4.95% | +8.28 / +15.11 / +18.08 |
| `m15_96_48_dMA32g_v10_frz` | 8,420 | 11.75 | 11.34 | 6.34 | −20.29% | 0.44 | +17.21% | +14.00% | **+8.90%** | +10.14% | +1.83% | +8.77 / +17.76 / +8.16 |
| `m30_24_12_dboth_v10_frz` | 10,212 | 8.14 | 7.91 | 2.91 | −14.50% | 0.34 | +15.71% | +11.63% | +4.96% | +6.19% | −3.57% | −4.65 / +18.52 / +6.48 |
| `m30_24_12_dMA32g_v10_frz` | 12,487 | 6.04 | 5.84 | 0.84 | −19.54% | 0.08 | +14.70% | +9.26% | +1.54% | +2.84% | −8.60% | −9.97 / +12.02 / +5.10 |
| `m30_24_12_sMA32g_v10_frz` | 12,986 | 5.95 | 5.74 | 0.74 | −23.45% | 0.06 | +14.99% | +9.24% | +1.39% | +3.04% | −8.58% | −10.06 / +11.60 / +5.03 |
| `m15_48_24_dMA32g_v10_frz` | 14,128 | 5.74 | 5.57 | 0.57 | −22.66% | 0.04 | +15.25% | +9.33% | +0.99% | +2.39% | −9.82% | −9.23 / +16.32 / −1.63 |
| `m30_24_12_none_v10_frz` | 23,842 | 2.95 | 2.82 | −2.18 | −38.51% | −0.26 | +12.88% | +3.70% | −10.10% | −7.78% | −25.48% | −33.74 / +9.79 / −8.47 |
| `m15_24_12_dboth_v10_frz` | 20,686 | 1.98 | 1.90 | −3.10 | −31.69% | −0.37 | +7.09% | −1.28% | −11.75% | −10.70% | −26.12% | −29.62 / +3.02 / −14.46 |
| `m15_24_12_dMA32g_v10_frz` | 25,441 | 1.43 | 1.37 | −3.63 | −38.06% | −0.43 | +7.21% | −3.05% | −16.18% | −15.07% | −32.56% | −33.81 / −3.91 / −19.92 |
| `m15_24_12_sMA32g_v10_frz` | 26,743 | 1.40 | 1.32 | −3.68 | −34.56% | −0.50 | +5.92% | −4.37% | −17.32% | −16.82% | −34.42% | −28.69 / −8.10 / −26.23 |
| `m5_48_24_dMA32g_v10_frz` | 43,312 | 0.66 | 0.64 | −4.36 | −54.67% | −0.56 | +6.27% | −10.64% | −30.43% | −29.80% | −51.35% | −52.14 / −21.01 / −33.91 |
| `m15_24_12_none_v10_frz` | 47,947 | 0.35 | 0.32 | −4.68 | −60.52% | −0.59 | +2.23% | −15.45% | −35.90% | −33.81% | −55.25% | −59.10 / −13.97 / −48.07 |
| `m5_24_12_dboth_v10_frz` | 65,002 | −0.16 | −0.16 | −5.16 | −70.86% | −0.66 | −1.07% | −23.57% | −47.03% | −45.69% | −66.87% | −70.35 / −37.55 / −52.39 |
| `m5_24_12_dMA32g_v10_frz` | 79,202 | −0.28 | −0.28 | −5.28 | −78.04% | −0.71 | −2.64% | −30.12% | −55.15% | −53.99% | −73.76% | −77.45 / −48.24 / −60.00 |
| `m5_24_12_sMA32g_v10_frz` | 82,726 | −0.09 | −0.10 | −5.10 | −78.25% | −0.71 | −1.95% | −30.64% | −55.84% | −54.29% | −74.31% | −77.77 / −48.62 / −61.48 |
| `m5_24_12_none_v10_frz` | 133,971 | −0.34 | −0.33 | −5.33 | −91.72% | −0.82 | −12.44% | −52.69% | −75.66% | −74.24% | −86.54% | −91.61 / −69.60 / −82.31 |

*\*`maker2` (2 bp) is an optimistic lower-bound proxy using instant taker-VWAP fills with no queue miss or adverse selection.*

## Verification

- All 6 perpetual 5-minute tapes (`529,781` bars each) matched their daily SHA-256 digests against `swing-macd-slices/sources.csv`.
- Truncation causality verified on `5m` `BTC` `Don(24/12)` at index `134,047`.
- Full minute-level ledger reconstruction (`reconcile_trim.verify`): **54 audited `base` accounts**, **36,158,400 minutes**, **626,739 fills**, max equity error **`1.76e-10` USDT**, **0** invalid entry exposure bounds.
