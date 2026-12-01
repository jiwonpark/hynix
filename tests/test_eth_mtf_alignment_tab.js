const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "..");
const tab = require(path.join(root, "mtf-alignment-tab.js"));

const artifact = JSON.parse(fs.readFileSync(path.join(root, "eth-mtf-alignment.json"), "utf8"));
assert.equal(artifact.symbol, "ETHUSDT");
assert.equal(artifact.interval, "5m");
assert.equal(artifact.schema_version, 1);
assert.equal(artifact.status, "RESEARCH_ONLY");
assert.equal(artifact.strategy.trainable_parameters, 0);
assert.equal(artifact.strategy.architecture, "explicit_rule");
assert.ok(artifact.bars_5m.length > 1000, "the loaded tape must cover warmup plus the replay window");
assert.equal(artifact.development.trades, 12637);
assert.ok(Math.abs(artifact.development.mean_net_bps - 0.30032572284637765) < 1e-9);
assert.equal(artifact.holdout.label, "HOLDOUT");
assert.equal(artifact.holdout.trades, 1986);
assert.ok(Math.abs(artifact.holdout.mean_net_bps - (-1.202231983891614)) < 1e-9);
assert.ok(artifact.disclosure.includes("untouched six-month holdout"));
assert.ok(artifact.disclosure.includes("-1.20 bp"));

const shipped = tab.fromArtifactSettings(artifact.backtest_defaults);
const audited = tab.runReplay(artifact, shipped);
for (const [jsKey, pyKey] of [
  ["entrySignals", "entry_signals"],
  ["trades", "trades"],
  ["wins", "wins"],
  ["returnPct", "return_pct"],
  ["meanNetBps", "mean_net_bps"],
  ["meanGrossBps", "mean_gross_bps"],
  ["tradesPerWeek", "trades_per_week"],
  ["maxDrawdownPct", "max_drawdown_pct"],
  ["winRatePct", "win_rate_pct"],
]) {
  const expected = artifact.window_performance[pyKey];
  assert.ok(Math.abs(audited.summary[jsKey] - expected) < 1e-6, `${jsKey} must reproduce the audited window`);
}
assert.ok(audited.summary.entrySignals > audited.summary.trades, "an open fill must not hide later signals");
assert.equal(artifact.holdout.mean_net_bps, -1.202231983891614, "the frozen holdout stays the scored value");

const longerMa = tab.runReplay(artifact, { ...shipped, maPeriod: shipped.maPeriod + 1 });
assert.notEqual(longerMa.summary.entrySignals, audited.summary.entrySignals, "MA length must change the loaded signal stream");
const free = tab.runReplay(artifact, { ...shipped, costBps: 0 });
assert.equal(free.summary.entrySignals, audited.summary.entrySignals, "cost must not change the signal stream");
assert.notEqual(free.summary.returnPct, audited.summary.returnPct, "round-trip cost must change replay performance");
assert.equal(tab.evaluateEntrySignals(artifact, { ...shipped, use5m: false, use1h: false, use1d: false }).length, 0);
assert.equal(tab.evaluateEntrySignals(artifact, { ...shipped, useLong: false, useShort: false }).length, 0);

const index = fs.readFileSync(path.join(root, "index.html"), "utf8");
assert.match(index, /ETH Alignment/);
assert.match(index, /mtf-alignment-tab\.js\?v=20261201_mtf_alignment/);
assert.match(index, /Price \+ sign charts/);
assert.match(index, /sign5Series/);
const source = fs.readFileSync(path.join(root, "mtf-alignment-tab.js"), "utf8");
for (const control of ["rtMa", "rtUse5", "rtUse1h", "rtUse1d", "rtUseLong", "rtUseShort", "rtUseExit", "rtCost", "rtReset"]) {
  assert.match(source, new RegExp(`id="${control}"`), `${control} must remain a real replay control`);
}
for (const phrase of ["Actual strategy structure", "0 trainable parameters", "RESEARCH ONLY · NOT LIVE ELIGIBLE", "Control edits do not rewrite this table"]) {
  assert.ok(source.includes(phrase), `alignment disclosure must include: ${phrase}`);
}
assert.match(source, /No account or order path/);
assert.equal(source.includes("/api/order"), false);
assert.match(source, /entrySignals: signals\.length/);

console.log("ETH alignment tab checks passed");
