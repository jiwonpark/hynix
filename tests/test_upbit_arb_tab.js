const assert = require("assert");
const tab = require("../upbit-arb-tab.js");

// 1. Config normalization & clamping
const cfg = tab.normalizeConfig({
  trade_size_usd: 2500,
  min_net_pct: 1.25,
  binance_spot_fee_bps: 7.5,
  include_krw_to_usdt: false,
  use_max_withdraw_fee: true,
  max_withdraw_fee_usd: 2.0,
});
assert.strictEqual(cfg.trade_size_usd, 2500);
assert.strictEqual(cfg.min_net_pct, 1.25);
assert.strictEqual(cfg.binance_spot_fee_bps, 7.5);
assert.strictEqual(cfg.include_krw_to_usdt, false);

const clamped = tab.normalizeConfig({ trade_size_usd: 10, min_net_pct: -5, binance_spot_fee_bps: 999 });
assert.strictEqual(clamped.trade_size_usd, 50);
assert.strictEqual(clamped.min_net_pct, 0);
assert.strictEqual(clamped.binance_spot_fee_bps, 50);

// 2. Query serialization mirrors every live strategy condition
const qs = tab.buildQueryParams(cfg);
assert.ok(qs.includes("trade_size_usd=2500"));
assert.ok(qs.includes("min_net_pct=1.25"));
assert.ok(qs.includes("include_krw_to_usdt=false"));
assert.ok(qs.includes("binance_spot_fee_bps=7.5"));

// 3. Formatting helpers
assert.strictEqual(tab.fmtSignedPct(1.685), "+1.69%");
assert.strictEqual(tab.fmtSignedPct(-0.23), "-0.23%");
assert.strictEqual(tab.fmtSignedUsd(16.85), "+$16.85");
assert.strictEqual(tab.fmtSignedUsd(-2.29), "-$2.29");
assert.strictEqual(tab.fmtDuration(45), "45s");
assert.strictEqual(tab.fmtDuration(135), "2m 15s");

// 4. Payload application & chime deduplication
tab.chimeSeenIds.clear();
tab.config = tab.normalizeConfig({ chime_enabled: true });
const samplePayload = {
  ok: true,
  connected: true,
  last_scan_ms: 1700000000000,
  summary: { open_wallet_book_swept: 12, blocked_count: 4, alert_qualified: 1 },
  open_opportunities: [
    { symbol: "SOL", alert_qualified: true, net_pct: 1.4, net_usd: 14.0 },
    { symbol: "BTC", alert_qualified: false, net_pct: -0.3, net_usd: -3.0 },
  ],
  blocked_audit: [],
};
const firstHits = tab.checkChime(samplePayload);
assert.deepStrictEqual(firstHits, ["SOL"]);
const secondHits = tab.checkChime(samplePayload);
assert.deepStrictEqual(secondHits, []);

tab.applyPayload(samplePayload);
assert.strictEqual(tab.connected, true);
assert.strictEqual(tab.openCount, 12);
assert.strictEqual(tab.blockedCount, 4);
assert.strictEqual(tab.qualifiedCount, 1);
assert.strictEqual(tab.streamError, "");

// 5. Futures basis pill (backwardation warning vs clean basis)
const backwardBadge = tab.hedgeBadgeHtml("BINANCE_FUT", -0.19, -6.28);
assert.ok(backwardBadge.includes("uab-pill bad"), "deep backwardation must show red bad pill");
assert.ok(backwardBadge.includes("-6.3% basis"), "backwardation must render formatted basis %");
const cleanBadge = tab.hedgeBadgeHtml("LIGHTER_0BP", 0.005, -0.12);
assert.ok(cleanBadge.includes("clean -0.1%"), "tight basis (<0.5%) must show green clean pill");

// 6. Empirical Playbook strategy controls & badge
const sqCfg = tab.normalizeConfig({
  playbook_filter: "transfer_squeeze",
  max_fut_basis_pct: -1.5,
  max_funding_8h_pct: -0.08,
});
assert.strictEqual(sqCfg.playbook_filter, "TRANSFER_SQUEEZE");
assert.strictEqual(sqCfg.max_fut_basis_pct, -1.5);
assert.strictEqual(sqCfg.max_funding_8h_pct, -0.08);
assert.strictEqual(tab.normalizeConfig({ playbook_filter: "bogus" }).playbook_filter, "ALL");
const sqQs = tab.buildQueryParams(sqCfg);
assert.ok(sqQs.includes("playbook_filter=TRANSFER_SQUEEZE"));
assert.ok(sqQs.includes("max_fut_basis_pct=-1.5"));
assert.ok(sqQs.includes("max_funding_8h_pct=-0.08"));

const pbSq = tab.playbookBadgeHtml({ playbook: "TRANSFER_SQUEEZE", empirical_survival_120s_pct: 15.0, rationale: "test" });
assert.ok(pbSq.includes("TRANSFER SQUEEZE") && pbSq.includes("15%"));
const pbInv = tab.playbookBadgeHtml({ playbook: "INVENTORY_BURST", empirical_survival_120s_pct: 0.0, rationale: "test" });
assert.ok(pbInv.includes("INVENTORY ONLY") && pbInv.includes("0%"));

// 7. Kimchi Squeeze branding & Hamburger Menu drawer contract in index.html
const fs = require("fs");
const path = require("path");
const html = fs.readFileSync(path.join(__dirname, "../index.html"), "utf8");
assert.ok(html.includes('id="mainMenuToggle"'), "Hamburger toggle button must exist");
assert.ok(html.includes('id="mainNavDrawer"'), "Slide-over navigation drawer must exist");
assert.ok(html.includes("<strong>Kimchi Squeeze</strong>"), "Nav item must be renamed to Kimchi Squeeze");
assert.ok(html.includes("function openMainNavDrawer()"), "Drawer open handler must exist");
assert.ok(html.includes("function closeMainNavDrawer()"), "Drawer close handler must exist");

console.log("test_upbit_arb_tab.js: ALL PASSED");
