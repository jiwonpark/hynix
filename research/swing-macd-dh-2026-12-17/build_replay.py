"""Build self-contained offline replay.html for ETH MACD dH sign-change study."""
import base64
import json
from pathlib import Path
import pandas as pd

BASE = Path(__file__).resolve().parent
gz_bytes = (BASE / "eth_replay_data.json.gz").read_bytes()
b64_data = base64.b64encode(gz_bytes).decode("ascii")
eth_df = pd.read_csv(BASE / "eth_results.csv")
eth_json = eth_df.round(4).to_json(orient="records")

port_df = pd.read_csv(BASE / "port_summary.csv.gz")
port_base = port_df[port_df.case == "base"].round(2).to_json(orient="records")
bounds_df = pd.read_csv(BASE / "port_bounds.csv").round(2).to_json(orient="records")

HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>ETH · MACD h-diff (dH) Sign-Change Replay</title>
<style>
  :root {
    --bg: #08101c; --panel: #0e1827; --border: #203147; --text: #e2edf8;
    --muted: #8ea5bf; --up: #22c55e; --dn: #ef4444; --accent: #38bdf8;
    --warn: #f59e0b; --up-dim: rgba(34,197,94,0.35); --dn-dim: rgba(239,68,68,0.35);
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--text); font: 13px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  main { max-width: 1520px; margin: 0 auto; padding: 16px 20px 32px; }
  .eyebrow { font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
  h1 { margin: 4px 0 4px; font-size: 24px; font-weight: 650; }
  .sub { color: var(--muted); font-size: 12px; margin-bottom: 14px; }
  .bar { display: flex; flex-wrap: wrap; gap: 8px 12px; align-items: center; background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; margin-bottom: 12px; }
  .bar label { display: flex; align-items: center; gap: 6px; color: var(--muted); font-size: 12px; }
  select, button { background: #132236; color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 5px 10px; font-size: 12px; cursor: pointer; }
  button:hover, select:hover { border-color: #42648c; }
  button.active { background: #1e3a5f; border-color: var(--accent); color: #e0f2fe; }
  .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 10px; margin-bottom: 12px; }
  .kpi { background: var(--panel); border: 1px solid var(--border); border-radius: 8px; padding: 9px 12px; }
  .kpi .k { font-size: 11px; color: var(--muted); }
  .kpi .v { font-size: 18px; font-weight: 650; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; margin-top: 2px; }
  .pos { color: var(--up); } .neg { color: var(--dn); } .neu { color: var(--muted); }
  .chart-card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; margin-bottom: 14px; }
  .chart-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; padding: 8px 12px; border-bottom: 1px solid var(--border); font-size: 12px; }
  .readout { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; color: #c7d9ec; font-size: 11.5px; }
  canvas { display: block; width: 100%; cursor: crosshair; }
  .hint { padding: 6px 12px; font-size: 11px; color: var(--muted); border-top: 1px solid var(--border); display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
  .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
  @media (max-width: 960px) { .grid2 { grid-template-columns: 1fr; } }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
  .card h2 { margin: 0; padding: 10px 12px; font-size: 13px; border-bottom: 1px solid var(--border); }
  table { width: 100%; border-collapse: collapse; font-size: 11.5px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
  th, td { padding: 5px 8px; border-bottom: 1px solid #172538; text-align: right; white-space: nowrap; }
  th:first-child, td:first-child { text-align: left; }
  th { color: var(--muted); font-weight: 500; }
  tr.click { cursor: pointer; } tr.click:hover { background: #14243a; }
  tr.sel { background: #18304d; }
  .wrap { overflow-x: auto; }
  #loading { padding: 48px; text-align: center; color: var(--muted); }
</style>
</head>
<body>
<main>
  <div class="eyebrow">ETHUSDT · Historical replay · MACD(12, 26, 9) histogram diff · 5× cap · 365 days</div>
  <h1>ETH · MACD <code>dH</code> sign-change replay</h1>
  <div class="sub">
    Fixed rules · No RL or NN · Exact 249-bar rolling EMA(12, 26, 9) (<code>swing-defaults/macd.so</code>) · Minimum lot (~20 USDT, 0.001 ETH step) · 1m delay · 0.05% fee/side · Signed funding.
    <strong>Note:</strong> 0 / 90 six-market portfolio comparisons passed; 0 / 15 ETH rules were positive across all four windows (30/90/365/700d).
  </div>

  <div class="bar">
    <label>Rule
      <select id="sel-rule">
        <option value="dh" selected>dh — reverse on every dH sign change</option>
        <option value="dh_turn">dh_turn — flip up only H&lt;0, down only H&gt;0</option>
        <option value="hzero">hzero — H zero-cross (control)</option>
      </select>
    </label>
    <label>Interval
      <select id="sel-tf">
        <option value="1h">1h</option>
        <option value="4h" selected>4h</option>
        <option value="1D">1D</option>
      </select>
    </label>
    <label>Feed
      <select id="sel-feed">
        <option value="spot" selected>ETH spot</option>
        <option value="perp">ETH perp</option>
      </select>
    </label>
    <div style="display:flex;gap:5px;margin-left:auto;flex-wrap:wrap">
      <button id="z-30">Last 30d</button>
      <button id="z-90" class="active">Last 90d</button>
      <button id="z-365">Full 365d</button>
      <button id="t-prev">◀ Prev trade</button>
      <button id="t-next">Next trade ▶</button>
    </div>
  </div>

  <div class="kpis" id="kpis"></div>

  <div class="chart-card">
    <div class="chart-head">
      <strong id="chart-title">Loading replay data…</strong>
      <span class="readout" id="readout">Hover chart to inspect candle, H, dH, and equity</span>
    </div>
    <div id="loading">Decompressing embedded gzipped replay data…</div>
    <canvas id="cv" style="height: 600px; display: none;"></canvas>
    <div class="hint">
      <span><span style="color:var(--up)">▲</span> Long signal (dH/rule flip up) · <span style="color:var(--dn)">▼</span> Short signal (flip down) · Dashed lines connect simulated entry → exit</span>
      <span>Scroll to zoom · Drag to pan · Double-click to reset 365d</span>
    </div>
  </div>

  <div class="grid2">
    <div class="card">
      <h2>ETH single-asset · All 5 intervals × 3 rules (Spot, 365d, min lot)</h2>
      <div class="wrap"><table id="tbl-eth"></table></div>
    </div>
    <div class="card">
      <h2>Six-market portfolio · Base cost (1m / 5bp, 25% share) &amp; Block-22 cap</h2>
      <div class="wrap"><table id="tbl-port"></table></div>
    </div>
  </div>
</main>

<script>
const B64 = "__B64__";
const ETH_ROWS = __ETH_JSON__;
const PORT_ROWS = __PORT_JSON__;
const BOUNDS = __BOUNDS_JSON__;

let DB = null;
const S = { rule: 'dh', tf: '4h', feed: 'spot', i0: 0, i1: 0, hover: -1, tradeIdx: -1, drag: null };

function fmtKST(relMin) {
  const d = new Date((DB.base_min + relMin + 540) * 60000);
  const p = n => String(n).padStart(2, '0');
  return `${d.getUTCFullYear()}-${p(d.getUTCMonth()+1)}-${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`;
}
function fmtPct(v) { return (v >= 0 ? '+' : '') + v.toFixed(2) + '%'; }
function fmtUsd(v) { return (v >= 0 ? '+' : '') + v.toFixed(2); }
function cls(v) { return v > 0 ? 'pos' : v < 0 ? 'neg' : 'neu'; }

async function unpack() {
  const bin = atob(B64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const ds = new DecompressionStream('gzip');
  const stream = new Blob([bytes]).stream().pipeThrough(ds);
  const txt = await new Response(stream).text();
  return JSON.parse(txt);
}

function getFrame() { return DB.frames[`${S.feed}_${S.tf}`]; }
function getTrades() { return DB.trades[`${S.feed}_${S.tf}_${S.rule}`] || []; }
function getSignals() { return DB.signals[`${S.feed}_${S.tf}_${S.rule}`] || []; }

function setZoomDays(days) {
  const fr = getFrame();
  const n = fr.t.length;
  const endM = fr.t[n - 1];
  const target = endM - days * 1440;
  let lo = 0;
  while (lo < n - 10 && fr.t[lo] < target) lo++;
  S.i0 = lo; S.i1 = n - 1;
  ['30','90','365'].forEach(d => document.getElementById('z-' + d).classList.toggle('active', Number(d) === days));
  draw();
}

function renderKPIs() {
  const row = ETH_ROWS.find(r => r.feed === S.feed && r.tf === S.tf && r.rule === S.rule && r.days === 365);
  if (!row) return;
  const netUsd = row.ending - 1000;
  const gross = netUsd + row.fees - row.funding;
  const items = [
    ['Net Return (365d)', `<span class="${cls(row.net_pct)}">${fmtPct(row.net_pct)}</span>`],
    ['Ending Equity', `${row.ending.toFixed(2)} USDT`],
    ['Gross Price PnL', `<span class="${cls(gross)}">${fmtUsd(gross)}</span>`],
    ['Fees Paid', `<span class="neg">-${row.fees.toFixed(2)}</span>`],
    ['Closed / Win Rate', `${row.closed} · ${row.win_rate.toFixed(1)}%`],
    ['Max Drawdown', `<span class="neg">${row.max_dd.toFixed(2)}%</span>`],
    ['Signals (▲ / ▼)', `${row.signals_up} / ${row.signals_dn}`],
  ];
  document.getElementById('kpis').innerHTML = items.map(([k,v]) => `<div class="kpi"><div class="k">${k}</div><div class="v">${v}</div></div>`).join('');
  document.getElementById('chart-title').textContent = `${S.feed.toUpperCase()} · ${S.tf} · ${S.rule} (365d · ${getTrades().length} trades)`;
}

function buildTables() {
  const tfs = ['5m','15m','1h','4h','1D'];
  const rules = ['dh','dh_turn','hzero'];
  const rows = [];
  for (const tf of tfs) for (const r of rules) {
    const x = ETH_ROWS.find(q => q.feed === S.feed && q.tf === tf && q.rule === r && q.days === 365);
    const x700 = ETH_ROWS.find(q => q.feed === S.feed && q.tf === tf && q.rule === r && q.days === 700);
    if (!x) continue;
    const can = tf === '1h' || tf === '4h' || tf === '1D';
    const sel = tf === S.tf && r === S.rule;
    const gross = (x.ending - 1000) + x.fees - x.funding;
    rows.push(`<tr class="${can?'click':''} ${sel?'sel':''}" ${can?`data-tf="${tf}" data-r="${r}"`:''}>
      <td>${tf} · ${r}</td>
      <td class="${cls(x.net_pct)}">${fmtPct(x.net_pct)}</td>
      <td class="${cls(x700.net_pct)}">${fmtPct(x700.net_pct)}</td>
      <td class="${cls(gross)}">${fmtUsd(gross)}</td>
      <td class="neg">-${x.fees.toFixed(1)}</td>
      <td>${x.closed}</td>
      <td>${x.win_rate.toFixed(1)}%</td>
    </tr>`);
  }
  document.getElementById('tbl-eth').innerHTML = `<thead><tr><th>TF · Rule</th><th>365d %</th><th>700d %</th><th>Gross $</th><th>Fees $</th><th>Closed</th><th>Win %</th></tr></thead><tbody>${rows.join('')}</tbody>`;
  document.querySelectorAll('#tbl-eth tr.click').forEach(tr => tr.addEventListener('click', () => {
    S.tf = tr.dataset.tf; S.rule = tr.dataset.r;
    document.getElementById('sel-tf').value = S.tf;
    document.getElementById('sel-rule').value = S.rule;
    onChange(true);
  }));

  const bMap = Object.fromEntries(BOUNDS.map(b => [b.rule, b]));
  const prows = PORT_ROWS.filter(r => r.rule.endsWith('_g1')).sort((a,b) => a.month_loss - b.month_loss).map(r => {
    const bk = r.rule.replace(/_g1$/, '');
    const br = bMap[bk];
    const cap = br ? `${br.limit.toFixed(0)} ${br.excluded ? '✗' : '✓'}` : '—';
    return `<tr>
      <td>${r.rule}</td>
      <td class="${cls(r.older)}">${r.older.toFixed(1)}%</td>
      <td class="${cls(r.middle)}">${r.middle.toFixed(1)}%</td>
      <td class="${cls(r.recent)}">${r.recent.toFixed(1)}%</td>
      <td class="neg">${r.worst_dd.toFixed(1)}%</td>
      <td>${r.month_loss}</td>
      <td class="${br && br.excluded ? 'neg' : 'pos'}">${cap}</td>
    </tr>`;
  });
  document.getElementById('tbl-port').innerHTML = `<thead><tr><th>Rule (1× g1)</th><th>Older</th><th>Middle</th><th>Recent</th><th>DD</th><th>Loss Mo</th><th>B22 Cap</th></tr></thead><tbody>${prows.join('')}</tbody>`;
}

function draw() {
  if (!DB) return;
  const cv = document.getElementById('cv');
  const dpr = window.devicePixelRatio || 1;
  const rect = cv.getBoundingClientRect();
  if (!rect.width) return;
  cv.width = Math.round(rect.width * dpr);
  cv.height = Math.round(rect.height * dpr);
  const ctx = cv.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const W = rect.width, H = rect.height;
  ctx.clearRect(0, 0, W, H);

  const fr = getFrame();
  const trades = getTrades();
  const sigs = getSignals();
  const i0 = Math.max(0, Math.floor(S.i0));
  const i1 = Math.min(fr.t.length - 1, Math.ceil(S.i1));
  const cnt = Math.max(1, i1 - i0 + 1);

  const padL = 62, padR = 14, pW = W - padL - padR;
  // 4 stacked panes: Price (48%), H (18%), dH (17%), Equity (17%)
  const top = 12, gap = 14, bot = 24, avail = H - top - bot - gap * 3;
  const pH = avail * 0.48, hH = avail * 0.18, dH_H = avail * 0.17, eH = avail * 0.17;
  const yP = top, yH = yP + pH + gap, yD = yH + hH + gap, yE = yD + dH_H + gap;

  const sx = i => padL + ((i - i0 + 0.5) / cnt) * pW;
  const cw = Math.max(1, Math.min(10, (pW / cnt) * 0.68));

  // Price bounds
  let pMin = Infinity, pMax = -Infinity, hMax = 1e-6, dMax = 1e-6;
  for (let i = i0; i <= i1; i++) {
    if (fr.l[i] < pMin) pMin = fr.l[i];
    if (fr.h[i] > pMax) pMax = fr.h[i];
    hMax = Math.max(hMax, Math.abs(fr.hist[i]));
    dMax = Math.max(dMax, Math.abs(fr.dh[i]));
  }
  const pPad = (pMax - pMin) * 0.06 || 1;
  pMin -= pPad; pMax += pPad;
  const syP = v => yP + pH - ((v - pMin) / (pMax - pMin)) * pH;
  const syH = v => yH + hH / 2 - (v / (hMax * 1.1)) * (hH / 2);
  const syD = v => yD + dH_H / 2 - (v / (dMax * 1.1)) * (dH_H / 2);

  // Build cumulative equity at trade close times
  const eqPts = [[fr.t[0], 1000]];
  let eq = 1000;
  for (const tr of trades) { eq += tr[5]; eqPts.push([tr[1], eq]); }
  let eMin = 1000, eMax = 1000;
  const t0 = fr.t[i0], t1 = fr.t[i1];
  for (const [tm, ev] of eqPts) {
    if (tm >= t0 && tm <= t1) { eMin = Math.min(eMin, ev); eMax = Math.max(eMax, ev); }
  }
  const ePad = (eMax - eMin) * 0.12 || 5;
  eMin -= ePad; eMax += ePad;
  const syE = v => yE + eH - ((v - eMin) / (eMax - eMin)) * eH;

  // Pane separators & labels
  ctx.font = '11px ui-monospace, SFMono-Regular, Menlo, monospace';
  const drawPane = (yy, hh, label, vTop, vMid, vBot, zeroY) => {
    ctx.strokeStyle = '#18283c'; ctx.lineWidth = 1;
    ctx.strokeRect(padL, yy, pW, hh);
    ctx.fillStyle = '#8ea5bf'; ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    ctx.fillText(label, padL + 6, yy + 3);
    ctx.textAlign = 'right';
    ctx.fillText(vTop, padL - 6, yy + 1);
    if (vMid !== null) { ctx.textBaseline = 'middle'; ctx.fillText(vMid, padL - 6, yy + hh / 2); }
    ctx.textBaseline = 'bottom'; ctx.fillText(vBot, padL - 6, yy + hh);
    if (zeroY !== null) {
      ctx.save(); ctx.setLineDash([3,3]); ctx.strokeStyle = '#334b68';
      ctx.beginPath(); ctx.moveTo(padL, zeroY); ctx.lineTo(padL + pW, zeroY); ctx.stroke();
      ctx.restore();
    }
  };
  drawPane(yP, pH, `ETH ${S.feed} ${S.tf}`, pMax.toFixed(0), ((pMin+pMax)/2).toFixed(0), pMin.toFixed(0), null);
  drawPane(yH, hH, 'MACD Hist (H)', hMax.toFixed(1), '0', (-hMax).toFixed(1), syH(0));
  drawPane(yD, dH_H, 'Hist Diff (dH = H[t] − H[t−1])', dMax.toFixed(1), '0', (-dMax).toFixed(1), syD(0));
  drawPane(yE, eH, 'Equity (USDT, realized)', eMax.toFixed(1), null, eMin.toFixed(1), (1000>=eMin&&1000<=eMax)?syE(1000):null);

  // Candles, H, dH
  for (let i = i0; i <= i1; i++) {
    const x = sx(i);
    const up = fr.c[i] >= fr.o[i];
    ctx.strokeStyle = up ? '#22c55e' : '#ef4444';
    ctx.fillStyle = up ? '#22c55e' : '#ef4444';
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(x, syP(fr.h[i])); ctx.lineTo(x, syP(fr.l[i])); ctx.stroke();
    const yt = syP(Math.max(fr.o[i], fr.c[i])), yb = syP(Math.min(fr.o[i], fr.c[i]));
    ctx.fillRect(x - cw/2, yt, cw, Math.max(1, yb - yt));

    // H bar (bright when rising if >0 or falling if <0, dim when fading)
    const hv = fr.hist[i], dv = fr.dh[i];
    ctx.fillStyle = hv >= 0 ? (dv >= 0 ? '#22c55e' : 'rgba(34,197,94,0.38)') : (dv <= 0 ? '#ef4444' : 'rgba(239,68,68,0.38)');
    const hy0 = syH(0), hy1 = syH(hv);
    ctx.fillRect(x - cw/2, Math.min(hy0, hy1), cw, Math.max(1, Math.abs(hy1 - hy0)));

    // dH bar
    ctx.fillStyle = dv >= 0 ? '#38bdf8' : '#f59e0b';
    const dy0 = syD(0), dy1 = syD(dv);
    ctx.fillRect(x - cw/2, Math.min(dy0, dy1), cw, Math.max(1, Math.abs(dy1 - dy0)));
  }

  // Trade connector lines
  const step = fr.t.length > 1 ? fr.t[1] - fr.t[0] : 240;
  const tx = tm => padL + (((tm - fr.t[i0]) / step + 0.5) / cnt) * pW;
  ctx.lineWidth = 1.2;
  for (let ti = 0; ti < trades.length; ti++) {
    const tr = trades[ti];
    if (tr[1] < t0 || tr[0] > t1) continue;
    ctx.save(); ctx.setLineDash([2,2]);
    ctx.strokeStyle = ti === S.tradeIdx ? '#ffffff' : (tr[5] >= 0 ? 'rgba(34,197,94,0.55)' : 'rgba(239,68,68,0.55)');
    ctx.beginPath(); ctx.moveTo(tx(tr[0]), syP(tr[3])); ctx.lineTo(tx(tr[1]), syP(tr[4])); ctx.stroke();
    ctx.restore();
  }

  // Signal triangles (independent of fills)
  for (const [sm, sd] of sigs) {
    if (sm < t0 || sm > t1) continue;
    const x = tx(sm);
    const bi = Math.round((sm - fr.t[0]) / step);
    if (bi < i0 || bi > i1) continue;
    ctx.fillStyle = sd > 0 ? '#22c55e' : '#ef4444';
    ctx.beginPath();
    if (sd > 0) {
      const y = syP(fr.l[bi]) + 7;
      ctx.moveTo(x, y - 5); ctx.lineTo(x + 4, y + 3); ctx.lineTo(x - 4, y + 3);
    } else {
      const y = syP(fr.h[bi]) - 7;
      ctx.moveTo(x, y + 5); ctx.lineTo(x + 4, y - 3); ctx.lineTo(x - 4, y - 3);
    }
    ctx.closePath(); ctx.fill();
  }

  // Equity step line
  ctx.strokeStyle = '#38bdf8'; ctx.lineWidth = 1.6;
  ctx.beginPath();
  let started = false;
  for (const [tm, ev] of eqPts) {
    const x = Math.max(padL, Math.min(padL + pW, tx(tm)));
    const y = syE(ev);
    if (!started) { ctx.moveTo(x, y); started = true; } else { ctx.lineTo(x, y); }
  }
  ctx.stroke();

  // X-axis labels
  ctx.fillStyle = '#8ea5bf'; ctx.textBaseline = 'top';
  for (let k = 0; k <= 5; k++) {
    const ii = Math.min(i1, Math.round(i0 + (k / 5) * (i1 - i0)));
    ctx.textAlign = k === 0 ? 'left' : k === 5 ? 'right' : 'center';
    ctx.fillText(fmtKST(fr.t[ii]).slice(0, 10), sx(ii), H - bot + 6);
  }

  // Hover crosshair
  if (S.hover >= i0 && S.hover <= i1) {
    const x = sx(S.hover);
    ctx.save(); ctx.setLineDash([2,2]); ctx.strokeStyle = 'rgba(226,237,248,0.45)';
    ctx.beginPath(); ctx.moveTo(x, yP); ctx.lineTo(x, yE + eH); ctx.stroke();
    ctx.restore();
  }
}

function onChange(resetZoom) {
  renderKPIs();
  buildTables();
  S.tradeIdx = -1;
  if (resetZoom) setZoomDays(90); else draw();
}

const cv = document.getElementById('cv');
cv.addEventListener('wheel', ev => {
  ev.preventDefault();
  if (!DB) return;
  const fr = getFrame();
  const rect = cv.getBoundingClientRect();
  const frac = Math.max(0, Math.min(1, (ev.clientX - rect.left - 62) / (rect.width - 76)));
  const span = S.i1 - S.i0;
  const nspan = Math.max(20, Math.min(fr.t.length - 1, span * (ev.deltaY > 0 ? 1.2 : 0.82)));
  const mid = S.i0 + frac * span;
  S.i0 = Math.max(0, mid - frac * nspan);
  S.i1 = Math.min(fr.t.length - 1, S.i0 + nspan);
  ['30','90','365'].forEach(d => document.getElementById('z-' + d).classList.remove('active'));
  draw();
}, { passive: false });

cv.addEventListener('mousedown', ev => { S.drag = { x: ev.clientX, i0: S.i0, i1: S.i1 }; });
window.addEventListener('mouseup', () => { S.drag = null; });
cv.addEventListener('mousemove', ev => {
  if (!DB) return;
  const fr = getFrame();
  const rect = cv.getBoundingClientRect();
  const pW = rect.width - 76;
  if (S.drag) {
    const dx = ev.clientX - S.drag.x;
    const span = S.drag.i1 - S.drag.i0;
    const shift = -(dx / pW) * span;
    S.i0 = Math.max(0, Math.min(fr.t.length - 1 - span, S.drag.i0 + shift));
    S.i1 = S.i0 + span;
    draw();
    return;
  }
  const frac = (ev.clientX - rect.left - 62) / pW;
  const ii = Math.round(S.i0 + frac * (S.i1 - S.i0));
  if (ii >= 0 && ii < fr.t.length) {
    S.hover = ii;
    document.getElementById('readout').textContent =
      `${fmtKST(fr.t[ii])} KST · O ${fr.o[ii]} H ${fr.h[ii]} L ${fr.l[ii]} C ${fr.c[ii]} · H ${fmtUsd(fr.hist[ii])} · dH ${fmtUsd(fr.dh[ii])}`;
    draw();
  }
});
cv.addEventListener('mouseleave', () => { S.hover = -1; draw(); });
cv.addEventListener('dblclick', () => setZoomDays(365));

document.getElementById('sel-rule').addEventListener('change', e => { S.rule = e.target.value; onChange(false); });
document.getElementById('sel-tf').addEventListener('change', e => { S.tf = e.target.value; onChange(true); });
document.getElementById('sel-feed').addEventListener('change', e => { S.feed = e.target.value; onChange(false); });
document.getElementById('z-30').addEventListener('click', () => setZoomDays(30));
document.getElementById('z-90').addEventListener('click', () => setZoomDays(90));
document.getElementById('z-365').addEventListener('click', () => setZoomDays(365));

function jumpTrade(dir) {
  const trs = getTrades();
  if (!trs.length) return;
  S.tradeIdx = S.tradeIdx < 0 ? (dir < 0 ? trs.length - 1 : 0) : Math.max(0, Math.min(trs.length - 1, S.tradeIdx + dir));
  const tr = trs[S.tradeIdx];
  const fr = getFrame();
  const step = fr.t.length > 1 ? fr.t[1] - fr.t[0] : 240;
  const bi = Math.round((tr[0] - fr.t[0]) / step);
  const half = Math.max(25, Math.round((S.i1 - S.i0) / 2));
  S.i0 = Math.max(0, bi - half); S.i1 = Math.min(fr.t.length - 1, S.i0 + half * 2);
  document.getElementById('readout').textContent =
    `Trade #${S.tradeIdx+1}/${trs.length} · ${tr[2]>0?'LONG':'SHORT'} · ${fmtKST(tr[0])} @ ${tr[3]} → ${fmtKST(tr[1])} @ ${tr[4]} · Net ${fmtUsd(tr[5])} USDT${tr[6]?' (OPEN)':''}`;
  draw();
}
document.getElementById('t-prev').addEventListener('click', () => jumpTrade(-1));
document.getElementById('t-next').addEventListener('click', () => jumpTrade(1));
window.addEventListener('resize', draw);

unpack().then(data => {
  DB = data;
  document.getElementById('loading').style.display = 'none';
  cv.style.display = 'block';
  onChange(true);
});
</script>
</body>
</html>
"""

out = HTML.replace("__B64__", b64_data, 1).replace("__ETH_JSON__", eth_json, 1).replace("__PORT_JSON__", port_base, 1).replace("__BOUNDS_JSON__", bounds_df, 1)
(BASE / "replay.html").write_text(out, encoding="utf-8")
js = out.rsplit("<script>", 1)[1].split("</script>", 1)[0]
(BASE / "_check_replay.js").write_text(js, encoding="utf-8")
print("Wrote replay.html:", len(out), "bytes")
