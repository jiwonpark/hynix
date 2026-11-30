const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "..");
const tab = require(path.join(root, "reversal-transformer-tab.js"));
const artifact = JSON.parse(fs.readFileSync(path.join(root, "reversal-transformer-holdout.json"), "utf8"));

assert.equal(artifact.symbol, "ETHUSDT");
assert.equal(artifact.interval, "4h");
assert.equal(artifact.schema_version, 2);
assert.equal(artifact.scope, "exploratory_holdout_after_model_iteration");
assert.equal(artifact.model.input_only, "Wilder RSI");
assert.deepEqual(artifact.model.timeframes, ["5m", "1h", "1d", "1w"]);
assert.deepEqual(artifact.model.rsi_periods, [2, 3, 5, 7, 9, 14, 21, 28]);
assert.deepEqual(artifact.model.history_values, { "5m": 24, "1h": 24, "1d": 16, "1w": 12 });
assert.equal(artifact.model.input_values, 608);
assert.equal(artifact.model.trainable_parameters_per_member, 609);
assert.equal(artifact.model.architecture, "linear");
assert.equal(artifact.training_label.atr_is_model_input, false);
assert.equal(artifact.training_label.same_bar_ordering, "stop_first");
assert.equal(artifact.backtest_defaults.fill_model, "next_bar_open");
assert.equal(artifact.bars.length, 1093);

const audited = tab.runReplay(artifact, tab.DEFAULT_SETTINGS);
assert.equal(audited.summary.entrySignals, artifact.entry_signals.filter(
  (signal) => signal.probability >= artifact.selected_threshold,
).length,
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
assert.equal(artifact.entry_signals.length, 1093,
  "one position-independent best-side model output must exist for every eligible completed candle");
assert.equal(artifact.entry_signals.filter((signal) => signal.replay_eligible === false).length, 6,
  "unmatured latest signals must remain visible without fabricating replay fills");
for (const signal of artifact.entry_signals) {
  const decisionClose = Number(artifact.bars[signal.signal_index].close_time);
  for (const timeframe of artifact.model.timeframes) {
    assert.ok(Number(signal.source_close_times[timeframe]) <= decisionClose,
      `${timeframe} RSI source must be completed before the decision close`);
  }
}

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

const lowGate = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, thresholdPct: 30 });
assert.equal(lowGate.summary.entrySignals, artifact.entry_signals.filter((signal) => signal.probability >= 0.3).length);
assert.ok(lowGate.summary.entrySignals > lowGate.summary.trades,
  "position capacity may suppress fills but never independent entry signals");

const index = fs.readFileSync(path.join(root, "index.html"), "utf8");
assert.match(index, /id="navTabReversalTransformer"/);
assert.match(index, /id="tabContentReversalTransformer"/);
assert.match(index, /reversal-transformer-tab\.js/);
assert.match(index, /reversal-transformer-tab\.js\?v=20261130_rsi_v2/,
  "the RSI-model release must use a fresh browser cache key");
assert.match(index, /Multi-TF RSI Reversal/);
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
  "609 TRAINABLE PARAMETERS",
  "5m [B,24,8] · 1h [B,24,8]",
  "1d [B,16,8] · 1w [B,12,8]",
  "LONG: 100 − RSI",
  "Flatten / concatenate [B,608]",
  "Linear 608 &#8594; 1 logit",
  "Full-batch L-BFGS from zero",
  "Keep the higher probability side",
]) {
  assert.ok(source.includes(architectureFact), `model structure must visibly include: ${architectureFact}`);
}
for (const period of artifact.model.rsi_periods) {
  assert.match(source, new RegExp(`RSI\\(${period}\\)`), `RSI(${period}) must be visible in the model input list`);
}
assert.doesNotMatch(source, /macd_hist_atr|return_1_bps|price_ma_atr/,
  "the replacement model must not present the discarded mixed technical features");
assert.match(source, /entrySignals: entrySignals\.length/);
assert.match(source, /Simulated fills/);

console.log("reversal transformer tab checks passed");
