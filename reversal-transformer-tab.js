(function (root, factory) {
  const instance = factory();
  if (typeof module === "object" && module.exports) module.exports = instance;
  if (root) root.reversalTransformerTab = instance;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const STORAGE_KEY = "skhynix_eth_1m_skim_v1";
  const ARTIFACT_URL = "eth-1m-skim.json";
  const DEFAULT_SETTINGS = Object.freeze({
    useLong: true,
    useShort: true,
    useStretch: true,
    stretchBps: 12,
    useShock: true,
    shockBps: 40,
    useLocation: true,
    locationMax: 0.35,
    feeMode: "taker",
    takerSideBps: 5,
    makerSideBps: 2,
    improveBps: 2,
    restBars: 2,
    useTarget: true,
    targetBps: 18,
    useStop: true,
    stopBps: 16,
    useTimeStop: true,
    maxHoldBars: 5,
  });

  const finite = (value) => value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));
  const clamp = (value, low, high) => Math.min(high, Math.max(low, Number(value)));
  const signed = (value, digits = 2, suffix = "") => `${Number(value) >= 0 ? "+" : ""}${Number(value).toFixed(digits)}${suffix}`;
  const esc = (value) => String(value ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function normalizeSettings(raw) {
    const merged = { ...DEFAULT_SETTINGS, ...(raw || {}) };
    const feeMode = String(merged.feeMode || "taker").toLowerCase() === "maker" ? "maker" : "taker";
    return {
      useLong: merged.useLong !== false,
      useShort: merged.useShort !== false,
      useStretch: merged.useStretch !== false,
      stretchBps: clamp(merged.stretchBps, 1, 200),
      useShock: merged.useShock !== false,
      shockBps: clamp(merged.shockBps, 1, 500),
      useLocation: merged.useLocation !== false,
      locationMax: clamp(merged.locationMax, 0.05, 0.95),
      feeMode,
      takerSideBps: clamp(merged.takerSideBps, 0, 50),
      makerSideBps: clamp(merged.makerSideBps, 0, 50),
      improveBps: clamp(merged.improveBps, 0, 50),
      restBars: Math.round(clamp(merged.restBars, 1, 10)),
      useTarget: merged.useTarget !== false,
      targetBps: clamp(merged.targetBps, 1, 200),
      useStop: merged.useStop !== false,
      stopBps: clamp(merged.stopBps, 1, 200),
      useTimeStop: merged.useTimeStop !== false,
      maxHoldBars: Math.round(clamp(merged.maxHoldBars, 1, 60)),
    };
  }

  function fromArtifactSettings(raw) {
    if (!raw) return normalizeSettings();
    return normalizeSettings({
      useLong: raw.use_long,
      useShort: raw.use_short,
      useStretch: raw.use_stretch,
      stretchBps: raw.stretch_bps,
      useShock: raw.use_shock,
      shockBps: raw.shock_bps,
      useLocation: raw.use_location,
      locationMax: raw.location_max,
      feeMode: raw.fee_mode,
      takerSideBps: raw.taker_side_bps,
      makerSideBps: raw.maker_side_bps,
      improveBps: raw.improve_bps,
      restBars: raw.rest_bars,
      useTarget: raw.use_target,
      targetBps: raw.target_bps,
      useStop: raw.use_stop,
      stopBps: raw.stop_bps,
      useTimeStop: raw.use_time_stop,
      maxHoldBars: raw.max_hold_bars,
    });
  }

  function barReturnBps(bar) {
    const open = Number(bar.open);
    if (!(open > 0)) return null;
    return (Number(bar.close) / open - 1) * 10000;
  }

  function closeLocation(bar) {
    const span = Number(bar.high) - Number(bar.low);
    if (!(span > 0)) return null;
    return (Number(bar.close) - Number(bar.low)) / span;
  }

  function sideFlags(returnBps, location, settings, side) {
    return {
      stretch: returnBps !== null && returnBps * side <= -settings.stretchBps,
      shock: returnBps !== null && returnBps * side >= -settings.shockBps,
      location: location !== null && (side === 1 ? location <= settings.locationMax : location >= 1 - settings.locationMax),
      stretch_available: returnBps !== null,
      shock_available: returnBps !== null,
      location_available: location !== null,
    };
  }

  function sidePass(enabled, returnBps, location, settings, side) {
    if (!enabled || returnBps === null) return null;
    const stretchPass = returnBps * side <= -settings.stretchBps;
    const shockPass = returnBps * side >= -settings.shockBps;
    const locationPass = location !== null && (side === 1 ? location <= settings.locationMax : location >= 1 - settings.locationMax);
    if (settings.useStretch && !stretchPass) return null;
    if (settings.useShock && !shockPass) return null;
    if (settings.useLocation && !locationPass) return null;
    if (!(settings.useStretch || settings.useShock || settings.useLocation)) return null;
    return {
      stretch: stretchPass,
      shock: shockPass,
      location: locationPass,
      stretch_available: true,
      shock_available: true,
      location_available: location !== null,
    };
  }

  function evaluateEntrySignals(artifact, rawSettings) {
    const settings = normalizeSettings(rawSettings);
    const bars = Array.isArray(artifact?.bars) ? artifact.bars : [];
    const signals = [];
    bars.forEach((bar, signalIndex) => {
      const returnBps = barReturnBps(bar);
      const location = closeLocation(bar);
      [1, -1].forEach((side) => {
        const enabled = side === 1 ? settings.useLong : settings.useShort;
        const conditions = sidePass(enabled, returnBps, location, settings, side);
        if (!conditions) return;
        signals.push({
          signal_index: signalIndex,
          time: Number(bar.time),
          side,
          return_bps: returnBps,
          location,
          conditions,
        });
      });
    });
    return signals;
  }

  function feeFraction(reason, settings) {
    const taker = settings.takerSideBps / 10000;
    const maker = settings.makerSideBps / 10000;
    if (settings.feeMode === "maker") return maker + (reason === "target" ? maker : taker);
    return taker + taker;
  }

  function limitFill(bar, side, limit) {
    if (side === 1 && Number(bar.low) <= limit) return Number(bar.open) < limit ? Number(bar.open) : limit;
    if (side === -1 && Number(bar.high) >= limit) return Number(bar.open) > limit ? Number(bar.open) : limit;
    return null;
  }

  function findEntry(bars, signal, settings, nextAvailable) {
    const signalIndex = Number(signal.signal_index);
    const side = Number(signal.side);
    if (settings.feeMode === "taker") {
      const entryIndex = signalIndex + 1;
      if (entryIndex < nextAvailable || entryIndex >= bars.length) return null;
      const price = Number(bars[entryIndex].open);
      return price > 0 ? { entryIndex, entryPrice: price } : null;
    }
    const closePrice = Number(bars[signalIndex].close);
    if (!(closePrice > 0)) return null;
    const improve = settings.improveBps / 10000;
    const limit = side === 1 ? closePrice * (1 - improve) : closePrice * (1 + improve);
    const start = Math.max(signalIndex + 1, nextAvailable);
    const stop = Math.min(bars.length - 1, signalIndex + settings.restBars);
    for (let index = start; index <= stop; index += 1) {
      const price = limitFill(bars[index], side, limit);
      if (price !== null && price > 0) return { entryIndex: index, entryPrice: price };
    }
    return null;
  }

  function barrierExit(bar, side, target, stop, settings) {
    const openPrice = Number(bar.open);
    if (settings.useStop && ((side === 1 && openPrice <= stop) || (side === -1 && openPrice >= stop))) return { price: openPrice, reason: "stop" };
    if (settings.useTarget && ((side === 1 && openPrice >= target) || (side === -1 && openPrice <= target))) return { price: openPrice, reason: "target" };
    const stopHit = settings.useStop && ((side === 1 && Number(bar.low) <= stop) || (side === -1 && Number(bar.high) >= stop));
    const targetHit = settings.useTarget && ((side === 1 && Number(bar.high) >= target) || (side === -1 && Number(bar.low) <= target));
    if (stopHit) return { price: stop, reason: "stop" };
    if (targetHit) return { price: target, reason: "target" };
    return null;
  }

  function resolveExit(bars, entryIndex, entryPrice, side, settings) {
    const target = entryPrice * (1 + side * settings.targetBps / 10000);
    const stop = entryPrice * (1 - side * settings.stopBps / 10000);
    const firstScan = entryIndex + (settings.feeMode === "maker" ? 1 : 0);
    const lastScan = settings.useTimeStop ? Math.min(bars.length - 1, entryIndex + settings.maxHoldBars - 1) : bars.length - 1;
    for (let index = firstScan; index <= lastScan; index += 1) {
      const hit = barrierExit(bars[index], side, target, stop, settings);
      if (hit) return { exitIndex: index, exitPrice: hit.price, reason: hit.reason };
    }
    if (settings.useTimeStop) {
      const timeIndex = entryIndex + settings.maxHoldBars;
      if (timeIndex < bars.length && Number(bars[timeIndex].open) > 0) return { exitIndex: timeIndex, exitPrice: Number(bars[timeIndex].open), reason: "time" };
    }
    return { exitIndex: bars.length - 1, exitPrice: Number(bars[bars.length - 1].close), reason: "data_end" };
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
    let grossProfit = 0;
    let grossLoss = 0;
    let nextAvailable = 0;
    entrySignals.forEach((signal) => {
      const found = findEntry(bars, signal, settings, nextAvailable);
      if (!found) return;
      const side = Number(signal.side);
      const exit = resolveExit(bars, found.entryIndex, found.entryPrice, side, settings);
      const cost = feeFraction(exit.reason, settings);
      const starting = equity;
      const markEnd = exit.reason === "target" || exit.reason === "stop" ? exit.exitIndex : Math.max(found.entryIndex, exit.exitIndex - 1);
      for (let index = found.entryIndex; index <= markEnd; index += 1) {
        const adverse = Number(side === 1 ? bars[index].low : bars[index].high);
        const adverseReturn = side * (adverse / found.entryPrice - 1) - cost;
        const adverseEquity = Math.max(0, starting * (1 + adverseReturn));
        if (peak > 0) maxDrawdown = Math.max(maxDrawdown, (peak - adverseEquity) / peak);
      }
      const netReturn = side * (exit.exitPrice / found.entryPrice - 1) - cost;
      equity = Math.max(0, starting * (1 + netReturn));
      const dollar = equity - starting;
      grossProfit += Math.max(0, dollar);
      grossLoss += Math.max(0, -dollar);
      peak = Math.max(peak, equity);
      if (peak > 0) maxDrawdown = Math.max(maxDrawdown, (peak - equity) / peak);
      const trade = {
        signalIndex: Number(signal.signal_index),
        signalTime: Number(signal.time),
        entryIndex: found.entryIndex,
        exitIndex: exit.exitIndex,
        entryTime: Number(bars[found.entryIndex].time),
        exitTime: Number(bars[exit.exitIndex].time),
        side,
        returnBps: Number(signal.return_bps),
        entryPrice: found.entryPrice,
        exitPrice: exit.exitPrice,
        reason: exit.reason,
        feeBps: cost * 10000,
        netReturn,
        equity,
      };
      trades.push(trade);
      equityPoints.push({ time: trade.exitTime, value: equity * 100 });
      nextAvailable = exit.exitIndex + 1;
    });
    const firstTime = Number(bars[0]?.time || 0);
    const lastTime = Number(bars.at?.(-1)?.time ?? bars[bars.length - 1]?.time ?? firstTime);
    const days = bars.length ? Math.max(1 / 1440, (lastTime - firstTime) / 86400) : 1;
    const nets = trades.map((trade) => trade.netReturn * 10000);
    const wins = trades.filter((trade) => trade.netReturn > 0).length;
    return {
      settings,
      entrySignals,
      trades,
      equityPoints,
      summary: {
        entrySignals: entrySignals.length,
        trades: trades.length,
        wins,
        winRatePct: trades.length ? wins / trades.length * 100 : null,
        returnPct: (equity - 1) * 100,
        dailyCompoundPct: equity > 0 ? (equity ** (1 / days) - 1) * 100 : -100,
        maxDrawdownPct: maxDrawdown * 100,
        profitFactor: grossLoss > 0 ? grossProfit / grossLoss : (grossProfit > 0 ? Infinity : 0),
        worstTradePct: nets.length ? Math.min(...nets) / 100 : 0,
        meanNetBps: nets.length ? nets.reduce((sum, value) => sum + value, 0) / nets.length : 0,
        tradesPerDay: trades.length / days,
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
      this.errors = {};
      this.settings = this.loadSettings();
      this.linkedCharts = [];
      this.rangeSyncing = false;
      this.resizeHandler = () => this.resize();
    }

    loadSettings() {
      try { return normalizeSettings(JSON.parse(globalThis.localStorage?.getItem(STORAGE_KEY) || "null") || undefined); }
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
      host.innerHTML = `
        <style>
          #tabContentReversalTransformer{--rt-gap:var(--terminal-space-min,6px);color:#0f172a}
          #tabContentReversalTransformer .rtPanel{background:#fff;border:1px solid #dbe2e7;border-radius:9px;padding:10px;box-shadow:0 1px 3px rgba(15,23,42,.05);min-width:0}
          #tabContentReversalTransformer .rtHeader,#tabContentReversalTransformer .rtChartTitle,#tabContentReversalTransformer .rtModelHeading{display:flex;justify-content:space-between;gap:8px;align-items:flex-start;flex-wrap:wrap}
          #tabContentReversalTransformer .rtTitle{margin:0;font-size:18px}.rtSub{color:#64748b;font-size:10px;line-height:1.45;margin-top:3px}
          #tabContentReversalTransformer .rtBadge{border-radius:999px;padding:5px 8px;background:#fef2f2;color:#b91c1c;border:1px solid #fecaca;font-size:9px;font-weight:900}
          #tabContentReversalTransformer .rtWarning{margin-top:7px;padding:8px;border-radius:6px;background:#fff7ed;border:1px solid #fdba74;color:#9a3412;font-size:10px;font-weight:750;line-height:1.45}
          #tabContentReversalTransformer .rtControls{display:flex;gap:var(--rt-gap);align-items:end;flex-wrap:wrap;margin-top:8px}
          #tabContentReversalTransformer .rtField{display:flex;flex-direction:column;gap:2px;min-width:96px}#tabContentReversalTransformer .rtField label{color:#64748b;font-size:8.5px;font-weight:900;text-transform:uppercase;display:flex;gap:4px;align-items:center}
          #tabContentReversalTransformer input[type=number],#tabContentReversalTransformer select{height:29px;border:1px solid #cbd5e1;border-radius:5px;padding:0 6px;font-size:10px;font-weight:750;max-width:110px;background:#fff}
          #tabContentReversalTransformer input[type=checkbox]{width:14px;height:14px;min-width:14px;margin:0;accent-color:#7c3aed}.rtInline{display:flex;gap:3px}.rtInline input{width:68px}
          #tabContentReversalTransformer .rtBtn{height:29px;border:1px solid #cbd5e1;border-radius:5px;background:#fff;color:#334155;font-size:9.5px;font-weight:850;padding:0 9px;cursor:pointer}
          #tabContentReversalTransformer .rtKpis{display:grid;grid-template-columns:repeat(8,minmax(0,1fr));gap:var(--rt-gap);margin-top:var(--rt-gap)}.rtKpi{border:1px solid #e2e8f0;border-radius:6px;background:#f8fafc;padding:7px}.rtKpi span{color:#64748b;font-size:8px;font-weight:900;text-transform:uppercase;display:block}.rtKpi strong{display:block;margin-top:2px;font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
          #tabContentReversalTransformer .rtModelPanel{margin-top:var(--rt-gap);border-top:3px solid #7c3aed}.rtModelHeading h3{margin:0;font-size:14px}.rtModelFacts{display:flex;gap:4px;flex-wrap:wrap}.rtModelFact{border:1px solid #ddd6fe;background:#f5f3ff;color:#5b21b6;border-radius:999px;padding:4px 7px;font-size:8px;font-weight:900}
          #tabContentReversalTransformer .rtArchitectureScroll{overflow-x:auto;margin-top:8px}.rtArchitecture{display:grid;grid-template-columns:minmax(210px,1fr) 20px minmax(230px,1fr) 20px minmax(210px,1fr) 20px minmax(220px,1fr);gap:4px;min-width:980px}.rtStage{border:1px solid #cbd5e1;border-radius:8px;padding:9px;background:#f8fafc}.rtStageHead{font-size:10.5px;font-weight:900;margin-bottom:5px}.rtStage p{color:#64748b;font-size:8.5px;line-height:1.4;margin:5px 0 0}.rtLayer{border-radius:5px;background:#fff;border:1px solid #e2e8f0;padding:4px;margin-top:4px;font-size:8.5px;font-weight:800;text-align:center}.rtTensor{display:inline-flex;border-radius:5px;background:#0f172a;color:#e2e8f0;padding:4px 6px;font:800 8.5px ui-monospace,monospace}.rtArrow{display:grid;place-items:center;color:#7c3aed;font-size:18px;font-weight:900}
          #tabContentReversalTransformer .rtGrid{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(300px,.8fr);gap:var(--rt-gap);margin-top:var(--rt-gap)}.rtChartTitle{align-items:center;margin-bottom:5px}.rtChartTitle strong{font-size:11.5px}.rtChartTitle span{color:#64748b;font-size:9px}#rtPriceChart{height:420px}#rtStretchChart{height:170px;margin-top:5px}#rtEquityChart{height:210px}
          #tabContentReversalTransformer .rtConditions{margin-top:5px}.rtCond{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px;padding:6px 0;border-bottom:1px solid #eef2f7;align-items:center;font-size:10px}.rtCond small{display:block;color:#64748b;margin-top:2px;line-height:1.35}.rtState{border-radius:999px;padding:3px 6px;font-size:8px;font-weight:900;background:#dcfce7;color:#047857;white-space:nowrap}.rtState.wait{background:#fef3c7;color:#92400e}.rtState.off{background:#e2e8f0;color:#475569}.rtState.meta{background:#ede9fe;color:#6d28d9}
          #tabContentReversalTransformer table{width:100%;border-collapse:collapse;font-size:9.5px;font-variant-numeric:tabular-nums}th{text-align:left;color:#64748b;font-size:8px;text-transform:uppercase;padding:6px;border-bottom:1px solid #cbd5e1;white-space:nowrap}td{padding:6px;border-bottom:1px solid #eef2f7;white-space:nowrap}.rtTableWrap{overflow:auto;max-height:320px;border:1px solid #e2e8f0;border-radius:6px;margin-top:6px}.rtSource{color:#64748b;font-size:8.5px;line-height:1.45;margin-top:7px}.rtError{padding:9px;border:1px solid #fecaca;background:#fef2f2;color:#b91c1c;border-radius:6px;font-size:10px;font-weight:750}
          @media(max-width:1100px){#tabContentReversalTransformer .rtGrid{display:block}#tabContentReversalTransformer .rtGrid>*+*{margin-top:var(--rt-gap)}#tabContentReversalTransformer .rtKpis{grid-template-columns:repeat(4,minmax(0,1fr))}}@media(max-width:700px){#tabContentReversalTransformer .rtKpis{grid-template-columns:repeat(2,minmax(0,1fr))}#rtPriceChart{height:340px}}
        </style>
        <section class="rtPanel">
          <div class="rtHeader"><div><h2 class="rtTitle">ETH 1-Minute Fade Skim</h2><div class="rtSub">ETHUSDT perpetual · completed 1-minute bars · many small long and short fades · paper replay only</div></div><span class="rtBadge">RESEARCH ONLY · NOT LIVE ELIGIBLE</span></div>
          <div class="rtWarning" id="rtWarning">Loading the pre-specified 1-minute tape…</div>
          <div class="rtControls">
            <div class="rtField"><label><input id="rtUseLong" type="checkbox"> Long fades</label><span class="rtSub">Down-bar entries</span></div>
            <div class="rtField"><label><input id="rtUseShort" type="checkbox"> Short fades</label><span class="rtSub">Up-bar entries</span></div>
            <div class="rtField"><label><input id="rtUseStretch" type="checkbox"> Body stretch bp</label><input id="rtStretch" type="number" min="1" max="200" step="1"></div>
            <div class="rtField"><label><input id="rtUseShock" type="checkbox"> Skip shock bp</label><input id="rtShock" type="number" min="1" max="500" step="1"></div>
            <div class="rtField"><label><input id="rtUseLocation" type="checkbox"> Close location ≤</label><input id="rtLocation" type="number" min="0.05" max="0.95" step="0.05"></div>
            <div class="rtField"><label for="rtFeeMode">Fee schedule</label><select id="rtFeeMode"><option value="taker">Taker / taker</option><option value="maker">Maker entry</option></select></div>
            <div class="rtField"><label for="rtTaker">Taker side bp</label><input id="rtTaker" type="number" min="0" max="50" step="0.1"></div>
            <div class="rtField"><label for="rtMaker">Maker side bp</label><input id="rtMaker" type="number" min="0" max="50" step="0.1"></div>
            <div class="rtField"><label for="rtImprove">Maker improve bp</label><input id="rtImprove" type="number" min="0" max="50" step="0.1"></div>
            <div class="rtField"><label for="rtRest">Maker rest bars</label><input id="rtRest" type="number" min="1" max="10" step="1"></div>
            <div class="rtField"><label><input id="rtUseTarget" type="checkbox"> Target bp</label><input id="rtTarget" type="number" min="1" max="200" step="1"></div>
            <div class="rtField"><label><input id="rtUseStop" type="checkbox"> Stop bp</label><input id="rtStop" type="number" min="1" max="200" step="1"></div>
            <div class="rtField"><label><input id="rtUseTime" type="checkbox"> Max hold bars</label><input id="rtHold" type="number" min="1" max="60" step="1"></div>
            <button id="rtReset" class="rtBtn" type="button">Reset shipped defaults</button><button id="rtRetry" class="rtBtn" type="button" style="display:none">Retry data</button>
          </div>
          <div id="rtError" style="display:none;margin-top:7px"></div>
          <div class="rtKpis"><div class="rtKpi"><span>Mean net / fill</span><strong id="rtMean">—</strong></div><div class="rtKpi"><span>Trades / day</span><strong id="rtPace">—</strong></div><div class="rtKpi"><span>Net return</span><strong id="rtReturn">—</strong></div><div class="rtKpi"><span>Profit factor</span><strong id="rtPf">—</strong></div><div class="rtKpi"><span>Max drawdown</span><strong id="rtDrawdown">—</strong></div><div class="rtKpi"><span>Entry signals</span><strong id="rtSignals">—</strong></div><div class="rtKpi"><span>Simulated fills</span><strong id="rtTrades">—</strong></div><div class="rtKpi"><span>Win rate</span><strong id="rtWinRate">—</strong></div></div>
        </section>
        <section class="rtPanel rtModelPanel"><div class="rtModelHeading"><div><h3>Actual strategy structure</h3><div class="rtSub">Explicit causal bar predicates. No fitted model, hidden score, or position check on the entry signal.</div></div><div class="rtModelFacts"><span class="rtModelFact">0 TRAINABLE PARAMETERS</span><span class="rtModelFact">1-MINUTE OHLC</span><span class="rtModelFact">LONG AND SHORT</span><span class="rtModelFact">MAKER OR TAKER FEE</span></div></div>
          <div class="rtArchitectureScroll"><div class="rtArchitecture">
            <div class="rtStage"><div class="rtStageHead">1 · Completed 1m bar</div><span class="rtTensor">open · high · low · close</span><p>The decision uses only that bar. A later bar cannot change the signal.</p></div><div class="rtArrow">→</div>
            <div class="rtStage"><div class="rtStageHead">2 · Fade predicates</div><div class="rtLayer">Body ≤ −stretch, or ≥ +stretch</div><div class="rtLayer">Body inside the shock cap</div><div class="rtLayer">Close in the outer location band</div><p>Each predicate has its own switch. All three off emits nothing.</p></div><div class="rtArrow">→</div>
            <div class="rtStage"><div class="rtStageHead">3 · Position-independent signal</div><div class="rtLayer">Evaluate every completed minute</div><div class="rtLayer">Long and short are separate signals</div><div class="rtLayer">An open fill never hides a signal</div><p>Signals are the chart arrows. Fills are a later, separate stream.</p></div><div class="rtArrow">→</div>
            <div class="rtStage"><div class="rtStageHead">4 · Paper execution</div><div class="rtLayer">Taker: next 1m open</div><div class="rtLayer">Maker: limit beyond the close</div><div class="rtLayer">Target, stop-first, or time exit</div><p>Maker take-profit pays the maker fee. Stop and time exits pay the taker fee.</p></div>
          </div></div>
        </section>
        <div class="rtGrid"><section class="rtPanel"><div class="rtChartTitle"><strong>Loaded 14-day ETH tape · signals and fills</strong><span id="rtPriceSource">Loading…</span></div><div id="rtPriceChart"></div><div class="rtChartTitle" style="margin-top:6px"><strong>Completed-bar body, basis points</strong><span>Same ordered 1m timestamps as price</span></div><div id="rtStretchChart"></div></section>
          <aside><section class="rtPanel"><div class="rtChartTitle"><strong>Latest replay condition states</strong><span>PAPER · last completed minute</span></div><div class="rtConditions">
            <div class="rtCond"><div><strong>Long stretch</strong><small id="rtLongStretchState">Waiting for tape</small></div><span id="rtLongStretchBadge" class="rtState wait">UNAVAILABLE</span></div>
            <div class="rtCond"><div><strong>Long shock cap</strong><small id="rtLongShockState">Waiting for tape</small></div><span id="rtLongShockBadge" class="rtState wait">UNAVAILABLE</span></div>
            <div class="rtCond"><div><strong>Long close location</strong><small id="rtLongLocationState">Waiting for tape</small></div><span id="rtLongLocationBadge" class="rtState wait">UNAVAILABLE</span></div>
            <div class="rtCond"><div><strong>Short stretch</strong><small id="rtShortStretchState">Waiting for tape</small></div><span id="rtShortStretchBadge" class="rtState wait">UNAVAILABLE</span></div>
            <div class="rtCond"><div><strong>Short shock cap</strong><small id="rtShortShockState">Waiting for tape</small></div><span id="rtShortShockBadge" class="rtState wait">UNAVAILABLE</span></div>
            <div class="rtCond"><div><strong>Short close location</strong><small id="rtShortLocationState">Waiting for tape</small></div><span id="rtShortLocationBadge" class="rtState wait">UNAVAILABLE</span></div>
            <div class="rtCond"><div><strong>Target</strong><small id="rtTargetState">N/A without an open replay position</small></div><span id="rtTargetBadge" class="rtState meta">N/A</span></div>
            <div class="rtCond"><div><strong>Stop</strong><small id="rtStopState">N/A without an open replay position</small></div><span id="rtStopBadge" class="rtState meta">N/A</span></div>
            <div class="rtCond"><div><strong>Time stop</strong><small id="rtTimeState">N/A without an open replay position</small></div><span id="rtTimeBadge" class="rtState meta">N/A</span></div>
          </div><div class="rtSource" id="rtSource">Source metadata will appear after loading.</div></section>
          <section class="rtPanel" style="margin-top:var(--rt-gap)"><div class="rtChartTitle"><strong>Compounded equity · initial 100</strong><span id="rtEquityCaption">1× · loaded tape · explicit fees</span></div><div id="rtEquityChart"></div></section></aside></div>
        <div class="rtGrid"><section class="rtPanel"><div class="rtChartTitle"><strong>Half-year folds of the shipped defaults</strong><span>Frozen full tape. Control edits do not rewrite this table.</span></div><div class="rtTableWrap" style="max-height:none"><table><thead><tr><th>Fold</th><th>Start KST</th><th>Signals</th><th>Fills</th><th>/day</th><th>Mean bp</th><th>Return</th><th>Result</th></tr></thead><tbody id="rtFoldRows"><tr><td colspan="8">Loading…</td></tr></tbody></table></div></section>
          <section class="rtPanel"><div class="rtChartTitle"><strong>Simulated fills on the loaded tape</strong><span>Separate from independent entry signals</span></div><div class="rtTableWrap"><table><thead><tr><th>Entry KST</th><th>Side</th><th>Body bp</th><th>Exit</th><th>Fee bp</th><th>Net</th><th>Equity</th></tr></thead><tbody id="rtTradeRows"><tr><td colspan="7">Loading…</td></tr></tbody></table></div></section></div>`;
      this.populateControls();
      this.bindControls();
      globalThis.addEventListener?.("resize", this.resizeHandler);
    }

    populateControls() {
      const set = (id, value) => { const node = document.getElementById(id); if (node) node.value = value; };
      const check = (id, value) => { const node = document.getElementById(id); if (node) node.checked = Boolean(value); };
      [["rtUseLong", "useLong"], ["rtUseShort", "useShort"], ["rtUseStretch", "useStretch"], ["rtUseShock", "useShock"], ["rtUseLocation", "useLocation"], ["rtUseTarget", "useTarget"], ["rtUseStop", "useStop"], ["rtUseTime", "useTimeStop"]].forEach(([id, key]) => check(id, this.settings[key]));
      [["rtStretch", "stretchBps"], ["rtShock", "shockBps"], ["rtLocation", "locationMax"], ["rtFeeMode", "feeMode"], ["rtTaker", "takerSideBps"], ["rtMaker", "makerSideBps"], ["rtImprove", "improveBps"], ["rtRest", "restBars"], ["rtTarget", "targetBps"], ["rtStop", "stopBps"], ["rtHold", "maxHoldBars"]].forEach(([id, key]) => set(id, this.settings[key]));
      const maker = this.settings.feeMode === "maker";
      [["rtStretch", !this.settings.useStretch], ["rtShock", !this.settings.useShock], ["rtLocation", !this.settings.useLocation], ["rtTarget", !this.settings.useTarget], ["rtStop", !this.settings.useStop], ["rtHold", !this.settings.useTimeStop], ["rtImprove", !maker], ["rtRest", !maker]].forEach(([id, disabled]) => { const node = document.getElementById(id); if (node) node.disabled = disabled; });
    }

    readControls() {
      const value = (id, fallback) => Number(document.getElementById(id)?.value ?? fallback);
      const checked = (id, fallback) => document.getElementById(id)?.checked ?? fallback;
      return normalizeSettings({
        useLong: checked("rtUseLong", true), useShort: checked("rtUseShort", true),
        useStretch: checked("rtUseStretch", true), stretchBps: value("rtStretch", 12),
        useShock: checked("rtUseShock", true), shockBps: value("rtShock", 40),
        useLocation: checked("rtUseLocation", true), locationMax: value("rtLocation", 0.35),
        feeMode: document.getElementById("rtFeeMode")?.value || "taker",
        takerSideBps: value("rtTaker", 5), makerSideBps: value("rtMaker", 2),
        improveBps: value("rtImprove", 2), restBars: value("rtRest", 2),
        useTarget: checked("rtUseTarget", true), targetBps: value("rtTarget", 18),
        useStop: checked("rtUseStop", true), stopBps: value("rtStop", 16),
        useTimeStop: checked("rtUseTime", true), maxHoldBars: value("rtHold", 5),
      });
    }

    bindControls() {
      ["rtUseLong", "rtUseShort", "rtUseStretch", "rtStretch", "rtUseShock", "rtShock", "rtUseLocation", "rtLocation", "rtFeeMode", "rtTaker", "rtMaker", "rtImprove", "rtRest", "rtUseTarget", "rtTarget", "rtUseStop", "rtStop", "rtUseTime", "rtHold"].forEach((id) => {
        const node = document.getElementById(id);
        node?.addEventListener(node.type === "number" ? "input" : "change", () => {
          this.settings = this.readControls(); this.populateControls(); this.saveSettings(); this.renderReplay();
        });
      });
      document.getElementById("rtReset")?.addEventListener("click", () => {
        this.settings = fromArtifactSettings(this.artifact?.backtest_defaults); this.populateControls(); this.saveSettings(); this.renderReplay();
      });
      document.getElementById("rtRetry")?.addEventListener("click", () => this.loadArtifact(true));
    }

    async loadArtifact(force = false) {
      if (this.loading || (this.loaded && !force)) return;
      this.loading = true; this.showError("");
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 60000);
      try {
        const response = await fetch(`${ARTIFACT_URL}?v=${force ? Date.now() : "20261130-eth-1m-skim"}`, { cache: "no-store", signal: controller.signal });
        if (!response.ok) throw new Error(`Research artifact HTTP ${response.status}`);
        const artifact = await response.json();
        if (artifact.schema_version !== 1 || artifact.interval !== "1m" || !Array.isArray(artifact.bars) || !artifact.bars.length) throw new Error("1-minute skim artifact is incomplete");
        this.artifact = artifact; this.loaded = true; this.errors = {};
        this.initCharts(); this.renderStaticSeries(); this.renderFoldTable(); this.renderReplay();
        globalThis.updateMainTabLoading?.("reversaltransformer");
      } catch (error) {
        const message = error?.name === "AbortError" ? "Research artifact timed out after 60 seconds." : String(error?.message || error);
        this.errors = { artifact: message };
        this.showError(message);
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
      const priceHost = document.getElementById("rtPriceChart"); const stretchHost = document.getElementById("rtStretchChart"); const equityHost = document.getElementById("rtEquityChart");
      if (!priceHost || !stretchHost || !equityHost) return;
      this.priceChart = LightweightCharts.createChart(priceHost, this.chartOptions(priceHost, 420));
      this.priceSeries = this.priceChart.addCandlestickSeries({ upColor: "#16a34a", downColor: "#dc2626", borderVisible: false, wickUpColor: "#16a34a", wickDownColor: "#dc2626" });
      this.stretchChart = LightweightCharts.createChart(stretchHost, this.chartOptions(stretchHost, 170));
      this.stretchSeries = this.stretchChart.addHistogramSeries({ priceLineVisible: false });
      this.stretchUpLine = this.stretchChart.addLineSeries({ color: "#dc2626", lineWidth: 1, lineStyle: 2, priceLineVisible: false, lastValueVisible: false });
      this.stretchDownLine = this.stretchChart.addLineSeries({ color: "#16a34a", lineWidth: 1, lineStyle: 2, priceLineVisible: false, lastValueVisible: false });
      this.equityChart = LightweightCharts.createChart(equityHost, this.chartOptions(equityHost, 210));
      this.equitySeries = this.equityChart.addLineSeries({ color: "#0f766e", lineWidth: 2, title: "Equity", priceLineVisible: false });
      this.linkedCharts = [this.priceChart, this.stretchChart];
      this.linkedCharts.forEach((chart) => chart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
        if (!range || this.rangeSyncing) return; this.rangeSyncing = true;
        this.linkedCharts.forEach((other) => { if (other !== chart) other.timeScale().setVisibleLogicalRange(range); }); this.rangeSyncing = false;
      }));
    }

    renderStaticSeries() {
      if (!this.artifact || !this.priceSeries) return;
      const bars = this.artifact.bars.map((bar) => ({ time: Number(bar.time), open: Number(bar.open), high: Number(bar.high), low: Number(bar.low), close: Number(bar.close) }));
      this.priceSeries.setData(bars);
      const visible = Math.min(240, bars.length);
      this.priceChart.timeScale().setVisibleLogicalRange({ from: bars.length - visible, to: bars.length + 4 });
      const source = this.artifact.source || {};
      document.getElementById("rtPriceSource").textContent = `${bars.length.toLocaleString()} completed 1m bars · ${kst(bars[0]?.time)} → ${kst(bars.at(-1)?.time)} KST`;
      document.getElementById("rtSource").textContent = `PAPER source: ${this.artifact.venue}. Full tape ${Number(source.bars || 0).toLocaleString()} minutes, ${kst(source.first_time)} → ${kst(source.last_time)} KST. Latest close ${kst(source.last_close_time)} KST. Artifact ${this.artifact.generated_at}. No account or order path.`;
    }

    renderFoldTable() {
      const body = document.getElementById("rtFoldRows"); if (!body || !this.artifact) return;
      const rows = Array.isArray(this.artifact.folds) ? this.artifact.folds : [];
      body.innerHTML = rows.map((fold) => `<tr><td>${esc(fold.label)}</td><td>${kst(fold.start_time)}</td><td>${Number(fold.entry_signals).toLocaleString()}</td><td>${Number(fold.trades).toLocaleString()}</td><td>${Number(fold.trades_per_day).toFixed(1)}</td><td style="color:${Number(fold.mean_net_bps) >= 0 ? "#047857" : "#b91c1c"};font-weight:800">${signed(fold.mean_net_bps, 2)}</td><td style="color:${Number(fold.return_pct) > 0 ? "#047857" : "#b91c1c"};font-weight:800">${signed(fold.return_pct, 2, "%")}</td><td><span class="rtState ${Number(fold.return_pct) > 0 ? "" : "wait"}">${Number(fold.return_pct) > 0 ? "POSITIVE" : "NEGATIVE"}</span></td></tr>`).join("");
    }

    setBadge(id, state) {
      const node = document.getElementById(id); if (!node) return; node.textContent = state.text; node.className = `rtState ${state.className}`.trim();
    }

    renderConditionStates() {
      const bars = this.artifact?.bars || [];
      const bar = bars[bars.length - 1]; if (!bar) return;
      const returnBps = barReturnBps(bar); const location = closeLocation(bar);
      const long = sideFlags(returnBps, location, this.settings, 1);
      const short = sideFlags(returnBps, location, this.settings, -1);
      const bodyText = returnBps === null ? "—" : `${signed(returnBps, 1)} bp`;
      const locationText = location === null ? "—" : location.toFixed(2);
      document.getElementById("rtLongStretchState").textContent = `PAPER ${kst(bar.close_time)} KST · body ${bodyText} vs ≤ −${this.settings.stretchBps.toFixed(1)}`;
      document.getElementById("rtLongShockState").textContent = `PAPER ${kst(bar.close_time)} KST · body ${bodyText} vs ≥ −${this.settings.shockBps.toFixed(1)}`;
      document.getElementById("rtLongLocationState").textContent = `PAPER ${kst(bar.close_time)} KST · close location ${locationText} vs ≤ ${this.settings.locationMax.toFixed(2)}`;
      document.getElementById("rtShortStretchState").textContent = `PAPER ${kst(bar.close_time)} KST · body ${bodyText} vs ≥ +${this.settings.stretchBps.toFixed(1)}`;
      document.getElementById("rtShortShockState").textContent = `PAPER ${kst(bar.close_time)} KST · body ${bodyText} vs ≤ +${this.settings.shockBps.toFixed(1)}`;
      document.getElementById("rtShortLocationState").textContent = `PAPER ${kst(bar.close_time)} KST · close location ${locationText} vs ≥ ${(1 - this.settings.locationMax).toFixed(2)}`;
      this.setBadge("rtLongStretchBadge", conditionState(this.settings.useStretch && this.settings.useLong, long.stretch_available, long.stretch));
      this.setBadge("rtLongShockBadge", conditionState(this.settings.useShock && this.settings.useLong, long.shock_available, long.shock));
      this.setBadge("rtLongLocationBadge", conditionState(this.settings.useLocation && this.settings.useLong, long.location_available, long.location));
      this.setBadge("rtShortStretchBadge", conditionState(this.settings.useStretch && this.settings.useShort, short.stretch_available, short.stretch));
      this.setBadge("rtShortShockBadge", conditionState(this.settings.useShock && this.settings.useShort, short.shock_available, short.shock));
      this.setBadge("rtShortLocationBadge", conditionState(this.settings.useLocation && this.settings.useShort, short.location_available, short.location));
      const lastIndex = bars.length - 1;
      const openTrade = this.replay?.trades?.find((trade) => trade.entryIndex <= lastIndex && trade.exitIndex > lastIndex);
      const exitNote = (enabled, label) => enabled ? (openTrade ? `PAPER · open ${label}` : "N/A without an open replay position") : "Disabled in replay";
      document.getElementById("rtTargetState").textContent = exitNote(this.settings.useTarget, `target ${this.settings.targetBps.toFixed(1)} bp`);
      document.getElementById("rtStopState").textContent = this.settings.useStop ? (openTrade ? `PAPER · stop ${this.settings.stopBps.toFixed(1)} bp · stop-first if the same minute trades both` : "N/A without an open replay position") : "Disabled in replay";
      document.getElementById("rtTimeState").textContent = exitNote(this.settings.useTimeStop, `${this.settings.maxHoldBars} completed minutes`);
      this.setBadge("rtTargetBadge", this.settings.useTarget ? { text: openTrade ? "ACTIVE" : "N/A", className: openTrade ? "" : "meta" } : { text: "OFF", className: "off" });
      this.setBadge("rtStopBadge", this.settings.useStop ? { text: openTrade ? "ACTIVE" : "N/A", className: openTrade ? "" : "meta" } : { text: "OFF", className: "off" });
      this.setBadge("rtTimeBadge", this.settings.useTimeStop ? { text: openTrade ? "ACTIVE" : "N/A", className: openTrade ? "" : "meta" } : { text: "OFF", className: "off" });
    }

    sameDefaults() {
      const shipped = fromArtifactSettings(this.artifact?.backtest_defaults);
      return JSON.stringify(shipped) === JSON.stringify(this.settings);
    }

    renderReplay() {
      if (!this.artifact) return;
      this.replay = runReplay(this.artifact, this.settings); const summary = this.replay.summary;
      const put = (id, value, color) => { const node = document.getElementById(id); if (node) { node.textContent = value; if (color) node.style.color = color; } };
      put("rtMean", signed(summary.meanNetBps, 2, " bp"), summary.meanNetBps >= 0 ? "#047857" : "#b91c1c");
      put("rtPace", summary.tradesPerDay.toFixed(1));
      put("rtReturn", signed(summary.returnPct, 2, "%"), summary.returnPct >= 0 ? "#047857" : "#b91c1c");
      put("rtPf", Number.isFinite(summary.profitFactor) ? summary.profitFactor.toFixed(2) : "∞", summary.profitFactor >= 1 ? "#047857" : "#b91c1c");
      put("rtDrawdown", `−${summary.maxDrawdownPct.toFixed(2)}%`);
      put("rtSignals", summary.entrySignals.toLocaleString());
      put("rtTrades", summary.trades.toLocaleString());
      put("rtWinRate", summary.winRatePct === null ? "—" : `${summary.winRatePct.toFixed(1)}%`);
      const warning = document.getElementById("rtWarning");
      if (warning) warning.textContent = `${this.artifact.disclosure || ""}${this.sameDefaults() ? "" : " The numbers above recompute the loaded 14-day tape. The fold table remains the shipped default run."}`;
      const caption = document.getElementById("rtEquityCaption");
      if (caption) caption.textContent = `1× · ${this.settings.feeMode} · loaded tape`;
      this.renderConditionStates(); this.renderStretch(); this.renderMarkers(); this.renderEquity(); this.renderTrades();
    }

    renderStretch() {
      if (!this.stretchSeries) return;
      const points = this.artifact.bars.map((bar) => {
        const value = barReturnBps(bar);
        return value === null ? { time: Number(bar.time) } : { time: Number(bar.time), value, color: value >= 0 ? "#dc2626" : "#16a34a" };
      });
      this.stretchSeries.setData(points);
      this.stretchUpLine.setData(this.artifact.bars.map((bar) => ({ time: Number(bar.time), value: this.settings.stretchBps })));
      this.stretchDownLine.setData(this.artifact.bars.map((bar) => ({ time: Number(bar.time), value: -this.settings.stretchBps })));
    }

    renderMarkers() {
      if (!this.priceSeries) return;
      const fills = new Map(this.replay.trades.map((trade) => [trade.signalIndex, trade]));
      const markers = [];
      this.replay.entrySignals.forEach((signal) => {
        const filled = fills.get(Number(signal.signal_index));
        const long = Number(signal.side) === 1;
        markers.push({
          time: Number(signal.time),
          position: long ? "belowBar" : "aboveBar",
          shape: long ? "arrowUp" : "arrowDown",
          color: filled ? (long ? "#15803d" : "#b91c1c") : (long ? "#86efac" : "#fecaca"),
          text: filled ? (long ? "FILL L" : "FILL S") : (long ? "SIG L" : "SIG S"),
        });
      });
      this.replay.trades.forEach((trade) => markers.push({
        time: trade.exitTime,
        position: trade.side === 1 ? "aboveBar" : "belowBar",
        shape: "circle",
        color: trade.netReturn >= 0 ? "#0f766e" : "#d97706",
        text: `${trade.reason.toUpperCase()} ${signed(trade.netReturn * 100, 2, "%")}`,
      }));
      markers.sort((a, b) => Number(a.time) - Number(b.time) || String(a.text).localeCompare(String(b.text)));
      this.priceSeries.setMarkers(markers);
    }

    renderEquity() {
      if (!this.equitySeries) return;
      const points = this.replay.equityPoints.length > 1 ? this.replay.equityPoints : [{ time: Number(this.artifact.bars[0].time), value: 100 }, { time: Number(this.artifact.bars[this.artifact.bars.length - 1].time), value: 100 }];
      this.equitySeries.setData(points); this.equityChart.timeScale().fitContent();
    }

    renderTrades() {
      const body = document.getElementById("rtTradeRows"); if (!body) return;
      if (!this.replay.trades.length) { body.innerHTML = `<tr><td colspan="7" style="color:#92400e">No simulated fills. Independent condition matches: ${this.replay.summary.entrySignals.toLocaleString()}.</td></tr>`; return; }
      const rows = this.replay.trades.slice().reverse().slice(0, 200);
      const note = this.replay.trades.length > rows.length ? `<tr><td colspan="7">Showing the latest ${rows.length} of ${this.replay.trades.length.toLocaleString()} fills.</td></tr>` : "";
      body.innerHTML = note + rows.map((trade) => `<tr><td>${kst(trade.entryTime)}</td><td style="color:${trade.side === 1 ? "#047857" : "#b91c1c"};font-weight:850">${trade.side === 1 ? "LONG" : "SHORT"}</td><td>${signed(trade.returnBps, 1)}</td><td>${esc(trade.reason)} ${kst(trade.exitTime)}</td><td>${trade.feeBps.toFixed(1)}</td><td style="color:${trade.netReturn >= 0 ? "#047857" : "#b91c1c"};font-weight:800">${signed(trade.netReturn * 10000, 2, " bp")}</td><td>${trade.equity.toFixed(4)}</td></tr>`).join("");
    }

    resize() {
      const apply = (chart, id, height) => { const host = document.getElementById(id); if (chart && host?.clientWidth) chart.applyOptions({ width: Math.max(320, host.clientWidth), height }); };
      apply(this.priceChart, "rtPriceChart", globalThis.innerWidth < 700 ? 340 : 420); apply(this.stretchChart, "rtStretchChart", 170); apply(this.equityChart, "rtEquityChart", 210);
    }

    onTabActivated() { this.mount(); this.resize(); if (!this.loaded && !this.loading) this.loadArtifact(); }
    onTabDeactivated() {}
  }

  const instance = new ReversalTransformerTab();
  instance.DEFAULT_SETTINGS = DEFAULT_SETTINGS;
  instance.normalizeSettings = normalizeSettings;
  instance.fromArtifactSettings = fromArtifactSettings;
  instance.evaluateEntrySignals = evaluateEntrySignals;
  instance.runReplay = runReplay;
  return instance;
});
