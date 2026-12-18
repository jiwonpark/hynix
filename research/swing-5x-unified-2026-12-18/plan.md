# 5× Leverage Feasibility & Unified Replay + Distribution (`swing-5x-unified-2026-12-18`)

**Benchmark (ex-post ceiling):** 6-coin average `ZigZag(2%)` `1×` 5 bp log-growth: `older = 38.957`, `middle = 22.024`, `recent = 15.955`, `total = 76.936`.
**Offline research only; all 3 windows are in-sample.**

## Goals
1. **Test true `5×` leverage feasibility inside `trim.so` (`lev = 5`):**
   - Measure `avgGross`, `p95Gross`, `grossMax`, `peakEntry`, `peakBound`, `invalid` (margin rejections), `forced` (forced trims), `dead` (liquidations), `worst_dd` (intraminute adverse stress DD), `ulcer`, `max_uw_d`, `CAGR`, `Calmar`, `BE bp`, `joint (5m/10bp)`, and Oracle Capture %.
   - Compare safe-buffer `5×` (`vt65_025x/050x/075x/100x`), scaled vol-targeting (`1.25×/1.50×/2.00×` capped at `4.5×` / `4.8×`), higher vol targets (`vt80/100/120`), **per-coin vol-targeting** (`vt_coin_65/100`), `gsoft` conviction ramp, and `tri_c` + vol-targeting.
2. **Integrate the Win/Loss Distribution & 3-Window Underwater Drawdown directly into the original 3-pane interactive replay chart** (`replay.html`) so everything is inspectable in one unified screen.
