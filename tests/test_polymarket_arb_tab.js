const assert = require("assert");
const tab = require("../polymarket-arb-tab.js");

const cfg = tab.normalizeConfig({
  trade_size_usd: 250,
  min_dutch_net_pct: 0.75,
  min_maker_spread_cents: 4.5,
  maker_zero_fee_only: true,
});
assert.strictEqual(cfg.trade_size_usd, 250);
assert.strictEqual(cfg.min_dutch_net_pct, 0.75);
assert.strictEqual(cfg.min_maker_spread_cents, 4.5);

const clamped = tab.normalizeConfig({ trade_size_usd: 1, min_maker_spread_cents: 999 });
assert.strictEqual(clamped.trade_size_usd, 25);
assert.strictEqual(clamped.min_maker_spread_cents, 50);

const qs = tab.buildQueryParams(cfg);
assert.ok(qs.includes("trade_size_usd=250"));
assert.ok(qs.includes("min_dutch_net_pct=0.75"));
assert.ok(qs.includes("min_maker_spread_cents=4.5"));
assert.ok(!qs.includes("refresh=true"));
assert.ok(tab.buildQueryParams(cfg, { refresh: true }).includes("refresh=true"));

assert.strictEqual(tab.fmtCompactUsd(1520000), "$1.52M");
assert.strictEqual(tab.fmtCompactUsd(24800), "$24.8k");
assert.strictEqual(tab.fmtSignedPct(1.25), "+1.25%");
assert.strictEqual(tab.fmtSignedUsd(12.5), "+$12.50");

tab.chimeSeenIds.clear();
tab.config = tab.normalizeConfig({ chime_enabled: true });
const sample = {
  ok: true,
  connected: true,
  last_scan_ms: 1700000000000,
  summary: { events_scanned: 100, markets_scanned: 2400, maker_qualified_count: 14, blocked_augmented_count: 20 },
  dutch_books: [{ id: "dutch:test", alert_qualified: true, net_pct: 1.5, net_usd: 15 }],
  ladders: [],
};
assert.deepStrictEqual(tab.checkChime(sample), ["dutch:test"]);
assert.deepStrictEqual(tab.checkChime(sample), []);

tab.applyPayload(sample);
assert.strictEqual(tab.connected, true);
assert.strictEqual(tab.eventsScanned, 100);
assert.strictEqual(tab.marketsScanned, 2400);
assert.strictEqual(tab.makerCount, 14);
assert.strictEqual(tab.blockedCount, 20);
assert.strictEqual(tab.streamError, "");

console.log("test_polymarket_arb_tab.js: ALL PASSED");
