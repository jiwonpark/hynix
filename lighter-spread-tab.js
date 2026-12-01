(function (root, factory) {
  const instance = factory();
  if (typeof module === "object" && module.exports) module.exports = instance;
  if (root) root.lighterSpreadTab = instance;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const STORAGE_KEY = "skhynix_lighter_spread_v1";
  const ARTIFACT_URL = "lighter-spread-skim.json";
  const DEFAULT_SETTINGS = Object.freeze({
    maxSpreadAgeMs: 1000,
    maxSpreadBp: 3,
    entryRestMs: 1000,
    scratchMs: 3000,
    takerDelayMs: 300,
    joinDelayMs: 0,
    queueMode: "through",
    useLong: true,
    useShort: true,
    makerFeeBps: 0,
    takerFeeBps: 0,
    leverage: 1,
  });

  const finite = (value) => value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));
  const clamp = (value, low, high) => Math.min(high, Math.max(low, Number(value)));
  const signed = (value, digits = 2, suffix = "") => `${Number(value) >= 0 ? "+" : ""}${Number(value).toFixed(digits)}${suffix}`;
  const esc = (value) => String(value ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function normalizeSettings(raw) {
    const merged = { ...DEFAULT_SETTINGS, ...(raw || {}) };
    const mode = merged.queueMode === "touch" ? "touch" : "through";
    return {
      maxSpreadAgeMs: Math.round(clamp(merged.maxSpreadAgeMs, 0, 60000)),
      maxSpreadBp: clamp(merged.maxSpreadBp, 0.01, 50),
      entryRestMs: Math.round(clamp(merged.entryRestMs, 0, 120000)),
      scratchMs: Math.round(clamp(merged.scratchMs, 0, 120000)),
      takerDelayMs: Math.round(clamp(merged.takerDelayMs, 0, 10000)),
      joinDelayMs: Math.round(clamp(merged.joinDelayMs, 0, 10000)),
      queueMode: mode,
      useLong: merged.useLong !== false,
      useShort: merged.useShort !== false,
      makerFeeBps: clamp(merged.makerFeeBps, 0, 50),
      takerFeeBps: clamp(merged.takerFeeBps, 0, 50),
      leverage: Math.round(clamp(merged.leverage, 1, 5) * 100) / 100,
    };
  }

  function fromArtifactSettings(raw) {
    const source = raw || {};
    return normalizeSettings({
      maxSpreadAgeMs: source.max_spread_age_ms,
      maxSpreadBp: source.max_spread_bp,
      entryRestMs: source.entry_rest_ms,
      scratchMs: source.scratch_ms,
      takerDelayMs: source.taker_delay_ms,
      joinDelayMs: source.join_delay_ms,
      queueMode: source.queue_mode,
      useLong: source.use_long,
      useShort: source.use_short,
      makerFeeBps: source.maker_fee_bps,
      takerFeeBps: source.taker_fee_bps,
      leverage: source.leverage,
    });
  }

  function parsePrints(artifact) {
    return (artifact?.prints || []).map((row) => ({
      time: Number(row[0]),
      price: Number(row[1]),
      makerAsk: Boolean(row[2]),
      tradeId: Number(row[3] || 0),
    })).filter((row) => row.price > 0 && row.time > 0)
      .sort((a, b) => a.time - b.time || a.tradeId - b.tradeId);
  }

  function quoteAt(trades, settings) {
    let lastBidTime = null;
    let lastBid = null;
    let lastAskTime = null;
    let lastAsk = null;
    return trades.map((trade) => {
      let oppositeTime;
      let bid;
      let ask;
      if (trade.makerAsk) {
        lastAskTime = trade.time;
        lastAsk = trade.price;
        oppositeTime = lastBidTime;
        bid = lastBid;
        ask = lastAsk;
      } else {
        lastBidTime = trade.time;
        lastBid = trade.price;
        oppositeTime = lastAskTime;
        bid = lastBid;
        ask = lastAsk;
      }
      if (oppositeTime === null || bid === null || ask === null) return null;
      if (trade.time - oppositeTime > settings.maxSpreadAgeMs || !(ask > bid)) return null;
      const mid = (ask + bid) / 2;
      const spreadBp = (ask - bid) / mid * 10000;
      if (!(spreadBp > 0 && spreadBp <= settings.maxSpreadBp)) return null;
      return { bid, ask, spreadBp };
    });
  }

  function evaluateEntrySignals(trades, settings) {
    const normalized = normalizeSettings(settings);
    if (!normalized.useLong && !normalized.useShort) return [];
    const quotes = quoteAt(trades, normalized);
    const signals = [];
    trades.forEach((trade, index) => {
      const quote = quotes[index];
      if (!quote) return;
      const side = trade.makerAsk ? -1 : 1;
      if (side === 1 && !normalized.useLong) return;
      if (side === -1 && !normalized.useShort) return;
      signals.push({
        signalIndex: index,
        time: trade.time,
        side,
        limit: side === -1 ? quote.ask : quote.bid,
        target: side === -1 ? quote.bid : quote.ask,
        spreadBp: quote.spreadBp,
      });
    });
    return signals;
  }

  function crossed(price, limit, side, mode) {
    if (mode === "touch") return side === 1 ? price <= limit : price >= limit;
    return side === 1 ? price < limit : price > limit;
  }

  function entryHit(trade, order, mode) {
    const sell = !trade.makerAsk;
    if (order.side === 1) return sell && crossed(trade.price, order.limit, 1, mode);
    return !sell && crossed(trade.price, order.limit, -1, mode);
  }

  function targetHit(trade, position, mode) {
    const buy = trade.makerAsk;
    if (position.side === 1) return buy && crossed(trade.price, position.target, -1, mode);
    return !buy && crossed(trade.price, position.target, 1, mode);
  }

  function summarize(trades, signals, fills, equity, maxDrawdown, grossProfit, grossLoss) {
    const spanMs = trades.length >= 2 ? Math.max(1, trades[trades.length - 1].time - trades[0].time) : 1;
    const days = spanMs / 86400000;
    const nets = fills.map((row) => row.netReturn * 10000);
    const grosses = fills.map((row) => row.grossReturn * 10000);
    const wins = fills.filter((row) => row.netReturn > 0).length;
    return {
      prints: trades.length,
      entrySignals: signals.length,
      trades: fills.length,
      wins,
      targets: fills.filter((row) => row.reason === "target").length,
      scratches: fills.filter((row) => row.reason === "scratch").length,
      winRatePct: fills.length ? wins / fills.length * 100 : null,
      returnPct: (equity - 1) * 100,
      maxDrawdownPct: maxDrawdown * 100,
      profitFactor: grossLoss > 0 ? grossProfit / grossLoss : (grossProfit > 0 ? Infinity : 0),
      meanNetBps: nets.length ? nets.reduce((sum, value) => sum + value, 0) / nets.length : 0,
      meanGrossBps: grosses.length ? grosses.reduce((sum, value) => sum + value, 0) / grosses.length : 0,
      tradesPerDay: days ? fills.length / days : 0,
      days,
      spanMs,
    };
  }

  function runReplay(artifact, rawSettings) {
    const settings = normalizeSettings(rawSettings);
    const trades = parsePrints(artifact);
    const signals = evaluateEntrySignals(trades, settings);
    const byIndex = new Map(signals.map((signal) => [signal.signalIndex, signal]));
    const fills = [];
    let equity = 1;
    let peak = 1;
    let maxDrawdown = 0;
    let grossProfit = 0;
    let grossLoss = 0;
    let pending = null;
    let position = null;

    function close(exitIndex, exitPrice, reason, exitKind) {
      const side = position.side;
      const entryPrice = position.entryPrice;
      const feeBps = settings.makerFeeBps + (exitKind === "maker" ? settings.makerFeeBps : settings.takerFeeBps);
      const netReturn = side * (exitPrice / entryPrice - 1) - feeBps / 10000;
      const applied = settings.leverage * netReturn;
      const starting = equity;
      equity = Math.max(0, starting * (1 + applied));
      const dollar = equity - starting;
      grossProfit += Math.max(0, dollar);
      grossLoss += Math.max(0, -dollar);
      peak = Math.max(peak, equity);
      if (peak > 0) maxDrawdown = Math.max(maxDrawdown, (peak - equity) / peak);
      fills.push({
        signalIndex: position.signalIndex,
        entryIndex: position.entryIndex,
        exitIndex,
        side,
        entryTime: position.entryTime,
        exitTime: trades[exitIndex].time,
        entryPrice,
        exitPrice,
        spreadBp: position.spreadBp,
        grossReturn: side * (exitPrice / entryPrice - 1),
        netReturn,
        equityReturn: applied,
        reason,
        equity,
      });
      position = null;
    }

    trades.forEach((trade, index) => {
      if (position) {
        const deadline = position.entryTime + settings.scratchMs + settings.takerDelayMs;
        if (trade.time >= deadline) close(index, trade.price, "scratch", "taker");
        else if (targetHit(trade, position, settings.queueMode)) close(index, position.target, "target", "maker");
      } else if (pending) {
        if (trade.time > pending.expire) pending = null;
        else if (trade.time >= pending.live && entryHit(trade, pending, settings.queueMode)) {
          position = {
            signalIndex: pending.signalIndex,
            entryIndex: index,
            side: pending.side,
            entryPrice: pending.limit,
            target: pending.target,
            entryTime: trade.time,
            spreadBp: pending.spreadBp,
          };
          pending = null;
        }
      }
      const signal = byIndex.get(index);
      if (signal && !position && !pending && equity > 0) {
        pending = {
          ...signal,
          live: signal.time + settings.joinDelayMs,
          expire: signal.time + settings.joinDelayMs + settings.entryRestMs,
        };
      }
    });
    if (position && trades.length) close(trades.length - 1, trades[trades.length - 1].price, "data_end", "taker");
    return { settings, trades, signals, fills, summary: summarize(trades, signals, fills, equity, maxDrawdown, grossProfit, grossLoss) };
  }

  function perfectCeiling(spreadBp, tripsPerDay, days, leverage) {
    const step = Number(leverage) * (Number(spreadBp) / 10000);
    const count = Number(tripsPerDay) * Number(days);
    if (step <= -1 || count < 0) return null;
    return (1 + step) ** count - 1;
  }

  function kst(time) {
    if (!finite(time)) return "—";
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
    }).format(new Date(Number(time))).replace(",", "");
  }

  function conditionState(enabled, available, pass) {
    if (!enabled) return { text: "OFF", className: "off" };
    if (!available) return { text: "UNAVAILABLE", className: "wait" };
    return { text: pass ? "PASS" : "WAITING", className: pass ? "" : "wait" };
  }

  class LighterSpreadTab {
    constructor() {
      this.mounted = false;
      this.loaded = false;
      this.loading = false;
      this.artifact = null;
      this.replay = null;
      this.errors = {};
      this.settings = this.loadSettings();
      this.priceChart = null;
      this.equityChart = null;
      this.priceSeries = null;
      this.equitySeries = null;
    }

    loadSettings() {
      try { return normalizeSettings(JSON.parse(globalThis.localStorage?.getItem(STORAGE_KEY) || "null") || undefined); }
      catch (_) { return normalizeSettings(); }
    }

    saveSettings() {
      try { globalThis.localStorage?.setItem(STORAGE_KEY, JSON.stringify(this.settings)); } catch (_) {}
    }

    mount(containerId = "tabContentLighterSpread") {
      if (this.mounted || typeof document === "undefined") return;
      const host = document.getElementById(containerId);
      if (!host) return;
      this.mounted = true;
      host.innerHTML = `
        <style>
          #tabContentLighterSpread{color:#0f172a}
          #tabContentLighterSpread .lsPanel{background:#fff;border:1px solid #dbe2e7;border-radius:9px;padding:10px;margin-top:8px}
          #tabContentLighterSpread .lsHeader,#tabContentLighterSpread .lsRow{display:flex;justify-content:space-between;gap:8px;align-items:flex-start;flex-wrap:wrap}
          #tabContentLighterSpread h2{margin:0;font-size:18px}
          #tabContentLighterSpread .lsBadge{background:#7c3aed;color:#fff;border-radius:999px;padding:4px 8px;font-size:11px;font-weight:800}
          #tabContentLighterSpread .lsWarn{background:#fff7ed;border:1px solid #fdba74;border-radius:8px;padding:8px 10px;font-size:12px;line-height:1.45;margin-top:8px}
          #tabContentLighterSpread .lsGrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:8px;margin-top:8px}
          #tabContentLighterSpread .lsKpi{background:#f8fafc;border-radius:8px;padding:8px}
          #tabContentLighterSpread .lsKpi b{display:block;font-size:16px;margin-top:2px}
          #tabContentLighterSpread label{font-size:11px;font-weight:700;color:#334155}
          #tabContentLighterSpread input,#tabContentLighterSpread select{width:100%;margin-top:3px}
          #tabContentLighterSpread .lsState{font-size:11px;font-weight:800}
          #tabContentLighterSpread .lsState.off{color:#64748b}
          #tabContentLighterSpread .lsState.wait{color:#b45309}
          #tabContentLighterSpread table{width:100%;border-collapse:collapse;font-size:12px}
          #tabContentLighterSpread th,#tabContentLighterSpread td{padding:4px 6px;border-bottom:1px solid #e2e8f0;text-align:right}
          #tabContentLighterSpread th:first-child,#tabContentLighterSpread td:first-child{text-align:left}
          #tabContentLighterSpread .lsSource{font-size:11px;color:#475569;line-height:1.4;margin-top:6px}
        </style>
        <div class="lsHeader"><div><h2>Lighter ETH Spread Skim</h2><div class="lsSource">Join the touch just printed. The other side of that spread is the target. Research replay only.</div></div><span class="lsBadge">RESEARCH ONLY · NOT LIVE ELIGIBLE</span></div>
        <div class="lsWarn" id="lsWarning">Loading the Lighter ETH trade tape…</div>
        <div class="lsGrid">
          <article class="lsKpi"><span>Scored tape</span><b id="lsScore">Loading…</b></article>
          <article class="lsKpi"><span>Perfect-fill ceiling</span><b id="lsCeiling">—</b><span id="lsCeilingNote">Arithmetic. Every trip keeps the full spread.</span></article>
        </div>
        <section class="lsPanel"><strong>Actual strategy structure</strong>
          <p class="lsSource">A Lighter ETH print quotes its side when the opposite print is still inside the age limit and the implied spread is inside the cap. The shipped queue is last-in-queue: the resting order fills only when a later print trades through that price. The maker target is the other touch from the signal. If it is still open at the scratch time plus the taker delay, the next print is a scratch. 0 trainable parameters. An open fill never hides a signal. One fill is open at a time.</p>
          <div class="lsGrid">
            <div><label for="lsAge">Opposite-touch age ms</label><input id="lsAge" type="number" min="0" max="60000" step="100"></div>
            <div><label for="lsCap">Quiet-book cap bp</label><input id="lsCap" type="number" min="0.01" max="50" step="0.01"></div>
            <div><label for="lsRest">Entry rest ms</label><input id="lsRest" type="number" min="0" max="120000" step="100"></div>
            <div><label for="lsScratch">Scratch ms</label><input id="lsScratch" type="number" min="0" max="120000" step="100"></div>
            <div><label for="lsDelay">Taker delay ms</label><input id="lsDelay" type="number" min="0" max="10000" step="50"></div>
            <div><label for="lsQueue">Queue</label><select id="lsQueue"><option value="through">Through, last in queue</option><option value="touch">Touch, first in queue</option></select></div>
            <div><label><input id="lsLong" type="checkbox"> Longs</label></div>
            <div><label><input id="lsShort" type="checkbox"> Shorts</label></div>
            <div><label for="lsMaker">Maker fee bp / side</label><input id="lsMaker" type="number" min="0" max="50" step="0.01"></div>
            <div><label for="lsTaker">Taker fee bp / side</label><input id="lsTaker" type="number" min="0" max="50" step="0.01"></div>
            <div><label for="lsLeverage">Replay leverage, max 5</label><input id="lsLeverage" type="number" min="1" max="5" step="0.5"></div>
            <div><button id="lsReset" type="button">Reset shipped defaults</button></div>
          </div>
        </section>
        <section class="lsPanel"><strong>Ceiling inputs</strong>
          <p class="lsSource">These boxes recompute only the arithmetic ceiling. They do not change the replay and they do not rewrite the scored tape.</p>
          <div class="lsGrid">
            <div><label for="lsCeilSpread">Spread bp</label><input id="lsCeilSpread" type="number" min="0.01" max="50" step="0.001"></div>
            <div><label for="lsTrips">Perfect trips / day</label><input id="lsTrips" type="number" min="1" max="5000" step="1" value="100"></div>
            <div><label for="lsDays">Days</label><input id="lsDays" type="number" min="1" max="365" step="1" value="30"></div>
            <div><label for="lsCeilLev">Ceiling leverage</label><input id="lsCeilLev" type="number" min="1" max="5" step="0.5" value="5"></div>
          </div>
        </section>
        <div class="lsGrid" id="lsKpis"></div>
        <section class="lsPanel"><div class="lsRow"><strong>Loaded Lighter ETH prints</strong><span id="lsChartCaption"></span></div><div id="lsPriceChart"></div></section>
        <section class="lsPanel"><div class="lsRow"><strong>Replay equity · initial 100</strong><span id="lsEquityCaption"></span></div><div id="lsEquityChart"></div>
          <div class="lsSource" id="lsSource">Source metadata will appear after loading.</div>
        </section>
        <section class="lsPanel"><strong>Latest print</strong><div id="lsConditions"></div></section>
        <section class="lsPanel"><div class="lsRow"><strong>Hours inside this tape</strong><span>Control edits do not rewrite this table.</span></div>
          <table><thead><tr><th>Hour KST</th><th>Fills</th><th>Net bp</th><th>Return</th></tr></thead><tbody id="lsHourRows"></tbody></table>
        </section>
        <section class="lsPanel"><strong>Simulated fills on the loaded tape</strong>
          <div style="overflow:auto;max-height:360px"><table><thead><tr><th>Entry KST</th><th>Side</th><th>Exit</th><th>Gross bp</th><th>Net bp</th><th>Equity</th></tr></thead><tbody id="lsTradeRows"></tbody></table></div>
        </section>`;
      this.bindControls();
      this.populateControls();
    }

    bindControls() {
      ["lsAge", "lsCap", "lsRest", "lsScratch", "lsDelay", "lsQueue", "lsLong", "lsShort", "lsMaker", "lsTaker", "lsLeverage"].forEach((id) => {
        const node = document.getElementById(id);
        const event = node?.type === "checkbox" || node?.tagName === "SELECT" ? "change" : "input";
        node?.addEventListener(event, () => { this.settings = this.readControls(); this.saveSettings(); this.renderReplay(); });
      });
      ["lsCeilSpread", "lsTrips", "lsDays", "lsCeilLev"].forEach((id) => {
        document.getElementById(id)?.addEventListener("input", () => this.renderCeiling());
      });
      document.getElementById("lsReset")?.addEventListener("click", () => {
        this.settings = fromArtifactSettings(this.artifact?.backtest_defaults);
        this.populateControls();
        this.saveSettings();
        this.renderReplay();
      });
    }

    populateControls() {
      const set = (id, value) => { const node = document.getElementById(id); if (node) node.value = value; };
      const check = (id, value) => { const node = document.getElementById(id); if (node) node.checked = Boolean(value); };
      set("lsAge", this.settings.maxSpreadAgeMs);
      set("lsCap", this.settings.maxSpreadBp);
      set("lsRest", this.settings.entryRestMs);
      set("lsScratch", this.settings.scratchMs);
      set("lsDelay", this.settings.takerDelayMs);
      set("lsQueue", this.settings.queueMode);
      set("lsMaker", this.settings.makerFeeBps);
      set("lsTaker", this.settings.takerFeeBps);
      set("lsLeverage", this.settings.leverage);
      check("lsLong", this.settings.useLong);
      check("lsShort", this.settings.useShort);
    }

    readControls() {
      const value = (id, fallback) => Number(document.getElementById(id)?.value ?? fallback);
      const checked = (id) => Boolean(document.getElementById(id)?.checked);
      return normalizeSettings({
        maxSpreadAgeMs: value("lsAge", 1000),
        maxSpreadBp: value("lsCap", 3),
        entryRestMs: value("lsRest", 1000),
        scratchMs: value("lsScratch", 3000),
        takerDelayMs: value("lsDelay", 300),
        queueMode: document.getElementById("lsQueue")?.value,
        useLong: checked("lsLong"),
        useShort: checked("lsShort"),
        makerFeeBps: value("lsMaker", 0),
        takerFeeBps: value("lsTaker", 0),
        leverage: value("lsLeverage", 1),
      });
    }

    async loadArtifact(force = false) {
      if (this.loading) return;
      this.loading = true;
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 60000);
      try {
        const response = await fetch(`${ARTIFACT_URL}?v=${force ? Date.now() : "20261201-lighter-spread"}`, { cache: "no-store", signal: controller.signal });
        if (!response.ok) throw new Error(`Tape request failed (${response.status})`);
        const artifact = await response.json();
        if (artifact.schema_version !== 1 || artifact.market_id !== 0 || !Array.isArray(artifact.prints) || artifact.prints.length < 10) {
          throw new Error("Lighter spread tape is not the expected ETH market");
        }
        this.artifact = artifact;
        this.loaded = true;
        this.errors = {};
        if (!globalThis.localStorage?.getItem(STORAGE_KEY)) this.settings = fromArtifactSettings(artifact.backtest_defaults);
        this.populateControls();
        const ceiling = artifact.ceiling || {};
        const set = (id, value) => { const node = document.getElementById(id); if (node && value !== undefined && value !== null) node.value = value; };
        set("lsCeilSpread", ceiling.spread_bp);
        set("lsTrips", ceiling.trips_per_day || 100);
        set("lsDays", ceiling.days || 30);
        set("lsCeilLev", ceiling.leverage || 5);
        this.renderFrozen();
        this.initCharts();
        this.renderReplay();
      } catch (error) {
        this.errors = { artifact: error.message || "Tape failed" };
        const warning = document.getElementById("lsWarning");
        if (warning) warning.textContent = this.errors.artifact;
      } finally {
        clearTimeout(timer);
        this.loading = false;
        globalThis.updateMainTabLoading?.("lighterSpread");
      }
    }

    renderFrozen() {
      const summary = this.artifact?.performance || {};
      const node = document.getElementById("lsScore");
      if (node) {
        node.textContent = `${Number(summary.trades || 0).toLocaleString()} fills · ${signed(summary.mean_net_bps || 0)} bp · ${signed(summary.return_pct || 0)}% · ${Number(summary.prints || 0).toLocaleString()} prints`;
      }
      const warning = document.getElementById("lsWarning");
      if (warning) warning.textContent = this.artifact?.disclosure || "";
      const body = document.getElementById("lsHourRows");
      if (body) {
        const rows = this.artifact?.hours || [];
        body.innerHTML = rows.length ? rows.map((row) => `<tr><td>${kst(row.hour_ms)}</td><td>${row.trades}</td><td>${signed(row.mean_net_bps)}</td><td>${signed(row.return_pct)}%</td></tr>`).join("") : `<tr><td colspan="4">No fills in the scored tape.</td></tr>`;
      }
      this.renderCeiling();
    }

    renderCeiling() {
      const spread = Number(document.getElementById("lsCeilSpread")?.value);
      const trips = Number(document.getElementById("lsTrips")?.value || 100);
      const days = Number(document.getElementById("lsDays")?.value || 30);
      const leverage = Number(document.getElementById("lsCeilLev")?.value || 5);
      const value = finite(spread) ? perfectCeiling(spread, trips, days, leverage) : null;
      const node = document.getElementById("lsCeiling");
      if (node) node.textContent = value === null ? "—" : signed(value * 100) + "%";
      const note = document.getElementById("lsCeilingNote");
      if (note) note.textContent = `${trips} perfect trips/day · ${days} days · ${leverage}x · spread ${finite(spread) ? spread.toFixed(3) : "—"} bp. Not the replay.`;
    }

    initCharts() {
      if (this.priceChart || !globalThis.LightweightCharts) return;
      const priceHost = document.getElementById("lsPriceChart");
      const equityHost = document.getElementById("lsEquityChart");
      if (!priceHost || !equityHost) return;
      const width = Math.max(320, priceHost.clientWidth || 800);
      this.priceChart = LightweightCharts.createChart(priceHost, { width, height: 360, layout: { background: { color: "#fff" }, textColor: "#334155" }, timeScale: { timeVisible: true, secondsVisible: true } });
      this.equityChart = LightweightCharts.createChart(equityHost, { width, height: 180, layout: { background: { color: "#fff" }, textColor: "#334155" }, timeScale: { timeVisible: true, secondsVisible: false } });
      this.priceSeries = this.priceChart.addCandlestickSeries({ upColor: "#16a34a", downColor: "#dc2626", borderVisible: false, wickUpColor: "#16a34a", wickDownColor: "#dc2626" });
      this.equitySeries = this.equityChart.addLineSeries({ color: "#0f766e", lineWidth: 2, priceLineVisible: false });
    }

    renderReplay() {
      if (!this.artifact) return;
      this.replay = runReplay(this.artifact, this.settings);
      const summary = this.replay.summary;
      const host = document.getElementById("lsKpis");
      if (host) {
        const items = [
          ["Loaded mean net", signed(summary.meanNetBps) + " bp"],
          ["Pace if this window repeated", summary.tradesPerDay.toFixed(1) + "/day"],
          ["Loaded return", signed(summary.returnPct) + "%"],
          ["Max drawdown", signed(-summary.maxDrawdownPct) + "%"],
          ["Signals", summary.entrySignals.toLocaleString()],
          ["Fills", summary.trades.toLocaleString()],
          ["Targets", summary.targets.toLocaleString()],
          ["Scratches", summary.scratches.toLocaleString()],
        ];
        host.innerHTML = items.map(([label, value]) => `<article class="lsKpi"><span>${label}</span><b>${value}</b></article>`).join("");
      }
      const market = this.artifact.market || {};
      const first = this.replay.trades[0];
      const last = this.replay.trades[this.replay.trades.length - 1];
      const source = document.getElementById("lsSource");
      if (source) {
        source.textContent = `${this.artifact.venue} Market fee ${Number(market.maker_fee_bps || 0).toFixed(2)} maker / ${Number(market.taker_fee_bps || 0).toFixed(2)} taker bp. Prints ${kst(first?.time || this.artifact.prints[0]?.[0])} → ${kst(last?.time || this.artifact.prints.at(-1)?.[0])} KST. No account or order path.`;
      }
      this.renderConditions();
      this.renderTrades();
      this.renderCharts();
      globalThis.updateMainTabLoading?.("lighterSpread");
    }

    renderConditions() {
      const host = document.getElementById("lsConditions");
      if (!host || !this.replay) return;
      const trades = this.replay.trades;
      const last = trades[trades.length - 1];
      const quotes = quoteAt(trades, this.settings);
      const quote = quotes[quotes.length - 1];
      const freshLong = Boolean(last && !last.makerAsk && quote);
      const freshShort = Boolean(last && last.makerAsk && quote);
      const open = this.replay.fills.some((fill) => fill.entryIndex <= trades.length - 1 && fill.exitIndex === trades.length - 1 && fill.reason === "data_end");
      const row = (label, state, detail) => `<div class="lsRow"><span>${label}<br><small>${esc(detail)}</small></span><span class="lsState ${state.className}">${state.text}</span></div>`;
      host.innerHTML = [
        row("Long quote", conditionState(this.settings.useLong, Boolean(last), freshLong), last ? `${kst(last.time)} KST · ${last.makerAsk ? "buy print" : "sell print"} ${last.price}` : "No print"),
        row("Short quote", conditionState(this.settings.useShort, Boolean(last), freshShort), quote ? `Spread ${quote.spreadBp.toFixed(3)} bp` : "Opposite touch is outside the age or cap"),
        row("Through-queue exit", this.settings.queueMode === "through" ? (open ? { text: "ACTIVE", className: "" } : { text: "N/A", className: "off" }) : { text: "OFF", className: "off" }, open ? "A paper quote is still open at the last print" : "N/A without an open replay position"),
      ].join("");
    }

    renderTrades() {
      const body = document.getElementById("lsTradeRows");
      if (!body || !this.replay) return;
      const rows = this.replay.fills.slice(-200).reverse();
      if (!rows.length) {
        body.innerHTML = `<tr><td colspan="6">No simulated fills. Independent condition matches: ${this.replay.summary.entrySignals.toLocaleString()}.</td></tr>`;
        return;
      }
      body.innerHTML = rows.map((fill) => `<tr><td>${kst(fill.entryTime)}</td><td>${fill.side === 1 ? "LONG" : "SHORT"}</td><td>${esc(fill.reason)} ${kst(fill.exitTime)}</td><td>${signed(fill.grossReturn * 10000)}</td><td>${signed(fill.netReturn * 10000)}</td><td>${(fill.equity * 100).toFixed(2)}</td></tr>`).join("");
    }

    renderCharts() {
      if (!this.priceSeries || !this.replay) return;
      const trades = this.replay.trades;
      const end = trades[trades.length - 1]?.time || 0;
      const start = end - 10 * 60 * 1000;
      const kstSecond = (time) => Math.floor(time / 1000) + 9 * 3600;
      const buckets = new Map();
      trades.forEach((trade) => {
        if (trade.time < start) return;
        const second = kstSecond(trade.time);
        const bar = buckets.get(second) || { time: second, open: trade.price, high: trade.price, low: trade.price, close: trade.price };
        bar.high = Math.max(bar.high, trade.price);
        bar.low = Math.min(bar.low, trade.price);
        bar.close = trade.price;
        buckets.set(second, bar);
      });
      const bars = [...buckets.values()].sort((a, b) => a.time - b.time);
      this.priceSeries.setData(bars);
      const markers = [];
      this.replay.signals.forEach((signal) => {
        if (signal.time < start) return;
        markers.push({ time: kstSecond(signal.time), position: signal.side === 1 ? "belowBar" : "aboveBar", color: signal.side === 1 ? "#86efac" : "#fecaca", shape: signal.side === 1 ? "arrowUp" : "arrowDown", text: "" });
      });
      this.replay.fills.forEach((fill) => {
        if (fill.entryTime < start) return;
        markers.push({ time: kstSecond(fill.entryTime), position: fill.side === 1 ? "belowBar" : "aboveBar", color: fill.side === 1 ? "#047857" : "#b91c1c", shape: fill.side === 1 ? "arrowUp" : "arrowDown", text: fill.side === 1 ? "FILL L" : "FILL S" });
      });
      markers.sort((a, b) => a.time - b.time);
      this.priceSeries.setMarkers(markers);
      const equity = [{ time: kstSecond(trades[0]?.time || end), value: 100 }];
      this.replay.fills.forEach((fill) => equity.push({ time: kstSecond(fill.exitTime), value: fill.equity * 100 }));
      const deduped = [];
      equity.forEach((point) => {
        if (deduped.length && deduped[deduped.length - 1].time === point.time) deduped[deduped.length - 1] = point;
        else deduped.push(point);
      });
      this.equitySeries.setData(deduped);
      const caption = document.getElementById("lsChartCaption");
      if (caption) caption.textContent = `${bars.length.toLocaleString()} one-second bars in the latest 10 minutes, clock KST · ${this.replay.summary.entrySignals.toLocaleString()} signals on the full tape`;
      const equityCaption = document.getElementById("lsEquityCaption");
      if (equityCaption) equityCaption.textContent = `${this.settings.leverage.toFixed(2)}x · ${this.settings.queueMode}`;
      this.priceChart?.timeScale().fitContent();
      this.equityChart?.timeScale().fitContent();
    }

    resize() {
      const apply = (chart, id, height) => {
        const host = document.getElementById(id);
        if (chart && host?.clientWidth) chart.applyOptions({ width: Math.max(320, host.clientWidth), height });
      };
      apply(this.priceChart, "lsPriceChart", 360);
      apply(this.equityChart, "lsEquityChart", 180);
    }

    onTabActivated() { this.mount(); this.resize(); if (!this.loaded && !this.loading) this.loadArtifact(); }
    onTabDeactivated() {}
  }

  const instance = new LighterSpreadTab();
  instance.DEFAULT_SETTINGS = DEFAULT_SETTINGS;
  instance.normalizeSettings = normalizeSettings;
  instance.fromArtifactSettings = fromArtifactSettings;
  instance.parsePrints = parsePrints;
  instance.evaluateEntrySignals = evaluateEntrySignals;
  instance.runReplay = runReplay;
  instance.perfectCeiling = perfectCeiling;
  return instance;
});
