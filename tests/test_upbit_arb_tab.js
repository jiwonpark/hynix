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


// A trial refresh must keep the rules editor intact, surface stale marks and
// compare the two liquidation estimates instead of comparing open equity.
const trialNodes = {};
for (const id of ["#uabTrialTime", "#uabTrialSummary", "#uabTrialBody", "#uabTrialRules",
  "upbitCarryControlsWrap","uabCarryTime","upbitCarryLiveWrap","uabCarryMethods"]) {
  trialNodes[id] = { dataset: {}, querySelectorAll: () => [], innerHTML: "" };
}
global.document = {
  getElementById(id) {
    return id === "carry-comparison" ? { querySelector: selector => trialNodes[selector] } : trialNodes[id];
  },
};
const arm = {
  accounts: {combined: {realized_pnl_usd:0, total_fees_usd:0.11, total_funding_usd:0, equity_usd:999.90},
    upbit:{cash_usd:100},hedge:{free_collateral_usd:100}},
  max_dd_pct:0.06, utilization_pct:80, mean_utilization_pct:50,
  stale_symbols:[], fills:0, signal_count:1, wins:0, closed:0, captured:0, covered:0,
  candidates:[], open_positions:[], closed_trades:[], entry_signals:[],
};
const now = Date.now();
const trial = {
  started_at_ms: now-5000, last_eval_ms:now, last_eval_kst:"TEST KST", ok:true,
  quoted_books:20,expected_books:21,eligible_books:19,spike_premium_pct:0.5,
  net_difference_usd:0.35, spike_count:0, scans:2, rules:{four:{},basket:{ticket_usd:10}},
  four:{...arm,net_if_closed_usd:-0.50}, basket:{...arm,net_if_closed_usd:-0.15,exit_pricing:{fixed_net_usd:-0.165,delta_usd:0.015}},
  curve:[[now-5000,0,0],[now,-0.50,-0.15]],
};
tab.payload = {carry_comparison:trial};
tab.renderComparison();
assert.ok(trialNodes["#uabTrialSummary"].innerHTML.includes("Basket ahead by $0.35"));
assert.ok(trialNodes["#uabTrialSummary"].innerHTML.includes("-$0.50"));
assert.ok(trialNodes["#uabTrialSummary"].innerHTML.includes("Exit sizing impact"));
assert.ok(trialNodes["#uabTrialSummary"].innerHTML.includes("+$0.0150"));
assert.ok(trialNodes["#uabTrialSummary"].innerHTML.includes("-$0.17"));
assert.strictEqual(trialNodes["#uabTrialSummary"].innerHTML.match(/<polyline/g).length, 2);
assert.ok(trialNodes["#uabTrialRules"].innerHTML.includes('data-rule="use_spike_budget"'));
trialNodes["#uabTrialRules"].innerHTML = "editing";
trial.last_eval_ms++;
trial.basket.stale_symbols = ["ETH"];
trial.net_difference_usd = null;
tab.renderComparison();
assert.ok(trialNodes["#uabTrialSummary"].innerHTML.includes("Missing books or settlements · ETH"));
assert.strictEqual(trialNodes["#uabTrialRules"].innerHTML,"editing");
tab.streamError = "timeout";
tab.renderComparison();
assert.ok(trialNodes["#uabTrialTime"].textContent.includes("timeout"));
tab.streamError = "";
trialNodes["#uabOriginalCurve"] = {};
trial.started_at_ms++;
trial.last_eval_ms++;
trial.basket.stale_symbols = [];
trial.rotation = {...arm, started_at_kst:"ROTATION KST",net_if_closed_usd:-0.32,
  scans:1, switch_count:0, spike_count:0, median_pct:0.1,
  candidates:[{symbol:"ETH", entry_premium_pct:-.1, signal_ticket_usd:125,
    conditions:{discount:{value:.2,status:"PASS",threshold:.05}}}]};
trial.rules.rotation = {min_rotation_pct:0.15, use_rotation:true,min_discount_pct:.05};
trial.matched = {started_at_kst:"NEW KST", changes:{four:-.7,basket:-.52,rotation:-.32},
  curve:[[now-100,0,0,0],[now,-.7,-.52,-.32]]};
tab.renderComparison();
assert.match(trialNodes["#uabTrialSummary"].innerHTML,/Rotation leads by \$0.20/);
assert.match(trialNodes["#uabTrialSummary"].innerHTML,/Same period from NEW KST/);
assert.equal(trialNodes["#uabTrialSummary"].innerHTML.match(/<polyline/g).length,3);
assert.equal(trialNodes["#uabOriginalCurve"].innerHTML.match(/<polyline/g).length,2);
assert.match(trialNodes["#uabTrialRules"].innerHTML,/data-arm="rotation" data-rule="use_rotation" checked/);
const tracker = trialNodes.upbitCarryLiveWrap;
tab.selectCarryMethod("rotation");
assert.match(tracker.innerHTML,/Discount ≥ 0.05 pp: PASS/);
assert.doesNotMatch(trialNodes["#uabTrialSummary"].innerHTML,/NaN|undefined/);
trialNodes["#uabPreviousCurve"] = {parentElement:{}};
trial.started_at_ms++;
trial.last_eval_ms++;
trial.previous_matched = trial.matched;
trial.basket_rotation = {...arm, started_at_kst:"FOURTH KST", net_if_closed_usd:-.12,
  scans:2, switch_count:1, spike_count:1, median_pct:.14, candidates:[
    {symbol:"NEW", perp_source:"LIGHTER_BOOK", funding_8h_pct:-.0096, book_ms:now, funding_ms:now, entry_premium_pct:.05, signal_ticket_usd:10, entry_signal:true, all_safeguards_pass:true,
      conditions:{switch_discount:{value:.01,status:"WAITING",threshold:.05}}}]};
trial.rules.basket_rotation = {...trial.rules.rotation,ticket_usd:10,weight_spikes:true};
trial.matched = {started_at_kst:"FOURTH KST", changes:{four:-.7,basket:-.52,rotation:-.32,basket_rotation:-.12},
  curve:[[now-100,0,0,0,0],[now,-.7,-.52,-.32,-.12]]};
trial.quote_sync = {cutoff_ms:trial.last_eval_ms, wait_ms:367,
  books:{upbit:215,spot:212,futures:190,lighter:70}};
tab.renderComparison();
assert.match(trialNodes["#uabTrialTime"].textContent,/Shared cutoff .*KST · 367 ms buffer .*Lighter 70/);
const combined = trialNodes["#uabTrialSummary"].innerHTML;
assert.match(combined,/Basket \+ rotation leads by \$0.20/);
assert.match(combined,/Basket \+ rotation vs. broad basket.*\+\$0.40/);
assert.doesNotMatch(combined,/NaN|undefined/);
assert.equal(combined.match(/<polyline/g).length,4);
assert.equal(trialNodes["#uabPreviousCurve"].innerHTML.match(/<polyline/g).length,3);
tab.selectCarryMethod("basket_rotation");
const html4 = tracker.innerHTML;
assert.match(html4,/All qualifying pairs · \$10 base/);
assert.match(html4,/Replacement only/);
assert.match(html4,/Lighter bids and asks/);
assert.match(html4,/Rate fetched .*KST/);
assert.match(html4,/-0.0096%/);
assert.ok(html4.includes("-0.0012% / 1h"));
assert.doesNotMatch(html4,/Lighter uses Binance proxy/);
assert.match(html4,/Discount ≥ 0.05 pp: WAITING/);
assert.match(html4,/>Signal</);
for(const rule of ["ticket_usd","use_spike_budget","use_funding_budget","min_rotation_pct","use_rotation","use_discount"]){
  assert.ok(trialNodes["#uabTrialRules"].innerHTML.includes('data-arm="basket_rotation" data-rule="'+rule+'"'));
}
// The tracker projects the running ledgers. Selecting another method never
// changes trial rules or mixes an original account into a comparison.
const controls = trialNodes.upbitCarryControlsWrap;
global.localStorage = { setItem(k,v){this[k]=v;} };
const active = trialNodes.uabCarryTime;
tab.payload.inventory_carry = {
  ok:true, last_eval_ms:now, last_eval_kst:"LAST KST", started_at_kst:"ORIGINAL KST",
  ...arm, config:{paper_enabled:true, max_positions:6},
  accounts:{...arm.accounts,combined:{...arm.accounts.combined,equity_usd:1012.18}},
};
tab.selectCarryMethod("standalone");
assert.equal(controls.hidden,false);
assert.match(controls.innerHTML,/Save Paper Rules/);
assert.match(tracker.innerHTML,/1,?012\.18/);
assert.match(active.textContent,/ORIGINAL KST/);
tab.carryDraft = {max_positions:7};
tab.carryDirty = true;
const beforeRules = trialNodes["#uabTrialRules"].innerHTML;
for (const [i,key] of ["four","basket","rotation","basket_rotation"].entries()) {
  assert.ok(combined.includes('data-view-method="'+key+'"'));
  const a = trial[key];
  a.accounts = {...a.accounts,combined:{...a.accounts.combined,equity_usd:940+i,net_if_closed_usd:a.net_if_closed_usd}};
  tab.selectCarryMethod(key);
  assert.equal(localStorage["kimchi.carry.method"],key);
  assert.equal(controls.hidden,true);
  assert.ok(tracker.innerHTML.includes('data-trial="'+key+'"'));
  assert.ok(tracker.innerHTML.includes("$"+(940+i)+".00"));
  assert.ok(tracker.innerHTML.includes(tab.fmtSignedUsd(a.net_if_closed_usd)));
  assert.doesNotMatch(tracker.innerHTML,/1012\.18|NaN|carry-reset/);
  assert.equal(trialNodes["#uabTrialRules"].innerHTML, beforeRules);
}
tab.selectCarryMethod("bogus");
assert.equal(tab.carryMethod,"basket_rotation");
trial.basket_rotation.stale_symbols=["SOL"];
trial.last_eval_ms++;
tab.renderCarryLive();
assert.match(active.textContent,/Missing quotes or settlements for SOL/);
assert.doesNotMatch(tracker.innerHTML,/943\.00/);
trial.last_eval_ms = now-90000;
tab.renderCarryLive();
assert.match(active.textContent,/stale/);
assert.match(tracker.innerHTML,/Retry scan/);
tab.selectCarryMethod("standalone");
assert.match(controls.innerHTML,/data-carry-field="max_positions"[^>]+value="7"/);
trial.started_at_ms++;
trial.last_eval_ms = now;
trial.basket_rotation.stale_symbols=[];
trialNodes["#uabFourCurve"]={parentElement:{}};
trial.four_matched = trial.matched;
trial.matched = {started_at_kst:"FIFTH KST",changes:{...trial.matched.changes,transfer:.12},
  curve:[[now-100,0,0,0,0,0],[now,-.7,-.52,-.32,-.12,.12]]};
trial.rules.transfer = {ticket_usd:35,use_edge:true,min_edge_pct:.05,use_max_seed_basis:true,max_seed_basis_pct:.25,
  use_min_funding:true,min_funding_pct:0,upbit_bps:5,binance_bps:10,perp_bps:5,in_minutes:10,out_minutes:10};
const leg = {symbol:"ALGO",network:"ALGO",qty:22,fee_usd:.01,trade_fees:.04,premium_pct:.1,minutes:10,due_ms:now+600000};
const pair = {out:leg,in:{...leg,symbol:"B"},edge_check:"WAITING",net_usd:-.04,net_pct:-.12};
trial.transfer={...arm,accounts:{spot:{cash_usd:20},hedge:arm.accounts.hedge,combined:arm.accounts.combined},
  started_at_kst:"FIFTH KST",net_if_closed_usd:.12, active:[],settled_usd:0,cash:{Upbit:17,Binance:3},scans:2,
  trade_usd:.05,network_usd:0,stocked:[pair],route_count:1,stocked_count:1,candidates:[pair],seeds:[]};
tab.renderComparison();
const fifth=trialNodes["#uabTrialSummary"].innerHTML;
assert.match(fifth,/Transfer loop leads by \$0.24/);
assert.equal(fifth.match(/<polyline/g).length,5);
assert.equal(trialNodes["#uabFourCurve"].innerHTML.match(/<polyline/g).length,4);
assert.equal(Number(trialNodes["#uabTrialRules"].dataset.start),trial.started_at_ms);
for (const rule of Object.keys(trial.rules.transfer)) {
  assert.ok(trialNodes["#uabTrialRules"].innerHTML.includes('data-arm="transfer" data-rule="'+rule+'"'));
}
tab.selectCarryMethod("transfer");
assert.match(tracker.innerHTML,/Upbit \+ Binance spot/);
assert.match(tracker.innerHTML,/Net ≥ 0.05%: WAITING/);
assert.doesNotMatch(tracker.innerHTML+fifth,/NaN|undefined/);
trial.transfer.active=[{...pair,entry_kst:"NOW KST"}];
trial.transfer.net_if_closed_usd=null;
trial.last_eval_ms++;
trial.matched.changes.transfer=null;
tab.renderComparison();
tab.renderCarryLive();
assert.match(trialNodes["#uabTrialSummary"].innerHTML,/In transit · ranking paused/);
assert.match(tracker.innerHTML,/Earliest/);
assert.doesNotMatch(tracker.innerHTML,/NaN|undefined/);
trialNodes["#uabFiveCurve"]={parentElement:{}};
trial.five_matched=trial.matched;
trial.transfer.active=[];
trial.transfer.net_if_closed_usd=.12;
trial.matched={started_at_kst:"SIXTH KST",changes:{...trial.matched.changes,transfer:0,sequential:-1.25},
  curve:[[now-100,0,0,0,0,0,0],[now,-.7,-.52,-.32,-.12,0,-1.25]]};
const shipment = {...leg,entry_ms:now,entry_kst:"NOW KST",short_qty:22,cost:499,side:"out",spot_fee:.25,
  hedge_fee:.25,quote_net_usd:-1.15,check:"OFF"};
trial.sequential={...trial.transfer,started_at_kst:"SIXTH KST",net_if_closed_usd:null, active:[shipment],
  open_positions:[shipment],marked_usd:-1.25,side:"out",eligible:{in:1,out:1},cycles:0,
  candidates:[shipment,{...shipment,side:"in",check:"WAITING"}],entry_signals:[{symbol:"ALGO",side:"out"}]};
trial.rules.sequential={use_out_limit:false,max_out_pct:0,use_in_limit:true,min_in_pct:1,
  out_minutes:10,in_minutes:15,upbit_bps:5,binance_bps:10,perp_bps:5};
trial.last_eval_ms++;
tab.renderComparison();
tab.selectCarryMethod("sequential");
const sixth=trialNodes["#uabTrialSummary"].innerHTML;
assert.equal(sixth.match(/<polyline/g).length,6);
assert.equal(trialNodes["#uabFiveCurve"].innerHTML.match(/<polyline/g).length,5);
assert.match(sixth,/Same period · marked/);
assert.match(sixth,/estimated/);
assert.match(sixth,/-\$1.25/);
assert.match(tracker.innerHTML,/Short units/);
assert.match(tracker.innerHTML,/In transit · Upbit → Binance/);
assert.match(tracker.innerHTML,/≥ 1%: WAITING/);
assert.match(tracker.innerHTML,/≤ 0%: OFF/);
assert.doesNotMatch(tracker.innerHTML+sixth,/NaN|undefined/);
for (const rule of Object.keys(trial.rules.sequential)) {
  assert.ok(trialNodes["#uabTrialRules"].innerHTML.includes('data-arm="sequential" data-rule="'+rule+'"'));
}
trial.sequential.closed_trades=[{...shipment,exit_kst:"EXIT KST",exit_ms:now+610000,net_usd:-2.61,
  sale:498,funding:0}];
trial.sequential.closed=1;
trial.sequential.active=[];
trial.last_eval_ms++;
tab.renderCarryLive();
assert.match(tracker.innerHTML,/EXIT KST/);
assert.match(tracker.innerHTML,/-\$2.61/);
assert.doesNotMatch(tracker.innerHTML,/NaN|undefined/);
delete tab.payload.carry_comparison;
tab.selectCarryMethod("four");
assert.match(active.textContent,/unavailable/);
assert.doesNotMatch(tracker.innerHTML,/1012\.18|0\.00/);
delete global.localStorage;
delete global.document;
console.log("test_upbit_arb_tab.js: ALL PASSED");
