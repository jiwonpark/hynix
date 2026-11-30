const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "..");
const tab = require(path.join(root, "reversal-transformer-tab.js"));
const artifact = JSON.parse(fs.readFileSync(path.join(root, "reversal-transformer-holdout.json"), "utf8"));

assert.equal(artifact.symbol, "ETHUSDT");
assert.equal(artifact.interval, "4h");
assert.equal(artifact.schema_version, 3);
assert.equal(artifact.scope, "exploratory_holdout_after_strategy_iteration");
assert.equal(artifact.strategy.input_only, "Wilder RSI");
assert.equal(artifact.strategy.architecture, "explicit_rule");
assert.equal(artifact.strategy.direction, "long_only");
assert.deepEqual(artifact.strategy.timeframes, ["1h", "1d", "1w"]);
assert.deepEqual(artifact.strategy.supported_rsi_periods, [2, 3, 5, 7, 9, 14, 21, 28]);
assert.equal(artifact.strategy.trainable_parameters, 0);
assert.equal(artifact.backtest_defaults.cost_bps, 20);
assert.equal(artifact.backtest_defaults.daily_period, 2);
assert.equal(artifact.backtest_defaults.daily_entry_max, 20);
assert.equal(artifact.backtest_defaults.hourly_period, 5);
assert.equal(artifact.backtest_defaults.hourly_max, 40);
assert.equal(artifact.backtest_defaults.weekly_period, 3);
assert.equal(artifact.backtest_defaults.weekly_min, 30);
assert.equal(artifact.backtest_defaults.exit_daily_min, 60);
assert.equal(artifact.backtest_defaults.horizon_bars, 84);
assert.equal(artifact.bars.length, 1093);

const audited = tab.runReplay(artifact, tab.DEFAULT_SETTINGS);
assert.equal(audited.summary.entrySignals, artifact.reported_performance.entry_signals);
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
    `${key} must reproduce the audited artifact`);
}
assert.ok(audited.summary.returnPct > 0, "the frozen default replay must be historically profitable after costs");
assert.ok(audited.summary.entrySignals > audited.summary.trades,
  "a qualifying entry must remain visible while position state suppresses only its simulated fill");

const frozenSignals = artifact.entry_signals.map((signal) => signal.signal_index);
assert.deepEqual(tab.evaluateEntrySignals(artifact, tab.DEFAULT_SETTINGS).map((signal) => signal.signal_index), frozenSignals,
  "browser replay must recompute the same frozen default condition matches");
for (const signal of artifact.entry_signals) {
  const decisionClose = Number(artifact.bars[signal.signal_index].close_time);
  for (const timeframe of artifact.strategy.timeframes) {
    assert.ok(Number(signal.source_close_times[timeframe]) <= decisionClose,
      `${timeframe} RSI source must be completed before the decision close`);
  }
}

const stricterDaily = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, dailyEntryMax: 10 });
assert.notEqual(stricterDaily.summary.entrySignals, audited.summary.entrySignals,
  "daily threshold must change the real entry signal stream");
const dailyOff = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, useDailyCross: false });
assert.ok(dailyOff.summary.entrySignals > audited.summary.entrySignals,
  "disabling the daily condition must remove that predicate from replay");
const hourlyOff = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, useHourlyConfirmation: false });
assert.notEqual(hourlyOff.summary.entrySignals, audited.summary.entrySignals,
  "hourly condition switch must change replay matches");
const weeklyOff = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, useWeeklyRegime: false });
assert.notEqual(weeklyOff.summary.entrySignals, audited.summary.entrySignals,
  "weekly condition switch must change replay matches");
const noExitRsi = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, useExitRsi: false });
assert.notEqual(noExitRsi.summary.returnPct, audited.summary.returnPct,
  "RSI exit switch must change the replay path");
const shorterHold = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, horizonBars: 24 });
assert.notEqual(shorterHold.summary.returnPct, audited.summary.returnPct,
  "maximum-hold threshold must change replay");
const withStop = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, useStop: true, stopPct: 1 });
assert.notEqual(withStop.summary.maxDrawdownPct, audited.summary.maxDrawdownPct,
  "percentage stop must be a real replay exit");
const zeroCost = tab.runReplay(artifact, { ...tab.DEFAULT_SETTINGS, costBps: 0 });
assert.ok(zeroCost.summary.returnPct > audited.summary.returnPct,
  "modeled cost must change replay performance");

const index = fs.readFileSync(path.join(root, "index.html"), "utf8");
assert.match(index, /id="navTabReversalTransformer"/);
assert.match(index, /id="tabContentReversalTransformer"/);
assert.match(index, /reversal-transformer-tab\.js\?v=20261130_rsi_swing_v2/,
  "the RSI swing release must use a fresh browser cache key");
assert.match(index, /progressPart\("Price \+ RSI charts", Boolean\(window\.reversalTransformerTab\?\.priceSeries && window\.reversalTransformerTab\?\.dailyRsiSeries && window\.reversalTransformerTab\?\.equitySeries\)\)/,
  "shared loading readiness must follow the replacement chart series");

const source = fs.readFileSync(path.join(root, "reversal-transformer-tab.js"), "utf8");
for (const control of ["rtUseDaily", "rtDailyPeriod", "rtDailyMax", "rtUseHourly", "rtHourlyPeriod", "rtHourlyMax", "rtUseWeekly", "rtWeeklyPeriod", "rtWeeklyMin", "rtUseExitRsi", "rtExitPeriod", "rtExitMin", "rtUseHorizon", "rtHorizon", "rtUseStop", "rtStop", "rtCost"]) {
  assert.match(source, new RegExp(`id="${control}"`), `${control} must remain a real replay control`);
}
for (const phrase of ["Actual strategy structure", "0 TRAINABLE PARAMETERS", "1h RSI(5) · 1d RSI(2) · 1w RSI(3)", "Evaluate every completed 4h candle", "RESEARCH ONLY · NOT LIVE ELIGIBLE", "Historically profitable, not validated for live trading"] ) {
  assert.ok(source.includes(phrase), `strategy structure/disclosure must include: ${phrase}`);
}
assert.match(source, /entrySignals: entrySignals\.length/);
assert.match(source, /Simulated fills/);

console.log("RSI swing tab checks passed");
