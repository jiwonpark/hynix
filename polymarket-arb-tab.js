(function (root, factory) {
  const instance = factory();
  if (typeof module === "object" && module.exports) module.exports = instance;
  if (root) root.polymarketArbTab = instance;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const STORAGE_KEY = "skhynix_polymarket_arb_cfg_v1";
  const DEFAULT_CFG = Object.freeze({
    trade_size_usd: 1000,
    min_dutch_net_pct: 0.50,
    min_ladder_net_pct: 0.50,
    min_maker_spread_cents: 3.0,
    use_min_vol_usd: true,
    min_vol_usd: 5000,
    use_min_liq_usd: true,
    min_liq_usd: 2000,
    maker_zero_fee_only: true,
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
    return {
      trade_size_usd: clamp(src.trade_size_usd, 25, 50000, DEFAULT_CFG.trade_size_usd),
      min_dutch_net_pct: clamp(src.min_dutch_net_pct, 0, 50, DEFAULT_CFG.min_dutch_net_pct),
      min_ladder_net_pct: clamp(src.min_ladder_net_pct, 0, 50, DEFAULT_CFG.min_ladder_net_pct),
      min_maker_spread_cents: clamp(src.min_maker_spread_cents, 0.5, 50, DEFAULT_CFG.min_maker_spread_cents),
      use_min_vol_usd: src.use_min_vol_usd !== undefined ? Boolean(src.use_min_vol_usd) : DEFAULT_CFG.use_min_vol_usd,
      min_vol_usd: clamp(src.min_vol_usd, 0, 10000000, DEFAULT_CFG.min_vol_usd),
      use_min_liq_usd: src.use_min_liq_usd !== undefined ? Boolean(src.use_min_liq_usd) : DEFAULT_CFG.use_min_liq_usd,
      min_liq_usd: clamp(src.min_liq_usd, 0, 10000000, DEFAULT_CFG.min_liq_usd),
      maker_zero_fee_only: src.maker_zero_fee_only !== undefined ? Boolean(src.maker_zero_fee_only) : DEFAULT_CFG.maker_zero_fee_only,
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

  function fmtSignedPct(val, digits = 2) {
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
    if (!Number.isFinite(n)) return "—";
    if (n >= 1e6) return `$${(n / 1e6).toFixed(2)}M`;
    if (n >= 1e3) return `$${(n / 1e3).toFixed(1)}k`;
    return `$${Math.round(n)}`;
  }

  function fmtDuration(sec) {
    const s = Math.max(0, Math.round(Number(sec) || 0));
    if (s < 60) return `${s}s`;
    const m = Math.floor(s / 60);
    if (m < 60) return `${m}m ${s % 60}s`;
    return `${Math.floor(m / 60)}h ${m % 60}m`;
  }

  function fmtAge(ms) {
    const n = Number(ms);
    if (!Number.isFinite(n) || n < 0) return "warming up";
    if (n < 1000) return "just now";
    if (n < 60000) return `${Math.round(n / 1000)}s ago`;
    return `${Math.round(n / 60000)}m ago`;
  }

  function buildQueryParams(cfg, opts) {
    const params = new URLSearchParams({
      trade_size_usd: String(cfg.trade_size_usd),
      min_dutch_net_pct: String(cfg.min_dutch_net_pct),
      min_ladder_net_pct: String(cfg.min_ladder_net_pct),
      min_maker_spread_cents: String(cfg.min_maker_spread_cents),
      use_min_vol_usd: String(cfg.use_min_vol_usd),
      min_vol_usd: String(cfg.min_vol_usd),
      use_min_liq_usd: String(cfg.use_min_liq_usd),
      min_liq_usd: String(cfg.min_liq_usd),
      maker_zero_fee_only: String(cfg.maker_zero_fee_only),
      show_blocked: String(cfg.show_blocked),
      limit: "30",
    });
    if (opts && opts.refresh) params.set("refresh", "true");
    return params.toString();
  }

  function condPillHtml(status, label) {
    const st = String(status || "WAITING");
    const cls = st === "PASS" ? "good" : st === "OFF" ? "muted" : st === "BLOCKED" ? "bad" : "wait";
    return `<span class="pmb-pill ${cls}">${esc(label)}: ${esc(st)}</span>`;
  }

  function playAlertChime() {
    try {
      if (typeof window === "undefined") return false;
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return false;
      const ctx = new AudioCtx();
      [587.33, 880.0, 1174.66].forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.value = freq;
        const t0 = ctx.currentTime + idx * 0.11;
        gain.gain.setValueAtTime(0.0001, t0);
        gain.gain.exponentialRampToValueAtTime(0.14, t0 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.30);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(t0);
        osc.stop(t0 + 0.32);
      });
      setTimeout(() => { try { ctx.close(); } catch (e) {} }, 1200);
      return true;
    } catch (e) {
      return false;
    }
  }

  const CSS = `
    .pmb { color: #0f172a; font-size: 13px; padding: 10px 4px 28px; }
    .pmb-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; border-bottom: 1px solid #e2e8f0; padding-bottom: 12px; margin-bottom: 14px; }
    .pmb-head h2 { margin: 0; font-size: 20px; font-weight: 700; display: flex; align-items: center; gap: 8px; }
    .pmb-sub { color: #64748b; font-size: 12px; margin-top: 4px; }
    .pmb-meta { text-align: right; font-size: 12px; color: #475569; line-height: 1.5; }
    .pmb-stale { color: #b91c1c; font-weight: 700; }
    .pmb-badge-ro { display: inline-block; font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; background: #0f766e; color: #fff; letter-spacing: 0.03em; }
    .pmb-notice { background: #fffbeb; border: 1px solid #fde68a; color: #92400e; padding: 9px 12px; border-radius: 8px; margin-bottom: 12px; font-size: 12px; line-height: 1.45; }
    .pmb-error { background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; padding: 9px 12px; border-radius: 8px; margin-bottom: 12px; font-size: 12.5px; display: flex; justify-content: space-between; align-items: center; gap: 10px; }
    .pmb-alert-banner { background: #ecfdf5; border: 1px solid #6ee7b7; color: #065f46; padding: 10px 14px; border-radius: 8px; margin-bottom: 12px; font-weight: 600; }
    .pmb-grid-kpi { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 14px; }
    .pmb-kpi { background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 10px 12px; }
    .pmb-kpi-label { font-size: 11px; color: #64748b; text-transform: uppercase; letter-spacing: 0.04em; }
    .pmb-kpi-val { font-size: 18px; font-weight: 700; margin-top: 3px; color: #0f172a; }
    .pmb-kpi-val.pos { color: #059669; }
    .pmb-kpi-val.warn { color: #b45309; }
    .pmb-panel { background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px 14px; margin-bottom: 14px; }
    .pmb-panel h3 { margin: 0 0 6px; font-size: 14px; font-weight: 700; display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
    .pmb-controls { display: flex; flex-wrap: wrap; gap: 12px 18px; align-items: flex-end; margin-top: 8px; }
    .pmb-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: #334155; }
    .pmb-field label { font-weight: 600; display: inline-flex !important; flex-direction: row !important; align-items: center !important; gap: 6px !important; width: auto !important; margin: 0 !important; text-transform: none !important; letter-spacing: 0 !important; white-space: nowrap; cursor: pointer; }
    .pmb-field input[type="number"] { width: 92px !important; min-width: 92px; padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 13px; font-family: inherit; }
    .pmb-field input[type="checkbox"] { width: 15px !important; min-width: 15px !important; height: 15px !important; margin: 0 !important; padding: 0 !important; flex: 0 0 auto !important; display: inline-block !important; accent-color: #0f766e; cursor: pointer; }
    .pmb-presets { display: flex; gap: 4px; margin-top: 2px; }
    .pmb-btn { padding: 5px 10px; border: 1px solid #cbd5e1; border-radius: 6px; background: #f8fafc; color: #0f172a; font-size: 12px; font-weight: 600; cursor: pointer; }
    .pmb-btn:hover { background: #e2e8f0; }
    .pmb-btn.active { background: #0f172a; color: #fff; border-color: #0f172a; }
    .pmb-safeguard-bar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; padding: 9px 12px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; margin-bottom: 14px; font-size: 11.5px; color: #334155; }
    .pmb-table-wrap { overflow-x: auto; }
    .pmb-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
    .pmb-table th { text-align: left !important; padding: 8px 8px; border-bottom: 2px solid #e2e8f0; color: #475569; font-size: 11px; text-transform: uppercase; letter-spacing: 0.03em; white-space: nowrap; }
    .pmb-table th.pmb-num { text-align: right !important; }
    .pmb-table td { text-align: left !important; padding: 8px 8px; border-bottom: 1px solid #f1f5f9; vertical-align: middle; white-space: nowrap; }
    .pmb-table td.pmb-num { text-align: right !important; font-variant-numeric: tabular-nums; }
    .pmb-table tr.pmb-row-hit { background: #ecfdf5; }
    .pmb-pos { color: #059669; font-weight: 700; }
    .pmb-neg { color: #dc2626; }
    .pmb-muted { color: #64748b; }
    .pmb-link { color: #0f172a; font-weight: 700; text-decoration: none; }
    .pmb-link:hover { color: #0f766e; text-decoration: underline; }
    .pmb-wrap-col { white-space: normal !important; max-width: 310px; line-height: 1.35; }
    .pmb-sub-txt { display: block; font-size: 11px; color: #64748b; font-weight: 400; margin-top: 2px; }
    .pmb-pill { display: inline-block; padding: 2px 6px; border-radius: 5px; font-size: 10.5px; font-weight: 700; letter-spacing: 0.02em; }
    .pmb-pill.good { background: #dcfce7; color: #166534; }
    .pmb-pill.wait { background: #fef3c7; color: #92400e; }
    .pmb-pill.bad { background: #fee2e2; color: #991b1b; }
    .pmb-pill.info { background: #dbeafe; color: #1e40af; }
    .pmb-pill.muted { background: #f1f5f9; color: #64748b; }
    .pmb-table td.pmb-reasons { text-align: left !important; white-space: normal !important; max-width: none !important; min-width: 260px; font-size: 11.5px; color: #991b1b; line-height: 1.4; }
    .pmb-footnote { font-size: 11.5px; color: #64748b; line-height: 1.55; margin-top: 8px; }
  `;

  class PolymarketArbTab {
    constructor() {
      this.config = loadStoredConfig();
      this.payload = null;
      this.connected = false;
      this.eventsScanned = 0;
      this.marketsScanned = 0;
      this.makerCount = 0;
      this.blockedCount = 0;
      this.streamError = "";
      this.inflight = false;
      this.timer = 0;
      this.mounted = false;
      this.chimeSeenIds = new Set();
      this.normalizeConfig = normalizeConfig;
      this.buildQueryParams = buildQueryParams;
      this.fmtDuration = fmtDuration;
      this.fmtSignedPct = fmtSignedPct;
      this.fmtSignedUsd = fmtSignedUsd;
      this.fmtCompactUsd = fmtCompactUsd;
    }

    mount() {
      if (this.mounted || typeof document === "undefined") return;
      const host = document.getElementById("tabContentPolymarketArb");
      if (!host) return;
      host.classList.remove("mainTabLoading");
      host.removeAttribute("aria-busy");
      host.innerHTML = "";
      const style = document.createElement("style");
      style.textContent = CSS;
      host.appendChild(style);
      const root = document.createElement("div");
      root.id = "polymarketArbRoot";
      root.className = "pmb";
      root.innerHTML = `
        <div id="polymarketArbControlsWrap"></div>
        <div id="polymarketArbLiveWrap"><p class="pmb-sub">Loading live Polymarket Gamma structural scan…</p></div>
      `;
      host.appendChild(root);
      this.renderControls();
      root.addEventListener("change", (ev) => this.onControlChange(ev));
      root.addEventListener("click", (ev) => this.onClick(ev));
      this.mounted = true;
      this.renderLive();
    }

    renderControls() {
      if (typeof document === "undefined") return;
      const wrap = document.getElementById("polymarketArbControlsWrap");
      if (!wrap) return;
      const c = this.config;
      const presets = [100, 250, 500, 1000]
        .map((sz) => `<button type="button" class="pmb-btn${c.trade_size_usd === sz ? " active" : ""}" data-size-preset="${sz}">$${sz.toLocaleString()}</button>`)
        .join("");
      wrap.innerHTML = `
        <div class="pmb-head">
          <div>
            <h2>Polymarket Structural &amp; Maker Scanner <span class="pmb-badge-ro">READ ONLY · ON-DEMAND</span></h2>
            <div class="pmb-sub">On-demand Polymarket Gamma top-of-book monitor (24/7 loop paused to keep EC2 RAM free for Upbit Arb). Click Refresh now for a live fetch.</div>
          </div>
          <div class="pmb-meta" id="polymarketArbMeta">Connecting…</div>
        </div>
        <div class="pmb-panel">
          <h3>
            <span>Strategy Conditions (Live Re-Evaluation)</span>
            <span style="display:flex;gap:6px;align-items:center;">
              <button type="button" class="pmb-btn" data-action="test-chime">Test chime</button>
              <button type="button" class="pmb-btn" data-action="refresh">Refresh now</button>
            </span>
          </h3>
          <div class="pmb-controls">
            <div class="pmb-field">
              <label for="pmbSize">Reference Size ($)</label>
              <input id="pmbSize" data-field="trade_size_usd" type="number" min="25" max="50000" step="50" value="${c.trade_size_usd}">
              <div class="pmb-presets">${presets}</div>
            </div>
            <div class="pmb-field">
              <label for="pmbDutch">Min Dutch Net (%)</label>
              <input id="pmbDutch" data-field="min_dutch_net_pct" type="number" min="0" max="50" step="0.1" value="${c.min_dutch_net_pct}">
            </div>
            <div class="pmb-field">
              <label for="pmbLadder">Min Ladder Net (%)</label>
              <input id="pmbLadder" data-field="min_ladder_net_pct" type="number" min="0" max="50" step="0.1" value="${c.min_ladder_net_pct}">
            </div>
            <div class="pmb-field">
              <label for="pmbSpr">Min Maker Spread (¢)</label>
              <input id="pmbSpr" data-field="min_maker_spread_cents" type="number" min="0.5" max="50" step="0.5" value="${c.min_maker_spread_cents}">
            </div>
            <div class="pmb-field">
              <label><input type="checkbox" data-field="use_min_vol_usd" ${c.use_min_vol_usd ? "checked" : ""}> Min 24h Vol ($)</label>
              <input data-field="min_vol_usd" type="number" min="0" max="10000000" step="1000" value="${c.min_vol_usd}" ${c.use_min_vol_usd ? "" : "disabled"}>
            </div>
            <div class="pmb-field">
              <label><input type="checkbox" data-field="use_min_liq_usd" ${c.use_min_liq_usd ? "checked" : ""}> Min Liq ($)</label>
              <input data-field="min_liq_usd" type="number" min="0" max="10000000" step="500" value="${c.min_liq_usd}" ${c.use_min_liq_usd ? "" : "disabled"}>
            </div>
            <div class="pmb-field" style="gap:7px;">
              <label><input type="checkbox" data-field="maker_zero_fee_only" ${c.maker_zero_fee_only ? "checked" : ""}> 0%-Maker-Fee books only</label>
              <label><input type="checkbox" data-field="chime_enabled" ${c.chime_enabled ? "checked" : ""}> Audio chime on Dutch/Ladder arb</label>
              <label><input type="checkbox" data-field="show_blocked" ${c.show_blocked ? "checked" : ""}> Show blocked augmented audit</label>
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
      if (field === "use_min_vol_usd" || field === "use_min_liq_usd") {
        this.renderControls();
      }
      this.refresh(false);
    }

    onClick(event) {
      const target = event.target;
      if (!target || !target.closest) return;
      const preset = target.closest("[data-size-preset]");
      if (preset) {
        this.config = normalizeConfig(Object.assign({}, this.config, {
          trade_size_usd: Number(preset.getAttribute("data-size-preset")),
        }));
        saveStoredConfig(this.config);
        this.renderControls();
        this.refresh(false);
        return;
      }
      if (target.closest("[data-action='refresh']")) {
        this.refresh(true);
        return;
      }
      if (target.closest("[data-action='test-chime']")) {
        playAlertChime();
      }
    }

    checkChime(payload) {
      if (!this.config.chime_enabled || !payload) return [];
      const candidates = [].concat(payload.dutch_books || [], payload.ladders || []);
      const hits = [];
      for (const row of candidates) {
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
      this.eventsScanned = Number(sum.events_scanned) || 0;
      this.marketsScanned = Number(sum.markets_scanned) || 0;
      this.makerCount = Number(sum.maker_qualified_count) || 0;
      this.blockedCount = Number(sum.blocked_augmented_count) || 0;
      this.streamError = !body.ok && body.error
        ? String(body.error)
        : (!this.connected && this.eventsScanned === 0 ? (body.error || "Scanner warming up…") : "");
      this.checkChime(this.payload);
    }

    async refresh(forceRefresh = false) {
      if (this.inflight || typeof fetch !== "function") return;
      this.inflight = true;
      const btn = typeof document !== "undefined" ? document.querySelector("#polymarketArbControlsWrap [data-action='refresh']") : null;
      if (btn) btn.textContent = forceRefresh ? "Scanning…" : "Loading…";
      try {
        const resp = await fetch(`api/polymarket/mispricing?${buildQueryParams(this.config, { refresh: Boolean(forceRefresh) })}`, {
          signal: AbortSignal.timeout(20000),
        });
        if (!resp.ok) throw new Error(`Polymarket scanner HTTP ${resp.status}`);
        this.applyPayload(await resp.json());
      } catch (error) {
        this.streamError = error && error.name === "TimeoutError"
          ? "Polymarket scan timed out (20s)"
          : String((error && error.message) || error);
      } finally {
        this.inflight = false;
        if (btn) btn.textContent = "Refresh now";
      }
      this.renderLive();
      if (typeof window !== "undefined" && window.updateMainTabLoading) {
        window.updateMainTabLoading("polymarketArb");
      }
    }

    renderLive() {
      if (typeof document === "undefined") return;
      const metaEl = document.getElementById("polymarketArbMeta");
      const liveEl = document.getElementById("polymarketArbLiveWrap");
      if (!liveEl) return;

      const body = this.payload || {};
      const sum = body.summary || {};
      const stale = Number(body.data_age_ms) > 300000;
      if (metaEl) {
        metaEl.innerHTML = `
          <div>${esc(body.server_time_kst || "Waiting for KST clock")} · ON-DEMAND</div>
          <div class="${stale ? "pmb-stale" : ""}">Last scan: ${esc(fmtAge(body.data_age_ms))} (${Number(body.scan_duration_ms) || 0}ms · #${Number(body.scan_count) || 0})</div>
          <div>${Number(sum.events_scanned) || 0} events · ${(Number(sum.markets_scanned) || 0).toLocaleString()} active markets</div>
        `;
      }

      const dutchRows = Array.isArray(body.dutch_books) ? body.dutch_books : [];
      const ladderRows = Array.isArray(body.ladders) ? body.ladders : [];
      const makerRows = Array.isArray(body.maker_spreads) ? body.maker_spreads : [];
      const blockedRows = Array.isArray(body.blocked_audit) ? body.blocked_audit : [];
      const combinedSpikes = (body.active_spikes || []).concat(body.spike_history || []).slice(0, 50);

      const qualifiedArbs = dutchRows.filter((r) => r.alert_qualified).concat(ladderRows.filter((r) => r.alert_qualified));
      const errHtml = this.streamError
        ? `<div class="pmb-error"><span>${esc(this.streamError)}</span><button type="button" class="pmb-btn" data-action="refresh">Retry</button></div>`
        : "";
      const alertBanner = qualifiedArbs.length > 0
        ? `<div class="pmb-alert-banner">VERIFIED STRUCTURAL ARB QUALIFIED (${qualifiedArbs.length}): ${qualifiedArbs.map((r) => `${esc(r.title)} ${fmtSignedPct(r.net_pct)} (${fmtSignedUsd(r.net_usd)})`).join(" · ")}</div>`
        : "";

      const makerHtml = makerRows.length
        ? makerRows.map((r) => {
            const conds = r.conditions || {};
            const stHtml = r.qualified
              ? `<span class="pmb-pill good">QUALIFIED</span>`
              : `${condPillHtml(conds.min_maker_spread_cents?.status, "SPR")} ${conds.min_vol_usd?.status === "WAITING" ? condPillHtml("WAITING", "VOL") : ""} ${conds.min_liq_usd?.status === "WAITING" ? condPillHtml("WAITING", "LIQ") : ""}`;
            return `<tr class="${r.qualified ? "pmb-row-hit" : ""}">
              <td class="pmb-wrap-col"><a class="pmb-link" href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.event_title)}</a><span class="pmb-sub-txt">${esc(r.outcome_label)}</span></td>
              <td class="pmb-num pmb-pos">${Number(r.spread_cents).toFixed(1)}¢</td>
              <td class="pmb-num">${Number(r.bid).toFixed(3)} / ${Number(r.ask).toFixed(3)}</td>
              <td class="pmb-num">${fmtCompactUsd(r.vol_24h_usd)}</td>
              <td class="pmb-num">${fmtCompactUsd(r.liq_usd)}</td>
              <td class="pmb-num">${r.rewards_max_spread_cents > 0 ? `<span class="pmb-pill info">${Number(r.rewards_max_spread_cents).toFixed(1)}¢ rew</span>` : "—"}</td>
              <td>${r.maker_zero_fee ? `<span class="pmb-pill good">0% fee${r.maker_rebate_pct > 0 ? ` + ${r.maker_rebate_pct}% reb` : ""}</span>` : `<span class="pmb-pill bad">${esc(r.fee_type)}</span>`}</td>
              <td class="pmb-num pmb-pos">${fmtSignedUsd(r.est_capture_usd)}</td>
              <td class="pmb-muted">${esc(r.end_date || "—")}</td>
              <td>${stHtml}</td>
            </tr>`;
          }).join("")
        : `<tr><td colspan="10" class="pmb-muted">Waiting for live Gamma maker-spread scan…</td></tr>`;

      const dutchHtml = dutchRows.length
        ? dutchRows.map((r) => {
            const netCls = r.net_pct > 0 ? "pmb-pos" : "pmb-neg";
            const conds = r.conditions || {};
            const stHtml = r.alert_qualified ? `<span class="pmb-pill good">QUALIFIED</span>` : condPillHtml(conds.min_dutch_net_pct?.status, "NET");
            return `<tr class="${r.alert_qualified ? "pmb-row-hit" : ""}">
              <td class="pmb-wrap-col"><a class="pmb-link" href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.title)}</a><span class="pmb-sub-txt">${r.legs} legs · ${r.has_other ? "Other included" : "Closed set"} · ${esc((r.fee_types || []).join(","))}</span></td>
              <td><span class="pmb-pill info">${esc(r.direction)}</span></td>
              <td class="pmb-num">${r.sum_price !== null ? `$${Number(r.sum_price).toFixed(4)}` : "—"}</td>
              <td class="pmb-num">${fmtSignedPct(r.gross_pct)}</td>
              <td class="pmb-num pmb-muted">-${Number(r.fee_pct).toFixed(2)}%</td>
              <td class="pmb-num ${netCls}">${fmtSignedPct(r.net_pct)}</td>
              <td class="pmb-num ${netCls}">${fmtSignedUsd(r.net_usd)}</td>
              <td class="pmb-num">${fmtCompactUsd(r.min_leg_liq_usd)}</td>
              <td class="pmb-num">${fmtCompactUsd(r.vol_24h_usd)}</td>
              <td>${stHtml}</td>
            </tr>`;
          }).join("")
        : `<tr><td colspan="10" class="pmb-muted">No exhaustive negRisk events loaded yet.</td></tr>`;

      const ladderHtml = ladderRows.length
        ? ladderRows.map((r) => {
            const netCls = r.net_pct > 0 ? "pmb-pos" : "pmb-neg";
            return `<tr class="${r.alert_qualified ? "pmb-row-hit" : ""}">
              <td><span class="pmb-pill info">${esc(r.kind)}</span></td>
              <td class="pmb-wrap-col"><a class="pmb-link" href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.title)}</a><span class="pmb-sub-txt">${esc(r.pair_label)}</span></td>
              <td class="pmb-num">${Number(r.hard_yes_bid).toFixed(3)} / ${Number(r.easy_yes_ask).toFixed(3)}</td>
              <td class="pmb-num">$${Number(r.cost).toFixed(4)}</td>
              <td class="pmb-num ${netCls}">${fmtSignedPct(r.net_pct)}</td>
              <td class="pmb-num ${netCls}">${fmtSignedUsd(r.net_usd)}</td>
              <td class="pmb-num">${fmtCompactUsd(r.min_leg_liq_usd)}</td>
              <td>${r.alert_qualified ? `<span class="pmb-pill good">QUALIFIED</span>` : condPillHtml(r.conditions?.min_ladder_net_pct?.status, "NET")}</td>
            </tr>`;
          }).join("")
        : `<tr><td colspan="8" class="pmb-muted">No exact-endDate or strike monotonicity violations above -2% right now (markets currently monotone).</td></tr>`;

      const spikeHtml = combinedSpikes.length
        ? combinedSpikes.map((s) => `<tr>
            <td><span class="pmb-pill ${s.status === "ACTIVE" ? "good" : "muted"}">${esc(s.status)}</span></td>
            <td><span class="pmb-pill info">${esc(s.kind || "ARB")}</span></td>
            <td class="pmb-wrap-col"><a class="pmb-link" href="${esc(s.url || "#")}" target="_blank" rel="noopener">${esc(s.title)}</a><span class="pmb-sub-txt">${esc(s.detail || "")}</span></td>
            <td>${esc(s.started_at_kst || "—")}</td>
            <td class="pmb-num">${esc(fmtDuration(s.duration_sec))} (${Number(s.samples) || 1}x)</td>
            <td class="pmb-num pmb-pos">${fmtSignedPct(s.peak_net_pct)}</td>
            <td class="pmb-num pmb-pos">${fmtSignedUsd(s.peak_net_usd)}</td>
          </tr>`).join("")
        : `<tr><td colspan="7" class="pmb-muted">No verified exhaustive Dutch-book or monotonicity violations ≥ +${Number(sum.recorder_min_net_pct || 0.3).toFixed(2)}% recorded yet. The EC2 daemon monitors 24/7.</td></tr>`;

      const blockedHtml = this.config.show_blocked
        ? `<div class="pmb-panel">
            <h3><span>Execution Safeguard Audit — Blocked Augmented / Incomplete negRisk (${blockedRows.length})</span><span class="pmb-sub" style="margin:0;">Shown transparently so open-field elections (+6%–9% missing Other) never trigger fake arb alerts</span></h3>
            <div class="pmb-table-wrap">
              <table class="pmb-table">
                <thead><tr><th>Event</th><th class="pmb-num">Legs</th><th class="pmb-num">Gross %</th><th class="pmb-num">24h Vol</th><th>Blocking Safeguards</th></tr></thead>
                <tbody>
                  ${blockedRows.length
                    ? blockedRows.map((r) => {
                        const reasons = (r.blocking_safeguards || [])
                          .map((k) => `${k}: ${(r.safeguards && r.safeguards[k] && r.safeguards[k].detail) || "BLOCKED"}`)
                          .join(" · ");
                        return `<tr>
                          <td class="pmb-wrap-col"><a class="pmb-link" href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.title)}</a></td>
                          <td class="pmb-num">${r.legs}</td>
                          <td class="pmb-num ${r.gross_pct > 0 ? "pmb-pos" : "pmb-neg"}">${fmtSignedPct(r.gross_pct)}</td>
                          <td class="pmb-num">${fmtCompactUsd(r.vol_24h_usd)}</td>
                          <td class="pmb-reasons">${esc(reasons)}</td>
                        </tr>`;
                      }).join("")
                    : `<tr><td colspan="5" class="pmb-muted">No blocked events in current scan.</td></tr>`}
                </tbody>
              </table>
            </div>
          </div>`
        : "";

      const bestMaker = makerRows[0] || null;
      const bestDutch = dutchRows[0] || null;

      liveEl.innerHTML = `
        ${errHtml}
        ${alertBanner}
        <div class="pmb-notice">
          <strong>Data &amp; Jurisdiction Notice:</strong> Live top-of-book quotes (<code>bestBid</code>/<code>bestAsk</code>) and 2026 dynamic <code>feeSchedule</code> are streamed from <code>gamma-api.polymarket.com</code>. Full CLOB L2 depth &amp; order execution (<code>clob.polymarket.com</code>) return <code>HTTP 451</code> from AWS Seoul (KR) — verify order-book size and local eligibility before any manual trade. Strictly read-only.
        </div>
        <div class="pmb-safeguard-bar">
          <strong>Hard Execution Safeguards (Always Enforced):</strong>
          <span class="pmb-pill good">Exhaustive Outcomes Only</span>
          <span class="pmb-pill good">Exact ISO endDate / Strike Stem</span>
          <span class="pmb-pill good">2026 Dynamic FeeSchedule Deducted</span>
          <span class="pmb-pill good">All Legs Actively Quoted</span>
        </div>
        <div class="pmb-grid-kpi">
          <div class="pmb-kpi">
            <div class="pmb-kpi-label">Active Universe</div>
            <div class="pmb-kpi-val">${(Number(sum.markets_scanned) || 0).toLocaleString()} <span class="pmb-sub">mkts / ${Number(sum.events_scanned) || 0} ev</span></div>
          </div>
          <div class="pmb-kpi">
            <div class="pmb-kpi-label">0%-Fee Maker Spreads</div>
            <div class="pmb-kpi-val pos">${Number(sum.maker_qualified_count) || 0} <span class="pmb-sub">qualified (${bestMaker ? `${bestMaker.spread_cents}¢ top` : "—"})</span></div>
          </div>
          <div class="pmb-kpi">
            <div class="pmb-kpi-label">Best Exhaustive Dutch</div>
            <div class="pmb-kpi-val ${bestDutch && bestDutch.net_pct > 0 ? "pos" : ""}">${bestDutch ? fmtSignedPct(bestDutch.net_pct) : "—"} <span class="pmb-sub">${Number(sum.exhaustive_dutch_count) || 0} sets</span></div>
          </div>
          <div class="pmb-kpi">
            <div class="pmb-kpi-label">Structural Arbs / Log</div>
            <div class="pmb-kpi-val ${qualifiedArbs.length > 0 ? "pos" : ""}">${qualifiedArbs.length} <span class="pmb-sub">/ ${combinedSpikes.length} logged</span></div>
          </div>
          <div class="pmb-kpi">
            <div class="pmb-kpi-label">Augmented Blocked</div>
            <div class="pmb-kpi-val warn">${Number(sum.blocked_augmented_count) || 0} <span class="pmb-sub">missing Other</span></div>
          </div>
        </div>

        <div class="pmb-panel">
          <h3>
            <span>1. 0%-Maker-Fee + Rebate + Liquidity-Reward Wide-Spread Books ($${this.config.trade_size_usd.toLocaleString()} Ref)</span>
            <span class="pmb-sub" style="margin:0;">Most active small-capital ($100–$1,000) edge: earn wide spread + 15–25% fee rebates + USDC liquidity rewards</span>
          </h3>
          <div class="pmb-table-wrap">
            <table class="pmb-table">
              <thead>
                <tr>
                  <th>Event &amp; Outcome</th>
                  <th class="pmb-num">Spread</th>
                  <th class="pmb-num">Bid / Ask</th>
                  <th class="pmb-num">24h Vol</th>
                  <th class="pmb-num">CLOB Liq</th>
                  <th class="pmb-num">Liq Reward</th>
                  <th>Maker Fee / Rebate</th>
                  <th class="pmb-num">Est RT $</th>
                  <th>Resolves</th>
                  <th>Conditions</th>
                </tr>
              </thead>
              <tbody>${makerHtml}</tbody>
            </table>
          </div>
        </div>

        <div class="pmb-panel">
          <h3>
            <span>2. Exhaustive negRisk Multi-Outcome Dutch Books (Net of 2026 Dynamic Taker Fees)</span>
            <span class="pmb-sub" style="margin:0;">Only closed / Other-inclusive sets (Buy-All ΣAsk &lt; $1 or Split-Sell ΣBid &gt; $1)</span>
          </h3>
          <div class="pmb-table-wrap">
            <table class="pmb-table">
              <thead>
                <tr>
                  <th>Event</th>
                  <th>Direction</th>
                  <th class="pmb-num">Σ Price</th>
                  <th class="pmb-num">Gross %</th>
                  <th class="pmb-num">Taker Fee</th>
                  <th class="pmb-num">Net %</th>
                  <th class="pmb-num">Net $</th>
                  <th class="pmb-num">Min Leg Liq</th>
                  <th class="pmb-num">24h Vol</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>${dutchHtml}</tbody>
            </table>
          </div>
        </div>

        <div class="pmb-panel">
          <h3>
            <span>3. Exact-endDate Calendar &amp; Strike Monotonicity Ladders</span>
            <span class="pmb-sub" style="margin:0;">Buy Easier/Later YES + Buy Harder/Earlier NO &lt; $1.00 (strict ISO endDate + stem verification)</span>
          </h3>
          <div class="pmb-table-wrap">
            <table class="pmb-table">
              <thead>
                <tr>
                  <th>Type</th>
                  <th>Event &amp; Pair</th>
                  <th class="pmb-num">Hard Bid / Easy Ask</th>
                  <th class="pmb-num">Total Cost</th>
                  <th class="pmb-num">Net %</th>
                  <th class="pmb-num">Net $</th>
                  <th class="pmb-num">Min Liq</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>${ladderHtml}</tbody>
            </table>
          </div>
        </div>

        <div class="pmb-panel">
          <h3>
            <span>4. Recorded Verified Structural Dislocation Log (≥ +${Number(sum.recorder_min_net_pct || 0.3).toFixed(2)}% Net)</span>
            <span class="pmb-sub" style="margin:0;">On-demand mode: click Refresh now to sample live Gamma mispricings (24/7 loop paused to keep EC2 RAM low)</span>
          </h3>
          <div class="pmb-table-wrap">
            <table class="pmb-table">
              <thead>
                <tr>
                  <th>State</th>
                  <th>Kind</th>
                  <th>Event &amp; Detail</th>
                  <th>Started (KST)</th>
                  <th class="pmb-num">Duration</th>
                  <th class="pmb-num">Peak Net %</th>
                  <th class="pmb-num">Peak $</th>
                </tr>
              </thead>
              <tbody>${spikeHtml}</tbody>
            </table>
          </div>
        </div>
        ${blockedHtml}
      `;
    }

    start() {
      this.stop();
      this.refresh(false);
    }

    stop() {
      if (this.timer) {
        clearInterval(this.timer);
        this.timer = 0;
      }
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

  return new PolymarketArbTab();
});
