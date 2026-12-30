/* Hyperion Burst. HistGB, Hold and Confirmed turns share one live executor.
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
  const HIST = "sz_r48_gb_percoin_cv", HOLD = "release_hold_pool";
  const TURNS = "hold_frequency_retrace_one";
  const sixCoin = id => id === HOLD || id === TURNS;
  const markets = (id) => sixCoin(id) ? [...SYMBOLS.slice(0,3), "XRPUSDT", ...SYMBOLS.slice(3)] : SYMBOLS;
  const strategyName = (id) => id === TURNS ? "Confirmed turns · shared" : id === HOLD ? "Hold · All idle hours" : "Burst HistGB";
  const holdRules = [
    ["pressure", "Flow tilt", [["flow_pct", "%"]]],
    ["inventory", "Opposing inventory trim", [["trim_pct", "%"]]],
    ["counter", "Countertrend adjustment", [["counter_pct", "%"],["slow_hours","h"],["smooth_hours","h avg"]]],
    ["channel", "Keep matching side", [["channel_hours","h channel"]]],
    ["learned", "Keep if value exceeds", [["hold_min_bp","bp"],["hold_hours","h"],["damage_pct","% penalty"]]]
  ];
  const holdSize = [["active_pct","% base"],["xrp_pct","% XRP"],["budget","× budget"],["tolerance_pct","% tolerance"]];
  const turnRules = [
    ["breakout", "Primary breakout · priority", [["breakout_pct", "% of target"]]],
    ["quiet", "Quiet reversal · fade 1h", []],
    ["quiet_move", "Quiet · absolute 1h move >", [["quiet_min", "× RMS"]]],
    ["quiet_volume", "Quiet · hourly volume <", [["quiet_max_volume", "× mean"]]],
    ["turn_confirm", "Quiet · turn back", [["turn_bars", "× 5m"]]],
    ["pullback", "Pullback · prior net breadth ≥", [["pullback_peers", "peers"]]],
    ["pullback_move", "Pullback · 1h against peers", []],
    ["pullback_confirm", "Pullback · turn with peers", [["pullback_bars", "× 5m"]]],
    ["reversal", "Fade 4h on opposite 1h", []],
    ["reversal_move", "Fade · absolute 4h move >", [["reversal_min", "× 2 RMS"]]],
    ["reversal_volume", "Fade · hourly volume >", [["reversal_min_volume", "× mean"]]],
    ["reversal_trend", "Fade · agree with trend", [["trend_hours", "h"]]],
    ["turn_tp", "End turn · favorable move", [["turn_tp_pct", "%"]]],
    ["turn_sl", "End turn · adverse move", [["turn_sl_pct", "%"]]],
    ["turn_timeout", "End turn · timeout", [["turn_timeout_hours", "h"]]],
    ["long_vote", "Longer horizon · keep above", [["long_vote_min_bp", "bp"], ["long_vote_hours", "h"]]],
    ["price_vote", "Keep · squared price moves", [["price_vote_bars", "× 5m"]]]
  ];
  const turnSize = [["turn_pct", "% equity / calls"], ["rms_hours", "h RMS"], ["rms_floor_pct", "% RMS floor"], ["volume_hours", "h volume mean"]];
  const rulesFor = id => id === TURNS ? [...holdRules, ...turnRules] : holdRules;
  const sizingFor = id => id === TURNS ? [...holdSize, ...turnSize] : holdSize;
  const holdInputs = (fields,cfg) => fields.map(([k,unit]) =>
    `<label><input id="bgbThr_${k}" class="bgb-num" type="number" step="any" value="${Number(cfg[k])}" /> ${unit}</label>`).join(" ");
  const STATUS_POLL_MS = 60000;
  const ACCOUNT_POLL_MS = 6000;
  // Match the execution service's maximum age for an authenticated snapshot.
  const ACCOUNT_TTL_MS = 15000;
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

  async function apiGet(path, timeoutMs = API_TIMEOUT_MS, ctrl = typeof AbortController !== "undefined" ? new AbortController() : null) {
    const timer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
    try {
      const resp = await fetch(`${getApiPrefix()}${path}`, { signal: ctrl?.signal, cache: "no-store" });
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
      #tabContentBurstGb .bgb-replay-card { background:#0a111d; border:1px solid #18273a; border-radius:12px; padding:12px 14px; color:#d8e4f2; }
      #tabContentBurstGb .bgb-replay-card .bgb-rc-top { display:flex; align-items:center; justify-content:space-between; gap:10px; flex-wrap:wrap; margin-bottom:6px; }
      #tabContentBurstGb .bgb-replay-card .bgb-rc-title { font-size:14px; font-weight:700; color:#eef5ff; display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
      #tabContentBurstGb .bgb-replay-card label { color:#9db4ce; font-size:11.5px; font-weight:500; }
      #tabContentBurstGb .bgb-replay-card .bgb-rc-toggles { display:flex; align-items:center; gap:12px; flex-wrap:wrap; }
      #tabContentBurstGb .bgb-replay-card .bgb-rc-btn { width:auto; padding:3px 9px; border-radius:6px; border:1px solid #243850; background:#101c2d; color:#cbd8e8; font-size:11px; font-weight:600; cursor:pointer; }
      #tabContentBurstGb .bgb-replay-card .bgb-rc-btn:hover { background:#182a42; }
      #tabContentBurstGb .bgb-replay-card .bgb-rc-btn.active { background:#1d4f82; border-color:#3b82f6; color:#eef6ff; }
      #tabContentBurstGb .bgb-replay-card .bgb-rc-num { width:52px; padding:3px 5px; border:1px solid #243850; border-radius:5px; background:#0d1726; color:#eef5ff; font-size:11px; }
      #tabContentBurstGb #bgbExpCanvas { width:100%; height:560px; display:block; cursor:crosshair; }
      #tabContentBurstGb #bgbExpTip { margin-top:6px; padding:6px 10px; border-radius:7px; background:#0f1a2b; border:1px solid #1b2d44; font-size:11.5px; color:#b9cbe0; min-height:20px; line-height:1.4; }
      #tabContentBurstGb #bgbExpTip .g { color:#4cdeac; }
      #tabContentBurstGb #bgbExpTip .r { color:#ff8291; }
      #tabContentBurstGb #bgbExpTip .b { color:#6fcffe; }
      #tabContentBurstGb #bgbExpTip .a { color:#f5b041; }
      #tabContentBurstGb .bgb-rc-sum { margin-top:8px; font-size:11.5px; color:#9bb2cc; line-height:1.45; }
      #tabContentBurstGb .bgb-rc-sum b { color:#e6f0fb; }
      #tabContentBurstGb .bgb-rc-sum code { background:#142236; color:#93c5fd; padding:1px 5px; border-radius:4px; }
      #tabContentBurstGb .bgb-subtabs { display:flex; gap:6px; flex-wrap:wrap; }
      #tabContentBurstGb .bgb-toast { font-size:12px; font-weight:600; color:#0f766e; }
      #tabContentBurstGb .bgb-toast.err { color:#dc2626; }
    `;
    document.head.appendChild(st);
  }

  // Exact replay.html canvas colors & dynamic cursor-anchored grid helpers
  const C_GREEN = "#4cdeac", C_RED = "#ff8291", C_BLUE = "#6fcffe", C_AMBER = "#f5b041";

  function niceTicks(lo, hi, target = 5) {
    const sp = hi - lo; if (!(sp > 0) || !isFinite(sp)) return [];
    const raw = sp / Math.max(1, target), p10 = Math.pow(10, Math.floor(Math.log10(raw))), n = raw / p10;
    const step = (n < 1.5 ? 1 : n < 3 ? 2 : n < 4 ? 2.5 : n < 7.5 ? 5 : 10) * p10;
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) if (v >= lo && v <= hi) out.push(v);
    return out;
  }
  function niceTimeTicks(tL, tR, pW) {
    const sp = tR - tL, target = Math.max(3, Math.min(9, Math.floor(pW / 120)));
    const steps = [3600, 7200, 10800, 21600, 43200, 86400, 172800, 259200, 432000, 604800, 1209600];
    let step = steps[steps.length - 1];
    for (const st of steps) { if (sp / st <= target) { step = st; break; } }
    const kstOff = 9 * 3600;
    const first = Math.ceil((tL + kstOff) / step) * step - kstOff;
    const out = [];
    for (let tm = first; tm <= tR; tm += step) out.push(tm);
    return { ticks: out, step };
  }
  function fmtRelTime(ds) {
    const a = Math.abs(ds), s = ds > 0 ? "+" : ds < 0 ? "-" : "";
    if (a < 1800) return "0";
    if (a < 3600) return `${s}${Math.round(a / 60)}m`;
    if (a < 48 * 3600) return `${s}${Math.round(a / 3600)}h`;
    const d = a / 86400;
    if (d < 10 && Math.abs(d - Math.round(d)) > 0.15) return `${s}${d.toFixed(1)}d`;
    return `${s}${Math.round(d)}d`;
  }
  function fmtRelPct(v, ref) {
    if (!(ref > 0) || !isFinite(ref)) return "";
    const p = (v / ref - 1) * 100;
    if (Math.abs(p) < 0.05) return "0.0%";
    return (p > 0 ? "+" : "") + (Math.abs(p) < 1 ? p.toFixed(2) : p.toFixed(1)) + "%";
  }
  function niceRelPctTicks(lo, hi, ref, target = 7) {
    if (!(ref > 0) || !isFinite(ref)) return [];
    const pLo = (lo / ref - 1) * 100, pHi = (hi / ref - 1) * 100, sp = pHi - pLo;
    if (!(sp > 0)) return [];
    const steps = [0.25, 0.5, 1, 2, 2.5, 5, 10, 15, 20, 25, 50, 100];
    let step = steps[steps.length - 1];
    for (const st of steps) { if (sp / st <= target) { step = st; break; } }
    const out = [];
    for (let k = Math.ceil(pLo / step); k <= Math.floor(pHi / step); k++) {
      if (k === 0) continue;
      const p = k * step, v = ref * (1 + p / 100);
      if (v >= lo && v <= hi) out.push({ v, p });
    }
    return out;
  }
  function niceRelTimeTicks(tL, tR, curS, pW) {
    const sp = tR - tL, target = Math.max(4, Math.min(10, Math.floor(pW / 105)));
    const steps = [3600, 7200, 10800, 21600, 43200, 86400, 172800, 259200, 432000, 604800, 1209600];
    let step = steps[steps.length - 1];
    for (const st of steps) { if (sp / st <= target) { step = st; break; } }
    const out = [];
    for (let k = Math.ceil((tL - curS) / step); k <= Math.floor((tR - curS) / step); k++) {
      if (k === 0) continue;
      const tm = curS + k * step;
      if (tm >= tL && tm <= tR) out.push({ tm, ds: k * step });
    }
    return { ticks: out, step };
  }
  function fmtStepPct(p) {
    const a = Math.abs(p), d = Math.abs(a - Math.round(a)) < 1e-6 ? 0 : (a < 1 ? 2 : 1);
    return (p > 0 ? "+" : "") + p.toFixed(d) + "%";
  }
  function drawPill(ctx, x, y, txt, bg, fg, align = "left") {
    const padX = 5, h = 15, w = ctx.measureText(txt).width + padX * 2;
    const rx = align === "center" ? x - w / 2 : align === "right" ? x - w : x;
    const ry = y - h / 2;
    ctx.fillStyle = bg;
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(rx, ry, w, h, 3); else ctx.rect(rx, ry, w, h);
    ctx.fill();
    ctx.fillStyle = fg; ctx.textAlign = "left"; ctx.textBaseline = "middle";
    ctx.fillText(txt, rx + padX, y + 0.5);
    return { x0: rx, x1: rx + w, y0: ry, y1: ry + h };
  }
  function computeZigZag(bars, pct = 0.02) {
    const n = bars.length;
    if (n < 2) return { legs: [], odir: new Int8Array(n) };
    let pivI = 0, pivP = bars[0].close, dir = 0, extI = 0, extP = pivP;
    const legs = [];
    for (let i = 1; i < n; i++) {
      const p = bars[i].close;
      if (dir === 0) {
        if (p >= pivP * (1 + pct)) { dir = 1; extI = i; extP = p; }
        else if (p <= pivP * (1 - pct)) { dir = -1; extI = i; extP = p; }
      } else if (dir === 1) {
        if (p > extP) { extI = i; extP = p; }
        else if (p <= extP * (1 - pct)) {
          legs.push([1, pivI, extI, pivP, extP]);
          pivI = extI; pivP = extP; dir = -1; extI = i; extP = p;
        }
      } else {
        if (p < extP) { extI = i; extP = p; }
        else if (p >= extP * (1 + pct)) {
          legs.push([-1, pivI, extI, pivP, extP]);
          pivI = extI; pivP = extP; dir = 1; extI = i; extP = p;
        }
      }
    }
    if (dir !== 0 && extI > pivI) legs.push([dir, pivI, extI, pivP, extP]);
    const odir = new Int8Array(n);
    for (const [d, a, b] of legs) { for (let i = a; i <= b; i++) odir[i] = d; }
    return { legs, odir };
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
      this.errors = { status: null, replay: null, account: null };
      this._onVisibility = () => {
        if (document.hidden) return this._stopAccountPoll();
        if (!this.active) return;
        this._renderAccountUpdate();
        this.loadAccount();
        if (!this.statusPayload || Date.now() - this._statusClock >= STATUS_POLL_MS) this.loadStatus();
      };
      this.loadingStatus = false;
      this.loadingReplay = false;
      this.busyAction = false;
      this._pollTimer = null;
      this._resizeObserver = null;
      this._canvasBound = false;
      this._showTri = true;
      this._showMA = true;
      this._showZZ = true;
      this._tL = null;
      this._tR = null;
      this._hoverIdx = -1;
      this._hoverLeg = -1;
      this._my = -1;
      this._geom = null;
      this._drag = null;
      this._zzCache = {};
      this._replayRetries = 0;
      this._replayRetryTimer = null;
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
      pill.textContent = enabled == null ? "—" : enabled ? "LIVE" : "OFF";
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
                <span id="bgbActiveTitle">Burst · Binance Futures</span>
                <span id="bgbStateBadge" class="bgb-badge bgb-off">CHECKING</span>
                <span id="bgbModelBadge" class="bgb-badge bgb-off">Model: —</span>
              </h2>
              <p class="bgb-sub" id="bgbLegacy">
                Strategy <code>sz_r48_gb_percoin_cv</code> · Binance Futures · <b>BTC, ETH, SOL, BNB, DOGE</b> (XRP excluded from trading; used only for cross-coin breadth).
                Enters on completed 1h bursts sized by 1-per-coin HistGB trees; exits at take-profit or max hold.
              </p>
            </div>
            <div class="bgb-actions">
              <span id="bgbToast" class="bgb-toast"></span>
              <button id="bgbBtnRefresh" class="bgb-btn" type="button">↻ Refresh</button>
              <button id="bgbBtnReconcile" class="bgb-btn" type="button">Reconcile</button>
              <button id="bgbBtnToggle" class="bgb-btn bgb-btn-arm" type="button" disabled>Checking status</button>
              <button id="bgbBtnFlatten" class="bgb-btn bgb-btn-danger" type="button">Flatten All</button>
            </div>
          </div>
          <div id="bgbTimeBanner" class="bgb-banner">
            <span>Loading latest completed 1h candle…</span>
          </div>
          <div class="bgb-banner" style="gap:12px;align-items:center">
            <label>Replay strategy <select id="bgbStrategy" class="bgb-sel" disabled>
              <option value="" disabled hidden>Checking strategy…</option>
              <option value="sz_r48_gb_percoin_cv">Burst HistGB · 5 coins</option>
              <option value="release_hold_pool">Hold · All idle hours · 6 coins</option>
              <option value="hold_frequency_retrace_one">Confirmed turns · shared · 6 coins</option>
            </select></label>
            <span id="bgbPreviewNote" style="flex:1;min-width:180px">Loading live strategy…</span>
            <a id="bgbArchive" hidden style="color:#1763ba;font-weight:600">Yearly backtest →</a>
            <button id="bgbReplace" type="button" class="bgb-btn bgb-btn-primary" hidden>Replace live strategy</button>
          </div>
          <div id="bgbHoldInfo" class="bgb-banner" style="display:none">
            <span><b>Hold · All idle hours</b> · BTC, ETH, SOL, BNB, DOGE and XRP. Hourly breakout signals, trees and neural nets for sizing, an inventory forecast and a weekly regression for exits. XRP uses tree sizing only. The channel can reverse a small target. Idle rules can keep existing units after the breakout ends. Only active breakouts can add exposure. Execution starts five minutes later. The adjusted direction can differ from the entry arrow.</span>
          </div>
          <div id="bgbTurnsInfo" class="bgb-banner" style="display:none">
            <span><b>Confirmed turns · shared</b> · Six coins, long and short. Breakouts use supervised trees, neural sizing except on XRP, and inventory adjustment. No RL.
            On other hourly closes, quiet reversals, basket pullbacks and high-volume reversals vote. Opposites cancel.
            Turn size divides by that hour’s signal count (minimum one), recalculated hourly within spare capacity.
            Primary requests and uninterrupted holds take priority. A matching channel or a majority of enabled ridge and price votes can retain existing breakout units.
            Turn exits use the signal price and completed 5m closes, with a 5m execution delay. No exchange stop. Orders and fills can differ from arrows.</span>
          </div>
          <div id="bgbCvInfo" class="bgb-banner warn">
            <span><b>Model disclosure:</b> 5-yr CV study scored <b>+221.8%/yr</b>, worst drop <b>-38.2%</b>, Calmar <b>5.81</b>, peak <b>3.32×</b> (2022–2025 folds saw later years in training; 2026 was forward-in-time). Live bars (≥ 2026-12-16 UTC) use <code>live_2027</code> (trained 2022–2026); earlier replay bars use <code>fold_2026</code> (trained 2022–2025 only) for zero leakage. Aggressive default: <b>1.0× scale / 4.5× gross cap</b>.</span>
          </div>
        </section>

        <section id="bgbAccountStrip" class="bgb-kpis"></section>

        <section class="panel tableBoundPanel">
          <div class="tableHead compact">
            <strong><span id="bgbScanTitle">Live scanner</span> · Select a market to inspect conditions and chart</strong>
            <span id="bgbScanMeta" style="font-size:11px;color:#64748b;">—</span>
          </div>
          <div class="tableWrap">
            <table class="bgb-tbl">
              <thead>
                <tr>
                  <th>Coin</th><th>Last Close</th><th>4h Z</th><th>4h Vol</th><th>Room 1h</th>
                  <th>4h OFI</th><th>Model P(real)</th><th>ML Mult</th><th>Kelly</th>
                  <th>Target Wt</th><th>Signal</th><th>Live Pos</th>
                </tr>
              </thead>
              <tbody id="bgbScannerBody"><tr><td colspan="12" style="color:#64748b;">Loading scanner…</td></tr></tbody>
            </table>
          </div>
        </section>

        <section class="bgb-replay-card">
          <div class="bgb-rc-top">
            <div class="bgb-rc-title">
              <span id="bgbChartTitle">ETHUSDT · 1h Completed Candles</span>
              <span id="bgbChartCounts" class="bgb-badge bgb-off">0 entry signals · 0 simulated fills</span>
              <span id="bgbChartStatus" style="font-size:11px;color:#8fa6c2;font-weight:400;"></span>
            </div>
            <div class="bgb-rc-toggles">
              <label><input type="checkbox" id="bgbChkTri" checked /> PnL triangles</label>
              <label><input type="checkbox" id="bgbChkMA" checked /> MAs (12/48/7d/16d/32d)</label>
              <label><input type="checkbox" id="bgbChkZZ" checked /> ZigZag(2%) oracle</label>
              <span style="color:#334155;">|</span>
              <button class="bgb-rc-btn bgb-zoom" data-z="72" type="button">3d</button>
              <button class="bgb-rc-btn bgb-zoom" data-z="168" type="button">7d</button>
              <button class="bgb-rc-btn bgb-zoom" data-z="336" type="button">14d</button>
              <button class="bgb-rc-btn bgb-zoom active" data-z="0" type="button">Full</button>
            </div>
          </div>
          <div id="bgbFormingNote" style="font-size:11px;color:#8fa6c2;margin-bottom:4px;"></div>
          <canvas id="bgbExpCanvas"></canvas>
          <div id="bgbExpTip">Hover chart for cursor-anchored % &amp; Δt gridlines and before/after-fee leg breakdown · drag to pan · scroll to zoom · double-click to reset.</div>
          <div style="font-size:10.5px;color:#7f97b4;margin-top:4px;display:flex;gap:12px;flex-wrap:wrap;">
            <span><b style="color:#4cdeac;">▷</b> / <b style="color:#ff8291;">▷</b> Paper entry (faint = skipped signal)</span>
            <span><b style="color:#4cdeac;">◁</b> / <b style="color:#ff8291;">◁</b> Paper exit (win / loss)</span>
            <span><b style="color:#4cdeac;">▶</b> / <b style="color:#ff8291;">▶</b> Live entry · <b style="color:#4cdeac;">◀</b> / <b style="color:#ff8291;">◀</b> Live exit (filled)</span>
          </div>
          <div id="bgbReplayBar" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:8px;font-size:11.5px;color:#9db4ce;">
            <span>Fetch replay window:</span>
            <button class="bgb-rc-btn bgb-days" data-days="7" type="button">7d</button>
            <button class="bgb-rc-btn bgb-days" data-days="14" type="button">14d</button>
            <button class="bgb-rc-btn bgb-days" data-days="30" type="button">30d</button>
            <label style="margin-left:6px;">Fee bp/side <input id="bgbReplayFee" class="bgb-rc-num" type="number" step="0.5" min="0" max="50" value="5" /></label>
            <button id="bgbBtnReplay" class="bgb-btn bgb-btn-primary" type="button" style="padding:4px 10px;font-size:11.5px;">Run Paper Replay</button>
          </div>
          <div id="bgbReplaySummary" class="bgb-rc-sum"></div>
        </section>

        <div class="bgb-grid2">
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
            <div class="bgb-coins" id="bgbHoldSize"></div>
            <div class="bgb-cond-row bgb-cond-hdr">
              <span>On</span><span>Condition</span><span>Threshold</span><span>Measured</span><span>LIVE</span><span>PAPER</span>
            </div>
            <div id="bgbCondRows"></div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;">
              <button id="bgbBtnSaveCfg" class="bgb-btn bgb-btn-primary" type="button">Save Live Config</button>
              <button id="bgbBtnResetCfg" class="bgb-btn" type="button">Reset Defaults</button>
            </div>
            <p style="font-size:10.5px;color:#64748b;margin:6px 0 0;">
              Run Paper Replay to test edits. Live changes require unlock. To edit active Hold or Confirmed turns settings, pause and reconcile to flat first.
            </p>
          </section>

          <section class="panel">
            <strong style="font-size:13px;color:#0f172a;">Execution Safeguards (Always Active · Live-Only)</strong>
            <p style="font-size:10.5px;color:#64748b;margin:4px 0 8px;">Non-optional account &amp; exchange checks (no fake switches). Replay cannot model live order-book spread, lot rounding, or margin timing.</p>
            <div id="bgbSafeguards"></div>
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
        this.loadAccount();
        this.loadStatus(true);
        if (!this.replayPayload || this.errors.replay) this.loadReplay();
      });
      byId("bgbBtnReplay")?.addEventListener("click", () => {
        this._readDraftFromDom();
        this.replayFeeBps = Math.max(0, Math.min(50, Number(byId("bgbReplayFee")?.value ?? 5)));
        this.loadReplay();
      });
      byId("bgbBtnSaveCfg")?.addEventListener("click", () => this._saveConfig());
      byId("bgbBtnResetCfg")?.addEventListener("click", () => {
        const def = this.statusPayload?.defaults?.[this.preview] || this.statusPayload?.default_config;
        if (def) {
          this.replayFeeBps = def.fee_bps;
          byId("bgbReplayFee").value = this.replayFeeBps;
          this.draftConfig = {...def, strategy_id:this.preview};
          this.renderConditions();
          this._setToast("Draft reset. Run Paper Replay to check the defaults.");
        }
      });
      byId("bgbStrategy").addEventListener("change", () => {
        const key = byId("bgbStrategy").value, st = this.statusPayload;
        if (!st?.defaults?.[key]) return;
        this.draftConfig = {...(key===st.strategy_id ? st.config : st.saved_configs?.[key] || st.defaults[key]), strategy_id:key};
        this.replayFeeBps = this.draftConfig.fee_bps;
        byId("bgbReplayFee").value = this.replayFeeBps;
        if (!markets(key).includes(this.selectedSymbol)) this.selectedSymbol = "ETHUSDT";
        this._tL = this._tR = this.replayPayload = null;
        this._zzCache = {};
        this.errors.replay = null;
        this.renderAll();
        this.loadReplay();
      });
      byId("bgbReplace").addEventListener("click", () => this._replace());
      byId("bgbBtnToggle")?.addEventListener("click", () => this._toggleBot());
      byId("bgbBtnReconcile")?.addEventListener("click", () => this._reconcileBot());
      byId("bgbBtnFlatten")?.addEventListener("click", () => this._flattenBot());

      byId("bgbChkTri")?.addEventListener("change", (e) => { this._showTri = Boolean(e.target.checked); this._drawReplayCanvas(); });
      byId("bgbChkMA")?.addEventListener("change", (e) => { this._showMA = Boolean(e.target.checked); this._drawReplayCanvas(); });
      byId("bgbChkZZ")?.addEventListener("change", (e) => { this._showZZ = Boolean(e.target.checked); this._drawReplayCanvas(); });
      document.querySelectorAll("#tabContentBurstGb .bgb-zoom").forEach((btn) => {
        btn.addEventListener("click", () => {
          document.querySelectorAll("#tabContentBurstGb .bgb-zoom").forEach((b) => b.classList.toggle("active", b === btn));
          const hours = Number(btn.dataset.z || 0);
          const bars = this.replayPayload?.chart_bars?.[this.selectedSymbol] || [];
          if (!bars.length) return;
          const tEnd = bars[bars.length - 1].time + 3600;
          const tStart = bars[0].time;
          this._tR = tEnd;
          this._tL = hours > 0 ? Math.max(tStart, tEnd - hours * 3600) : tStart;
          this._drawReplayCanvas();
        });
      });
      document.querySelectorAll("#tabContentBurstGb .bgb-days").forEach((btn) => {
        btn.addEventListener("click", () => {
          this.replayDays = Number(btn.dataset.days || 7);
          this._highlightDayBtns();
          this._readDraftFromDom();
          this._tL = null; this._tR = null;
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
      document.getElementById("tabContentBurstGb").addEventListener("change", (e) => {
        if (e.target.closest(".bgb-grid2") || e.target.id === "bgbReplayFee") {
          this._readDraftFromDom();
          if (this.preview === TURNS) this.renderConditions();
        }
      });
      this._highlightDayBtns();
    }

    _highlightDayBtns() {
      document.querySelectorAll("#tabContentBurstGb .bgb-days").forEach((btn) => {
        const active = Number(btn.dataset.days) === this.replayDays;
        btn.classList.toggle("active", active);
      });
    }

    onTabActivated() {
      this.active = true;
      this.mount();
      this._initChartsIfNeeded();
      this.renderAll();
      document.addEventListener("visibilitychange", this._onVisibility);
      this.loadAccount();
      this.loadStatus(false);
      if (!this.replayPayload) this.loadReplay();
      if (!this._pollTimer) {
        this._pollTimer = setInterval(() => {
          if (this.active && !document.hidden) this.loadStatus(false);
        }, STATUS_POLL_MS);
      }
      this._resizeCharts();
      this._notifyLoading();
    }

    onTabDeactivated() {
      this.active = false;
      document.removeEventListener("visibilitychange", this._onVisibility);
      this._stopAccountPoll();
      clearTimeout(this._accountExpiry);
      if (this._pollTimer) {
        clearInterval(this._pollTimer);
        this._pollTimer = null;
      }
      if (this._replayRetryTimer) {
        clearTimeout(this._replayRetryTimer);
        this._replayRetryTimer = null;
      }
    }

    primeAccount() {
      if (document.hidden || this._primedRead || this._accountRequest) return;
      const request = new AbortController();
      // The direct dashboard can start this before the rest of the terminal
      // has loaded. Keep the initial clock and deadline when the tab mounts.
      this._primedRead = {
        startedAt: Date.now(), request,
        result: apiGet("/api/burst-gb/account", ACCOUNT_TTL_MS, request)
          .catch(err => ({success:false, error:String(err?.message || err)}))
      };
    }

    _stopAccountPoll() {
      clearTimeout(this._accountTimer);
      this._primedRead?.request.abort();
      this._primedRead = null;
      this._accountRequest?.abort();
      this._accountRequest = null;
    }

    async loadAccount() {
      if (!this.active || document.hidden || this._accountRequest) return;
      clearTimeout(this._accountTimer);
      this.primeAccount();
      const {request, startedAt, result} = this._primedRead;
      this._primedRead = null;
      this._accountRequest = request;
      const previous = this.accountSnapshot;
      try {
        const data = await result;
        if (this._accountRequest !== request) return;
        if (data?.success !== true || !data.account || !Number.isFinite(data.server_time_ms)) {
          throw new Error(data?.error || "Account refresh failed");
        }
        const a = data.account;
        if (a.authenticated && (!Array.isArray(a.positions) ||
            ![a.timestamp_ms, a.equity_usd, a.wallet_balance_usd, a.available_margin_usd, a.unrealized_pnl_usd]
              .every(Number.isFinite))) throw new Error("Incomplete Binance account response");
        if (this._newerAccount(data)) {
          this._accountUpdate = data;
          this._accountClock = this._responseClock(data, startedAt);
          this.errors.account = null;
          if (this.statusPayload && !this._matchesStatus()) this.loadStatus();
        }
      } catch (err) {
        // A failed older request must not invalidate a newer scanner read.
        if (this._accountRequest === request && previous === this.accountSnapshot) {
          this.errors.account = String(err?.message || err);
        }
      } finally {
        if (this._accountRequest === request) {
          this._accountRequest = null;
          const now = Date.now();
          const delay = this._verifiedAccount()
            ? Math.max(2000, Math.min(startedAt + ACCOUNT_POLL_MS, this._accountDeadline() - ACCOUNT_POLL_MS) - now)
            : 3000;
          this._accountTimer = setTimeout(() => this.loadAccount(), delay);
          this._renderAccountUpdate();
          this._notifyLoading();
        }
      }
    }

    _renderAccountUpdate() {
      if (!this.mounted) return;
      this.renderHeaderAndAccount();
      this.renderScanner();
      this.renderSafeguards();
      if (this.activeSubTab === "positions") this.renderSubTable();
      else this._renderPositionCount();
    }

    async loadStatus(refresh = false) {
      if (this.loadingStatus) return;
      this.loadingStatus = true;
      const startedAt = Date.now();
      try {
        const data = await apiGet(`/api/burst-gb/status${refresh ? "?refresh=true" : ""}`, 75000);
        if (!data || data.success !== true) throw new Error(data?.error || "Status request failed");
        this.errors.status = null;
        this.statusPayload = data;
        this._setResponseClock(startedAt);
        if (!this.draftConfig?.strategy_id && data.config) {
          this.draftConfig = {...data.config, strategy_id:data.strategy_id};
        }
        this._updateNavPill(Boolean(data.enabled));
        const latest = sixCoin(this.preview) ? data.hold_bar_s : data.last_completed_bar_s;
        if (latest && !this.loadingReplay && (this.replayPayload?.summary?.end_time_s < latest ||
            (this.errors.replay && !this.replayPayload))) this.loadReplay();
      } catch (err) {
        this.errors.status = String(err?.message || err);
        this._updateNavPill(null);
      } finally {
        this.loadingStatus = false;
        this.renderAll();
        this._notifyLoading();
      }
    }

    async loadReplay(isAutoRetry = false) {
      if (this.loadingReplay) { this.replayQueued = true; return; }
      if (!isAutoRetry) {
        this._replayRetries = 0;
        if (this._replayRetryTimer) { clearTimeout(this._replayRetryTimer); this._replayRetryTimer = null; }
      }
      this.loadingReplay = true;
      this.errors.replay = null;
      if (this.preview === TURNS) {
        this.replayFeeBps = this.draftConfig?.fee_bps ?? this.replayFeeBps;
        this.renderConditions();
      }
      const sumEl = document.getElementById("bgbReplaySummary");
      if (sumEl) sumEl.textContent = `Running ${this.replayDays}d causal paper replay (fetching 5m + 1h bars across 6 coins)…`;
      if (!this.replayPayload) this._drawCanvasNotice(`Loading ${this.replayDays}d causal replay…`);
      try {
        const qs = new URLSearchParams({ days: String(this.replayDays), fee_bps: String(this.replayFeeBps) });
        if (this.draftConfig) qs.set("config", JSON.stringify(this.draftConfig));
        const data = await apiGet(`/api/burst-gb/replay?${qs.toString()}`, 75000);
        if (!data || data.success !== true) throw new Error(data?.error || "Replay failed");
        if (this.draftConfig && data.strategy_id !== this.preview) { this.replayQueued = true; return; }
        this.replayPayload = data;
        this._replayRetries = 0;
      } catch (err) {
        this.errors.replay = String(err?.message || err);
        // Keep last good replay visible (design-guide refresh invariant); only auto-retry when chart is still empty
        if (!this.replayPayload && this.active && this._replayRetries < 2) {
          this._replayRetries += 1;
          const delayMs = this._replayRetries * 4000;
          this._replayRetryTimer = setTimeout(() => {
            this._replayRetryTimer = null;
            if (this.active && !this.replayPayload) this.loadReplay(true);
          }, delayMs);
        }
      } finally {
        this.loadingReplay = false;
        if (this.replayQueued) { this.replayQueued = false; this.loadReplay(); return; }
        this.renderScanner();
        this.renderReplayAndChart();
        this.renderConditions();
        this.renderSubTable();
        this._notifyLoading();
      }
    }

    _drawCanvasNotice(msg) {
      const cv = typeof document !== "undefined" ? document.getElementById("bgbExpCanvas") : null;
      if (!cv) return;
      const rect = cv.getBoundingClientRect();
      if (!rect.width) return;
      const dpr = window.devicePixelRatio || 1;
      cv.width = Math.round(rect.width * dpr);
      cv.height = Math.round(rect.height * dpr);
      const ctx = cv.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = "#0a111d";
      ctx.fillRect(0, 0, rect.width, rect.height);
      ctx.font = "13px system-ui";
      ctx.fillStyle = "#9bb2cc";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(msg, rect.width / 2, rect.height / 2);
    }

    _readDraftFromDom() {
      // During initial load, a window change must still use the server's active strategy.
      if (!this.draftConfig && !this.statusPayload?.config) return null;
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
      markets(this.preview).forEach((sym) => {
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
      cfg.ml_mult_min = num("bgbThr_ml_mult_min", cfg.ml_mult_min);
      cfg.ml_mult_max = num("bgbThr_ml_mult_max", cfg.ml_mult_max);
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
      if (sixCoin(this.preview)) {
        for (const [key] of rulesFor(this.preview)) cfg["use_"+key] = checked("bgbUse_"+key,cfg["use_"+key]);
        for (const [key] of [...sizingFor(this.preview),...rulesFor(this.preview).flatMap(rule => rule[2])]) cfg[key] = num("bgbThr_"+key,cfg[key]);
      }
      this.draftConfig = cfg;
      return cfg;
    }

    get preview() {
      return this.draftConfig?.strategy_id || this.statusPayload?.strategy_id || HIST;
    }

    get statusPayload() { return this._statusPayload; }
    set statusPayload(value) {
      if (!value || this._newerAccount(value)) {
        this._accountUpdate = null;
        if (this.errors) this.errors.account = null;
      } else if (!this._accountUpdate) {
        this._accountUpdate = this._statusPayload;
        this._accountClock = this._statusClock;
      }
      this._statusPayload = value;
      this._statusClock = Date.now();
    }

    get accountSnapshot() { return this._accountUpdate || this.statusPayload; }

    _newerAccount(next) {
      const prev = this.accountSnapshot;
      if (!prev) return true;
      if (next.server_time_ms < prev.server_time_ms) return false;
      // HistGB can take its snapshot before the slow part of a full scan.
      return !(next.account?.authenticated && prev.account?.authenticated &&
        next.account.timestamp_ms < prev.account.timestamp_ms);
    }

    _matchesStatus() {
      const st = this.statusPayload, update = this._accountUpdate;
      return !update || (st && update.strategy_id === st.strategy_id && update.enabled === st.enabled &&
        JSON.stringify(update.config) === JSON.stringify(st.config) &&
        JSON.stringify(update.positions) === JSON.stringify(st.positions));
    }

    _responseClock(data, startedAt) {
      // Server work is already covered by server_time_ms - timestamp_ms.
      // Charge all additional time in transit against the same 15s deadline.
      const elapsed = data?.server_elapsed_ms;
      const work = Number.isFinite(elapsed) ? Math.max(0, elapsed) : 0;
      return Math.min(Date.now(), startedAt + work);
    }

    _setResponseClock(startedAt) {
      this._statusClock = Math.min(this._statusClock, this._responseClock(this.statusPayload, startedAt));
    }

    _accountDeadline() {
      const st = this.accountSnapshot;
      const clock = this._accountUpdate ? this._accountClock : this._statusClock;
      const age = (st?.server_time_ms ?? clock) - st?.account?.timestamp_ms;
      if (!Number.isFinite(age) || age < -2000) return 0;
      return clock + ACCOUNT_TTL_MS - Math.max(0, age);
    }

    _verifiedAccount() {
      const a = this.accountSnapshot?.account;
      return !!a?.authenticated && !a.stale && !this.errors.account && Date.now() < this._accountDeadline();
    }

    _freshAccount() {
      // Fresh exchange balances can be displayed while the scanner loads.
      // Live actions still require a matching, successful strategy read.
      return !!this.statusPayload && !this.errors.status && this._matchesStatus() && this._verifiedAccount();
    }

    async _replace() {
      const st = this.statusPayload, target = this.preview;
      if (!st || st.strategy_id === target || this.busyAction || this.loadingReplay) return;
      if (!window.terminalLockManager?.token) return this._setToast("Unlock the terminal first.",true);
      const cfg = this._readDraftFromDom();
      if (!this._freshAccount()) return this._setToast("Refresh account data first.",true);
      if (sixCoin(target) && (!st.hold_ready || this.replayPayload?.summary?.end_time_s !== st.hold_bar_s)) return this._setToast("Wait for an up-to-date Hold replay.",true);
      const checked = this.replayPayload?.config;
      if (!checked || this.replayPayload.strategy_id !== target || this.errors.replay ||
          Object.keys(checked).some(k => JSON.stringify(cfg[k]) !== JSON.stringify(checked[k]))) {
        return this._setToast("Run Paper Replay for these settings before switching.",true);
      }
      const review = sixCoin(target) && cfg.enabled_coins.includes(st.tab4_review?.symbol) ? st.tab4_review : null;
      const blocked = cfg.enabled_coins.find(s=>st.market_conflicts?.[s] && s!==review?.symbol);
      if (blocked) return this._setToast(st.market_conflicts[blocked], true);
      if (review && !window.confirm([
        "Review the paused Tab 4 record",
        review.symbol+" · "+(review.side===1 ? "Long" : "Short")+" "+review.qty+" · "+fmtKstFull(review.time),
        "Archive this entry only if Binance confirms offsetting fills, no position and no working orders?",
        "The original fill and verification history are retained. Tab 4 stays paused. No closing order is sent.",
        "Only the next confirmation submits both changes. Cancel either prompt to leave both bots unchanged."
      ].join("\n\n"))) return;
      const question = [
        "Replace "+strategyName(st.strategy_id)+" and arm "+strategyName(target)+" for LIVE Binance Futures orders?",
        "Markets · "+cfg.enabled_coins.join(", "), "Direction · "+cfg.direction_mode,
        "Scale "+cfg.risk_scale+"× · Coin cap "+cfg.per_coin_cap+"× · Account cap "+cfg.max_gross_leverage+"× · Exchange "+cfg.exchange_leverage+"×",
        target===TURNS ? "Breakouts and turns can open positions. Turn size "+cfg.turn_pct+"% of equity divided by signal count. Turn profit "+(cfg.use_turn_tp?cfg.turn_tp_pct+"%":"off")+", loss "+(cfg.use_turn_sl?cfg.turn_sl_pct+"%":"off")+", timeout "+(cfg.use_turn_timeout?cfg.turn_timeout_hours+"h":"off")+". These use delayed closes. No exchange stop. Breakouts can be retained past expiry." :
        target===HOLD ? "The channel can reverse a small breakout. Idle rules can keep positions past the time limit. No automatic stop loss." : "Idle retention ends. HistGB uses five markets.",
        ...(review ? ["The verified "+review.symbol+" record in Tab 4 will also be archived."] : []),
        "Requires flat markets and no working orders. No positions are closed by switching. Live losses are possible."
      ];
      if (!window.confirm(question.join("\n\n"))) return;
      this.busyAction = true;
      this._setToast("Checking Binance positions, orders and ownership…");
      try {
        const reply = await apiPost("/api/burst-gb/toggle", {enabled:true,confirm_live_trading:true,
          ...(review ? {archive_tab4:review, confirm_archive_tab4:true} : {}),
          replace_strategy:st.strategy_id,strategy_id:target,config:cfg});
        this.statusPayload = reply.status;
        this.draftConfig = {...reply.status.config,strategy_id:reply.status.strategy_id};
        this._updateNavPill(reply.status.enabled);
        this.renderAll();
        this._setToast(strategyName(target)+" armed.");
      } catch (err) { this._setToast(err.message,true); this.loadStatus(); }
      finally { this.busyAction = false; }
    }

    async _saveConfig() {
      if (this.busyAction) return;
      if (!this._freshAccount() || this.statusPayload.strategy_id !== this.preview) return this._setToast("Refresh account and strategy first.",true);
      this.busyAction = true;
      this._setToast("Saving live config…");
      try {
        const cfg = this._readDraftFromDom();
        const res = await apiPost("/api/burst-gb/config", cfg);
        this.statusPayload = res.status;
        this.draftConfig = {...res.status.config,strategy_id:res.status.strategy_id};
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
        if (!this._freshAccount()) return this._setToast("Refresh account data first.",true);
        const cfg = this.statusPayload.config || {};
        const ok = window.confirm(
          `Arm autonomous LIVE Binance Futures orders for ${strategyName(this.statusPayload.strategy_id)}?\n\n` +
          `Coins: ${(cfg.enabled_coins || []).join(", ")}\n` +
          `Scale: ${cfg.risk_scale}× · Coin cap: ${cfg.per_coin_cap}× · Gross cap: ${cfg.max_gross_leverage}×\n` +
          `Real orders may lose money. Review the saved strategy and limits before proceeding.`
        );
        if (!ok) return;
      }
      this.busyAction = true;
      this._setToast(next ? "Arming…" : "Pausing…");
      try {
        const res = await apiPost("/api/burst-gb/toggle", { enabled: next, confirm_live_trading: next, strategy_id:this.statusPayload.strategy_id });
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
      if (!window.confirm("EMERGENCY FLATTEN: close all Burst tracked Binance Futures positions at MARKET (reduce-only) and pause the bot?")) return;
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
      const known = typeof st?.enabled === "boolean" && !this.errors.status;
      const fresh = this._freshAccount();
      clearTimeout(this._accountExpiry);
      if (this._verifiedAccount() && this.active) {
        this._accountExpiry = setTimeout(() => this._renderAccountUpdate(),
          Math.max(1, this._accountDeadline() - Date.now()));
      }
      const sel = document.getElementById("bgbStrategy");
      const previewing = st && this.preview!==st.strategy_id;
      const candidate = sixCoin(this.preview);
      if (st) {
        sel.disabled = !st.defaults;
        sel.value = this.preview;
        document.getElementById("bgbActiveTitle").textContent = strategyName(st.strategy_id)+" · 1h";
        document.getElementById("bgbScanTitle").textContent = previewing ? "Paper preview · "+strategyName(this.preview) : "Live scanner · "+strategyName(st.strategy_id);
        document.getElementById("bgbHoldInfo").style.display = this.preview === HOLD ? "flex" : "none";
        document.getElementById("bgbTurnsInfo").style.display = this.preview === TURNS ? "flex" : "none";
        for (const id of ["bgbLegacy","bgbCvInfo"]) document.getElementById(id).style.display = candidate ? "none" : "";
        const button = document.getElementById("bgbReplace");
        button.hidden = !previewing;
        button.style.display = previewing ? "inline-block" : "none";
        const review = candidate && this.draftConfig?.enabled_coins?.includes(st.tab4_review?.symbol) ? st.tab4_review : null;
        button.textContent = review ? "Review Tab 4 & switch to "+strategyName(this.preview) : "Replace live with "+strategyName(this.preview);
        const unavailable = candidate && !st.hold_ready;
        const conflict = (this.draftConfig?.enabled_coins || []).filter(s=>s!==review?.symbol).map(s => st.market_conflicts?.[s]).find(Boolean);
        button.disabled = unavailable || !fresh;
        const save = document.getElementById("bgbBtnSaveCfg");
        save.disabled = previewing || !fresh;
        save.style.display = previewing ? "none" : "";
        document.getElementById("bgbPreviewNote").textContent = (!known ? "Live status unknown. Last reported strategy was "+strategyName(st.strategy_id)+"." : previewing ? "Paper only · "+strategyName(st.strategy_id)+" remains selected. Unlock and confirm to switch while flat." : "Replaying the configured strategy.") +
          (!fresh ? " Refresh the account for live changes." : "") +
          (unavailable ? " "+(st.hold_error || "Awaiting fresh Hold data.") : "") +
          (previewing && review ? " Tab 4 has a saved "+review.qty+" "+review.symbol+" entry. Archiving it requires verified fills and a separate confirmation." : "") +
          (previewing && conflict ? " "+conflict+"." : "");
      } else {
        const reported = this.accountSnapshot?.strategy_id;
        sel.value = reported || "";
        document.getElementById("bgbActiveTitle").textContent = reported
          ? strategyName(reported)+" · 1h" : "Binance Futures · 1h";
        document.getElementById("bgbReplace").style.display = "none";
        document.getElementById("bgbBtnSaveCfg").disabled = true;
        document.getElementById("bgbPreviewNote").textContent = this.errors.status ? "Live strategy unavailable. Refresh to retry." : "Loading live strategy…";
        for (const id of ["bgbLegacy","bgbCvInfo"]) document.getElementById(id).style.display = "none";
      }
      if (badge) {
        badge.textContent = !known ? (this.errors.status ? "UNKNOWN" : "CHECKING") : enabled ? "LIVE · ARMED" : "OFF · PAUSED";
        badge.className = badgeClass(!known ? "UNAVAILABLE" : enabled ? "LIVE" : "OFF");
      }
      if (toggleBtn) {
        toggleBtn.disabled = !enabled && (!known || !fresh);
        toggleBtn.textContent = !known && !enabled ? "Check status" : (enabled ? "Pause " : "Arm ")+strategyName(st?.strategy_id);
        toggleBtn.classList.toggle("armed", enabled);
      }
      if (mbadge) {
        const selEv = previewing ? null : st?.scanner?.[this.selectedSymbol];
        const mset = selEv?.model_set || (st?.models?.live_cutoff_utc ? "live_2027" : "—");
        mbadge.textContent = !known ? "Live status pending" : previewing ? "Live · "+strategyName(st.strategy_id) : `Model: ${mset}`;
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
      const snapshot = this.accountSnapshot;
      const acc = snapshot?.account;
      const cfg = snapshot?.config || {};
      if (!acc && !this.errors.status && !this.errors.account) {
        strip.innerHTML = `<div class="bgb-kpi"><div class="bgb-kpi-lbl">Binance Futures Account</div><div class="bgb-kpi-val">Loading…</div></div>`;
        return;
      }
      if (!acc?.authenticated) {
        strip.innerHTML = `
          <div class="bgb-kpi" style="grid-column:1/-1;border-color:#fecaca;background:#fef2f2;">
            <div class="bgb-kpi-lbl" style="color:#991b1b;">Binance Futures Account Unavailable (Not Zero)</div>
            <div class="bgb-kpi-sub" style="color:#991b1b;font-size:12px;">${esc(this.errors.account || acc?.error || this.errors.status || "Could not verify balances and positions.")} Retrying automatically.</div>
          </div>
        `;
        return;
      }
      const staleNote = this._verifiedAccount() ? '<span class="bgb-badge bgb-pass">FRESH</span>' : '<span class="bgb-badge bgb-wait">STALE · Retrying</span>';
      const upnl = acc.unrealized_pnl_usd;
      const trackedCnt = Object.keys(snapshot.positions || {}).length;
      const allPosCnt = (acc.positions || []).length;
      strip.innerHTML = `
        <div class="bgb-kpi">
          <div class="bgb-kpi-lbl">Total Equity ${staleNote}</div>
          <div class="bgb-kpi-val">${fmtUsd(acc.equity_usd)}</div>
          <div class="bgb-kpi-sub">Wallet: ${fmtUsd(acc.wallet_balance_usd)} · ${acc.timestamp_ms ? fmtKstFull(acc.timestamp_ms/1000) : "Time unavailable"}</div>
        </div>
        <div class="bgb-kpi">
          <div class="bgb-kpi-lbl">Available Margin</div>
          <div class="bgb-kpi-val">${fmtUsd(acc.available_margin_usd)}</div>
          <div class="bgb-kpi-sub">Updated: ${acc.timestamp_ms ? fmtKstFull(acc.timestamp_ms / 1000) : "Time unavailable"}</div>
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
      const archive = document.getElementById("bgbArchive");
      if (archive) {
        const target = this.draftConfig?.strategy_id || this.statusPayload?.strategy_id;
        archive.hidden = !sixCoin(target) && target !== HIST;
        if (!archive.hidden) {
          const key = target === HOLD ? "hold" : target === TURNS ? "confirmed-turns" : "histgb";
          archive.href = "binance-hourly-replay.html?strategy=" + key + "&coin=" + this.selectedSymbol.replace(/USDT$/, "");
          archive.textContent = target === HIST ? "Yearly replay · proxy →" : "Yearly replay →";
          archive.title = strategyName(target) + " · Archived settings · 2023–2026 research periods";
        }
      }
      const tbody = document.getElementById("bgbScannerBody");
      const meta = document.getElementById("bgbScanMeta");
      const st = this.statusPayload;
      if (!tbody) return;
      if (!st || !st.scanner) {
        tbody.innerHTML = `<tr><td colspan="12" style="color:#64748b;">${esc(this.errors.status || "Loading scanner…")}</td></tr>`;
        return;
      }
      const previewing = this.preview !== st.strategy_id;
      const scan = previewing ? this.replayPayload?.latest_paper_eval : st.scanner;
      if (meta) meta.textContent = "Completed hour · "+((previewing ? this.replayPayload?.summary?.end_kst : st.last_completed_bar_kst) || "—");
      tbody.innerHTML = markets(this.preview).map((sym) => {
        const ev = scan?.[sym] || {};
        const sel = sym === this.selectedSymbol ? " selected" : "";
        const z4 = ev.z4 != null ? `${ev.z4 >= 0 ? "+" : ""}${ev.z4.toFixed(2)}σ` : "—";
        const qr4 = ev.qr4 != null ? `${ev.qr4.toFixed(2)}×` : "—";
        const rm = ev.room_sgn != null ? (ev.room_sgn > 0 ? "LONG" : ev.room_sgn < 0 ? "SHORT" : "FLAT") : "—";
        const ofi = ev.ofi4 != null ? `${ev.ofi4 >= 0 ? "+" : ""}${(ev.ofi4 * 100).toFixed(1)}%` : "—";
        const pr = ev.p_real != null ? `${(ev.p_real * 100).toFixed(1)}%` : "—";
        const mlm = ev.ml_mult != null ? `${ev.ml_mult.toFixed(2)}×` : "—";
        const kel = ev.kelly_mult != null ? `${ev.kelly_mult.toFixed(2)}×` : "—";
        const tw = ev.target_weight == null ? "—" : ev.target_weight ? `${ev.target_weight > 0 ? "+" : ""}${ev.target_weight.toFixed(2)}×` : "0.00×";
        const tp = ev.tracked_position;
        const posTxt = previewing ? "Paper" : !this._freshAccount() ? "Unavailable" : tp
          ? `<span class="${badgeClass(tp.side)}">${esc(tp.side)} ${Number(tp.qty).toPrecision(4)}</span>`
          : (ev.reconcile_warning ? `<span class="bgb-badge bgb-wait" title="${esc(ev.reconcile_warning)}">WARN</span>` : `<span style="color:#94a3b8;">Flat</span>`);
        const dim = ev.coin_enabled === false ? ` style="opacity:0.5;"` : "";
        return `
          <tr class="bgb-scan-row${sel}" data-sym="${esc(sym)}"${dim}>
            <td><b>${esc(sym)}</b></td>
            <td>${fmtPx(ev.price)}</td>
            <td class="${ev.z4 != null && Math.abs(ev.z4) > ((previewing ? this.replayPayload : st)?.config?.z4_min || 2) ? (ev.z4 > 0 ? "bgb-pos" : "bgb-neg") : ""}">${z4}</td>
            <td>${qr4}</td>
            <td><span class="${badgeClass(rm === "LONG" ? "PASS" : rm === "SHORT" ? "SHORT" : "OFF")}">${rm}</span></td>
            <td>${ofi}</td>
            <td>${pr}</td>
            <td>${mlm}</td>
            <td>${kel}</td>
            <td><b>${tw}</b></td>
            <td><span class="${badgeClass(ev.signal_label)}">${esc(ev.signal_label || "—")}</span>${this.preview===TURNS && ev.signal_dir ? " "+esc(ev.setup) : ""}</td>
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
      const matches = (payload) => payload?.strategy_id === this.preview && payload.config &&
        Object.keys(payload.config).every(k => JSON.stringify(payload.config[k]) === JSON.stringify(cfg[k]));
      const turns = this.preview === TURNS;
      const current = !turns || (matches(this.statusPayload) && !this.errors.status && !this.statusPayload.scan_error);
      const simulated = !turns || (matches(this.replayPayload) && !this.loadingReplay && !this.errors.replay &&
        this.replayPayload.summary?.end_time_s === this.statusPayload?.hold_bar_s);
      const liveEv = current && this.statusPayload?.strategy_id===this.preview ? this.statusPayload?.scanner?.[this.selectedSymbol] : null;
      const paperEv = simulated ? this.replayPayload?.latest_paper_eval?.[this.selectedSymbol] : null;
      if (stampEl) stampEl.textContent = `LIVE · ${liveEv?.bar_close_kst || "—"} / PAPER · ${paperEv?.bar_close_kst || "—"}`;

      if (coinsEl) {
        const enSet = new Set(cfg.enabled_coins || []);
        coinsEl.innerHTML = `<span style="font-weight:600;color:#475569;">Coins:</span>` + markets(this.preview).map((sym) =>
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

      const hold = sixCoin(this.preview);
      specs.find(s => s.key==="ml_sizing").thrHtml += " " + holdInputs([["ml_mult_min","× min"],["ml_mult_max","× max"]],cfg);
      document.getElementById("bgbHoldSize").innerHTML = hold ? holdInputs(sizingFor(this.preview),cfg) : "";
      if (hold) {
        for (const sp of specs) sp.label = sp.label.replace("HistGB","Model").replace("Take-Profit Exit","End breakout · profit").replace("Max-Hold Exit","End breakout · time");
        for (const [key,label,params] of rulesFor(this.preview)) specs.push({key,label,useKey:"use_"+key,thrHtml:holdInputs(params,cfg)});
      }
      rowsEl.innerHTML = specs.map((sp) => {
        const lc = liveMap[sp.key];
        const pc = paperMap[sp.key];
        const lSt = lc ? lc.status : "UNAVAILABLE";
        const pSt = pc ? pc.status : (this.loadingReplay ? "WAIT" : "UNAVAILABLE");
        const meas = lc ? lc.measured : pc ? "Paper "+pc.measured : "—";
        const tipL = lc ? `${lc.detail} (threshold: ${lc.threshold})` : "No live evaluation yet";
        const tipP = pc ? `${pc.detail} (measured: ${pc.measured})` : "Run paper replay";
        const section = turns && ({
          z4_gate:"Primary breakout · entry", ml_sizing:"Primary sizing", tp_exit:"Primary expiry",
          pressure:"Size adjustments", channel:"Retain existing units", breakout:"Primary signal",
          quiet:"Extra entries · quiet reversal and pullback", reversal:"Extra entries · volume reversal",
          turn_tp:"Extra exits · any enabled threshold", long_vote:"Additional retention votes"
        })[sp.key];
        return `${section ? '<div class="bgb-cond-hdr" style="padding:10px 0 5px">'+section+'</div>' : ''}
          <div class="bgb-cond-row">
            <input type="checkbox" aria-label="${esc(sp.label)}" id="bgbUse_${sp.key}" ${cfg[sp.useKey] ? "checked" : ""} />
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
      const items = this.accountSnapshot?.safeguards || [];
      if (!items.length) {
        el.innerHTML = `<div style="font-size:11px;color:#64748b;">Loading safeguards…</div>`;
        return;
      }
      const verified = this._verifiedAccount();
      el.innerHTML = items.map((item) => {
        const it = !verified && ["account_fresh","margin_buffer","gross_cap","reconciliation"].includes(item.key)
          ? {...item, status:"UNAVAILABLE", measured:"Awaiting fresh account"} : item;
        return `
          <div class="bgb-safe-row" title="${esc(it.rule)}">
            <span><b>${esc(it.label)}</b> <span style="color:#64748b;font-size:10.5px;">· ${esc(it.measured)}</span></span>
            <span class="${badgeClass(it.status)}">${esc(it.status)}</span>
          </div>
        `;
      }).join("");
    }

    _initChartsIfNeeded() {
      const cv = typeof document !== "undefined" ? document.getElementById("bgbExpCanvas") : null;
      if (!cv || this._canvasBound) return;
      this._canvasBound = true;
      const getPos = (e) => {
        const r = cv.getBoundingClientRect();
        return { x: e.clientX - r.left, y: e.clientY - r.top };
      };
      cv.addEventListener("mousemove", (e) => {
        const g = this._geom;
        if (!g) return;
        const { x, y } = getPos(e);
        if (this._drag) {
          const dx = x - this._drag.x0;
          const sp = this._drag.tR0 - this._drag.tL0;
          const shift = -(dx / Math.max(1, g.pW)) * sp;
          const bars = this.replayPayload?.chart_bars?.[this.selectedSymbol] || [];
          if (bars.length) {
            const minT = bars[0].time, maxT = bars[bars.length - 1].time + 3600;
            let nL = this._drag.tL0 + shift, nR = this._drag.tR0 + shift;
            if (nL < minT) { nR += minT - nL; nL = minT; }
            if (nR > maxT) { nL -= nR - maxT; nR = maxT; }
            this._tL = Math.max(minT, nL); this._tR = Math.min(maxT, nR);
            this._drawReplayCanvas();
          }
          return;
        }
        this._my = y;
        const bars = this.replayPayload?.chart_bars?.[this.selectedSymbol] || [];
        if (x < g.padL || x > g.padL + g.pW || !bars.length) {
          this._hoverIdx = -1; this._hoverLeg = -1; this._drawReplayCanvas(); return;
        }
        const tm = g.tOf(x);
        let idx = Math.round((tm - bars[0].time) / 3600);
        idx = Math.max(0, Math.min(bars.length - 1, idx));
        this._hoverIdx = idx;
        this._hoverLeg = -1;
        const legs = this._currentLegs();
        for (let li = 0; li < legs.length; li++) {
          const tr = legs[li];
          const ta = tr.entry_close_time || (tr.entry_time + 3600);
          const tb = tr.exit_close_time || (tr.exit_time + 3600);
          if (tm >= ta - 1800 && tm <= tb + 1800) { this._hoverLeg = li; break; }
        }
        this._drawReplayCanvas();
      });
      cv.addEventListener("mouseleave", () => {
        this._drag = null; this._hoverIdx = -1; this._hoverLeg = -1; this._my = -1;
        this._drawReplayCanvas();
      });
      cv.addEventListener("mousedown", (e) => {
        if (!this._geom || this._tL == null || this._tR == null) return;
        const { x } = getPos(e);
        this._drag = { x0: x, tL0: this._tL, tR0: this._tR };
      });
      window.addEventListener("mouseup", () => { this._drag = null; });
      cv.addEventListener("wheel", (e) => {
        const g = this._geom;
        const bars = this.replayPayload?.chart_bars?.[this.selectedSymbol] || [];
        if (!g || !bars.length || this._tL == null || this._tR == null) return;
        e.preventDefault();
        const { x } = getPos(e);
        const pivot = g.tOf(x);
        const factor = e.deltaY > 0 ? 1.25 : 0.8;
        const minT = bars[0].time, maxT = bars[bars.length - 1].time + 3600;
        const minSpan = 12 * 3600, maxSpan = maxT - minT;
        const newSpan = Math.max(minSpan, Math.min(maxSpan, (this._tR - this._tL) * factor));
        const ratio = (pivot - this._tL) / Math.max(1, this._tR - this._tL);
        let nL = pivot - ratio * newSpan, nR = nL + newSpan;
        if (nL < minT) { nR += minT - nL; nL = minT; }
        if (nR > maxT) { nL -= nR - maxT; nR = maxT; }
        this._tL = Math.max(minT, nL); this._tR = Math.min(maxT, nR);
        document.querySelectorAll("#tabContentBurstGb .bgb-zoom").forEach((b) => b.classList.remove("active"));
        this._drawReplayCanvas();
      }, { passive: false });
      cv.addEventListener("dblclick", () => {
        this._tL = null; this._tR = null;
        document.querySelectorAll("#tabContentBurstGb .bgb-zoom").forEach((b) => b.classList.toggle("active", b.dataset.z === "0"));
        this._drawReplayCanvas();
      });
      if (typeof ResizeObserver !== "undefined") {
        this._resizeObserver = new ResizeObserver(() => this._drawReplayCanvas());
        this._resizeObserver.observe(cv);
      }
    }

    _resizeCharts() {
      this._drawReplayCanvas();
    }

    _currentLegs() {
      const rep = this.replayPayload;
      if (!rep) return [];
      const closed = (rep.trades || []).filter((x) => x.symbol === this.selectedSymbol);
      const open = (rep.open_trades || []).filter((x) => x.symbol === this.selectedSymbol);
      return [...closed, ...open];
    }

    renderReplayAndChart() {
      this._initChartsIfNeeded();
      const titleEl = document.getElementById("bgbChartTitle");
      const cntEl = document.getElementById("bgbChartCounts");
      const statusEl = document.getElementById("bgbChartStatus");
      const formEl = document.getElementById("bgbFormingNote");
      const sumEl = document.getElementById("bgbReplaySummary");
      if (titleEl) titleEl.textContent = `${this.selectedSymbol} · 1h Replay`;

      if (this.errors.replay && !this.replayPayload) {
        const retryTxt = this._replayRetryTimer ? ` · auto-retrying (${this._replayRetries}/2)…` : "";
        if (sumEl) {
          sumEl.innerHTML = `<span style="color:${C_RED};"><b>Replay error:</b> ${esc(this.errors.replay)}${retryTxt}</span> <button id="bgbBtnInlineRetry" class="bgb-rc-btn" type="button" style="margin-left:6px;">↻ Retry Chart</button>`;
          document.getElementById("bgbBtnInlineRetry")?.addEventListener("click", () => this.loadReplay(false));
        }
        if (cntEl) { cntEl.textContent = "Replay unavailable"; cntEl.className = "bgb-badge bgb-unavail"; }
        this._drawCanvasNotice(`Replay unavailable: ${this.errors.replay}${retryTxt}`);
        return;
      }
      const rep = this.replayPayload;
      if (!rep) {
        if (cntEl) cntEl.textContent = "Awaiting replay";
        if (statusEl) statusEl.textContent = "";
        return;
      }

      const s = rep.summary || {};
      const bars = rep.chart_bars?.[this.selectedSymbol] || [];
      const allSigs = rep.entry_signals || [];
      const symSigs = allSigs.filter((x) => x.symbol === this.selectedSymbol);
      const symFills = s.fills_by_symbol?.[this.selectedSymbol] ?? symSigs.filter((x) => x.filled).length;

      if (bars.length) {
        const minT = bars[0].time, maxT = bars[bars.length - 1].time + 3600;
        if (this._tL == null || this._tR == null || this._tR > maxT + 3600 || this._tL < minT - 3600) {
          this._tL = minT; this._tR = maxT;
        }
        const cacheKey = `${this.selectedSymbol}_${bars.length}_${bars[bars.length - 1].time}`;
        if (!this._zzCache[cacheKey]) this._zzCache[cacheKey] = computeZigZag(bars, 0.02);
      }

      if (cntEl) {
        cntEl.textContent = `${symSigs.length} entry signals · ${symFills} simulated fills (${this.selectedSymbol})`;
        cntEl.className = "bgb-badge bgb-off";
        cntEl.style.background = "#182a42"; cntEl.style.color = "#cfe3fa";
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

      this._drawReplayCanvas();

      if (sumEl) {
        const retCol = Number(s.net_return_pct || 0) >= 0 ? C_GREEN : C_RED;
        sumEl.innerHTML = `
          ${this.errors.replay ? "<b>Last successful replay · update failed</b> " : ""}<b>${esc(strategyName(rep.strategy_id))} · Paper replay (${s.bars_evaluated}h · ${s.fee_bps} bp/side):</b>
          Net <b style="color:${retCol};">${fmtPct(s.net_return_pct)}</b> (${fmtUsd(s.ending_equity)}) ·
          Max DD <b style="color:${C_RED};">${fmtPct(s.max_drawdown_pct)}</b> ·
          <b>${s.entry_signals_count}</b> entry signals · <b>${s.simulated_fills_count}</b> simulated fills (${s.closed_trades} closed, ${s.open_trades} open) ·
          Win rate <b>${s.win_rate_pct != null ? s.win_rate_pct + "%" : "—"}</b> ·
          Gross <b>${s.avg_gross_leverage}× avg / ${s.peak_gross_leverage}× peak</b> ·
          Models: <code>${esc((s.model_sets_used || []).join(", ") || "none")}</code> ·
          Exact 5m: ${s.bars_with_exact_5m}/${s.bars_evaluated}
          <div style="font-size:10.5px;color:#7f97b4;margin-top:2px;">${esc(s.live_only_note || "")}</div>
        `;
      }
    }

    _drawReplayCanvas() {
      const cv = typeof document !== "undefined" ? document.getElementById("bgbExpCanvas") : null;
      const rep = this.replayPayload;
      if (!cv || !rep) return;
      const rect = cv.getBoundingClientRect();
      if (!rect.width) return;
      const bars = rep.chart_bars?.[this.selectedSymbol] || [];
      const eqArr = rep.equity_curve || [];
      if (!bars.length || !eqArr.length) return;

      const dpr = window.devicePixelRatio || 1;
      cv.width = Math.round(rect.width * dpr);
      cv.height = Math.round(rect.height * dpr);
      const ctx = cv.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const W = rect.width, H = rect.height;
      ctx.fillStyle = "#0a111d";
      ctx.fillRect(0, 0, W, H);

      const step = 3600;
      const tL = this._tL != null ? this._tL : bars[0].time;
      const tR = this._tR != null ? this._tR : bars[bars.length - 1].time + step;
      const span = Math.max(step, tR - tL);
      const padL = 10, padR = 118, top = 36, bot = 26, gap = 8;
      const pW = W - padL - padR, pH = Math.round(H * 0.56), aH = 66, eH = H - top - pH - aH - 2 * gap - bot;
      const yP = top, yA = yP + pH + gap, yE = yA + aH + gap;
      const xOf = (t) => padL + ((t - tL) / span) * pW;
      const tOf = (x) => tL + ((x - padL) / pW) * span;
      this._geom = { padL, pW, yP, pH, xOf, tOf };

      const i0 = Math.max(0, Math.floor((tL - bars[0].time) / step) - 1);
      const i1 = Math.min(bars.length - 1, Math.ceil((tR - bars[0].time) / step) + 1);
      const wt = rep.weights_by_sym?.[this.selectedSymbol] || [];
      const legs = this._currentLegs();
      const symSigs = (rep.entry_signals || []).filter((x) => x.symbol === this.selectedSymbol);
      const cacheKey = `${this.selectedSymbol}_${bars.length}_${bars[bars.length - 1].time}`;
      const zz = this._zzCache[cacheKey] || { legs: [], odir: new Int8Array(bars.length) };

      let pMin = Infinity, pMax = -Infinity, eMin = Infinity, eMax = -Infinity, wMax = 0.25;
      for (let i = i0; i <= i1; i++) {
        const b = bars[i];
        if (b.low < pMin) pMin = b.low;
        if (b.high > pMax) pMax = b.high;
        const eq = eqArr[i]?.equity ?? 1000;
        if (eq < eMin) eMin = eq;
        if (eq > eMax) eMax = eq;
        const w = Math.abs(wt[i] || 0);
        if (w > wMax) wMax = w;
      }
      const rawLo = pMin, rawHi = pMax;
      const pPad = (pMax - pMin) * 0.09 || 1; pMin -= pPad; pMax += pPad;
      const ePad = (eMax - eMin) * 0.08 || 10; eMin -= ePad; eMax += ePad;
      const py = (v) => yP + pH - ((v - pMin) / (pMax - pMin)) * pH;
      const ay = (v) => yA + aH / 2 - (v / (wMax * 1.25)) * (aH / 2 - 8);
      const ey = (v) => yE + eH - ((v - eMin) / (eMax - eMin)) * eH;
      const clip = (yy, hh) => { ctx.save(); ctx.beginPath(); ctx.rect(padL, yy, pW, hh); ctx.clip(); };

      // ---- Pane 1: PnL triangles + candles + 5 MAs + ZigZag(2%) + markers ----
      clip(yP, pH);
      if (this._showTri) {
        for (let li = 0; li < legs.length; li++) {
          const tr = legs[li];
          const ta = tr.entry_close_time || (tr.entry_time + step);
          const tb = tr.exit_close_time || (tr.exit_time + step);
          if (tb < tL || ta > tR) continue;
          const win = Number(tr.net_pnl_usd || 0) >= 0;
          const hi = li === this._hoverLeg;
          const xa = xOf(ta), xb = xOf(tb), ya = py(tr.entry_price), yb = py(tr.exit_price);
          ctx.beginPath(); ctx.moveTo(xa, ya); ctx.lineTo(xb, ya); ctx.lineTo(xb, yb); ctx.closePath();
          ctx.fillStyle = win ? (hi ? "rgba(76,222,172,0.34)" : "rgba(76,222,172,0.16)") : (hi ? "rgba(255,130,145,0.36)" : "rgba(255,130,145,0.17)");
          ctx.fill();
          ctx.strokeStyle = win ? (hi ? "#6ff5c4" : "rgba(76,222,172,0.52)") : (hi ? "#ff9eab" : "rgba(255,130,145,0.55)");
          ctx.lineWidth = hi ? 2.0 : 1.0;
          ctx.stroke();
        }
      } else {
        for (let i = i0; i <= i1; i++) {
          const sg = Math.sign(wt[i] || 0); if (!sg) continue;
          ctx.fillStyle = sg > 0 ? "rgba(76,222,172,0.06)" : "rgba(255,130,145,0.06)";
          ctx.fillRect(xOf(bars[i].time), yP, Math.max(1, xOf(bars[i].time + step) - xOf(bars[i].time) + 0.5), pH);
        }
      }

      const cw = Math.max(1.5, Math.min(14, (step / span) * pW * 0.7));
      for (let i = i0; i <= i1; i++) {
        const b = bars[i], xc = xOf(b.time + step / 2), up = b.close >= b.open;
        ctx.strokeStyle = up ? "rgba(46,184,134,0.78)" : "rgba(224,90,104,0.78)";
        ctx.fillStyle = ctx.strokeStyle; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(xc, py(b.high)); ctx.lineTo(xc, py(b.low)); ctx.stroke();
        ctx.fillRect(xc - cw / 2, py(Math.max(b.open, b.close)), cw, Math.max(1, Math.abs(py(b.open) - py(b.close))));
      }

      if (this._showMA) {
        const maSpecs = [
          ["ema12", "rgba(111,207,254,0.85)", 1.2, []],
          ["ema48", "rgba(245,176,65,0.85)", 1.3, []],
          ["sma7d", "rgba(186,138,255,0.82)", 1.4, []],
          ["sma16d", "rgba(255,159,102,0.78)", 1.4, []],
          ["sma32d", "rgba(220,232,248,0.72)", 1.4, [5, 4]],
        ];
        for (const [mk, col, lw, dash] of maSpecs) {
          ctx.save(); ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.setLineDash(dash); ctx.beginPath();
          let started = false;
          for (let i = i0; i <= i1; i++) {
            const v = bars[i][mk]; if (v == null) continue;
            const x = xOf(bars[i].time + step), y = py(v);
            if (!started) { ctx.moveTo(x, y); started = true; } else ctx.lineTo(x, y);
          }
          ctx.stroke(); ctx.restore();
        }
      }

      if (this._showZZ && zz.legs.length) {
        const al = this._showTri ? 0.34 : 0.72;
        ctx.save(); ctx.lineWidth = this._showTri ? 1.1 : 1.5; ctx.setLineDash([4, 3]);
        for (const [d, a, b, p0, p1] of zz.legs) {
          const ta = bars[a].time + step, tb = bars[b].time + step;
          if (tb < tL || ta > tR) continue;
          ctx.strokeStyle = d > 0 ? `rgba(76,222,172,${al})` : `rgba(255,130,145,${al})`;
          ctx.beginPath(); ctx.moveTo(xOf(ta), py(p0)); ctx.lineTo(xOf(tb), py(p1)); ctx.stroke();
        }
        ctx.restore();
      }

      // Hyperion Tabs 3-5 horizontal triangle contract:
      //   Entries point right (▷ paper outlined, ▶ live filled)
      //   Exits point left    (◁ paper outlined, ◀ live filled)
      //   Color: green = long / profit, red = short / loss
      const drawTriLR = (xm, ym, size, pointRight, color, filled, alpha = 1.0, lw = 1.8) => {
        const halfH = size * 0.52;
        const halfW = size * 0.55;
        ctx.save();
        ctx.globalAlpha = alpha;
        ctx.beginPath();
        if (pointRight) {
          ctx.moveTo(xm + halfW, ym);
          ctx.lineTo(xm - halfW, ym - halfH);
          ctx.lineTo(xm - halfW, ym + halfH);
        } else {
          ctx.moveTo(xm - halfW, ym);
          ctx.lineTo(xm + halfW, ym - halfH);
          ctx.lineTo(xm + halfW, ym + halfH);
        }
        ctx.closePath();
        if (filled) {
          ctx.fillStyle = color;
          ctx.strokeStyle = "#070e18";
          ctx.lineWidth = 1.1;
          ctx.fill();
          ctx.stroke();
        } else {
          ctx.fillStyle = "rgba(10,17,29,0.65)";
          ctx.strokeStyle = color;
          ctx.lineWidth = lw;
          ctx.fill();
          ctx.stroke();
        }
        ctx.restore();
      };

      // 1. Paper entry markers STRICTLY from independent `entry_signals` stream (outlined ▷; faint/smaller when skipped)
      symSigs.map((sig) => {
        const ts = sig.close_time || (sig.time + step);
        if (ts < tL || ts > tR) return;
        const xm = xOf(ts);
        const ym = Math.max(yP + 10, Math.min(yP + pH - 10, py(sig.price)));
        const col = sig.direction > 0 ? C_GREEN : C_RED;
        if (sig.filled) {
          drawTriLR(xm, ym, 9.0, true, col, false, 1.0, 1.8);
        } else {
          drawTriLR(xm, ym, 6.5, true, col, false, 0.45, 1.2);
        }
      });
      // 2. Paper exit markers for closed simulated legs (outlined ◁)
      for (const tr of legs) {
        if (tr.status === "OPEN") continue;
        const tb = tr.exit_close_time || (tr.exit_time + step);
        if (tb < tL || tb > tR) continue;
        const xm = xOf(tb);
        const ym = Math.max(yP + 10, Math.min(yP + pH - 10, py(tr.exit_price)));
        const col = Number(tr.net_pnl_usd || 0) >= 0 ? C_GREEN : C_RED;
        drawTriLR(xm, ym, 9.0, false, col, false, 1.0, 1.8);
      }
      // 3. Actual live executions (filled ▶ entry, filled ◀ exit)
      const liveHist = (this.statusPayload?.history || []).filter((h) => h.symbol === this.selectedSymbol);
      for (const h of liveHist) {
        const te = (Number(h.entry_time_ms) || 0) / 1000;
        const tx = (Number(h.exit_time_ms) || 0) / 1000;
        if (te >= tL && te <= tR && Number(h.entry_price) > 0) {
          const isL = String(h.side || "").toUpperCase() === "LONG";
          drawTriLR(xOf(te), Math.max(yP + 10, Math.min(yP + pH - 10, py(Number(h.entry_price)))), 10.0, true, isL ? C_GREEN : C_RED, true, 1.0);
        }
        if (tx >= tL && tx <= tR && Number(h.exit_price) > 0) {
          const win = Number(h.return_pct || 0) >= 0;
          drawTriLR(xOf(tx), Math.max(yP + 10, Math.min(yP + pH - 10, py(Number(h.exit_price)))), 10.0, false, win ? C_GREEN : C_RED, true, 1.0);
        }
      }
      const liveOpen = this.statusPayload?.positions?.[this.selectedSymbol];
      if (liveOpen) {
        const te = (Number(liveOpen.entry_time_ms) || 0) / 1000;
        if (te >= tL && te <= tR && Number(liveOpen.entry_price) > 0) {
          const isL = String(liveOpen.side || "").toUpperCase() === "LONG";
          drawTriLR(xOf(te), Math.max(yP + 10, Math.min(yP + pH - 10, py(Number(liveOpen.entry_price)))), 10.0, true, isL ? C_GREEN : C_RED, true, 1.0);
        }
      }
      ctx.restore();

      // ---- Pane 2: Alignment strips + coin weight ----
      clip(yA, aH);
      const a0 = ay(0);
      for (let i = i0; i <= i1; i++) {
        const x0 = xOf(bars[i].time), bw = Math.max(1, xOf(bars[i].time + step) - x0 + 0.5);
        const od = zz.odir[i] || 0, w = wt[i] || 0, sd = Math.sign(w);
        if (od) { ctx.fillStyle = od > 0 ? C_GREEN : C_RED; ctx.fillRect(x0, yA + 1, bw, 4); }
        if (sd) { ctx.fillStyle = sd > 0 ? C_GREEN : C_RED; ctx.fillRect(x0, yA + aH - 5, bw, 4); }
        if (w) {
          const y1 = ay(w);
          ctx.fillStyle = sd === od ? "rgba(76,222,172,0.55)" : "rgba(255,130,145,0.45)";
          ctx.fillRect(x0, Math.min(a0, y1), bw, Math.max(1, Math.abs(y1 - a0)));
        }
      }
      ctx.restore();

      // ---- Pane 3: 5-coin equity curve ----
      clip(yE, eH);
      ctx.strokeStyle = C_BLUE; ctx.lineWidth = 1.8; ctx.beginPath();
      for (let i = i0; i <= i1; i++) {
        const x = xOf(bars[i].time + step), y = ey(eqArr[i]?.equity ?? 1000);
        if (i === i0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.stroke();
      ctx.restore();

      // ---- Dynamic cursor-anchored gridlines & axes ----
      const hovering = this._hoverIdx >= i0 && this._hoverIdx <= i1;
      const inP1 = hovering && this._my >= yP && this._my <= yP + pH;
      const inP3 = hovering && this._my >= yE && this._my <= yE + eH;
      const curS = hovering ? (bars[this._hoverIdx].time + step) : 0;
      const curX = hovering ? xOf(curS) : -1;
      const refP = inP1 ? (pMax - ((this._my - yP) / pH) * (pMax - pMin)) : (hovering ? bars[this._hoverIdx].close : 0);
      const refE = inP3 ? (eMax - ((this._my - yE) / eH) * (eMax - eMin)) : (hovering ? (eqArr[this._hoverIdx]?.equity ?? 1000) : 0);
      const refPy = hovering ? (inP1 ? this._my : py(refP)) : -99;
      const refEy = hovering ? (inP3 ? this._my : ey(refE)) : -99;

      const pRel = hovering && refP > 0 ? niceRelPctTicks(pMin, pMax, refP, 7) : null;
      const eRel = hovering && refE > 0 ? niceRelPctTicks(eMin, eMax, refE, 4) : null;
      const tRel = hovering ? niceRelTimeTicks(tL, tR, curS, pW) : null;
      const pAbs = pRel ? null : niceTicks(pMin, pMax, 6);
      const eAbs = eRel ? null : niceTicks(eMin, eMax, 4);
      const tAbs = tRel ? null : niceTimeTicks(tL, tR, pW);

      ctx.save(); ctx.lineWidth = 1;
      if (pRel) {
        for (const { v, p } of pRel) {
          ctx.strokeStyle = p > 0 ? "rgba(76,222,172,0.12)" : "rgba(255,130,145,0.12)";
          ctx.beginPath(); ctx.moveTo(padL, py(v)); ctx.lineTo(padL + pW, py(v)); ctx.stroke();
        }
      } else {
        ctx.strokeStyle = "rgba(130,165,205,0.07)";
        for (const v of pAbs) { ctx.beginPath(); ctx.moveTo(padL, py(v)); ctx.lineTo(padL + pW, py(v)); ctx.stroke(); }
      }
      if (eRel) {
        for (const { v, p } of eRel) {
          ctx.strokeStyle = p > 0 ? "rgba(76,222,172,0.11)" : "rgba(255,130,145,0.11)";
          ctx.beginPath(); ctx.moveTo(padL, ey(v)); ctx.lineTo(padL + pW, ey(v)); ctx.stroke();
        }
      } else {
        ctx.strokeStyle = "rgba(130,165,205,0.07)";
        for (const v of eAbs) { ctx.beginPath(); ctx.moveTo(padL, ey(v)); ctx.lineTo(padL + pW, ey(v)); ctx.stroke(); }
      }
      ctx.strokeStyle = hovering ? "rgba(130,180,235,0.12)" : "rgba(130,165,205,0.07)";
      for (const item of (tRel ? tRel.ticks : tAbs.ticks)) {
        const tm = tRel ? item.tm : item;
        ctx.beginPath(); ctx.moveTo(xOf(tm), yP); ctx.lineTo(xOf(tm), yE + eH); ctx.stroke();
      }
      ctx.restore();

      ctx.strokeStyle = "#18273a"; ctx.lineWidth = 1;
      ctx.strokeRect(padL, yP, pW, pH); ctx.strokeRect(padL, yA, pW, aH); ctx.strokeRect(padL, yE, pW, eH);
      ctx.save(); ctx.setLineDash([3, 3]); ctx.strokeStyle = "#2c415c";
      ctx.beginPath(); ctx.moveTo(padL, a0); ctx.lineTo(padL + pW, a0); ctx.stroke();
      if (1000 >= eMin && 1000 <= eMax) { ctx.beginPath(); ctx.moveTo(padL, ey(1000)); ctx.lineTo(padL + pW, ey(1000)); ctx.stroke(); }
      ctx.restore();

      ctx.font = "10.5px system-ui"; ctx.fillStyle = "#7f97b4"; ctx.textAlign = "left";
      ctx.textBaseline = "top"; ctx.fillText(`+${(wMax * 100).toFixed(0)}%`, padL + pW + 5, yA + 1);
      ctx.textBaseline = "middle"; ctx.fillText("0%", padL + pW + 5, yA + aH / 2);
      ctx.textBaseline = "bottom"; ctx.fillText(`-${(wMax * 100).toFixed(0)}%`, padL + pW + 5, yA + aH);

      const drawRelAxis = (relTicks, absTicks, yFn, yTop, yBot, fmtV, refY) => {
        ctx.textBaseline = "middle";
        if (relTicks) {
          for (const { v, p } of relTicks) {
            const yy = yFn(v);
            if (yy < yTop + 6 || yy > yBot - 6 || Math.abs(yy - refY) < 15) continue;
            ctx.font = "10.5px system-ui"; ctx.textAlign = "left"; ctx.fillStyle = "#7f97b4";
            ctx.fillText(fmtV(v), padL + pW + 5, yy);
            ctx.font = "600 10.5px system-ui"; ctx.textAlign = "right"; ctx.fillStyle = p > 0 ? C_GREEN : C_RED;
            ctx.fillText(fmtStepPct(p), padL + pW + padR - 4, yy);
          }
        } else {
          ctx.font = "10.5px system-ui"; ctx.textAlign = "left"; ctx.fillStyle = "#7f97b4";
          for (const v of absTicks) {
            const yy = yFn(v);
            if (yy < yTop + 6 || yy > yBot - 6) continue;
            ctx.fillText(fmtV(v), padL + pW + 5, yy);
          }
        }
      };
      drawRelAxis(pRel, pAbs, py, yP, yP + pH, fmtPx, refPy);
      drawRelAxis(eRel, eAbs, ey, yE, yE + eH, (v) => v.toFixed(0), refEy);

      const spanD = span / 86400;
      const spanTxt = spanD >= 2 ? `${spanD.toFixed(spanD < 10 ? 1 : 0)}d` : `${(span / 3600).toFixed(0)}h`;
      const rngPct = rawLo > 0 ? ((rawHi / rawLo - 1) * 100).toFixed(1) : "0";
      ctx.font = "10.5px system-ui"; ctx.fillStyle = "#9bb2cc"; ctx.textAlign = "left"; ctx.textBaseline = "top";
      ctx.fillText(`${this.selectedSymbol} · 1h · ${spanTxt} · H/L +${rngPct}% (${fmtPx(rawLo)}–${fmtPx(rawHi)}) · hover = cursor-anchored % & time grid`, padL, 4);
      if (this._showMA) {
        const bHi = bars[hovering ? this._hoverIdx : i1];
        const items = [
          [`EMA12 ${fmtPx(bHi.ema12)}`, C_BLUE],
          [`EMA48 ${fmtPx(bHi.ema48)}`, C_AMBER],
          [`SMA7d ${fmtPx(bHi.sma7d)}`, "#ba8aff"],
          [`SMA16d ${fmtPx(bHi.sma16d)}`, "#ff9f66"],
          [`SMA32d ${fmtPx(bHi.sma32d)}`, "#dce8f8"],
        ];
        let lx = padL;
        for (const [tx, col] of items) { ctx.fillStyle = col; ctx.fillText(tx, lx, 19); lx += ctx.measureText(tx).width + 12; }
      }
      const lbl = (yy, txt) => {
        ctx.font = "10.5px system-ui";
        ctx.fillStyle = "rgba(10,17,29,0.82)"; ctx.fillRect(padL + 2, yy + 6, ctx.measureText(txt).width + 8, 13);
        ctx.fillStyle = "#9bb2cc"; ctx.textAlign = "left"; ctx.textBaseline = "top"; ctx.fillText(txt, padL + 6, yy + 7);
      };
      lbl(yA, `Top strip = Oracle dir · Bottom strip = Strategy dir · Bars = ${this.selectedSymbol} weight`);
      const eq0 = eqArr[i0]?.equity ?? 1000, eq1 = eqArr[i1]?.equity ?? 1000;
      const wRet = eq0 > 0 ? (eq1 / eq0 - 1) * 100 : 0;
      lbl(yE - 4, `${markets(rep.strategy_id).length}-coin equity (blue) · ${wRet >= 0 ? "+" : ""}${wRet.toFixed(1)}% in view · End ${eq1.toFixed(1)} USDT`);

      let curXPill = null;
      if (hovering) {
        const cTxt = fmtKstShort(curS);
        ctx.font = "600 10.5px system-ui";
        const pw = ctx.measureText(cTxt).width + 10;
        const pxC = Math.max(padL + pw / 2, Math.min(padL + pW - pw / 2, curX));
        curXPill = drawPill(ctx, pxC, H - bot + 13, cTxt, "#214875", "#eef6ff", "center");
      }
      ctx.textBaseline = "middle"; ctx.textAlign = "center";
      if (tRel) {
        ctx.font = "600 10.5px system-ui"; ctx.fillStyle = "#a8c6e8";
        for (const { tm, ds } of tRel.ticks) {
          const xx = xOf(tm);
          if (xx < padL + 16 || xx > padL + pW - 16) continue;
          if (curXPill && xx > curXPill.x0 - 24 && xx < curXPill.x1 + 24) continue;
          ctx.fillText(fmtRelTime(ds), xx, H - bot + 13);
        }
      } else {
        ctx.font = "10.5px system-ui"; ctx.fillStyle = "#8fa6c2";
        for (const tm of tAbs.ticks) {
          const xx = xOf(tm);
          if (xx < padL + 16 || xx > padL + pW - 16) continue;
          const sK = fmtKstFull(tm);
          ctx.fillText(tAbs.step < 86400 ? sK.slice(5, 16) : sK.slice(5, 10), xx, H - bot + 13);
        }
      }

      const tip = document.getElementById("bgbExpTip");
      if (hovering) {
        const i = this._hoverIdx, b = bars[i], eq = eqArr[i] || { equity: 1000, gross: 0 }, w = wt[i] || 0;
        ctx.save(); ctx.strokeStyle = "rgba(200,225,255,0.28)"; ctx.setLineDash([3, 3]); ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(curX, yP); ctx.lineTo(curX, yE + eH); ctx.stroke();
        if (refPy >= yP && refPy <= yP + pH) {
          ctx.strokeStyle = inP1 ? "rgba(111,207,254,0.42)" : "rgba(200,225,255,0.14)";
          ctx.beginPath(); ctx.moveTo(padL, refPy); ctx.lineTo(padL + pW, refPy); ctx.stroke();
        }
        if (refEy >= yE && refEy <= yE + eH) {
          ctx.strokeStyle = inP3 ? "rgba(111,207,254,0.42)" : "rgba(200,225,255,0.14)";
          ctx.beginPath(); ctx.moveTo(padL, refEy); ctx.lineTo(padL + pW, refEy); ctx.stroke();
        }
        ctx.restore();
        ctx.font = "10.5px system-ui";
        if (refPy >= yP + 6 && refPy <= yP + pH - 6) drawPill(ctx, padL + pW + 3, refPy, `${fmtPx(refP)}  0%`, inP1 ? "#214875" : "#182b42", "#eef6ff", "left");
        if (refEy >= yE + 6 && refEy <= yE + eH - 6) drawPill(ctx, padL + pW + 3, refEy, `${refE.toFixed(0)}  0%`, inP3 ? "#214875" : "#182b42", "#eef6ff", "left");

        if (tip) {
          const curDiff = inP1 && b.close > 0 ? ` · Cursor ${fmtPx(refP)} (<span class="${refP >= b.close ? "g" : "r"}">${fmtRelPct(refP, b.close)}</span> vs close)` : "";
          let html = `<b>${fmtKstFull(curS)}</b> · ${this.selectedSymbol} ${fmtPx(b.close)}${curDiff} · Wt <b class="${w > 0 ? "g" : w < 0 ? "r" : ""}">${(w * 100).toFixed(1)}%</b> · Gross <b class="${eq.gross >= 4 ? "a" : "b"}">${Number(eq.gross).toFixed(2)}×</b> · Eq <b class="b">${Number(eq.equity).toFixed(1)} USDT</b>`;
          if (this._hoverLeg >= 0) {
            const tr = legs[this._hoverLeg];
            const grossUsd = tr.net_pnl_usd + tr.fee_usd;
            const win = tr.net_pnl_usd >= 0;
            html += `<br/>Leg: <b class="${tr.direction > 0 ? "g" : "r"}">${tr.side}</b> ${fmtPx(tr.entry_price)} → ${fmtPx(tr.exit_price)} (${tr.hold_hours}h · ${tr.exit_reason}) · P(real) ${tr.p_real != null ? (tr.p_real * 100).toFixed(1) + "%" : "—"} · Before fee <b class="${grossUsd >= 0 ? "g" : "r"}">${grossUsd >= 0 ? "+" : ""}${grossUsd.toFixed(2)} USDT</b> · Fee <span class="a">-${tr.fee_usd.toFixed(2)}</span> · After fee <b class="${win ? "g" : "r"}">${tr.net_pnl_usd >= 0 ? "+" : ""}${tr.net_pnl_usd.toFixed(2)} USDT</b> (${fmtPct(tr.gross_return_pct)} price)`;
          }
          tip.innerHTML = html;
        }
      } else if (tip) {
        tip.textContent = "Hover chart for cursor-anchored % & Δt gridlines and before/after-fee leg breakdown · drag to pan · scroll to zoom · double-click to reset.";
      }
    }

    _renderPositionCount() {
      const count = document.getElementById("bgbCntPos");
      if (count) count.textContent = this._verifiedAccount() ? String(this.accountSnapshot.account.positions.length) : "—";
    }

    renderSubTable() {
      const body = document.getElementById("bgbSubBody");
      const meta = document.getElementById("bgbSubMeta");
      const rep = this.replayPayload;
      const st = this.statusPayload;
      const sigs = rep?.entry_signals || [];
      const trades = [...(rep?.open_trades || []), ...((rep?.trades || []).slice().reverse())];
      const snapshot = this.accountSnapshot;
      const exPos = snapshot?.account?.positions || [];
      const logs = st?.events || [];

      const setTxt = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = String(v); };
      setTxt("bgbCntSig", sigs.length);
      setTxt("bgbCntTrd", trades.length);
      this._renderPositionCount();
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
            <td><code>${esc(s.model_set)}</code>${s.setup ? " · "+esc(s.setup) : ""}</td>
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
        if (!this._verifiedAccount()) {
          body.innerHTML = '<p style="padding:12px;color:#64748b;font-size:12px;">Refresh to verify current positions.</p>';
          return;
        }
        if (!exPos.length) {
          body.innerHTML = '<p style="padding:12px;color:#64748b;font-size:12px;">No open Binance Futures positions.</p>';
          return;
        }
        const botPos = snapshot.positions || {};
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
              <td><span class="${badgeClass(owned ? "PASS" : "OFF")}">${owned ? strategyName(snapshot.strategy_id) : "OTHER"}</span></td>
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
