const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "..");
const tab = require(path.join(root, "lighter-spread-tab.js"));
const artifact = JSON.parse(fs.readFileSync(path.join(root, "lighter-spread-skim.json"), "utf8"));

assert.equal(artifact.symbol, "ETH");
assert.equal(artifact.market_id, 0);
assert.equal(artifact.status, "RESEARCH_ONLY");
assert.equal(artifact.strategy.trainable_parameters, 0);
assert.equal(artifact.strategy.queue, "through");
assert.equal(artifact.market.maker_fee_bps, 0);
assert.equal(artifact.market.taker_fee_bps, 0);
assert.ok(artifact.disclosure.includes("not this replay"));
assert.ok(artifact.disclosure.includes("not a six-month holdout"));

const shipped = tab.fromArtifactSettings(artifact.backtest_defaults);
const audited = tab.runReplay(artifact, shipped);
for (const [jsKey, pyKey] of [
  ["entrySignals", "entry_signals"],
  ["trades", "trades"],
  ["wins", "wins"],
  ["targets", "targets"],
  ["scratches", "scratches"],
  ["returnPct", "return_pct"],
  ["meanNetBps", "mean_net_bps"],
  ["meanGrossBps", "mean_gross_bps"],
  ["maxDrawdownPct", "max_drawdown_pct"],
  ["tradesPerDay", "trades_per_day"],
]) {
  assert.ok(Math.abs(audited.summary[jsKey] - artifact.performance[pyKey]) < 1e-6, `${jsKey} must match the scored tape`);
}
assert.ok(audited.summary.entrySignals > audited.summary.trades);

const touch = tab.runReplay(artifact, { ...shipped, queueMode: "touch" });
assert.notEqual(touch.summary.trades, audited.summary.trades, "queue mode must change fills");
const bothOff = tab.evaluateEntrySignals(tab.parsePrints(artifact), { ...shipped, useLong: false, useShort: false });
assert.equal(bothOff.length, 0);
const ceiling = tab.perfectCeiling(artifact.ceiling.spread_bp, 100, 30, 5);
assert.ok(Math.abs(ceiling * 100 - artifact.ceiling.return_pct) < 1e-6);

const index = fs.readFileSync(path.join(root, "index.html"), "utf8");
assert.match(index, /Lighter Spread/);
assert.match(index, /lighter-spread-tab\.js\?v=20261201_lighter_spread_kst/);
assert.match(index, /lighterspread:/);
const source = fs.readFileSync(path.join(root, "lighter-spread-tab.js"), "utf8");
for (const control of ["lsAge", "lsCap", "lsRest", "lsScratch", "lsDelay", "lsQueue", "lsLong", "lsShort", "lsMaker", "lsTaker", "lsLeverage", "lsReset"]) {
  assert.match(source, new RegExp(`id="${control}"`));
}
assert.match(source, /RESEARCH ONLY · NOT LIVE ELIGIBLE/);
assert.match(source, /No account or order path/);
assert.match(source, /Control edits do not rewrite this table/);
assert.equal(source.includes("/api/order"), false);

console.log("Lighter spread tab checks passed");
