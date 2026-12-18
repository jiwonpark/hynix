# Paper-Trading Bot Specification — Short-Burst Sniper (`tp_8p_1m` / `tp8_b_05_30`)

**Status:** Strictly **offline specification & paper-trading reference** (no live orders, no API keys, no exchange calls included).
**Universe:** 6 Binance USDⓈ-M Perpetuals: `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `XRPUSDT`, `BNBUSDT`, `DOGEUSDT`.
**Margin mode:** Cross-margin at **`5×` max leverage** (strategy caps target gross at `2.5×`, historical peak intraday gross `≤ 3.73×`, `0` liquidations in `2022–2026`).

---

## 1. Strategy Rules (Plain English + Exact Math)

Every **closed 1-hour candle** (UTC `XX:00:00`), compute for each coin `j ∈ {BTC, ETH, SOL, XRP, BNB, DOGE}` using strictly closed historical candles (require at least **31 days / 744 hours** of history before going live):

1. **4-hour price burst & volume spike (entry trigger):**
   - `ret1[t] = close[t] / close[t-1] − 1`
   - `ret4[t] = close[t] / close[t-4] − 1`
   - `vol168[t] = std(ret1[t-167 : t])` (floored at `0.001`)
   - `z4[t] = ret4[t] / (vol168[t] × 2)`
   - `qv_med[t] = median(quoteVol[t-167 : t])`
   - `qv4_rat[t] = sum(quoteVol[t-3 : t]) / (4 × qv_med[t])`
   - **Burst fires** if `|z4[t]| > 2.0` **AND** `qv4_rat[t] > 2.0`. Direction `d = sign(ret4[t])` (`+1` long, `-1` short).

2. **30-day direction & tail-risk weight (`room_1h` & `baskets.risks`):**
   - Look at the last 30 completed rolling 24-hour windows `k = 0..29` ending at `t − k × 24h` (using 1-minute or 1-hour rolling high/low vs prior 24h close `y`):
     - `down_k = 1 − low24_k / y_k`
     - `up_k = high24_k / y_k − 1`
     - `lvl_down = max(0, percentile_90(down_0..29))`
     - `lvl_up = max(0, percentile_90(up_0..29))`
   - Per-coin base risk weights:
     - `r_long = min(1.0, 0.03 / (5.0 × (lvl_down + 0.002)))`
     - `r_short = min(1.0, 0.03 / (5.0 × (lvl_up + 0.002)))`
   - **30-day direction:** `room = sign(r_long − r_short)` (rounded to 10 decimals).
   - **Filter:** Only enter if `d == room` (blocks counter-trend fake-outs).

3. **Optional No-Chase Filter (`tp8_b_05_30` only; skip for simpler `tp_8p_1m`):**
   - `ema48[t] = EMA(close, span=48)`
   - `vol24[t] = max(vol168[t] × sqrt(24), 0.005)`
   - `ext48[t] = d × (close[t] / ema48[t] − 1) / vol24[t]`
   - Only enter if `0.5 ≤ ext48[t] ≤ 3.0` (skips flat whipsaws near `EMA48` and extreme `> 3×` daily-vol blow-offs).

4. **Position size (locked at entry — DO NOT rebalance while open!):**
   - `vol_ann_avg = mean_across_6_coins(max(0.15, vol168 × sqrt(8760)))`
   - `kelly_mult = clip((0.65 / vol_ann_avg)², 0.10, 2.0)`
   - `r_dir = r_long if d == +1 else r_short`
   - `raw_weight = risk_scale × r_dir × 2.5 × kelly_mult` (where `risk_scale ∈ (0, 1]` from the Risk Menu in `risk_sizing.csv` — e.g. `0.33` for `~-14%` max drop, `0.50` for `~-20%`, `1.00` for full size).
   - **Portfolio gross cap:** If `sum(|active_weights|)` across all 6 coins exceeds `2.5` (or `2.5 × risk_scale`), proportionally scale all active targets down so `sum(|w|) == 2.5`.
   - Convert to quantity: `qty = floor_to_step((equity_usdt × weight) / mark_price, stepSize)`. Skip if notional `< 5.5 USDT`.

5. **Hold & Exit (per coin, independent of account PnL/margin):**
   - Lock the signal entry price `ep = close[t]` and the entered `qty`.
   - **Take-Profit (`+8%`):** Check every **closed 1-minute candle** (or place a **reduce-only limit order** at `ep × 1.08` for longs / `ep × 0.92` for shorts to save on maker fees `0.02%` vs `0.05%`!). If triggered: close coin to `0`, and allow a fresh entry if a new trigger fires on the next closed 1-hour bar.
   - **48-hour deadline:** If the `+8%` take-profit has not hit after **48 hours**, close coin to `0` at the 48th closed 1-hour bar. (If a fresh trigger fires on that exact bar, immediately enter the new 48h leg.)
   - **No stop-loss, no trailing stop, no hourly drift rebalancing.**

---

## 2. Mandatory Execution Safeguards (Live / Paper Engine)
Separate from strategy logic (never expose as fake strategy switches):
- **Stale-data guard:** Refuse new entries if latest closed 1h candle is `> 90s` old (or 1m TP feed is `> 15s` old).
- **Hard gross ceiling:** Block any order that would push actual portfolio gross `sum(|pos_qty × mark_px|) / equity > 4.0×` (leaving full cushion below `5×` margin).
- **Kill-switch (circuit breaker):** Pause new entries (and optionally flatten) if account equity drops `> 20%` intraday or `> target_max_dd + 5%` from high-water mark, requiring manual reset.
- **Idempotency:** Use deterministic `clientOrderId = f"{rule}-{coin}-{bar_ts_ms}-{action}"` so network retries never double-fill.
- **Reconciliation:** On startup and every 5 minutes, compare exchange open positions + open reduce-only TP orders against local state file (`paper_state.json`); never assume a fill without exchange confirmation.
- **Graceful restart:** Persist per-coin `{dir, entry_px, entry_ts, expire_ts, qty}` atomically to disk on every state transition.

---

## 3. Standalone Reference Implementation
See [paper_signal_engine.py](paper_signal_engine.py) — strictly offline, pure `numpy`/`pandas`, verified to match our audited `nc_scan.py` signal generator (`max diff = 0.0`).
