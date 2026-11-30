const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "..");
const tab = require(path.join(root, "reversal-transformer-tab.js"));
const artifact = JSON.parse(fs.readFileSync(path.join(root, "reversal-transformer-holdout.json"), "utf8"));

assert.equal(artifact.symbol, "ETHUSDT");
assert.equal(artifact.interval, "4h");
assert.equal(artifact.scope, "reserved_holdout");
assert.equal(artifact.model.context_bars, 32);
assert.equal(artifact.model.input_features, 15);
assert.equal(artifact.training_label.same_bar_ordering, "stop_first");
assert.equal(artifact.backtest_defaults.fill_model, "next_bar_open");
assert.equal(artifact.bars.length, 1093);

const audited = tab.runReplay(artifact, tab.DEFAULT_SETTINGS);
assert.equal(audited.summary.entrySignals, 7,
  "the default probability condition must be evaluated independently on every completed candle");
assert.equal(audited.summary.trades, artifact.reported_performance.trades);
assert.equal(audited.summary.wins, artifact.reported_performance.wins);
for (const key of ["returnPct", "dailyCompoundPct", "maxDrawdownPct", "profitFactor", "worstTradePct"]) {
  const reportedKey = ({
    returnPct: "return_pct",
    dailyCompoundPct: "daily_compound_pct",
    maxDrawdownPct: "max_drawdown_pct",
    profitFactor: "profit_factor",
    worstTradePct: "worst_trade_pct",
  })[key];
  assert.ok(Math.abs(audited.summary[key] - artifact.reported_performance[reportedKey]) < 1e-10,
    `${key} must reproduce the audited frozen artifact`);
}
assert.ok(audited.summary.entrySignals > audited.summary.trades,
  "entry-condition matches must remain visible when position state suppresses a fill");

const noMatches = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, thresholdPct: 100 });
assert.equal(noMatches.summary.entrySignals, 0);
assert.equal(noMatches.summary.trades, 0);

const zeroCost = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, costBps: 0 });
assert.ok(zeroCost.summary.returnPct > audited.summary.returnPct,
  "the modeled cost control must change the replay result");

const noTarget = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, useTarget: false });
assert.notEqual(noTarget.summary.returnPct, audited.summary.returnPct,
  "the target condition switch must change the actual exit path");

const noStop = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, useStop: false });
assert.notEqual(noStop.summary.maxDrawdownPct, audited.summary.maxDrawdownPct,
  "the stop condition switch must change the actual drawdown path");

const horizonOnly = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, useTarget: false, useStop: false });
const noHorizon = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, useTarget: false, useStop: false, useHorizon: false });
assert.notEqual(noHorizon.summary.trades, horizonOnly.summary.trades,
  "the maximum-hold condition switch must change the actual fill path");

const lowGate = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, thresholdPct: 50 });
assert.equal(lowGate.summary.entrySignals, artifact.entry_signals.filter((signal) => signal.probability >= 0.5).length);
assert.ok(lowGate.summary.entrySignals > lowGate.summary.trades,
  "position capacity may suppress fills but never independent entry signals");

const index = fs.readFileSync(path.join(root, "index.html"), "utf8");
assert.match(index, /id="navTabReversalTransformer"/);
assert.match(index, /id="tabContentReversalTransformer"/);
assert.match(index, /reversal-transformer-tab\.js/);
assert.match(index, /reversal-transformer-tab\.js\?v=20261130_model_structure_v2/,
  "the model-structure release must use a fresh browser cache key");
assert.match(index, /activateEngineWhenReady\(\(\) => window\.reversalTransformerTab, isReversalTransformer, "tabContentReversalTransformer"\)/);
assert.match(index, /window\.reversalTransformerTab\.onTabDeactivated\(\)/);

const source = fs.readFileSync(path.join(root, "reversal-transformer-tab.js"), "utf8");
for (const control of ["rtUseProbability", "rtThreshold", "rtUseTarget", "rtTargetAtr", "rtUseStop", "rtStopAtr", "rtUseHorizon", "rtHorizon", "rtCost"]) {
  assert.match(source, new RegExp(`id="${control}"`), `${control} must remain a real replay control`);
}
assert.match(source, /RESEARCH ONLY · NOT LIVE ELIGIBLE/);
assert.match(source, /MODEL METADATA/,
  "immutable training eligibility must be labeled as metadata instead of a fake condition switch");
for (const architectureFact of [
  "Actual model structure",
  "18,721 TRAINABLE PARAMETERS",
  "Linear 15 &#8594; 32",
  "Transformer encoder block &times; 2",
  "4-head causal self-attention",
  "Linear 32 &#8594; 64",
  "Linear 64 &#8594; 32",
  "residual token stream",
  "Causal mask",
  "future blocked",
  "Linear 32 &#8594; 1 logit",
]) {
  assert.ok(source.includes(architectureFact), `model structure must visibly include: ${architectureFact}`);
}
for (const feature of artifact.model.feature_names) {
  assert.match(source, new RegExp(`<code>${feature}</code>`), `${feature} must be visible in the model input list`);
}
assert.match(source, /entrySignals: entrySignals\.length/);
assert.match(source, /Simulated fills/);

console.log("reversal transformer tab checks passed");
