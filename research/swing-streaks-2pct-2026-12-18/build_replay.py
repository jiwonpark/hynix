"""Build self-contained interactive replay.html showing all >=2% up/down streaks
(ZigZag ex-post pivots with causal confirmation markers, and consecutive same-color 1h candle streaks)
across all 6 coins on the recent 360-day window.
"""
import base64
import gzip
import json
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
import four_state as raw

COINS = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"]
DECIMALS = [2, 2, 3, 4, 2, 5]

first_r, days_r = s.windows["recent"]
ts_rec = np.arange((-first_r) % 60, days_r * 1440 - 5, 60, dtype="i8")

coin_frames = {}
for j, coin in enumerate(COINS):
    dec = DECIMALS[j]
    a, x = raw.perp(coin, True); b, y = raw.perp(coin, False)
    times = np.r_[a, b]; vals = np.r_[x, y]
    ei = np.flatnonzero(times % 60 == 0); ei = ei[ei >= 11]
    ut = times[ei]
    mat = vals[ei[:, None] - np.arange(11, -1, -1)]
    hi, lo, cl = mat.max(axis=1), mat.min(axis=1), vals[ei]
    op = np.r_[vals[ei[0] - 12] if ei[0] >= 12 else vals[0], cl[:-1]]

    dm = ut % 1440 == 0; dt, dc = ut[dm], cl[dm]
    sma16 = pd.Series(dc).rolling(16).mean().to_numpy()
    sma32 = pd.Series(dc).rolling(32).mean().to_numpy()
    ix_d = np.maximum(dt.searchsorted(ut, "right") - 1, 0)

    ix = ut.searchsorted(first_r + ts_rec, "right") - 1
    assert np.array_equal(ut[ix], first_r + ts_rec)
    scale = 10 ** dec
    enc = lambda arr: [int(round(float(v) * scale)) for v in arr]
    coin_frames[coin] = {
        "dec": dec,
        "o": enc(op[ix]), "h": enc(hi[ix]), "l": enc(lo[ix]), "c": enc(cl[ix]),
        "dc": enc(dc[ix_d][ix]), "d16": enc(sma16[ix_d][ix]), "d32": enc(sma32[ix_d][ix]),
    }
    print(f"packed {coin}: {len(ix)} 1h bars", flush=True)

bundle = {"base_min": int(first_r), "t": [int(v) for v in ts_rec], "coins": coin_frames}
b64_data = base64.b64encode(
    gzip.compress(json.dumps(bundle, separators=(",", ":")).encode("utf-8"), compresslevel=6, mtime=0)
).decode("ascii")
sum_json = pd.read_csv(BASE / "summary.csv").to_json(orient="records")
print("Compressed b64 bytes:", len(b64_data), flush=True)

HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Crypto · ≥2% Up/Down Streaks Viewer</title>
<style>
  *{box-sizing:border-box}
  body{margin:0;background:#0a111d;color:#ebeff9;font:14px/1.55 -apple-system,BlinkMacSystemFont,system-ui,sans-serif;font-variant-numeric:tabular-nums}
  main{width:min(1560px,100%);padding:20px clamp(14px,2.6vw,40px) 44px;margin:0 auto}
  .row{display:flex;align-items:center;gap:8px 12px;flex-wrap:wrap}
  .row.wide{justify-content:space-between}
  .label{font-size:11px;letter-spacing:.09em;text-transform:uppercase;color:#8fa6c2}
  h1{margin:4px 0 6px;font-size:clamp(24px,2.2vw,32px);font-weight:700;letter-spacing:-.02em}
  #intro{font-size:13px;color:#b8c9de;margin:0 0 12px;line-height:1.5}
  #intro b{font-weight:600;color:#eef4fc}
  .green{color:#4cdeac}.red{color:#ff8291}.blue{color:#87d2f2}.dim{color:#93a9c3}.amber{color:#f5b041}
  select,button{background:#111e31;color:#e6eef9;border:1px solid #263952;border-radius:6px;padding:5px 10px;font-size:13px;font-family:inherit;cursor:pointer}
  select:hover,button:hover{border-color:#4b6d96}
  button[aria-pressed=true]{border-color:#669ebb;background:#203959;color:#bce9fe}
  #plan{background:#101e30;border:1px solid #203149;border-radius:10px;padding:12px 14px;margin:10px 0;font-size:13px}
  #plan p{margin:6px 0 0;font-size:12px;color:#93a9c3}
  .stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;border-top:1px solid #25354b;border-bottom:1px solid #25354b;margin:12px 0;padding:12px 0}
  @media(max-width:720px){.stats{grid-template-columns:1fr 1fr}}
  .stats small{display:block;font-size:12px;color:#93a9c3}
  .stats b{display:block;font-size:clamp(20px,1.9vw,28px);font-weight:700;letter-spacing:-.02em;margin-top:2px}
  .stats span.sub{display:block;font-size:11.5px;color:#8fa6c2;margin-top:1px}
  #explorer{background:#0e1827;border:1px solid #213247;border-radius:10px;padding:14px 15px;margin:12px 0}
  #explorer h2{margin:0;font-size:16px;font-weight:650;letter-spacing:-.2px}
  .chip{display:inline-flex;align-items:center;padding:2px 8px;border-radius:999px;font-size:12px;border:1px solid #243850;background:#101f33;color:#c7d8ec}
  .chip.g{border-color:#266b58;color:#4cdeac;background:#0f2a24}
  .chip.r{border-color:#6e2e39;color:#ff8291;background:#2b151b}
  .chip.a{border-color:#7a5a1e;color:#f5b041;background:#241c0d}
  #selLine{font-size:12px;color:#b7cae0;margin:6px 0}
  #canvasWrap{position:relative;margin-top:6px;border-radius:6px;overflow:hidden;background:#09111e;border:1px solid #1b2a3e}
  #expCanvas{display:block;width:100%;height:680px;cursor:crosshair}
  #tip{position:absolute;z-index:10;pointer-events:none;background:rgba(10,18,30,.96);border:1px solid #355070;border-radius:7px;padding:7px 10px;font-size:12px;line-height:1.45;color:#e5eef9;box-shadow:0 6px 20px rgba(0,0,0,.45);max-width:320px}
  .card{background:#0e192a;border:1px solid #203149;border-radius:10px;padding:12px 15px;margin:14px 0}
  .card h2{margin:0;font-size:16px;letter-spacing:-.25px}
  #histCanvas{display:block;width:100%;height:130px;margin-top:8px}
  details.box{background:#0e1827;border:1px solid #213247;border-radius:10px;padding:10px 14px;margin:12px 0}
  details.box summary{cursor:pointer;font-weight:600;font-size:13px;color:#dfeaf7}
  .tbl-wrap{overflow-x:auto;margin-top:8px;max-height:380px;overflow-y:auto}
  table{width:100%;border-collapse:collapse;font-size:12px}
  th,td{padding:5px 8px;border-bottom:1px solid #18273b;text-align:right;white-space:nowrap}
  th:first-child,td:first-child,th.l,td.l{text-align:left}
  th{color:#8fa6c2;font-weight:500;position:sticky;top:0;background:#0e1827}
  tr.click{cursor:pointer} tr.click:hover{background:#14253b} tr.sel{background:#1a3352}
  #loading{padding:64px 20px;text-align:center;color:#93a9c3}
</style>
</head>
<body>
<main>
  <div class="row wide">
    <div class="label">6 USDT Perpetuals &nbsp; / &nbsp; Historical wave map &nbsp; · &nbsp; ≥θ% Up/Down Streaks &nbsp; · &nbsp; Recent 360d</div>
    <span class="chip a">ZigZag pivots are EX-POST (hindsight) · ◉ = exact causal confirmation bar</span>
  </div>

  <h1>All ≥2% Up / Down Streaks Viewer</h1>
  <p id="intro">
    Inspect every <span class="green"><b>up</b></span> and <span class="red"><b>down</b></span> streak above your threshold <code>θ</code> on strictly completed <code>1h</code> bars (<code>2025-12-14 – 2026-12-09 KST</code>).
    Switch between <b>ZigZag swings</b> (pivot-to-pivot waves with <code>θ%</code> reversal — <i>ex-post hindsight</i>; hollow <span class="amber"><b>◉</b></span> marks the first bar you could causally know the pivot ended) and <b>Consecutive same-color 1h candles</b> (uninterrupted green/red runs).
  </p>

  <div id="plan">
    <div class="row">
      <label class="row" style="gap:6px">Coin
        <select id="selCoin">
          <option value="ETH" selected>ETHUSDT</option>
          <option value="BTC">BTCUSDT</option>
          <option value="SOL">SOLUSDT</option>
          <option value="XRP">XRPUSDT</option>
          <option value="BNB">BNBUSDT</option>
          <option value="DOGE">DOGEUSDT</option>
        </select>
      </label>
      <label class="row" style="gap:6px">Mode
        <select id="selMode">
          <option value="zigzag" selected>ZigZag swings (pivot-to-pivot · ex-post)</option>
          <option value="consec">Consecutive same-color 1h candles</option>
        </select>
      </label>
      <label class="row" style="gap:6px">Threshold
        <select id="selThr">
          <option value="1">1.0%</option>
          <option value="1.5">1.5%</option>
          <option value="2" selected>2.0%</option>
          <option value="3">3.0%</option>
          <option value="5">5.0%</option>
          <option value="8">8.0%</option>
        </select>
      </label>
      <label class="row" style="gap:6px">Price source
        <select id="selSrc">
          <option value="close" selected>1h closes</option>
          <option value="hl">High / Low wicks</option>
        </select>
      </label>
      <label class="row" style="gap:6px">Direction filter
        <select id="selDir">
          <option value="all" selected>Both UP &amp; DOWN</option>
          <option value="up">UP only</option>
          <option value="down">DOWN only</option>
        </select>
      </label>
    </div>
    <p>Hover any streak line or shaded band for exact start/end timestamps, duration, price change, and (for ZigZag) the exact causal confirmation bar and lag. Click any row in the table below to zoom directly to it.</p>
  </div>

  <div class="stats" id="stats"></div>

  <section id="explorer">
    <div class="row wide" style="margin-bottom:8px">
      <div class="row">
        <h2 id="expTitle">ETH · ZigZag ≥ 2.0%</h2>
        <span class="dim" style="font-size:12px">360 days · 8,640 1h bars</span>
      </div>
      <div class="row" style="gap:6px">
        <button id="z7">7d</button>
        <button id="z14">14d</button>
        <button id="z30" aria-pressed="true">30d</button>
        <button id="z90">90d</button>
        <button id="zAll">Full</button>
        <button id="tPrev">◀</button>
        <button id="tNext">▶</button>
      </div>
    </div>

    <div class="row" style="margin-bottom:4px;font-size:12px">
      <label class="row" style="gap:4px;color:#9db4ce"><input type="checkbox" id="chkBands" checked /> Shaded bands</label>
      <label class="row" style="gap:4px;color:#9db4ce"><input type="checkbox" id="chkLbl" checked /> % labels</label>
      <label class="row" style="gap:4px;color:#9db4ce"><input type="checkbox" id="chkConf" checked /> Confirmation <span class="amber">◉</span></label>
      <label class="row" style="gap:4px;color:#9db4ce"><input type="checkbox" id="chkReg" checked /> Daily SMA16/32</label>
      <span style="margin-left:auto" class="row" id="chips"></span>
    </div>

    <div id="selLine">Hover or click any streak, candle, or confirmation dot to inspect.</div>
    <div id="canvasWrap">
      <div id="loading">Decompressing 6-coin 1h data…</div>
      <canvas id="expCanvas" style="display:none"></canvas>
      <div id="tip" hidden></div>
    </div>
    <p class="dim" style="font-size:11.5px;margin:8px 0 0">Wheel to zoom at cursor · Drag to pan · Double-click to reset 360d · Bottom pane plots each streak's signed % size.</p>
  </section>

  <section class="card">
    <div class="row wide">
      <h2>Streak size distribution (selected coin &amp; threshold)</h2>
      <span class="dim" style="font-size:12px" id="histSub"></span>
    </div>
    <canvas id="histCanvas"></canvas>
  </section>

  <details class="box" open>
    <summary>All matching streaks · <span id="stCount">0</span> <span class="dim" style="font-weight:400;font-size:12px">(newest first · click any row to jump &amp; zoom)</span></summary>
    <div class="tbl-wrap"><table id="tblStreaks"></table></div>
  </details>

  <section class="card">
    <div class="row wide">
      <h2>6-coin summary · ≥2.0% streaks (recent 360d, 1h closes)</h2>
      <span class="dim" style="font-size:12px">Causal 1× uncompounded (flip on 2% confirmation)</span>
    </div>
    <div class="tbl-wrap"><table id="tblSum"></table></div>
  </section>
</main>

<script>
const B64 = "__B64__";
const SUM6 = __SUM6__;
const GREEN = '#4cdeac', RED = '#ff8291', BLUE = '#6fcffe', AMBER = '#f5b041', MUTED = '#8fa6c2';
const fmtPct = (v, d = 2) => (v >= 0 ? '+' : '') + v.toFixed(d) + '%';
const pCls = v => v > 0 ? 'green' : v < 0 ? 'red' : 'dim';

let DB = null;
const S = {
  coin: 'ETH', mode: 'zigzag', thr: 2.0, src: 'close', dir: 'all',
  showBands: true, showLbl: true, showConf: true, showReg: true,
  tLeft: 0, tRight: 1, legs: [], hoverLeg: -1, selLeg: -1, hoverIdx: -1,
  drag: null, hitLegs: [], geom: null
};

function fmtKST(relMin) {
  const d = new Date((DB.base_min + relMin + 540) * 60000);
  const p = n => String(n).padStart(2, '0');
  return `${d.getUTCFullYear()}-${p(d.getUTCMonth()+1)}-${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`;
}
function fmtShort(relMin) {
  const d = new Date((DB.base_min + relMin + 540) * 60000);
  const p = n => String(n).padStart(2, '0');
  return `${p(d.getUTCMonth()+1)}-${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`;
}

async function unpackData() {
  const bin = atob(B64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
  const raw = JSON.parse(await new Response(stream).text());
  for (const cf of Object.values(raw.coins)) {
    const inv = 1 / Math.pow(10, cf.dec);
    for (const k of ['o','h','l','c','dc','d16','d32']) cf[k] = cf[k].map(v => v * inv);
  }
  return raw;
}

function computeZigZag(cf, thr, useHL) {
  const cl = cf.c, hi = useHL ? cf.h : cl, lo = useHL ? cf.l : cl, n = cl.length;
  let pL = lo[0], iL = 0, pH = hi[0], iH = 0, dir = 0, pivI = 0, pivP = cl[0], extI = 0, extP = cl[0];
  const legs = [];
  for (let i = 1; i < n; i++) {
    const hv = hi[i], lv = lo[i], cv = cl[i];
    if (dir === 0) {
      if (lv < pL) { pL = lv; iL = i; }
      if (hv > pH) { pH = hv; iH = i; }
      if (hv / pL - 1 >= thr) { dir = 1; pivI = iL; pivP = pL; extI = i; extP = hv; }
      else if (lv / pH - 1 <= -thr) { dir = -1; pivI = iH; pivP = pH; extI = i; extP = lv; }
    } else if (dir === 1) {
      if (hv >= extP) { extI = i; extP = hv; }
      else if (lv / extP - 1 <= -thr) {
        legs.push({ dir: 1, i0: pivI, i1: extI, confI: i, p0: pivP, p1: extP, confP: cv, pct: (extP / pivP - 1) * 100, open: false });
        dir = -1; pivI = extI; pivP = extP; extI = i; extP = lv;
      }
    } else {
      if (lv <= extP) { extI = i; extP = lv; }
      else if (hv / extP - 1 >= thr) {
        legs.push({ dir: -1, i0: pivI, i1: extI, confI: i, p0: pivP, p1: extP, confP: cv, pct: (extP / pivP - 1) * 100, open: false });
        dir = 1; pivI = extI; pivP = extP; extI = i; extP = hv;
      }
    }
  }
  if (dir !== 0 && Math.abs(extP / pivP - 1) >= thr) {
    legs.push({ dir, i0: pivI, i1: extI, confI: n - 1, p0: pivP, p1: extP, confP: cl[n - 1], pct: (extP / pivP - 1) * 100, open: true });
  }
  return legs;
}

function computeConsec(cf, thr) {
  const cl = cf.c, n = cl.length, legs = [];
  let i0 = 0, cur = 0;
  const push = (d, a, b) => {
    const pct = (cl[b] / cl[a] - 1) * 100;
    if (Math.abs(pct) >= thr * 100) legs.push({ dir: d, i0: a, i1: b, confI: b, p0: cl[a], p1: cl[b], confP: cl[b], pct, open: false });
  };
  for (let i = 1; i < n; i++) {
    const d = cl[i] > cl[i - 1] ? 1 : (cl[i] < cl[i - 1] ? -1 : 0);
    if (d === 0 || (cur !== 0 && d !== cur)) {
      if (cur !== 0) push(cur, i0, i - 1);
      i0 = i - 1; cur = d;
    } else if (cur === 0) { i0 = i - 1; cur = d; }
  }
  if (cur !== 0) push(cur, i0, n - 1);
  return legs;
}

function recompute(resetZoom) {
  const cf = DB.coins[S.coin], thr = S.thr / 100;
  const all = S.mode === 'zigzag' ? computeZigZag(cf, thr, S.src === 'hl') : computeConsec(cf, thr);
  all.forEach((g, idx) => { g.id = idx + 1; g.m0 = DB.t[g.i0]; g.m1 = DB.t[g.i1]; g.cm = DB.t[g.confI]; g.bars = g.i1 - g.i0; });
  S.allLegs = all;
  S.legs = S.dir === 'all' ? all : all.filter(g => (S.dir === 'up' ? g.dir > 0 : g.dir < 0));
  S.selLeg = -1; S.hoverLeg = -1;
  renderStats(); renderTable(); drawHist();
  if (resetZoom) setZoomDays(30); else draw();
}

function median(arr) {
  if (!arr.length) return 0;
  const a = arr.slice().sort((x, y) => x - y), m = Math.floor(a.length / 2);
  return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
}

function renderStats() {
  const all = S.allLegs, legs = S.legs;
  const ups = all.filter(g => g.dir > 0), dns = all.filter(g => g.dir < 0);
  const absArr = legs.map(g => Math.abs(g.pct));
  const medPct = median(absArr), medH = median(legs.map(g => g.bars));
  const maxUp = ups.length ? Math.max(...ups.map(g => g.pct)) : 0;
  const maxDn = dns.length ? Math.min(...dns.map(g => g.pct)) : 0;
  const hindSum = absArr.reduce((a, b) => a + b, 0);

  let causalHtml = '';
  if (S.mode === 'zigzag') {
    const cl = all.filter(g => !g.open);
    let gSum = 0, wins = 0;
    for (let k = 0; k < cl.length - 1; k++) {
      const side = -cl[k].dir, r = side * (cl[k + 1].confP / cl[k].confP - 1) * 100;
      gSum += r; if (r > 0) wins++;
    }
    const nt = Math.max(0, cl.length - 1), nSum = gSum - nt * 0.10, wr = nt ? 100 * wins / nt : 0;
    causalHtml = `<div><small>Causal flip @ ${S.thr}% confirm (1×, 5bp)</small><b class="${pCls(nSum)}">${fmtPct(nSum,1)}</b><span class="sub">Gross ${fmtPct(gSum,1)} · ${wr.toFixed(1)}% won (${nt} flips)</span></div>`;
  } else {
    const avgPct = absArr.length ? hindSum / absArr.length : 0;
    causalHtml = `<div><small>Mean streak size (consec 1h)</small><b class="blue">${avgPct.toFixed(2)}%</b><span class="sub">No reversal lag (closed at run end)</span></div>`;
  }

  document.getElementById('stats').innerHTML = `
    <div><small>${S.coin} · Total ≥${S.thr.toFixed(1)}% streaks</small><b>${legs.length}</b><span class="sub"><span class="green">${ups.length} UP</span> · <span class="red">${dns.length} DOWN</span> · ${(legs.length/360).toFixed(2)}/day</span></div>
    <div><small>Median streak |move| &amp; length</small><b>${medPct.toFixed(2)}%</b><span class="sub">Median ${medH.toFixed(1)}h · Max ${fmtPct(maxUp,1)} / ${fmtPct(maxDn,1)}</span></div>
    <div><small>Sum of |moves| (EX-POST hindsight)</small><b class="amber">+${hindSum.toFixed(1)}%</b><span class="sub">Time-machine bound — cannot trade exact pivots</span></div>
    ${causalHtml}
  `;
  document.getElementById('expTitle').textContent = `${S.coin} · ${S.mode === 'zigzag' ? 'ZigZag' : 'Consecutive 1h'} ≥ ${S.thr.toFixed(1)}%`;
}

function setZoomDays(days) {
  const t = DB.t, end = t[t.length - 1];
  S.tRight = end; S.tLeft = Math.max(t[0], end - days * 1440);
  [['z7',7],['z14',14],['z30',30],['z90',90],['zAll',360]].forEach(([id, d]) => {
    document.getElementById(id).setAttribute('aria-pressed', String(d === days));
  });
  draw();
}

function draw() {
  const cv = document.getElementById('expCanvas'), rect = cv.getBoundingClientRect();
  if (!rect.width || !DB) return;
  const dpr = window.devicePixelRatio || 1;
  cv.width = Math.round(rect.width * dpr); cv.height = Math.round(rect.height * dpr);
  const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const W = rect.width, H = rect.height; ctx.clearRect(0, 0, W, H);

  const cf = DB.coins[S.coin], t = DB.t, dec = cf.dec, step = 60;
  const padL = 12, padR = 72, top = 8, bot = 24, gap = 10;
  const pW = W - padL - padR, pH = 510, bH = H - top - pH - gap - bot;
  const yP = top, yB = yP + pH + gap;
  const tL = S.tLeft, tR = S.tRight, spanM = Math.max(60, tR - tL);
  const xOf = m => padL + ((m - tL) / spanM) * pW;
  const mOf = x => tL + ((x - padL) / pW) * spanM;

  let i0 = Math.max(0, Math.floor((tL - t[0]) / step) - 2);
  let i1 = Math.min(t.length - 1, Math.ceil((tR - t[0]) / step) + 2);
  let pMin = Infinity, pMax = -Infinity;
  for (let i = i0; i <= i1; i++) {
    if (cf.l[i] < pMin) pMin = cf.l[i];
    if (cf.h[i] > pMax) pMax = cf.h[i];
    if (S.showReg && Number.isFinite(cf.d32[i])) {
      if (cf.d32[i] < pMin) pMin = cf.d32[i];
      if (cf.d32[i] > pMax) pMax = cf.d32[i];
    }
  }
  const pPad = (pMax - pMin) * 0.08 || 1; pMin -= pPad; pMax += pPad;
  const py = v => yP + pH - ((v - pMin) / (pMax - pMin)) * pH;

  let bMax = S.thr * 1.5;
  const visLegs = [];
  for (let li = 0; li < S.legs.length; li++) {
    const g = S.legs[li];
    if (g.m1 < tL && g.cm < tL) continue;
    if (g.m0 > tR) continue;
    visLegs.push({ li, g });
    bMax = Math.max(bMax, Math.abs(g.pct));
  }
  const by = v => yB + bH / 2 - (v / (bMax * 1.15)) * (bH / 2);
  const b0 = by(0);
  S.geom = { padL, pW, yP, pH, yB, bH, xOf, mOf, py, i0, i1 };

  document.getElementById('chips').innerHTML = `
    <span class="chip">Visible ${visLegs.length} streaks</span>
    <span class="chip g">UP ${visLegs.filter(v => v.g.dir > 0).length}</span>
    <span class="chip r">DOWN ${visLegs.filter(v => v.g.dir < 0).length}</span>
  `;

  const clip = (yy, hh) => { ctx.save(); ctx.beginPath(); ctx.rect(padL, yy, pW, hh); ctx.clip(); };

  // Pane 1: Price
  clip(yP, pH);
  // Shaded vertical streak bands
  if (S.showBands) {
    for (const { li, g } of visLegs) {
      const x0 = xOf(g.m0), x1 = xOf(g.m1), active = li === S.hoverLeg || li === S.selLeg;
      ctx.fillStyle = g.dir > 0 ? `rgba(76,222,172,${active ? 0.16 : 0.055})` : `rgba(255,130,145,${active ? 0.16 : 0.055})`;
      ctx.fillRect(x0, yP, Math.max(1.5, x1 - x0), pH);
    }
  }
  // Daily SMA32 & SMA16
  if (S.showReg) {
    const sl = (arr, col, lw) => {
      ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.beginPath(); let ok = false;
      for (let i = i0; i <= i1; i++) {
        if (!Number.isFinite(arr[i])) continue;
        const x = xOf(t[i] - step / 2), y = py(arr[i]);
        if (!ok) { ctx.moveTo(x, y); ok = true; } else ctx.lineTo(x, y);
      }
      ctx.stroke();
    };
    sl(cf.d32, 'rgba(220,226,239,0.45)', 1.2);
    sl(cf.d16, 'rgba(239,147,181,0.35)', 1.0);
  }
  // 1h candles (slightly muted so streak lines pop)
  const pxPerBar = (step / spanM) * pW, cw = Math.max(1, pxPerBar * 0.68);
  for (let i = i0; i <= i1; i++) {
    const xc = xOf(t[i] - step / 2), up = cf.c[i] >= cf.o[i];
    ctx.strokeStyle = up ? 'rgba(46,184,134,0.55)' : 'rgba(224,90,104,0.55)';
    ctx.fillStyle = up ? 'rgba(46,184,134,0.55)' : 'rgba(224,90,104,0.55)';
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(xc, py(cf.h[i])); ctx.lineTo(xc, py(cf.l[i])); ctx.stroke();
    const yt = py(Math.max(cf.o[i], cf.c[i])), yb = py(Math.min(cf.o[i], cf.c[i]));
    ctx.fillRect(xc - cw / 2, yt, cw, Math.max(1, yb - yt));
  }
  // Bold streak lines, pivots, % labels, and confirmation dots
  S.hitLegs = [];
  for (const { li, g } of visLegs) {
    const x0 = xOf(g.m0), y0 = py(g.p0), x1 = xOf(g.m1), y1 = py(g.p1);
    const active = li === S.hoverLeg || li === S.selLeg;
    const col = g.dir > 0 ? GREEN : RED;
    S.hitLegs.push({ li, g, x0, y0, x1, y1 });
    ctx.save();
    ctx.strokeStyle = '#06101e'; ctx.lineWidth = active ? 5.0 : 3.2;
    ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
    ctx.strokeStyle = col; ctx.lineWidth = active ? 3.0 : 1.9;
    if (g.open) ctx.setLineDash([4, 3]);
    ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
    ctx.restore();

    // Pivot dot at end
    ctx.fillStyle = col; ctx.strokeStyle = '#06101e'; ctx.lineWidth = 1.4;
    ctx.beginPath(); ctx.arc(x1, y1, active ? 4.8 : 3.0, 0, Math.PI * 2); ctx.fill(); ctx.stroke();

    // Causal confirmation marker ◉ (for ZigZag)
    if (S.showConf && S.mode === 'zigzag' && !g.open && g.cm >= tL && g.cm <= tR) {
      const xc = xOf(g.cm), yc = py(g.confP);
      if (active) {
        ctx.save(); ctx.setLineDash([2, 2]); ctx.strokeStyle = 'rgba(245,176,65,0.8)';
        ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(xc, yc); ctx.stroke(); ctx.restore();
      }
      ctx.strokeStyle = AMBER; ctx.lineWidth = active ? 2.0 : 1.2;
      ctx.beginPath(); ctx.arc(xc, yc, active ? 4.6 : 2.8, 0, Math.PI * 2); ctx.stroke();
    }

    // % label when enough horizontal room or active
    if (S.showLbl && (active || visLegs.length <= 55 || Math.abs(g.pct) >= S.thr * 2.5)) {
      const txt = fmtPct(g.pct, 1);
      ctx.font = active ? '700 11.5px system-ui' : '600 10px system-ui';
      const tw = ctx.measureText(txt).width + 6, th = 14;
      const lx = Math.max(padL + 2, Math.min(padL + pW - tw - 2, x1 - tw / 2));
      const ly = g.dir > 0 ? Math.max(yP + 18, y1 - 20) : Math.min(yP + pH - th - 4, y1 + 8);
      ctx.fillStyle = active ? 'rgba(10,18,30,0.95)' : 'rgba(10,17,29,0.72)';
      ctx.fillRect(lx, ly, tw, th);
      ctx.fillStyle = col; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText(txt, lx + tw / 2, ly + th / 2);
    }
  }
  ctx.restore();

  // Pane 2: Streak % bar chart
  clip(yB, bH);
  for (const { li, g } of visLegs) {
    const x0 = xOf(g.m0), x1 = xOf(g.m1), y1 = by(g.pct), active = li === S.hoverLeg || li === S.selLeg;
    ctx.fillStyle = g.dir > 0 ? `rgba(76,222,172,${active ? 0.92 : 0.55})` : `rgba(255,130,145,${active ? 0.92 : 0.55})`;
    ctx.fillRect(x0, Math.min(b0, y1), Math.max(2, x1 - x0 - 0.5), Math.max(1.5, Math.abs(y1 - b0)));
  }
  ctx.restore();

  // Frames & axes
  ctx.font = '11px system-ui';
  const box = (yy, hh, topT, midT, botT, zeroY) => {
    ctx.strokeStyle = '#18273a'; ctx.lineWidth = 1; ctx.strokeRect(padL, yy, pW, hh);
    ctx.fillStyle = '#7f97b4'; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillText(topT, padL + pW + 5, yy + 1);
    if (midT !== null) { ctx.textBaseline = 'middle'; ctx.fillText(midT, padL + pW + 5, yy + hh / 2); }
    ctx.textBaseline = 'bottom'; ctx.fillText(botT, padL + pW + 5, yy + hh);
    if (zeroY !== null) { ctx.save(); ctx.setLineDash([3,3]); ctx.strokeStyle = '#2c415c'; ctx.beginPath(); ctx.moveTo(padL, zeroY); ctx.lineTo(padL + pW, zeroY); ctx.stroke(); ctx.restore(); }
  };
  box(yP, pH, pMax.toFixed(dec), ((pMin + pMax) / 2).toFixed(dec), pMin.toFixed(dec), null);
  box(yB, bH, `+${bMax.toFixed(1)}%`, '0%', `-${bMax.toFixed(1)}%`, b0);

  ctx.fillStyle = 'rgba(10,17,29,0.78)'; ctx.fillRect(padL + 2, yP + 1, 290, 15);
  ctx.fillStyle = '#9bb2cc'; ctx.textAlign = 'left'; ctx.textBaseline = 'top';
  ctx.fillText(`${S.coin} perp · 1h · ${S.mode === 'zigzag' ? 'ZigZag (ex-post)' : 'Consecutive 1h'} ≥ ${S.thr.toFixed(1)}%`, padL + 6, yP + 3);
  ctx.fillStyle = 'rgba(10,17,29,0.78)'; ctx.fillRect(padL + 2, yB + 1, 180, 15);
  ctx.fillStyle = '#9bb2cc'; ctx.fillText('Streak signed move (%)', padL + 6, yB + 3);

  ctx.fillStyle = '#8fa6c2'; ctx.textBaseline = 'top';
  for (let k = 0; k <= 6; k++) {
    const tm = tL + (k / 6) * spanM;
    ctx.textAlign = k === 0 ? 'left' : k === 6 ? 'right' : 'center';
    ctx.fillText(spanM < 10 * 1440 ? fmtShort(tm) : fmtKST(tm).slice(0, 10), xOf(tm), H - bot + 6);
  }
}

function drawHist() {
  const cv = document.getElementById('histCanvas'), rect = cv.getBoundingClientRect();
  if (!rect.width) return;
  const dpr = window.devicePixelRatio || 1;
  cv.width = Math.round(rect.width * dpr); cv.height = Math.round(rect.height * dpr);
  const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const W = rect.width, H = rect.height; ctx.clearRect(0, 0, W, H);
  const vals = S.legs.map(g => g.pct);
  if (!vals.length) return;
  const maxAbs = Math.max(S.thr * 2, ...vals.map(Math.abs)), hb = 20, cnt = new Int32Array(hb * 2);
  for (const v of vals) { const b = Math.max(0, Math.min(hb * 2 - 1, Math.floor((v / maxAbs) * hb) + hb)); cnt[b]++; }
  const maxC = Math.max(1, ...cnt), pL = 24, pR = 12, pT = 8, pB = 20, pW = W - pL - pR, pH = H - pT - pB, bw = pW / (hb * 2);
  for (let b = 0; b < hb * 2; b++) if (cnt[b]) {
    const bh = (cnt[b] / maxC) * pH;
    ctx.fillStyle = b >= hb ? 'rgba(76,222,172,0.78)' : 'rgba(255,130,145,0.78)';
    ctx.fillRect(pL + b * bw + 1, pT + pH - bh, Math.max(1, bw - 2), bh);
  }
  const xz = pL + hb * bw; ctx.strokeStyle = '#6f87a6'; ctx.beginPath(); ctx.moveTo(xz, pT); ctx.lineTo(xz, pT + pH); ctx.stroke();
  ctx.fillStyle = '#8fa6c2'; ctx.font = '11px system-ui'; ctx.textBaseline = 'top';
  ctx.textAlign = 'left'; ctx.fillText(`-${maxAbs.toFixed(1)}%`, pL, pT + pH + 4);
  ctx.textAlign = 'center'; ctx.fillText('0%', xz, pT + pH + 4);
  ctx.textAlign = 'right'; ctx.fillText(`+${maxAbs.toFixed(1)}%`, pL + pW, pT + pH + 4);
  const gt4 = vals.filter(v => Math.abs(v) >= 4).length, gt10 = vals.filter(v => Math.abs(v) >= 10).length;
  document.getElementById('histSub').textContent = `Total ${vals.length} · ≥4%: ${gt4} (${(100*gt4/vals.length).toFixed(0)}%) · ≥10%: ${gt10}`;
}

function renderTable() {
  const dec = DB.coins[S.coin].dec, isZZ = S.mode === 'zigzag';
  document.getElementById('stCount').textContent = S.legs.length;
  document.getElementById('tblStreaks').innerHTML = `<thead><tr><th>#</th><th class="l">Dir</th><th class="l">Start (KST)</th><th class="l">End (KST)</th><th>Bars</th><th>Start</th><th>End</th><th>Move %</th>${isZZ?'<th class="l">Confirmed (KST)</th><th>Lag</th>':''}</tr></thead><tbody>` +
    S.legs.slice().reverse().slice(0, 600).map(g => `
      <tr class="click ${g.id-1===S.selLeg?'sel':''}" data-id="${g.id}">
        <td>#${g.id}</td>
        <td class="l ${g.dir>0?'green':'red'}"><b>${g.dir>0?'▲ UP':'▼ DOWN'}</b>${g.open?' <span class="dim">(open)</span>':''}</td>
        <td class="l">${fmtKST(g.m0)}</td><td class="l">${fmtKST(g.m1)}</td>
        <td>${g.bars}h</td><td>${g.p0.toFixed(dec)}</td><td>${g.p1.toFixed(dec)}</td>
        <td class="${pCls(g.pct)}"><b>${fmtPct(g.pct,2)}</b></td>
        ${isZZ?`<td class="l">${g.open?'—':fmtKST(g.cm)}</td><td>${g.open?'—':(g.confI-g.i1)+'h'}</td>`:''}
      </tr>
    `).join('') + '</tbody>';
  document.querySelectorAll('#tblStreaks tr.click').forEach(tr => tr.addEventListener('click', () => {
    const id = Number(tr.dataset.id), li = S.legs.findIndex(x => x.id === id);
    if (li >= 0) focusLeg(li);
  }));
}

function focusLeg(li) {
  const g = S.legs[li]; if (!g) return;
  S.selLeg = li;
  const half = Math.max((g.cm - g.m0) * 3, 60 * 72), mid = (g.m0 + g.cm) / 2;
  S.tLeft = Math.max(DB.t[0], mid - half); S.tRight = Math.min(DB.t[DB.t.length - 1], S.tLeft + half * 2);
  ['z7','z14','z30','z90','zAll'].forEach(id => document.getElementById(id).setAttribute('aria-pressed', 'false'));
  draw(); renderTable(); document.getElementById('explorer').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function renderSum() {
  document.getElementById('tblSum').innerHTML = `<thead><tr><th class="l">Coin</th><th>ZigZag legs</th><th>Up / Down</th><th>/ day</th><th>Med |move|</th><th>Med bars</th><th>Hindsight sum</th><th>Causal gross</th><th>Causal net (5bp)</th><th>Win %</th><th>Consec 1h</th></tr></thead><tbody>` +
    SUM6.map(r => `<tr class="click" data-c="${r.coin}">
      <td class="l"><b>${r.coin}</b></td><td>${r.zz_count}</td><td>${r.zz_up} / ${r.zz_dn}</td>
      <td>${r.zz_per_day.toFixed(2)}</td><td>${r.zz_med_abs_pct.toFixed(2)}%</td><td>${r.zz_med_bars.toFixed(1)}h</td>
      <td class="amber">+${r.zz_hindsight_sum_pct.toFixed(1)}%</td>
      <td class="${pCls(r.zz_causal_gross_pct)}">${fmtPct(r.zz_causal_gross_pct,1)}</td>
      <td class="${pCls(r.zz_causal_net5bp_pct)}"><b>${fmtPct(r.zz_causal_net5bp_pct,1)}</b></td>
      <td>${r.zz_causal_wr_pct.toFixed(1)}%</td><td>${r.consec_count}</td>
    </tr>`).join('') + '</tbody>';
  document.querySelectorAll('#tblSum tr.click').forEach(tr => tr.addEventListener('click', () => {
    S.coin = tr.dataset.c; document.getElementById('selCoin').value = S.coin; recompute(false);
    document.getElementById('explorer').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }));
}

function distSeg(px, py, x0, y0, x1, y1) {
  const dx = x1 - x0, dy = y1 - y0, l2 = dx * dx + dy * dy;
  if (l2 === 0) return Math.hypot(px - x0, py - y0);
  const t = Math.max(0, Math.min(1, ((px - x0) * dx + (py - y0) * dy) / l2));
  return Math.hypot(px - (x0 + t * dx), py - (y0 + t * dy));
}

const cv = document.getElementById('expCanvas');
cv.addEventListener('wheel', ev => {
  ev.preventDefault(); if (!S.geom) return;
  const rect = cv.getBoundingClientRect(), frac = Math.max(0, Math.min(1, (ev.clientX - rect.left - S.geom.padL) / S.geom.pW));
  const span = S.tRight - S.tLeft, nspan = Math.max(60 * 16, Math.min(DB.t[DB.t.length - 1] - DB.t[0], span * (ev.deltaY > 0 ? 1.22 : 0.8)));
  const mid = S.tLeft + frac * span;
  S.tLeft = Math.max(DB.t[0], mid - frac * nspan); S.tRight = Math.min(DB.t[DB.t.length - 1], S.tLeft + nspan);
  ['z7','z14','z30','z90','zAll'].forEach(id => document.getElementById(id).setAttribute('aria-pressed', 'false'));
  draw();
}, { passive: false });
cv.addEventListener('mousedown', ev => { S.drag = { x: ev.clientX, tL: S.tLeft, tR: S.tRight, moved: false }; });
window.addEventListener('mouseup', () => { S.drag = null; });
cv.addEventListener('mousemove', ev => {
  if (!S.geom) return;
  const rect = cv.getBoundingClientRect(), mx = ev.clientX - rect.left, my = ev.clientY - rect.top;
  const box = document.getElementById('tip');
  if (S.drag) {
    const dx = ev.clientX - S.drag.x; if (Math.abs(dx) > 3) S.drag.moved = true;
    const span = S.drag.tR - S.drag.tL, shift = -(dx / S.geom.pW) * span;
    S.tLeft = Math.max(DB.t[0], Math.min(DB.t[DB.t.length - 1] - span, S.drag.tL + shift)); S.tRight = S.tLeft + span;
    box.hidden = true; draw(); return;
  }
  const m = S.geom.mOf(mx), bi = Math.round((m + 30 - DB.t[0]) / 60);
  const cf = DB.coins[S.coin], dec = cf.dec;
  if (bi >= 0 && bi < DB.t.length) {
    document.getElementById('selLine').textContent = `Closed 1h bar ending ${fmtKST(DB.t[bi])} KST · O ${cf.o[bi].toFixed(dec)} H ${cf.h[bi].toFixed(dec)} L ${cf.l[bi].toFixed(dec)} C ${cf.c[bi].toFixed(dec)}`;
  }
  let hit = -1, best = 14;
  for (const h of S.hitLegs) {
    const d = my <= S.geom.yP + S.geom.pH ? distSeg(mx, my, h.x0, h.y0, h.x1, h.y1) : (mx >= h.x0 && mx <= h.x1 ? 0 : 999);
    if (d < best) { best = d; hit = h.li; }
  }
  if (hit < 0) {
    for (const h of S.hitLegs) if (mx >= h.x0 && mx <= h.x1) { hit = h.li; break; }
  }
  S.hoverLeg = hit;
  if (hit >= 0) {
    const g = S.legs[hit];
    const confLine = (S.mode === 'zigzag' && !g.open) ? `<br><span class="amber">◉ Confirmed:</span> ${fmtKST(g.cm)} @ ${g.confP.toFixed(dec)} (${g.confI - g.i1}h lag)` : '';
    box.hidden = false;
    box.innerHTML = `<strong class="${g.dir>0?'green':'red'}">${g.dir>0?'▲ UP':'▼ DOWN'} #${g.id} · ${fmtPct(g.pct,2)}</strong> (${g.bars}h)${g.open?' · <span class="dim">open</span>':''}<br>` +
      `<span class="dim">Start:</span> ${fmtKST(g.m0)} @ ${g.p0.toFixed(dec)}<br>` +
      `<span class="dim">End:</span> ${fmtKST(g.m1)} @ ${g.p1.toFixed(dec)}${confLine}`;
    const wrap = document.getElementById('canvasWrap').getBoundingClientRect();
    box.style.left = Math.min(wrap.width - 300, Math.max(8, mx + 14)) + 'px';
    box.style.top = (my - 100 >= 26 ? my - 100 : my + 18) + 'px';
  } else { box.hidden = true; }
  draw();
});
cv.addEventListener('click', () => { if (S.drag && S.drag.moved) return; if (S.hoverLeg >= 0) { S.selLeg = S.hoverLeg; renderTable(); draw(); } });
cv.addEventListener('mouseleave', () => { S.hoverLeg = -1; document.getElementById('tip').hidden = true; draw(); });
cv.addEventListener('dblclick', () => setZoomDays(360));

document.getElementById('selCoin').addEventListener('change', e => { S.coin = e.target.value; recompute(false); });
document.getElementById('selMode').addEventListener('change', e => { S.mode = e.target.value; recompute(false); });
document.getElementById('selThr').addEventListener('change', e => { S.thr = Number(e.target.value); recompute(false); });
document.getElementById('selSrc').addEventListener('change', e => { S.src = e.target.value; recompute(false); });
document.getElementById('selDir').addEventListener('change', e => { S.dir = e.target.value; recompute(false); });
document.getElementById('chkBands').addEventListener('change', e => { S.showBands = e.target.checked; draw(); });
document.getElementById('chkLbl').addEventListener('change', e => { S.showLbl = e.target.checked; draw(); });
document.getElementById('chkConf').addEventListener('change', e => { S.showConf = e.target.checked; draw(); });
document.getElementById('chkReg').addEventListener('change', e => { S.showReg = e.target.checked; draw(); });
document.getElementById('z7').addEventListener('click', () => setZoomDays(7));
document.getElementById('z14').addEventListener('click', () => setZoomDays(14));
document.getElementById('z30').addEventListener('click', () => setZoomDays(30));
document.getElementById('z90').addEventListener('click', () => setZoomDays(90));
document.getElementById('zAll').addEventListener('click', () => setZoomDays(360));
document.getElementById('tPrev').addEventListener('click', () => { const n = S.legs.length; if (n) focusLeg(S.selLeg <= 0 ? n - 1 : S.selLeg - 1); });
document.getElementById('tNext').addEventListener('click', () => { const n = S.legs.length; if (n) focusLeg(S.selLeg < 0 ? 0 : (S.selLeg + 1) % n); });
window.addEventListener('resize', () => { draw(); drawHist(); });

unpackData().then(data => {
  DB = data;
  renderSum();
  document.getElementById('loading').style.display = 'none';
  cv.style.display = 'block';
  recompute(true);
});
</script>
</body>
</html>
"""

out = HTML.replace("__B64__", b64_data, 1).replace("__SUM6__", sum_json, 1)
(BASE / "replay.html").write_text(out, encoding="utf-8")
js = out.rsplit("<script>", 1)[1].split("</script>", 1)[0]
(BASE / "_check_replay.js").write_text(js, encoding="utf-8")
print("Wrote replay.html:", len(out), "bytes", flush=True)
