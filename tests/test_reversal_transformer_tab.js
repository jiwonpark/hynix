const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "..");
const tab = require(path.join(root, "reversal-transformer-tab.js"));

function bar(index, open, high, low, close) {
  return {
    time: 1700000000 + index * 60,
    close_time: 1700000000 + index * 60 + 59,
    open, high, low, close,
  };
}
function quiet(index, price = 100) {
  return bar(index, price, price + 0.01, price - 0.01, price);
}

const target = tab.runReplay({ bars: [bar(0, 100, 100, 99.8, 99.85), bar(1, 99.85, 100.10, 99.84, 100), quiet(2)] }, tab.DEFAULT_SETTINGS);
assert.equal(target.summary.entrySignals, 1);
assert.equal(target.summary.trades, 1);
assert.equal(target.trades[0].reason, "target");
assert.equal(target.trades[0].feeBps, 10);
assert.ok(Math.abs(target.trades[0].netReturn * 10000 - 8) < 1e-6, "taker target nets 8 bp");

const stopped = tab.runReplay({ bars: [bar(0, 100, 100, 99.8, 99.85), bar(1, 99.85, 100.50, 99.50, 100)] }, tab.DEFAULT_SETTINGS);
assert.equal(stopped.trades[0].reason, "stop");
assert.ok(Math.abs(stopped.trades[0].netReturn * 10000 - (-26)) < 1e-6, "same-minute stop wins");

const held = tab.runReplay({
  bars: [bar(0, 100, 100, 99.8, 99.85), bar(1, 99.90, 99.91, 99.70, 99.75), quiet(2, 99.75), quiet(3, 99.75), quiet(4, 99.75), quiet(5, 99.75), quiet(6, 99.75)],
}, { ...tab.DEFAULT_SETTINGS, useTarget: false, useStop: false, maxHoldBars: 4 });
assert.deepEqual(held.entrySignals.map((signal) => signal.signal_index), [0, 1]);
assert.equal(held.summary.trades, 1, "an open fill suppresses the second fill only");
assert.equal(held.trades[0].reason, "time");

assert.equal(tab.evaluateEntrySignals({ bars: [bar(0, 100, 100, 99.8, 99.85), quiet(1)] }, { ...tab.DEFAULT_SETTINGS, useLong: false }).length, 0);
assert.equal(tab.evaluateEntrySignals({ bars: [bar(0, 100, 100, 99.8, 99.85), quiet(1)] }, { ...tab.DEFAULT_SETTINGS, useStretch: false, useShock: false, useLocation: false }).length, 0);
assert.equal(tab.evaluateEntrySignals({ bars: [bar(0, 100, 100, 99.8, 99.85), quiet(1)] }, { ...tab.DEFAULT_SETTINGS, stretchBps: 20 }).length, 0);

const maker = tab.runReplay({
  bars: [bar(0, 100, 100, 99.8, 99.85), bar(1, 99.90, 100.20, 99.80, 100), quiet(2, 100)],
}, { ...tab.DEFAULT_SETTINGS, feeMode: "maker", improveBps: 2, restBars: 2 });
assert.equal(maker.trades[0].reason, "target");
assert.equal(maker.trades[0].feeBps, 4);
assert.ok(Math.abs(maker.trades[0].netReturn * 10000 - 14) < 1e-6, "maker target nets 14 bp");

const missed = tab.runReplay({
  bars: [bar(0, 100, 100, 99.8, 99.85), bar(1, 99.90, 99.95, 99.86, 99.90), bar(2, 99.90, 99.95, 99.86, 99.90)],
}, { ...tab.DEFAULT_SETTINGS, feeMode: "maker", improveBps: 2, restBars: 2 });
assert.equal(missed.summary.entrySignals, 1);
assert.equal(missed.summary.trades, 0, "an unfilled maker signal remains visible");

const artifact = JSON.parse(fs.readFileSync(path.join(root, "eth-1m-skim.json"), "utf8"));
assert.equal(artifact.symbol, "ETHUSDT");
assert.equal(artifact.interval, "1m");
assert.equal(artifact.schema_version, 1);
assert.equal(artifact.status, "RESEARCH_ONLY");
assert.equal(artifact.strategy.trainable_parameters, 0);
assert.equal(artifact.strategy.architecture, "explicit_rule");
assert.ok(artifact.bars.length > 1000, "the loaded tape must cover the shipped window");
assert.ok(artifact.full_history.trades > artifact.full_history.days, "the full tape must contain more than one fill per day");
const shipped = tab.fromArtifactSettings(artifact.backtest_defaults);
const audited = tab.runReplay(artifact, shipped);
for (const [jsKey, pyKey] of [["entrySignals", "entry_signals"], ["trades", "trades"], ["wins", "wins"], ["returnPct", "return_pct"], ["meanNetBps", "mean_net_bps"], ["tradesPerDay", "trades_per_day"], ["maxDrawdownPct", "max_drawdown_pct"]]) {
  const expected = artifact.window_performance[pyKey];
  assert.ok(Math.abs(audited.summary[jsKey] - expected) < 1e-6, `${jsKey} must reproduce the audited window`);
}
const stricter = tab.runReplay(artifact, { ...shipped, stretchBps: shipped.stretchBps + 10 });
assert.notEqual(stricter.summary.entrySignals, audited.summary.entrySignals, "stretch threshold must change the loaded signal stream");
const takerOff = tab.runReplay(artifact, { ...shipped, takerSideBps: 0 });
assert.notEqual(takerOff.summary.returnPct, audited.summary.returnPct, "taker fee must change replay performance");
const makerMode = tab.runReplay(artifact, { ...shipped, feeMode: "maker" });
assert.notEqual(makerMode.summary.trades, audited.summary.trades, "maker schedule must change which signals fill");

const index = fs.readFileSync(path.join(root, "index.html"), "utf8");
assert.match(index, /ETH 1m Skim/);
assert.match(index, /reversal-transformer-tab\.js\?v=20261130_eth_1m_skim/);
assert.match(index, /Price \+ body charts/);
const source = fs.readFileSync(path.join(root, "reversal-transformer-tab.js"), "utf8");
for (const control of ["rtUseLong", "rtUseShort", "rtUseStretch", "rtStretch", "rtUseShock", "rtShock", "rtUseLocation", "rtLocation", "rtFeeMode", "rtTaker", "rtMaker", "rtImprove", "rtRest", "rtUseTarget", "rtTarget", "rtUseStop", "rtStop", "rtUseTime", "rtHold"]) {
  assert.match(source, new RegExp(`id="${control}"`), `${control} must remain a real replay control`);
}
for (const phrase of ["Actual strategy structure", "0 TRAINABLE PARAMETERS", "RESEARCH ONLY · NOT LIVE ELIGIBLE", "An open fill never hides a signal", "Maker entry"]) {
  assert.ok(source.includes(phrase), `skim disclosure must include: ${phrase}`);
}
assert.match(source, /No account or order path/);
assert.equal(source.includes("/api/order"), false);
assert.match(source, /entrySignals: entrySignals\.length/);
assert.match(source, /Simulated fills/);

console.log("ETH 1m skim tab checks passed");
