/* Hyperion Tab: Burst HistGB (sz_r48_gb_percoin_cv)
 * 5-coin (BTC/ETH/SOL/BNB/DOGE, XRP excluded) 1h burst sniper sized by per-coin HistGB.
 * Live-ready Binance Futures executor (starts OFF, gated by terminal auth + explicit confirm),
 * per-condition PASS/WAITING/OFF/UNAVAILABLE/N/A badges, separate always-active execution safeguards,
 * and causal paper replay with a strictly position-independent `entry_signals` stream.
 */
(function (root, factory) {
  const instance = factory(root);
  if (typeof module === "object" && module.exports) module.exports = instance;
  if (root) root.burstGbTab = instance;
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  "use strict";

  const SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "DOGEUSDT"];
  const STATUS_POLL_MS = 60000;
  const API_TIMEOUT_MS = 45000;

  function getApiPrefix() {
    const p = typeof window !== "undefined" && window.location ? window.location.pathname : "";
    return p.startsWith("/skhynix") ? "/skhynix" : "";
  }

  function esc(v) {
    return String(v == null ? "" : v)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtKstShort(epochSec) {
    if (!Number.isFinite(Number(epochSec))) return "—";
    const d = new Date(Number(epochSec) * 1000);
    return d.toLocaleString("sv-SE", { timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }) + " KST";
  }

  function fmtKstFull(epochSec) {
    if (!Number.isFinite(Number(epochSec))) return "—";
    return new Date(Number(epochSec) * 1000).toLocaleString("sv-SE", { timeZone: "Asia/Seoul" }) + " KST";
  }

  function fmtUsd(v) {
    if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
    return Number(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " USDT";
  }

  function fmtPct(v, digits = 2) {
    if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
    const n = Number(v);
    return (n >= 0 ? "+" : "") + n.toFixed(digits) + "%";
  }

  function fmtPx(v) {
    if (v === null || v === undefined || !Number.isFinite(Number(v))) return "—";
    const n = Number(v);
    if (n >= 1000) return n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    if (n >= 1) return n.toFixed(3);
    return n.toFixed(5);
  }

  function fmtAge(sec) {
    if (sec === null || sec === undefined || !Number.isFinite(Number(sec))) return "—";
    const s = Math.max(0, Math.round(Number(sec)));
    if (s < 60) return `${s}s`;
    if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
    return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
  }

  function badgeClass(status) {
    const s = String(status || "").toUpperCase();
    if (s === "PASS" || s === "LONG" || s === "LIVE") return "bgb-badge bgb-pass";
    if (s === "SHORT") return "bgb-badge bgb-short";
    if (s === "WAITING" || s === "WAIT") return "bgb-badge bgb-wait";
    if (s === "OFF" || s === "N/A") return "bgb-badge bgb-off";
    return "bgb-badge bgb-unavail";
  }

  async function apiGet(path, timeoutMs = API_TIMEOUT_MS) {
    const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
    try {
      const resp = await fetch(`${getApiPrefix()}${path}`, { signal: ctrl?.signal });
      const data = await resp.json().catch(() => null);
      if (!resp.ok) throw new Error((data && (data.error || data.detail)) || `HTTP ${resp.status}`);
      if (!data) throw new Error("Invalid JSON response");
      return data;
    } catch (err) {
      if (ctrl?.signal.aborted) throw new Error(`Timed out after ${Math.round(timeoutMs / 1000)}s`);
      throw err;
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  async function apiPost(path, body) {
    const token = typeof window !== "undefined" ? window.terminalLockManager?.token : null;
    if (!token) throw new Error("Unlock the terminal first (top-right lock button)");
    const resp = await fetch(`${getApiPrefix()}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify(body || {}),
    });
    const data = await resp.json().catch(() => null);
    if (!resp.ok) throw new Error((data && (data.error || data.detail)) || `HTTP ${resp.status}`);
    if (!data) throw new Error("Invalid JSON response");
    return data;
  }

  function injectStyles() {
    if (typeof document === "undefined" || document.getElementById("burstGbStyles")) return;
    const st = document.createElement("style");
    st.id = "burstGbStyles";
    st.textContent = `
      #tabContentBurstGb { font-variant-numeric: tabular-nums; }
      #tabContentBurstGb .bgb-head { display:flex; align-items:flex-start; justify-content:space-between; gap:12px; flex-wrap:wrap; }
      #tabContentBurstGb .bgb-title { margin:0; font-size:18px; font-weight:700; color:#0f172a; display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
      #tabContentBurstGb .bgb-sub { margin:4px 0 0; font-size:12px; color:#475569; line-height:1.45; }
      #tabContentBurstGb .bgb-actions { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
      #tabContentBurstGb .bgb-btn { width:auto; min-width:0; display:inline-flex; align-items:center; justify-content:center; padding:6px 12px; border-radius:8px; border:1px solid #cbd5e1; background:#fff; color:#0f172a; font-size:12px; font-weight:600; cursor:pointer; }
      #tabContentBurstGb input[type="checkbox"] { width:15px !important; height:15px !important; margin:0; padding:0; flex:0 0 auto; accent-color:#0284c7; }
      #tabContentBurstGb label { display:inline-flex; flex-direction:row; align-items:center; gap:4px; width:auto; margin:0; font-size:11.5px; text-transform:none; letter-spacing:normal; font-weight:600; color:#334155; }
      #tabContentBurstGb .bgb-btn:hover:not(:disabled) { background:#f1f5f9; }
      #tabContentBurstGb .bgb-btn:disabled { opacity:0.5; cursor:not-allowed; }
      #tabContentBurstGb .bgb-btn-primary { background:#0284c7; border-color:#0284c7; color:#fff; }
      #tabContentBurstGb .bgb-btn-primary:hover:not(:disabled) { background:#0369a1; }
      #tabContentBurstGb .bgb-btn-arm { background:#0f766e; border-color:#0f766e; color:#fff; }
      #tabContentBurstGb .bgb-btn-arm.armed { background:#b45309; border-color:#b45309; }
      #tabContentBurstGb .bgb-btn-danger { background:#dc2626; border-color:#dc2626; color:#fff; }
      #tabContentBurstGb .bgb-banner { margin-top:10px; padding:8px 12px; border-radius:8px; background:#f8fafc; border:1px solid #e2e8f0; font-size:11.5px; color:#334155; display:flex; justify-content:space-between; gap:10px; flex-wrap:wrap; }
      #tabContentBurstGb .bgb-banner.warn { background:#fffbeb; border-color:#fde68a; color:#92400e; }
      #tabContentBurstGb .bgb-banner.err { background:#fef2f2; border-color:#fecaca; color:#991b1b; }
      #tabContentBurstGb .bgb-kpis { display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); gap:10px; }
      @media (max-width:900px) { #tabContentBurstGb .bgb-kpis { grid-template-columns:repeat(2, minmax(0,1fr)); } }
      #tabContentBurstGb .bgb-kpi { background:#fff; border:1px solid #e2e8f0; border-radius:10px; padding:10px 12px; }
      #tabContentBurstGb .bgb-kpi-lbl { font-size:11px; color:#64748b; font-weight:600; }
      #tabContentBurstGb .bgb-kpi-val { font-size:18px; font-weight:700; color:#0f172a; margin-top:2px; }
      #tabContentBurstGb .bgb-kpi-sub { font-size:11px; color:#64748b; margin-top:2px; }
      #tabContentBurstGb .bgb-pos { color:#059669; }
      #tabContentBurstGb .bgb-neg { color:#dc2626; }
      #tabContentBurstGb .bgb-grid2 { display:grid; grid-template-columns:1.02fr 0.98fr; gap:12px; align-items:start; }
      #tabContentBurstGb .bgb-grid2 > .panel { min-width:0; overflow-x:auto; }
      @media (max-width:1200px) { #tabContentBurstGb .bgb-grid2 { grid-template-columns:1fr; } }
      #tabContentBurstGb table.bgb-tbl { width:100%; border-collapse:collapse; font-size:12px; }
      #tabContentBurstGb table.bgb-tbl th { text-align:left; padding:7px 8px; border-bottom:1px solid #e2e8f0; color:#475569; font-weight:600; font-size:11px; white-space:nowrap; background:#f8fafc; }
      #tabContentBurstGb table.bgb-tbl td { padding:7px 8px; border-bottom:1px solid #f1f5f9; white-space:nowrap; color:#0f172a; }
      #tabContentBurstGb table.bgb-tbl tr.bgb-scan-row { cursor:pointer; }
      #tabContentBurstGb table.bgb-tbl tr.bgb-scan-row:hover { background:#f8fafc; }
      #tabContentBurstGb table.bgb-tbl tr.bgb-scan-row.selected { background:#eff6ff; outline:1px solid #3b82f6; }
      #tabContentBurstGb .bgb-badge { display:inline-block; padding:2px 6px; border-radius:5px; font-size:10px; font-weight:700; letter-spacing:0.02em; }
      #tabContentBurstGb .bgb-pass { background:#dcfce7; color:#166534; }
      #tabContentBurstGb .bgb-short { background:#fee2e2; color:#991b1b; }
      #tabContentBurstGb .bgb-wait { background:#fef3c7; color:#92400e; }
      #tabContentBurstGb .bgb-off { background:#e2e8f0; color:#475569; }
      #tabContentBurstGb .bgb-unavail { background:#fce7f3; color:#9d174d; }
      #tabContentBurstGb .bgb-cond-row { display:grid; grid-template-columns:20px minmax(110px,1.1fr) minmax(105px,1fr) minmax(90px,0.85fr) 74px 74px; gap:6px; align-items:center; padding:6px 0; border-bottom:1px solid #f1f5f9; font-size:11.5px; }
      #tabContentBurstGb .bgb-cond-hdr { font-weight:700; color:#64748b; font-size:10.5px; border-bottom:1px solid #cbd5e1; }
      #tabContentBurstGb .bgb-num { width:56px; min-width:44px; padding:3px 5px; border:1px solid #cbd5e1; border-radius:5px; font-size:11.5px; font-variant-numeric:tabular-nums; }
      #tabContentBurstGb .bgb-sel { width:auto; min-width:0; padding:3px 6px; border:1px solid #cbd5e1; border-radius:5px; font-size:11.5px; background:#fff; }
      #tabContentBurstGb .bgb-safe-row { display:flex; align-items:center; justify-content:space-between; gap:8px; padding:5px 0; border-bottom:1px solid #f1f5f9; font-size:11.5px; }
      #tabContentBurstGb .bgb-coins { display:flex; gap:10px; flex-wrap:wrap; align-items:center; font-size:12px; margin-bottom:8px; }
      #tabContentBurstGb .bgb-chart-wrap { width:100%; height:360px; position:relative; }
      #tabContentBurstGb .bgb-eq-wrap { width:100%; height:130px; position:relative; margin-top:8px; }
      #tabContentBurstGb .bgb-subtabs { display:flex; gap:6px; flex-wrap:wrap; }
      #tabContentBurstGb .bgb-toast { font-size:12px; font-weight:600; color:#0f766e; }
      #tabContentBurstGb .bgb-toast.err { color:#dc2626; }
    `;
    document.head.appendChild(st);
  }

  class BurstGbTab {
    constructor() {
      this.mounted = false;
      this.active = false;
      this.selectedSymbol = "ETHUSDT";
      this.replayDays = 7;
      this.replayFeeBps = 5.0;
      this.activeSubTab = "signals";
      this.statusPayload = null;
      this.replayPayload = null;
      this.draftConfig = null;
      this.errors = { status: null, replay: null };
      this.loadingStatus = false;
      this.loadingReplay = false;
      this.busyAction = false;
      this._pollTimer = null;
      this._priceChart = null;
      this._candleSeries = null;
      this._ema12Series = null;
      this._ema48Series = null;
      this._sma7dSeries = null;
      this._eqChart = null;
      this._eqSeries = null;
      this._resizeObserver = null;
      this._toastMsg = "";
      this._toastErr = false;
    }

    _notifyLoading() {
      if (root && typeof root.updateMainTabLoading === "function") {
        root.updateMainTabLoading("burstGb");
      }
    }

    _updateNavPill(enabled) {
      const pill = typeof document !== "undefined" ? document.getElementById("navPillBurstGb") : null;
      if (!pill) return;
      pill.textContent = enabled ? "LIVE" : "OFF";
      pill.style.background = enabled ? "#059669" : "#64748b";
    }

    _setToast(msg, isErr = false) {
      this._toastMsg = msg || "";
      this._toastErr = Boolean(isErr);
      const el = document.getElementById("bgbToast");
      if (el) {
        el.textContent = this._toastMsg;
        el.className = "bgb-toast" + (this._toastErr ? " err" : "");
      }
    }

    mount() {
      if (this.mounted || typeof document === "undefined") return;
      const host = document.getElementById("tabContentBurstGb");
      if (!host) return;
      injectStyles();
      host.innerHTML = `
        <section class="panel">
          <div class="bgb-head">
            <div>
              <h2 class="bgb-title">
                Burst HistGB · 5-Coin 1h Sniper
                <span id="bgbStateBadge" class="bgb-badge bgb-off">OFF</span>
                <span id="bgbModelBadge" class="bgb-badge bgb-off">Model: —</span>
              </h2>
              <p class="bgb-sub">
                Strategy <code>sz_r48_gb_percoin_cv</code> · Binance Futures · <b>BTC, ETH, SOL, BNB, DOGE</b> (XRP excluded from trading; used only for cross-coin breadth).
                Enters on completed 1h bursts sized by 1-per-coin HistGB trees; exits at take-profit or max hold.
              </p>
            </div>
            <div class="bgb-actions">
              <span id="bgbToast" class="bgb-toast"></span>
              <button id="bgbBtnRefresh" class="bgb-btn" type="button">↻ Refresh</button>
              <button id="bgbBtnReconcile" class="bgb-btn" type="button">Reconcile</button>
              <button id="bgbBtnToggle" class="bgb-btn bgb-btn-arm" type="button">Arm Live Trading</button>
              <button id="bgbBtnFlatten" class="bgb-btn bgb-btn-danger" type="button">Flatten All</button>
            </div>
          </div>
          <div id="bgbTimeBanner" class="bgb-banner">
            <span>Loading latest completed 1h candle &amp; account status…</span>
          </div>
          <div class="bgb-banner warn">
            <span><b>Model disclosure:</b> 5-yr CV study scored <b>+221.8%/yr</b>, worst drop <b>-38.2%</b>, Calmar <b>5.81</b>, peak <b>3.32×</b> (2022–2025 folds saw later years in training; 2026 was forward-in-time). Live bars (≥ 2026-12-16 UTC) use <code>live_2027</code> (trained 2022–2026); earlier replay bars use <code>fold_2026</code> (trained 2022–2025 only) for zero leakage. Aggressive default: <b>1.0× scale / 4.5× gross cap</b>.</span>
          </div>
        </section>

        <section id="bgbAccountStrip" class="bgb-kpis"></section>

        <section class="panel tableBoundPanel">
          <div class="tableHead compact">
            <strong>5-Coin Live Scanner (Click a row to inspect conditions &amp; chart)</strong>
            <span id="bgbScanMeta" style="font-size:11px;color:#64748b;">—</span>
          </div>
          <div class="tableWrap">
            <table class="bgb-tbl">
              <thead>
                <tr>
                  <th>Coin</th><th>Last Close</th><th>4h Z</th><th>4h Vol</th><th>Room 1h</th>
                  <th>4h OFI</th><th>HistGB P(real)</th><th>ML Mult</th><th>Kelly</th>
                  <th>Target Wt</th><th>Signal</th><th>Live Pos</th>
                </tr>
              </thead>
              <tbody id="bgbScannerBody"><tr><td colspan="12" style="color:#64748b;">Loading scanner…</td></tr></tbody>
            </table>
          </div>
        </section>

        <div class="bgb-grid2">
          <section class="panel">
            <div class="executionChartToolbar">
              <strong id="bgbChartTitle" style="font-size:13px;color:#0f172a;">ETHUSDT · 1h</strong>
              <span id="bgbChartCounts" class="bgb-badge bgb-off">0 entry signals · 0 simulated fills</span>
              <span id="bgbChartStatus" class="executionChartStatus"></span>
            </div>
            <div id="bgbFormingNote" class="executionChartSecondaryStatus"></div>
            <div id="bgbPriceChart" class="bgb-chart-wrap"></div>
            <div class="executionChartFooter">
              <div class="executionChartLegend">
                <span style="color:#d97706;">— EMA12</span>
                <span style="color:#2563eb;">— EMA48</span>
                <span style="color:#7c3aed;">— SMA7d</span>
                <span style="color:#16a34a;">▲ Entry Signal (Long)</span>
                <span style="color:#dc2626;">▼ Entry Signal (Short)</span>
                <span style="color:#0284c7;">● Sim Exit (TP / Max Hold)</span>
              </div>
              <span class="executionChartSync">Arrows from independent entry_signals stream</span>
            </div>
            <div id="bgbEqChart" class="bgb-eq-wrap"></div>
            <div id="bgbReplayBar" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:8px;font-size:12px;">
              <span>Replay window:</span>
              <button class="bgb-btn bgb-days" data-days="7" type="button">7d</button>
              <button class="bgb-btn bgb-days" data-days="14" type="button">14d</button>
              <button class="bgb-btn bgb-days" data-days="30" type="button">30d</button>
              <label style="margin-left:6px;">Fee bp/side <input id="bgbReplayFee" class="bgb-num" type="number" step="0.5" min="0" max="50" value="5" /></label>
              <button id="bgbBtnReplay" class="bgb-btn bgb-btn-primary" type="button">Run Paper Replay</button>
            </div>
            <div id="bgbReplaySummary" style="margin-top:8px;font-size:11.5px;color:#334155;"></div>
          </section>

          <section class="panel">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
              <strong id="bgbCondTitle" style="font-size:13px;">Strategy Conditions &amp; Verdicts (ETHUSDT)</strong>
              <span id="bgbCondStamp" style="font-size:10.5px;color:#64748b;">—</span>
            </div>
            <div id="bgbCoinToggles" class="bgb-coins"></div>
            <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;font-size:11.5px;margin-bottom:8px;">
              <label>Direction
                <select id="bgbDirMode" class="bgb-sel">
                  <option value="both">Both (Long &amp; Short)</option>
                  <option value="long_only">Long only</option>
                  <option value="short_only">Short only</option>
                </select>
              </label>
              <label>Scale <input id="bgbRiskScale" class="bgb-num" type="number" step="0.1" min="0.1" max="1.5" /></label>
              <label>Coin cap <input id="bgbCoinCap" class="bgb-num" type="number" step="0.1" min="0.2" max="3.0" />×</label>
              <label>Gross cap <input id="bgbGrossCap" class="bgb-num" type="number" step="0.1" min="0.5" max="5.0" />×</label>
              <label>Exch lev <input id="bgbExchLev" class="bgb-num" type="number" step="1" min="1" max="10" />×</label>
              <label>Max spread <input id="bgbMaxSpread" class="bgb-num" type="number" step="1" min="1" max="100" />bp</label>
            </div>
            <div class="bgb-cond-row bgb-cond-hdr">
              <span>On</span><span>Condition</span><span>Threshold</span><span>Measured (Live)</span><span>LIVE</span><span>PAPER</span>
            </div>
            <div id="bgbCondRows"></div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;">
              <button id="bgbBtnSaveCfg" class="bgb-btn bgb-btn-primary" type="button">Save Live Config</button>
              <button id="bgbBtnResetCfg" class="bgb-btn" type="button">Reset Defaults</button>
            </div>
            <p style="font-size:10.5px;color:#64748b;margin:6px 0 10px;">
              Edits apply immediately to <b>Run Paper Replay</b> without changing live config. Click <b>Save Live Config</b> (requires unlock) to persist to the live daemon.
            </p>
            <div style="border-top:1px solid #e2e8f0;padding-top:8px;">
              <strong style="font-size:12px;color:#0f172a;">Execution Safeguards (Always Active · Live-Only)</strong>
              <p style="font-size:10.5px;color:#64748b;margin:2px 0 6px;">Non-optional account &amp; exchange checks. Replay cannot model live order-book spread, lot rounding, or margin timing.</p>
              <div id="bgbSafeguards"></div>
            </div>
          </section>
        </div>

        <section class="panel tableBoundPanel">
          <div class="tableHead compact">
            <div class="bgb-subtabs">
              <button class="posTabBtn active" data-sub="signals" type="button">Entry Signals (<span id="bgbCntSig">0</span>)</button>
              <button class="posTabBtn" data-sub="trades" type="button">Simulated Trades (<span id="bgbCntTrd">0</span>)</button>
              <button class="posTabBtn" data-sub="positions" type="button">Exchange Positions (<span id="bgbCntPos">0</span>)</button>
              <button class="posTabBtn" data-sub="log" type="button">Live History &amp; Log (<span id="bgbCntLog">0</span>)</button>
            </div>
            <span id="bgbSubMeta" style="font-size:11px;color:#64748b;">—</span>
          </div>
          <div id="bgbSubBody" class="tableWrap"></div>
        </section>
      `;

      this._bindEvents();
      this.mounted = true;
    }

    _bindEvents() {
      const byId = (id) => document.getElementById(id);
      byId("bgbBtnRefresh")?.addEventListener("click", () => {
        this._setToast("");
        this.loadStatus(true);
        this.loadReplay();
      });
      byId("bgbBtnReplay")?.addEventListener("click", () => {
        this._readDraftFromDom();
        this.replayFeeBps = Math.max(0, Math.min(50, Number(byId("bgbReplayFee")?.value ?? 5)));
        this.loadReplay();
      });
      byId("bgbBtnSaveCfg")?.addEventListener("click", () => this._saveConfig());
      byId("bgbBtnResetCfg")?.addEventListener("click", () => {
        const def = this.statusPayload?.default_config;
        if (def) {
          this.draftConfig = JSON.parse(JSON.stringify(def));
          this.renderConditions();
          this._setToast("Draft reset to research defaults (click Save Live Config to persist)");
        }
      });
      byId("bgbBtnToggle")?.addEventListener("click", () => this._toggleBot());
      byId("bgbBtnReconcile")?.addEventListener("click", () => this._reconcileBot());
      byId("bgbBtnFlatten")?.addEventListener("click", () => this._flattenBot());

      document.querySelectorAll("#tabContentBurstGb .bgb-days").forEach((btn) => {
        btn.addEventListener("click", () => {
          this.replayDays = Number(btn.dataset.days || 7);
          this._highlightDayBtns();
          this._readDraftFromDom();
          this.loadReplay();
        });
      });
      document.querySelectorAll("#tabContentBurstGb .posTabBtn").forEach((btn) => {
        btn.addEventListener("click", () => {
          this.activeSubTab = btn.dataset.sub || "signals";
          document.querySelectorAll("#tabContentBurstGb .posTabBtn").forEach((b) => b.classList.toggle("active", b === btn));
          this.renderSubTable();
        });
      });
      this._highlightDayBtns();
    }

    _highlightDayBtns() {
      document.querySelectorAll("#tabContentBurstGb .bgb-days").forEach((btn) => {
        const active = Number(btn.dataset.days) === this.replayDays;
        btn.classList.toggle("bgb-btn-primary", active);
      });
    }

    onTabActivated() {
      this.active = true;
      this.mount();
      this._initChartsIfNeeded();
      if (!this.statusPayload) this.loadStatus(false);
      else this.renderAll();
      if (!this.replayPayload) this.loadReplay();
      if (!this._pollTimer) {
        this._pollTimer = setInterval(() => {
          if (this.active) this.loadStatus(false);
        }, STATUS_POLL_MS);
      }
      this._resizeCharts();
      this._notifyLoading();
    }

    onTabDeactivated() {
      this.active = false;
      if (this._pollTimer) {
        clearInterval(this._pollTimer);
        this._pollTimer = null;
      }
    }

    async loadStatus(refresh = false) {
      if (this.loadingStatus) return;
      this.loadingStatus = true;
      this.errors.status = null;
      try {
        const data = await apiGet(`/api/burst-gb/status${refresh ? "?refresh=true" : ""}`, 35000);
        if (!data || data.success !== true) throw new Error(data?.error || "Status request failed");
        this.statusPayload = data;
        if (!this.draftConfig && data.config) {
          this.draftConfig = JSON.parse(JSON.stringify(data.config));
        }
        this._updateNavPill(Boolean(data.enabled));
      } catch (err) {
        this.errors.status = String(err?.message || err);
      } finally {
        this.loadingStatus = false;
        this.renderAll();
        this._notifyLoading();
      }
    }

    async loadReplay() {
      if (this.loadingReplay) return;
      this.loadingReplay = true;
      this.errors.replay = null;
      // Clear stale replay badge while loading
      const sumEl = document.getElementById("bgbReplaySummary");
      if (sumEl) sumEl.textContent = `Running ${this.replayDays}d causal paper replay (fetching 5m + 1h bars across 6 coins)…`;
      try {
        const qs = new URLSearchParams({ days: String(this.replayDays), fee_bps: String(this.replayFeeBps) });
        if (this.draftConfig) qs.set("config", JSON.stringify(this.draftConfig));
        const data = await apiGet(`/api/burst-gb/replay?${qs.toString()}`, 60000);
        if (!data || data.success !== true) throw new Error(data?.error || "Replay failed");
        this.replayPayload = data;
      } catch (err) {
        this.errors.replay = String(err?.message || err);
        this.replayPayload = null;
      } finally {
        this.loadingReplay = false;
        this.renderReplayAndChart();
        this.renderConditions();
        this.renderSubTable();
        this._notifyLoading();
      }
    }

    _readDraftFromDom() {
      const cfg = Object.assign({}, this.draftConfig || this.statusPayload?.config || {});
      const byId = (id) => document.getElementById(id);
      const checked = (id, fb) => (byId(id) ? Boolean(byId(id).checked) : fb);
      const num = (id, fb) => {
        const el = byId(id);
        if (!el) return fb;
        const v = Number(el.value);
        return Number.isFinite(v) ? v : fb;
      };
      const coins = [];
      SYMBOLS.forEach((sym) => {
        if (byId(`bgbCoin_${sym}`)?.checked) coins.push(sym);
      });
      if (byId(`bgbCoin_${SYMBOLS[0]}`)) cfg.enabled_coins = coins;
      if (byId("bgbDirMode")) cfg.direction_mode = byId("bgbDirMode").value;
      cfg.use_z4_gate = checked("bgbUse_z4_gate", cfg.use_z4_gate);
      cfg.z4_min = num("bgbThr_z4_min", cfg.z4_min);
      cfg.use_qr4_gate = checked("bgbUse_qr4_gate", cfg.use_qr4_gate);
      cfg.qr4_min = num("bgbThr_qr4_min", cfg.qr4_min);
      cfg.use_room_gate = checked("bgbUse_room_gate", cfg.use_room_gate);
      cfg.use_ml_prob_gate = checked("bgbUse_ml_prob_gate", cfg.use_ml_prob_gate);
      cfg.ml_prob_min = num("bgbThr_ml_prob_min", cfg.ml_prob_min);
      cfg.use_ml_sizing = checked("bgbUse_ml_sizing", cfg.use_ml_sizing);
      cfg.ml_p_floor = num("bgbThr_ml_p_floor", cfg.ml_p_floor);
      cfg.ml_p_span = num("bgbThr_ml_p_span", cfg.ml_p_span);
      cfg.use_kelly_vol = checked("bgbUse_kelly_vol", cfg.use_kelly_vol);
      cfg.kelly_target_vol = num("bgbThr_kelly_target_vol", cfg.kelly_target_vol);
      cfg.use_take_profit = checked("bgbUse_tp_exit", cfg.use_take_profit);
      cfg.tp_pct = num("bgbThr_tp_pct", cfg.tp_pct);
      cfg.use_max_hold = checked("bgbUse_max_hold_exit", cfg.use_max_hold);
      cfg.max_hold_hours = num("bgbThr_max_hold_hours", cfg.max_hold_hours);
      cfg.risk_scale = num("bgbRiskScale", cfg.risk_scale);
      cfg.per_coin_cap = num("bgbCoinCap", cfg.per_coin_cap);
      cfg.max_gross_leverage = num("bgbGrossCap", cfg.max_gross_leverage);
      cfg.exchange_leverage = num("bgbExchLev", cfg.exchange_leverage);
      cfg.max_book_spread_bps = num("bgbMaxSpread", cfg.max_book_spread_bps);
      cfg.fee_bps = num("bgbReplayFee", cfg.fee_bps);
      this.draftConfig = cfg;
      return cfg;
    }

    async _saveConfig() {
      if (this.busyAction) return;
      this.busyAction = true;
      this._setToast("Saving live config…");
      try {
        const cfg = this._readDraftFromDom();
        const res = await apiPost("/api/burst-gb/config", cfg);
        this.statusPayload = res.status;
        this.draftConfig = JSON.parse(JSON.stringify(res.status.config));
        this.renderAll();
        this._setToast("Live config saved & re-evaluated.");
      } catch (err) {
        this._setToast(err.message || String(err), true);
      } finally {
        this.busyAction = false;
      }
    }

    async _toggleBot() {
      if (this.busyAction || !this.statusPayload) return;
      const next = !this.statusPayload.enabled;
      if (next) {
        const cfg = this.statusPayload.config || {};
        const ok = window.confirm(
          `Arm autonomous LIVE Binance Futures orders for Burst HistGB?\n\n` +
          `Coins: ${(cfg.enabled_coins || []).join(", ")}\n` +
          `Scale: ${cfg.risk_scale}× · Coin cap: ${cfg.per_coin_cap}× · Gross cap: ${cfg.max_gross_leverage}×\n` +
          `Backtest worst drop was -38.2%. Real orders will be placed on qualifying 1h candle closes.`
        );
        if (!ok) return;
      }
      this.busyAction = true;
      this._setToast(next ? "Arming…" : "Pausing…");
      try {
        const res = await apiPost("/api/burst-gb/toggle", { enabled: next, confirm_live_trading: next });
        this.statusPayload = res.status;
        this._updateNavPill(Boolean(res.status.enabled));
        this.renderAll();
        this._setToast(next ? "Live trading ARMED." : "Live trading PAUSED.");
      } catch (err) {
        this._setToast(err.message || String(err), true);
      } finally {
        this.busyAction = false;
      }
    }

    async _reconcileBot() {
      if (this.busyAction) return;
      this.busyAction = true;
      this._setToast("Reconciling…");
      try {
        const res = await apiPost("/api/burst-gb/reconcile", {});
        this.statusPayload = res.status;
        this.renderAll();
        this._setToast("Reconciliation complete.");
      } catch (err) {
        this._setToast(err.message || String(err), true);
      } finally {
        this.busyAction = false;
      }
    }

    async _flattenBot() {
      if (this.busyAction) return;
      if (!window.confirm("EMERGENCY FLATTEN: close all Burst HistGB tracked Binance Futures positions at MARKET (reduce-only) and pause the bot?")) return;
      this.busyAction = true;
      this._setToast("Flattening…");
      try {
        const res = await apiPost("/api/burst-gb/flatten", {});
        this.statusPayload = res.status;
        this._updateNavPill(false);
        this.renderAll();
        this._setToast(res.message || "Flattened and paused.");
      } catch (err) {
        this._setToast(err.message || String(err), true);
      } finally {
        this.busyAction = false;
      }
    }

    renderAll() {
      if (!this.mounted) return;
      this.renderHeaderAndAccount();
      this.renderScanner();
      this.renderConditions();
      this.renderSafeguards();
      this.renderReplayAndChart();
      this.renderSubTable();
    }

    renderHeaderAndAccount() {
      const st = this.statusPayload;
      const badge = document.getElementById("bgbStateBadge");
      const mbadge = document.getElementById("bgbModelBadge");
      const toggleBtn = document.getElementById("bgbBtnToggle");
      const banner = document.getElementById("bgbTimeBanner");
      const strip = document.getElementById("bgbAccountStrip");

      const enabled = Boolean(st?.enabled);
      if (badge) {
        badge.textContent = enabled ? "LIVE · ARMED" : "OFF · PAUSED";
        badge.className = badgeClass(enabled ? "LIVE" : "OFF");
      }
      if (toggleBtn) {
        toggleBtn.textContent = enabled ? "Pause Live Trading" : "Arm Live Trading";
        toggleBtn.classList.toggle("armed", enabled);
      }
      if (mbadge) {
        const selEv = st?.scanner?.[this.selectedSymbol];
        const mset = selEv?.model_set || (st?.models?.live_cutoff_utc ? "live_2027" : "—");
        mbadge.textContent = `Model: ${mset}`;
        mbadge.className = "bgb-badge " + (mset === "live_2027" ? "bgb-pass" : "bgb-off");
      }

      if (banner) {
        if (this.errors.status) {
          banner.className = "bgb-banner err";
          banner.innerHTML = `<span><b>Status error:</b> ${esc(this.errors.status)}</span>`;
        } else if (st?.scan_error) {
          banner.className = "bgb-banner err";
          banner.innerHTML = `<span><b>Scan error:</b> ${esc(st.scan_error)}</span><span>Server: ${esc(st.server_time_kst || "—")}</span>`;
        } else if (st) {
          banner.className = "bgb-banner";
          banner.innerHTML = `
            <span><b>Server:</b> ${esc(st.server_time_kst || "—")}</span>
            <span><b>Latest completed 1h candle:</b> ${esc(st.last_completed_bar_kst || "—")} (age ${fmtAge(st.data_age_seconds)})</span>
            <span><b>Last scan:</b> ${esc(st.last_scan_kst || "—")}</span>
          `;
        }
      }

      if (!strip) return;
      const acc = st?.account;
      const cfg = st?.config || {};
      if (!st) {
        strip.innerHTML = `<div class="bgb-kpi"><div class="bgb-kpi-lbl">Binance Futures Account</div><div class="bgb-kpi-val">Loading…</div></div>`;
        return;
      }
      if (!acc || !acc.authenticated) {
        strip.innerHTML = `
          <div class="bgb-kpi" style="grid-column:1/-1;border-color:#fecaca;background:#fef2f2;">
            <div class="bgb-kpi-lbl" style="color:#991b1b;">Binance Futures Account Unavailable (Not Zero)</div>
            <div class="bgb-kpi-sub" style="color:#991b1b;font-size:12px;">${esc(acc?.error || "Account telemetry failed or API keys are not configured. Live execution is blocked.")}</div>
          </div>
        `;
        return;
      }
      const staleNote = acc.stale ? `<span class="bgb-badge bgb-wait">STALE ${fmtAge(acc.cache_age_seconds)}</span>` : `<span class="bgb-badge bgb-pass">FRESH</span>`;
      const upnl = Number(acc.unrealized_pnl_usd || 0);
      const trackedCnt = Object.keys(st.positions || {}).length;
      const allPosCnt = (acc.positions || []).length;
      strip.innerHTML = `
        <div class="bgb-kpi">
          <div class="bgb-kpi-lbl">Total Equity ${staleNote}</div>
          <div class="bgb-kpi-val">${fmtUsd(acc.equity_usd)}</div>
          <div class="bgb-kpi-sub">Wallet: ${fmtUsd(acc.wallet_balance_usd)}</div>
        </div>
        <div class="bgb-kpi">
          <div class="bgb-kpi-lbl">Available Margin</div>
          <div class="bgb-kpi-val">${fmtUsd(acc.available_margin_usd)}</div>
          <div class="bgb-kpi-sub">Updated: ${fmtKstShort((acc.timestamp_ms || 0) / 1000)}</div>
        </div>
        <div class="bgb-kpi">
          <div class="bgb-kpi-lbl">Account Gross Exposure</div>
          <div class="bgb-kpi-val">${acc.gross_leverage != null ? Number(acc.gross_leverage).toFixed(2) + "×" : "—"} <span style="font-size:12px;color:#64748b;">/ ${Number(cfg.max_gross_leverage || 4.5).toFixed(1)}×</span></div>
          <div class="bgb-kpi-sub">${fmtUsd(acc.gross_notional_usd)} · ${allPosCnt} exchange pos (${trackedCnt} bot)</div>
        </div>
        <div class="bgb-kpi">
          <div class="bgb-kpi-lbl">Unrealized P&amp;L</div>
          <div class="bgb-kpi-val ${upnl >= 0 ? "bgb-pos" : "bgb-neg"}">${upnl >= 0 ? "+" : ""}${fmtUsd(upnl)}</div>
          <div class="bgb-kpi-sub">Binance Futures (all positions)</div>
        </div>
      `;
    }

    renderScanner() {
      const tbody = document.getElementById("bgbScannerBody");
      const meta = document.getElementById("bgbScanMeta");
      const st = this.statusPayload;
      if (!tbody) return;
      if (!st || !st.scanner) {
        tbody.innerHTML = `<tr><td colspan="12" style="color:#64748b;">${esc(this.errors.status || "Loading scanner…")}</td></tr>`;
        return;
      }
      if (meta) meta.textContent = `Evaluated on completed 1h candle: ${st.last_completed_bar_kst || "—"}`;
      tbody.innerHTML = SYMBOLS.map((sym) => {
        const ev = st.scanner[sym] || {};
        const sel = sym === this.selectedSymbol ? " selected" : "";
        const z4 = ev.z4 != null ? `${ev.z4 >= 0 ? "+" : ""}${ev.z4.toFixed(2)}σ` : "—";
        const qr4 = ev.qr4 != null ? `${ev.qr4.toFixed(2)}×` : "—";
        const rm = ev.room_sgn != null ? (ev.room_sgn > 0 ? "LONG" : ev.room_sgn < 0 ? "SHORT" : "FLAT") : "—";
        const ofi = ev.ofi4 != null ? `${ev.ofi4 >= 0 ? "+" : ""}${(ev.ofi4 * 100).toFixed(1)}%` : "—";
        const pr = ev.p_real != null ? `${(ev.p_real * 100).toFixed(1)}%` : "—";
        const mlm = ev.ml_mult != null ? `${ev.ml_mult.toFixed(2)}×` : "—";
        const kel = ev.kelly_mult != null ? `${ev.kelly_mult.toFixed(2)}×` : "—";
        const tw = ev.target_weight ? `${ev.target_weight > 0 ? "+" : ""}${ev.target_weight.toFixed(2)}×` : "0.00×";
        const tp = ev.tracked_position;
        const posTxt = tp
          ? `<span class="${badgeClass(tp.side)}">${esc(tp.side)} ${Number(tp.qty).toPrecision(4)}</span>`
          : (ev.reconcile_warning ? `<span class="bgb-badge bgb-wait" title="${esc(ev.reconcile_warning)}">WARN</span>` : `<span style="color:#94a3b8;">Flat</span>`);
        const dim = ev.coin_enabled === false ? ` style="opacity:0.5;"` : "";
        return `
          <tr class="bgb-scan-row${sel}" data-sym="${esc(sym)}"${dim}>
            <td><b>${esc(sym)}</b></td>
            <td>${fmtPx(ev.price)}</td>
            <td class="${ev.z4 != null && Math.abs(ev.z4) > (st.config?.z4_min || 2) ? (ev.z4 > 0 ? "bgb-pos" : "bgb-neg") : ""}">${z4}</td>
            <td>${qr4}</td>
            <td><span class="${badgeClass(rm === "LONG" ? "PASS" : rm === "SHORT" ? "SHORT" : "OFF")}">${rm}</span></td>
            <td>${ofi}</td>
            <td>${pr}</td>
            <td>${mlm}</td>
            <td>${kel}</td>
            <td><b>${tw}</b></td>
            <td><span class="${badgeClass(ev.signal_label)}">${esc(ev.signal_label || "—")}</span></td>
            <td>${posTxt}</td>
          </tr>
        `;
      }).join("");
      tbody.querySelectorAll("tr.bgb-scan-row").forEach((tr) => {
        tr.addEventListener("click", () => {
          this.selectedSymbol = tr.dataset.sym;
          this.renderHeaderAndAccount();
          this.renderScanner();
          this.renderConditions();
          this.renderReplayAndChart();
        });
      });
    }

    renderConditions() {
      const cfg = this.draftConfig || this.statusPayload?.config;
      const rowsEl = document.getElementById("bgbCondRows");
      const coinsEl = document.getElementById("bgbCoinToggles");
      const titleEl = document.getElementById("bgbCondTitle");
      const stampEl = document.getElementById("bgbCondStamp");
      if (!cfg || !rowsEl) return;

      if (titleEl) titleEl.textContent = `Strategy Conditions & Verdicts (${this.selectedSymbol})`;
      const liveEv = this.statusPayload?.scanner?.[this.selectedSymbol];
      const paperEv = this.replayPayload?.latest_paper_eval?.[this.selectedSymbol];
      if (stampEl) stampEl.textContent = `LIVE: ${liveEv?.bar_close_kst || "—"}`;

      if (coinsEl) {
        const enSet = new Set(cfg.enabled_coins || []);
        coinsEl.innerHTML = `<span style="font-weight:600;color:#475569;">Coins:</span>` + SYMBOLS.map((sym) =>
          `<label style="display:inline-flex;align-items:center;gap:3px;cursor:pointer;"><input type="checkbox" id="bgbCoin_${sym}" ${enSet.has(sym) ? "checked" : ""} /> ${sym.replace("USDT", "")}</label>`
        ).join("");
      }
      const setVal = (id, v) => { const el = document.getElementById(id); if (el && v !== undefined) el.value = v; };
      setVal("bgbDirMode", cfg.direction_mode);
      setVal("bgbRiskScale", cfg.risk_scale);
      setVal("bgbCoinCap", cfg.per_coin_cap);
      setVal("bgbGrossCap", cfg.max_gross_leverage);
      setVal("bgbExchLev", cfg.exchange_leverage);
      setVal("bgbMaxSpread", cfg.max_book_spread_bps);

      const liveMap = {};
      (liveEv?.conditions || []).forEach((c) => { liveMap[c.key] = c; });
      const paperMap = {};
      (paperEv?.conditions || []).forEach((c) => { paperMap[c.key] = c; });

      const specs = [
        { key: "z4_gate", useKey: "use_z4_gate", label: "4h Move Z-Score", thrHtml: `|z4| &gt; <input id="bgbThr_z4_min" class="bgb-num" type="number" step="0.1" min="0.25" max="8" value="${cfg.z4_min}" />σ` },
        { key: "qr4_gate", useKey: "use_qr4_gate", label: "4h Volume Ratio", thrHtml: `&gt; <input id="bgbThr_qr4_min" class="bgb-num" type="number" step="0.1" min="0.25" max="10" value="${cfg.qr4_min}" />×` },
        { key: "room_gate", useKey: "use_room_gate", label: "30d Shock Room Align", thrHtml: `<span>Matches burst dir</span>` },
        { key: "ml_prob_gate", useKey: "use_ml_prob_gate", label: "HistGB Min P(real)", thrHtml: `≥ <input id="bgbThr_ml_prob_min" class="bgb-num" type="number" step="0.01" min="0.05" max="0.95" value="${cfg.ml_prob_min}" />` },
        { key: "ml_sizing", useKey: "use_ml_sizing", label: "HistGB Size Mult", thrHtml: `f <input id="bgbThr_ml_p_floor" class="bgb-num" style="width:46px" type="number" step="0.01" value="${cfg.ml_p_floor}" /> s <input id="bgbThr_ml_p_span" class="bgb-num" style="width:46px" type="number" step="0.01" value="${cfg.ml_p_span}" />` },
        { key: "kelly_vol", useKey: "use_kelly_vol", label: "Kelly Vol Scaling", thrHtml: `tgt <input id="bgbThr_kelly_target_vol" class="bgb-num" type="number" step="0.05" min="0.15" max="2" value="${cfg.kelly_target_vol}" />` },
        { key: "tp_exit", useKey: "use_take_profit", label: "Take-Profit Exit", thrHtml: `+<input id="bgbThr_tp_pct" class="bgb-num" type="number" step="0.5" min="0.5" max="50" value="${cfg.tp_pct}" />%` },
        { key: "max_hold_exit", useKey: "use_max_hold", label: "Max-Hold Exit", thrHtml: `<input id="bgbThr_max_hold_hours" class="bgb-num" type="number" step="1" min="1" max="336" value="${cfg.max_hold_hours}" />h` },
      ];

      rowsEl.innerHTML = specs.map((sp) => {
        const lc = liveMap[sp.key];
        const pc = paperMap[sp.key];
        const lSt = lc ? lc.status : "UNAVAILABLE";
        const pSt = pc ? pc.status : (this.loadingReplay ? "WAIT" : "UNAVAILABLE");
        const meas = lc ? lc.measured : "—";
        const tipL = lc ? `${lc.detail} (threshold: ${lc.threshold})` : "No live evaluation yet";
        const tipP = pc ? `${pc.detail} (measured: ${pc.measured})` : "Run paper replay";
        return `
          <div class="bgb-cond-row">
            <input type="checkbox" id="bgbUse_${sp.key}" ${cfg[sp.useKey] ? "checked" : ""} />
            <span title="${esc(tipL)}"><b>${esc(sp.label)}</b></span>
            <span>${sp.thrHtml}</span>
            <span style="color:#334155;">${esc(meas)}</span>
            <span><span class="${badgeClass(lSt)}" title="${esc(tipL)}">${esc(lSt)}</span></span>
            <span><span class="${badgeClass(pSt)}" title="${esc(tipP)}">${esc(pSt)}</span></span>
          </div>
        `;
      }).join("");
    }

    renderSafeguards() {
      const el = document.getElementById("bgbSafeguards");
      if (!el) return;
      const items = this.statusPayload?.safeguards || [];
      if (!items.length) {
        el.innerHTML = `<div style="font-size:11px;color:#64748b;">Loading safeguards…</div>`;
        return;
      }
      el.innerHTML = items.map((it) => `
        <div class="bgb-safe-row" title="${esc(it.rule)}">
          <span><b>${esc(it.label)}</b> <span style="color:#64748b;font-size:10.5px;">· ${esc(it.measured)}</span></span>
          <span class="${badgeClass(it.status)}">${esc(it.status)}</span>
        </div>
      `).join("");
    }

    _initChartsIfNeeded() {
      if (typeof window === "undefined" || !window.LightweightCharts) return;
      const pEl = document.getElementById("bgbPriceChart");
      const eEl = document.getElementById("bgbEqChart");
      if (!pEl || !eEl || this._priceChart) return;
      const LWC = window.LightweightCharts;
      const commonOpts = {
        layout: { background: { color: "#ffffff" }, textColor: "#334155", fontSize: 11 },
        grid: { vertLines: { color: "#f1f5f9" }, horzLines: { color: "#f1f5f9" } },
        rightPriceScale: { borderColor: "#e2e8f0" },
        timeScale: {
          borderColor: "#e2e8f0",
          timeVisible: true,
          secondsVisible: false,
          tickMarkFormatter: (t) => new Date(Number(t) * 1000).toLocaleString("sv-SE", { timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }),
        },
        localization: {
          timeFormatter: (t) => fmtKstFull(t),
        },
      };
      this._priceChart = LWC.createChart(pEl, { ...commonOpts, width: pEl.clientWidth || 640, height: 360 });
      this._candleSeries = this._priceChart.addCandlestickSeries({ upColor: "#16a34a", downColor: "#dc2626", borderVisible: false, wickUpColor: "#16a34a", wickDownColor: "#dc2626" });
      this._ema12Series = this._priceChart.addLineSeries({ color: "#d97706", lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false });
      this._ema48Series = this._priceChart.addLineSeries({ color: "#2563eb", lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false });
      this._sma7dSeries = this._priceChart.addLineSeries({ color: "#7c3aed", lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false });

      this._eqChart = LWC.createChart(eEl, { ...commonOpts, width: eEl.clientWidth || 640, height: 130 });
      this._eqSeries = this._eqChart.addAreaSeries({ lineColor: "#0284c7", topColor: "rgba(2,132,199,0.22)", bottomColor: "rgba(2,132,199,0.01)", lineWidth: 2 });

      if (typeof ResizeObserver !== "undefined") {
        this._resizeObserver = new ResizeObserver(() => this._resizeCharts());
        this._resizeObserver.observe(pEl);
      }
    }

    _resizeCharts() {
      const pEl = document.getElementById("bgbPriceChart");
      const eEl = document.getElementById("bgbEqChart");
      if (this._priceChart && pEl && pEl.clientWidth > 0) this._priceChart.applyOptions({ width: pEl.clientWidth });
      if (this._eqChart && eEl && eEl.clientWidth > 0) this._eqChart.applyOptions({ width: eEl.clientWidth });
    }

    renderReplayAndChart() {
      this._initChartsIfNeeded();
      const titleEl = document.getElementById("bgbChartTitle");
      const cntEl = document.getElementById("bgbChartCounts");
      const statusEl = document.getElementById("bgbChartStatus");
      const formEl = document.getElementById("bgbFormingNote");
      const sumEl = document.getElementById("bgbReplaySummary");
      if (titleEl) titleEl.textContent = `${this.selectedSymbol} · 1h Completed Candles`;

      if (this.errors.replay) {
        if (sumEl) sumEl.innerHTML = `<span class="bgb-neg"><b>Replay error:</b> ${esc(this.errors.replay)}</span>`;
        if (cntEl) { cntEl.textContent = "Replay unavailable"; cntEl.className = "bgb-badge bgb-unavail"; }
        return;
      }
      const rep = this.replayPayload;
      if (!rep) return;

      const s = rep.summary || {};
      const bars = rep.chart_bars?.[this.selectedSymbol] || [];
      const allSigs = rep.entry_signals || [];
      const symSigs = allSigs.filter((x) => x.symbol === this.selectedSymbol);
      const symTrades = (rep.trades || []).filter((x) => x.symbol === this.selectedSymbol);
      const symFills = symSigs.filter((x) => x.filled).length;

      if (cntEl) {
        cntEl.textContent = `${symSigs.length} entry signals · ${symFills} simulated fills (${this.selectedSymbol})`;
        cntEl.className = "bgb-badge bgb-off";
      }
      if (statusEl) {
        statusEl.textContent = `${bars.length} bars · ${s.start_kst || ""} → ${s.end_kst || ""}`;
      }
      const forming = rep.forming_1h?.[this.selectedSymbol] || this.statusPayload?.forming_1h?.[this.selectedSymbol];
      if (formEl) {
        formEl.textContent = forming
          ? `Latest forming 1h candle (NOT used for signals): O ${fmtPx(forming.open)} H ${fmtPx(forming.high)} L ${fmtPx(forming.low)} C ${fmtPx(forming.close)} · closes ${fmtKstShort(forming.close_s)}`
          : `All plotted candles are completed 1h bars.`;
      }

      if (this._candleSeries && bars.length) {
        this._candleSeries.setData(bars.map((b) => ({ time: b.time, open: b.open, high: b.high, low: b.low, close: b.close })));
        this._ema12Series.setData(bars.filter((b) => b.ema12 != null).map((b) => ({ time: b.time, value: b.ema12 })));
        this._ema48Series.setData(bars.filter((b) => b.ema48 != null).map((b) => ({ time: b.time, value: b.ema48 })));
        this._sma7dSeries.setData(bars.filter((b) => b.sma7d != null).map((b) => ({ time: b.time, value: b.sma7d })));

        // Entry markers STRICTLY from independent `entry_signals` stream (never inferred from trades)
        const markers = symSigs.map((sig) => ({
          time: sig.time,
          position: sig.direction > 0 ? "belowBar" : "aboveBar",
          color: sig.direction > 0 ? (sig.filled ? "#15803d" : "#86efac") : (sig.filled ? "#b91c1c" : "#fca5a5"),
          shape: sig.direction > 0 ? "arrowUp" : "arrowDown",
          text: `${sig.filled ? (sig.direction > 0 ? "L" : "S") : "SIG"} ${sig.p_real != null ? Math.round(sig.p_real * 100) + "%" : ""}`,
        }));
        symTrades.forEach((tr) => {
          markers.push({
            time: tr.exit_time,
            position: tr.direction > 0 ? "aboveBar" : "belowBar",
            color: tr.exit_reason === "TP" ? "#0284c7" : "#64748b",
            shape: "circle",
            text: tr.exit_reason === "TP" ? "TP" : "48h",
          });
        });
        markers.sort((a, b) => a.time - b.time);
        this._candleSeries.setMarkers(markers);
        this._priceChart.timeScale().fitContent();
      }
      if (this._eqSeries && (rep.equity_curve || []).length) {
        this._eqSeries.setData(rep.equity_curve.map((pt) => ({ time: pt.time, value: pt.equity })));
        this._eqChart.timeScale().fitContent();
      }

      if (sumEl) {
        const retCls = Number(s.net_return_pct || 0) >= 0 ? "bgb-pos" : "bgb-neg";
        sumEl.innerHTML = `
          <b>5-Coin Paper Replay (${s.bars_evaluated}h · ${s.fee_bps} bp/side):</b>
          Net <b class="${retCls}">${fmtPct(s.net_return_pct)}</b> (${fmtUsd(s.ending_equity)}) ·
          Max DD <b class="bgb-neg">${fmtPct(s.max_drawdown_pct)}</b> ·
          <b>${s.entry_signals_count}</b> entry signals · <b>${s.simulated_fills_count}</b> simulated fills (${s.closed_trades} closed, ${s.open_trades} open) ·
          Win rate <b>${s.win_rate_pct != null ? s.win_rate_pct + "%" : "—"}</b> ·
          Gross <b>${s.avg_gross_leverage}× avg / ${s.peak_gross_leverage}× peak</b> ·
          Models: <code>${esc((s.model_sets_used || []).join(", ") || "none")}</code> ·
          Exact 5m bars: ${s.bars_with_exact_5m}/${s.bars_evaluated}
          <div style="font-size:10.5px;color:#64748b;margin-top:2px;">${esc(s.live_only_note || "")}</div>
        `;
      }
    }

    renderSubTable() {
      const body = document.getElementById("bgbSubBody");
      const meta = document.getElementById("bgbSubMeta");
      const rep = this.replayPayload;
      const st = this.statusPayload;
      const sigs = rep?.entry_signals || [];
      const trades = [...(rep?.open_trades || []), ...((rep?.trades || []).slice().reverse())];
      const exPos = st?.account?.positions || [];
      const logs = st?.events || [];

      const setTxt = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = String(v); };
      setTxt("bgbCntSig", sigs.length);
      setTxt("bgbCntTrd", trades.length);
      setTxt("bgbCntPos", exPos.length);
      setTxt("bgbCntLog", logs.length);
      if (!body) return;

      if (this.activeSubTab === "signals") {
        if (meta) meta.textContent = "All qualifying completed 1h candles (position-independent; unfilled signals remain listed).";
        if (!sigs.length) {
          body.innerHTML = `<p style="padding:12px;color:#64748b;font-size:12px;">No qualifying entry signals in this replay window.</p>`;
          return;
        }
        body.innerHTML = `<table class="bgb-tbl"><thead><tr>
          <th>Close Time (KST)</th><th>Coin</th><th>Side</th><th>Price</th><th>4h Z</th><th>4h Vol</th><th>P(real)</th><th>ML Mult</th><th>Target Wt</th><th>Model</th><th>Sim Fill</th>
        </tr></thead><tbody>` + sigs.slice().reverse().map((s) => `
          <tr>
            <td>${esc(s.time_kst)}</td><td><b>${esc(s.symbol)}</b></td>
            <td><span class="${badgeClass(s.side)}">${esc(s.side)}</span></td>
            <td>${fmtPx(s.price)}</td><td>${s.z4 != null ? s.z4.toFixed(2) + "σ" : "—"}</td>
            <td>${s.qr4 != null ? s.qr4.toFixed(2) + "×" : "—"}</td>
            <td>${s.p_real != null ? (s.p_real * 100).toFixed(1) + "%" : "—"}</td>
            <td>${s.ml_mult != null ? s.ml_mult.toFixed(2) + "×" : "—"}</td>
            <td>${s.target_weight > 0 ? "+" : ""}${Number(s.target_weight).toFixed(2)}×</td>
            <td><code>${esc(s.model_set)}</code></td>
            <td><span class="${badgeClass(s.filled ? "PASS" : "OFF")}">${s.filled ? "FILLED" : "SIGNAL ONLY"}</span></td>
          </tr>
        `).join("") + `</tbody></table>`;
      } else if (this.activeSubTab === "trades") {
        if (meta) meta.textContent = "Position-aware simulated fills (starting from 1,000 USDT).";
        if (!trades.length) {
          body.innerHTML = `<p style="padding:12px;color:#64748b;font-size:12px;">No simulated trades in this replay window.</p>`;
          return;
        }
        body.innerHTML = `<table class="bgb-tbl"><thead><tr>
          <th>Entry (KST)</th><th>Exit (KST)</th><th>Coin</th><th>Side</th><th>Entry Px</th><th>Exit Px</th><th>Wt</th><th>Hold</th><th>Reason</th><th>Gross %</th><th>Net P&amp;L</th><th>Status</th>
        </tr></thead><tbody>` + trades.map((t) => `
          <tr>
            <td>${esc(t.entry_kst)}</td><td>${esc(t.exit_kst)}</td><td><b>${esc(t.symbol)}</b></td>
            <td><span class="${badgeClass(t.side)}">${esc(t.side)}</span></td>
            <td>${fmtPx(t.entry_price)}</td><td>${fmtPx(t.exit_price)}</td>
            <td>${t.weight > 0 ? "+" : ""}${Number(t.weight).toFixed(2)}×</td>
            <td>${t.hold_hours}h</td><td>${esc(t.exit_reason)}</td>
            <td class="${t.gross_return_pct >= 0 ? "bgb-pos" : "bgb-neg"}">${fmtPct(t.gross_return_pct)}</td>
            <td class="${t.net_pnl_usd >= 0 ? "bgb-pos" : "bgb-neg"}">${t.net_pnl_usd >= 0 ? "+" : ""}${fmtUsd(t.net_pnl_usd)}</td>
            <td><span class="${badgeClass(t.status === "OPEN" ? "WAIT" : "OFF")}">${esc(t.status)}</span></td>
          </tr>
        `).join("") + `</tbody></table>`;
      } else if (this.activeSubTab === "positions") {
        if (meta) meta.textContent = "Live open Binance Futures positions (all symbols on account).";
        if (!exPos.length) {
          body.innerHTML = `<p style="padding:12px;color:#64748b;font-size:12px;">${st?.account?.authenticated ? "No open Binance Futures positions." : "Account telemetry unavailable."}</p>`;
          return;
        }
        const botPos = st?.positions || {};
        body.innerHTML = `<table class="bgb-tbl"><thead><tr>
          <th>Symbol</th><th>Side</th><th>Qty</th><th>Entry</th><th>Mark</th><th>Notional</th><th>Lev</th><th>uPnL</th><th>Owner</th>
        </tr></thead><tbody>` + exPos.map((p) => {
          const owned = Boolean(botPos[p.symbol]);
          return `
            <tr>
              <td><b>${esc(p.symbol)}</b></td><td><span class="${badgeClass(p.side)}">${esc(p.side)}</span></td>
              <td>${Number(p.size).toPrecision(5)}</td><td>${fmtPx(p.entry_price)}</td><td>${fmtPx(p.mark_price)}</td>
              <td>${fmtUsd(p.notional)}</td><td>${p.leverage}×</td>
              <td class="${p.unrealized_pnl >= 0 ? "bgb-pos" : "bgb-neg"}">${p.unrealized_pnl >= 0 ? "+" : ""}${fmtUsd(p.unrealized_pnl)}</td>
              <td><span class="${badgeClass(owned ? "PASS" : "OFF")}">${owned ? "BURST GB" : "OTHER"}</span></td>
            </tr>
          `;
        }).join("") + `</tbody></table>`;
      } else {
        if (meta) meta.textContent = "Persisted daemon events (newest first).";
        if (!logs.length) {
          body.innerHTML = `<p style="padding:12px;color:#64748b;font-size:12px;">No events logged yet.</p>`;
          return;
        }
        body.innerHTML = `<table class="bgb-tbl"><thead><tr>
          <th>Time (KST)</th><th>Level</th><th>Symbol</th><th>Message</th>
        </tr></thead><tbody>` + logs.map((ev) => `
          <tr>
            <td>${esc(ev.time_kst)}</td>
            <td><span class="${badgeClass(ev.level === "error" ? "SHORT" : ev.level === "warn" ? "WAIT" : ev.level === "trade" ? "PASS" : "OFF")}">${esc(ev.level)}</span></td>
            <td>${esc(ev.symbol || "—")}</td>
            <td style="white-space:normal;">${esc(ev.message)}</td>
          </tr>
        `).join("") + `</tbody></table>`;
      }
    }
  }

  return new BurstGbTab();
});
