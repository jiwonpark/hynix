(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.emaTrendTab = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const STORAGE_KEY = "skhynix_ema_trend_cfg_v2";
  const SYMBOLS = ["BTC", "ETH", "SOL", "XRP", "DOGE"];
  const LOOKBACKS = [14, 30, 60, 90];
  const CHART_TFS = ["4h", "15m"];

  // Aggressive baseline default: 4H EMA(50/200) + 3-TF MACD + -6% Hard SL, 100% full sizing, 0bp Lighter fee.
  // Vol-Target, Breakeven, Cooldown, ADX, and EMA Sep remain optional toggles (OFF by default).
  const DEFAULT_CONFIG = Object.freeze({
    symbol: "BTC",
    chart_tf: "4h",
    lookback_days: 30,
    capital_usd: 1000,
    leverage: 1.0,
    fee_bps_per_side: 0.0,
    use_ema_gate: true,
    ema_fast: 50,
    ema_slow: 200,
    use_adx_filter: false,
    min_adx: 22.0,
    use_ema_sep: false,
    min_ema_sep_pct: 1.5,
    use_hard_sl: true,
    sl_pct: 6.0,
    use_breakeven: false,
    be_trigger_pct: 8.0,
    be_lock_pct: 0.3,
    use_cooldown: false,
    cooldown_hours: 48.0,
    use_vol_target: false,
    vol_target_pct: 35.0,
  });

  function clampNum(val, fallback, min, max) {
    const n = Number(val);
    if (!Number.isFinite(n)) return fallback;
    return Math.min(max, Math.max(min, n));
  }

  function normalizeConfig(raw) {
    const s = raw && typeof raw === "object" ? raw : {};
    const sym = SYMBOLS.includes(String(s.symbol || "").toUpperCase())
      ? String(s.symbol).toUpperCase()
      : DEFAULT_CONFIG.symbol;
    const tf = CHART_TFS.includes(String(s.chart_tf || "").toLowerCase())
      ? String(s.chart_tf).toLowerCase()
      : DEFAULT_CONFIG.chart_tf;
    const lbRaw = Number(s.lookback_days);
    const lookback_days = LOOKBACKS.includes(lbRaw) ? lbRaw : DEFAULT_CONFIG.lookback_days;
    const ema_fast = Math.round(clampNum(s.ema_fast, DEFAULT_CONFIG.ema_fast, 5, 150));
    const ema_slow = Math.round(clampNum(s.ema_slow, DEFAULT_CONFIG.ema_slow, ema_fast + 5, 400));
    return {
      symbol: sym,
      chart_tf: tf,
      lookback_days,
      capital_usd: clampNum(s.capital_usd, DEFAULT_CONFIG.capital_usd, 50, 1000000),
      leverage: clampNum(s.leverage, DEFAULT_CONFIG.leverage, 0.5, 5.0),
      fee_bps_per_side: clampNum(s.fee_bps_per_side, DEFAULT_CONFIG.fee_bps_per_side, 0, 25),
      use_ema_gate: s.use_ema_gate !== undefined ? Boolean(s.use_ema_gate) : DEFAULT_CONFIG.use_ema_gate,
      ema_fast,
      ema_slow,
      use_adx_filter: s.use_adx_filter !== undefined ? Boolean(s.use_adx_filter) : DEFAULT_CONFIG.use_adx_filter,
      min_adx: clampNum(s.min_adx, DEFAULT_CONFIG.min_adx, 5, 60),
      use_ema_sep: s.use_ema_sep !== undefined ? Boolean(s.use_ema_sep) : DEFAULT_CONFIG.use_ema_sep,
      min_ema_sep_pct: clampNum(s.min_ema_sep_pct, DEFAULT_CONFIG.min_ema_sep_pct, 0, 20),
      use_hard_sl: s.use_hard_sl !== undefined ? Boolean(s.use_hard_sl) : DEFAULT_CONFIG.use_hard_sl,
      sl_pct: clampNum(s.sl_pct, DEFAULT_CONFIG.sl_pct, 1, 25),
      use_breakeven: s.use_breakeven !== undefined ? Boolean(s.use_breakeven) : DEFAULT_CONFIG.use_breakeven,
      be_trigger_pct: clampNum(s.be_trigger_pct, DEFAULT_CONFIG.be_trigger_pct, 1, 40),
      be_lock_pct: clampNum(s.be_lock_pct, DEFAULT_CONFIG.be_lock_pct, 0, 10),
      use_cooldown: s.use_cooldown !== undefined ? Boolean(s.use_cooldown) : DEFAULT_CONFIG.use_cooldown,
      cooldown_hours: clampNum(s.cooldown_hours, DEFAULT_CONFIG.cooldown_hours, 0, 168),
      use_vol_target: s.use_vol_target !== undefined ? Boolean(s.use_vol_target) : DEFAULT_CONFIG.use_vol_target,
      vol_target_pct: clampNum(s.vol_target_pct, DEFAULT_CONFIG.vol_target_pct, 10, 100),
    };
  }

  function loadStoredConfig() {
    try {
      if (typeof localStorage === "undefined") return Object.assign({}, DEFAULT_CONFIG);
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return Object.assign({}, DEFAULT_CONFIG);
      return normalizeConfig(JSON.parse(raw));
    } catch (_) {
      return Object.assign({}, DEFAULT_CONFIG);
    }
  }

  function saveStoredConfig(cfg) {
    try {
      if (typeof localStorage !== "undefined") {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(cfg));
      }
    } catch (_) {}
  }

  function esc(val) {
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtSignedPct(val, digits = 2) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "—";
    return `${n >= 0 ? "+" : ""}${n.toFixed(digits)}%`;
  }

  function fmtSignedUsd(val) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "—";
    return `${n >= 0 ? "+" : "-"}$${Math.abs(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }

  function fmtPrice(val) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "—";
    if (n >= 1000) return `$${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    if (n >= 1) return `$${n.toFixed(4)}`;
    return `$${n.toFixed(5)}`;
  }

  function fmtAge(ms) {
    const n = Number(ms);
    if (!Number.isFinite(n) || n < 0) return "loading";
    if (n < 1000) return "just now";
    if (n < 60000) return `${Math.round(n / 1000)}s ago`;
    return `${Math.round(n / 60000)}m ago`;
  }

  function buildQueryParams(cfg, opts) {
    const params = new URLSearchParams({
      symbol: String(cfg.symbol),
      lookback_days: String(cfg.lookback_days),
      capital_usd: String(cfg.capital_usd),
      leverage: String(cfg.leverage),
      fee_bps_per_side: String(cfg.fee_bps_per_side),
      use_ema_gate: String(cfg.use_ema_gate),
      ema_fast: String(cfg.ema_fast),
      ema_slow: String(cfg.ema_slow),
      use_adx_filter: String(cfg.use_adx_filter),
      min_adx: String(cfg.min_adx),
      use_ema_sep: String(cfg.use_ema_sep),
      min_ema_sep_pct: String(cfg.min_ema_sep_pct),
      use_hard_sl: String(cfg.use_hard_sl),
      sl_pct: String(cfg.sl_pct),
      use_breakeven: String(cfg.use_breakeven),
      be_trigger_pct: String(cfg.be_trigger_pct),
      be_lock_pct: String(cfg.be_lock_pct),
      use_cooldown: String(cfg.use_cooldown),
      cooldown_hours: String(cfg.cooldown_hours),
      use_vol_target: String(cfg.use_vol_target),
      vol_target_pct: String(cfg.vol_target_pct),
    });
    if (opts && opts.refresh) params.set("refresh", "true");
    return params.toString();
  }

  function buildSynchronizedChartData(payload, chartTf) {
    const rows = chartTf === "15m"
      ? (Array.isArray(payload && payload.chart_15m) ? payload.chart_15m : [])
      : (Array.isArray(payload && payload.chart_4h) ? payload.chart_4h : []);

    const candles = [];
    const emaFast = [];
    const emaSlow = [];
    const equity = [];
    const validTimes = new Set();

    for (const r of rows) {
      const t = Number(r.time);
      const o = Number(r.open);
      const h = Number(r.high);
      const l = Number(r.low);
      const c = Number(r.close);
      if (!Number.isFinite(t) || !Number.isFinite(o) || !Number.isFinite(h) || !Number.isFinite(l) || !Number.isFinite(c)) {
        continue;
      }
      validTimes.add(t);
      candles.push({ time: t, open: o, high: h, low: l, close: c });
      // Every synchronized series shares the exact same ordered timestamps using whitespace points when null
      emaFast.push(Number.isFinite(Number(r.ema_fast)) && r.ema_fast !== null ? { time: t, value: Number(r.ema_fast) } : { time: t });
      emaSlow.push(Number.isFinite(Number(r.ema_slow)) && r.ema_slow !== null ? { time: t, value: Number(r.ema_slow) } : { time: t });
      equity.push(Number.isFinite(Number(r.equity_usd)) && r.equity_usd !== null ? { time: t, value: Number(r.equity_usd) } : { time: t });
    }

    // Position-independent entry_signals mapped onto exact chart timestamps
    const rawSigs = Array.isArray(payload && payload.entry_signals) ? payload.entry_signals : [];
    const markerByTimeSide = new Map();
    for (const sig of rawSigs) {
      const t = chartTf === "15m" ? Number(sig.time_15m_sec) : Number(sig.time_4h_sec);
      if (!validTimes.has(t)) continue;
      const side = sig.side === "LONG" ? "LONG" : "SHORT";
      const key = `${t}:${side}`;
      const existing = markerByTimeSide.get(key);
      if (existing) {
        existing.count += 1;
        existing.text = `${side === "LONG" ? "L" : "S"}×${existing.count}`;
      } else {
        markerByTimeSide.set(key, {
          time: t,
          position: side === "LONG" ? "belowBar" : "aboveBar",
          color: side === "LONG" ? "#059669" : "#dc2626",
          shape: side === "LONG" ? "arrowUp" : "arrowDown",
          text: side === "LONG" ? "L" : "S",
          count: 1,
        });
      }
    }
    const markers = Array.from(markerByTimeSide.values())
      .sort((a, b) => a.time - b.time)
      .map(({ time, position, color, shape, text }) => ({ time, position, color, shape, text }));

    return { candles, emaFast, emaSlow, equity, markers };
  }

  function statePillHtml(st) {
    const s = String(st || "—");
    const isBuy = s === "S2" || s === "S3" || s === "S6";
    const isSell = s === "S5" || s === "S7" || s === "S8";
    const cls = isBuy ? "good" : isSell ? "bad" : "muted";
    return `<span class="emt-pill ${cls}">${esc(s)}</span>`;
  }

  function statusPillHtml(st) {
    const s = String(st || "WAITING");
    const cls = s === "PASS" ? "good" : s === "OFF" || s === "N/A" ? "muted" : s === "WARN" || s === "UNAVAILABLE" ? "bad" : "wait";
    return `<span class="emt-pill ${cls}">${esc(s)}</span>`;
  }

  const CSS = `
    .emt { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; max-width: 1480px; margin: 0 auto; padding: 14px 16px 36px; }
    .emt-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 14px; }
    .emt-head h2 { margin: 0; font-size: 20px; font-weight: 700; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
    .emt-badge-paper { background: #4338ca; color: #fff; font-size: 11px; font-weight: 700; padding: 3px 8px; border-radius: 999px; letter-spacing: 0.04em; }
    .emt-sub { color: #475569; font-size: 12.5px; margin-top: 4px; }
    .emt-meta { text-align: right; font-size: 12px; color: #475569; line-height: 1.5; }
    .emt-stale { color: #b91c1c; font-weight: 700; }
    .emt-panel { background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 14px; margin-bottom: 14px; box-shadow: 0 1px 2px rgba(15,23,42,0.04); }
    .emt-panel h3 { margin: 0 0 10px; font-size: 13.5px; font-weight: 700; color: #0f172a; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; }
    .emt-toolbar { display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center; justify-content: flex-start; margin-bottom: 12px; }
    .emt-btn-group { display: inline-flex !important; flex-direction: row !important; gap: 4px; flex-wrap: wrap; align-items: center; }
    .emt-btn { width: auto !important; min-width: 0 !important; flex: 0 0 auto !important; display: inline-flex !important; align-items: center; justify-content: center; padding: 5px 10px !important; height: auto !important; border: 1px solid #cbd5e1; border-radius: 6px; background: #f8fafc; color: #0f172a; font-size: 12px; font-weight: 600; cursor: pointer; white-space: nowrap; }
    .emt-btn:hover { background: #e2e8f0; }
    .emt-btn.active { background: #0f172a; color: #fff; border-color: #0f172a; }
    .emt-controls { display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 10px 12px; align-items: end; }
    .emt-field { display: flex; flex-direction: column; gap: 4px; font-size: 11.5px; color: #334155; }
    .emt-field label { display: inline-flex !important; flex-direction: row !important; align-items: center !important; justify-content: flex-start !important; gap: 6px !important; font-weight: 600; white-space: nowrap; }
    .emt-field input[type="number"] { padding: 6px 8px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 13px; background: #fff; color: #0f172a; width: 100%; box-sizing: border-box; }
    .emt-field input[type="checkbox"] { width: 15px !important; min-width: 15px !important; height: 15px !important; margin: 0 !important; padding: 0 !important; flex: 0 0 auto !important; display: inline-block !important; accent-color: #4338ca; cursor: pointer; }
    .emt-hero { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; margin-bottom: 14px; }
    .emt-card { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 9px; padding: 11px 13px; }
    .emt-card.accent { background: #eef2ff; border-color: #c7d2fe; }
    .emt-card-label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; color: #64748b; font-weight: 700; }
    .emt-card-val { font-size: 19px; font-weight: 700; margin-top: 4px; color: #0f172a; font-variant-numeric: tabular-nums; }
    .emt-card-sub { font-size: 11.5px; color: #475569; margin-top: 3px; }
    .emt-pos { color: #059669; font-weight: 700; }
    .emt-neg { color: #dc2626; font-weight: 700; }
    .emt-muted { color: #64748b; }
    .emt-safeguard-bar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; padding: 9px 12px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; margin-bottom: 14px; font-size: 11.5px; color: #334155; }
    .emt-warn-banner { background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; padding: 9px 12px; border-radius: 8px; margin-bottom: 12px; font-size: 12.5px; font-weight: 600; }
    .emt-error { background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; padding: 9px 12px; border-radius: 8px; margin-bottom: 12px; font-size: 12.5px; display: flex; justify-content: space-between; align-items: center; gap: 10px; }
    .emt-chart-legend { display: flex; flex-wrap: wrap; gap: 14px; align-items: center; font-size: 12px; color: #334155; margin-bottom: 8px; font-variant-numeric: tabular-nums; }
    .emt-dot { display: inline-block; width: 10px; height: 3px; border-radius: 2px; vertical-align: middle; margin-right: 4px; }
    .emt-chart-host { width: 100%; height: 360px; position: relative; border: 1px solid #e2e8f0; border-radius: 8px; overflow: hidden; background: #ffffff; }
    .emt-eq-host { width: 100%; height: 165px; position: relative; border: 1px solid #e2e8f0; border-radius: 8px; overflow: hidden; background: #ffffff; margin-top: 10px; }
    .emt-grid-kpi { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 14px; }
    .emt-kpi { background: #fff; border: 1px solid #e2e8f0; border-radius: 9px; padding: 10px 12px; }
    .emt-kpi-label { font-size: 10.5px; text-transform: uppercase; letter-spacing: 0.04em; color: #64748b; font-weight: 700; }
    .emt-kpi-val { font-size: 17px; font-weight: 700; margin-top: 3px; font-variant-numeric: tabular-nums; }
    .emt-table-wrap { overflow-x: auto; }
    .emt-table { width: 100%; border-collapse: collapse; font-size: 12px; }
    .emt-table th { text-align: left !important; padding: 7px 8px; border-bottom: 2px solid #e2e8f0; color: #475569; font-size: 10.5px; text-transform: uppercase; letter-spacing: 0.03em; white-space: nowrap; }
    .emt-table th.emt-num { text-align: right !important; }
    .emt-table td { text-align: left !important; padding: 7px 8px; border-bottom: 1px solid #f1f5f9; vertical-align: middle; white-space: nowrap; }
    .emt-table td.emt-num { text-align: right !important; font-variant-numeric: tabular-nums; }
    .emt-table td.emt-wrap { white-space: normal !important; min-width: 220px; }
    .emt-table tr.emt-row-click { cursor: pointer; }
    .emt-table tr.emt-row-click:hover { background: #f8fafc; }
    .emt-table tr.emt-row-active { background: #eef2ff !important; font-weight: 700; }
    .emt-pill { display: inline-block; padding: 2px 7px; border-radius: 5px; font-size: 10.5px; font-weight: 700; letter-spacing: 0.02em; }
    .emt-pill.good { background: #dcfce7; color: #166534; }
    .emt-pill.wait { background: #fef3c7; color: #92400e; }
    .emt-pill.bad { background: #fee2e2; color: #991b1b; }
    .emt-pill.info { background: #dbeafe; color: #1e40af; }
    .emt-pill.muted { background: #f1f5f9; color: #64748b; }
    .emt-footnote { font-size: 11.5px; color: #64748b; line-height: 1.5; margin-top: 8px; }
  `;

  class EmaTrendTab {
    constructor() {
      this.config = loadStoredConfig();
      this.payload = null;
      this.loaded = false;
      this.streamError = "";
      this.inflight = false;
      this.mounted = false;
      this.priceChart = null;
      this.candleSeries = null;
      this.emaFastSeries = null;
      this.emaSlowSeries = null;
      this.eqChart = null;
      this.eqSeries = null;
      this._resizeHandler = null;
      this._requestSeq = 0;

      // Exports for unit testing
      this.DEFAULT_CONFIG = DEFAULT_CONFIG;
      this.normalizeConfig = normalizeConfig;
      this.buildQueryParams = buildQueryParams;
      this.buildSynchronizedChartData = buildSynchronizedChartData;
      this.fmtSignedPct = fmtSignedPct;
      this.fmtSignedUsd = fmtSignedUsd;
      this.fmtPrice = fmtPrice;
    }

    mount() {
      if (this.mounted || typeof document === "undefined") return;
      const host = document.getElementById("tabContentEmaTrend");
      if (!host) return;
      host.classList.remove("mainTabLoading");
      host.removeAttribute("aria-busy");
      host.innerHTML = "";
      const style = document.createElement("style");
      style.textContent = CSS;
      host.appendChild(style);
      const root = document.createElement("div");
      root.id = "emaTrendRoot";
      root.className = "emt";
      root.innerHTML = `
        <div id="emaTrendControlsWrap"></div>
        <div id="emaTrendLiveWrap"><p class="emt-sub">Loading 4H EMA(50/200) + 3-TF MACD paper replay…</p></div>
        <div class="emt-panel" id="emaTrendChartPanel">
          <h3>
            <span id="emaTrendChartTitle">Price + 4H EMA(50/200) &amp; Position-Independent Entry Signals</span>
            <span class="emt-btn-group" id="emaTrendTfToggle">
              <button type="button" class="emt-btn${this.config.chart_tf === "4h" ? " active" : ""}" data-chart-tf="4h">4H Chart</button>
              <button type="button" class="emt-btn${this.config.chart_tf === "15m" ? " active" : ""}" data-chart-tf="15m">15m Chart</button>
            </span>
          </h3>
          <div id="emaTrendLegend" class="emt-chart-legend">Waiting for completed candle series…</div>
          <div id="emaTrendPriceHost" class="emt-chart-host"></div>
          <div id="emaTrendEqHost" class="emt-eq-host"></div>
          <div class="emt-footnote">
            Entry arrows render exclusively from the position-independent <code>entry_signals</code> stream (every completed 15m bar matching all enabled rules, never suppressed by an open paper position).
            Paper equity curve &amp; trades are simulated separately; intrabar hard/breakeven stop fills are hypothetical at the stop price.
          </div>
        </div>
        <div id="emaTrendTablesWrap"></div>
      `;
      host.appendChild(root);
      this.renderControls();
      root.addEventListener("change", (ev) => this.onControlChange(ev));
      root.addEventListener("click", (ev) => this.onClick(ev));
      this._resizeHandler = () => this.resizeCharts();
      if (typeof window !== "undefined") {
        window.addEventListener("resize", this._resizeHandler);
      }
      this.mounted = true;
    }

    renderControls() {
      if (typeof document === "undefined") return;
      const wrap = document.getElementById("emaTrendControlsWrap");
      if (!wrap) return;
      const c = this.config;
      const symBtns = SYMBOLS.map(
        (sym) => `<button type="button" class="emt-btn${c.symbol === sym ? " active" : ""}" data-symbol="${sym}">${sym}</button>`
      ).join("");
      const lbBtns = LOOKBACKS.map(
        (lb) => `<button type="button" class="emt-btn${c.lookback_days === lb ? " active" : ""}" data-lookback="${lb}">${lb}d</button>`
      ).join("");
      const levBtns = [1, 1.5, 2, 3, 5].map(
        (lv) => `<button type="button" class="emt-btn${Math.abs(c.leverage - lv) < 0.01 ? " active" : ""}" data-lev="${lv}">${lv}×</button>`
      ).join("");
      const isAggressive = c.use_ema_gate && c.use_hard_sl && !c.use_vol_target && !c.use_breakeven && !c.use_cooldown && !c.use_adx_filter && !c.use_ema_sep;
      const isSmooth = c.use_ema_gate && c.use_hard_sl && c.use_vol_target && c.use_breakeven && c.use_cooldown;

      wrap.innerHTML = `
        <div class="emt-head">
          <div>
            <h2>Lighter 0-Fee 4H EMA(50/200) Trend Terminal <span class="emt-badge-paper">PAPER ONLY · NO LIVE ORDERS</span></h2>
            <div class="emt-sub">Default: Aggressive 4H EMA(50/200) + 3-TF MACD 8-State + -6% SL (full 100% sizing, 0bp Lighter fee). Optional dampeners are OFF by default.</div>
          </div>
          <div class="emt-meta" id="emaTrendMeta">Connecting…</div>
        </div>
        <div class="emt-panel">
          <div class="emt-toolbar">
            <div class="emt-btn-group">
              <strong style="font-size:12px;margin-right:4px;">Market (0bp):</strong>
              ${symBtns}
            </div>
            <div class="emt-btn-group">
              <strong style="font-size:12px;margin-right:4px;">Window:</strong>
              ${lbBtns}
            </div>
            <div class="emt-btn-group">
              <strong style="font-size:12px;margin-right:4px;">Leverage:</strong>
              ${levBtns}
            </div>
            <div class="emt-btn-group">
              <strong style="font-size:12px;margin-right:4px;">Profile:</strong>
              <button type="button" class="emt-btn${isAggressive ? " active" : ""}" data-preset="aggressive">Aggressive (Default)</button>
              <button type="button" class="emt-btn${isSmooth ? " active" : ""}" data-preset="smooth">Vol-Target Smooth</button>
              <button type="button" class="emt-btn" data-action="refresh" style="margin-left:6px;">Refresh live data</button>
              <a class="emt-btn" href="ema-trend-yearly-replay.html" target="_blank" rel="noopener" style="text-decoration:none;background:#0f172a;color:#fff;border-color:#0f172a;">5-Year Replay (2022–2026) ↗</a>
            </div>
          </div>
          <div class="emt-controls">
            <div class="emt-field">
              <label for="emtCap">Paper Capital ($)</label>
              <input id="emtCap" data-field="capital_usd" type="number" min="50" max="1000000" step="100" value="${c.capital_usd}">
            </div>
            <div class="emt-field">
              <label for="emtFee">Fee / Side (bp · Lighter=0)</label>
              <input id="emtFee" data-field="fee_bps_per_side" type="number" min="0" max="25" step="0.5" value="${c.fee_bps_per_side}">
            </div>
            <div class="emt-field">
              <label><input type="checkbox" data-field="use_ema_gate" ${c.use_ema_gate ? "checked" : ""}> 4H EMA Fast / Slow</label>
              <div style="display:flex;gap:6px;">
                <input data-field="ema_fast" type="number" min="5" max="150" step="5" value="${c.ema_fast}" ${c.use_ema_gate ? "" : "disabled"}>
                <input data-field="ema_slow" type="number" min="20" max="400" step="10" value="${c.ema_slow}" ${c.use_ema_gate ? "" : "disabled"}>
              </div>
            </div>
            <div class="emt-field">
              <label><input type="checkbox" data-field="use_hard_sl" ${c.use_hard_sl ? "checked" : ""}> Hard Stop-Loss (%)</label>
              <input data-field="sl_pct" type="number" min="1" max="25" step="0.5" value="${c.sl_pct}" ${c.use_hard_sl ? "" : "disabled"}>
            </div>
            <div class="emt-field">
              <label><input type="checkbox" data-field="use_vol_target" ${c.use_vol_target ? "checked" : ""}> Vol-Target (% ann)</label>
              <input data-field="vol_target_pct" type="number" min="10" max="100" step="5" value="${c.vol_target_pct}" ${c.use_vol_target ? "" : "disabled"}>
            </div>
            <div class="emt-field">
              <label><input type="checkbox" data-field="use_breakeven" ${c.use_breakeven ? "checked" : ""}> Breakeven +Trig / +Lock (%)</label>
              <div style="display:flex;gap:6px;">
                <input data-field="be_trigger_pct" type="number" min="1" max="40" step="1" value="${c.be_trigger_pct}" ${c.use_breakeven ? "" : "disabled"}>
                <input data-field="be_lock_pct" type="number" min="0" max="10" step="0.1" value="${c.be_lock_pct}" ${c.use_breakeven ? "" : "disabled"}>
              </div>
            </div>
            <div class="emt-field">
              <label><input type="checkbox" data-field="use_cooldown" ${c.use_cooldown ? "checked" : ""}> Post-SL Cooldown (h)</label>
              <input data-field="cooldown_hours" type="number" min="0" max="168" step="6" value="${c.cooldown_hours}" ${c.use_cooldown ? "" : "disabled"}>
            </div>
            <div class="emt-field">
              <label><input type="checkbox" data-field="use_adx_filter" ${c.use_adx_filter ? "checked" : ""}> 4H ADX(14) ≥</label>
              <input data-field="min_adx" type="number" min="5" max="60" step="1" value="${c.min_adx}" ${c.use_adx_filter ? "" : "disabled"}>
            </div>
            <div class="emt-field">
              <label><input type="checkbox" data-field="use_ema_sep" ${c.use_ema_sep ? "checked" : ""}> 4H EMA Sep ≥ (%)</label>
              <input data-field="min_ema_sep_pct" type="number" min="0" max="20" step="0.5" value="${c.min_ema_sep_pct}" ${c.use_ema_sep ? "" : "disabled"}>
            </div>
          </div>
        </div>
      `;
    }

    onControlChange(event) {
      const el = event.target;
      if (!el || !el.getAttribute) return;
      const field = el.getAttribute("data-field");
      if (!field) return;
      const next = Object.assign({}, this.config);
      next[field] = el.type === "checkbox" ? Boolean(el.checked) : Number(el.value);
      this.config = normalizeConfig(next);
      saveStoredConfig(this.config);
      if (field.startsWith("use_") || field === "ema_fast" || field === "ema_slow") {
        this.renderControls();
      }
      this.refresh(false);
    }

    onClick(event) {
      const target = event.target;
      if (!target || !target.closest) return;
      const symBtn = target.closest("[data-symbol]");
      if (symBtn) {
        this.config = normalizeConfig(Object.assign({}, this.config, { symbol: symBtn.getAttribute("data-symbol") }));
        saveStoredConfig(this.config);
        this.renderControls();
        this.refresh(false);
        return;
      }
      const lbBtn = target.closest("[data-lookback]");
      if (lbBtn) {
        this.config = normalizeConfig(Object.assign({}, this.config, { lookback_days: Number(lbBtn.getAttribute("data-lookback")) }));
        saveStoredConfig(this.config);
        this.renderControls();
        this.refresh(false);
        return;
      }
      const levBtn = target.closest("[data-lev]");
      if (levBtn) {
        this.config = normalizeConfig(Object.assign({}, this.config, { leverage: Number(levBtn.getAttribute("data-lev")) }));
        saveStoredConfig(this.config);
        this.renderControls();
        this.refresh(false);
        return;
      }
      const presetBtn = target.closest("[data-preset]");
      if (presetBtn) {
        const mode = presetBtn.getAttribute("data-preset");
        if (mode === "aggressive") {
          this.config = normalizeConfig(Object.assign({}, this.config, {
            use_ema_gate: true,
            ema_fast: 50,
            ema_slow: 200,
            use_hard_sl: true,
            sl_pct: 6.0,
            use_vol_target: false,
            use_breakeven: false,
            use_cooldown: false,
            use_adx_filter: false,
            use_ema_sep: false,
          }));
        } else if (mode === "smooth") {
          this.config = normalizeConfig(Object.assign({}, this.config, {
            use_ema_gate: true,
            ema_fast: 50,
            ema_slow: 200,
            use_hard_sl: true,
            sl_pct: 6.0,
            use_vol_target: true,
            vol_target_pct: 35.0,
            use_breakeven: true,
            be_trigger_pct: 8.0,
            be_lock_pct: 0.3,
            use_cooldown: true,
            cooldown_hours: 48.0,
          }));
        }
        saveStoredConfig(this.config);
        this.renderControls();
        this.refresh(false);
        return;
      }
      const tfBtn = target.closest("[data-chart-tf]");
      if (tfBtn) {
        const tf = tfBtn.getAttribute("data-chart-tf");
        this.config = normalizeConfig(Object.assign({}, this.config, { chart_tf: tf }));
        saveStoredConfig(this.config);
        const tfWrap = document.getElementById("emaTrendTfToggle");
        if (tfWrap) {
          tfWrap.querySelectorAll("[data-chart-tf]").forEach((b) => {
            b.classList.toggle("active", b.getAttribute("data-chart-tf") === this.config.chart_tf);
          });
        }
        this.renderCharts();
        return;
      }
      if (target.closest("[data-action='refresh']")) {
        this.refresh(true);
      }
    }

    applyPayload(payload) {
      this.payload = payload && typeof payload === "object" ? payload : null;
      const body = this.payload || {};
      this.loaded = Boolean(body.ok && Array.isArray(body.chart_4h) && body.chart_4h.length > 0);
      this.streamError = !body.ok ? String(body.error || "Replay failed") : "";
    }

    async refresh(forceRefresh = false) {
      if (typeof fetch !== "function") return;
      const seq = ++this._requestSeq;
      this.inflight = true;
      const btn = typeof document !== "undefined" ? document.querySelector("#emaTrendControlsWrap [data-action='refresh']") : null;
      if (btn) btn.textContent = forceRefresh ? "Fetching…" : "Updating…";
      try {
        const resp = await fetch(`api/ema-trend/replay?${buildQueryParams(this.config, { refresh: Boolean(forceRefresh) })}`, {
          signal: AbortSignal.timeout(20000),
        });
        if (!resp.ok) throw new Error(`EMA Trend API HTTP ${resp.status}`);
        const data = await resp.json();
        if (seq !== this._requestSeq) return;
        this.applyPayload(data);
      } catch (error) {
        if (seq !== this._requestSeq) return;
        this.streamError = error && error.name === "TimeoutError"
          ? "EMA Trend replay timed out (20s)"
          : String((error && error.message) || error);
      } finally {
        if (seq === this._requestSeq) {
          this.inflight = false;
          if (btn) btn.textContent = "Refresh live data";
          this.renderAll();
          if (typeof window !== "undefined" && window.updateMainTabLoading) {
            window.updateMainTabLoading("emaTrend");
          }
        }
      }
    }

    ensureCharts() {
      if (typeof document === "undefined" || typeof window === "undefined" || !window.LightweightCharts) return false;
      const priceHost = document.getElementById("emaTrendPriceHost");
      const eqHost = document.getElementById("emaTrendEqHost");
      if (!priceHost || !eqHost) return false;

      if (!this.priceChart) {
        this.priceChart = window.LightweightCharts.createChart(priceHost, {
          width: Math.max(320, priceHost.clientWidth || 900),
          height: 360,
          layout: { background: { color: "#ffffff" }, textColor: "#334155" },
          grid: { vertLines: { color: "#f1f5f9" }, horzLines: { color: "#f1f5f9" } },
          rightPriceScale: { borderColor: "#e2e8f0" },
          timeScale: { borderColor: "#e2e8f0", timeVisible: true, secondsVisible: false },
          crosshair: { mode: 1 },
        });
        this.candleSeries = this.priceChart.addCandlestickSeries({
          upColor: "#10b981",
          downColor: "#ef4444",
          borderVisible: false,
          wickUpColor: "#10b981",
          wickDownColor: "#ef4444",
        });
        this.emaFastSeries = this.priceChart.addLineSeries({
          color: "#f59e0b",
          lineWidth: 2,
          priceLineVisible: false,
          lastValueVisible: true,
        });
        this.emaSlowSeries = this.priceChart.addLineSeries({
          color: "#4338ca",
          lineWidth: 2,
          priceLineVisible: false,
          lastValueVisible: true,
        });
      }

      if (!this.eqChart) {
        this.eqChart = window.LightweightCharts.createChart(eqHost, {
          width: Math.max(320, eqHost.clientWidth || 900),
          height: 165,
          layout: { background: { color: "#ffffff" }, textColor: "#334155" },
          grid: { vertLines: { color: "#f1f5f9" }, horzLines: { color: "#f1f5f9" } },
          rightPriceScale: { borderColor: "#e2e8f0" },
          timeScale: { borderColor: "#e2e8f0", timeVisible: true, secondsVisible: false },
        });
        this.eqSeries = this.eqChart.addAreaSeries({
          lineColor: "#0f766e",
          topColor: "rgba(15, 118, 110, 0.22)",
          bottomColor: "rgba(15, 118, 110, 0.02)",
          lineWidth: 2,
        });

        let syncing = false;
        this.priceChart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
          if (syncing || !range || !this.eqChart) return;
          syncing = true;
          try { this.eqChart.timeScale().setVisibleLogicalRange(range); } catch (_) {}
          syncing = false;
        });
        this.eqChart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
          if (syncing || !range || !this.priceChart) return;
          syncing = true;
          try { this.priceChart.timeScale().setVisibleLogicalRange(range); } catch (_) {}
          syncing = false;
        });
      }
      return true;
    }

    resizeCharts() {
      if (typeof document === "undefined") return;
      const priceHost = document.getElementById("emaTrendPriceHost");
      const eqHost = document.getElementById("emaTrendEqHost");
      if (this.priceChart && priceHost && priceHost.clientWidth > 50) {
        this.priceChart.applyOptions({ width: priceHost.clientWidth });
      }
      if (this.eqChart && eqHost && eqHost.clientWidth > 50) {
        this.eqChart.applyOptions({ width: eqHost.clientWidth });
      }
    }

    renderCharts() {
      if (typeof document === "undefined" || !this.payload || !this.payload.ok) return;
      if (!this.ensureCharts()) return;
      this.resizeCharts();

      const body = this.payload;
      const cfg = body.config || this.config;
      const tf = this.config.chart_tf;
      const series = buildSynchronizedChartData(body, tf);

      this.candleSeries.setData(series.candles);
      this.emaFastSeries.setData(series.emaFast);
      this.emaSlowSeries.setData(series.emaSlow);
      this.candleSeries.setMarkers(series.markers);
      this.eqSeries.setData(series.equity);

      try {
        this.priceChart.timeScale().fitContent();
        this.eqChart.timeScale().fitContent();
      } catch (_) {}

      const titleEl = document.getElementById("emaTrendChartTitle");
      if (titleEl) {
        titleEl.textContent = `${body.symbol} ${tf.toUpperCase()} Price + 4H EMA(${cfg.ema_fast}/${cfg.ema_slow}) & Position-Independent Entry Signals (${series.candles.length} closed bars)`;
      }
      const legendEl = document.getElementById("emaTrendLegend");
      if (legendEl) {
        const sig = body.live_signal || {};
        const regCls = sig.regime_4h === "LONG-ONLY" ? "good" : "bad";
        legendEl.innerHTML = `
          <span><strong>${esc(body.symbol)}</strong> Closed: <strong>${fmtPrice(body.latest_completed_price)}</strong></span>
          <span><span class="emt-dot" style="background:#f59e0b;"></span>EMA(${cfg.ema_fast}): <strong>${fmtPrice(sig.ema_fast_4h)}</strong></span>
          <span><span class="emt-dot" style="background:#4338ca;"></span>EMA(${cfg.ema_slow}): <strong>${fmtPrice(sig.ema_slow_4h)}</strong></span>
          <span>Regime: <span class="emt-pill ${regCls}">${esc(sig.regime_4h || "—")}</span></span>
          <span class="emt-muted">Closed bar: ${esc(body.latest_completed_15m_kst || "—")} · Forming: ${esc(body.latest_forming_15m_kst || "—")} (${fmtPrice(body.latest_forming_price)})</span>
        `;
      }
    }

    renderAll() {
      if (typeof document === "undefined") return;
      const metaEl = document.getElementById("emaTrendMeta");
      const liveEl = document.getElementById("emaTrendLiveWrap");
      const tablesEl = document.getElementById("emaTrendTablesWrap");
      if (!liveEl) return;

      const body = this.payload || {};
      const sig = body.live_signal || {};
      const sum = body.summary || {};
      const stale = Number(body.data_age_ms) > 1200000;

      if (metaEl) {
        metaEl.innerHTML = `
          <div>${esc(body.server_time_kst || "Waiting for KST clock")}</div>
          <div class="${stale ? "emt-stale" : ""}">Closed 15m: ${esc(body.latest_completed_15m_kst || "—")} (${esc(fmtAge(body.data_age_ms))})</div>
          <div>Cache age: ${esc(fmtAge(body.cache_age_ms))} · Fetch: ${Number(body.fetch_duration_ms) || 0}ms</div>
        `;
      }

      const errHtml = this.streamError
        ? `<div class="emt-error"><span>${esc(this.streamError)}</span><button type="button" class="emt-btn" data-action="refresh">Retry</button></div>`
        : "";

      if (!body.ok) {
        liveEl.innerHTML = `${errHtml}<p class="emt-sub">Waiting for completed candle history…</p>`;
        return;
      }

      const safeguards = Array.isArray(body.safeguards) ? body.safeguards : [];
      const warnBanners = safeguards
        .filter((s) => s.status === "WARN")
        .map((s) => `<div class="emt-warn-banner">⚠ ${esc(s.detail)}</div>`)
        .join("");
      const sfHtml = safeguards
        .map((s) => `<span class="emt-pill ${s.status === "WARN" ? "bad" : "good"}" title="${esc(s.detail)}">${esc(s.key.replace(/_/g, " "))}</span>`)
        .join(" ");

      const regCls = sig.regime_4h === "LONG-ONLY" ? "good" : "bad";
      const states = sig.states || {};
      const op = body.open_position;
      const opHtml = op
        ? `<div class="emt-card-val ${op.unrealized_pnl_usd >= 0 ? "emt-pos" : "emt-neg"}">${esc(op.side)} ${fmtSignedUsd(op.unrealized_pnl_usd)}</div>
           <div class="emt-card-sub">Entry ${fmtPrice(op.entry_price)} (${op.size_pct}% size · ${Number(op.hold_days || 0).toFixed(1)}d held) · Stop ${op.active_stop_price ? fmtPrice(op.active_stop_price) : "None"}${op.breakeven_armed ? " (BE ARMED)" : ""}</div>`
        : `<div class="emt-card-val emt-muted">FLAT (Paper)</div>
           <div class="emt-card-sub">${sig.in_cooldown ? `Post-SL cooldown active (${sig.cooldown_remaining_hours}h left)` : "Waiting for aligned 3-TF PASS signal"}</div>`;

      const retCls = Number(sum.total_return_pct) >= 0 ? "emt-pos" : "emt-neg";
      const liqCount = Number(sum.liquidation_count) || 0;
      const avgGapTxt = sum.avg_days_between_trades !== null && sum.avg_days_between_trades !== undefined
        ? `every ~${Number(sum.avg_days_between_trades).toFixed(1)}d`
        : "no entries";

      const levRows = Array.isArray(body.leverage_comparison) ? body.leverage_comparison : [];
      const levCompareHtml = levRows.length
        ? `
        <div class="emt-panel" id="emaTrendLevCompare">
          <h3>
            <span>Leverage &amp; Trade Frequency Comparison (1× / 2× / 3× / 5× · Same ${this.config.lookback_days}d Rules)</span>
            <span class="emt-sub" style="margin:0;">Always visible · Click any row to switch active chart &amp; equity curve · Intrabar liquidation modeled at ~90% / lev adverse move</span>
          </h3>
          <div class="emt-table-wrap">
            <table class="emt-table">
              <thead>
                <tr>
                  <th>Leverage</th>
                  <th class="emt-num">Return %</th>
                  <th class="emt-num">Net $ → Final Equity</th>
                  <th class="emt-num">Max DD (Intrabar)</th>
                  <th class="emt-num">Trades / Mo</th>
                  <th class="emt-num">Entries (Closed)</th>
                  <th class="emt-num">Avg Hold</th>
                  <th class="emt-num">Win Rate</th>
                  <th>Liquidation</th>
                </tr>
              </thead>
              <tbody>
                ${levRows.map((r) => {
                  const isAct = Boolean(r.is_active);
                  const rCls = Number(r.total_return_pct) >= 0 ? "emt-pos" : "emt-neg";
                  const ddCls = Number(r.max_drawdown_pct) <= -50 ? "emt-neg" : "";
                  const badges = [];
                  if (isAct) badges.push('<span class="emt-pill info">ACTIVE</span>');
                  if (Number(r.leverage) >= 5) badges.push('<span class="emt-pill wait">5× HIGH RISK</span>');
                  const liqBadge = Number(r.liquidation_count) > 0
                    ? `<span class="emt-pill bad">${Number(r.liquidation_count)} LIQ</span>`
                    : `<span class="emt-pill good">0</span>`;
                  return `<tr class="emt-row-click${isAct ? " emt-row-active" : ""}" data-lev="${r.leverage}">
                    <td><strong>${r.leverage}×</strong> ${badges.join(" ")}</td>
                    <td class="emt-num ${rCls}">${fmtSignedPct(r.total_return_pct)}</td>
                    <td class="emt-num ${rCls}">${fmtSignedUsd(r.net_pnl_usd)} → $${Number(r.final_equity_usd || 0).toLocaleString()}</td>
                    <td class="emt-num ${ddCls}">${fmtSignedPct(r.max_drawdown_pct)}</td>
                    <td class="emt-num">${Number(r.trades_per_month || 0).toFixed(1)} / mo</td>
                    <td class="emt-num">${Number(r.total_entries || 0)} (${Number(r.closed_trades || 0)}${r.has_open_position ? "+1 open" : ""})</td>
                    <td class="emt-num">${Number(r.avg_hold_days || 0).toFixed(1)}d</td>
                    <td class="emt-num">${Number(r.win_rate_pct || 0).toFixed(1)}%</td>
                    <td>${liqBadge}</td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table>
          </div>
        </div>`
        : "";

      liveEl.innerHTML = `
        ${errHtml}
        ${warnBanners}
        <div class="emt-safeguard-bar">
          <strong>Execution Safeguards (Always Enforced · Separate from Strategy Switches):</strong>
          ${sfHtml}
        </div>
        <div class="emt-hero">
          <div class="emt-card">
            <div class="emt-card-label">4H EMA(${this.config.ema_fast}/${this.config.ema_slow}) Macro Regime</div>
            <div class="emt-card-val"><span class="emt-pill ${regCls}" style="font-size:14px;padding:4px 10px;">${esc(sig.regime_4h || "—")}</span></div>
            <div class="emt-card-sub">Sep ${Number(sig.ema_sep_pct || 0).toFixed(2)}% · 4H ADX(14) = ${Number(sig.adx_4h || 0).toFixed(1)}</div>
          </div>
          <div class="emt-card">
            <div class="emt-card-label">Live 3-TF MACD 8-State (Closed Bars)</div>
            <div class="emt-card-val" style="font-size:15px;display:flex;gap:6px;align-items:center;margin-top:6px;">
              4H ${statePillHtml(states["4h"])} 1H ${statePillHtml(states["1h"])} 15m ${statePillHtml(states["15m"])}
            </div>
            <div class="emt-card-sub">Consensus: <strong>${esc(sig.macd_consensus || "NEUTRAL")}</strong> · Evaluated ${esc(body.latest_completed_15m_kst || "—")}</div>
          </div>
          <div class="emt-card accent">
            <div class="emt-card-label">Position Size ($${Number(this.config.capital_usd).toLocaleString()} × ${this.config.leverage}×)</div>
            <div class="emt-card-val">${Number(sig.recommended_size_pct || 100).toFixed(0)}% = $${Number(sig.recommended_notional_usd || 0).toLocaleString()}</div>
            <div class="emt-card-sub">7d Ann Vol: ${sig.vol_7d_ann_pct !== null && sig.vol_7d_ann_pct !== undefined ? `${Number(sig.vol_7d_ann_pct).toFixed(1)}%` : "—"} · Vol-Target: ${this.config.use_vol_target ? `${this.config.vol_target_pct}% ann` : "OFF (100% aggressive)"}</div>
          </div>
          <div class="emt-card">
            <div class="emt-card-label">Current Paper Position</div>
            ${opHtml}
          </div>
        </div>
        <div class="emt-grid-kpi">
          <div class="emt-kpi">
            <div class="emt-kpi-label">Paper Return (${this.config.lookback_days}d · ${this.config.leverage}×)</div>
            <div class="emt-kpi-val ${retCls}">${fmtSignedPct(sum.total_return_pct)}</div>
            <div class="emt-card-sub">${fmtSignedUsd(sum.net_pnl_usd)} → $${Number(sum.final_equity_usd || 0).toLocaleString()}</div>
          </div>
          <div class="emt-kpi">
            <div class="emt-kpi-label">Max Drawdown (Intrabar)</div>
            <div class="emt-kpi-val emt-neg">${fmtSignedPct(sum.max_drawdown_pct)}</div>
            <div class="emt-card-sub">${liqCount > 0 ? `<span class="emt-neg">${liqCount} intrabar liquidation(s)</span>` : `Includes adverse high/low marks`}</div>
          </div>
          <div class="emt-kpi">
            <div class="emt-kpi-label">Trade Frequency</div>
            <div class="emt-kpi-val">${Number(sum.trades_per_month || 0).toFixed(1)} <span class="emt-muted" style="font-size:13px;">/ mo</span></div>
            <div class="emt-card-sub">Avg hold ${Number(sum.avg_hold_days || 0).toFixed(1)}d · ${avgGapTxt}</div>
          </div>
          <div class="emt-kpi">
            <div class="emt-kpi-label">Entry Signals (Flat Stream)</div>
            <div class="emt-kpi-val">${Number(sum.entry_signal_count) || 0}</div>
            <div class="emt-card-sub">${Number(sum.blocked_counter_trend_count) || 0} counter-trend blocked by EMA</div>
          </div>
          <div class="emt-kpi">
            <div class="emt-kpi-label">Simulated Fills / Trades</div>
            <div class="emt-kpi-val">${Number(sum.simulated_trade_count) || 0}${sum.has_open_position ? " + 1 open" : ""}</div>
            <div class="emt-card-sub">Distinct from entry_signals stream</div>
          </div>
          <div class="emt-kpi">
            <div class="emt-kpi-label">Win Rate / Profit Factor</div>
            <div class="emt-kpi-val">${Number(sum.win_rate_pct || 0).toFixed(1)}% <span class="emt-muted" style="font-size:13px;">PF ${Number(sum.profit_factor || 0).toFixed(2)}</span></div>
            <div class="emt-card-sub">${Number(sum.win_count) || 0}W / ${Number(sum.loss_count) || 0}L closed</div>
          </div>
        </div>
        ${levCompareHtml}
      `;

      this.renderCharts();

      if (tablesEl) {
        const conds = Array.isArray(body.conditions) ? body.conditions : [];
        const condRowsHtml = conds.map((c) => `<tr>
          <td><strong>${esc(c.label)}</strong></td>
          <td>${statusPillHtml(c.status)}</td>
          <td><span class="emt-pill info">${esc(c.source || "PAPER")}</span></td>
          <td class="emt-wrap">${esc(c.value || "—")}</td>
          <td class="emt-wrap emt-muted">${esc(c.threshold || "—")}</td>
          <td class="emt-muted">${esc(c.evaluated_at_kst || "—")}</td>
        </tr>`).join("");

        const trades = Array.isArray(body.trades) ? body.trades : [];
        const tradeRowsHtml = trades.length
          ? trades.map((t) => {
              const cls = Number(t.pnl_usd) >= 0 ? "emt-pos" : "emt-neg";
              const reasonCls = t.exit_reason === "BREAKEVEN_STOP"
                ? "good"
                : (t.exit_reason === "HARD_SL" || t.exit_reason === "LIQUIDATION")
                  ? "bad"
                  : "info";
              return `<tr>
                <td><span class="emt-pill ${t.side === "LONG" ? "good" : "bad"}">${esc(t.side)}</span></td>
                <td>${esc(t.entry_time_kst)}</td>
                <td>${esc(t.exit_time_kst)}</td>
                <td class="emt-num">${Number(t.hold_days || 0).toFixed(1)}d</td>
                <td class="emt-num">${Number(t.size_pct).toFixed(0)}% ($${Number(t.notional_usd).toLocaleString()})</td>
                <td class="emt-num">${fmtPrice(t.entry_price)} → ${fmtPrice(t.exit_price)}</td>
                <td class="emt-num emt-muted">+${Number(t.peak_fav_pct).toFixed(2)}%</td>
                <td><span class="emt-pill ${reasonCls}">${esc(t.exit_reason)}</span>${t.intrabar_stop_hypothetical ? ' <span class="emt-muted" title="Hypothetical intrabar 15m stop fill">(intrabar)</span>' : ""}</td>
                <td class="emt-num ${cls}">${fmtSignedPct(t.net_ret_pct)}</td>
                <td class="emt-num ${cls}">${fmtSignedUsd(t.pnl_usd)}</td>
                <td class="emt-num">$${Number(t.equity_after_usd).toLocaleString()}</td>
              </tr>`;
            }).join("")
          : `<tr><td colspan="11" class="emt-muted">No closed paper trades in this ${this.config.lookback_days}d window with current rules. Try 60d or 90d lookback.</td></tr>`;

        const sigs = Array.isArray(body.entry_signals) ? body.entry_signals.slice().reverse().slice(0, 60) : [];
        const sigRowsHtml = sigs.length
          ? sigs.map((s) => `<tr>
              <td>${esc(s.time_kst)}</td>
              <td><span class="emt-pill ${s.side === "LONG" ? "good" : "bad"}">${esc(s.side)}</span></td>
              <td class="emt-num">${fmtPrice(s.price)}</td>
              <td>4H ${statePillHtml(s.states && s.states["4h"])} 1H ${statePillHtml(s.states && s.states["1h"])} 15m ${statePillHtml(s.states && s.states["15m"])}</td>
              <td><span class="emt-pill ${s.regime_4h === "LONG-ONLY" ? "good" : "bad"}">${esc(s.regime_4h)}</span></td>
              <td class="emt-num">${Number(s.adx_4h || 0).toFixed(1)}</td>
              <td class="emt-num">${s.vol_ann_pct !== null && s.vol_ann_pct !== undefined ? `${Number(s.vol_ann_pct).toFixed(1)}%` : "—"}</td>
            </tr>`).join("")
          : `<tr><td colspan="7" class="emt-muted">No qualifying completed-candle entry signals in this window under current filters.</td></tr>`;

        tablesEl.innerHTML = `
          <div class="emt-panel">
            <h3>
              <span>Per-Condition Live Evaluation (Latest Closed Candle)</span>
              <span class="emt-sub" style="margin:0;">Every toggle &amp; threshold above directly controls both this verdict table and the causal replay</span>
            </h3>
            <div class="emt-table-wrap">
              <table class="emt-table">
                <thead>
                  <tr>
                    <th>Condition</th>
                    <th>State</th>
                    <th>Source</th>
                    <th>Measured Value</th>
                    <th>Rule / Threshold</th>
                    <th>Evaluated Bar (KST)</th>
                  </tr>
                </thead>
                <tbody>${condRowsHtml}</tbody>
              </table>
            </div>
          </div>

          <div class="emt-panel">
            <h3>
              <span>Simulated Paper Trades (${trades.length} closed${op ? " · 1 open" : ""} · ${Number(sum.trades_per_month || 0).toFixed(1)}/mo · avg hold ${Number(sum.avg_hold_days || 0).toFixed(1)}d)</span>
              <span class="emt-sub" style="margin:0;">Position-aware accounting stream (${this.config.fee_bps_per_side} bp/side · Vol-Target ${this.config.use_vol_target ? `${this.config.vol_target_pct}%` : "OFF"})</span>
            </h3>
            <div class="emt-table-wrap">
              <table class="emt-table">
                <thead>
                  <tr>
                    <th>Side</th>
                    <th>Entry (KST)</th>
                    <th>Exit (KST)</th>
                    <th class="emt-num">Hold</th>
                    <th class="emt-num">Size</th>
                    <th class="emt-num">Entry → Exit</th>
                    <th class="emt-num">Peak Fav</th>
                    <th>Exit Reason</th>
                    <th class="emt-num">Net %</th>
                    <th class="emt-num">Net $</th>
                    <th class="emt-num">Equity</th>
                  </tr>
                </thead>
                <tbody>${tradeRowsHtml}</tbody>
              </table>
            </div>
          </div>

          <div class="emt-panel">
            <h3>
              <span>Position-Independent Entry Signals Stream (${Number(sum.entry_signal_count) || 0} total · showing latest ${sigs.length})</span>
              <span class="emt-sub" style="margin:0;">Evaluated as flat on every completed 15m bar — never suppressed by open positions or loss cooldown</span>
            </h3>
            <div class="emt-table-wrap">
              <table class="emt-table">
                <thead>
                  <tr>
                    <th>Closed Bar (KST)</th>
                    <th>Signal</th>
                    <th class="emt-num">Close Price</th>
                    <th>3-TF MACD States</th>
                    <th>4H EMA Regime</th>
                    <th class="emt-num">4H ADX</th>
                    <th class="emt-num">7d Ann Vol</th>
                  </tr>
                </thead>
                <tbody>${sigRowsHtml}</tbody>
              </table>
            </div>
            <div class="emt-footnote">
              Source: ${esc(body.source || "Binance Futures Public Klines (Lighter 0bp fee model)")}. Strictly paper-only; zero live execution endpoint.
            </div>
          </div>
        `;
      }
    }

    onTabActivated() {
      if (typeof document === "undefined") return;
      this.mount();
      this.resizeCharts();
      this.refresh(false);
    }

    onTabDeactivated() {
      // Zero background polling when inactive
    }
  }

  return new EmaTrendTab();
});
