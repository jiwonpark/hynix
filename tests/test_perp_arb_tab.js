const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const tab = require("../perp-arb-tab.js");

// 1. Config normalization, clamping, and fee presets
const takerCfg = tab.normalizeConfig({
  venue_scope: "all",
  trade_size_usd: 5000,
  fee_mode: "taker",
  min_net_basis_bps: 12,
  use_min_funding_apr: true,
  min_funding_apr: 40,
  lookback_days: 14,
});
assert.equal(takerCfg.venue_scope, "all");
assert.equal(takerCfg.trade_size_usd, 5000);
assert.equal(takerCfg.lighter_fee_bps, 0.0);
assert.equal(takerCfg.binance_fee_bps, 5.0);
assert.equal(takerCfg.bybit_fee_bps, 5.5);
assert.equal(takerCfg.hyperliquid_fee_bps, 4.5);
assert.equal(takerCfg.lookback_days, 14);

const makerCfg = tab.normalizeConfig({ fee_mode: "maker" });
assert.equal(makerCfg.binance_fee_bps, 2.0);
assert.equal(makerCfg.bybit_fee_bps, 2.0);
assert.equal(makerCfg.hyperliquid_fee_bps, 1.5);

const customCfg = tab.normalizeConfig({
  fee_mode: "custom",
  lighter_fee_bps: 1.5,
  binance_fee_bps: 3.0,
  trade_size_usd: 1,
  max_oracle_diff_bps: 9999,
  lookback_days: 99,
});
assert.equal(customCfg.lighter_fee_bps, 1.5);
assert.equal(customCfg.binance_fee_bps, 3.0);
assert.equal(customCfg.trade_size_usd, 50);
assert.equal(customCfg.max_oracle_diff_bps, 500);
assert.equal(customCfg.lookback_days, 14);
assert.equal(tab.normalizeConfig({ lookback_days: 5 }).lookback_days, 7);

// 2. Query serialization
const scanQs = tab.buildScanQueryParams(takerCfg);
assert.ok(scanQs.includes("venue_scope=all"));
assert.ok(scanQs.includes("trade_size_usd=5000"));
assert.ok(scanQs.includes("fee_mode=taker"));
assert.ok(!scanQs.includes("refresh=true"));
assert.ok(tab.buildScanQueryParams(takerCfg, { refresh: true }).includes("refresh=true"));

const histQs = tab.buildHistoryQueryParams(
  { asset: "SKHY", long_venue: "Lighter", short_venue: "Binance" },
  takerCfg
);
assert.ok(histQs.includes("asset=SKHY"));
assert.ok(histQs.includes("long_venue=Lighter"));
assert.ok(histQs.includes("short_venue=Binance"));
assert.ok(histQs.includes("lookback_days=14"));

// 3. Formatting helpers
assert.equal(tab.fmtSignedBps(49.7), "+49.7 bp");
assert.equal(tab.fmtSignedBps(-3.2), "-3.2 bp");
assert.equal(tab.fmtSignedPct(232.8), "+232.8%");
assert.equal(tab.fmtSignedUsd(12.5), "+$12.50");
assert.equal(tab.fmtCompactUsd(362_000_000), "$362.00M");
assert.equal(tab.fmtCompactUsd(24_800), "$24.8k");

// 4. Chime deduplication and payload state application
tab.chimeSeenIds.clear();
tab.config = tab.normalizeConfig({ chime_enabled: true });
const sample = {
  ok: true,
  connected: true,
  last_scan_ms: 1760000000000,
  summary: {
    pairs_scanned: 177,
    l2_enriched_count: 16,
    qualified_count: 2,
    double_convergence_count: 1,
    blocked_oracle_count: 3,
  },
  opportunities: [
    { id: "SKHY:Lighter->Binance", asset: "SKHY", alert_qualified: true, net_basis_bps: 39.7, net_funding_apr: 232.8 },
  ],
};
assert.deepEqual(tab.checkChime(sample), ["SKHY:Lighter->Binance"]);
assert.deepEqual(tab.checkChime(sample), []);

tab.applyPayload(sample);
assert.equal(tab.connected, true);
assert.equal(tab.pairsScanned, 177);
assert.equal(tab.l2Count, 16);
assert.equal(tab.qualifiedCount, 2);
assert.equal(tab.blockedCount, 3);
assert.equal(tab.streamError, "");

// 5. Verify index.html registration & loading gate contract
const html = fs.readFileSync(path.join(__dirname, "../index.html"), "utf8");
assert.match(html, /id="navTabPerpArb"/, "Hamburger menu must include navTabPerpArb");
assert.match(html, /<div id="tabContentPerpArb"[^>]*mainTabLoading[^>]*aria-busy="true"/, "tabContentPerpArb must use shared loading gate");
assert.match(html, /src="perp-arb-tab\.js/, "index.html must load perp-arb-tab.js");
assert.match(html, /perparb:\s*\{\s*id:\s*"tabContentPerpArb"/, "mainTabLoadingConfig must register perparb");
assert.match(html, /savedTab === "perpArb"/, "savedTab restore must include perpArb");

console.log("test_perp_arb_tab.js: ALL PASSED");
