(function (root, factory) {
  const instance = factory();
  if (typeof module === "object" && module.exports) module.exports = instance;
  if (root) root.reversalTransformerTab = instance;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const STORAGE_KEY = "skhynix_multitimeframe_rsi_swing_v3";
  const ARTIFACT_URL = "reversal-transformer-holdout.json";
  const PERIODS = [2, 3, 5, 7, 9, 14, 21, 28];
  const DEFAULT_SETTINGS = Object.freeze({
    useDailyCross: true,
    dailyPeriod: 2,
    dailyEntryMax: 20,
    useHourlyConfirmation: true,
    hourlyPeriod: 5,
    hourlyMax: 40,
    useWeeklyRegime: true,
    weeklyPeriod: 3,
    weeklyMin: 30,
    useExitRsi: true,
    exitDailyPeriod: 2,
    exitDailyMin: 60,
    useHorizon: true,
    horizonBars: 84,
    useStop: false,
    stopPct: 10,
    costBps: 20,
  });

  const finite = (value) => value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));
  const clamp = (value, low, high) => Math.min(high, Math.max(low, Number(value)));
  const signed = (value, digits = 2, suffix = "") => `${Number(value) >= 0 ? "+" : ""}${Number(value).toFixed(digits)}${suffix}`;
  const esc = (value) => String(value ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const period = (value, fallback) => PERIODS.includes(Number(value)) ? Number(value) : fallback;

  function normalizeSettings(raw) {
    const merged = { ...DEFAULT_SETTINGS, ...(raw || {}) };
    return {
      useDailyCross: merged.useDailyCross !== false,
      dailyPeriod: period(merged.dailyPeriod, DEFAULT_SETTINGS.dailyPeriod),
      dailyEntryMax: clamp(merged.dailyEntryMax, 0, 100),
      useHourlyConfirmation: merged.useHourlyConfirmation !== false,
      hourlyPeriod: period(merged.hourlyPeriod, DEFAULT_SETTINGS.hourlyPeriod),
      hourlyMax: clamp(merged.hourlyMax, 0, 100),
      useWeeklyRegime: merged.useWeeklyRegime !== false,
      weeklyPeriod: period(merged.weeklyPeriod, DEFAULT_SETTINGS.weeklyPeriod),
      weeklyMin: clamp(merged.weeklyMin, 0, 100),
      useExitRsi: merged.useExitRsi !== false,
      exitDailyPeriod: period(merged.exitDailyPeriod, DEFAULT_SETTINGS.exitDailyPeriod),
      exitDailyMin: clamp(merged.exitDailyMin, 0, 100),
      useHorizon: merged.useHorizon !== false,
      horizonBars: Math.round(clamp(merged.horizonBars, 1, 336)),
      useStop: merged.useStop === true,
      stopPct: clamp(merged.stopPct, 0.1, 90),
      costBps: clamp(merged.costBps, 0, 500),
    };
  }

  function simpleMovingAverage(bars, length) {
    let rolling = 0;
    return bars.map((bar, index) => {
      rolling += Number(bar.close);
      if (index >= length) rolling -= Number(bars[index - length].close);
      return index >= length - 1 ? { time: Number(bar.time), value: rolling / length } : { time: Number(bar.time) };
    });
  }

  function rsiValue(bar, timeframe, selectedPeriod) {
    const value = Number(bar?.rsi?.[timeframe]?.[String(selectedPeriod)]);
    return Number.isFinite(value) ? value : null;
  }

  function evaluateEntrySignals(artifact, rawSettings) {
    const settings = normalizeSettings(rawSettings);
    const bars = Array.isArray(artifact?.bars) ? artifact.bars : [];
    const signals = [];
    bars.forEach((bar, signalIndex) => {
      const daily = rsiValue(bar, "1d", settings.dailyPeriod);
      const previousDaily = Number(bar?.previous_daily_rsi?.[String(settings.dailyPeriod)]);
      const hourly = rsiValue(bar, "1h", settings.hourlyPeriod);
      const weekly = rsiValue(bar, "1w", settings.weeklyPeriod);
      const dailyAvailable = daily !== null && Number.isFinite(previousDaily) && typeof bar?.source_advanced === "boolean";
      const hourlyAvailable = hourly !== null;
      const weeklyAvailable = weekly !== null;
      const dailyPass = dailyAvailable && Boolean(bar.source_advanced) && previousDaily > settings.dailyEntryMax && daily <= settings.dailyEntryMax;
      const hourlyPass = hourlyAvailable && hourly <= settings.hourlyMax;
      const weeklyPass = weeklyAvailable && weekly >= settings.weeklyMin;
      if (settings.useDailyCross && !dailyPass) return;
      if (settings.useHourlyConfirmation && !hourlyPass) return;
      if (settings.useWeeklyRegime && !weeklyPass) return;
      signals.push({
        signal_index: signalIndex,
        time: Number(bar.time),
        side: 1,
        replay_eligible: Boolean(bars[signalIndex + 1]),
        source_close_times: bar.source_close_times || {},
        conditions: {
          daily_cross: dailyPass,
          daily_available: dailyAvailable,
          daily_rsi: daily,
          previous_daily_rsi: previousDaily,
          hourly_confirmation: hourlyPass,
          hourly_available: hourlyAvailable,
          hourly_rsi: hourly,
          weekly_regime: weeklyPass,
          weekly_available: weeklyAvailable,
          weekly_rsi: weekly,
        },
      });
    });
    return signals;
  }

  function runReplay(artifact, rawSettings) {
    const settings = normalizeSettings(rawSettings);
    const bars = Array.isArray(artifact?.bars) ? artifact.bars : [];
    const entrySignals = evaluateEntrySignals(artifact, settings);
    const trades = [];
    const equityPoints = bars.length ? [{ time: Number(bars[0].time), value: 100 }] : [];
    let equity = 1;
    let peak = 1;
    let maxDrawdown = 0;
    let nextSignalIndex = 0;
    let grossProfit = 0;
    let grossLoss = 0;
    const cost = settings.costBps / 10000;

    entrySignals.forEach((signal) => {
      const signalIndex = Number(signal.signal_index);
      if (signalIndex < nextSignalIndex || !signal.replay_eligible) return;
      const entryIndex = signalIndex + 1;
      const entryPrice = Number(bars[entryIndex]?.open);
      if (!(entryPrice > 0)) return;
      const horizonIndex = settings.useHorizon
        ? Math.min(bars.length - 1, entryIndex + settings.horizonBars - 1)
        : bars.length - 1;
      let exitIndex = horizonIndex;
      let exitPrice = Number(bars[horizonIndex].close);
      let reason = settings.useHorizon ? "horizon" : "data_end";
      const stopPrice = entryPrice * (1 - settings.stopPct / 100);
      for (let index = entryIndex; index <= horizonIndex; index += 1) {
        if (settings.useStop && Number(bars[index].low) <= stopPrice) {
          exitIndex = index;
          exitPrice = stopPrice;
          reason = "stop";
          break;
        }
        const exitRsi = rsiValue(bars[index], "1d", settings.exitDailyPeriod);
        if (settings.useExitRsi && exitRsi !== null && exitRsi >= settings.exitDailyMin && bars[index + 1]) {
          exitIndex = index + 1;
          exitPrice = Number(bars[exitIndex].open);
          reason = "rsi_recovery";
          break;
        }
      }
      const startingEquity = equity;
      for (let index = entryIndex; index <= exitIndex; index += 1) {
        const adverseReturn = Number(bars[index].low) / entryPrice - 1 - cost;
        const adverseEquity = Math.max(0, startingEquity * (1 + adverseReturn));
        if (peak > 0) maxDrawdown = Math.max(maxDrawdown, (peak - adverseEquity) / peak);
      }
      const netReturn = exitPrice / entryPrice - 1 - cost;
      equity = Math.max(0, startingEquity * (1 + netReturn));
      const dollarPnl = equity - startingEquity;
      grossProfit += Math.max(0, dollarPnl);
      grossLoss += Math.max(0, -dollarPnl);
      peak = Math.max(peak, equity);
      if (peak > 0) maxDrawdown = Math.max(maxDrawdown, (peak - equity) / peak);
      const trade = {
        signalIndex,
        signalTime: Number(bars[signalIndex].time),
        entryIndex,
        exitIndex,
        entryTime: Number(bars[entryIndex].time),
        exitTime: Number(bars[exitIndex].time),
        side: 1,
        triggerRsi: Number(signal.conditions.daily_rsi),
        entryPrice,
        exitPrice,
        reason,
        netReturn,
        equity,
      };
      trades.push(trade);
      equityPoints.push({ time: trade.exitTime, value: equity * 100 });
      nextSignalIndex = exitIndex;
    });

    const firstTime = Number(bars[0]?.time || 0);
    const lastTime = Number(bars.at(-1)?.time || firstTime + 86400);
    const days = Math.max(1, (lastTime - firstTime) / 86400);
    return {
      settings,
      entrySignals,
      trades,
      equityPoints,
      summary: {
        entrySignals: entrySignals.length,
        replayUnmatured: entrySignals.filter((signal) => !signal.replay_eligible).length,
        trades: trades.length,
        wins: trades.filter((trade) => trade.netReturn > 0).length,
        winRatePct: trades.length ? trades.filter((trade) => trade.netReturn > 0).length / trades.length * 100 : null,
        returnPct: (equity - 1) * 100,
        dailyCompoundPct: equity > 0 ? (equity ** (1 / days) - 1) * 100 : -100,
        maxDrawdownPct: maxDrawdown * 100,
        profitFactor: grossLoss > 0 ? grossProfit / grossLoss : (grossProfit > 0 ? Infinity : 0),
        worstTradePct: trades.length ? Math.min(...trades.map((trade) => trade.netReturn * 100)) : 0,
        days,
      },
    };
  }

  function kst(time) {
    if (!finite(time)) return "—";
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
    }).format(new Date(Number(time) * 1000)).replace(",", "");
  }

  function conditionState(enabled, available, pass) {
    if (!enabled) return { text: "OFF", className: "off" };
    if (!available) return { text: "UNAVAILABLE", className: "wait" };
    return { text: pass ? "PASS" : "WAITING", className: pass ? "" : "wait" };
  }

  class ReversalTransformerTab {
    constructor() {
      this.mounted = false;
      this.loaded = false;
      this.loading = false;
      this.artifact = null;
      this.replay = null;
      this.settings = this.loadSettings();
      this.linkedCharts = [];
      this.rangeSyncing = false;
      this.resizeHandler = () => this.resize();
    }

    loadSettings() {
      try { return normalizeSettings(JSON.parse(globalThis.localStorage?.getItem(STORAGE_KEY) || "{}")); }
      catch (_) { return normalizeSettings(); }
    }

    saveSettings() {
      try { globalThis.localStorage?.setItem(STORAGE_KEY, JSON.stringify(this.settings)); } catch (_) {}
    }

    mount(containerId = "tabContentReversalTransformer") {
      if (this.mounted || typeof document === "undefined") return;
      const host = document.getElementById(containerId);
      if (!host) return;
      this.mounted = true;
      const options = PERIODS.map((value) => `<option value="${value}">${value}</option>`).join("");
      host.innerHTML = `
        <style>
          #tabContentReversalTransformer{--rt-gap:var(--terminal-space-min,6px);color:#0f172a}
          #tabContentReversalTransformer .rtPanel{background:#fff;border:1px solid #dbe2e7;border-radius:9px;padding:10px;box-shadow:0 1px 3px rgba(15,23,42,.05);min-width:0}
          #tabContentReversalTransformer .rtHeader,#tabContentReversalTransformer .rtChartTitle,#tabContentReversalTransformer .rtModelHeading{display:flex;justify-content:space-between;gap:8px;align-items:flex-start;flex-wrap:wrap}
          #tabContentReversalTransformer .rtTitle{margin:0;font-size:18px}.rtSub{color:#64748b;font-size:10px;line-height:1.45;margin-top:3px}
          #tabContentReversalTransformer .rtBadge{border-radius:999px;padding:5px 8px;background:#fef2f2;color:#b91c1c;border:1px solid #fecaca;font-size:9px;font-weight:900}
          #tabContentReversalTransformer .rtWarning{margin-top:7px;padding:8px;border-radius:6px;background:#ecfdf5;border:1px solid #a7f3d0;color:#065f46;font-size:10px;font-weight:750;line-height:1.45}
          #tabContentReversalTransformer .rtControls{display:flex;gap:var(--rt-gap);align-items:end;flex-wrap:wrap;margin-top:8px}
          #tabContentReversalTransformer .rtField{display:flex;flex-direction:column;gap:2px;min-width:96px}#tabContentReversalTransformer .rtField label{color:#64748b;font-size:8.5px;font-weight:900;text-transform:uppercase;display:flex;gap:4px;align-items:center}
          #tabContentReversalTransformer input[type=number],#tabContentReversalTransformer select{height:29px;border:1px solid #cbd5e1;border-radius:5px;padding:0 6px;font-size:10px;font-weight:750;max-width:100px;background:#fff}
          #tabContentReversalTransformer input[type=checkbox]{width:14px;height:14px;min-width:14px;margin:0;accent-color:#7c3aed}.rtInline{display:flex;gap:3px}.rtInline select{width:50px}.rtInline input{width:64px}
          #tabContentReversalTransformer .rtBtn{height:29px;border:1px solid #cbd5e1;border-radius:5px;background:#fff;color:#334155;font-size:9.5px;font-weight:850;padding:0 9px;cursor:pointer}
          #tabContentReversalTransformer .rtKpis{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:var(--rt-gap);margin-top:var(--rt-gap)}.rtKpi{border:1px solid #e2e8f0;border-radius:6px;background:#f8fafc;padding:7px}.rtKpi span{color:#64748b;font-size:8px;font-weight:900;text-transform:uppercase;display:block}.rtKpi strong{display:block;margin-top:2px;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
          #tabContentReversalTransformer .rtModelPanel{margin-top:var(--rt-gap);border-top:3px solid #7c3aed}.rtModelHeading h3{margin:0;font-size:14px}.rtModelFacts{display:flex;gap:4px;flex-wrap:wrap}.rtModelFact{border:1px solid #ddd6fe;background:#f5f3ff;color:#5b21b6;border-radius:999px;padding:4px 7px;font-size:8px;font-weight:900}
          #tabContentReversalTransformer .rtArchitectureScroll{overflow-x:auto;margin-top:8px}.rtArchitecture{display:grid;grid-template-columns:minmax(210px,1fr) 20px minmax(230px,1fr) 20px minmax(210px,1fr) 20px minmax(220px,1fr);gap:4px;min-width:980px}.rtStage{border:1px solid #cbd5e1;border-radius:8px;padding:9px;background:#f8fafc}.rtStageHead{font-size:10.5px;font-weight:900;margin-bottom:5px}.rtStage p{color:#64748b;font-size:8.5px;line-height:1.4;margin:5px 0 0}.rtLayer{border-radius:5px;background:#fff;border:1px solid #e2e8f0;padding:4px;margin-top:4px;font-size:8.5px;font-weight:800;text-align:center}.rtTensor{display:inline-flex;border-radius:5px;background:#0f172a;color:#e2e8f0;padding:4px 6px;font:800 8.5px ui-monospace,monospace}.rtArrow{display:grid;place-items:center;color:#7c3aed;font-size:18px;font-weight:900}
          #tabContentReversalTransformer .rtGrid{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(300px,.8fr);gap:var(--rt-gap);margin-top:var(--rt-gap)}.rtChartTitle{align-items:center;margin-bottom:5px}.rtChartTitle strong{font-size:11.5px}.rtChartTitle span{color:#64748b;font-size:9px}#rtPriceChart{height:420px}#rtRsiChart{height:170px;margin-top:5px}#rtEquityChart{height:210px}
          #tabContentReversalTransformer .rtConditions{margin-top:5px}.rtCond{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px;padding:6px 0;border-bottom:1px solid #eef2f7;align-items:center;font-size:10px}.rtCond small{display:block;color:#64748b;margin-top:2px;line-height:1.35}.rtState{border-radius:999px;padding:3px 6px;font-size:8px;font-weight:900;background:#dcfce7;color:#047857;white-space:nowrap}.rtState.wait{background:#fef3c7;color:#92400e}.rtState.off{background:#e2e8f0;color:#475569}.rtState.meta{background:#ede9fe;color:#6d28d9}
          #tabContentReversalTransformer table{width:100%;border-collapse:collapse;font-size:9.5px;font-variant-numeric:tabular-nums}th{text-align:left;color:#64748b;font-size:8px;text-transform:uppercase;padding:6px;border-bottom:1px solid #cbd5e1;white-space:nowrap}td{padding:6px;border-bottom:1px solid #eef2f7;white-space:nowrap}.rtTableWrap{overflow:auto;max-height:320px;border:1px solid #e2e8f0;border-radius:6px;margin-top:6px}.rtSource{color:#64748b;font-size:8.5px;line-height:1.45;margin-top:7px}.rtError{padding:9px;border:1px solid #fecaca;background:#fef2f2;color:#b91c1c;border-radius:6px;font-size:10px;font-weight:750}
          @media(max-width:1100px){#tabContentReversalTransformer .rtGrid{display:block}#tabContentReversalTransformer .rtGrid>*+*{margin-top:var(--rt-gap)}#tabContentReversalTransformer .rtKpis{grid-template-columns:repeat(3,minmax(0,1fr))}}@media(max-width:700px){#tabContentReversalTransformer .rtKpis{grid-template-columns:repeat(2,minmax(0,1fr))}#rtPriceChart{height:340px}}
        </style>
        <section class="rtPanel">
          <div class="rtHeader"><div><h2 class="rtTitle">Multi-Timeframe RSI Swing Reversal</h2><div class="rtSub">ETHUSDT · completed 1h / 1d / 1w Wilder RSI · long-only, next-open paper replay</div></div><span class="rtBadge">RESEARCH ONLY · NOT LIVE ELIGIBLE</span></div>
          <div class="rtWarning" id="rtWarning">Loading frozen chronological evidence…</div>
          <div class="rtControls">
            <div class="rtField"><label><input id="rtUseDaily" type="checkbox"> Daily cross ≤</label><div class="rtInline"><select id="rtDailyPeriod">${options}</select><input id="rtDailyMax" type="number" min="0" max="100" step="1"></div></div>
            <div class="rtField"><label><input id="rtUseHourly" type="checkbox"> Hourly RSI ≤</label><div class="rtInline"><select id="rtHourlyPeriod">${options}</select><input id="rtHourlyMax" type="number" min="0" max="100" step="1"></div></div>
            <div class="rtField"><label><input id="rtUseWeekly" type="checkbox"> Weekly RSI ≥</label><div class="rtInline"><select id="rtWeeklyPeriod">${options}</select><input id="rtWeeklyMin" type="number" min="0" max="100" step="1"></div></div>
            <div class="rtField"><label><input id="rtUseExitRsi" type="checkbox"> Exit daily RSI ≥</label><div class="rtInline"><select id="rtExitPeriod">${options}</select><input id="rtExitMin" type="number" min="0" max="100" step="1"></div></div>
            <div class="rtField"><label><input id="rtUseHorizon" type="checkbox"> Max hold bars</label><input id="rtHorizon" type="number" min="1" max="336" step="1"></div>
            <div class="rtField"><label><input id="rtUseStop" type="checkbox"> Stop %</label><input id="rtStop" type="number" min="0.1" max="90" step="0.1"></div>
            <div class="rtField"><label for="rtCost">Round-trip cost bp</label><input id="rtCost" type="number" min="0" max="500" step="1"></div>
            <button id="rtReset" class="rtBtn" type="button">Reset audited replay</button><button id="rtRetry" class="rtBtn" type="button" style="display:none">Retry data</button>
          </div>
          <div id="rtError" style="display:none;margin-top:7px"></div>
          <div class="rtKpis"><div class="rtKpi"><span>Daily compound</span><strong id="rtDaily">—</strong></div><div class="rtKpi"><span>Net return</span><strong id="rtReturn">—</strong></div><div class="rtKpi"><span>Profit factor</span><strong id="rtPf">—</strong></div><div class="rtKpi"><span>Max drawdown</span><strong id="rtDrawdown">—</strong></div><div class="rtKpi"><span>Entry signals</span><strong id="rtSignals">—</strong></div><div class="rtKpi"><span>Simulated fills</span><strong id="rtTrades">—</strong></div><div class="rtKpi"><span>Win rate</span><strong id="rtWinRate">—</strong></div></div>
        </section>
        <section class="rtPanel rtModelPanel"><div class="rtModelHeading"><div><h3>Actual strategy structure</h3><div class="rtSub">Explicit causal predicates—no hidden model, fitting, probability score, price feature, or position-dependent entry suppression.</div></div><div class="rtModelFacts"><span class="rtModelFact">0 TRAINABLE PARAMETERS</span><span class="rtModelFact">RSI ONLY</span><span class="rtModelFact">COMPLETED CANDLES</span><span class="rtModelFact">LONG ONLY</span></div></div>
          <div class="rtArchitectureScroll"><div class="rtArchitecture">
            <div class="rtStage"><div class="rtStageHead">1 · Causal RSI sources</div><span class="rtTensor">1h RSI(5) · 1d RSI(2) · 1w RSI(3)</span><p>Each source candle must close no later than the completed 4h decision candle.</p></div><div class="rtArrow">→</div>
            <div class="rtStage"><div class="rtStageHead">2 · Entry reversal predicates</div><div class="rtLayer">1d RSI(2): previous &gt; 20, current ≤ 20</div><div class="rtLayer">1h RSI(5) ≤ 40</div><div class="rtLayer">1w RSI(3) ≥ 30</div><p>All enabled predicates use the adjustable controls above.</p></div><div class="rtArrow">→</div>
            <div class="rtStage"><div class="rtStageHead">3 · Position-independent signal</div><div class="rtLayer">AND → LONG entry signal</div><div class="rtLayer">Evaluate every completed 4h candle</div><div class="rtLayer">Signal marker survives while a fill is open</div><p>Position state can suppress a simulated fill, never a condition match.</p></div><div class="rtArrow">→</div>
            <div class="rtStage"><div class="rtStageHead">4 · Paper execution</div><div class="rtLayer">Fill: next 4h open</div><div class="rtLayer">Exit: 1d RSI(2) ≥ 60</div><div class="rtLayer">Fallback: 84 bars · 20 bp cost</div><p>Optional percentage stop is real and defaults OFF.</p></div>
          </div></div>
        </section>
        <div class="rtGrid"><section class="rtPanel"><div class="rtChartTitle"><strong>Exploratory ETH price · MA20 / MA50 · signals and fills</strong><span id="rtPriceSource">Loading…</span></div><div id="rtPriceChart"></div><div class="rtChartTitle" style="margin-top:6px"><strong>Aligned RSI condition values</strong><span>Same ordered 4h decision timestamps as price</span></div><div id="rtRsiChart"></div></section>
          <aside><section class="rtPanel"><div class="rtChartTitle"><strong>Latest replay condition states</strong><span>PAPER · completed sources</span></div><div class="rtConditions">
            <div class="rtCond"><div><strong>Daily oversold cross</strong><small id="rtDailyState">Waiting for artifact</small></div><span id="rtDailyBadge" class="rtState wait">UNAVAILABLE</span></div>
            <div class="rtCond"><div><strong>Hourly confirmation</strong><small id="rtHourlyState">Waiting for artifact</small></div><span id="rtHourlyBadge" class="rtState wait">UNAVAILABLE</span></div>
            <div class="rtCond"><div><strong>Weekly regime floor</strong><small id="rtWeeklyState">Waiting for artifact</small></div><span id="rtWeeklyBadge" class="rtState wait">UNAVAILABLE</span></div>
            <div class="rtCond"><div><strong>Daily RSI recovery exit</strong><small id="rtExitState">N/A until a paper position is open</small></div><span id="rtExitBadge" class="rtState meta">N/A</span></div>
            <div class="rtCond"><div><strong>Maximum hold</strong><small id="rtHorizonState">N/A until a paper position is open</small></div><span id="rtHorizonBadge" class="rtState meta">N/A</span></div>
            <div class="rtCond"><div><strong>Percentage stop</strong><small id="rtStopState">Optional paper exit</small></div><span id="rtStopBadge" class="rtState off">OFF</span></div>
          </div><div class="rtSource" id="rtSource">Source metadata will appear after loading.</div></section>
          <section class="rtPanel" style="margin-top:var(--rt-gap)"><div class="rtChartTitle"><strong>Compounded equity · initial 100</strong><span>1× · after modeled costs</span></div><div id="rtEquityChart"></div></section></aside></div>
        <div class="rtGrid"><section class="rtPanel"><div class="rtChartTitle"><strong>Chronological out-of-sample folds</strong><span>DEV 1–5 discovery · DEV 6–7 confirmation</span></div><div class="rtTableWrap" style="max-height:none"><table><thead><tr><th>Fold</th><th>Phase</th><th>Return</th><th>Result</th></tr></thead><tbody id="rtFoldRows"><tr><td colspan="4">Loading…</td></tr></tbody></table></div></section>
          <section class="rtPanel"><div class="rtChartTitle"><strong>Simulated historical trades</strong><span>Fills distinct from independent entry signals</span></div><div class="rtTableWrap"><table><thead><tr><th>Entry KST</th><th>Side</th><th>Trigger RSI</th><th>Exit KST</th><th>Reason</th><th>Net</th><th>Equity</th></tr></thead><tbody id="rtTradeRows"><tr><td colspan="7">Loading…</td></tr></tbody></table></div></section></div>`;
      this.populateControls();
      this.bindControls();
      globalThis.addEventListener?.("resize", this.resizeHandler);
    }

    populateControls() {
      const set = (id, value) => { const node = document.getElementById(id); if (node) node.value = value; };
      const check = (id, value) => { const node = document.getElementById(id); if (node) node.checked = Boolean(value); };
      [["rtUseDaily", "useDailyCross"], ["rtUseHourly", "useHourlyConfirmation"], ["rtUseWeekly", "useWeeklyRegime"], ["rtUseExitRsi", "useExitRsi"], ["rtUseHorizon", "useHorizon"], ["rtUseStop", "useStop"]].forEach(([id, key]) => check(id, this.settings[key]));
      [["rtDailyPeriod", "dailyPeriod"], ["rtDailyMax", "dailyEntryMax"], ["rtHourlyPeriod", "hourlyPeriod"], ["rtHourlyMax", "hourlyMax"], ["rtWeeklyPeriod", "weeklyPeriod"], ["rtWeeklyMin", "weeklyMin"], ["rtExitPeriod", "exitDailyPeriod"], ["rtExitMin", "exitDailyMin"], ["rtHorizon", "horizonBars"], ["rtStop", "stopPct"], ["rtCost", "costBps"]].forEach(([id, key]) => set(id, this.settings[key]));
      [["rtDailyPeriod", !this.settings.useDailyCross], ["rtDailyMax", !this.settings.useDailyCross], ["rtHourlyPeriod", !this.settings.useHourlyConfirmation], ["rtHourlyMax", !this.settings.useHourlyConfirmation], ["rtWeeklyPeriod", !this.settings.useWeeklyRegime], ["rtWeeklyMin", !this.settings.useWeeklyRegime], ["rtExitPeriod", !this.settings.useExitRsi], ["rtExitMin", !this.settings.useExitRsi], ["rtHorizon", !this.settings.useHorizon], ["rtStop", !this.settings.useStop]].forEach(([id, disabled]) => { const node = document.getElementById(id); if (node) node.disabled = disabled; });
    }

    readControls() {
      const value = (id, fallback) => Number(document.getElementById(id)?.value ?? fallback);
      const checked = (id, fallback) => document.getElementById(id)?.checked ?? fallback;
      return normalizeSettings({
        useDailyCross: checked("rtUseDaily", true), dailyPeriod: value("rtDailyPeriod", 2), dailyEntryMax: value("rtDailyMax", 20),
        useHourlyConfirmation: checked("rtUseHourly", true), hourlyPeriod: value("rtHourlyPeriod", 5), hourlyMax: value("rtHourlyMax", 40),
        useWeeklyRegime: checked("rtUseWeekly", true), weeklyPeriod: value("rtWeeklyPeriod", 3), weeklyMin: value("rtWeeklyMin", 30),
        useExitRsi: checked("rtUseExitRsi", true), exitDailyPeriod: value("rtExitPeriod", 2), exitDailyMin: value("rtExitMin", 60),
        useHorizon: checked("rtUseHorizon", true), horizonBars: value("rtHorizon", 84), useStop: checked("rtUseStop", false), stopPct: value("rtStop", 10), costBps: value("rtCost", 20),
      });
    }

    bindControls() {
      ["rtUseDaily", "rtDailyPeriod", "rtDailyMax", "rtUseHourly", "rtHourlyPeriod", "rtHourlyMax", "rtUseWeekly", "rtWeeklyPeriod", "rtWeeklyMin", "rtUseExitRsi", "rtExitPeriod", "rtExitMin", "rtUseHorizon", "rtHorizon", "rtUseStop", "rtStop", "rtCost"].forEach((id) => {
        const node = document.getElementById(id);
        node?.addEventListener(node.type === "number" ? "input" : "change", () => {
          this.settings = this.readControls(); this.populateControls(); this.saveSettings(); this.renderReplay();
        });
      });
      document.getElementById("rtReset")?.addEventListener("click", () => {
        this.settings = normalizeSettings(this.artifact?.backtest_defaults || DEFAULT_SETTINGS); this.populateControls(); this.saveSettings(); this.renderReplay();
      });
      document.getElementById("rtRetry")?.addEventListener("click", () => this.loadArtifact(true));
    }

    async loadArtifact(force = false) {
      if (this.loading || (this.loaded && !force)) return;
      this.loading = true; this.showError("");
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 20000);
      try {
        const response = await fetch(`${ARTIFACT_URL}?v=${force ? Date.now() : "20261130-rsi-swing-v1"}`, { cache: "no-store", signal: controller.signal });
        if (!response.ok) throw new Error(`Research artifact HTTP ${response.status}`);
        const artifact = await response.json();
        if (artifact.schema_version !== 3 || !Array.isArray(artifact.bars) || !artifact.bars.length) throw new Error("RSI swing artifact is incomplete");
        this.artifact = artifact; this.loaded = true;
        this.initCharts(); this.renderStaticSeries(); this.renderFoldTable(); this.renderReplay();
        globalThis.updateMainTabLoading?.("reversaltransformer");
      } catch (error) {
        this.showError(error?.name === "AbortError" ? "Research artifact timed out after 20 seconds." : String(error?.message || error));
        globalThis.updateMainTabLoading?.("reversaltransformer");
      } finally { clearTimeout(timer); this.loading = false; }
    }

    showError(message) {
      const node = document.getElementById("rtError"); const retry = document.getElementById("rtRetry");
      if (node) { node.style.display = message ? "block" : "none"; node.className = message ? "rtError" : ""; node.textContent = message || ""; }
      if (retry) retry.style.display = message ? "inline-flex" : "none";
    }

    chartOptions(host, height) {
      return { width: Math.max(320, host.clientWidth), height, layout: { background: { type: "solid", color: "#fff" }, textColor: "#475569", fontSize: 10 }, grid: { vertLines: { color: "#f1f5f9" }, horzLines: { color: "#f1f5f9" } }, rightPriceScale: { borderColor: "#e2e8f0" }, timeScale: { borderColor: "#e2e8f0", timeVisible: true, secondsVisible: false, rightOffset: 4 }, crosshair: { mode: 1 }, localization: { timeFormatter: (time) => kst(time) } };
    }

    initCharts() {
      if (this.priceChart || !globalThis.LightweightCharts) return;
      const priceHost = document.getElementById("rtPriceChart"); const rsiHost = document.getElementById("rtRsiChart"); const equityHost = document.getElementById("rtEquityChart");
      if (!priceHost || !rsiHost || !equityHost) return;
      this.priceChart = LightweightCharts.createChart(priceHost, this.chartOptions(priceHost, 420));
      this.priceSeries = this.priceChart.addCandlestickSeries({ upColor: "#16a34a", downColor: "#dc2626", borderVisible: false, wickUpColor: "#16a34a", wickDownColor: "#dc2626" });
      this.ma20Series = this.priceChart.addLineSeries({ color: "#0284c7", lineWidth: 2, title: "MA20", priceLineVisible: false });
      this.ma50Series = this.priceChart.addLineSeries({ color: "#7c3aed", lineWidth: 2, title: "MA50", priceLineVisible: false });
      this.rsiChart = LightweightCharts.createChart(rsiHost, this.chartOptions(rsiHost, 170));
      this.dailyRsiSeries = this.rsiChart.addLineSeries({ color: "#2563eb", lineWidth: 2, priceLineVisible: false });
      this.hourlyRsiSeries = this.rsiChart.addLineSeries({ color: "#ea580c", lineWidth: 1, priceLineVisible: false });
      this.weeklyRsiSeries = this.rsiChart.addLineSeries({ color: "#7c3aed", lineWidth: 1, priceLineVisible: false });
      this.entryLineSeries = this.rsiChart.addLineSeries({ color: "#16a34a", lineWidth: 1, lineStyle: 2, priceLineVisible: false, lastValueVisible: false });
      this.exitLineSeries = this.rsiChart.addLineSeries({ color: "#dc2626", lineWidth: 1, lineStyle: 2, priceLineVisible: false, lastValueVisible: false });
      this.rsiChart.priceScale("right").applyOptions({ autoScale: true, scaleMargins: { top: .08, bottom: .08 } });
      this.equityChart = LightweightCharts.createChart(equityHost, this.chartOptions(equityHost, 210));
      this.equitySeries = this.equityChart.addLineSeries({ color: "#0f766e", lineWidth: 2, title: "Equity", priceLineVisible: false });
      this.linkedCharts = [this.priceChart, this.rsiChart];
      this.linkedCharts.forEach((chart) => chart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
        if (!range || this.rangeSyncing) return; this.rangeSyncing = true;
        this.linkedCharts.forEach((other) => { if (other !== chart) other.timeScale().setVisibleLogicalRange(range); }); this.rangeSyncing = false;
      }));
    }

    renderStaticSeries() {
      if (!this.artifact || !this.priceSeries) return;
      const bars = this.artifact.bars.map((bar) => ({ time: Number(bar.time), open: Number(bar.open), high: Number(bar.high), low: Number(bar.low), close: Number(bar.close) }));
      this.priceSeries.setData(bars); this.ma20Series.setData(simpleMovingAverage(bars, 20)); this.ma50Series.setData(simpleMovingAverage(bars, 50));
      const visible = Math.min(220, bars.length); this.priceChart.timeScale().setVisibleLogicalRange({ from: bars.length - visible, to: bars.length + 4 });
      const source = this.artifact.source || {}; const dev = this.artifact.development_performance?.total || {}; const hold = this.artifact.reported_performance || {};
      document.getElementById("rtWarning").textContent = `Historically profitable, not validated for live trading: seven chronological development/confirmation folds returned ${signed(dev.return_pct, 2, "%")} with ${dev.positive_folds}/7 positive; the already-inspected six-month exploratory period returned ${signed(hold.return_pct, 2, "%")} after ${Number(this.artifact.backtest_defaults.cost_bps).toFixed(0)} bp modeled cost. Sample size is only ${hold.trades} exploratory fills; do not infer guaranteed profit or apply leverage from this result.`;
      document.getElementById("rtPriceSource").textContent = `${bars.length.toLocaleString()} completed 4h bars · ${kst(source.holdout_start_time)} → ${kst(source.holdout_end_time)} KST`;
      const sourceTimes = Object.entries(source.timeframes || {}).map(([tf, row]) => `${tf} latest ${kst(row.last_completed_close_time)}`).join(" · ");
      document.getElementById("rtSource").textContent = `PAPER source: ${this.artifact.venue}. Decision latest ${kst(source.last_completed_close_time)} KST. ${sourceTimes}. Artifact ${this.artifact.generated_at}. No account or order path.`;
    }

    renderFoldTable() {
      const body = document.getElementById("rtFoldRows"); if (!body || !this.artifact) return;
      const rows = this.artifact.development_performance?.fold_returns_pct || [];
      body.innerHTML = rows.map((value, index) => `<tr><td>DEV-${index + 1}</td><td>${index < 5 ? "DISCOVERY" : "CONFIRMATION"}</td><td style="color:${Number(value) > 0 ? "#047857" : "#b91c1c"};font-weight:800">${signed(value, 2, "%")}</td><td><span class="rtState ${Number(value) > 0 ? "" : "wait"}">${Number(value) > 0 ? "POSITIVE" : "NEGATIVE"}</span></td></tr>`).join("");
    }

    setBadge(id, state) {
      const node = document.getElementById(id); if (!node) return; node.textContent = state.text; node.className = `rtState ${state.className}`.trim();
    }

    renderConditionStates() {
      const bar = this.artifact?.bars?.at(-1); if (!bar) return;
      const daily = rsiValue(bar, "1d", this.settings.dailyPeriod); const previous = Number(bar.previous_daily_rsi?.[String(this.settings.dailyPeriod)]);
      const hourly = rsiValue(bar, "1h", this.settings.hourlyPeriod); const weekly = rsiValue(bar, "1w", this.settings.weeklyPeriod);
      const dailyAvailable = daily !== null && Number.isFinite(previous); const dailyPass = dailyAvailable && Boolean(bar.source_advanced) && previous > this.settings.dailyEntryMax && daily <= this.settings.dailyEntryMax;
      const hourlyPass = hourly !== null && hourly <= this.settings.hourlyMax; const weeklyPass = weekly !== null && weekly >= this.settings.weeklyMin;
      document.getElementById("rtDailyState").textContent = `PAPER ${kst(bar.source_close_times?.["1d"])} KST · ${finite(previous) ? previous.toFixed(1) : "—"} → ${daily === null ? "—" : daily.toFixed(1)} vs ≤ ${this.settings.dailyEntryMax.toFixed(1)}`;
      document.getElementById("rtHourlyState").textContent = `PAPER ${kst(bar.source_close_times?.["1h"])} KST · RSI(${this.settings.hourlyPeriod}) ${hourly === null ? "—" : hourly.toFixed(1)} vs ≤ ${this.settings.hourlyMax.toFixed(1)}`;
      document.getElementById("rtWeeklyState").textContent = `PAPER ${kst(bar.source_close_times?.["1w"])} KST · RSI(${this.settings.weeklyPeriod}) ${weekly === null ? "—" : weekly.toFixed(1)} vs ≥ ${this.settings.weeklyMin.toFixed(1)}`;
      this.setBadge("rtDailyBadge", conditionState(this.settings.useDailyCross, dailyAvailable, dailyPass)); this.setBadge("rtHourlyBadge", conditionState(this.settings.useHourlyConfirmation, hourly !== null, hourlyPass)); this.setBadge("rtWeeklyBadge", conditionState(this.settings.useWeeklyRegime, weekly !== null, weeklyPass));
      document.getElementById("rtExitState").textContent = this.settings.useExitRsi ? `PAPER · RSI(${this.settings.exitDailyPeriod}) ≥ ${this.settings.exitDailyMin.toFixed(1)} · N/A without an open replay position` : "Disabled in replay";
      this.setBadge("rtExitBadge", this.settings.useExitRsi ? { text: "N/A", className: "meta" } : { text: "OFF", className: "off" });
      document.getElementById("rtHorizonState").textContent = this.settings.useHorizon ? `PAPER · ${this.settings.horizonBars} completed 4h bars · N/A without an open replay position` : "Disabled in replay";
      this.setBadge("rtHorizonBadge", this.settings.useHorizon ? { text: "N/A", className: "meta" } : { text: "OFF", className: "off" });
      document.getElementById("rtStopState").textContent = this.settings.useStop ? `PAPER · ${this.settings.stopPct.toFixed(1)}% below fill · stop-first intrabar assumption` : "Optional paper exit disabled";
      this.setBadge("rtStopBadge", this.settings.useStop ? { text: "ACTIVE", className: "" } : { text: "OFF", className: "off" });
    }

    renderReplay() {
      if (!this.artifact) return;
      this.replay = runReplay(this.artifact, this.settings); const summary = this.replay.summary;
      const put = (id, value, color) => { const node = document.getElementById(id); if (node) { node.textContent = value; if (color) node.style.color = color; } };
      put("rtDaily", signed(summary.dailyCompoundPct, 4, "%"), summary.dailyCompoundPct >= 0 ? "#047857" : "#b91c1c"); put("rtReturn", signed(summary.returnPct, 2, "%"), summary.returnPct >= 0 ? "#047857" : "#b91c1c"); put("rtPf", Number.isFinite(summary.profitFactor) ? summary.profitFactor.toFixed(2) : "∞", summary.profitFactor >= 1 ? "#047857" : "#b91c1c"); put("rtDrawdown", `−${summary.maxDrawdownPct.toFixed(2)}%`); put("rtSignals", String(summary.entrySignals)); put("rtTrades", String(summary.trades)); put("rtWinRate", summary.winRatePct === null ? "—" : `${summary.winRatePct.toFixed(1)}%`);
      this.renderConditionStates(); this.renderRsi(); this.renderMarkers(); this.renderEquity(); this.renderTrades();
    }

    renderRsi() {
      if (!this.dailyRsiSeries) return;
      const values = (tf, selectedPeriod) => this.artifact.bars.map((bar) => { const value = rsiValue(bar, tf, selectedPeriod); return value === null ? { time: Number(bar.time) } : { time: Number(bar.time), value }; });
      this.dailyRsiSeries.applyOptions({ title: `1d RSI(${this.settings.dailyPeriod})` }); this.hourlyRsiSeries.applyOptions({ title: `1h RSI(${this.settings.hourlyPeriod})` }); this.weeklyRsiSeries.applyOptions({ title: `1w RSI(${this.settings.weeklyPeriod})` });
      this.dailyRsiSeries.setData(values("1d", this.settings.dailyPeriod)); this.hourlyRsiSeries.setData(values("1h", this.settings.hourlyPeriod)); this.weeklyRsiSeries.setData(values("1w", this.settings.weeklyPeriod));
      this.entryLineSeries.setData(this.artifact.bars.map((bar) => ({ time: Number(bar.time), value: this.settings.dailyEntryMax }))); this.exitLineSeries.setData(this.artifact.bars.map((bar) => ({ time: Number(bar.time), value: this.settings.exitDailyMin })));
    }

    renderMarkers() {
      if (!this.priceSeries) return;
      const fills = new Map(this.replay.trades.map((trade) => [trade.signalIndex, trade]));
      const markers = this.replay.entrySignals.map((signal) => ({ time: Number(signal.time), position: "belowBar", shape: "arrowUp", color: fills.has(Number(signal.signal_index)) ? "#15803d" : "#86efac", text: fills.has(Number(signal.signal_index)) ? "FILL L" : "SIG L" }));
      this.replay.trades.forEach((trade) => markers.push({ time: trade.exitTime, position: "aboveBar", shape: "arrowDown", color: trade.netReturn >= 0 ? "#0f766e" : "#d97706", text: `${trade.reason.toUpperCase()} ${signed(trade.netReturn * 100, 2, "%")}` }));
      markers.sort((a, b) => Number(a.time) - Number(b.time)); this.priceSeries.setMarkers(markers);
    }

    renderEquity() {
      if (!this.equitySeries) return;
      const points = this.replay.equityPoints.length > 1 ? this.replay.equityPoints : [{ time: Number(this.artifact.bars[0].time), value: 100 }, { time: Number(this.artifact.bars.at(-1).time), value: 100 }];
      this.equitySeries.setData(points); this.equityChart.timeScale().fitContent();
    }

    renderTrades() {
      const body = document.getElementById("rtTradeRows"); if (!body) return;
      if (!this.replay.trades.length) { body.innerHTML = `<tr><td colspan="7" style="color:#92400e">No simulated fills. Independent condition matches: ${this.replay.summary.entrySignals}.</td></tr>`; return; }
      body.innerHTML = this.replay.trades.slice().reverse().map((trade) => `<tr><td>${kst(trade.entryTime)}</td><td style="color:#047857;font-weight:850">LONG</td><td>${trade.triggerRsi.toFixed(1)}</td><td>${kst(trade.exitTime)}</td><td>${esc(trade.reason)}</td><td style="color:${trade.netReturn >= 0 ? "#047857" : "#b91c1c"};font-weight:800">${signed(trade.netReturn * 100, 2, "%")}</td><td>${trade.equity.toFixed(4)}</td></tr>`).join("");
    }

    resize() {
      const apply = (chart, id, height) => { const host = document.getElementById(id); if (chart && host?.clientWidth) chart.applyOptions({ width: Math.max(320, host.clientWidth), height }); };
      apply(this.priceChart, "rtPriceChart", globalThis.innerWidth < 700 ? 340 : 420); apply(this.rsiChart, "rtRsiChart", 170); apply(this.equityChart, "rtEquityChart", 210);
    }

    onTabActivated() { this.mount(); this.resize(); if (!this.loaded && !this.loading) this.loadArtifact(); }
    onTabDeactivated() {}
  }

  const instance = new ReversalTransformerTab();
  instance.DEFAULT_SETTINGS = DEFAULT_SETTINGS;
  instance.normalizeSettings = normalizeSettings;
  instance.evaluateEntrySignals = evaluateEntrySignals;
  instance.runReplay = runReplay;
  return instance;
});
