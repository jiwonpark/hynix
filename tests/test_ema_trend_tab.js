const assert = require("assert");
const tab = require("../ema-trend-tab.js");

// 1. Aggressive baseline defaults (dampeners OFF by default)
assert.strictEqual(tab.DEFAULT_CONFIG.symbol, "BTC");
assert.strictEqual(tab.DEFAULT_CONFIG.fee_bps_per_side, 0.0);
assert.strictEqual(tab.DEFAULT_CONFIG.use_ema_gate, true);
assert.strictEqual(tab.DEFAULT_CONFIG.ema_fast, 50);
assert.strictEqual(tab.DEFAULT_CONFIG.ema_slow, 200);
assert.strictEqual(tab.DEFAULT_CONFIG.use_hard_sl, true);
assert.strictEqual(tab.DEFAULT_CONFIG.sl_pct, 6.0);
assert.strictEqual(tab.DEFAULT_CONFIG.use_vol_target, false);
assert.strictEqual(tab.DEFAULT_CONFIG.use_breakeven, false);
assert.strictEqual(tab.DEFAULT_CONFIG.use_cooldown, false);
assert.strictEqual(tab.DEFAULT_CONFIG.use_adx_filter, false);
assert.strictEqual(tab.DEFAULT_CONFIG.use_ema_sep, false);

// 2. Normalization & clamping
const cfg = tab.normalizeConfig({
  symbol: "eth",
  lookback_days: 90,
  capital_usd: 2500,
  leverage: 5.0,
  ema_fast: 100,
  ema_slow: 90, // must clamp > ema_fast
  use_vol_target: true,
  vol_target_pct: 30,
});
assert.strictEqual(cfg.symbol, "ETH");
assert.strictEqual(cfg.lookback_days, 90);
assert.strictEqual(cfg.capital_usd, 2500);
assert.strictEqual(cfg.leverage, 5.0);
assert.strictEqual(tab.normalizeConfig({ leverage: 25 }).leverage, 5.0);
assert.ok(cfg.ema_slow >= cfg.ema_fast + 5);
assert.strictEqual(cfg.use_vol_target, true);

const qs = tab.buildQueryParams(cfg, { refresh: true });
assert.ok(qs.includes("symbol=ETH"));
assert.ok(qs.includes("lookback_days=90"));
assert.ok(qs.includes("leverage=5"));
assert.ok(qs.includes("use_vol_target=true"));
assert.ok(qs.includes("refresh=true"));
assert.ok(!tab.buildQueryParams(cfg).includes("refresh=true"));

// 3. Synchronized chart series timestamps & position-independent entry_signals markers
const samplePayload = {
  ok: true,
  symbol: "BTC",
  chart_4h: [
    { time: 1700000000, open: 100, high: 105, low: 98, close: 102, ema_fast: 101, ema_slow: 95, equity_usd: 1000 },
    { time: 1700014400, open: 102, high: 108, low: 101, close: 106, ema_fast: null, ema_slow: 96, equity_usd: 1040 },
    { time: 1700028800, open: 106, high: 110, low: 104, close: 109, ema_fast: 104, ema_slow: 97, equity_usd: 1070 },
  ],
  entry_signals: [
    { id: "s1", side: "LONG", time_4h_sec: 1700000000, time_15m_sec: 1700000000 },
    { id: "s2", side: "LONG", time_4h_sec: 1700000000, time_15m_sec: 1700000900 },
    { id: "s3", side: "LONG", time_4h_sec: 1700028800, time_15m_sec: 1700028800 },
  ],
};
const synced = tab.buildSynchronizedChartData(samplePayload, "4h");
assert.strictEqual(synced.candles.length, 3);
// Every series shares the exact same ordered timestamps (whitespace point for null ema_fast!)
assert.deepStrictEqual(synced.emaFast.map((p) => p.time), [1700000000, 1700014400, 1700028800]);
assert.deepStrictEqual(synced.emaSlow.map((p) => p.time), [1700000000, 1700014400, 1700028800]);
assert.deepStrictEqual(synced.equity.map((p) => p.time), [1700000000, 1700014400, 1700028800]);
assert.strictEqual("value" in synced.emaFast[1], false);
// Two 15m signals inside the same 4h candle collapse cleanly into L×2 marker on that bar
assert.strictEqual(synced.markers.length, 2);
assert.strictEqual(synced.markers[0].text, "L×2");
assert.strictEqual(synced.markers[1].text, "L");

// 4. Payload loading state & 5-year replay report link
tab.applyPayload(samplePayload);
assert.strictEqual(tab.loaded, true);
assert.strictEqual(tab.streamError, "");
const fs = require("fs");
const path = require("path");
const src = fs.readFileSync(path.join(__dirname, "../ema-trend-tab.js"), "utf8");
assert.ok(src.includes('href="ema-trend-yearly-replay.html"'), "EMA Trend tab must link to 5-Year Yearly Replay Report");

console.log("test_ema_trend_tab.js: ALL PASSED");

