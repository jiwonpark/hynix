"""Build self-contained Oracle-vs-Strategy interactive replay.html for Iteration 1,
packing EXACT trim.so 6-coin hourly portfolio equity curves and ETH hourly weights
overlaid with ETH ZigZag(2%) ex-post oracle waves (recent 360d).
"""
import base64
import gzip
import importlib.util
import json
import math
import os
import sys
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
STUDY_ROOT = Path(os.environ.get("STUDY_ROOT", "/Users/jiwon/.codex/visualizations/2026/09/12/01a09336-83b7-71c3-9d86-4ee240caeb60"))
RESEARCH_ROOT = os.environ.get("RESEARCH_ROOT", "/private/tmp/macd-spans-20261214.zRxTUU/transitions/pivots/capture/predictors/research")
os.chdir(RESEARCH_ROOT)
_dirs = "joint-scenarios balanced-execution signal-capacity trim-floor persistence barrier-time side-prints inventory-cost market-curvature step-orders volume-balance alignment-effect spot-leads activity-exit broad-transfer turnover-transfer cash-direction peer-disagreement pressure-return thresholds phases reversal defaults exposure prints exercise bursts decision extremes reserve race ladder roundtrip taker footprint fill-risk eth quick scale approach magnitude recurrent policy rebalance confirmation crossings duration defer cash-cost retrace activity tail capacity days discovery cascades offsets matching ranks order cadence resting attribution denominations clock exits slices events".split()
sys.path[:0] = [f"{STUDY_ROOT}/swing-{d}" for d in _dirs] + [f"{STUDY_ROOT}/swing", "."]

import safety as s
import travel

sys.path.insert(0, str(BASE))
import soi_run as soi

_spec = importlib.util.spec_from_file_location("cap_strict", STUDY_ROOT / "swing-signal-capacity" / "strict.py")
cap_strict = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cap_strict)

bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()
def col(fn): return np.column_stack([fn(j) for j in range(6)])
s_atsl_full = col(lambda j: soi.always_tsl_nc(CL[:, j], dboth_h[:, j], vol_24[:, j], 2.0, 24, z24h[:, j], 1.0))
s_wave_full = col(lambda j: soi.wave_ema(CL[:, j], dboth_h[:, j], vol_24[:, j], ema4[:, j], ema12[:, j], z24h[:, j], 1.5, 1.0))

z_rec = None; first_r = None
for w, first, z in s.accounts():
    if w == "recent":
        z_rec = z; first_r = first; break
    del z
assert z_rec is not None
n = len(z_rec) - 1
mark = s.prices("recent", n); b = s.tape("recent", z_rec)

t4, r4, v4 = cap_strict.sample("recent", first_r, z_rec, b, False)
h_room4 = cap_strict.schedule(v4, r4, "room", "risk", "wait")
h_agree4 = cap_strict.schedule(v4, r4, "agree", "risk", "wait")

t1 = np.arange((-first_r) % 60, n - 6, 60, dtype="i8")
ix1 = bt.searchsorted(first_r + t1, "right") - 1
tr_ts, _, tr_risk = travel.data("recent")
ir = tr_ts.searchsorted(t1, side="right") - 1
r1 = np.zeros((len(t1), 6, 2), dtype="f8")
ok_r = ir >= 0; r1[ok_r] = tr_risk[ir[ok_r]]

def make_rsize(sg, mult=1.0):
    al = np.where(sg > 0, r1[:, :, 0], np.where(sg < 0, r1[:, :, 1], 0.0))
    return soi.cap_gross(soi.freeze_weights(sg, sg * al * (mult / 3.0)), 3.0)

h_atsl_rs = make_rsize(s_atsl_full[ix1], 1.0)
h_wave_rs = make_rsize(s_wave_full[ix1], 1.0)
tu = np.unique(np.r_[t1, t4]).astype("i8")
u_atsl = soi.align_ffill(t1, h_atsl_rs, tu)
u_room = soi.align_ffill(t4, h_room4, tu)
u_agree = soi.align_ffill(t4, h_agree4, tu)

picks = [
    ("agree_risk_2x", "Agree Risk 2× (ridge+fix · 5.45% cap, Calmar 2.23)", t4, soi.cap_gross(2.0 * h_agree4, 3.5)),
    ("blend_agree_room_add", "Agree + 0.5 Room (3.95% cap, Calmar 1.99)", tu, soi.cap_gross(u_agree + 0.5 * u_room, 3.5)),
    ("room_1h_2x", "Room 4h 2× (fixed · 4.61% cap, 3.35% 3-win)", t4, soi.cap_gross(2.0 * h_room4, 3.5)),
    ("room_plus_atsl_add", "Room + ATSL-nc24 (fixed · 3.53% cap, Calmar 1.67)", tu, soi.cap_gross(u_room + u_atsl, 3.5)),
    ("agree_risk", "Agree Risk 1× (ridge+fix · 2.74% cap, Calmar 1.88)", t4, np.ascontiguousarray(h_agree4)),
    ("room_alone", "Room 4h 1× (fixed · 2.52% cap, Calmar 1.75)", t4, np.ascontiguousarray(h_room4)),
    ("atsl_nc24_10_rsize", "ATSL-nc24 rsize (fixed · 1.16% cap, Calmar 1.14)", t1, h_atsl_rs),
    ("wave_ema_tsl15_rsize", "EMA4/12 + TSL1.5 rsize (fixed · 0.88% cap, Calmar 1.12)", t1, h_wave_rs),
]

strats = {}
for key, label, ts, h in picks:
    eq, stats, tr = soi.execute_any(z_rec, ts, h, mark, b, 25, "base", log=True)
    # Sample exact trim.so portfolio equity & gross exposure & ETH weight at t1
    eq_h = eq[t1]
    held_eth = tr[np.maximum(0, t1 - 1), 1] * s.bounds[1, 0]  # ETH contracts * stepSize
    eth_px = z_rec[t1, 1, 3]
    eth_wt = (held_eth * eth_px) / np.maximum(1.0, eq_h)
    gross_h = (np.abs(tr[np.maximum(0, t1 - 1), :6]) * s.bounds[:, 0] * z_rec[t1, :, 3]).sum(axis=1) / np.maximum(1.0, eq_h)
    strats[key] = {
        "label": label,
        "eq": [int(round(v * 10)) for v in eq_h],      # 0.1 USDT
        "ew": [int(round(v * 1000)) for v in eth_wt],  # 0.001 weight
        "gr": [int(round(v * 100)) for v in gross_h],  # 0.01x gross
        "net_pct": round(float(eq[-1] / 1000.0 - 1.0) * 100.0, 2),
        "dd": round(float(stats["stressDD"]), 2),
        "fills": int(stats["fills"]),
    }
    print(f"packed {key}: net={strats[key]['net_pct']:+.2f}% dd={strats[key]['dd']:.2f}%", flush=True)

# ETH 1h OHLC + ZigZag(2%) oracle
eth_c = CL[ix1, 1]
eth_h = np.array([float(z_rec[max(0, m - 59) : m + 1, 1, 1].max()) for m in t1])
eth_l = np.array([float(z_rec[max(0, m - 59) : m + 1, 1, 2].min()) for m in t1])
eth_o = np.r_[eth_c[0], eth_c[:-1]]
_, eth_ora_lg, zz_legs = soi.zigzag_dir_arr(eth_c, 0.02)

bundle = {
    "base_min": int(first_r),
    "t": [int(v) for v in t1],
    "eth": {
        "o": [int(round(v * 100)) for v in eth_o],
        "h": [int(round(v * 100)) for v in eth_h],
        "l": [int(round(v * 100)) for v in eth_l],
        "c": [int(round(v * 100)) for v in eth_c],
        "ora_lg": round(float(eth_ora_lg), 3),
        "zz": [[int(d), int(a), int(b_i), int(round(p0 * 100)), int(round(p1 * 100))] for d, a, b_i, p0, p1 in zz_legs],
    },
    "strats": strats,
}
b64 = base64.b64encode(gzip.compress(json.dumps(bundle, separators=(",", ":")).encode(), compresslevel=6, mtime=0)).decode("ascii")
gap_json = pd.read_csv(BASE / "gap_decomp.csv").to_json(orient="records")
sum_df = pd.read_csv(BASE / "summary.csv.gz")
piv_j = sum_df[sum_df.case == "joint"].set_index("rule")["cagr"]
sb = sum_df[sum_df.case == "base"].sort_values("cap_all_pct", ascending=False).copy()
sb["joint"] = sb.rule.map(piv_j)
sum_json = sb[["rule", "cap_all_pct", "cap_rec_pct", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "month_loss", "be_bp", "grossMax", "joint"]].round(2).to_json(orient="records")
print("Compressed b64 bytes:", len(b64), flush=True)

HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Crypto · Oracle-vs-Strategy Replay (Iteration 1)</title>
<style>
  *{box-sizing:border-box}
  body{margin:0;background:#0a111d;color:#ebeff9;font:14px/1.55 -apple-system,BlinkMacSystemFont,system-ui,sans-serif;font-variant-numeric:tabular-nums}
  main{width:min(1560px,100%);padding:20px clamp(14px,2.6vw,40px) 44px;margin:0 auto}
  .row{display:flex;align-items:center;gap:8px 12px;flex-wrap:wrap}
  .row.wide{justify-content:space-between}
  .label{font-size:11px;letter-spacing:.09em;text-transform:uppercase;color:#8fa6c2}
  h1{margin:4px 0 6px;font-size:clamp(24px,2.2vw,32px);font-weight:700;letter-spacing:-.02em}
  #intro{font-size:13px;color:#b8c9de;margin:0 0 12px;line-height:1.5}
  .green{color:#4cdeac}.red{color:#ff8291}.blue{color:#87d2f2}.dim{color:#93a9c3}.amber{color:#f5b041}
  select,button{background:#111e31;color:#e6eef9;border:1px solid #263952;border-radius:6px;padding:5px 10px;font-size:13px;font-family:inherit;cursor:pointer}
  button[aria-pressed=true]{border-color:#669ebb;background:#203959;color:#bce9fe}
  #plan{background:#101e30;border:1px solid #203149;border-radius:10px;padding:12px 14px;margin:10px 0;font-size:13px}
  .stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;border-top:1px solid #25354b;border-bottom:1px solid #25354b;margin:12px 0;padding:12px 0}
  @media(max-width:720px){.stats{grid-template-columns:1fr 1fr}}
  .stats small{display:block;font-size:12px;color:#93a9c3}
  .stats b{display:block;font-size:clamp(20px,1.9vw,28px);font-weight:700;letter-spacing:-.02em;margin-top:2px}
  .stats span.sub{display:block;font-size:11.5px;color:#8fa6c2;margin-top:1px}
  #explorer{background:#0e1827;border:1px solid #213247;border-radius:10px;padding:14px 15px;margin:12px 0}
  #explorer h2{margin:0;font-size:16px;font-weight:650}
  .chip{display:inline-flex;align-items:center;padding:2px 8px;border-radius:999px;font-size:12px;border:1px solid #243850;background:#101f33;color:#c7d8ec}
  .chip.g{border-color:#266b58;color:#4cdeac;background:#0f2a24}
  .chip.a{border-color:#7a5a1e;color:#f5b041;background:#241c0d}
  #canvasWrap{position:relative;margin-top:6px;border-radius:6px;overflow:hidden;background:#09111e;border:1px solid #1b2a3e}
  #expCanvas{display:block;width:100%;height:700px;cursor:crosshair}
  .card{background:#0e192a;border:1px solid #203149;border-radius:10px;padding:12px 15px;margin:14px 0}
  .card h2{margin:0;font-size:16px}
  .tbl-wrap{overflow-x:auto;margin-top:8px;max-height:380px;overflow-y:auto}
  table{width:100%;border-collapse:collapse;font-size:12px}
  th,td{padding:5px 8px;border-bottom:1px solid #18273b;text-align:right;white-space:nowrap}
  th:first-child,td:first-child,th.l,td.l{text-align:left}
  th{color:#8fa6c2;font-weight:500;position:sticky;top:0;background:#0e1827}
  #loading{padding:64px 20px;text-align:center;color:#93a9c3}
</style>
</head>
<body>
<main>
  <div class="row wide">
    <div class="label">Iteration 1 &nbsp; / &nbsp; Oracle-vs-Strategy Replay &nbsp; · &nbsp; Exact <code>trim.so</code> 6-Coin Equity &nbsp; · &nbsp; Recent 360d</div>
    <span class="chip g">Hit 5.45% recent capture · Calmar 2.23 (+65.3% CAGR)</span>
  </div>
  <h1>Oracle-vs-Strategy Replay · Iteration 1</h1>
  <p id="intro">
    Compare our <b>exact <code>trim.so</code> 6-coin portfolio equity</b> and <code>ETH</code> held weight directly against the <b>ex-post <code>ZigZag(2%)</code> oracle waves</b> (dashed/faint diagonal lines on Pane 1, top alignment strip on Pane 2).
    <b>Note:</b> <code>ZigZag(2%)</code> is an unachievable hindsight ceiling; all 3 windows are in-sample. <code>agree_risk_2x</code> &amp; <code>room_1h_2x</code> use <code>~2.5×–2.7×</code> gross exposure (inside <code>5×</code> cap), so drawdowns scale proportionally.
  </p>

  <div id="plan" class="row">
    <label class="row" style="gap:6px">Strategy (exact <code>trim.so</code>)
      <select id="selStrat"></select>
    </label>
    <label class="row" style="gap:4px;font-size:12px;color:#9db4ce"><input type="checkbox" id="chkZZ" checked /> Show ZigZag(2%) oracle waves</label>
    <label class="row" style="gap:4px;font-size:12px;color:#9db4ce"><input type="checkbox" id="chkCmp" checked /> Compare baseline (<code>atsl_nc24_10_rsize</code>)</label>
  </div>

  <div class="stats" id="stats"></div>

  <section id="explorer">
    <div class="row wide" style="margin-bottom:8px">
      <div class="row">
        <h2 id="expTitle">ETH · Oracle vs Strategy</h2>
        <span class="dim" style="font-size:12px" id="selLine">Hover chart to inspect exact bar values.</span>
      </div>
      <div class="row" style="gap:6px">
        <button id="z14">14d</button>
        <button id="z30">30d</button>
        <button id="z90" aria-pressed="true">90d</button>
        <button id="zAll">Full</button>
      </div>
    </div>
    <div id="canvasWrap">
      <div id="loading">Decompressing exact trim.so equity &amp; ETH oracle…</div>
      <canvas id="expCanvas" style="display:none"></canvas>
    </div>
  </section>

  <section class="card">
    <div class="row wide">
      <h2>Part A · Oracle Gap Decomposition (recent 360d, 6 coins, ZigZag 2% bars)</h2>
      <span class="dim" style="font-size:12px">Notice <code>room_1h_ema</code> = 56.6% hit rate when active (Iteration 2 target!)</span>
    </div>
    <div class="tbl-wrap"><table id="tblGap"></table></div>
  </section>

  <section class="card">
    <div class="row wide">
      <h2>Part B · All 20 rules (sorted by 3-window Oracle Capture %, total oracle log = 76.936)</h2>
      <span class="dim" style="font-size:12px">60 audited <code>base</code> accounts · max err 8.11e-10 USDT</span>
    </div>
    <div class="tbl-wrap"><table id="tblSum"></table></div>
  </section>
</main>

<script>
const B64 = "__B64__";
const GAP = __GAP__;
const SUM = __SUM__;
const GREEN = '#4cdeac', RED = '#ff8291', BLUE = '#6fcffe', AMBER = '#f5b041', MUTED = '#8fa6c2';
const fmtPct = (v, d = 2) => (v >= 0 ? '+' : '') + v.toFixed(d) + '%';
const pCls = v => v > 0 ? 'green' : v < 0 ? 'red' : 'dim';

let DB = null;
const S = { strat: 'agree_risk_2x', showZZ: true, showCmp: true, tL: 0, tR: 1, hover: -1, drag: null, geom: null };

function fmtKST(rm) {
  const d = new Date((DB.base_min + rm + 540) * 60000), p = n => String(n).padStart(2, '0');
  return `${d.getUTCFullYear()}-${p(d.getUTCMonth()+1)}-${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`;
}

async function unpack() {
  const bin = atob(B64), bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const raw = JSON.parse(await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).text());
  for (const k of ['o','h','l','c']) raw.eth[k] = raw.eth[k].map(v => v * 0.01);
  for (const st of Object.values(raw.strats)) {
    st.eq = st.eq.map(v => v * 0.1);
    st.ew = st.ew.map(v => v * 0.001);
    st.gr = st.gr.map(v => v * 0.01);
  }
  const odir = new Int8Array(raw.t.length);
  for (const [d, a, b] of raw.eth.zz) for (let i = a; i < b; i++) odir[i] = d;
  raw.eth.odir = odir;
  return raw;
}

function renderStats() {
  const st = DB.strats[S.strat];
  const row = SUM.find(r => r.rule === S.strat) || {};
  document.getElementById('stats').innerHTML = `
    <div><small>Recent 360d (6-coin <code>trim.so</code>)</small><b class="${pCls(st.net_pct)}">${fmtPct(st.net_pct)}</b><span class="sub">1,000 → ${(1000*(1+st.net_pct/100)).toFixed(0)} USDT · ${st.fills.toLocaleString()} fills</span></div>
    <div><small>Oracle Capture % (recent / 3-win)</small><b class="amber">${(row.cap_rec_pct||0).toFixed(2)}%</b><span class="sub">3-window: ${(row.cap_all_pct||0).toFixed(2)}% · 3-win CAGR ${fmtPct(row.cagr||0)}</span></div>
    <div><small>Worst DD (3-win stress) &amp; Calmar</small><b class="red">${(row.worst_dd||0).toFixed(2)}%</b><span class="sub">Calmar <strong style="color:#e6edf3">${(row.calmar||0).toFixed(2)}</strong> · ${row.month_loss||0} losing mo</span></div>
    <div><small>Peak gross &amp; 10 bp stress</small><b class="blue">${(row.grossMax||0).toFixed(2)}×</b><span class="sub">BE fee ${(row.be_bp||0).toFixed(1)} bp · Joint ${fmtPct(row.joint||0)}</span></div>
  `;
  document.getElementById('expTitle').textContent = `ETH · ${st.label}`;
}

function setZoom(days) {
  const t = DB.t, end = t[t.length - 1];
  S.tR = end; S.tL = Math.max(t[0], end - days * 1440);
  [['z14',14],['z30',30],['z90',90],['zAll',360]].forEach(([id, d]) => document.getElementById(id).setAttribute('aria-pressed', String(d === days)));
  draw();
}

function draw() {
  const cv = document.getElementById('expCanvas'), rect = cv.getBoundingClientRect();
  if (!rect.width || !DB) return;
  const dpr = window.devicePixelRatio || 1;
  cv.width = Math.round(rect.width * dpr); cv.height = Math.round(rect.height * dpr);
  const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const W = rect.width, H = rect.height; ctx.clearRect(0, 0, W, H);

  const t = DB.t, eth = DB.eth, st = DB.strats[S.strat], cmp = DB.strats['atsl_nc24_10_rsize'], step = 60;
  const padL = 12, padR = 72, top = 8, bot = 24, gap = 8;
  const pW = W - padL - padR, pH = 380, aH = 84, eH = H - top - pH - aH - 2 * gap - bot;
  const yP = top, yA = yP + pH + gap, yE = yA + aH + gap;
  const tL = S.tL, tR = S.tR, span = Math.max(60, tR - tL);
  const xOf = m => padL + ((m - tL) / span) * pW, mOf = x => tL + ((x - padL) / pW) * span;
  const i0 = Math.max(0, Math.floor((tL - t[0]) / step) - 1), i1 = Math.min(t.length - 1, Math.ceil((tR - t[0]) / step) + 1);
  S.geom = { padL, pW, xOf, mOf };

  let pMin = Infinity, pMax = -Infinity, eMin = Infinity, eMax = -Infinity, wMax = 0.25;
  for (let i = i0; i <= i1; i++) {
    if (eth.l[i] < pMin) pMin = eth.l[i]; if (eth.h[i] > pMax) pMax = eth.h[i];
    if (st.eq[i] < eMin) eMin = st.eq[i]; if (st.eq[i] > eMax) eMax = st.eq[i];
    if (S.showCmp) { if (cmp.eq[i] < eMin) eMin = cmp.eq[i]; if (cmp.eq[i] > eMax) eMax = cmp.eq[i]; }
    wMax = Math.max(wMax, Math.abs(st.ew[i]));
  }
  const pPad = (pMax - pMin) * 0.08 || 1; pMin -= pPad; pMax += pPad;
  const ePad = (eMax - eMin) * 0.10 || 10; eMin -= ePad; eMax += ePad;
  const py = v => yP + pH - ((v - pMin) / (pMax - pMin)) * pH;
  const ay = v => yA + aH / 2 - (v / (wMax * 1.25)) * (aH / 2 - 10);
  const ey = v => yE + eH - ((v - eMin) / (eMax - eMin)) * eH;
  const clip = (yy, hh) => { ctx.save(); ctx.beginPath(); ctx.rect(padL, yy, pW, hh); ctx.clip(); };

  // Pane 1: ETH price + strategy direction tint + ZigZag(2%) oracle overlay
  clip(yP, pH);
  for (let i = i0; i <= i1; i++) {
    const sg = Math.sign(st.ew[i]); if (!sg) continue;
    ctx.fillStyle = sg > 0 ? 'rgba(76,222,172,0.06)' : 'rgba(255,130,145,0.06)';
    ctx.fillRect(xOf(t[i] - step), yP, Math.max(1, xOf(t[i]) - xOf(t[i] - step) + 0.5), pH);
  }
  const cw = Math.max(1, (step / span) * pW * 0.7);
  for (let i = i0; i <= i1; i++) {
    const xc = xOf(t[i] - step / 2), up = eth.c[i] >= eth.o[i];
    ctx.strokeStyle = up ? 'rgba(46,184,134,0.65)' : 'rgba(224,90,104,0.65)';
    ctx.fillStyle = ctx.strokeStyle; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(xc, py(eth.h[i])); ctx.lineTo(xc, py(eth.l[i])); ctx.stroke();
    ctx.fillRect(xc - cw / 2, py(Math.max(eth.o[i], eth.c[i])), cw, Math.max(1, Math.abs(py(eth.o[i]) - py(eth.c[i]))));
  }
  if (S.showZZ) {
    ctx.save(); ctx.lineWidth = 1.6; ctx.setLineDash([4, 3]);
    for (const [d, a, b, p0, p1] of eth.zz) {
      if (t[b] < tL || t[a] > tR) continue;
      ctx.strokeStyle = d > 0 ? 'rgba(76,222,172,0.72)' : 'rgba(255,130,145,0.72)';
      ctx.beginPath(); ctx.moveTo(xOf(t[a]), py(p0 * 0.01)); ctx.lineTo(xOf(t[b]), py(p1 * 0.01)); ctx.stroke();
    }
    ctx.restore();
  }
  // ETH held-direction transition markers (▲ long, ▼ short, ◆ flat)
  {
    const visBars = i1 - i0 + 1;
    const ms = visBars > 3500 ? 3.5 : visBars > 1200 ? 4.5 : 5.5;
    ctx.save(); ctx.lineWidth = 1; ctx.strokeStyle = '#070e18';
    for (let i = Math.max(1, i0); i <= i1; i++) {
      const prev = Math.sign(st.ew[i - 1]), cur = Math.sign(st.ew[i]);
      if (cur === prev) continue;
      const xm = xOf(t[i]);
      ctx.beginPath();
      if (cur > 0) {
        const ym = Math.min(yP + pH - 6, py(eth.l[i]) + ms + 3);
        ctx.fillStyle = GREEN;
        ctx.moveTo(xm, ym - ms); ctx.lineTo(xm - ms, ym + ms); ctx.lineTo(xm + ms, ym + ms); ctx.closePath();
      } else if (cur < 0) {
        const ym = Math.max(yP + 18, py(eth.h[i]) - ms - 3);
        ctx.fillStyle = RED;
        ctx.moveTo(xm, ym + ms); ctx.lineTo(xm - ms, ym - ms); ctx.lineTo(xm + ms, ym - ms); ctx.closePath();
      } else {
        const ym = py(eth.c[i]);
        ctx.fillStyle = AMBER;
        ctx.moveTo(xm, ym - ms * 0.85); ctx.lineTo(xm + ms * 0.85, ym); ctx.lineTo(xm, ym + ms * 0.85); ctx.lineTo(xm - ms * 0.85, ym); ctx.closePath();
      }
      ctx.fill(); ctx.stroke();
    }
    ctx.restore();
  }
  ctx.restore();

  // Pane 2: ETH held weight + Oracle (top) vs Strategy (bottom) alignment strips
  clip(yA, aH);
  const a0 = ay(0);
  for (let i = i0; i <= i1; i++) {
    const x0 = xOf(t[i] - step), bw = Math.max(1, xOf(t[i]) - x0 + 0.5);
    const od = eth.odir[i], sd = Math.sign(st.ew[i]);
    if (od) { ctx.fillStyle = od > 0 ? GREEN : RED; ctx.fillRect(x0, yA + 1, bw, 5); }
    if (sd) { ctx.fillStyle = sd > 0 ? GREEN : RED; ctx.fillRect(x0, yA + aH - 6, bw, 5); }
    const wv = st.ew[i];
    if (wv) {
      const y1 = ay(wv);
      ctx.fillStyle = sd === od ? 'rgba(76,222,172,0.55)' : 'rgba(255,130,145,0.45)';
      ctx.fillRect(x0, Math.min(a0, y1), bw, Math.max(1, Math.abs(y1 - a0)));
    }
  }
  ctx.restore();

  // Pane 3: Exact trim.so 6-coin portfolio equity
  clip(yE, eH);
  if (S.showCmp && S.strat !== 'atsl_nc24_10_rsize') {
    ctx.strokeStyle = 'rgba(147,169,195,0.55)'; ctx.lineWidth = 1.2; ctx.setLineDash([4, 3]); ctx.beginPath();
    for (let i = i0; i <= i1; i++) { const x = xOf(t[i]), y = ey(cmp.eq[i]); i === i0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y); }
    ctx.stroke(); ctx.setLineDash([]);
  }
  ctx.strokeStyle = BLUE; ctx.lineWidth = 1.8; ctx.beginPath();
  for (let i = i0; i <= i1; i++) { const x = xOf(t[i]), y = ey(st.eq[i]); i === i0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y); }
  ctx.stroke();
  ctx.restore();

  // Frames & labels
  ctx.font = '11px system-ui';
  const box = (yy, hh, tT, mT, bT, zY) => {
    ctx.strokeStyle = '#18273a'; ctx.lineWidth = 1; ctx.strokeRect(padL, yy, pW, hh);
    ctx.fillStyle = '#7f97b4'; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillText(tT, padL + pW + 5, yy + 1);
    if (mT) { ctx.textBaseline = 'middle'; ctx.fillText(mT, padL + pW + 5, yy + hh / 2); }
    ctx.textBaseline = 'bottom'; ctx.fillText(bT, padL + pW + 5, yy + hh);
    if (zY !== null) { ctx.save(); ctx.setLineDash([3,3]); ctx.strokeStyle = '#2c415c'; ctx.beginPath(); ctx.moveTo(padL, zY); ctx.lineTo(padL + pW, zY); ctx.stroke(); ctx.restore(); }
  };
  box(yP, pH, pMax.toFixed(0), ((pMin + pMax) / 2).toFixed(0), pMin.toFixed(0), null);
  box(yA, aH, `+${(wMax*100).toFixed(0)}%`, '0%', `-${(wMax*100).toFixed(0)}%`, a0);
  box(yE, eH, eMax.toFixed(0), null, eMin.toFixed(0), (1000 >= eMin && 1000 <= eMax) ? ey(1000) : null);

  const lbl = (yy, txt) => { ctx.fillStyle = 'rgba(10,17,29,0.8)'; ctx.fillRect(padL + 2, yy + 7, ctx.measureText(txt).width + 10, 14); ctx.fillStyle = '#9bb2cc'; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillText(txt, padL + 6, yy + 8); };
  lbl(yP - 5, 'ETHUSDT · 1h candles · dashed = ZigZag(2%) oracle (ex-post) · ▲/▼/◆ = ETH direction change · tint = held side');
  lbl(yA, 'Top strip = Oracle dir · Bottom strip = Strategy dir · Bars = ETH weight (green = aligned with oracle, red = opposite)');
  lbl(yE - 5, `Exact trim.so 6-coin equity (blue) vs atsl_nc24_10_rsize (dashed) · End ${st.eq[i1].toFixed(1)} USDT`);

  ctx.fillStyle = '#8fa6c2'; ctx.textBaseline = 'top';
  for (let k = 0; k <= 6; k++) {
    const tm = tL + (k / 6) * span;
    ctx.textAlign = k === 0 ? 'left' : k === 6 ? 'right' : 'center';
    ctx.fillText(fmtKST(tm).slice(0, 10), xOf(tm), H - bot + 6);
  }
}

function renderTables() {
  document.getElementById('tblGap').innerHTML = `<thead><tr><th class="l">Signal</th><th>Right-side hrs</th><th>Wrong-side hrs</th><th>Flat hrs</th><th>Hit rate (active)</th><th>Pre-fee net % of oracle</th></tr></thead><tbody>` +
    GAP.map(g => `<tr><td class="l"><code>${g.signal}</code></td><td class="green">${g.right_hrs_pct.toFixed(1)}%</td><td class="red">${g.wrong_hrs_pct.toFixed(1)}%</td><td class="dim">${g.flat_hrs_pct.toFixed(1)}%</td><td><b>${g.hit_rate_when_active.toFixed(1)}%</b></td><td class="amber"><b>${g.net_log_pct_of_oracle.toFixed(2)}%</b></td></tr>`).join('') + '</tbody>';
  document.getElementById('tblSum').innerHTML = `<thead><tr><th class="l">Rule</th><th>3-win Cap %</th><th>Recent Cap %</th><th>Older</th><th>Middle</th><th>Recent</th><th>CAGR</th><th>Worst DD</th><th>Calmar</th><th>Lose mo</th><th>BE bp</th><th>Gross max</th><th>Joint 10bp</th></tr></thead><tbody>` +
    SUM.map(r => `<tr><td class="l"><code>${r.rule}</code></td><td class="amber"><b>${r.cap_all_pct.toFixed(2)}%</b></td><td class="amber">${r.cap_rec_pct.toFixed(2)}%</td><td class="${pCls(r.older)}">${fmtPct(r.older)}</td><td class="${pCls(r.middle)}">${fmtPct(r.middle)}</td><td class="${pCls(r.recent)}">${fmtPct(r.recent)}</td><td class="${pCls(r.cagr)}"><b>${fmtPct(r.cagr)}</b></td><td class="red">${r.worst_dd.toFixed(2)}%</td><td><b>${r.calmar.toFixed(2)}</b></td><td>${r.month_loss}</td><td>${r.be_bp.toFixed(1)}</td><td>${r.grossMax.toFixed(2)}×</td><td class="${pCls(r.joint)}">${fmtPct(r.joint)}</td></tr>`).join('') + '</tbody>';
}

const cv = document.getElementById('expCanvas');
cv.addEventListener('wheel', ev => {
  ev.preventDefault(); if (!S.geom) return;
  const r = cv.getBoundingClientRect(), f = Math.max(0, Math.min(1, (ev.clientX - r.left - S.geom.padL) / S.geom.pW));
  const sp = S.tR - S.tL, nsp = Math.max(60 * 24, Math.min(DB.t[DB.t.length - 1] - DB.t[0], sp * (ev.deltaY > 0 ? 1.22 : 0.8)));
  const mid = S.tL + f * sp; S.tL = Math.max(DB.t[0], mid - f * nsp); S.tR = Math.min(DB.t[DB.t.length - 1], S.tL + nsp);
  ['z14','z30','z90','zAll'].forEach(id => document.getElementById(id).setAttribute('aria-pressed', 'false'));
  draw();
}, { passive: false });
cv.addEventListener('mousedown', ev => { S.drag = { x: ev.clientX, tL: S.tL, tR: S.tR }; });
window.addEventListener('mouseup', () => { S.drag = null; });
cv.addEventListener('mousemove', ev => {
  if (!S.geom) return;
  if (S.drag) {
    const dx = ev.clientX - S.drag.x, sp = S.drag.tR - S.drag.tL, sh = -(dx / S.geom.pW) * sp;
    S.tL = Math.max(DB.t[0], Math.min(DB.t[DB.t.length - 1] - sp, S.drag.tL + sh)); S.tR = S.tL + sp; draw(); return;
  }
  const r = cv.getBoundingClientRect(), m = S.geom.mOf(ev.clientX - r.left), bi = Math.round((m + 30 - DB.t[0]) / 60);
  if (bi >= 0 && bi < DB.t.length) {
    const st = DB.strats[S.strat];
    document.getElementById('selLine').textContent = `${fmtKST(DB.t[bi])} KST · ETH ${DB.eth.c[bi].toFixed(2)} · Wt ${(st.ew[bi]*100).toFixed(1)}% · Gross ${st.gr[bi].toFixed(2)}× · Eq ${st.eq[bi].toFixed(1)} USDT`;
  }
});
cv.addEventListener('dblclick', () => setZoom(360));
document.getElementById('selStrat').addEventListener('change', e => { S.strat = e.target.value; renderStats(); draw(); });
document.getElementById('chkZZ').addEventListener('change', e => { S.showZZ = e.target.checked; draw(); });
document.getElementById('chkCmp').addEventListener('change', e => { S.showCmp = e.target.checked; draw(); });
document.getElementById('z14').addEventListener('click', () => setZoom(14));
document.getElementById('z30').addEventListener('click', () => setZoom(30));
document.getElementById('z90').addEventListener('click', () => setZoom(90));
document.getElementById('zAll').addEventListener('click', () => setZoom(360));
window.addEventListener('resize', draw);

unpack().then(data => {
  DB = data;
  const sel = document.getElementById('selStrat');
  for (const [k, v] of Object.entries(DB.strats)) {
    const opt = document.createElement('option'); opt.value = k; opt.textContent = v.label; if (k === S.strat) opt.selected = true; sel.appendChild(opt);
  }
  renderStats(); renderTables();
  document.getElementById('loading').style.display = 'none'; cv.style.display = 'block';
  setZoom(90);
});
</script>
</body>
</html>
"""
out = HTML.replace("__B64__", b64, 1).replace("__GAP__", gap_json, 1).replace("__SUM__", sum_json, 1)
(BASE / "replay.html").write_text(out, encoding="utf-8")
js = out.rsplit("<script>", 1)[1].split("</script>", 1)[0]
(BASE / "_check_replay.js").write_text(js, encoding="utf-8")
print("Wrote replay.html:", len(out), "bytes", flush=True)
