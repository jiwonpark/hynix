const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.join(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
const common = fs.readFileSync(path.join(root, 'terminal-common.js'), 'utf8');
const lighter = fs.readFileSync(path.join(root, 'lighter-crypto-tab.js'), 'utf8');

assert.match(html, /id="navTabLighterCrypto"/);
assert.match(html, /id="tabContentLighterCrypto"/);
assert.match(html, /lighter-crypto-tab\.js/);
assert.match(common, /venue: "lighterCrypto", prefix: "lighterCrypto_"/);
assert.match(lighter, /\/api\/lighter-crypto\/status/);
assert.match(lighter, /\/api\/lighter-crypto\/bot\/toggle/);
assert.match(lighter, /market_source=lighter/);
assert.doesNotMatch(lighter, /\/api\/crypto\//);
assert.ok(lighter.includes('notionalInput.dataset.unsaved = "true"'), 'edited order notional must remain pending until live start saves it');
assert.ok(lighter.includes('notionalInput.dataset?.unsaved !== "true"'), 'status refresh must not overwrite a pending order notional');
assert.ok(lighter.includes('liveTradeRate.dataset.unsaved = "true"'), 'edited trade rate must remain pending until explicitly saved or live start saves it');
assert.ok(lighter.includes('tradeRateInput.dataset?.unsaved !== "true"'), 'status refresh must not overwrite a pending trade rate');
assert.ok(lighter.includes('Target ${tradeRateText} pieces/min'), 'trade-rate display must identify the target child-order campaign pace');
assert.ok(lighter.includes('live execution only; replay signals are unchanged'), 'trade-rate display must distinguish child-order timing from replay signals');
assert.ok(lighter.includes('Entry campaign target ${tradeRateText} pieces/min'), 'top speed summary must show the configured campaign target');
assert.ok(lighter.includes('const statusResult = await statusPromise'), 'account telemetry must render independently of slower bot/trend reads');
assert.ok(lighter.indexOf('const statusResult = await statusPromise') < lighter.indexOf('const [botStatus, trendStatus] = await Promise.all([botPromise, trendPromise])'), 'account telemetry must be awaited before background reconciliation');
assert.ok(lighter.includes('Waiting for saved MACD settings'), 'MACD replay must wait for authoritative saved settings instead of silently using defaults');
assert.ok(lighter.includes('scheduleBotStatusRetry'), 'a failed saved-settings read must schedule a bounded retry');
assert.ok(lighter.includes('if (this.botStatusPromise) return this.botStatusPromise'), 'saved-settings retries must deduplicate concurrent requests');
assert.ok(lighter.includes('if (status?.bot) this.updateBotStatus(status.bot, status)'), 'account status must unblock replay with its authoritative bot snapshot');
assert.ok(lighter.includes('Full-Auto will be paused and exchange inventory reconciled before the reduction'), 'live reduction must disclose automatic pause and reconciliation');
assert.ok(lighter.includes('safeStorage.setItem("skhynix_lighterCrypto_mode", "semi_auto")'), 'successful live reduction must remain in Manual Live mode');
assert.ok(lighter.includes('freshVenueMark(venue = this.liveVenue)'), 'live valuation must use an explicit freshness-gated mark');
assert.ok(lighter.includes('authoritativeVenueGross(venue = this.liveVenue)'), 'live leverage must distinguish unknown gross exposure from zero');
assert.doesNotMatch(lighter, /this\.marketDetail\?\.mark_price \|\| bot\?\.last_evaluation\?\.ratio \|\| this\.currentPrice/, 'dust reconciliation must not reuse a paused bot evaluation');

const context = {
  window: {},
  document: {
    readyState: 'loading',
    addEventListener() {},
    getElementById() { return null; },
    createElement() { return { querySelector() { return null; }, style: {} }; },
  },
  URLSearchParams, console,
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(root, 'terminal-common.js'), 'utf8'), context);
context.TerminalCommon = context.window.TerminalCommon;
vm.runInContext(fs.readFileSync(path.join(root, 'crypto-tab.js'), 'utf8'), context);
vm.runInContext(lighter, context);
assert.notEqual(context.window.cryptoEngine, context.window.lighterCryptoEngine);
assert.equal(context.window.cryptoEngine.selectedSymbol, 'BTCUSDT');
assert.equal(context.window.lighterCryptoEngine.selectedSymbol, 'BTC');
assert.equal(context.window.lighterCryptoEngine.replaySettings().symbol, 'BTC');

const nodes = new Map([
  ['lighterCrypto_inputOrderNotional', { value: '150' }],
  ['lighterCrypto_LiveRiskBudget', { textContent: '' }],
  ['lighterCrypto_valCondEntryMargin', { textContent: '' }],
  ['lighterCrypto_valCondEntryLeverage', { textContent: '' }],
  ['lighterCrypto_valCritGrossHeadroom', { textContent: '' }],
  ['lighterCrypto_valAvailMargin', { textContent: '$0.03 live account' }],
  ['lighterCrypto_badgeCondEntryLeverage', { textContent: '', className: '', style: {} }],
  ['lighterCrypto_badgeCondEntryCapacity', { textContent: '', className: '', style: {} }],
  ['lighterCrypto_badgeCondEntryMargin', { textContent: '', className: '', style: {} }],
  ['lighterCrypto_chkCondEntryLeverage', { checked: true }],
  ['lighterCrypto_chkCondEntryCapacity', { checked: true }],
  ['lighterCrypto_chkCondEntryMargin', { checked: true }],
  ['lighterCrypto_valLivePriceBadge', { textContent: '', style: {} }],
  ['lighterCrypto_valShortTermCurrentPrice', { textContent: '' }],
  ['lighterCrypto_valShortTermCurrentParity', { textContent: '' }],
  ['lighterCrypto_valAutoCurrentEdge', { textContent: '' }],
  ['lighterCrypto_valCritCurrentSpread', { textContent: '' }],
  ['lighterCrypto_valCritTpCurrentSpread', { textContent: '' }],
]);
context.document.getElementById = (id) => nodes.get(id) || null;
const tab5 = context.window.lighterCryptoEngine;
const tab4 = context.window.cryptoEngine;
const verifiedBot = tab4.retainVerifiedRealizedSnapshot({
  execution_history: [{ event: 'EXIT' }],
  verified_exit_count: 1,
  verified_realized_pnl_usd: 2.5,
  pnl_reconciliation: { total_exits: 1, verified_exits: 1 },
});
assert.equal(verifiedBot.verified_realized_pnl_usd, 2.5);
const lightweightBot = tab4.retainVerifiedRealizedSnapshot({
  execution_history: [{ event: 'EXIT' }, { event: 'EXIT' }],
});
assert.equal(lightweightBot.verified_realized_pnl_usd, 2.5);
assert.equal(lightweightBot.verified_exit_count, 1);
assert.equal(lightweightBot.pnl_reconciliation.total_exits, 2);
assert.equal(lightweightBot.pnl_reconciliation.stale, true);
assert.equal(tab5.currentParadigm, 'adaptive_tranche');
assert.equal(tab5.paradigms.adaptive_tranche.name, 'Adaptive Tranche');
assert.match(tab5.paradigms.adaptive_tranche.badge, /TAB 2 MODEL/);
assert.match(tab5.paradigms.adaptive_tranche.entryLabels.rowCondEntryMaStack5m, /MA60/);
assert.equal(tab5.paradigms.grid.name, 'Legacy Dynamic Grid');
assert.equal(tab5.paradigms.macd_reversal.name, 'MACD Reversal');
const unloadedMacdMarkup = tab5.renderParadigmDetail('macd_zero_cross');
assert.match(unloadedMacdMarkup, /aria-label="MACD fast period"[^>]*value=""[^>]*placeholder="loading"/);
assert.match(unloadedMacdMarkup, /aria-label="MACD slow period"[^>]*value=""[^>]*placeholder="loading"/);
tab5.botState = { strategy_mode: 'macd_zero_cross', macd_fast_period: 20, macd_slow_period: 60, macd_signal_period: 9 };
const loadedMacdMarkup = tab5.renderParadigmDetail('macd_zero_cross');
assert.match(loadedMacdMarkup, /aria-label="MACD fast period"[^>]*value="20"/);
assert.match(loadedMacdMarkup, /aria-label="MACD slow period"[^>]*value="60"/);
tab5.botState = null;
const macdMarkup = tab5.renderParadigmDetail('macd_reversal');
assert.match(macdMarkup, /Long entry \/ short exit: Signal &lt; 0/);
assert.match(macdMarkup, /Long entry \/ short exit: Histogram &lt; 0/);
assert.match(macdMarkup, /trough turns up/);
assert.match(macdMarkup, /Short entry \/ long exit: Signal &gt; 0/);
assert.match(macdMarkup, /Short entry \/ long exit: Histogram &gt; 0/);
assert.match(macdMarkup, /peak turns down/);
assert.match(macdMarkup, /Chart MACD-H zone \+ slope/);
assert.match(macdMarkup, /Chart MA slope/);
assert.match(macdMarkup, /id="lighterCrypto_macroUseMa" type="checkbox"/);
assert.match(macdMarkup, /id="lighterCrypto_macroUseMacd" type="checkbox"/);
assert.match(macdMarkup, /Every checked filter must agree/);
assert.ok(macdMarkup.indexOf('lighterCrypto_macroUseMa') < macdMarkup.indexOf('lighterCrypto_macroMaPeriodSlider'));
assert.ok(macdMarkup.indexOf('lighterCrypto_macroUseMacd') < macdMarkup.indexOf('lighterCrypto_macroMacdFastPeriod'));
assert.match(macdMarkup, /id="lighterCrypto_macroRegimeMode" type="hidden"/);
assert.doesNotMatch(macdMarkup, /<select id="lighterCrypto_macroRegimeMode"/);
assert.doesNotMatch(macdMarkup, /type="radio"/);
assert.match(macdMarkup, /Completed 5m/);
assert.match(macdMarkup, /lighterCrypto_macroMaPeriodSlider/);
assert.match(macdMarkup, /<select id="lighterCrypto_macroMaPeriodSlider" aria-label="Chart regime SMA period"/);
assert.doesNotMatch(macdMarkup, /id="lighterCrypto_macroMaPeriodVal"/);
assert.doesNotMatch(macdMarkup, />1h MA slope</);
assert.doesNotMatch(macdMarkup, /1H ALIGNED|enabled 1h macro rule/);
assert.doesNotMatch(macdMarkup, /Z window|Enter \|Z\||Release \|Z\||slope Z/);
assert.match(macdMarkup, /NEW/);
[
  ['lighterCrypto_macdFastPeriod', { value: '12' }],
  ['lighterCrypto_macdSlowPeriod', { value: '26' }],
  ['lighterCrypto_macdSignalPeriod', { value: '9' }],
  ['lighterCrypto_macdUseEntrySignalNegative', { checked: true }],
  ['lighterCrypto_macdUseEntryHistogramNegative', { checked: true }],
  ['lighterCrypto_macdUseEntryReversal', { checked: true }],
  ['lighterCrypto_macdUseExitSignalPositive', { checked: true }],
  ['lighterCrypto_macdUseExitHistogramPositive', { checked: true }],
  ['lighterCrypto_macdUseExitReversal', { checked: true }],
  ['lighterCrypto_macroRegimeMode', { value: 'macd_hist_accel' }],
  ['lighterCrypto_macroMaPeriodSlider', { value: '8' }],
  ['lighterCrypto_macroMacdFastPeriod', { value: '8' }],
  ['lighterCrypto_macroMacdSlowPeriod', { value: '21' }],
  ['lighterCrypto_macroMacdSignalPeriod', { value: '5' }],
  ['lighterCrypto_macroMacdConfirmBars', { value: '2' }],
].forEach(([id, node]) => nodes.set(id, node));
tab5.currentParadigm = 'macd_reversal';
const macdReplay = tab5.replaySettings();
assert.equal(macdReplay.strategy_mode, 'macd_reversal');
assert.equal(macdReplay.macd_fast_period, 12);
assert.equal(macdReplay.use_macd_hist_reversal_exit, true);
assert.equal(macdReplay.macro_regime_mode, 'macd_hist_accel');
assert.equal(macdReplay.macro_ma_period, 8);
assert.equal(macdReplay.macro_macd_confirm_bars, 2);
assert.equal('macro_macd_enter_z' in macdReplay, false);
const macdPayload = tab5.liveStrategyPayload('macd_reversal');
assert.equal(macdPayload.macd_slow_period, 26);
assert.equal(macdPayload.use_macd_signal_negative, true);
assert.equal(macdPayload.macro_regime_mode, 'macd_hist_accel');
assert.equal(macdPayload.macro_ma_period, 8);
nodes.set('lighterCrypto_valCondEntryMaStack1h', { textContent: '' });
nodes.set('lighterCrypto_macdMacroConditionLabel', { textContent: '' });
nodes.set('lighterCrypto_macroRegimeReadout', { textContent: '' });
[
  'lighterCrypto_macroRegimeMode', 'lighterCrypto_macroMaPeriodSlider',
  'lighterCrypto_macroMacdFastPeriod',
  'lighterCrypto_macroMacdSlowPeriod', 'lighterCrypto_macroMacdSignalPeriod',
  'lighterCrypto_macroMacdConfirmBars',
].forEach((id) => { nodes.get(id).dataset = {}; });
tab5.initialized = false;
assert.equal(tab5.syncMacroRegimeControlsFromBot({
  strategy_mode: 'macd_reversal',
  strategy_params: {
    macro_regime_mode: 'macd_hist_accel', macro_ma_period: 24,
    macro_macd_fast_period: 24,
    macro_macd_slow_period: 30, macro_macd_signal_period: 7,
    macro_macd_confirm_bars: 3,
  },
}), true);
assert.equal(nodes.get('lighterCrypto_macroRegimeMode').value, 'macd_hist_accel');
assert.equal(nodes.get('lighterCrypto_macroMaPeriodSlider').value, '24');
assert.match(nodes.get('lighterCrypto_valCondEntryMaStack1h').textContent, /completed 5m MACD-H/);
assert.match(nodes.get('lighterCrypto_macdMacroConditionLabel').textContent, /completed 5m MACD-H/);
nodes.get('lighterCrypto_macroRegimeMode').dataset.unsaved = 'true';
assert.equal(tab5.syncMacroRegimeControlsFromBot({
  strategy_mode: 'macd_reversal', strategy_params: { macro_regime_mode: 'ma_slope' },
}), false);
assert.equal(nodes.get('lighterCrypto_macroRegimeMode').value, 'macd_hist_accel');
delete nodes.get('lighterCrypto_macroRegimeMode').dataset.unsaved;
assert.equal(tab5.paradigms.macd_strength_scaleout.name, 'MACD Strength Scale-Out');
const strengthMarkup = tab5.renderParadigmDetail('macd_strength_scaleout');
assert.match(strengthMarkup, /Rebound ≥/);
assert.match(strengthMarkup, /first peak closes/);
nodes.set('lighterCrypto_macdUseStrength', { checked: true });
nodes.set('lighterCrypto_macdStrengthPct', { value: '30' });
nodes.set('lighterCrypto_macdUseTwoStageExit', { checked: true });
nodes.set('lighterCrypto_macdFirstExitPct', { value: '50' });
tab5.currentParadigm = 'macd_strength_scaleout';
const strengthReplay = tab5.replaySettings();
assert.equal(strengthReplay.strategy_mode, 'macd_strength_scaleout');
assert.equal(strengthReplay.macd_strength_min_pct, 30);
assert.equal(strengthReplay.macd_first_exit_pct, 50);
const strengthPayload = tab5.liveStrategyPayload('macd_strength_scaleout');
assert.equal(strengthPayload.use_macd_strength, true);
assert.equal(strengthPayload.use_macd_two_stage_exit, true);
const maMarkup = tab5.renderParadigmDetail('ma_stack');
assert.match(maMarkup, /2\. 5m Full MA Stack \(Price &lt; MA7 &lt; MA24 &lt; MA60\)/);
assert.match(maMarkup, /Opposite 5m Full MA Stack \(Price &gt; MA7 &gt; MA24 &gt; MA60\)/);
assert.doesNotMatch(maMarkup, /Stretch Discount|Maximum Dwell|Trailing Stop Ratchet|Golden Cross Reversal|1h Macro Trend/);
nodes.set('lighterCrypto_maUseStack5m', { checked: true });
nodes.set('lighterCrypto_maUseOppositeExit', { checked: true });
tab5.currentParadigm = 'ma_stack';
const maReplay = tab5.replaySettings();
assert.equal(maReplay.ma_stack_opposite_only, true);
assert.equal(maReplay.use_ma_stack, true);
assert.equal(maReplay.use_opposite_stack_exit, true);
assert.equal(maReplay.use_ma_stretch, false);
assert.equal(maReplay.use_ma_stack_1h, false);
assert.equal(maReplay.use_convergence, false);
assert.equal(maReplay.use_dwell, false);
assert.equal(maReplay.use_bottoming, false);
tab5.mode = 'live';
tab5.liveVenue = {
  authenticated: true, account_stale: false,
  collateral: 170, available_margin: 170, account_gross_notional: 0,
  mark_price: 60_000, mark_stale: false,
  mark_source: 'TEST_VALIDATED_L2', mark_updated_ms: Date.now(),
};
tab5.livePositions = [];
tab5.botState = { enabled: true, tranches: [], risk_capacity: {
  gross_leverage_cap: 1, margin_leverage_assumption: 10,
  margin_buffer_multiplier: 1.25, min_margin_buffer_usd: 2.5,
  stress_move_pct: 10, stress_loss_budget_pct_equity: 10,
} };
tab5.updateLeverageMetrics();
assert.equal(nodes.get('lighterCrypto_valAvailMargin').textContent, '$0.03 live account',
  'paper/live risk-capacity calculations must not overwrite authenticated account margin');
assert.match(nodes.get('lighterCrypto_valCondEntryMargin').textContent, /\$170\.00 ≥ \$18\.75/);
assert.match(nodes.get('lighterCrypto_LiveRiskBudget').textContent, /−\$15\.00 \(8\.8% of equity, limit 10%\)/);
assert.match(nodes.get('lighterCrypto_valCondEntryLeverage').textContent, /0\.88x projected ≤ 1\.0x/);
assert.equal(nodes.get('lighterCrypto_badgeCondEntryLeverage').textContent, 'PASS');

tab5.liveVenue = {
  authenticated: true, account_stale: true,
  collateral: 170, available_margin: 170, selected_gross_notional: 0,
  mark_price: 60_000, mark_stale: false,
  mark_source: 'TEST_VALIDATED_L2', mark_updated_ms: Date.now(),
};
tab5.updateLeverageMetrics();
assert.equal(nodes.get('lighterCrypto_badgeCondEntryLeverage').textContent, 'BLOCKED');
assert.equal(nodes.get('lighterCrypto_badgeCondEntryCapacity').textContent, 'BLOCKED');
assert.equal(nodes.get('lighterCrypto_badgeCondEntryMargin').textContent, 'BLOCKED');
assert.match(nodes.get('lighterCrypto_valCritGrossHeadroom').textContent, /UNKNOWN.*BLOCKED/);

// Unknown is not zero: a stale/null mark and null selected gross must block all
// live risk PASS states while the chart price remains available only to charting.
tab5.currentRatio = 61_234.56;
tab5.liveVenue = {
  authenticated: true,
  collateral: 170,
  available_margin: 170,
  selected_gross_notional: null,
  account_gross_notional: 999,
  mark_price: null,
  price_ratio: null,
  mark_stale: true,
};
tab5.livePositions = [{
  market_id: 1, position_amt: 0.01, size: 0.01,
  entry_price: null, mark_price: 123, notional: null, unrealized_pnl: null,
}];
assert.equal(tab5.authoritativeVenueGross(tab5.liveVenue), null, 'explicit null selected gross must not fall back to another number');
assert.equal(tab5.syncLiveMarkPresentation(tab5.liveVenue), null);
tab5.updateLeverageMetrics();
assert.equal(tab5.currentRatio, 61_234.56, 'chart price may remain available internally');
assert.match(nodes.get('lighterCrypto_valLivePriceBadge').textContent, /LIVE MARK UNAVAILABLE/);
assert.match(nodes.get('lighterCrypto_valShortTermCurrentPrice').textContent, /LIVE MARK UNAVAILABLE/);
assert.doesNotMatch(nodes.get('lighterCrypto_valShortTermCurrentPrice').textContent, /61,234|50,000/);
assert.match(nodes.get('lighterCrypto_valCondEntryLeverage').textContent, /UNKNOWN.*BLOCKED/);
assert.match(nodes.get('lighterCrypto_valCritGrossHeadroom').textContent, /UNKNOWN.*BLOCKED/);
assert.match(nodes.get('lighterCrypto_LiveRiskBudget').textContent, /BLOCKED.*unavailable/i);
assert.equal(nodes.get('lighterCrypto_badgeCondEntryLeverage').textContent, 'BLOCKED');
assert.equal(nodes.get('lighterCrypto_badgeCondEntryCapacity').textContent, 'BLOCKED');
assert.equal(nodes.get('lighterCrypto_badgeCondEntryMargin').textContent, 'BLOCKED');
assert.equal(nodes.get('lighterCrypto_chkCondEntryLeverage').checked, false);
assert.equal(nodes.get('lighterCrypto_chkCondEntryCapacity').checked, false);
assert.equal(nodes.get('lighterCrypto_chkCondEntryMargin').checked, false);

// Test updateBotStatus runs without error and detects mismatch
nodes.set('lighterCrypto_chkAutoPeriodic48h', { checked: false, disabled: false });
nodes.set('lighterCrypto_autoTradeMasterBanner', { classList: { add() {}, remove() {} }, querySelector() { return null; }, appendChild() {} });
nodes.set('lighterCrypto_autoTradePulseIndicator', { className: '' });
nodes.set('lighterCrypto_lblAutoTradeStateTitle', { textContent: '' });
nodes.set('lighterCrypto_badgeAutoPeriodicStatus', { style: {}, textContent: '', className: '', classList: { remove() {}, add() {} } });
nodes.set('lighterCrypto_lblAutoTradeStatusHeading', { textContent: '' });
nodes.set('lighterCrypto_lblAutoTradeStatusDetail', { textContent: '' });
nodes.set('lighterCrypto_btnReconcileBot', { style: {} });
nodes.set('lighterCrypto_activePositionsBody', { innerHTML: '' });
nodes.set('lighterCrypto_activePositionsSummary', { innerHTML: '' });
nodes.set('lighterCrypto_executionHistoryBody', { innerHTML: '' });
nodes.set('lighterCrypto_executionHistorySummary', { innerHTML: '' });
nodes.set('lighterCrypto_valHedgedQuantities', { textContent: '' });

tab5.mode = 'live';
tab5.accountDataReady = true;
tab5.botState = { enabled: false, tranches: [], risk_capacity: { gross_leverage_cap: 1 } };
tab5.renderVirtualState();
assert.match(nodes.get('lighterCrypto_activePositionsSummary').innerHTML, /UNKNOWN · BLOCKED/);
assert.match(nodes.get('lighterCrypto_activePositionsBody').innerHTML, /UNKNOWN · BLOCKED/);
assert.doesNotMatch(nodes.get('lighterCrypto_activePositionsBody').innerHTML, /\$500\.00 USD/, 'entry price must not fabricate current notional');
assert.doesNotMatch(nodes.get('lighterCrypto_activePositionsBody').innerHTML, /\$1\.23 USD/, 'unqualified position mark must not bypass the status freshness gate');
assert.match(nodes.get('lighterCrypto_activePositionsBody').innerHTML, /UNAVAILABLE/, 'missing entry and P&L must remain unavailable');

tab5.liveVenue = {
  authenticated: true, account_stale: false, collateral: 170, available_margin: null,
  selected_gross_notional: 100, mark_price: 100, mark_stale: false,
  mark_source: 'TEST_VALIDATED_L2', mark_updated_ms: Date.now(),
};
tab5.livePositions = [{
  market_id: 1, position_amt: 1, entry_price: 90, mark_price: 100,
  notional: 100, initial_margin: null, unrealized_pnl: null, roe_percent: null,
}];
tab5.renderVirtualState();
assert.match(nodes.get('lighterCrypto_activePositionsBody').innerHTML, /\$100\.00 USD/);
assert.match(nodes.get('lighterCrypto_activePositionsBody').innerHTML, /<td>UNKNOWN<\/td>/, 'missing exchange margin must remain unknown');
assert.match(nodes.get('lighterCrypto_activePositionsBody').innerHTML, /UNAVAILABLE/, 'missing unrealized P&L must not render as fresh zero');
assert.doesNotMatch(nodes.get('lighterCrypto_activePositionsBody').innerHTML, /\$12\.50/, 'bot leverage must not fabricate account margin');

// A paused bot's old evaluation must not classify a quantity difference as
// harmless dust when the authenticated live mark is unavailable.
tab5.updateBotStatus(
  { enabled: false, tranches: [], last_evaluation: { ratio: 60_000 } },
  {
    positions: [{ market_id: 1, position_amt: 0.00006 }],
    mark_price: null, mark_stale: true, execution_enabled: false,
  },
);
assert.equal(nodes.get('lighterCrypto_btnReconcileBot').style.display, 'inline-flex');
assert.match(nodes.get('lighterCrypto_lblAutoTradeStatusDetail').textContent, /live mark is unavailable/);

tab5.updateBotStatus({ enabled: false, tranches: [] }, { positions: [{ market_id: 1, position_amt: 0.00026 }] });
assert.equal(nodes.get('lighterCrypto_btnReconcileBot').style.display, 'inline-flex');
assert.match(nodes.get('lighterCrypto_lblAutoTradeStatusDetail').textContent, /differs from bot/);

tab5.renderVirtualState();
assert.ok(nodes.get('lighterCrypto_activePositionsBody').innerHTML.length > 0);

console.log('Independent Binance Tab 4 and Lighter Tab 5 UI checks passed');

// Null is the persisted Unlimited setting, not a missing value or a default five.
nodes.set('lighterCrypto_inputLiveMaxTranches', {value: '5', dataset: {}});
tab5.updateBotStatus({enabled: false, tranches: [], max_tranches: null}, {positions: []});
assert.equal(nodes.get('lighterCrypto_inputLiveMaxTranches').value, 'unlimited');
assert.equal(tab5.liveStrategyPayload().max_tranches, null);
