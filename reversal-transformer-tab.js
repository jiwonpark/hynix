(function (root, factory) {
  const instance = factory();
  if (typeof module === "object" && module.exports) module.exports = instance;
  if (root) root.reversalTransformerTab = instance;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const STORAGE_KEY = "skhynix_multitimeframe_rsi_replay_v2";
  const ARTIFACT_URL = "reversal-transformer-holdout.json";
  const DEFAULT_SETTINGS = Object.freeze({
    useProbabilityGate: true,
    thresholdPct: 45,
    useTarget: true,
    targetAtr: 1.5,
    useStop: true,
    stopAtr: 1.0,
    useHorizon: true,
    horizonBars: 6,
    costBps: 20,
  });

  const finite = (value) => value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));
  const clamp = (value, low, high) => Math.min(high, Math.max(low, Number(value)));
  const signed = (value, digits = 2, suffix = "") => `${Number(value) >= 0 ? "+" : ""}${Number(value).toFixed(digits)}${suffix}`;
  const esc = (value) => String(value ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function normalizeSettings(raw) {
    const merged = { ...DEFAULT_SETTINGS, ...(raw || {}) };
    return {
      useProbabilityGate: merged.useProbabilityGate !== false,
      thresholdPct: clamp(merged.thresholdPct, 0, 100),
      useTarget: merged.useTarget !== false,
      targetAtr: clamp(merged.targetAtr, 0.1, 10),
      useStop: merged.useStop !== false,
      stopAtr: clamp(merged.stopAtr, 0.1, 10),
      useHorizon: merged.useHorizon !== false,
      horizonBars: Math.round(clamp(merged.horizonBars, 1, 24)),
      costBps: clamp(merged.costBps, 0, 500),
    };
  }

  function simpleMovingAverage(bars, period) {
    let rolling = 0;
    return bars.map((bar, index) => {
      rolling += Number(bar.close);
      if (index >= period) rolling -= Number(bars[index - period].close);
      return index >= period - 1 ? { time: Number(bar.time), value: rolling / period } : { time: Number(bar.time) };
    });
  }

  function runReplay(artifact, rawSettings) {
    const settings = normalizeSettings(rawSettings);
    const bars = Array.isArray(artifact?.bars) ? artifact.bars : [];
    const allSignals = Array.isArray(artifact?.entry_signals) ? artifact.entry_signals.slice() : [];
    allSignals.sort((left, right) => Number(left.signal_index) - Number(right.signal_index));
    const entrySignals = allSignals.filter((signal) => !settings.useProbabilityGate || Number(signal.probability) * 100 >= settings.thresholdPct);
    const trades = [];
    const equityPoints = bars.length ? [{ time: Number(bars[0].time), value: 100 }] : [];
    let equity = 1;
    let peak = 1;
    let maxDrawdown = 0;
    let nextSignalIndex = -1;
    let grossProfit = 0;
    let grossLoss = 0;
    const cost = settings.costBps / 10000;

    entrySignals.forEach((signal) => {
      const signalIndex = Number(signal.signal_index);
      if (signal.replay_eligible === false) return;
      if (signalIndex < nextSignalIndex) return;
      const entryIndex = signalIndex + 1;
      if (!bars[entryIndex]) return;
      const side = Number(signal.side) >= 0 ? 1 : -1;
      const entryPrice = Number(bars[entryIndex].open);
      const atr = Number(signal.atr);
      if (!(entryPrice > 0) || !(atr > 0)) return;
      const target = entryPrice + side * settings.targetAtr * atr;
      const stop = entryPrice - side * settings.stopAtr * atr;
      const lastIndex = settings.useHorizon
        ? Math.min(bars.length - 1, entryIndex + settings.horizonBars - 1)
        : bars.length - 1;
      let exitIndex = lastIndex;
      let exitPrice = Number(bars[lastIndex].close);
      let reason = settings.useHorizon ? "horizon" : "data_end";
      for (let index = entryIndex; index <= lastIndex; index += 1) {
        const high = Number(bars[index].high);
        const low = Number(bars[index].low);
        const targetHit = settings.useTarget && (side > 0 ? high >= target : low <= target);
        const stopHit = settings.useStop && (side > 0 ? low <= stop : high >= stop);
        if (stopHit) {
          exitIndex = index;
          exitPrice = stop;
          reason = "stop";
          break;
        }
        if (targetHit) {
          exitIndex = index;
          exitPrice = target;
          reason = "target";
          break;
        }
      }

      const startingEquity = equity;
      for (let index = entryIndex; index <= exitIndex; index += 1) {
        const adversePrice = Number(side > 0 ? bars[index].low : bars[index].high);
        const adverseReturn = side * (adversePrice / entryPrice - 1) - cost;
        const adverseEquity = Math.max(0, startingEquity * (1 + adverseReturn));
        if (peak > 0) maxDrawdown = Math.max(maxDrawdown, (peak - adverseEquity) / peak);
      }
      const netReturn = side * (exitPrice / entryPrice - 1) - cost;
      equity = Math.max(0, startingEquity * (1 + netReturn));
      const dollarPnl = equity - startingEquity;
      if (dollarPnl > 0) grossProfit += dollarPnl;
      if (dollarPnl < 0) grossLoss += -dollarPnl;
      peak = Math.max(peak, equity);
      if (peak > 0) maxDrawdown = Math.max(maxDrawdown, (peak - equity) / peak);
      const trade = {
        signalIndex,
        signalTime: Number(bars[signalIndex]?.time ?? signal.time),
        entryIndex,
        exitIndex,
        entryTime: Number(bars[entryIndex].time),
        exitTime: Number(bars[exitIndex].time),
        side,
        probability: Number(signal.probability),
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

    const firstSignalTime = allSignals.length ? Number(allSignals[0].time) : Number(bars[0]?.time || 0);
    const lastSignalTime = allSignals.length ? Number(allSignals.at(-1).time) : Number(bars.at(-1)?.time || firstSignalTime + 86400);
    const days = Math.max(1, (lastSignalTime - firstSignalTime) / 86400);
    const dailyCompound = equity > 0 ? (equity ** (1 / days) - 1) * 100 : -100;
    return {
      settings,
      entrySignals,
      trades,
      equityPoints,
      summary: {
        entrySignals: entrySignals.length,
        replayUnmatured: entrySignals.filter((signal) => signal.replay_eligible === false).length,
        trades: trades.length,
        wins: trades.filter((trade) => trade.netReturn > 0).length,
        winRatePct: trades.length ? trades.filter((trade) => trade.netReturn > 0).length / trades.length * 100 : null,
        returnPct: (equity - 1) * 100,
        dailyCompoundPct: dailyCompound,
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

  class ReversalTransformerTab {
    constructor() {
      this.mounted = false;
      this.loaded = false;
      this.loading = false;
      this.active = false;
      this.artifact = null;
      this.replay = null;
      this.errors = {};
      this.settings = this.loadSettings();
      this.charts = [];
      this.rangeSyncing = false;
      this.resizeHandler = () => this.resize();
    }

    loadSettings() {
      try {
        return normalizeSettings(JSON.parse(globalThis.localStorage?.getItem(STORAGE_KEY) || "{}"));
      } catch (_) {
        return normalizeSettings();
      }
    }

    saveSettings() {
      try { globalThis.localStorage?.setItem(STORAGE_KEY, JSON.stringify(this.settings)); } catch (_) {}
    }

    mount(containerId = "tabContentReversalTransformer") {
      if (this.mounted || typeof document === "undefined") return;
      const host = document.getElementById(containerId);
      if (!host) return;
      this.mounted = true;
      host.innerHTML = `
        <style>
          #tabContentReversalTransformer { --rt-gap:var(--terminal-space-min,6px); color:#0f172a; }
          #tabContentReversalTransformer .rtPanel { background:#fff;border:1px solid #dbe2e7;border-radius:10px;padding:12px;box-shadow:0 1px 3px rgba(15,23,42,.05);min-width:0; }
          #tabContentReversalTransformer .rtHeader { display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap; }
          #tabContentReversalTransformer .rtTitle { margin:0;font-size:18px;letter-spacing:-.02em; }
          #tabContentReversalTransformer .rtSub { color:#64748b;font-size:11px;line-height:1.5;margin-top:4px; }
          #tabContentReversalTransformer .rtBadge { border-radius:999px;padding:5px 9px;background:#fef2f2;color:#b91c1c;border:1px solid #fecaca;font-size:9px;font-weight:900;letter-spacing:.05em; }
          #tabContentReversalTransformer .rtWarning { margin-top:8px;padding:8px 10px;border-radius:7px;background:#fffbeb;border:1px solid #fde68a;color:#92400e;font-size:10.5px;font-weight:700;line-height:1.45; }
          #tabContentReversalTransformer .rtControls { display:flex;gap:var(--rt-gap);align-items:end;flex-wrap:wrap;margin-top:10px; }
          #tabContentReversalTransformer .rtField { display:flex;flex-direction:column;gap:3px;min-width:92px; }
          #tabContentReversalTransformer .rtField label { color:#64748b;font-size:9px;font-weight:900;text-transform:uppercase;letter-spacing:.04em;display:flex;gap:4px;align-items:center; }
          #tabContentReversalTransformer input[type=number] { height:30px;border:1px solid #cbd5e1;border-radius:5px;padding:0 7px;font-size:11px;font-weight:750;max-width:100px; }
          #tabContentReversalTransformer input[type=checkbox] { width:14px;height:14px;min-width:14px;margin:0;accent-color:#7c3aed; }
          #tabContentReversalTransformer .rtBtn { width:auto;height:30px;border:1px solid #cbd5e1;border-radius:6px;background:#fff;color:#334155;font-size:10px;font-weight:850;padding:0 10px;cursor:pointer; }
          #tabContentReversalTransformer .rtKpis { display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:var(--rt-gap);margin-top:var(--rt-gap); }
          #tabContentReversalTransformer .rtKpi { border:1px solid #e2e8f0;border-radius:7px;background:#f8fafc;padding:8px;min-width:0; }
          #tabContentReversalTransformer .rtKpi span { color:#64748b;font-size:8.5px;font-weight:900;text-transform:uppercase;display:block; }
          #tabContentReversalTransformer .rtKpi strong { display:block;margin-top:2px;font-size:15px;font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis; }
          #tabContentReversalTransformer .rtGrid { display:grid;grid-template-columns:minmax(0,1.72fr) minmax(300px,.82fr);gap:var(--rt-gap);margin-top:var(--rt-gap); }
          #tabContentReversalTransformer .rtChartTitle { display:flex;justify-content:space-between;gap:8px;align-items:center;margin-bottom:6px; }
          #tabContentReversalTransformer .rtChartTitle strong { font-size:12px; }
          #tabContentReversalTransformer .rtChartTitle span { color:#64748b;font-size:9.5px; }
          #rtPriceChart { height:430px; }
          #rtProbabilityChart { height:150px;margin-top:6px; }
          #rtEquityChart { height:210px; }
          #tabContentReversalTransformer .rtModelPanel { margin-top:var(--rt-gap);border-top:3px solid #7c3aed;padding-top:10px; }
          #tabContentReversalTransformer .rtModelHeading { display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap; }
          #tabContentReversalTransformer .rtModelHeading h3 { margin:0;font-size:15px;letter-spacing:-.015em; }
          #tabContentReversalTransformer .rtModelFacts { display:flex;gap:5px;flex-wrap:wrap;justify-content:flex-end; }
          #tabContentReversalTransformer .rtModelFact { border:1px solid #ddd6fe;background:#f5f3ff;color:#5b21b6;border-radius:999px;padding:4px 8px;font-size:8.5px;font-weight:900;letter-spacing:.025em;white-space:nowrap; }
          #tabContentReversalTransformer .rtArchitectureScroll { overflow-x:auto;margin-top:9px;padding-bottom:2px; }
          #tabContentReversalTransformer .rtArchitecture { display:grid;grid-template-columns:minmax(260px,1.25fr) 22px minmax(230px,1fr) 22px minmax(210px,.9fr) 22px minmax(230px,1fr);gap:5px;align-items:stretch;min-width:1080px; }
          #tabContentReversalTransformer .rtStage { position:relative;border:1px solid #cbd5e1;border-radius:9px;padding:10px;background:#f8fafc;min-width:0; }
          #tabContentReversalTransformer .rtStageHead { display:flex;align-items:center;gap:6px;margin-bottom:6px; }
          #tabContentReversalTransformer .rtStageNo { width:19px;height:19px;border-radius:50%;display:grid;place-items:center;background:#7c3aed;color:#fff;font-size:9px;font-weight:950;flex:0 0 auto; }
          #tabContentReversalTransformer .rtStageHead strong { font-size:11px; }
          #tabContentReversalTransformer .rtTensor { display:inline-flex;border-radius:5px;background:#0f172a;color:#e2e8f0;padding:4px 6px;font:800 9px/1.2 ui-monospace,SFMono-Regular,Menlo,monospace; }
          #tabContentReversalTransformer .rtStage p { color:#64748b;font-size:9px;line-height:1.45;margin:6px 0 0; }
          #tabContentReversalTransformer .rtArrow { display:grid;place-items:center;color:#7c3aed;font-size:18px;font-weight:900; }
          #tabContentReversalTransformer .rtEncoder { background:#faf5ff;border-color:#c4b5fd; }
          #tabContentReversalTransformer .rtEncoderGrid { display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) 112px;gap:6px;align-items:stretch; }
          #tabContentReversalTransformer .rtEncoderPath { border:1px solid #ddd6fe;border-radius:7px;background:#fff;padding:7px; }
          #tabContentReversalTransformer .rtEncoderPath b { display:block;font-size:9px;color:#5b21b6;margin-bottom:5px; }
          #tabContentReversalTransformer .rtLayer { border-radius:5px;background:#f1f5f9;border:1px solid #e2e8f0;padding:4px 5px;margin-top:4px;font-size:8.5px;font-weight:800;text-align:center;line-height:1.3; }
          #tabContentReversalTransformer .rtResidual { color:#7c3aed;background:#f5f3ff;border-color:#ddd6fe; }
          #tabContentReversalTransformer .rtMaskWrap { border:1px solid #ddd6fe;border-radius:7px;background:#fff;padding:6px; }
          #tabContentReversalTransformer .rtMaskTitle { font-size:8px;font-weight:900;color:#5b21b6;margin-bottom:4px;text-align:center; }
          #tabContentReversalTransformer .rtMask { display:grid;grid-template-columns:repeat(8,1fr);gap:1px; }
          #tabContentReversalTransformer .rtMaskCell { aspect-ratio:1;display:grid;place-items:center;border-radius:2px;font-size:6px;font-weight:900; }
          #tabContentReversalTransformer .rtMaskCell.allowed { background:#dcfce7;color:#047857; }
          #tabContentReversalTransformer .rtMaskCell.blocked { background:#fee2e2;color:#b91c1c; }
          #tabContentReversalTransformer .rtMaskLegend { display:flex;justify-content:center;gap:5px;color:#64748b;font-size:6.5px;margin-top:4px; }
          #tabContentReversalTransformer .rtFeatureGroups { display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:5px;margin-top:7px; }
          #tabContentReversalTransformer .rtFeatureGroup { border:1px solid #e2e8f0;border-radius:7px;padding:6px;background:#fff;min-width:0; }
          #tabContentReversalTransformer .rtFeatureGroup strong { display:block;color:#475569;font-size:8px;text-transform:uppercase;letter-spacing:.04em;margin-bottom:4px; }
          #tabContentReversalTransformer .rtFeatureGroup code { display:block;color:#334155;font-size:7.5px;line-height:1.45;overflow-wrap:anywhere; }
          #tabContentReversalTransformer .rtConditions { margin-top:8px; }
          #tabContentReversalTransformer .rtCond { display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px;padding:7px 0;border-bottom:1px solid #eef2f7;align-items:center;font-size:10.5px; }
          #tabContentReversalTransformer .rtCond:last-child { border-bottom:0; }
          #tabContentReversalTransformer .rtCond small { display:block;color:#64748b;margin-top:2px;line-height:1.35; }
          #tabContentReversalTransformer .rtState { border-radius:999px;padding:3px 7px;font-size:8.5px;font-weight:900;background:#dcfce7;color:#047857;white-space:nowrap; }
          #tabContentReversalTransformer .rtState.wait { background:#fef3c7;color:#92400e; }
          #tabContentReversalTransformer .rtState.meta { background:#ede9fe;color:#6d28d9; }
          #tabContentReversalTransformer table { width:100%;border-collapse:collapse;font-size:10px;font-variant-numeric:tabular-nums; }
          #tabContentReversalTransformer th { text-align:left;color:#64748b;font-size:8.5px;text-transform:uppercase;padding:7px;border-bottom:1px solid #cbd5e1;white-space:nowrap; }
          #tabContentReversalTransformer td { padding:7px;border-bottom:1px solid #eef2f7;white-space:nowrap; }
          #tabContentReversalTransformer .rtTableWrap { overflow:auto;max-height:330px;border:1px solid #e2e8f0;border-radius:7px;margin-top:7px; }
          #tabContentReversalTransformer .rtSource { color:#64748b;font-size:9px;line-height:1.45;margin-top:8px; }
          #tabContentReversalTransformer .rtError { padding:10px;border:1px solid #fecaca;background:#fef2f2;color:#b91c1c;border-radius:7px;font-size:11px;font-weight:750; }
          @media(max-width:1100px){#tabContentReversalTransformer .rtGrid{display:block}#tabContentReversalTransformer .rtGrid>*+*{margin-top:var(--rt-gap)}#tabContentReversalTransformer .rtKpis{grid-template-columns:repeat(3,minmax(0,1fr))}#tabContentReversalTransformer .rtFeatureGroups{grid-template-columns:repeat(3,minmax(0,1fr))}}
          @media(max-width:700px){#tabContentReversalTransformer .rtKpis{grid-template-columns:repeat(2,minmax(0,1fr))}#tabContentReversalTransformer .rtFeatureGroups{grid-template-columns:repeat(2,minmax(0,1fr))}#rtPriceChart{height:340px}}
        </style>
        <section class="rtPanel">
          <div class="rtHeader">
            <div><h2 class="rtTitle">Multi-Timeframe RSI Reversal Model</h2><div class="rtSub">ETHUSDT · RSI-only inputs from completed 5m / 1h / 1d / 1w candles · exploratory six-month replay</div></div>
            <span class="rtBadge">RESEARCH ONLY · NOT LIVE ELIGIBLE</span>
          </div>
          <div class="rtWarning" id="rtWarning">This expanded RSI-only experiment remains research-only. Frozen walk-forward and replay evidence will appear after the artifact loads.</div>
          <div class="rtControls">
            <div class="rtField"><label><input id="rtUseProbability" type="checkbox"> Probability gate</label><input id="rtThreshold" type="number" min="0" max="100" step="1"></div>
            <div class="rtField"><label><input id="rtUseTarget" type="checkbox"> Target exit</label><input id="rtTargetAtr" type="number" min="0.1" max="10" step="0.1"></div>
            <div class="rtField"><label><input id="rtUseStop" type="checkbox"> Stop exit</label><input id="rtStopAtr" type="number" min="0.1" max="10" step="0.1"></div>
            <div class="rtField"><label><input id="rtUseHorizon" type="checkbox"> Max hold bars</label><input id="rtHorizon" type="number" min="1" max="24" step="1"></div>
            <div class="rtField"><label for="rtCost">Round-trip cost bp</label><input id="rtCost" type="number" min="0" max="500" step="1"></div>
            <button id="rtReset" class="rtBtn" type="button">Reset audited replay</button>
            <button id="rtRetry" class="rtBtn" type="button" style="display:none">Retry data</button>
          </div>
          <div id="rtError" style="display:none;margin-top:8px"></div>
          <div class="rtKpis">
            <div class="rtKpi"><span>Daily compound</span><strong id="rtDaily">—</strong></div>
            <div class="rtKpi"><span>Net return</span><strong id="rtReturn">—</strong></div>
            <div class="rtKpi"><span>Profit factor</span><strong id="rtPf">—</strong></div>
            <div class="rtKpi"><span>Max drawdown</span><strong id="rtDrawdown">—</strong></div>
            <div class="rtKpi"><span>Entry signals</span><strong id="rtSignals">—</strong></div>
            <div class="rtKpi"><span>Simulated fills</span><strong id="rtTrades">—</strong></div>
            <div class="rtKpi"><span>Win rate</span><strong id="rtWinRate">—</strong></div>
          </div>
        </section>
        <section class="rtPanel rtModelPanel" aria-labelledby="rtModelStructureTitle">
          <div class="rtModelHeading">
            <div>
              <h3 id="rtModelStructureTitle">Actual model structure</h3>
              <div class="rtSub">The exact deterministic forward pass. Every branch uses only source candles whose close time is no later than the completed 4h decision candle.</div>
            </div>
            <div class="rtModelFacts"><span class="rtModelFact" id="rtSeed">DETERMINISTIC</span><span class="rtModelFact" id="rtParameterCount">609 TRAINABLE PARAMETERS</span><span class="rtModelFact">L2-REGULARIZED LOGISTIC</span><span class="rtModelFact">COMPLETED CANDLES ONLY</span></div>
          </div>
          <div class="rtArchitectureScroll">
            <div class="rtArchitecture">
              <div class="rtStage">
                <div class="rtStageHead"><span class="rtStageNo">1</span><strong>Four completed RSI histories</strong></div>
                <span class="rtTensor" id="rtFastTensor">5m [B,24,8] · 1h [B,24,8]</span>
                <div class="rtLayer" id="rtSlowTensor">1d [B,16,8] · 1w [B,12,8]</div>
                <p id="rtInputDescription">Each token contains Wilder RSI(2/3/5/7/9/14/21/28), oldest to newest: 608 bounded values in total.</p>
              </div>
              <div class="rtArrow" aria-hidden="true">&#8594;</div>
              <div class="rtStage">
                <div class="rtStageHead"><span class="rtStageNo">2</span><strong>Direction alignment</strong></div>
                <span class="rtTensor">SHORT: RSI</span>
                <div class="rtLayer">LONG: 100 − RSI</div>
                <div class="rtLayer">Normalize: (aligned − 50) / 50</div>
                <p>Both directions are evaluated independently. High values always mean RSI is stretched against the proposed reversal side.</p>
              </div>
              <div class="rtArrow" aria-hidden="true">&#8594;</div>
              <div class="rtStage rtEncoder">
                <div class="rtStageHead"><span class="rtStageNo">3</span><strong>Deterministic classifier</strong></div>
                <span class="rtTensor" id="rtFlatTensor">Flatten / concatenate [B,608]</span>
                <div class="rtLayer" id="rtLinearLayer">Linear 608 &#8594; 1 logit</div>
                <div class="rtLayer" id="rtRegularizationLayer">609 parameters · L2 penalty 5e−4</div>
                <div class="rtLayer">Full-batch L-BFGS from zero</div>
                <p>No Transformer, hidden layer, random initialization, dropout, MA, MACD, price return, volume, or volatility input.</p>
              </div>
              <div class="rtArrow" aria-hidden="true">&#8594;</div>
              <div class="rtStage">
                <div class="rtStageHead"><span class="rtStageNo">4</span><strong>One signal per 4h candle</strong></div>
                <div class="rtLayer">Sigmoid &#8594; P(target before stop)</div>
                <div class="rtLayer">Evaluate LONG and SHORT</div>
                <div class="rtLayer">Keep the higher probability side</div>
                <div class="rtLayer rtResidual">Apply adjustable replay gate</div>
              </div>
            </div>
          </div>
          <div class="rtFeatureGroups" id="rtFeatureGroups" aria-label="Multi-timeframe RSI input histories">
            <div class="rtFeatureGroup"><strong>5m · past 24 values</strong><code>RSI(2) · RSI(3) · RSI(5) · RSI(7) · RSI(9) · RSI(14) · RSI(21) · RSI(28)</code><code>window: 2 hours</code></div>
            <div class="rtFeatureGroup"><strong>1h · past 24 values</strong><code>RSI(2) · RSI(3) · RSI(5) · RSI(7) · RSI(9) · RSI(14) · RSI(21) · RSI(28)</code><code>window: 24 hours</code></div>
            <div class="rtFeatureGroup"><strong>1d · past 16 values</strong><code>RSI(2) · RSI(3) · RSI(5) · RSI(7) · RSI(9) · RSI(14) · RSI(21) · RSI(28)</code><code>window: 16 days</code></div>
            <div class="rtFeatureGroup"><strong>1w · past 12 values</strong><code>RSI(2) · RSI(3) · RSI(5) · RSI(7) · RSI(9) · RSI(14) · RSI(21) · RSI(28)</code><code>window: 12 weeks</code></div>
          </div>
        </section>
        <div class="rtGrid">
          <section class="rtPanel">
            <div class="rtChartTitle"><strong>Reserved ETH price · MA20 / MA50 · independent signal markers</strong><span id="rtPriceSource">Loading frozen candles…</span></div>
            <div id="rtPriceChart"></div>
            <div class="rtChartTitle" style="margin-top:7px"><strong>Predicted reversal probability</strong><span>Bars change color when the real probability gate passes</span></div>
            <div id="rtProbabilityChart"></div>
          </section>
          <aside>
            <section class="rtPanel">
              <div class="rtChartTitle"><strong>Replay conditions</strong><span>Architecture above is fixed metadata</span></div>
              <div class="rtConditions">
                <div class="rtCond"><div><strong>Frozen RSI input definition</strong><small id="rtTrendMeta">RSI(2/3/5/7/9/14/21/28) · completed 5m / 1h / 1d / 1w histories</small></div><span class="rtState meta">MODEL METADATA</span></div>
                <div class="rtCond"><div><strong>Entry probability gate</strong><small id="rtProbabilityState">Waiting for artifact</small></div><span id="rtProbabilityBadge" class="rtState wait">WAITING</span></div>
                <div class="rtCond"><div><strong>Next-open fill</strong><small>Signals are emitted at completed-candle close; fills use the following 4h open.</small></div><span class="rtState">MODELED</span></div>
                <div class="rtCond"><div><strong>Exit path</strong><small id="rtExitState">Target / stop / horizon</small></div><span class="rtState">ACTIVE</span></div>
              </div>
              <div class="rtSource" id="rtSource">Source metadata will appear after loading.</div>
            </section>
            <section class="rtPanel" style="margin-top:var(--rt-gap)">
              <div class="rtChartTitle"><strong>Compounded equity · initial 100</strong><span>1× · after modeled costs</span></div>
              <div id="rtEquityChart"></div>
            </section>
          </aside>
        </div>
        <div class="rtGrid">
          <section class="rtPanel">
            <div class="rtChartTitle"><strong>Walk-forward development folds</strong><span>Seven chronological half-year tests · frozen before exploratory replay</span></div>
            <div class="rtTableWrap" style="max-height:none"><table><thead><tr><th>Fold</th><th>Return</th><th>Result</th></tr></thead><tbody id="rtFoldRows"><tr><td colspan="3">Loading…</td></tr></tbody></table></div>
          </section>
          <section class="rtPanel">
            <div class="rtChartTitle"><strong>Simulated historical trades</strong><span>Fills are distinct from independent entry signals</span></div>
            <div class="rtTableWrap"><table><thead><tr><th>Entry KST</th><th>Side</th><th>Probability</th><th>Exit KST</th><th>Reason</th><th>Net</th><th>Equity</th></tr></thead><tbody id="rtTradeRows"><tr><td colspan="7">Loading…</td></tr></tbody></table></div>
          </section>
        </div>`;
      this.populateControls();
      this.bindControls();
      globalThis.addEventListener?.("resize", this.resizeHandler);
    }

    populateControls() {
      const set = (id, value) => { const node = document.getElementById(id); if (node) node.value = value; };
      const check = (id, value) => { const node = document.getElementById(id); if (node) node.checked = Boolean(value); };
      check("rtUseProbability", this.settings.useProbabilityGate);
      set("rtThreshold", this.settings.thresholdPct);
      check("rtUseTarget", this.settings.useTarget);
      set("rtTargetAtr", this.settings.targetAtr);
      check("rtUseStop", this.settings.useStop);
      set("rtStopAtr", this.settings.stopAtr);
      check("rtUseHorizon", this.settings.useHorizon);
      set("rtHorizon", this.settings.horizonBars);
      set("rtCost", this.settings.costBps);
      const disable = (id, disabled) => { const node = document.getElementById(id); if (node) node.disabled = disabled; };
      disable("rtThreshold", !this.settings.useProbabilityGate);
      disable("rtTargetAtr", !this.settings.useTarget);
      disable("rtStopAtr", !this.settings.useStop);
      disable("rtHorizon", !this.settings.useHorizon);
    }

    readControls() {
      const val = (id, fallback) => Number(document.getElementById(id)?.value ?? fallback);
      const checked = (id, fallback) => document.getElementById(id)?.checked ?? fallback;
      return normalizeSettings({
        useProbabilityGate: checked("rtUseProbability", true),
        thresholdPct: val("rtThreshold", 40),
        useTarget: checked("rtUseTarget", true),
        targetAtr: val("rtTargetAtr", 1.5),
        useStop: checked("rtUseStop", true),
        stopAtr: val("rtStopAtr", 1),
        useHorizon: checked("rtUseHorizon", true),
        horizonBars: val("rtHorizon", 6),
        costBps: val("rtCost", 20),
      });
    }

    bindControls() {
      ["rtUseProbability", "rtThreshold", "rtUseTarget", "rtTargetAtr", "rtUseStop", "rtStopAtr", "rtUseHorizon", "rtHorizon", "rtCost"].forEach((id) => {
        const control = document.getElementById(id);
        control?.addEventListener(control.type === "checkbox" ? "change" : "input", () => {
          this.settings = this.readControls();
          this.populateControls();
          this.saveSettings();
          this.renderReplay();
        });
      });
      document.getElementById("rtReset")?.addEventListener("click", () => {
        const defaults = this.artifact?.backtest_defaults || DEFAULT_SETTINGS;
        this.settings = normalizeSettings({
          useProbabilityGate: true,
          thresholdPct: Number(defaults.threshold || 0.40) * 100,
          useTarget: true,
          targetAtr: defaults.target_atr,
          useStop: true,
          stopAtr: defaults.stop_atr,
          useHorizon: true,
          horizonBars: defaults.horizon_bars,
          costBps: defaults.cost_bps,
        });
        this.populateControls();
        this.saveSettings();
        this.renderReplay();
      });
      document.getElementById("rtRetry")?.addEventListener("click", () => this.loadArtifact(true));
    }

    renderFoldTable() {
      const body = document.getElementById("rtFoldRows");
      if (!body || !this.artifact) return;
      const returns = this.artifact.development_performance?.fold_returns_pct || [];
      body.innerHTML = returns.length ? returns.map((value, index) => `<tr><td>DEV-${index + 1}</td><td style="color:${Number(value) > 0 ? "#047857" : "#b91c1c"};font-weight:800">${signed(value, 2, "%")}</td><td><span class="rtState ${Number(value) > 0 ? "" : "wait"}">${Number(value) > 0 ? "POSITIVE" : "FAILED"}</span></td></tr>`).join("") : `<tr><td colspan="3">No fold data in artifact.</td></tr>`;
    }

    async loadArtifact(force = false) {
      if (this.loading || (this.loaded && !force)) return;
      this.loading = true;
      this.errors = {};
      this.showError("");
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 20000);
      try {
        const response = await fetch(`${ARTIFACT_URL}?v=${force ? Date.now() : "20261130-rsi-v1"}`, { cache: "no-store", signal: controller.signal });
        if (!response.ok) throw new Error(`Research artifact HTTP ${response.status}`);
        const artifact = await response.json();
        if (!Array.isArray(artifact.bars) || !artifact.bars.length || !Array.isArray(artifact.entry_signals)) throw new Error("Research artifact is incomplete");
        this.artifact = artifact;
        this.loaded = true;
        this.settings = normalizeSettings({
          ...this.settings,
          thresholdPct: finite(this.settings.thresholdPct) ? this.settings.thresholdPct : Number(artifact.selected_threshold) * 100,
        });
        this.populateControls();
        this.initCharts();
        this.renderStaticSeries();
        this.renderFoldTable();
        this.renderReplay();
        globalThis.updateMainTabLoading?.("reversaltransformer");
      } catch (error) {
        this.errors.artifact = error?.name === "AbortError" ? "Research artifact timed out after 20 seconds." : String(error?.message || error);
        this.showError(this.errors.artifact);
        globalThis.updateMainTabLoading?.("reversaltransformer");
      } finally {
        clearTimeout(timer);
        this.loading = false;
      }
    }

    showError(message) {
      const node = document.getElementById("rtError");
      const retry = document.getElementById("rtRetry");
      if (node) {
        node.style.display = message ? "block" : "none";
        node.className = message ? "rtError" : "";
        node.textContent = message || "";
      }
      if (retry) retry.style.display = message ? "inline-flex" : "none";
    }

    chartOptions(host, height) {
      return {
        width: Math.max(320, host.clientWidth), height,
        layout: { background: { type: "solid", color: "#ffffff" }, textColor: "#475569", fontSize: 10 },
        grid: { vertLines: { color: "#f1f5f9" }, horzLines: { color: "#f1f5f9" } },
        rightPriceScale: { borderColor: "#e2e8f0" },
        timeScale: { borderColor: "#e2e8f0", timeVisible: true, secondsVisible: false, rightOffset: 4 },
        crosshair: { mode: 1 },
        localization: { timeFormatter: (time) => kst(time) },
      };
    }

    initCharts() {
      if (this.priceChart || !globalThis.LightweightCharts) return;
      const priceHost = document.getElementById("rtPriceChart");
      const probabilityHost = document.getElementById("rtProbabilityChart");
      const equityHost = document.getElementById("rtEquityChart");
      if (!priceHost || !probabilityHost || !equityHost) return;
      this.priceChart = LightweightCharts.createChart(priceHost, this.chartOptions(priceHost, 430));
      this.priceSeries = this.priceChart.addCandlestickSeries({ upColor: "#16a34a", downColor: "#dc2626", borderVisible: false, wickUpColor: "#16a34a", wickDownColor: "#dc2626" });
      this.ma20Series = this.priceChart.addLineSeries({ color: "#0284c7", lineWidth: 2, title: "MA20", priceLineVisible: false });
      this.ma50Series = this.priceChart.addLineSeries({ color: "#7c3aed", lineWidth: 2, title: "MA50", priceLineVisible: false });
      this.probabilityChart = LightweightCharts.createChart(probabilityHost, this.chartOptions(probabilityHost, 150));
      this.probabilitySeries = this.probabilityChart.addHistogramSeries({ priceFormat: { type: "price", precision: 1, minMove: 0.1 }, priceLineVisible: false, base: 0 });
      this.thresholdSeries = this.probabilityChart.addLineSeries({ color: "#f59e0b", lineWidth: 2, lineStyle: 2, priceLineVisible: false, lastValueVisible: true, title: "Gate" });
      this.probabilityChart.priceScale("right").applyOptions({ autoScale: true, scaleMargins: { top: 0.08, bottom: 0.08 } });
      this.equityChart = LightweightCharts.createChart(equityHost, this.chartOptions(equityHost, 210));
      this.equitySeries = this.equityChart.addLineSeries({ color: "#0f766e", lineWidth: 2, title: "Equity", priceLineVisible: false });
      this.charts = [this.priceChart, this.probabilityChart];
      this.charts.forEach((chart) => chart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
        if (!range || this.rangeSyncing) return;
        this.rangeSyncing = true;
        this.charts.forEach((other) => { if (other !== chart) other.timeScale().setVisibleLogicalRange(range); });
        this.rangeSyncing = false;
      }));
    }

    renderStaticSeries() {
      if (!this.artifact || !this.priceSeries) return;
      const bars = this.artifact.bars.map((bar) => ({ time: Number(bar.time), open: Number(bar.open), high: Number(bar.high), low: Number(bar.low), close: Number(bar.close) }));
      this.priceSeries.setData(bars);
      this.ma20Series.setData(simpleMovingAverage(bars, 20));
      this.ma50Series.setData(simpleMovingAverage(bars, 50));
      const visible = Math.min(220, bars.length);
      this.priceChart.timeScale().setVisibleLogicalRange({ from: bars.length - visible, to: bars.length + 4 });
      const model = this.artifact.model || {};
      const label = this.artifact.training_label || {};
      const source = this.artifact.source || {};
      const development = this.artifact.development_performance?.total || {};
      const reported = this.artifact.reported_performance || {};
      document.getElementById("rtSeed").textContent = "DETERMINISTIC L-BFGS";
      const parameters = Number(model.trainable_parameters_per_member || 0);
      const inputValues = Number(model.input_values || 0);
      const periodList = Array.isArray(model.rsi_periods) ? model.rsi_periods : [];
      const periodCount = periodList.length;
      const periods = periodList.join("/");
      const histories = model.history_values || {};
      document.getElementById("rtParameterCount").textContent = `${parameters.toLocaleString()} TRAINABLE PARAMETERS`;
      document.getElementById("rtTrendMeta").textContent = `RSI(${periods}) · histories 5m:${histories["5m"]} / 1h:${histories["1h"]} / 1d:${histories["1d"]} / 1w:${histories["1w"]}`;
      document.getElementById("rtFastTensor").textContent = `5m [B,${histories["5m"]},${periodCount}] · 1h [B,${histories["1h"]},${periodCount}]`;
      document.getElementById("rtSlowTensor").textContent = `1d [B,${histories["1d"]},${periodCount}] · 1w [B,${histories["1w"]},${periodCount}]`;
      document.getElementById("rtInputDescription").textContent = `Each token contains Wilder RSI(${periods}), oldest to newest: ${inputValues.toLocaleString()} bounded values in total.`;
      document.getElementById("rtFlatTensor").textContent = `Flatten / concatenate [B,${inputValues}]`;
      document.getElementById("rtLinearLayer").textContent = `Linear ${inputValues} → 1 logit`;
      document.getElementById("rtRegularizationLayer").textContent = `${parameters.toLocaleString()} parameters · L2 penalty 5e−4`;
      const windows = { "5m": "2 hours", "1h": "24 hours", "1d": "16 days", "1w": "12 weeks" };
      document.getElementById("rtFeatureGroups").innerHTML = (model.timeframes || []).map((timeframe) => `
        <div class="rtFeatureGroup"><strong>${esc(timeframe)} · past ${Number(histories[timeframe] || 0)} values</strong><code>${periodList.map((period) => `RSI(${esc(period)})`).join(" · ")}</code><code>window: ${esc(windows[timeframe] || "model-defined")}</code></div>
      `).join("");
      if (finite(development.return_pct) && finite(reported.return_pct)) {
        document.getElementById("rtWarning").textContent = `The expanded ${periodCount}-period RSI experiment still failed its promotion gate: development lost ${Math.abs(Number(development.return_pct)).toFixed(2)}% and the exploratory six-month replay lost ${Math.abs(Number(reported.return_pct)).toFixed(2)}% at the frozen ${(Number(this.artifact.selected_threshold) * 100).toFixed(0)}% gate after ${Number(this.artifact.backtest_defaults?.cost_bps || 0).toFixed(0)} bp modeled cost. It is visible for diagnosis, not live trading or leverage. Changing exits stress-tests replay execution; model probabilities remain frozen.`;
      }
      document.getElementById("rtPriceSource").textContent = `${bars.length.toLocaleString()} frozen completed bars · ${kst(source.holdout_start_time)} → ${kst(source.holdout_end_time)} KST`;
      const sourceTimes = Object.entries(source.timeframes || {}).map(([timeframe, row]) => `${timeframe} ${Number(row.bars).toLocaleString()} bars, latest ${kst(row.last_completed_close_time)} KST`).join(" · ");
      document.getElementById("rtSource").textContent = `Source: ${this.artifact.venue}; exploratory holdout after model iteration. Decision candle latest ${kst(source.last_completed_close_time)} KST. ${sourceTimes}. Artifact ${this.artifact.generated_at}. ATR is label/replay risk only, never a model input.`;
    }

    renderReplay() {
      if (!this.artifact) return;
      this.replay = runReplay(this.artifact, this.settings);
      const { summary } = this.replay;
      const put = (id, value, color) => { const node = document.getElementById(id); if (node) { node.textContent = value; if (color) node.style.color = color; } };
      const performanceColor = summary.returnPct > 0 ? "#047857" : summary.returnPct < 0 ? "#b91c1c" : "#64748b";
      put("rtDaily", signed(summary.dailyCompoundPct, 4, "%"), summary.dailyCompoundPct > 0 ? "#047857" : summary.dailyCompoundPct < 0 ? "#b91c1c" : "#64748b");
      put("rtReturn", signed(summary.returnPct, 2, "%"), performanceColor);
      put("rtPf", Number.isFinite(summary.profitFactor) ? summary.profitFactor.toFixed(2) : "∞", summary.profitFactor >= 1.5 ? "#047857" : "#b45309");
      put("rtDrawdown", `−${summary.maxDrawdownPct.toFixed(2)}%`, summary.maxDrawdownPct > 20 ? "#b91c1c" : "#334155");
      put("rtSignals", String(summary.entrySignals));
      put("rtTrades", String(summary.trades));
      put("rtWinRate", summary.winRatePct === null ? "—" : `${summary.winRatePct.toFixed(1)}%`);
      const maturityText = summary.replayUnmatured ? ` ${summary.replayUnmatured} latest match${summary.replayUnmatured === 1 ? " has" : "es have"} no mature replay outcome.` : "";
      const gateText = this.settings.useProbabilityGate ? `P(reversal) ≥ ${this.settings.thresholdPct.toFixed(0)}% matched ${summary.entrySignals} independent candles; ${summary.trades} became fills.${maturityText}` : `Gate disabled: all ${summary.entrySignals} eligible model outputs match.${maturityText}`;
      document.getElementById("rtProbabilityState").textContent = gateText;
      const badge = document.getElementById("rtProbabilityBadge");
      badge.textContent = summary.entrySignals ? "PASS MATCHES" : "WAITING";
      badge.classList.toggle("wait", !summary.entrySignals);
      document.getElementById("rtExitState").textContent = `${this.settings.useTarget ? `${this.settings.targetAtr.toFixed(1)} ATR target` : "target off"} · ${this.settings.useStop ? `${this.settings.stopAtr.toFixed(1)} ATR stop` : "stop off"} · ${this.settings.useHorizon ? `${this.settings.horizonBars} bars max` : "max hold off"} · ${this.settings.costBps.toFixed(0)} bp cost`;
      this.renderProbability();
      this.renderMarkers();
      this.renderEquity();
      this.renderTrades();
    }

    renderProbability() {
      if (!this.probabilitySeries || !this.artifact) return;
      const passing = new Set(this.replay.entrySignals.map((signal) => Number(signal.signal_index)));
      this.probabilitySeries.setData(this.artifact.entry_signals.map((signal) => ({
        time: Number(signal.time), value: Number(signal.probability) * 100,
        color: passing.has(Number(signal.signal_index)) ? (Number(signal.side) > 0 ? "#16a34a" : "#dc2626") : "#cbd5e1",
      })));
      const gateValue = this.settings.useProbabilityGate ? this.settings.thresholdPct : 0;
      this.thresholdSeries.setData(this.artifact.bars.map((bar) => ({ time: Number(bar.time), value: gateValue })));
    }

    renderMarkers() {
      if (!this.priceSeries) return;
      const filled = new Map(this.replay.trades.map((trade) => [trade.signalIndex, trade]));
      const markers = this.replay.entrySignals.map((signal) => {
        const side = Number(signal.side) >= 0 ? 1 : -1;
        const isFill = filled.has(Number(signal.signal_index));
        const label = signal.replay_eligible === false ? "UNMATURED" : (isFill ? "FILL" : "SIG");
        return {
          time: Number(signal.time), position: side > 0 ? "belowBar" : "aboveBar", shape: side > 0 ? "arrowUp" : "arrowDown",
          color: isFill ? (side > 0 ? "#15803d" : "#b91c1c") : (side > 0 ? "#86efac" : "#fca5a5"),
          text: `${label} ${side > 0 ? "L" : "S"} ${(Number(signal.probability) * 100).toFixed(0)}%`,
        };
      });
      this.replay.trades.forEach((trade) => markers.push({
        time: trade.exitTime, position: trade.side > 0 ? "aboveBar" : "belowBar", shape: "circle",
        color: trade.netReturn >= 0 ? "#0f766e" : "#d97706", text: `${trade.reason.toUpperCase()} ${signed(trade.netReturn * 100, 2, "%")}`,
      }));
      markers.sort((left, right) => Number(left.time) - Number(right.time));
      this.priceSeries.setMarkers(markers);
    }

    renderEquity() {
      if (!this.equitySeries) return;
      const data = this.replay.equityPoints.length > 1 ? this.replay.equityPoints : [
        { time: Number(this.artifact.bars[0].time), value: 100 },
        { time: Number(this.artifact.bars.at(-1).time), value: 100 },
      ];
      this.equitySeries.setData(data);
      this.equityChart.timeScale().fitContent();
    }

    renderTrades() {
      const body = document.getElementById("rtTradeRows");
      if (!body) return;
      if (!this.replay.trades.length) {
        body.innerHTML = `<tr><td colspan="7" style="color:#92400e">No simulated fills at these controls. Independent entry-signal matches: ${this.replay.summary.entrySignals}.</td></tr>`;
        return;
      }
      body.innerHTML = this.replay.trades.slice().reverse().map((trade) => `<tr><td>${kst(trade.entryTime)}</td><td style="color:${trade.side > 0 ? "#047857" : "#b91c1c"};font-weight:850">${trade.side > 0 ? "LONG" : "SHORT"}</td><td>${(trade.probability * 100).toFixed(1)}%</td><td>${kst(trade.exitTime)}</td><td>${esc(trade.reason)}</td><td style="color:${trade.netReturn >= 0 ? "#047857" : "#b91c1c"};font-weight:800">${signed(trade.netReturn * 100, 2, "%")}</td><td>${trade.equity.toFixed(4)}</td></tr>`).join("");
    }

    resize() {
      const apply = (chart, id, height) => {
        const host = document.getElementById(id);
        if (chart && host?.clientWidth) chart.applyOptions({ width: Math.max(320, host.clientWidth), height });
      };
      apply(this.priceChart, "rtPriceChart", globalThis.innerWidth < 700 ? 340 : 430);
      apply(this.probabilityChart, "rtProbabilityChart", 150);
      apply(this.equityChart, "rtEquityChart", 210);
    }

    onTabActivated() {
      this.active = true;
      this.mount();
      this.resize();
      if (!this.loaded && !this.loading) this.loadArtifact();
    }

    onTabDeactivated() {
      this.active = false;
    }
  }

  const instance = new ReversalTransformerTab();
  instance.DEFAULT_SETTINGS = DEFAULT_SETTINGS;
  instance.normalizeSettings = normalizeSettings;
  instance.simpleMovingAverage = simpleMovingAverage;
  instance.runReplay = runReplay;
  return instance;
});
