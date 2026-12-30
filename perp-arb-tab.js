(function (root, factory) {
  const instance = factory();
  if (typeof module === "object" && module.exports) module.exports = instance;
  if (root) root.perpArbTab = instance;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const STORAGE_KEY = "skhynix_perp_arb_cfg_v1";
  const TAKER_FEES = Object.freeze({
    lighter_fee_bps: 0.0,
    binance_fee_bps: 5.0,
    bybit_fee_bps: 5.5,
    hyperliquid_fee_bps: 4.5,
  });
  const MAKER_FEES = Object.freeze({
    lighter_fee_bps: 0.0,
    binance_fee_bps: 2.0,
    bybit_fee_bps: 2.0,
    hyperliquid_fee_bps: 1.5,
  });

  const DEFAULT_CFG = Object.freeze({
    venue_scope: "connected",
    trade_size_usd: 1000,
    fee_mode: "taker",
    lighter_fee_bps: TAKER_FEES.lighter_fee_bps,
    binance_fee_bps: TAKER_FEES.binance_fee_bps,
    bybit_fee_bps: TAKER_FEES.bybit_fee_bps,
    hyperliquid_fee_bps: TAKER_FEES.hyperliquid_fee_bps,
    use_min_net_basis: true,
    min_net_basis_bps: 5.0,
    use_min_funding_apr: false,
    min_funding_apr: 25.0,
    use_min_vol_usd: true,
    min_vol_usd: 100000,
    max_oracle_diff_bps: 50.0,
    require_l2_verified: false,
    lookback_days: 7,
    show_blocked: true,
    chime_enabled: true,
  });

  function esc(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function clamp(num, lo, hi, fallback) {
    const v = Number(num);
    if (!Number.isFinite(v)) return fallback;
    return Math.max(lo, Math.min(hi, v));
  }

  function normalizeConfig(raw) {
    const src = raw && typeof raw === "object" ? raw : {};
    const scopeRaw = String(src.venue_scope || DEFAULT_CFG.venue_scope).toLowerCase().trim();
    const venue_scope = scopeRaw === "all" ? "all" : "connected";
    const modeRaw = String(src.fee_mode || DEFAULT_CFG.fee_mode).toLowerCase().trim();
    const fee_mode = modeRaw === "maker" || modeRaw === "custom" ? modeRaw : "taker";
    const preset = fee_mode === "maker" ? MAKER_FEES : TAKER_FEES;

    const lFee = fee_mode === "custom"
      ? clamp(src.lighter_fee_bps, 0, 30, DEFAULT_CFG.lighter_fee_bps)
      : preset.lighter_fee_bps;
    const bFee = fee_mode === "custom"
      ? clamp(src.binance_fee_bps, 0, 30, DEFAULT_CFG.binance_fee_bps)
      : preset.binance_fee_bps;
    const yFee = fee_mode === "custom"
      ? clamp(src.bybit_fee_bps, 0, 30, DEFAULT_CFG.bybit_fee_bps)
      : preset.bybit_fee_bps;
    const hFee = fee_mode === "custom"
      ? clamp(src.hyperliquid_fee_bps, 0, 30, DEFAULT_CFG.hyperliquid_fee_bps)
      : preset.hyperliquid_fee_bps;

    const lbRaw = Math.round(clamp(src.lookback_days, 1, 14, DEFAULT_CFG.lookback_days));
    const lookback_days = [1, 3, 7, 14].includes(lbRaw) ? lbRaw : DEFAULT_CFG.lookback_days;

    return {
      venue_scope,
      trade_size_usd: clamp(src.trade_size_usd, 50, 250000, DEFAULT_CFG.trade_size_usd),
      fee_mode,
      lighter_fee_bps: lFee,
      binance_fee_bps: bFee,
      bybit_fee_bps: yFee,
      hyperliquid_fee_bps: hFee,
      use_min_net_basis: src.use_min_net_basis !== undefined ? Boolean(src.use_min_net_basis) : DEFAULT_CFG.use_min_net_basis,
      min_net_basis_bps: clamp(src.min_net_basis_bps, -500, 5000, DEFAULT_CFG.min_net_basis_bps),
      use_min_funding_apr: src.use_min_funding_apr !== undefined ? Boolean(src.use_min_funding_apr) : DEFAULT_CFG.use_min_funding_apr,
      min_funding_apr: clamp(src.min_funding_apr, 0, 5000, DEFAULT_CFG.min_funding_apr),
      use_min_vol_usd: src.use_min_vol_usd !== undefined ? Boolean(src.use_min_vol_usd) : DEFAULT_CFG.use_min_vol_usd,
      min_vol_usd: clamp(src.min_vol_usd, 0, 1000000000, DEFAULT_CFG.min_vol_usd),
      max_oracle_diff_bps: clamp(src.max_oracle_diff_bps, 1, 500, DEFAULT_CFG.max_oracle_diff_bps),
      require_l2_verified: src.require_l2_verified !== undefined ? Boolean(src.require_l2_verified) : DEFAULT_CFG.require_l2_verified,
      lookback_days,
      show_blocked: src.show_blocked !== undefined ? Boolean(src.show_blocked) : DEFAULT_CFG.show_blocked,
      chime_enabled: src.chime_enabled !== undefined ? Boolean(src.chime_enabled) : DEFAULT_CFG.chime_enabled,
    };
  }

  function loadStoredConfig() {
    try {
      if (typeof localStorage === "undefined") return normalizeConfig(DEFAULT_CFG);
      const saved = localStorage.getItem(STORAGE_KEY);
      if (!saved) return normalizeConfig(DEFAULT_CFG);
      return normalizeConfig(JSON.parse(saved));
    } catch (e) {
      return normalizeConfig(DEFAULT_CFG);
    }
  }

  function saveStoredConfig(cfg) {
    try {
      if (typeof localStorage !== "undefined") localStorage.setItem(STORAGE_KEY, JSON.stringify(cfg));
    } catch (e) {}
  }

  function fmtSignedBps(val, digits = 1) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "—";
    return `${n > 0 ? "+" : ""}${n.toFixed(digits)} bp`;
  }

  function fmtSignedPct(val, digits = 1) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "—";
    return `${n > 0 ? "+" : ""}${n.toFixed(digits)}%`;
  }

  function fmtSignedUsd(val) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "—";
    return `${n >= 0 ? "+" : "-"}$${Math.abs(n).toFixed(2)}`;
  }

  function fmtCompactUsd(val) {
    const n = Number(val);
    if (!Number.isFinite(n) || n <= 0) return "—";
    if (n >= 1e9) return `$${(n / 1e9).toFixed(2)}B`;
    if (n >= 1e6) return `$${(n / 1e6).toFixed(2)}M`;
    if (n >= 1e3) return `$${(n / 1e3).toFixed(1)}k`;
    return `$${Math.round(n)}`;
  }

  function fmtPrice(val) {
    const n = Number(val);
    if (!Number.isFinite(n) || n <= 0) return "—";
    if (n >= 1000) return n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    if (n >= 10) return n.toFixed(3);
    if (n >= 0.1) return n.toFixed(4);
    return n.toPrecision(5);
  }

  function fmtAge(ms) {
    const n = Number(ms);
    if (!Number.isFinite(n) || n < 0) return "warming up";
    if (n < 1000) return "just now";
    if (n < 60000) return `${Math.round(n / 1000)}s ago`;
    return `${Math.round(n / 60000)}m ago`;
  }

  function fmtKstTick(sec) {
    const ms = Number(sec) * 1000;
    if (!Number.isFinite(ms)) return "";
    const kst = new Date(ms + 9 * 3600 * 1000);
    const mm = String(kst.getUTCMonth() + 1).padStart(2, "0");
    const dd = String(kst.getUTCDate()).padStart(2, "0");
    const hh = String(kst.getUTCHours()).padStart(2, "0");
    const mi = String(kst.getUTCMinutes()).padStart(2, "0");
    return `${mm}-${dd} ${hh}:${mi}`;
  }

  function buildScanQueryParams(cfg, opts) {
    const params = new URLSearchParams({
      venue_scope: String(cfg.venue_scope),
      trade_size_usd: String(cfg.trade_size_usd),
      fee_mode: String(cfg.fee_mode),
      lighter_fee_bps: String(cfg.lighter_fee_bps),
      binance_fee_bps: String(cfg.binance_fee_bps),
      bybit_fee_bps: String(cfg.bybit_fee_bps),
      hyperliquid_fee_bps: String(cfg.hyperliquid_fee_bps),
      use_min_net_basis: String(cfg.use_min_net_basis),
      min_net_basis_bps: String(cfg.min_net_basis_bps),
      use_min_funding_apr: String(cfg.use_min_funding_apr),
      min_funding_apr: String(cfg.min_funding_apr),
      use_min_vol_usd: String(cfg.use_min_vol_usd),
      min_vol_usd: String(cfg.min_vol_usd),
      max_oracle_diff_bps: String(cfg.max_oracle_diff_bps),
      require_l2_verified: String(cfg.require_l2_verified),
      show_blocked: String(cfg.show_blocked),
      limit: "40",
    });
    if (opts && opts.refresh) params.set("refresh", "true");
    return params.toString();
  }

  function buildHistoryQueryParams(pair, cfg) {
    const params = new URLSearchParams({
      asset: String(pair.asset || "SKHY"),
      long_venue: String(pair.long_venue || "Lighter"),
      short_venue: String(pair.short_venue || "Binance"),
      lookback_days: String(cfg.lookback_days || 7),
      trade_size_usd: String(cfg.trade_size_usd || 1000),
    });
    return params.toString();
  }

  function condPillHtml(status, label, title) {
    const st = String(status || "WAITING");
    const cls = st === "PASS" ? "good" : st === "OFF" ? "muted" : st === "BLOCKED" ? "bad" : "wait";
    return `<span class="xpa-pill ${cls}" title="${esc(title || "")}">${esc(label)}: ${esc(st)}</span>`;
  }

  function precisionPillHtml(prec, l2Filled) {
    if (prec === "L2_VWAP") {
      return l2Filled
        ? `<span class="xpa-pill good" title="Live simultaneous L2 order book VWAP fill verified">L2 VWAP</span>`
        : `<span class="xpa-pill wait" title="Live L2 order book thinner than reference size">L2 THIN</span>`;
    }
    if (prec === "TOP_BOOK") {
      return `<span class="xpa-pill info" title="Live top-of-book bid/ask quote (click row for full L2 ladder)">TOP BOOK</span>`;
    }
    return `<span class="xpa-pill muted" title="Mark-price estimate (click row to inspect live simultaneous L2 book)">MARK EST</span>`;
  }

  function playAlertChime() {
    try {
      if (typeof window === "undefined") return false;
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return false;
      const ctx = new AudioCtx();
      [523.25, 783.99, 1046.5].forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.value = freq;
        const t0 = ctx.currentTime + idx * 0.1;
        gain.gain.setValueAtTime(0.0001, t0);
        gain.gain.exponentialRampToValueAtTime(0.13, t0 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.28);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(t0);
        osc.stop(t0 + 0.3);
      });
      setTimeout(() => { try { ctx.close(); } catch (e) {} }, 1100);
      return true;
    } catch (e) {
      return false;
    }
  }

  const CSS = `
    .xpa { color: #0f172a; font-size: 13px; padding: 10px 4px 28px; }
    .xpa-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; border-bottom: 1px solid #e2e8f0; padding-bottom: 12px; margin-bottom: 14px; }
    .xpa-head h2 { margin: 0; font-size: 20px; font-weight: 700; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
    .xpa-sub { color: #64748b; font-size: 12px; margin-top: 4px; }
    .xpa-meta { text-align: right; font-size: 12px; color: #475569; line-height: 1.5; }
    .xpa-stale { color: #b91c1c; font-weight: 700; }
    .xpa-badge-ro { display: inline-block; font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; background: #0f766e; color: #fff; letter-spacing: 0.03em; }
    .xpa-error { background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; padding: 9px 12px; border-radius: 8px; margin-bottom: 12px; font-size: 12.5px; display: flex; justify-content: space-between; align-items: center; gap: 10px; }
    .xpa-alert-banner { background: #ecfdf5; border: 1px solid #6ee7b7; color: #065f46; padding: 10px 14px; border-radius: 8px; margin-bottom: 12px; font-weight: 600; font-size: 12.5px; }
    .xpa-warn-banner { background: #fffbeb; border: 1px solid #fde68a; color: #92400e; padding: 8px 12px; border-radius: 8px; margin-bottom: 10px; font-size: 12px; line-height: 1.45; }
    .xpa-grid-kpi { display: grid; grid-template-columns: repeat(auto-fit, minmax(155px, 1fr)); gap: 10px; margin-bottom: 14px; }
    .xpa-kpi { background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 10px 12px; }
    .xpa-kpi-label { font-size: 11px; color: #64748b; text-transform: uppercase; letter-spacing: 0.04em; }
    .xpa-kpi-val { font-size: 18px; font-weight: 700; margin-top: 3px; color: #0f172a; font-variant-numeric: tabular-nums; }
    .xpa-kpi-val.pos { color: #059669; }
    .xpa-kpi-val.warn { color: #b45309; }
    .xpa-panel { background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px 14px; margin-bottom: 14px; }
    .xpa-panel h3 { margin: 0 0 8px; font-size: 14px; font-weight: 700; display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
    .xpa-controls { display: flex; flex-wrap: wrap; gap: 12px 18px; align-items: flex-end; margin-top: 6px; }
    .xpa-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: #334155; }
    .xpa-field label { font-weight: 600; display: inline-flex !important; flex-direction: row !important; align-items: center !important; gap: 6px !important; width: auto !important; margin: 0 !important; text-transform: none !important; letter-spacing: 0 !important; white-space: nowrap; cursor: pointer; }
    .xpa-field input[type="number"] { width: 88px !important; min-width: 84px; padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 13px; font-family: inherit; font-variant-numeric: tabular-nums; }
    .xpa-field input[type="checkbox"] { width: 15px !important; min-width: 15px !important; height: 15px !important; margin: 0 !important; padding: 0 !important; flex: 0 0 auto !important; display: inline-block !important; accent-color: #0f766e; cursor: pointer; }
    .xpa-presets { display: flex; gap: 4px; flex-wrap: wrap; align-items: center; }
    .xpa-btn { width: auto !important; min-width: 0 !important; height: auto !important; flex: 0 0 auto !important; display: inline-flex !important; align-items: center; justify-content: center; white-space: nowrap; padding: 5px 10px !important; border: 1px solid #cbd5e1; border-radius: 6px; background: #f8fafc; color: #0f172a; font-size: 12px; font-weight: 600; cursor: pointer; }
    .xpa-btn:hover { background: #e2e8f0; }
    .xpa-btn.active { background: #0f172a; color: #fff; border-color: #0f172a; }
    .xpa-safeguard-bar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; padding: 9px 12px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; margin-bottom: 14px; font-size: 11.5px; color: #334155; }
    .xpa-table-wrap { overflow-x: auto; }
    .xpa-table { width: 100%; border-collapse: collapse; font-size: 12px; }
    .xpa-table th { text-align: left !important; padding: 7px 6px; border-bottom: 2px solid #e2e8f0; color: #475569; font-size: 10.5px; text-transform: uppercase; letter-spacing: 0.03em; white-space: nowrap; }
    .xpa-table th.xpa-num { text-align: right !important; }
    .xpa-table td { text-align: left !important; padding: 7px 6px; border-bottom: 1px solid #f1f5f9; vertical-align: middle; white-space: nowrap; }
    .xpa-table td.xpa-conds { white-space: normal !important; min-width: 145px; line-height: 1.5; }
    .xpa-table td.xpa-num { text-align: right !important; font-variant-numeric: tabular-nums; }
    .xpa-table tbody tr.xpa-row-clickable { cursor: pointer; transition: background 0.12s ease; }
    .xpa-table tbody tr.xpa-row-clickable:hover { background: #f8fafc; }
    .xpa-table tbody tr.xpa-row-hit { background: #ecfdf5; }
    .xpa-table tbody tr.xpa-row-hit:hover { background: #d1fae5; }
    .xpa-table tbody tr.xpa-row-selected { outline: 2px solid #0284c7; outline-offset: -2px; background: #eff6ff !important; }
    .xpa-pos { color: #059669; font-weight: 700; }
    .xpa-neg { color: #dc2626; }
    .xpa-muted { color: #64748b; }
    .xpa-sub-txt { display: block; font-size: 11px; color: #64748b; font-weight: 400; margin-top: 2px; }
    .xpa-pill { display: inline-block; padding: 2px 6px; border-radius: 5px; font-size: 10.5px; font-weight: 700; letter-spacing: 0.02em; margin-right: 3px; }
    .xpa-pill.good { background: #dcfce7; color: #166534; }
    .xpa-pill.wait { background: #fef3c7; color: #92400e; }
    .xpa-pill.bad { background: #fee2e2; color: #991b1b; }
    .xpa-pill.info { background: #dbeafe; color: #1e40af; }
    .xpa-pill.purple { background: #ede9fe; color: #5b21b6; }
    .xpa-pill.muted { background: #f1f5f9; color: #64748b; }
    .xpa-table td.xpa-reasons { white-space: normal !important; min-width: 240px; font-size: 11.5px; color: #991b1b; line-height: 1.4; }
    .xpa-drill-grid { display: grid; grid-template-columns: minmax(0, 1.55fr) minmax(300px, 1fr); gap: 14px; align-items: start; }
    @media (max-width: 980px) { .xpa-drill-grid { grid-template-columns: 1fr; } }
    .xpa-chart-host { width: 100%; height: 270px; position: relative; border: 1px solid #e2e8f0; border-radius: 8px; background: #ffffff; overflow: hidden; }
    .xpa-stat-strip { display: flex; flex-wrap: wrap; gap: 8px 16px; padding: 8px 10px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; margin-bottom: 10px; font-size: 12px; font-variant-numeric: tabular-nums; }
    .xpa-funding-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; margin-top: 10px; }
    .xpa-mini-card { border: 1px solid #e2e8f0; border-radius: 8px; padding: 9px 11px; background: #f8fafc; }
    .xpa-mini-card h4 { margin: 0 0 6px; font-size: 12px; font-weight: 700; color: #0f172a; display: flex; justify-content: space-between; align-items: center; }
  `;

  class PerpArbTab {
    constructor() {
      this.config = loadStoredConfig();
      this.payload = null;
      this.connected = false;
      this.pairsScanned = 0;
      this.l2Count = 0;
      this.qualifiedCount = 0;
      this.blockedCount = 0;
      this.streamError = "";
      this.inflight = false;
      this.mounted = false;
      this.selectedPair = null;
      this.historyPayload = null;
      this.historyError = "";
      this.historyLoading = false;
      this.historyAbort = null;
      this.scanAbort = null;
      this.historyChart = null;
      this.historySeries = null;
      this.historyRawSeries = null;
      this.historyResizeObserver = null;
      this.chartReady = false;
      this.historyBarsCount = 0;
      this.chimeSeenIds = new Set();

      // Export helpers for unit tests
      this.normalizeConfig = normalizeConfig;
      this.buildScanQueryParams = buildScanQueryParams;
      this.buildHistoryQueryParams = buildHistoryQueryParams;
      this.fmtSignedBps = fmtSignedBps;
      this.fmtSignedPct = fmtSignedPct;
      this.fmtSignedUsd = fmtSignedUsd;
      this.fmtCompactUsd = fmtCompactUsd;
    }

    mount() {
      if (this.mounted || typeof document === "undefined") return;
      const host = document.getElementById("tabContentPerpArb");
      if (!host) return;
      host.classList.remove("mainTabLoading");
      host.removeAttribute("aria-busy");
      host.innerHTML = "";
      const style = document.createElement("style");
      style.textContent = CSS;
      host.appendChild(style);
      const root = document.createElement("div");
      root.id = "perpArbRoot";
      root.className = "xpa";
      root.innerHTML = `
        <div id="perpArbControlsWrap"></div>
        <div id="perpArbLiveWrap"><p class="xpa-sub">Scanning live cross-exchange perpetual books &amp; funding rates…</p></div>
        <div id="perpArbDrilldownWrap"></div>
        <div id="perpArbBlockedWrap"></div>
      `;
      host.appendChild(root);
      this.renderControls();
      root.addEventListener("change", (ev) => this.onControlChange(ev));
      root.addEventListener("click", (ev) => this.onClick(ev));
      root.addEventListener("keydown", (ev) => this.onKeyDown(ev));
      this.mounted = true;
      this.renderLive();
    }

    renderControls() {
      if (typeof document === "undefined") return;
      const wrap = document.getElementById("perpArbControlsWrap");
      if (!wrap) return;
      const c = this.config;
      const sizePresets = [500, 1000, 5000, 25000]
        .map((sz) => `<button type="button" class="xpa-btn${c.trade_size_usd === sz ? " active" : ""}" data-size-preset="${sz}">$${sz >= 1000 ? `${sz / 1000}k` : sz}</button>`)
        .join("");

      wrap.innerHTML = `
        <div class="xpa-head">
          <div>
            <h2>Cross-Exchange Perp Basis &amp; Funding Scanner <span class="xpa-badge-ro">READ ONLY · ON-DEMAND</span></h2>
            <div class="xpa-sub">Live perpetual basis, simultaneous L2 VWAP depth, USDC/USDT FX alignment, and multi-interval funding carry across Lighter, Binance, Bybit &amp; Hyperliquid. No order path.</div>
          </div>
          <div class="xpa-meta" id="perpArbMeta">Connecting…</div>
        </div>
        <div class="xpa-panel">
          <h3>
            <span>Strategy Conditions &amp; Fee Assumptions (Live Re-Evaluation)</span>
            <span style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
              <button type="button" class="xpa-btn${c.venue_scope === "connected" ? " active" : ""}" data-scope="connected">Lighter ↔ Binance</button>
              <button type="button" class="xpa-btn${c.venue_scope === "all" ? " active" : ""}" data-scope="all">All 4 Perp Venues</button>
              <button type="button" class="xpa-btn" data-action="test-chime">Test chime</button>
              <button type="button" class="xpa-btn" data-action="refresh">Refresh now</button>
            </span>
          </h3>
          <div class="xpa-controls">
            <div class="xpa-field">
              <label for="xpaSize">Trade Size ($)</label>
              <input id="xpaSize" data-field="trade_size_usd" type="number" min="50" max="250000" step="100" value="${c.trade_size_usd}">
              <div class="xpa-presets">${sizePresets}</div>
            </div>
            <div class="xpa-field">
              <label>Fee Preset (per side)</label>
              <div class="xpa-presets">
                <button type="button" class="xpa-btn${c.fee_mode === "taker" ? " active" : ""}" data-fee-mode="taker">Taker</button>
                <button type="button" class="xpa-btn${c.fee_mode === "maker" ? " active" : ""}" data-fee-mode="maker">Maker</button>
              </div>
              <span class="xpa-sub-txt">L:${c.lighter_fee_bps} · Bin:${c.binance_fee_bps} · Byb:${c.bybit_fee_bps} · HL:${c.hyperliquid_fee_bps} bp</span>
            </div>
            <div class="xpa-field">
              <label for="xpaLFee">Lighter (bp)</label>
              <input id="xpaLFee" data-field="lighter_fee_bps" type="number" min="0" max="30" step="0.5" value="${c.lighter_fee_bps}">
            </div>
            <div class="xpa-field">
              <label for="xpaBFee">Binance (bp)</label>
              <input id="xpaBFee" data-field="binance_fee_bps" type="number" min="0" max="30" step="0.5" value="${c.binance_fee_bps}">
            </div>
            <div class="xpa-field">
              <label><input type="checkbox" data-field="use_min_net_basis" ${c.use_min_net_basis ? "checked" : ""}> Min Net Basis (bp)</label>
              <input data-field="min_net_basis_bps" type="number" min="-500" max="5000" step="1" value="${c.min_net_basis_bps}" ${c.use_min_net_basis ? "" : "disabled"}>
            </div>
            <div class="xpa-field">
              <label><input type="checkbox" data-field="use_min_funding_apr" ${c.use_min_funding_apr ? "checked" : ""}> Min Funding APR (%)</label>
              <input data-field="min_funding_apr" type="number" min="0" max="5000" step="5" value="${c.min_funding_apr}" ${c.use_min_funding_apr ? "" : "disabled"}>
            </div>
            <div class="xpa-field">
              <label><input type="checkbox" data-field="use_min_vol_usd" ${c.use_min_vol_usd ? "checked" : ""}> Min 24h Vol ($)</label>
              <input data-field="min_vol_usd" type="number" min="0" max="1000000000" step="50000" value="${c.min_vol_usd}" ${c.use_min_vol_usd ? "" : "disabled"}>
            </div>
            <div class="xpa-field">
              <label for="xpaOracle">Max Oracle Diff (bp)</label>
              <input id="xpaOracle" data-field="max_oracle_diff_bps" type="number" min="1" max="500" step="5" value="${c.max_oracle_diff_bps}">
            </div>
            <div class="xpa-field" style="gap:6px;">
              <label><input type="checkbox" data-field="require_l2_verified" ${c.require_l2_verified ? "checked" : ""}> Require L2 VWAP verified</label>
              <label><input type="checkbox" data-field="chime_enabled" ${c.chime_enabled ? "checked" : ""}> Chime on double-convergence</label>
              <label><input type="checkbox" data-field="show_blocked" ${c.show_blocked ? "checked" : ""}> Show blocked oracle audit</label>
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
      if (field === "lighter_fee_bps" || field === "binance_fee_bps" || field === "bybit_fee_bps" || field === "hyperliquid_fee_bps") {
        next.fee_mode = "custom";
      }
      this.config = normalizeConfig(next);
      saveStoredConfig(this.config);
      if (["use_min_net_basis", "use_min_funding_apr", "use_min_vol_usd", "lighter_fee_bps", "binance_fee_bps"].includes(field)) {
        this.renderControls();
      }
      this.refresh(false);
    }

    onKeyDown(event) {
      if (event.key !== "Enter" && event.key !== " ") return;
      const rowEl = event.target && event.target.closest ? event.target.closest("tr[data-pair-id]") : null;
      if (!rowEl) return;
      event.preventDefault();
      this._selectRowById(rowEl.getAttribute("data-pair-id"));
    }

    onClick(event) {
      const target = event.target;
      if (!target || !target.closest) return;

      const scopeBtn = target.closest("[data-scope]");
      if (scopeBtn) {
        this.config = normalizeConfig(Object.assign({}, this.config, {
          venue_scope: scopeBtn.getAttribute("data-scope"),
        }));
        saveStoredConfig(this.config);
        this.renderControls();
        this.refresh(false);
        return;
      }

      const feeBtn = target.closest("[data-fee-mode]");
      if (feeBtn) {
        this.config = normalizeConfig(Object.assign({}, this.config, {
          fee_mode: feeBtn.getAttribute("data-fee-mode"),
        }));
        saveStoredConfig(this.config);
        this.renderControls();
        this.refresh(false);
        return;
      }

      const preset = target.closest("[data-size-preset]");
      if (preset) {
        this.config = normalizeConfig(Object.assign({}, this.config, {
          trade_size_usd: Number(preset.getAttribute("data-size-preset")),
        }));
        saveStoredConfig(this.config);
        this.renderControls();
        this.refresh(false);
        if (this.selectedPair) this.loadHistory(this.selectedPair);
        return;
      }

      const lbBtn = target.closest("[data-lookback]");
      if (lbBtn) {
        this.config = normalizeConfig(Object.assign({}, this.config, {
          lookback_days: Number(lbBtn.getAttribute("data-lookback")),
        }));
        saveStoredConfig(this.config);
        if (this.selectedPair) this.loadHistory(this.selectedPair);
        return;
      }

      if (target.closest("[data-action='refresh']")) {
        this.refresh(true);
        return;
      }

      if (target.closest("[data-action='refresh-history']")) {
        if (this.selectedPair) this.loadHistory(this.selectedPair);
        return;
      }

      if (target.closest("[data-action='test-chime']")) {
        playAlertChime();
        return;
      }

      const rowEl = target.closest("tr[data-pair-id]");
      if (rowEl) {
        this._selectRowById(rowEl.getAttribute("data-pair-id"));
      }
    }

    _selectRowById(pairId) {
      const opps = (this.payload && Array.isArray(this.payload.opportunities)) ? this.payload.opportunities : [];
      const found = opps.find((r) => r.id === pairId);
      if (!found) return;
      this.selectedPair = {
        id: found.id,
        asset: found.asset,
        long_venue: found.long_venue,
        short_venue: found.short_venue,
      };
      if (typeof document !== "undefined") {
        document.querySelectorAll("#perpArbLiveWrap tr[data-pair-id]").forEach((tr) => {
          tr.classList.toggle("xpa-row-selected", tr.getAttribute("data-pair-id") === found.id);
        });
      }
      this.loadHistory(this.selectedPair);
    }

    checkChime(payload) {
      if (!this.config.chime_enabled || !payload) return [];
      const opps = Array.isArray(payload.opportunities) ? payload.opportunities : [];
      const hits = [];
      for (const row of opps) {
        if (!row.alert_qualified) continue;
        const key = `${row.id}:${Math.floor(Number(payload.last_scan_ms || 0) / 300000)}`;
        if (!this.chimeSeenIds.has(key)) {
          this.chimeSeenIds.add(key);
          hits.push(row.id);
        }
      }
      if (hits.length > 0) playAlertChime();
      return hits;
    }

    applyPayload(payload) {
      this.payload = payload && typeof payload === "object" ? payload : null;
      const body = this.payload || {};
      const sum = body.summary || {};
      this.connected = Boolean(body.connected);
      this.pairsScanned = Number(sum.pairs_scanned) || 0;
      this.l2Count = Number(sum.l2_enriched_count) || 0;
      this.qualifiedCount = Number(sum.qualified_count) || 0;
      this.blockedCount = Number(sum.blocked_oracle_count) || 0;
      this.streamError = !body.ok && body.error
        ? String(body.error)
        : (!this.connected && this.pairsScanned === 0 ? (body.error || "Scanner warming up…") : "");
      this.checkChime(this.payload);
    }

    async refresh(forceRefresh = false) {
      if (typeof fetch !== "function") return;
      if (this.scanAbort) {
        try { this.scanAbort.abort(); } catch (e) {}
      }
      const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
      this.scanAbort = ctrl;
      this.inflight = true;
      let timedOut = false;
      const timeoutId = ctrl ? setTimeout(() => {
        timedOut = true;
        try { ctrl.abort(); } catch (e) {}
      }, 45000) : 0;
      const btn = typeof document !== "undefined" ? document.querySelector("#perpArbControlsWrap [data-action='refresh']") : null;
      if (btn) btn.textContent = forceRefresh ? "Scanning…" : "Loading…";
      try {
        const resp = await fetch(
          `api/perp-arb/scan?${buildScanQueryParams(this.config, { refresh: Boolean(forceRefresh) })}`,
          ctrl ? { signal: ctrl.signal } : {}
        );
        if (!resp.ok) throw new Error(`Perp arb scanner HTTP ${resp.status}`);
        const data = await resp.json();
        if (ctrl && ctrl.signal.aborted) return;
        this.applyPayload(data);
      } catch (error) {
        if (error && error.name === "AbortError" && !timedOut) return;
        this.streamError = timedOut || (error && error.name === "TimeoutError")
          ? "Cross-exchange perp scan timed out (45s) — click Retry"
          : String((error && error.message) || error);
      } finally {
        if (timeoutId) clearTimeout(timeoutId);
        if (this.scanAbort === ctrl) {
          this.scanAbort = null;
          this.inflight = false;
          if (btn) btn.textContent = "Refresh now";
        }
      }
      if (ctrl && ctrl.signal.aborted && !timedOut) return;
      this.renderLive();
      // Auto-select top pair (or keep existing selection if still visible) and load its 7-day history
      const opps = (this.payload && Array.isArray(this.payload.opportunities)) ? this.payload.opportunities : [];
      if (opps.length > 0) {
        const stillThere = this.selectedPair && opps.find((r) => r.id === this.selectedPair.id);
        const nextPair = stillThere || opps[0];
        const changed = !this.selectedPair || this.selectedPair.id !== nextPair.id;
        this.selectedPair = {
          id: nextPair.id,
          asset: nextPair.asset,
          long_venue: nextPair.long_venue,
          short_venue: nextPair.short_venue,
        };
        if (changed || !this.historyPayload || forceRefresh) {
          this.loadHistory(this.selectedPair);
        } else {
          this.renderDrilldown();
        }
      }
      if (typeof window !== "undefined" && window.updateMainTabLoading) {
        window.updateMainTabLoading("perpArb");
      }
    }

    async loadHistory(pair) {
      if (!pair || typeof fetch !== "function") return;
      if (this.historyAbort) {
        try { this.historyAbort.abort(); } catch (e) {}
      }
      const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
      this.historyAbort = ctrl;
      this.historyLoading = true;
      this.historyError = "";
      this.renderDrilldown();

      try {
        const qs = buildHistoryQueryParams(pair, this.config);
        const resp = await fetch(`api/perp-arb/history?${qs}`, ctrl ? { signal: ctrl.signal } : {});
        if (!resp.ok) throw new Error(`History HTTP ${resp.status}`);
        const data = await resp.json();
        if (ctrl && ctrl.signal.aborted) return;
        if (!data || !data.ok) {
          this.historyError = (data && data.error) || "Unable to load pair history";
          this.historyPayload = null;
        } else {
          this.historyPayload = data;
          this.historyError = "";
          this.historyBarsCount = Array.isArray(data.bars) ? data.bars.length : 0;
        }
      } catch (error) {
        if (error && error.name === "AbortError") return;
        this.historyError = String((error && error.message) || error);
      } finally {
        if (!ctrl || !ctrl.signal.aborted) {
          this.historyLoading = false;
          this.renderDrilldown();
        }
      }
    }

    destroyHistoryChart() {
      if (this.historyResizeObserver) {
        try { this.historyResizeObserver.disconnect(); } catch (e) {}
        this.historyResizeObserver = null;
      }
      if (this.historyChart) {
        try { this.historyChart.remove(); } catch (e) {}
        this.historyChart = null;
        this.historySeries = null;
        this.historyRawSeries = null;
      }
      this.chartReady = false;
    }

    renderHistoryChart(hist) {
      this.destroyHistoryChart();
      if (typeof document === "undefined" || typeof window === "undefined" || !window.LightweightCharts) return;
      const host = document.getElementById("perpArbHistoryChart");
      if (!host) return;
      const bars = Array.isArray(hist && hist.bars) ? hist.bars : [];
      if (bars.length < 2) return;

      const width = Math.max(320, host.clientWidth || 640);
      const chart = window.LightweightCharts.createChart(host, {
        width,
        height: 270,
        layout: { background: { color: "#ffffff" }, textColor: "#334155", fontSize: 11 },
        grid: { vertLines: { color: "#f1f5f9" }, horzLines: { color: "#f1f5f9" } },
        rightPriceScale: { borderColor: "#e2e8f0" },
        timeScale: {
          borderColor: "#e2e8f0",
          timeVisible: true,
          secondsVisible: false,
          tickMarkFormatter: (t) => fmtKstTick(t),
        },
        localization: {
          timeFormatter: (t) => `${fmtKstTick(t)} KST`,
          priceFormatter: (p) => `${Number(p) >= 0 ? "+" : ""}${Number(p).toFixed(1)} bp`,
        },
        crosshair: { mode: 0 },
      });

      const series = chart.addLineSeries({
        color: "#0f172a",
        lineWidth: 2,
        title: "FX-Adj Spread (bp)",
        priceLineVisible: true,
        lastValueVisible: true,
      });
      series.setData(bars.map((b) => ({ time: Number(b.time), value: Number(b.fx_adj_spread_bps) })));

      const stats = hist.stats || {};
      if (Number.isFinite(Number(stats.p90_bps))) {
        series.createPriceLine({ price: Number(stats.p90_bps), color: "#059669", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "P90" });
      }
      if (Number.isFinite(Number(stats.median_bps))) {
        series.createPriceLine({ price: Number(stats.median_bps), color: "#0284c7", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "Median" });
      }
      if (Number.isFinite(Number(stats.p10_bps))) {
        series.createPriceLine({ price: Number(stats.p10_bps), color: "#dc2626", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "P10" });
      }

      if (Math.abs(Number(hist.fx_offset_bps) || 0) >= 0.5) {
        const rawSeries = chart.addLineSeries({
          color: "#94a3b8",
          lineWidth: 1,
          lineStyle: 2,
          title: "Raw Spread (bp)",
          priceLineVisible: false,
          lastValueVisible: false,
        });
        rawSeries.setData(bars.map((b) => ({ time: Number(b.time), value: Number(b.raw_spread_bps) })));
        this.historyRawSeries = rawSeries;
      }

      chart.timeScale().fitContent();
      this.historyChart = chart;
      this.historySeries = series;
      this.chartReady = true;

      if (typeof ResizeObserver === "function") {
        const ro = new ResizeObserver(() => {
          if (this.historyChart && host.clientWidth > 0) {
            this.historyChart.applyOptions({ width: host.clientWidth });
          }
        });
        ro.observe(host);
        this.historyResizeObserver = ro;
      }
    }

    renderLive() {
      if (typeof document === "undefined") return;
      const metaEl = document.getElementById("perpArbMeta");
      const liveEl = document.getElementById("perpArbLiveWrap");
      if (!liveEl) return;

      const body = this.payload || {};
      const sum = body.summary || {};
      const usdc = body.usdc_usdt || {};
      const vstat = body.venue_status || {};
      const stale = Number(body.data_age_ms) > 60000;

      if (metaEl) {
        const venueBadges = ["Lighter", "Binance", "Bybit", "Hyperliquid"]
          .map((v) => {
            const st = vstat[v];
            if (!st) return "";
            const cls = st.ok ? "good" : (st.deferred ? "muted" : "bad");
            const txt = st.ok ? st.markets : (st.deferred ? "on-demand" : "ERR");
            return `<span class="xpa-pill ${cls}" title="${esc(st.error || `${st.markets} active perps`)}">${v}: ${txt}</span>`;
          })
          .join("");
        metaEl.innerHTML = `
          <div>${esc(body.server_time_kst || "Waiting for KST clock")} · ON-DEMAND</div>
          <div class="${stale ? "xpa-stale" : ""}">Last scan: ${esc(fmtAge(body.data_age_ms))} (${Number(body.scan_duration_ms) || 0}ms · #${Number(body.scan_count) || 0}) · USDC/USDT ${Number(usdc.mid || 1).toFixed(5)} (${fmtSignedBps(usdc.basis_bps || 0)})</div>
          <div style="margin-top:3px;">${venueBadges}</div>
        `;
      }

      const opps = Array.isArray(body.opportunities) ? body.opportunities : [];
      const blocked = Array.isArray(body.blocked_audit) ? body.blocked_audit : [];
      const dblHits = opps.filter((r) => r.qualified && r.double_convergence);

      const errHtml = this.streamError
        ? `<div class="xpa-error"><span>${esc(this.streamError)}</span><button type="button" class="xpa-btn" data-action="refresh">Retry</button></div>`
        : "";
      const alertBanner = dblHits.length > 0
        ? `<div class="xpa-alert-banner">DOUBLE-CONVERGENCE QUALIFIED (${dblHits.length}): ${dblHits.slice(0, 4).map((r) => `${esc(r.asset)} (${esc(r.long_venue)}→${esc(r.short_venue)}) ${fmtSignedBps(r.net_basis_bps)} net · ${fmtSignedPct(r.net_funding_apr)} APR`).join(" · ")}</div>`
        : "";

      const rowsHtml = opps.length
        ? opps.map((r) => {
            const conds = r.conditions || {};
            const selCls = this.selectedPair && this.selectedPair.id === r.id ? " xpa-row-selected" : "";
            const hitCls = r.qualified ? " xpa-row-hit" : "";
            const basisCls = r.net_basis_bps > 0 ? "xpa-pos" : "xpa-neg";
            const aprCls = r.net_funding_apr > 0 ? "xpa-pos" : r.net_funding_apr < 0 ? "xpa-neg" : "xpa-muted";
            const beTxt = r.breakeven_hours === 0
              ? `<span class="xpa-pos">0h (instant)</span>`
              : (r.breakeven_hours !== null && r.breakeven_hours !== undefined ? `${Number(r.breakeven_hours).toFixed(1)}h` : "—");
            const tiers = r.depth_tiers_bps || {};
            const tierSub = tiers["5k"] !== null && tiers["5k"] !== undefined
              ? `$5k: ${fmtSignedBps(tiers["5k"])}${tiers["25k"] !== null && tiers["25k"] !== undefined ? ` · $25k: ${fmtSignedBps(tiers["25k"])}` : ""}`
              : (r.min_top10_depth_usd ? `top10 ≥ ${fmtCompactUsd(r.min_top10_depth_usd)}` : `oracle Δ ${Number(r.oracle_diff_bps).toFixed(1)}bp`);

            const statusHtml = [
              r.double_convergence ? `<span class="xpa-pill purple" title="Both net basis > 0 and net funding APR > +5%">DBL CONV</span>` : "",
              r.qualified
                ? `<span class="xpa-pill good">QUALIFIED</span>`
                : [
                    conds.min_net_basis_bps?.status !== "OFF" ? condPillHtml(conds.min_net_basis_bps?.status, "BASIS", `Net ${fmtSignedBps(conds.min_net_basis_bps?.value)} vs ${fmtSignedBps(conds.min_net_basis_bps?.threshold)}`) : "",
                    conds.min_funding_apr?.status !== "OFF" ? condPillHtml(conds.min_funding_apr?.status, "APR", `${fmtSignedPct(conds.min_funding_apr?.value)} vs ${fmtSignedPct(conds.min_funding_apr?.threshold)}`) : "",
                    conds.min_vol_usd?.status !== "OFF" ? condPillHtml(conds.min_vol_usd?.status, "VOL", `${fmtCompactUsd(conds.min_vol_usd?.value)} vs ${fmtCompactUsd(conds.min_vol_usd?.threshold)}`) : "",
                    conds.require_l2_verified?.status !== "OFF" ? condPillHtml(conds.require_l2_verified?.status, "L2", `${conds.require_l2_verified?.value}`) : "",
                  ].join(""),
            ].join("");

            return `<tr class="xpa-row-clickable${hitCls}${selCls}" tabindex="0" data-pair-id="${esc(r.id)}">
              <td><strong>${esc(r.asset)}</strong><span class="xpa-sub-txt">${esc(r.fx_mode === "USD_VS_USDT" ? `FX ${fmtSignedBps(r.fx_offset_bps)}` : r.fx_mode)} · idx Δ ${Number(r.oracle_diff_bps).toFixed(1)}bp</span></td>
              <td><strong>Long ${esc(r.long_venue)}</strong> → Short ${esc(r.short_venue)}<span class="xpa-sub-txt">${fmtPrice(r.long_price)} / ${fmtPrice(r.short_price)}</span></td>
              <td>${precisionPillHtml(r.quote_precision, r.l2_filled)}<span class="xpa-sub-txt">${esc(tierSub)}</span></td>
              <td class="xpa-num">${fmtSignedBps(r.exec_basis_bps)}<span class="xpa-sub-txt">raw ${fmtSignedBps(r.raw_basis_bps)} · fee -${Number(r.round_trip_fee_bps).toFixed(1)}bp</span></td>
              <td class="xpa-num ${basisCls}">${fmtSignedBps(r.net_basis_bps)}<span class="xpa-sub-txt">${fmtSignedUsd(r.net_basis_usd)}</span></td>
              <td class="xpa-num ${aprCls}">${fmtSignedPct(r.net_funding_apr)}<span class="xpa-sub-txt">${fmtSignedPct(r.net_fr_8h_pct, 3)}/8h (${fmtSignedUsd(r.daily_funding_usd)}/d)</span></td>
              <td class="xpa-num xpa-muted">L:${fmtSignedPct(r.long_fr_8h_pct, 3)}<span class="xpa-sub-txt">S:${fmtSignedPct(r.short_fr_8h_pct, 3)}</span></td>
              <td class="xpa-num">${beTxt}</td>
              <td class="xpa-num">${fmtCompactUsd(r.min_vol_24h_usd)}</td>
              <td class="xpa-conds">${statusHtml}</td>
            </tr>`;
          }).join("")
        : `<tr><td colspan="10" class="xpa-muted">No active cross-exchange perp pairs loaded yet.</td></tr>`;

      const blockedHtml = this.config.show_blocked
        ? `<div class="xpa-panel">
            <h3><span>3. Execution Safeguard Audit — Blocked Divergent Oracles &amp; Ticker Collisions (${blocked.length})</span><span class="xpa-sub" style="margin:0;">Quarantined so pre-IPO oracle divergences (e.g. OPENAI) or ticker collisions (e.g. BB) never fire fake arb alerts</span></h3>
            <div class="xpa-table-wrap">
              <table class="xpa-table">
                <thead><tr><th>Asset</th><th>Venues</th><th class="xpa-num">Long / Short Index</th><th class="xpa-num">Oracle Δ</th><th class="xpa-num">Min 24h Vol</th><th>Blocking Safeguard</th></tr></thead>
                <tbody>
                  ${blocked.length
                    ? blocked.map((r) => {
                        const detail = (r.safeguards && r.safeguards.ORACLE_MATCH && r.safeguards.ORACLE_MATCH.detail) || "BLOCKED";
                        return `<tr>
                          <td><strong>${esc(r.asset)}</strong></td>
                          <td>${esc(r.long_venue)} (${esc(r.long_symbol)}) ↔ ${esc(r.short_venue)} (${esc(r.short_symbol)})</td>
                          <td class="xpa-num">${fmtPrice(r.long_index)} / ${fmtPrice(r.short_index)}</td>
                          <td class="xpa-num xpa-neg">${Number(r.oracle_diff_bps).toFixed(1)} bp</td>
                          <td class="xpa-num">${fmtCompactUsd(r.min_vol_24h_usd)}</td>
                          <td class="xpa-reasons">${esc(detail)}</td>
                        </tr>`;
                      }).join("")
                    : `<tr><td colspan="6" class="xpa-muted">No blocked oracle mismatches in current venue scope.</td></tr>`}
                </tbody>
              </table>
            </div>
          </div>`
        : "";

      liveEl.innerHTML = `
        ${errHtml}
        ${alertBanner}
        <div class="xpa-safeguard-bar">
          <strong>Hard Execution Safeguards (Always Enforced):</strong>
          <span class="xpa-pill good">Oracle Match ≤ ${Number(this.config.max_oracle_diff_bps).toFixed(0)} bp</span>
          <span class="xpa-pill good">USDC/USDT Auto-Aligned (${fmtSignedBps(usdc.basis_bps || 0)})</span>
          <span class="xpa-pill good">Active / Unfrozen Perps Only</span>
          <span class="xpa-pill info">Strictly Read-Only (No Order Endpoint)</span>
        </div>
        <div class="xpa-grid-kpi">
          <div class="xpa-kpi">
            <div class="xpa-kpi-label">Same-Oracle Pairs</div>
            <div class="xpa-kpi-val">${Number(sum.pairs_scanned) || 0} <span class="xpa-sub">${Number(sum.l2_enriched_count) || 0} L2 VWAP</span></div>
          </div>
          <div class="xpa-kpi">
            <div class="xpa-kpi-label">Qualified / Double Conv</div>
            <div class="xpa-kpi-val ${sum.qualified_count > 0 ? "pos" : ""}">${Number(sum.qualified_count) || 0} <span class="xpa-sub">/ ${Number(sum.double_convergence_count) || 0} double</span></div>
          </div>
          <div class="xpa-kpi">
            <div class="xpa-kpi-label">Best Net Basis</div>
            <div class="xpa-kpi-val ${sum.best_net_basis_bps > 0 ? "pos" : ""}">${fmtSignedBps(sum.best_net_basis_bps)} <span class="xpa-sub">after ${this.config.fee_mode} fees</span></div>
          </div>
          <div class="xpa-kpi">
            <div class="xpa-kpi-label">Best Funding APR</div>
            <div class="xpa-kpi-val ${sum.best_net_funding_apr > 0 ? "pos" : ""}">${fmtSignedPct(sum.best_net_funding_apr)} <span class="xpa-sub">same-oracle</span></div>
          </div>
          <div class="xpa-kpi">
            <div class="xpa-kpi-label">Oracle Audit Blocked</div>
            <div class="xpa-kpi-val warn">${Number(sum.blocked_oracle_count) || 0} <span class="xpa-sub">divergent / collisions</span></div>
          </div>
        </div>

        <div class="xpa-panel">
          <h3>
            <span>1. Ranked Cross-Exchange Perp Basis &amp; Funding Opportunities (${this.config.venue_scope === "connected" ? "Lighter ↔ Binance" : "All 4 Perp Venues"} · $${Number(this.config.trade_size_usd).toLocaleString()} Ref)</span>
            <span class="xpa-sub" style="margin:0;">Click any row to open its 7-day spread chart, simultaneous L2 depth ladder, and realized funding print history</span>
          </h3>
          <div class="xpa-table-wrap">
            <table class="xpa-table">
              <thead>
                <tr>
                  <th>Asset</th>
                  <th>Direction &amp; Prices</th>
                  <th>Quote / Depth</th>
                  <th class="xpa-num">Exec Basis</th>
                  <th class="xpa-num">Net Basis</th>
                  <th class="xpa-num">Net Funding</th>
                  <th class="xpa-num">Legs (8h)</th>
                  <th class="xpa-num">Break-Even</th>
                  <th class="xpa-num">Min 24h Vol</th>
                  <th>Conditions</th>
                </tr>
              </thead>
              <tbody>${rowsHtml}</tbody>
            </table>
          </div>
        </div>
      `;
      const blockedWrap = document.getElementById("perpArbBlockedWrap");
      if (blockedWrap) blockedWrap.innerHTML = blockedHtml;
    }

    renderDrilldown() {
      if (typeof document === "undefined") return;
      const wrap = document.getElementById("perpArbDrilldownWrap");
      if (!wrap) return;
      if (!this.selectedPair) {
        this.destroyHistoryChart();
        wrap.innerHTML = "";
        return;
      }

      const p = this.selectedPair;
      const lbBtns = [1, 3, 7, 14]
        .map((d) => `<button type="button" class="xpa-btn${this.config.lookback_days === d ? " active" : ""}" data-lookback="${d}">${d}d</button>`)
        .join("");

      if (this.historyLoading && !this.historyPayload) {
        wrap.innerHTML = `
          <div class="xpa-panel">
            <h3><span>2. Pair Drill-Down: ${esc(p.asset)} (Long ${esc(p.long_venue)} → Short ${esc(p.short_venue)})</span><span>${lbBtns}</span></h3>
            <p class="xpa-sub">Fetching aligned ${this.config.lookback_days}-day 1h candles, realized funding settlements, and simultaneous L2 order books…</p>
          </div>
        `;
        return;
      }

      if (this.historyError) {
        wrap.innerHTML = `
          <div class="xpa-panel">
            <h3><span>2. Pair Drill-Down: ${esc(p.asset)} (Long ${esc(p.long_venue)} → Short ${esc(p.short_venue)})</span><span>${lbBtns} <button type="button" class="xpa-btn" data-action="refresh-history">Retry</button></span></h3>
            <div class="xpa-error"><span>${esc(this.historyError)}</span></div>
          </div>
        `;
        return;
      }

      const h = this.historyPayload;
      if (!h) return;
      const st = h.stats || {};
      const l2 = h.l2 || {};
      const fh = h.funding_history || {};

      const holidayWarnings = [];
      ["long", "short"].forEach((side) => {
        const item = fh[side];
        if (item && item.holiday_or_flat_warning) {
          holidayWarnings.push(`${item.venue} ${item.symbol}: ${item.zero_print_count}/${item.samples} recent settlements printed 0.0000% (off-hours / holiday regime — treat headline APR as tactical, not permanent)`);
        }
      });

      const warnHtml = holidayWarnings.length
        ? `<div class="xpa-warn-banner"><strong>Funding Persistence Caution:</strong> ${esc(holidayWarnings.join(" · "))}</div>`
        : "";

      const tiersHtml = l2.available && Array.isArray(l2.tiers)
        ? `<table class="xpa-table" style="font-size:12px;">
            <thead><tr><th>Size</th><th class="xpa-num">Long VWAP</th><th class="xpa-num">Short VWAP</th><th class="xpa-num">FX-Adj Cross</th></tr></thead>
            <tbody>
              ${l2.tiers.map((t) => `<tr>
                <td><strong>$${Number(t.size_usd).toLocaleString()}</strong></td>
                <td class="xpa-num">${fmtPrice(t.long_vwap)}${t.long_slippage_bps !== null ? `<span class="xpa-sub-txt">slip ${Number(t.long_slippage_bps).toFixed(1)}bp</span>` : ""}</td>
                <td class="xpa-num">${fmtPrice(t.short_vwap)}${t.short_slippage_bps !== null ? `<span class="xpa-sub-txt">slip ${Number(t.short_slippage_bps).toFixed(1)}bp</span>` : ""}</td>
                <td class="xpa-num ${t.fx_adj_cross_bps > 0 ? "xpa-pos" : "xpa-neg"}">${t.fully_filled ? fmtSignedBps(t.fx_adj_cross_bps) : `<span class="xpa-pill wait">THIN BOOK</span>`}</td>
              </tr>`).join("")}
            </tbody>
          </table>
          <div class="xpa-sub-txt" style="margin-top:6px;">
            Simultaneous L2 (${Number(l2.fetch_duration_ms) || 0}ms · ${esc(l2.fetched_kst || "")}):<br>
            ${esc(h.long_venue)} top ${fmtPrice(l2.long_top_bid)}/${fmtPrice(l2.long_top_ask)} (${Number(l2.long_spread_bps).toFixed(1)}bp, top10 asks ${fmtCompactUsd(l2.long_top10_ask_usd)})<br>
            ${esc(h.short_venue)} top ${fmtPrice(l2.short_top_bid)}/${fmtPrice(l2.short_top_ask)} (${Number(l2.short_spread_bps).toFixed(1)}bp, top10 bids ${fmtCompactUsd(l2.short_top10_bid_usd)})
          </div>`
        : `<p class="xpa-sub">Simultaneous L2 order book unavailable for one or both legs right now.</p>`;

      const renderFundingCard = (sideLabel, item) => {
        if (!item || !item.available) {
          return `<div class="xpa-mini-card">
            <h4><span>${esc(sideLabel)} (${esc(item ? item.venue : "")})</span><span class="xpa-pill muted">LIVE ONLY</span></h4>
            <div class="xpa-sub">${esc((item && item.note) || "Historical prints unavailable.")}</div>
          </div>`;
        }
        const rows = (item.rows || []).slice(0, 6).map((r) => `
          <div style="display:flex;justify-content:space-between;font-size:11.5px;padding:2px 0;border-bottom:1px solid #e2e8f0;font-variant-numeric:tabular-nums;">
            <span class="xpa-muted">${esc(String(r.time_kst || "").slice(5, 16))} KST</span>
            <span class="${r.rate_pct > 0 ? "xpa-pos" : r.rate_pct < 0 ? "xpa-neg" : "xpa-muted"}">${fmtSignedPct(r.rate_pct, 4)}</span>
          </div>
        `).join("");
        return `<div class="xpa-mini-card">
          <h4><span>${esc(sideLabel)}: ${esc(item.venue)} (${item.interval_h}h)</span><span class="xpa-pill ${item.holiday_or_flat_warning ? "wait" : "info"}">avg ${fmtSignedPct(item.avg_apr_pct, 0)} APR</span></h4>
          ${rows}
        </div>`;
      };

      wrap.innerHTML = `
        <div class="xpa-panel">
          <h3>
            <span>2. Pair Drill-Down: ${esc(h.asset)} — Long ${esc(h.long_venue)} (${esc(h.long_symbol)}) → Short ${esc(h.short_venue)} (${esc(h.short_symbol)})</span>
            <span style="display:flex;gap:4px;align-items:center;flex-wrap:wrap;">
              ${lbBtns}
              <button type="button" class="xpa-btn" data-action="refresh-history">${this.historyLoading ? "Updating…" : "Refresh pair"}</button>
            </span>
          </h3>
          ${warnHtml}
          <div class="xpa-stat-strip">
            <span><strong>Bars (${h.lookback_days}d 1h):</strong> ${Number(st.samples) || 0}</span>
            <span><strong>Latest:</strong> <strong class="${st.latest_bps > 0 ? "xpa-pos" : "xpa-neg"}">${fmtSignedBps(st.latest_bps)}</strong></span>
            <span><strong>Median:</strong> ${fmtSignedBps(st.median_bps)} (<span class="${st.vs_median_bps > 0 ? "xpa-pos" : "xpa-neg"}">${fmtSignedBps(st.vs_median_bps)} vs med</span>)</span>
            <span><strong>P10 / P90:</strong> ${fmtSignedBps(st.p10_bps)} / ${fmtSignedBps(st.p90_bps)}</span>
            <span><strong>Min / Max:</strong> ${fmtSignedBps(st.min_bps)} / ${fmtSignedBps(st.max_bps)}</span>
            <span><strong>Oracle Δ:</strong> ${Number(h.oracle_diff_bps).toFixed(1)} bp (${esc(h.fx_mode)})</span>
          </div>
          <div class="xpa-drill-grid">
            <div>
              <div id="perpArbHistoryChart" class="xpa-chart-host"></div>
              <div class="xpa-funding-grid">
                ${renderFundingCard("Long Leg Funding", fh.long)}
                ${renderFundingCard("Short Leg Funding", fh.short)}
              </div>
            </div>
            <div class="xpa-mini-card" style="background:#ffffff;">
              <h4><span>Simultaneous L2 Executable Depth</span><span class="xpa-pill ${l2.available ? "good" : "wait"}">${l2.available ? "LIVE L2" : "N/A"}</span></h4>
              ${tiersHtml}
            </div>
          </div>
        </div>
      `;

      this.renderHistoryChart(h);
    }

    start() {
      this.refresh(false);
    }

    stop() {
      if (this.scanAbort) {
        try { this.scanAbort.abort(); } catch (e) {}
        this.scanAbort = null;
        this.inflight = false;
      }
      if (this.historyAbort) {
        try { this.historyAbort.abort(); } catch (e) {}
        this.historyAbort = null;
      }
      this.destroyHistoryChart();
    }

    onTabActivated() {
      if (typeof document === "undefined") return;
      this.mount();
      this.start();
    }

    onTabDeactivated() {
      this.stop();
    }
  }

  return new PerpArbTab();
});
