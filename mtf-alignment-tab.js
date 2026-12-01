(function (root, factory) {
  const instance = factory();
  if (typeof module === "object" && module.exports) module.exports = instance;
  if (root) {
    root.mtfAlignmentTab = instance;
    root.reversalTransformerTab = instance;
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const STORAGE_KEY = "skhynix_eth_mtf_alignment_v1";
  const ARTIFACT_URL = "eth-mtf-alignment.json";
  const DEFAULT_SETTINGS = Object.freeze({
    maPeriod: 20,
    use5m: true,
    use1h: true,
    use1d: true,
    useLong: true,
    useShort: true,
    use5mExit: true,
    costBps: 0.5,
  });

  const finite = (value) => value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));
  const clamp = (value, low, high) => Math.min(high, Math.max(low, Number(value)));
  const signed = (value, digits = 2, suffix = "") => `${Number(value) >= 0 ? "+" : ""}${Number(value).toFixed(digits)}${suffix}`;
  const esc = (value) => String(value ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function normalizeSettings(raw) {
    const merged = { ...DEFAULT_SETTINGS, ...(raw || {}) };
    return {
      maPeriod: Math.round(clamp(merged.maPeriod, 2, 200)),
      use5m: merged.use5m !== false,
      use1h: merged.use1h !== false,
      use1d: merged.use1d !== false,
      useLong: merged.useLong !== false,
      useShort: merged.useShort !== false,
      use5mExit: merged.use5mExit !== false,
      costBps: clamp(merged.costBps, 0, 50),
    };
  }

  function fromArtifactSettings(raw) {
    if (!raw) return normalizeSettings();
    return normalizeSettings({
      maPeriod: raw.ma_period,
      use5m: raw.use_5m,
      use1h: raw.use_1h,
      use1d: raw.use_1d,
      useLong: raw.use_long,
      useShort: raw.use_short,
      use5mExit: raw.use_5m_exit,
      costBps: raw.cost_bps,
    });
  }

  function maSigns(closes, period) {
    const signs = new Array(closes.length).fill(0);
    let running = 0;
    closes.forEach((close, index) => {
      running += Number(close);
      if (index >= period) running -= Number(closes[index - period]);
      if (index >= period - 1) {
        const average = running / period;
        if (close > average) signs[index] = 1;
        else if (close < average) signs[index] = -1;
      }
    });
    return signs;
  }

  function alignSigns(decisionCloseTimes, sourceBars, sourceSigns) {
    const aligned = new Array(decisionCloseTimes.length).fill(0);
    let cursor = -1;
    decisionCloseTimes.forEach((decisionClose, index) => {
      while (cursor + 1 < sourceBars.length && Number(sourceBars[cursor + 1].close_time) <= Number(decisionClose)) cursor += 1;
      if (cursor >= 0) aligned[index] = Number(sourceSigns[cursor]);
    });
    return aligned;
  }

  function buildFrame(artifact, settings) {
    const bars5m = Array.isArray(artifact?.bars_5m) ? artifact.bars_5m : [];
    const bars1h = Array.isArray(artifact?.bars_1h) ? artifact.bars_1h : [];
    const bars1d = Array.isArray(artifact?.bars_1d) ? artifact.bars_1d : [];
    return {
      bars5m,
      bars1h,
      bars1d,
      sign5m: maSigns(bars5m.map((bar) => Number(bar.close)), settings.maPeriod),
      sign1h: alignSigns(bars5m.map((bar) => bar.close_time), bars1h, maSigns(bars1h.map((bar) => Number(bar.close)), settings.maPeriod)),
      sign1d: alignSigns(bars5m.map((bar) => bar.close_time), bars1d, maSigns(bars1d.map((bar) => Number(bar.close)), settings.maPeriod)),
    };
  }

  function evaluateEntrySignals(artifact, rawSettings, start = 0, end = null) {
    const settings = normalizeSettings(rawSettings);
    const frame = artifact?.sign5m ? artifact : buildFrame(artifact, settings);
    const bars = frame.bars5m || frame.bars_5m || [];
    const stop = end === null ? bars.length : Math.min(end, bars.length);
    const gates = [];
    if (settings.use5m) gates.push(frame.sign5m);
    if (settings.use1h) gates.push(frame.sign1h);
    if (settings.use1d) gates.push(frame.sign1d);
    const signals = [];
    if (!gates.length || !(settings.useLong || settings.useShort)) return { frame, signals };
    for (let index = start; index < stop; index += 1) {
      const values = gates.map((gate) => Number(gate[index]));
      let side = 0;
      if (settings.useLong && values.every((value) => value === 1)) side = 1;
      else if (settings.useShort && values.every((value) => value === -1)) side = -1;
      if (!side) continue;
      signals.push({
        signal_index: index,
        time: Number(bars[index].time),
        side,
        sign_5m: Number(frame.sign5m[index]),
        sign_1h: Number(frame.sign1h[index]),
        sign_1d: Number(frame.sign1d[index]),
      });
    }
    return { frame, signals };
  }

  function runReplay(artifact, rawSettings) {
    const settings = normalizeSettings(rawSettings);
    const built = buildFrame(artifact, settings);
    const bars = built.bars5m;
    const start = Math.max(0, bars.findIndex((bar) => Number(bar.time) >= Number(artifact?.source?.replay_start_time || 0)));
    const replayStart = start < 0 ? 0 : start;
    const { signals } = evaluateEntrySignals({ ...built, bars5m: bars }, settings, replayStart, bars.length);
    const byIndex = new Map(signals.map((signal) => [signal.signal_index, signal]));
    const trades = [];
    const equityPoints = bars[replayStart] ? [{ time: Number(bars[replayStart].time), value: 100 }] : [];
    let equity = 1;
    let peak = 1;
    let maxDrawdown = 0;
    let grossProfit = 0;
    let grossLoss = 0;
    let position = null;
    let pendingExit = false;
    let pendingSide = 0;

    const closeTrade = (exitIndex, exitPrice, reason) => {
      const side = position.side;
      const grossReturn = side * (exitPrice / position.entryPrice - 1);
      const netReturn = grossReturn - settings.costBps / 10000;
      const starting = equity;
      equity = Math.max(0, starting * (1 + netReturn));
      const dollar = equity - starting;
      grossProfit += Math.max(0, dollar);
      grossLoss += Math.max(0, -dollar);
      peak = Math.max(peak, equity);
      if (peak > 0) maxDrawdown = Math.max(maxDrawdown, (peak - equity) / peak);
      trades.push({
        signalIndex: position.signalIndex,
        signalTime: position.signalTime,
        entryIndex: position.entryIndex,
        exitIndex,
        entryTime: position.entryTime,
        exitTime: Number(bars[exitIndex].time),
        side,
        entryPrice: position.entryPrice,
        exitPrice,
        reason,
        feeBps: settings.costBps,
        netReturn,
        grossReturn,
        equity,
      });
      equityPoints.push({ time: Number(bars[exitIndex].time), value: equity * 100 });
      position = null;
    };

    for (let index = replayStart; index < bars.length; index += 1) {
      const openPrice = Number(bars[index].open);
      if (position && pendingExit && openPrice > 0) {
        closeTrade(index, openPrice, "5m_flip");
        pendingExit = false;
      }
      if (!position && pendingSide !== 0 && openPrice > 0) {
        const signal = byIndex.get(index - 1);
        position = {
          side: pendingSide,
          entryIndex: index,
          entryPrice: openPrice,
          entryTime: Number(bars[index].time),
          signalIndex: signal.signal_index,
          signalTime: signal.time,
        };
        pendingSide = 0;
      }
      const signal = byIndex.get(index);
      if (position && settings.use5mExit && Number(built.sign5m[index]) !== position.side) pendingExit = true;
      if (signal && !position) pendingSide = signal.side;
      else if (signal && pendingExit && signal.side !== (position ? position.side : 0)) pendingSide = signal.side;
    }
    if (position && bars.length - 1 >= position.entryIndex) closeTrade(bars.length - 1, Number(bars[bars.length - 1].close), "data_end");
    const sliced = bars.slice(replayStart);
    const firstTime = Number(sliced[0]?.time || 0);
    const lastTime = Number(sliced[sliced.length - 1]?.time || firstTime);
    const days = sliced.length >= 2 ? Math.max(1 / 288, (lastTime - firstTime) / 86400) : 1;
    const nets = trades.map((trade) => trade.netReturn * 10000);
    const grosses = trades.map((trade) => trade.grossReturn * 10000);
    const wins = trades.filter((trade) => trade.netReturn > 0).length;
    return {
      settings,
      frame: built,
      replayStart,
      entrySignals: signals,
      trades,
      equityPoints,
      summary: {
        entrySignals: signals.length,
        trades: trades.length,
        wins,
        winRatePct: trades.length ? wins / trades.length * 100 : null,
        returnPct: (equity - 1) * 100,
        maxDrawdownPct: maxDrawdown * 100,
        profitFactor: grossLoss > 0 ? grossProfit / grossLoss : (grossProfit > 0 ? Infinity : 0),
        meanNetBps: nets.length ? nets.reduce((sum, value) => sum + value, 0) / nets.length : 0,
        meanGrossBps: grosses.length ? grosses.reduce((sum, value) => sum + value, 0) / grosses.length : 0,
        tradesPerWeek: trades.length / (days / 7),
        days,
      },
    };
  }

  function kst(time) {
    if (!finite(time)) return "—";
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
    }).format(new Date(Number(time) * 1000)).replace(",", "");
  }

  function conditionState(enabled, available, pass) {
    if (!enabled) return { text: "OFF", className: "off" };
    if (!available) return { text: "UNAVAILABLE", className: "wait" };
    return { text: pass ? "PASS" : "WAITING", className: pass ? "" : "wait" };
  }

  function signWord(sign) {
    if (sign > 0) return "UP";
    if (sign < 0) return "DOWN";
    return "FLAT";
  }

  class MtfAlignmentTab {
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
          #tabContentReversalTransformer .rtHeader,#tabContentReversalTransformer .rtChartTitle{display:flex;justify-content:space-between;gap:8px;align-items:flex-start;flex-wrap:wrap}
          #tabContentReversalTransformer .rtTitle{margin:0;font-size:18px}.rtSub{color:#64748b;font-size:10px;line-height:1.45;margin-top:3px}
          #tabContentReversalTransformer .rtBadge{border-radius:999px;padding:5px 8px;background:#fef2f2;color:#b91c1c;border:1px solid #fecaca;font-size:9px;font-weight:900}
          #tabContentReversalTransformer .rtWarning{margin-top:7px;padding:8px;border-radius:6px;background:#fff7ed;border:1px solid #fdba74;color:#9a3412;font-size:10px;font-weight:750;line-height:1.45}
          #tabContentReversalTransformer .rtControls{display:flex;gap:var(--rt-gap);align-items:end;flex-wrap:wrap;margin-top:8px}
          #tabContentReversalTransformer .rtField{display:flex;flex-direction:column;gap:2px;min-width:92px}#tabContentReversalTransformer .rtField label{color:#64748b;font-size:8.5px;font-weight:900;text-transform:uppercase;display:flex;gap:4px;align-items:center}
          #tabContentReversalTransformer input[type=number]{height:29px;border:1px solid #cbd5e1;border-radius:5px;padding:0 6px;font-size:10px;font-weight:750;width:78px;background:#fff}
          #tabContentReversalTransformer input[type=checkbox]{width:14px;height:14px;min-width:14px;margin:0;accent-color:#7c3aed}
          #tabContentReversalTransformer .rtBtn{height:29px;border:1px solid #cbd5e1;border-radius:5px;background:#fff;color:#334155;font-size:9.5px;font-weight:850;padding:0 9px;cursor:pointer}
          #tabContentReversalTransformer .rtKpis{display:grid;grid-template-columns:repeat(8,minmax(0,1fr));gap:var(--rt-gap);margin-top:var(--rt-gap)}.rtKpi{border:1px solid #e2e8f0;border-radius:6px;background:#f8fafc;padding:7px}.rtKpi span{color:#64748b;font-size:8px;font-weight:900;text-transform:uppercase;display:block}.rtKpi strong{display:block;margin-top:2px;font-size:15px}
          #tabContentReversalTransformer .rtFrozen{display:grid;grid-template-columns:1fr 1fr;gap:var(--rt-gap);margin-top:var(--rt-gap)}.rtFrozen article{border:1px solid #e2e8f0;border-radius:8px;padding:8px;background:#f8fafc}.rtFrozen h3{margin:0;font-size:12px}.rtFrozen p{margin:4px 0 0;color:#334155;font-size:11px;line-height:1.45}
          #tabContentReversalTransformer .rtGrid{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(300px,.8fr);gap:var(--rt-gap);margin-top:var(--rt-gap)}
          #tabContentReversalTransformer .rtChartTitle{align-items:center;margin-bottom:5px}.rtChartTitle strong{font-size:11.5px}.rtChartTitle span{color:#64748b;font-size:9px}
          #rtPriceChart{height:420px}#rtSignChart{height:150px;margin-top:5px}#rtEquityChart{height:180px}
          #tabContentReversalTransformer .rtCond{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px;padding:6px 0;border-bottom:1px solid #eef2f7;align-items:center;font-size:10px}.rtCond small{display:block;color:#64748b;margin-top:2px;line-height:1.35}
          #tabContentReversalTransformer .rtState{border-radius:999px;padding:3px 6px;font-size:8px;font-weight:900;background:#dcfce7;color:#047857;white-space:nowrap}.rtState.wait{background:#fef3c7;color:#92400e}.rtState.off{background:#e2e8f0;color:#475569}.rtState.meta{background:#ede9fe;color:#6d28d9}
          #tabContentReversalTransformer table{width:100%;border-collapse:collapse;font-size:9.5px;font-variant-numeric:tabular-nums}th{text-align:left;color:#64748b;font-size:8px;text-transform:uppercase;padding:6px;border-bottom:1px solid #cbd5e1;white-space:nowrap}td{padding:6px;border-bottom:1px solid #eef2f7;white-space:nowrap}.rtTableWrap{overflow:auto;max-height:280px;border:1px solid #e2e8f0;border-radius:6px;margin-top:6px}.rtSource{color:#64748b;font-size:8.5px;line-height:1.45;margin-top:7px}.rtError{padding:9px;border:1px solid #fecaca;background:#fef2f2;color:#b91c1c;border-radius:6px;font-size:10px;font-weight:750}
          @media(max-width:1100px){#tabContentReversalTransformer .rtGrid,#tabContentReversalTransformer .rtFrozen{display:block}#tabContentReversalTransformer .rtGrid>*+*,#tabContentReversalTransformer .rtFrozen>*+*{margin-top:var(--rt-gap)}#tabContentReversalTransformer .rtKpis{grid-template-columns:repeat(4,minmax(0,1fr))}}
          @media(max-width:700px){#tabContentReversalTransformer .rtKpis{grid-template-columns:repeat(2,minmax(0,1fr))}#rtPriceChart{height:340px}}
        </style>
        <section class="rtPanel">
          <div class="rtHeader"><div><h2 class="rtTitle">ETH 5m / 1h / 1D Alignment</h2><div class="rtSub">Completed candles only · go with the direction when all three agree · paper replay</div></div><span class="rtBadge">RESEARCH ONLY · NOT LIVE ELIGIBLE</span></div>
          <div class="rtWarning" id="rtWarning">Loading the pre-specified alignment tape…</div>
          <div class="rtFrozen" id="rtFrozen"><article><h3>Development</h3><p id="rtDevScore">Loading…</p></article><article><h3>Untouched holdout from 2026-06-01</h3><p id="rtHoldScore">Loading…</p></article></div>
          <div class="rtControls">
            <div class="rtField"><label for="rtMa">MA length, all three</label><input id="rtMa" type="number" min="2" max="200" step="1"></div>
            <div class="rtField"><label><input id="rtUse5" type="checkbox"> 5m sign</label><span class="rtSub">Entry gate</span></div>
            <div class="rtField"><label><input id="rtUse1h" type="checkbox"> 1h sign</label><span class="rtSub">Entry gate</span></div>
            <div class="rtField"><label><input id="rtUse1d" type="checkbox"> 1D sign</label><span class="rtSub">Entry gate</span></div>
            <div class="rtField"><label><input id="rtUseLong" type="checkbox"> Longs</label><span class="rtSub">All gates up</span></div>
            <div class="rtField"><label><input id="rtUseShort" type="checkbox"> Shorts</label><span class="rtSub">All gates down</span></div>
            <div class="rtField"><label><input id="rtUseExit" type="checkbox"> Exit on 5m flip</label><span class="rtSub">Next 5m open</span></div>
            <div class="rtField"><label for="rtCost">Round-trip cost bp</label><input id="rtCost" type="number" min="0" max="50" step="0.1"></div>
            <button id="rtReset" class="rtBtn" type="button">Reset shipped defaults</button><button id="rtRetry" class="rtBtn" type="button" style="display:none">Retry data</button>
          </div>
          <div id="rtError" style="display:none;margin-top:7px"></div>
          <div class="rtKpis"><div class="rtKpi"><span>Loaded mean net</span><strong id="rtMean">—</strong></div><div class="rtKpi"><span>Loaded / week</span><strong id="rtPace">—</strong></div><div class="rtKpi"><span>Loaded return</span><strong id="rtReturn">—</strong></div><div class="rtKpi"><span>Profit factor</span><strong id="rtPf">—</strong></div><div class="rtKpi"><span>Max drawdown</span><strong id="rtDrawdown">—</strong></div><div class="rtKpi"><span>Entry signals</span><strong id="rtSignals">—</strong></div><div class="rtKpi"><span>Simulated fills</span><strong id="rtTrades">—</strong></div><div class="rtKpi"><span>Win rate</span><strong id="rtWinRate">—</strong></div></div>
        </section>
        <section class="rtPanel" style="margin-top:var(--rt-gap)">
          <div class="rtChartTitle"><strong>Actual strategy structure</strong><span>0 trainable parameters · close versus MA on each completed timeframe</span></div>
          <div class="rtSub">A 5-minute bar emits a signal only when every enabled timeframe has the same nonzero sign. The 1-hour and 1-day bars must already be closed. The fill is the next 5-minute open. An open fill hides nothing: later aligned bars stay in the signal list. The exit is the next open after the 5-minute sign disagrees. The daily sign blocks the other direction and does not close the trade by itself.</div>
        </section>
        <div class="rtGrid"><section class="rtPanel"><div class="rtChartTitle"><strong>Loaded 30-day ETH 5m tape</strong><span id="rtPriceSource">Loading…</span></div><div id="rtPriceChart"></div><div class="rtChartTitle" style="margin-top:6px"><strong>Completed signs · 5m, 1h, 1D</strong><span>Up = +1, down = −1. Lines sit on top of each other when aligned.</span></div><div id="rtSignChart"></div></section>
          <aside><section class="rtPanel"><div class="rtChartTitle"><strong>Latest replay condition states</strong><span id="rtLatestCaption">PAPER</span></div>
            <div class="rtCond"><div><strong>5m close vs MA</strong><small id="rt5State">Waiting for tape</small></div><span id="rt5Badge" class="rtState wait">UNAVAILABLE</span></div>
            <div class="rtCond"><div><strong>1h close vs MA</strong><small id="rt1hState">Waiting for tape</small></div><span id="rt1hBadge" class="rtState wait">UNAVAILABLE</span></div>
            <div class="rtCond"><div><strong>1D close vs MA</strong><small id="rt1dState">Waiting for tape</small></div><span id="rt1dBadge" class="rtState wait">UNAVAILABLE</span></div>
            <div class="rtCond"><div><strong>Aligned entry</strong><small id="rtAlignState">Waiting for tape</small></div><span id="rtAlignBadge" class="rtState wait">UNAVAILABLE</span></div>
            <div class="rtCond"><div><strong>5m exit</strong><small id="rtExitState">N/A without an open replay position</small></div><span id="rtExitBadge" class="rtState meta">N/A</span></div>
            <div class="rtSource" id="rtSource">Source metadata will appear after loading.</div>
          </section><section class="rtPanel" style="margin-top:var(--rt-gap)"><div class="rtChartTitle"><strong>Loaded-tape equity · initial 100</strong><span id="rtEquityCaption">1×</span></div><div id="rtEquityChart"></div></section></aside></div>
        <div class="rtGrid"><section class="rtPanel"><div class="rtChartTitle"><strong>Development folds and the untouched holdout</strong><span>Control edits do not rewrite this table.</span></div><div class="rtTableWrap" style="max-height:none"><table><thead><tr><th>Fold</th><th>Start KST</th><th>Signals</th><th>Fills</th><th>/week</th><th>Gross bp</th><th>Net bp</th><th>Return</th></tr></thead><tbody id="rtFoldRows"><tr><td colspan="8">Loading…</td></tr></tbody></table></div></section>
          <section class="rtPanel"><div class="rtChartTitle"><strong>Simulated fills on the loaded tape</strong><span>Separate from the signal on every aligned bar</span></div><div class="rtTableWrap"><table><thead><tr><th>Entry KST</th><th>Side</th><th>Exit</th><th>Gross bp</th><th>Net bp</th><th>Equity</th></tr></thead><tbody id="rtTradeRows"><tr><td colspan="6">Loading…</td></tr></tbody></table></div></section></div>`;
      this.populateControls();
      this.bindControls();
      globalThis.addEventListener?.("resize", this.resizeHandler);
    }

    populateControls() {
      const set = (id, value) => { const node = document.getElementById(id); if (node) node.value = value; };
      const check = (id, value) => { const node = document.getElementById(id); if (node) node.checked = Boolean(value); };
      set("rtMa", this.settings.maPeriod);
      set("rtCost", this.settings.costBps);
      [["rtUse5", "use5m"], ["rtUse1h", "use1h"], ["rtUse1d", "use1d"], ["rtUseLong", "useLong"], ["rtUseShort", "useShort"], ["rtUseExit", "use5mExit"]].forEach(([id, key]) => check(id, this.settings[key]));
    }

    readControls() {
      const value = (id, fallback) => Number(document.getElementById(id)?.value ?? fallback);
      const checked = (id) => Boolean(document.getElementById(id)?.checked);
      return normalizeSettings({
        maPeriod: value("rtMa", 20), costBps: value("rtCost", 0.5),
        use5m: checked("rtUse5"), use1h: checked("rtUse1h"), use1d: checked("rtUse1d"),
        useLong: checked("rtUseLong"), useShort: checked("rtUseShort"), use5mExit: checked("rtUseExit"),
      });
    }

    bindControls() {
      ["rtMa", "rtCost", "rtUse5", "rtUse1h", "rtUse1d", "rtUseLong", "rtUseShort", "rtUseExit"].forEach((id) => {
        const node = document.getElementById(id);
        node?.addEventListener(node.type === "number" ? "input" : "change", () => {
          this.settings = this.readControls(); this.saveSettings(); this.renderReplay();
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
        const response = await fetch(`${ARTIFACT_URL}?v=${force ? Date.now() : "20261201-mtf-alignment"}`, { cache: "no-store", signal: controller.signal });
        if (!response.ok) throw new Error(`Research artifact HTTP ${response.status}`);
        const artifact = await response.json();
        if (artifact.schema_version !== 1 || artifact.interval !== "5m" || !Array.isArray(artifact.bars_5m) || artifact.bars_5m.length < 100) throw new Error("Alignment artifact is incomplete");
        this.artifact = artifact; this.loaded = true; this.errors = {};
        this.initCharts(); this.renderStatic(); this.renderFoldTable(); this.renderReplay();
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
      const priceHost = document.getElementById("rtPriceChart"); const signHost = document.getElementById("rtSignChart"); const equityHost = document.getElementById("rtEquityChart");
      if (!priceHost || !signHost || !equityHost) return;
      this.priceChart = LightweightCharts.createChart(priceHost, this.chartOptions(priceHost, 420));
      this.priceSeries = this.priceChart.addCandlestickSeries({ upColor: "#16a34a", downColor: "#dc2626", borderVisible: false, wickUpColor: "#16a34a", wickDownColor: "#dc2626" });
      this.signChart = LightweightCharts.createChart(signHost, this.chartOptions(signHost, 150));
      this.sign5Series = this.signChart.addLineSeries({ color: "#0284c7", lineWidth: 2, title: "5m", priceLineVisible: false });
      this.sign1hSeries = this.signChart.addLineSeries({ color: "#7c3aed", lineWidth: 2, title: "1h", priceLineVisible: false });
      this.sign1dSeries = this.signChart.addLineSeries({ color: "#d97706", lineWidth: 2, title: "1D", priceLineVisible: false });
      this.equityChart = LightweightCharts.createChart(equityHost, this.chartOptions(equityHost, 180));
      this.equitySeries = this.equityChart.addLineSeries({ color: "#0f766e", lineWidth: 2, priceLineVisible: false });
      this.linkedCharts = [this.priceChart, this.signChart];
      this.linkedCharts.forEach((chart) => chart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
        if (!range || this.rangeSyncing) return;
        this.rangeSyncing = true;
        this.linkedCharts.forEach((other) => { if (other !== chart) other.timeScale().setVisibleLogicalRange(range); });
        this.rangeSyncing = false;
      }));
    }

    scoreLine(row) {
      if (!row) return "—";
      const pf = row.profit_factor === null || row.profit_factor === undefined ? "∞" : Number(row.profit_factor).toFixed(2);
      return `${Number(row.trades).toLocaleString()} fills · ${Number(row.trades_per_week).toFixed(1)}/week · gross ${signed(row.mean_gross_bps, 2)} bp · net ${signed(row.mean_net_bps, 2)} bp · return ${signed(row.return_pct, 2, "%")} · drawdown −${Number(row.max_drawdown_pct).toFixed(1)}% · win ${row.win_rate_pct === null ? "—" : `${Number(row.win_rate_pct).toFixed(1)}%`} · PF ${pf}`;
    }

    renderStatic() {
      const dev = document.getElementById("rtDevScore"); const hold = document.getElementById("rtHoldScore");
      if (dev) dev.textContent = this.scoreLine(this.artifact.development);
      if (hold) hold.textContent = this.scoreLine(this.artifact.holdout);
      const warning = document.getElementById("rtWarning");
      if (warning) warning.textContent = this.artifact.disclosure || "";
      const source = this.artifact.source || {};
      document.getElementById("rtSource").textContent = `${this.artifact.venue} Full 5m bars ${Number(source.bars_5m || 0).toLocaleString()}, ${kst(source.first_time)} → ${kst(source.last_time)} KST. Loaded replay starts ${kst(source.replay_start_time)} KST. No account or order path.`;
    }

    renderFoldTable() {
      const body = document.getElementById("rtFoldRows"); if (!body || !this.artifact) return;
      const rows = [...(this.artifact.folds || []), this.artifact.holdout].filter(Boolean);
      body.innerHTML = rows.map((fold) => `<tr><td>${esc(fold.label)}</td><td>${kst(fold.start_time)}</td><td>${Number(fold.entry_signals).toLocaleString()}</td><td>${Number(fold.trades).toLocaleString()}</td><td>${Number(fold.trades_per_week).toFixed(1)}</td><td>${signed(fold.mean_gross_bps, 2)}</td><td style="color:${Number(fold.mean_net_bps) >= 0 ? "#047857" : "#b91c1c"};font-weight:800">${signed(fold.mean_net_bps, 2)}</td><td style="color:${Number(fold.return_pct) >= 0 ? "#047857" : "#b91c1c"};font-weight:800">${signed(fold.return_pct, 2, "%")}</td></tr>`).join("");
    }

    setBadge(id, state) {
      const node = document.getElementById(id); if (!node) return;
      node.textContent = state.text; node.className = `rtState ${state.className}`.trim();
    }

    renderReplay() {
      if (!this.artifact) return;
      this.replay = runReplay(this.artifact, this.settings);
      const summary = this.replay.summary;
      const put = (id, value, color) => { const node = document.getElementById(id); if (node) { node.textContent = value; if (color) node.style.color = color; } };
      put("rtMean", signed(summary.meanNetBps, 2, " bp"), summary.meanNetBps >= 0 ? "#047857" : "#b91c1c");
      put("rtPace", summary.tradesPerWeek.toFixed(1));
      put("rtReturn", signed(summary.returnPct, 2, "%"), summary.returnPct >= 0 ? "#047857" : "#b91c1c");
      put("rtPf", Number.isFinite(summary.profitFactor) ? summary.profitFactor.toFixed(2) : "∞", summary.profitFactor >= 1 ? "#047857" : "#b91c1c");
      put("rtDrawdown", `−${summary.maxDrawdownPct.toFixed(2)}%`);
      put("rtSignals", summary.entrySignals.toLocaleString());
      put("rtTrades", summary.trades.toLocaleString());
      put("rtWinRate", summary.winRatePct === null ? "—" : `${summary.winRatePct.toFixed(1)}%`);
      const caption = document.getElementById("rtEquityCaption");
      if (caption) caption.textContent = `1× · cost ${this.settings.costBps.toFixed(1)} bp · loaded 30 days`;
      this.renderConditions(); this.renderCharts(); this.renderTrades();
      globalThis.updateMainTabLoading?.("reversaltransformer");
    }

    renderConditions() {
      const bars = this.replay.frame.bars5m;
      const index = bars.length - 1;
      const bar = bars[index]; if (!bar) return;
      const close = Number(bar.close);
      const describe = (sign, series, label) => {
        const cursor = this.latestSource(series, bar.close_time);
        const source = cursor.bar;
        const available = cursor.index >= this.settings.maPeriod - 1 && source;
        const ma = available ? series.slice(cursor.index - this.settings.maPeriod + 1, cursor.index + 1).reduce((sum, item) => sum + Number(item.close), 0) / this.settings.maPeriod : null;
        return { sign, available: Boolean(available), ma, time: source?.close_time, close: source ? Number(source.close) : null };
      };
      const five = { sign: this.replay.frame.sign5m[index], available: index >= this.settings.maPeriod - 1, time: bar.close_time, close };
      const hour = describe(this.replay.frame.sign1h[index], this.replay.frame.bars1h);
      const day = describe(this.replay.frame.sign1d[index], this.replay.frame.bars1d);
      const text = (row, enabled) => `PAPER ${kst(row.time)} KST · close ${row.close === null ? "—" : row.close.toFixed(2)} · ${signWord(row.sign)}`;
      document.getElementById("rt5State").textContent = text(five);
      document.getElementById("rt1hState").textContent = text(hour);
      document.getElementById("rt1dState").textContent = text(day);
      this.setBadge("rt5Badge", conditionState(this.settings.use5m, five.available, five.sign !== 0));
      this.setBadge("rt1hBadge", conditionState(this.settings.use1h, hour.available, hour.sign !== 0));
      this.setBadge("rt1dBadge", conditionState(this.settings.use1d, day.available, day.sign !== 0));
      const gates = [];
      if (this.settings.use5m) gates.push(five.sign);
      if (this.settings.use1h) gates.push(hour.sign);
      if (this.settings.use1d) gates.push(day.sign);
      const aligned = gates.length && gates.every((sign) => sign === 1) ? 1 : (gates.length && gates.every((sign) => sign === -1) ? -1 : 0);
      const sideOn = aligned > 0 ? this.settings.useLong : aligned < 0 ? this.settings.useShort : true;
      document.getElementById("rtAlignState").textContent = gates.length ? `PAPER · ${signWord(aligned)} · enabled signs ${gates.map(signWord).join(" / ")}` : "All timeframe gates are off";
      this.setBadge("rtAlignBadge", conditionState(sideOn && gates.length > 0, gates.length > 0, aligned !== 0));
      const openTrade = this.replay.trades.find((trade) => trade.entryIndex <= index && trade.exitIndex > index);
      document.getElementById("rtExitState").textContent = this.settings.use5mExit ? (openTrade ? `PAPER · exit when the 5m sign leaves ${signWord(openTrade.side)}` : "N/A without an open replay position") : "Disabled in replay";
      this.setBadge("rtExitBadge", this.settings.use5mExit ? { text: openTrade ? "ACTIVE" : "N/A", className: openTrade ? "" : "meta" } : { text: "OFF", className: "off" });
      document.getElementById("rtLatestCaption").textContent = `PAPER · ${kst(bar.close_time)} KST`;
    }

    latestSource(series, decisionClose) {
      let cursor = -1;
      while (cursor + 1 < series.length && Number(series[cursor + 1].close_time) <= Number(decisionClose)) cursor += 1;
      return { index: cursor, bar: cursor >= 0 ? series[cursor] : null };
    }

    renderCharts() {
      if (!this.priceSeries) return;
      const start = this.replay.replayStart;
      const bars = this.replay.frame.bars5m.slice(start).map((bar) => ({ time: Number(bar.time), open: Number(bar.open), high: Number(bar.high), low: Number(bar.low), close: Number(bar.close) }));
      this.priceSeries.setData(bars);
      const points = (key) => this.replay.frame.bars5m.slice(start).map((bar, offset) => ({ time: Number(bar.time), value: Number(this.replay.frame[key][start + offset]) }));
      this.sign5Series.setData(points("sign5m"));
      this.sign1hSeries.setData(points("sign1h"));
      this.sign1dSeries.setData(points("sign1d"));
      const visible = Math.min(288, bars.length);
      this.priceChart.timeScale().setVisibleLogicalRange({ from: Math.max(0, bars.length - visible), to: bars.length + 4 });
      document.getElementById("rtPriceSource").textContent = `${bars.length.toLocaleString()} completed 5m bars · ${kst(bars[0]?.time)} → ${kst(bars[bars.length - 1]?.time)} KST`;
      const fills = new Map(this.replay.trades.map((trade) => [trade.signalIndex, trade]));
      const markers = [];
      this.replay.entrySignals.forEach((signal) => {
        const filled = fills.get(signal.signal_index);
        const long = signal.side === 1;
        markers.push({ time: signal.time, position: long ? "belowBar" : "aboveBar", shape: long ? "arrowUp" : "arrowDown", color: filled ? (long ? "#15803d" : "#b91c1c") : (long ? "#86efac" : "#fecaca"), text: filled ? (long ? "FILL L" : "FILL S") : "" });
      });
      this.replay.trades.forEach((trade) => markers.push({ time: trade.exitTime, position: trade.side === 1 ? "aboveBar" : "belowBar", shape: "circle", color: trade.netReturn >= 0 ? "#0f766e" : "#d97706", text: `${trade.reason === "5m_flip" ? "FLIP" : "END"} ${signed(trade.netReturn * 10000, 1, "bp")}` }));
      markers.sort((a, b) => a.time - b.time || String(a.text).localeCompare(String(b.text)));
      this.priceSeries.setMarkers(markers);
      const equity = this.replay.equityPoints.length > 1 ? this.replay.equityPoints : [{ time: bars[0].time, value: 100 }, { time: bars[bars.length - 1].time, value: 100 }];
      this.equitySeries.setData(equity);
      this.equityChart.timeScale().fitContent();
    }

    renderTrades() {
      const body = document.getElementById("rtTradeRows"); if (!body) return;
      if (!this.replay.trades.length) { body.innerHTML = `<tr><td colspan="6" style="color:#92400e">No simulated fills. Independent condition matches: ${this.replay.summary.entrySignals.toLocaleString()}.</td></tr>`; return; }
      const rows = this.replay.trades.slice().reverse().slice(0, 200);
      const note = this.replay.trades.length > rows.length ? `<tr><td colspan="6">Showing the latest ${rows.length} of ${this.replay.trades.length.toLocaleString()} fills.</td></tr>` : "";
      body.innerHTML = note + rows.map((trade) => `<tr><td>${kst(trade.entryTime)}</td><td style="color:${trade.side === 1 ? "#047857" : "#b91c1c"};font-weight:850">${trade.side === 1 ? "LONG" : "SHORT"}</td><td>${esc(trade.reason)} ${kst(trade.exitTime)}</td><td>${signed(trade.grossReturn * 10000, 2)}</td><td style="color:${trade.netReturn >= 0 ? "#047857" : "#b91c1c"};font-weight:800">${signed(trade.netReturn * 10000, 2)}</td><td>${trade.equity.toFixed(4)}</td></tr>`).join("");
    }

    resize() {
      const apply = (chart, id, height) => { const host = document.getElementById(id); if (chart && host?.clientWidth) chart.applyOptions({ width: Math.max(320, host.clientWidth), height }); };
      apply(this.priceChart, "rtPriceChart", globalThis.innerWidth < 700 ? 340 : 420);
      apply(this.signChart, "rtSignChart", 150);
      apply(this.equityChart, "rtEquityChart", 180);
    }

    onTabActivated() { this.mount(); this.resize(); if (!this.loaded && !this.loading) this.loadArtifact(); }
    onTabDeactivated() {}
  }

  const instance = new MtfAlignmentTab();
  instance.DEFAULT_SETTINGS = DEFAULT_SETTINGS;
  instance.normalizeSettings = normalizeSettings;
  instance.fromArtifactSettings = fromArtifactSettings;
  instance.maSigns = maSigns;
  instance.alignSigns = alignSigns;
  instance.evaluateEntrySignals = (artifact, settings) => evaluateEntrySignals(artifact, settings).signals;
  instance.runReplay = runReplay;
  return instance;
});
