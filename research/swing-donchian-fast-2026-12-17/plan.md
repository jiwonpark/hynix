# Plan: Sub-hourly Donchian + Regime Timeframe Scaling (`swing-donchian-fast-2026-12-17`)

**Question:** If we move the audited 1h Donchian + regime strategy onto smaller bars (`30m`, `15m`, `5m`), does the higher trade frequency increase net compounded growth, or do fee drag and microstructure noise erode it?

**Hypothesis:** Under strict `trim.so` execution (1m delay, 5 bp/side taker fee, signed historical funding, 25% printed taker volume cap), net edge per dollar traded and break-even fee will decline as bars shorten below `60m`, turning negative at `5m`–`15m` once gross edge falls below `5 bp/side`.

## Pre-registered grid (18 rules × 5 cost cases × 3 windows = 270 accounts)

- **Universe:** 6 USDT perpetuals (`BTC`, `ETH`, `SOL`, `XRP`, `BNB`, `DOGE`), starting with 1,000 USDT each window, shared 5× entry gross cap (strategy gross capped at 2.0×).
- **Windows:** `older` (700d), `middle` (335d), `recent` (360d) — identical to `swing-donchian-1h`.
- **Sizing:** `v10` (10% annualized vol target using causal 168h trailing hourly realized vol mapped causally to each bar, split by `1/√6`), **frozen at entry** (`frz=True`) so we never pay fees on tiny drift rebalances between signals.
- **Data:** Verified 5-minute perpetual close archive (`raw.perp`, daily SHA-256 checked against `swing-macd-slices/sources.csv`). `5m` bars use close-only; `15m`/`30m`/`60m` aggregate high/low from their constituent 5-minute closes.
- **Rules (18):**
  - `Don(24/12)` + `1D SMA32` entry-gate on `5m`, `15m`, `30m`, `60m` (4)
  - `Don(24/12)` + proportionally scaled `24×TF SMA32` entry-gate (`2h`, `6h`, `12h`) on `5m`, `15m`, `30m` (3)
  - `Don(24/12)` + `1D dboth` hard gate on `5m`, `15m`, `30m`, `60m` (4)
  - `Don(24/12)` unfiltered control on `5m`, `15m`, `30m` (3)
  - Same `24h/12h` wall-clock window on finer bars: `m15_96_48_dMA32g_v10_frz`, `m30_48_24_dMA32g_v10_frz` (2)
  - Intermediate wall-clock on finer bars: `m15_48_24_dMA32g_v10_frz` (`12h/6h`), `m5_48_24_dMA32g_v10_frz` (`4h/2h`) (2)
- **Cost cases (5):**
  - `noCommission` (1m lag, 0 bp/side)
  - `maker2` (1m lag, 2 bp/side — **optimistic** lower bound; instant taker-VWAP fill with no queue miss or adverse selection)
  - `base` (1m lag, 5 bp/side)
  - `delay` (5m lag, 5 bp/side)
  - `joint` (5m lag, 10 bp/side)
- **Verification:**
  - Daily SHA-256 digest verification on all 6 coins.
  - Truncation causality test on `5m` `BTC` `Don(24/12)`.
  - Full minute-level ledger reconstruction via `reconcile_trim.verify` on all 54 non-depleted `base` accounts.
  - Report `gross_bp`, `net_bp`, `breakeven_bp` (`(pnl + funding) / turnover * 1e4`), and `fee_share` (`commissions / pnl`) alongside CAGR, worst intraminute stress DD, and Calmar.
