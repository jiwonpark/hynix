"""Build self-contained offline replay.html matching swing-ma-crosses layout,
styling, shaded P&L right-triangles, exact m+1 execution x-positioning,
bar-marked equity & position panes, P&L distribution histogram, and live
sizing/fee controls.
"""
import array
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
os.environ.setdefault("STUDY_ROOT", str(STUDY_ROOT))
sys.path.insert(0, str(BASE))
from mdh_eth import calc_macd


def unpack(code, kind="i"):
    a = array.array(kind)
    a.frombytes(base64.b64decode(code))
    if sys.byteorder == "big":
        a.byteswap()
    return a


raw_replay = json.loads(gzip.decompress((BASE / "eth_replay_data.json.gz").read_bytes()))
db = json.load(gzip.open(STUDY_ROOT / "swing-ma-crosses" / "inputs.gz"))
opens = unpack(db["order"])
sizes = unpack(db["sizes"], "B")
end_min = db["minutes"]
start_365 = end_min - 365 * 1440

# Attach exact execution fill open (m+1), min-lot size & recheck size to each signal
exec_signals = {}
for key, sigs in raw_replay["signals"].items():
    parts = key.split("_")
    tf = parts[1]
    if tf not in ("1h", "4h", "1D"):
        continue
    out = []
    for m, d in sigs:
        idx = m // 5
        op = round(opens[idx] / 100.0, 2) if 0 <= idx < len(opens) else 0.0
        s0 = int(sizes[2 * idx]) if 0 <= 2 * idx < len(sizes) else 0
        s1 = int(sizes[2 * idx + 1]) if 0 <= 2 * idx + 1 < len(sizes) else 0
        out.append([m, d, op, s0, s1])
    exec_signals[key] = out

# Attach 365d signed funding (carry)
carry_365 = [[int(m), float(r)] for m, r in db["carry"] if start_365 <= m < end_min]

# Keep frames (spot/perp 1h/4h/1D), attaching exact MACD value (m) and Signal (s)
db_frames = {f["tf"]: f for f in db["frames"]}
frames = {}
for key, fr in raw_replay["frames"].items():
    feed, tf = key.split("_")
    j = 0 if feed == "spot" else 1
    step = {"1h": 60, "4h": 240, "1D": 1440}[tf]
    df_meta = db_frames[tf]
    p_all = unpack(df_meta["prices"])
    warm = df_meta["warm"][j]
    closes = p_all[3 + 4 * j :: 8].tolist()
    all_c = np.array(warm + closes, dtype="f8") / 100.0
    st, om, os_, oh, odh = calc_macd(all_c)
    wlen = len(warm)
    n_bars = len(p_all) // 8
    m_list, s_list, st_list, xo_list = [], [], [], []
    chk_h = []
    first_ii = None
    for bi in range(n_bars):
        bm = df_meta["t0"] + bi * step
        if bm < start_365:
            continue
        ii = wlen + bi
        if first_ii is None:
            first_ii = ii
        m_list.append(round(float(om[ii]), 4))
        s_list.append(round(float(os_[ii]), 4))
        st_list.append(int(st[ii]))
        idx5 = bm // 5
        xo_list.append(round(opens[idx5] / 100.0, 2) if 0 <= idx5 < len(opens) else 0.0)
        chk_h.append(round(float(oh[ii]), 4))
    assert chk_h == fr["hist"], f"hist mismatch for {key}"
    warm_start = max(0, first_ii - 256)
    warm_tail = [round(float(x), 2) for x in all_c[warm_start:first_ii]]
    frames[key] = {**fr, "m": m_list, "s": s_list, "st": st_list, "xo": xo_list, "warm": warm_tail, "step": step}

# Final 5m perp close for exact window-end mark
perp_5m = unpack(db["frames"][0]["prices"])[7::8]
t0_5m = db["frames"][0]["t0"]
final_perp = round(perp_5m[(end_min - t0_5m) // 5] / 100.0, 2)

bundle = {
    "base_min": db["base"],
    "end_min": end_min,
    "final_perp": final_perp,
    "carry": carry_365,
    "frames": frames,
    "signals": exec_signals,
}
b64_data = base64.b64encode(gzip.compress(json.dumps(bundle, separators=(",", ":")).encode("utf-8"), compresslevel=6, mtime=0)).decode("ascii")

eth_df = pd.read_csv(BASE / "eth_results.csv")
eth_json = eth_df.round(4).to_json(orient="records")
port_df = pd.read_csv(BASE / "port_summary.csv.gz")
port_base = port_df[port_df.case == "base"].round(2).to_json(orient="records")
bounds_json = pd.read_csv(BASE / "port_bounds.csv").round(2).to_json(orient="records")

HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>ETH · MACD h-diff (dH) sign changes</title>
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
  .green{color:#4cdeac}.red{color:#ff8291}.blue{color:#87d2f2}.dim{color:#93a9c3}
  select,button{background:#111e31;color:#e6eef9;border:1px solid #263952;border-radius:6px;padding:5px 10px;font-size:13px;font-family:inherit;cursor:pointer}
  select:hover,button:hover{border-color:#4b6d96}
  button[aria-pressed=true]{border-color:#669ebb;background:#203959;color:#bce9fe}
  button:disabled{opacity:.4;cursor:default}

  /* Plan / control panel matching swing-ma-crosses */
  #plan{background:#101e30;border:1px solid #203149;border-radius:10px;padding:12px 14px;margin:10px 0;font-size:13px}
  #plan b{font-weight:500;color:#d8e2f3}
  #plan p{margin:6px 0 0;font-size:12px;color:#93a9c3}

  /* Comparison strip matching swing-ma-crosses */
  #compare{background:#0d1726;border:1px solid #203149;border-radius:10px;padding:10px 14px 12px;margin:10px 0;font-size:12px}
  #compare summary{cursor:pointer;color:#dfeaf7;font-weight:600;margin-bottom:8px;list-style:none}
  #compare summary::-webkit-details-marker{display:none}
  .cmp-grid{display:grid;grid-template-columns:110px repeat(9,minmax(92px,1fr));gap:2px;overflow-x:auto}
  .cmp-lbl div{padding:4px 6px;color:#8fa6c2;white-space:nowrap}
  .cmp-col{border:1px solid transparent;border-radius:8px;padding:4px 6px;text-align:center;cursor:pointer;transition:background .1s,border-color .1s}
  .cmp-col:hover{background:#132236}
  .cmp-col.active{background:#132842;border-color:#669ebb}
  .cmp-col .hd{font-weight:650;color:#dfeaf7;border-bottom:1px solid #24374f;padding-bottom:3px;margin-bottom:3px}
  .cmp-col div{padding:3px 2px;white-space:nowrap}
  #cmp-foot{margin-top:8px;color:#8fa6c2;font-size:12px}

  /* 4-column headline stats matching swing-ma-crosses */
  .stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;border-top:1px solid #25354b;border-bottom:1px solid #25354b;margin:12px 0;padding:12px 0}
  @media(max-width:720px){.stats{grid-template-columns:1fr 1fr}}
  .stats small{display:block;font-size:12px;color:#93a9c3}
  .stats b{display:block;font-size:clamp(20px,1.9vw,28px);font-weight:700;letter-spacing:-.02em;margin-top:2px}
  .stats span.sub{display:block;font-size:11.5px;color:#8fa6c2;margin-top:1px}

  /* Main explorer card */
  #explorer{background:#0e1827;border:1px solid #213247;border-radius:10px;padding:14px 15px;margin:12px 0}
  #explorer h2{margin:0;font-size:16px;font-weight:650;letter-spacing:-.2px}
  .chip{display:inline-flex;align-items:center;padding:2px 8px;border-radius:999px;font-size:12px;border:1px solid #243850;background:#101f33;color:#c7d8ec}
  .chip.g{border-color:#266b58;color:#4cdeac;background:#0f2a24}
  .chip.r{border-color:#6e2e39;color:#ff8291;background:#2b151b}
  #selLine{font-size:12px;color:#b7cae0;margin:6px 0}
  #tradeKey{font-size:12px;color:#9db4ce;display:inline-flex;gap:12px;align-items:center}
  #avgKey{display:flex;align-items:center;gap:4px 12px;flex-wrap:wrap;margin:4px 0 2px;font-size:12px}
  #avgKey button.ma-btn{font-size:12px;padding:1px 0;border:0;background:none;white-space:nowrap;font-variant-numeric:tabular-nums;cursor:pointer}
  #avgKey button.ma-btn b{font-weight:550}
  #avgKey button.ma-btn[aria-pressed=false]{opacity:.48;text-decoration:line-through}
  #avgKey button.ma-btn:hover{filter:brightness(1.25)}
  #avgKey button.ma-all{font-size:11px;padding:1px 6px;margin-left:4px;color:#93a9c3}
  #canvasWrap{position:relative;margin-top:6px;border-radius:6px;overflow:hidden;background:#09111e;border:1px solid #1b2a3e}
  #expCanvas{display:block;width:100%;height:710px;cursor:crosshair}
  #tradeTip{position:absolute;z-index:10;pointer-events:none;background:rgba(10,18,30,.95);border:1px solid #355070;border-radius:7px;padding:7px 10px;font-size:12px;line-height:1.45;color:#e5eef9;box-shadow:0 6px 20px rgba(0,0,0,.45);max-width:290px}
  #expHint{font-size:11.5px;color:#8fa6c2;margin:8px 0 0}

  /* P&L distribution matching swing-ma-crosses */
  #distribution{background:#0e192a;border:1px solid #203149;border-radius:10px;padding:12px 15px;margin:14px 0}
  #distribution h2{margin:0;font-size:16px;letter-spacing:-.25px}
  #distSummary{display:flex;gap:6px 19px;flex-wrap:wrap;font-size:12px;align-items:center;margin-top:8px;color:#a7bcd4}
  #distSummary strong{font-weight:600;color:#dfeaf7}
  #histBox{background:#0b1423;border-radius:6px;padding:10px 10px 6px;margin:10px 0 4px}
  #histCanvas{display:block;width:100%;height:140px}

  /* Collapsible trade list & reference tables */
  details.box{background:#0e1827;border:1px solid #213247;border-radius:10px;padding:10px 14px;margin:12px 0}
  details.box summary{cursor:pointer;font-weight:600;font-size:13px;color:#dfeaf7}
  .tbl-wrap{overflow-x:auto;margin-top:8px;max-height:360px;overflow-y:auto}
  table{width:100%;border-collapse:collapse;font-size:12px}
  th,td{padding:5px 8px;border-bottom:1px solid #18273b;text-align:right;white-space:nowrap}
  th:first-child,td:first-child,th.l,td.l{text-align:left}
  th{color:#8fa6c2;font-weight:500;position:sticky;top:0;background:#0e1827}
  tr.click{cursor:pointer} tr.click:hover{background:#14253b}
  tr.sel{background:#1a3352}
  .grid2{display:grid;grid-template-columns:1fr 1fr;gap:12px}
  @media(max-width:960px){.grid2{grid-template-columns:1fr}}
  #loading{padding:64px 20px;text-align:center;color:#93a9c3;font-size:13px}
</style>
</head>
<body>
<main>
  <div class="row wide">
    <div class="label">ETHUSDT &nbsp; / &nbsp; Historical replay &nbsp; · &nbsp; MACD(12, 26, 9) histogram diff &nbsp; · &nbsp; 5× cap</div>
    <select id="period" aria-label="Window">
      <option value="30">30 days</option>
      <option value="90">90 days</option>
      <option value="365" selected>365 days</option>
    </select>
  </div>

  <h1>ETH · MACD <code>dH</code> sign changes</h1>
  <p id="intro">
    <b>Fixed rules · No RL or neural network</b> &nbsp; Exact 249-bar rolling EMA(12, 26, 9) (<code>swing-defaults/macd.so</code>) · Strictly closed candles · Simulated ETH perpetual trades.<br>
    <span class="green"><b>▲ Long</b></span> when <code>dH = H[t] − H[t−1]</code> turns positive &nbsp;
    <span class="red"><b>▼ Short</b></span> when <code>dH</code> turns negative. Exact ties keep the previous side.
    Trade triangles (<code>▷</code> entry / <code>◁</code> exit &amp; shaded P&amp;L wedges) sit horizontally at the <b>exact execution minute <code>m + 1</code></b> (one minute after the confirming close <code>m</code>).
  </p>

  <div id="plan">
    <div class="row">
      <label class="row" style="gap:6px">Rule
        <select id="selRule">
          <option value="dh" selected>dh · Reverse on every dH flip</option>
          <option value="dh_turn">dh_turn · Flip up H&lt;0, down H&gt;0</option>
          <option value="hzero">hzero · H zero-cross (control)</option>
        </select>
      </label>
      <label class="row" style="gap:6px">Exit
        <select id="selExit">
          <option value="reverse" selected>Opposite entry (reverse)</option>
          <option value="dh_flip">dH flip (H momentum peak)</option>
          <option value="dh_2">2-bar dH flip</option>
          <option value="h_half">|H| 50% retrace from peak</option>
          <option value="h_zero">H zero-cross (S turn)</option>
          <option value="ma8">Close crosses MA8</option>
          <option value="ma16">Close crosses MA16</option>
        </select>
      </label>
      <label class="row" style="gap:6px">Size
        <select id="selSize">
          <option value="min" selected>~20 USDT min lot (replay default)</option>
          <option value="1">1× equity (all-in / all-out)</option>
          <option value="2">2× equity (all-in / all-out)</option>
          <option value="3">3× equity (all-in / all-out)</option>
          <option value="5">5× equity (all-in / all-out)</option>
        </select>
      </label>
      <label class="row" style="gap:6px">Fee / side
        <select id="selFee">
          <option value="0">0 bp (maker/free)</option>
          <option value="2">2 bp</option>
          <option value="5" selected>5 bp (taker default)</option>
          <option value="10">10 bp (stress)</option>
        </select>
      </label>
    </div>
    <p id="planNote">1,000 USDT starting equity · Fill 1 minute after confirming close (<code>m + 1</code>) · Signed historical funding · Open lot marked at window end · Intrabar liquidation and volume caps omitted at 2×–5×.</p>
  </div>

  <details id="compare" open>
    <summary>▾ Separate tests · 1,000 USDT each · <span class="dim" id="cmpSub">Spot · 365 days · ~20 USDT · 5 bp</span></summary>
    <div class="cmp-grid" id="cmpGrid"></div>
    <div id="cmp-foot"></div>
  </details>

  <div class="stats" id="stats"></div>

  <section id="explorer">
    <div class="row wide" style="margin-bottom:8px">
      <div class="row">
        <h2 id="expTitle">4h dh · Signals &amp; positions</h2>
        <span class="dim" style="font-size:12px" id="expRange">365 days</span>
      </div>
      <div class="row" style="gap:6px">
        <button id="z30">30d</button>
        <button id="z90" aria-pressed="true">90d</button>
        <button id="zAll">Full</button>
        <button id="tPrev">◀</button>
        <button id="tNext">▶</button>
        <button id="tLatest">Latest</button>
      </div>
    </div>

    <div class="row" style="margin-bottom:6px;font-size:12px">
      <select id="selFeed" style="font-size:12px;padding:4px 8px">
        <option value="spot" selected>ETH spot</option>
        <option value="perp">ETH perp</option>
      </select>
      <select id="selTf" style="font-size:12px;padding:4px 8px">
        <option value="1h">1h</option>
        <option value="4h" selected>4h</option>
        <option value="1D">1D</option>
      </select>
      <select id="selTri" style="font-size:12px;padding:4px 8px">
        <option value="all" selected>P&amp;L triangles: All shaded</option>
        <option value="hover">P&amp;L triangles: Hover only</option>
        <option value="off">P&amp;L triangles: Off</option>
      </select>
      <select id="selFills" style="font-size:12px;padding:4px 8px">
        <option value="all" selected>All fills</option>
        <option value="off">Hide fills</option>
      </select>
      <span id="tradeKey"><span><span class="green">▷</span><span class="red">▷</span> Entry · ◁ Exit</span><span>Simulated perp fills at <code>m+1</code></span></span>
      <span style="margin-left:auto" class="row" id="chips"></span>
    </div>

    <div id="selLine">Hover or click any candle, fill marker, or P&amp;L triangle to inspect.</div>
    <div id="avgKey" role="group" aria-label="Simple moving averages"></div>

    <div id="canvasWrap">
      <div id="loading">Decompressing embedded gzipped replay data…</div>
      <canvas id="expCanvas" style="display:none"></canvas>
      <div id="tradeTip" hidden></div>
    </div>

    <p id="expHint">
      Wheel to zoom at cursor · Drag to pan · Double-click to reset full window.
      Each candle covers <code>[m − step, m]</code> (closed bar ending at <code>m</code>). ▲ / ▼ mark the signal at exact close <code>m</code>; <code>▷</code> / <code>◁</code> and shaded P&amp;L right-triangles align strictly at execution minute <code>m + 1</code>.
    </p>
  </section>

  <section id="distribution">
    <div class="row wide">
      <h2>Net P&amp;L distribution</h2>
      <span class="dim" style="font-size:12px" id="distScope">Closed lots · USDT</span>
    </div>
    <div id="distSummary"></div>
    <div id="histBox"><canvas id="histCanvas"></canvas></div>
  </section>

  <details class="box">
    <summary>Trade history · <span id="trCount">0</span></summary>
    <div class="tbl-wrap"><table id="tblTrades"></table></div>
  </details>

  <div class="grid2">
    <details class="box" open>
      <summary>All 5 ETH intervals (5m–1D) · Spot 365d &amp; 700d (min lot, 5 bp)</summary>
      <div class="tbl-wrap"><table id="tblEth5"></table></div>
    </details>
    <details class="box" open>
      <summary>Six-market portfolio (1× g1, base 1m/5bp) &amp; Block-22 cap</summary>
      <div class="tbl-wrap"><table id="tblPort"></table></div>
    </details>
  </div>
</main>

<script>
const B64 = "__B64__";
const ETH_ROWS = __ETH_JSON__;
const PORT_ROWS = __PORT_JSON__;
const BOUNDS = __BOUNDS_JSON__;

const GREEN = '#4cdeac', RED = '#ff8291', BLUE = '#87d2f2', AMBER = '#f5b041', MUTED = '#8fa6c2';
const MA_SLOTS = [2, 4, 8, 16, 32, 64, 128, 256];
const MA_COLORS = ['#e7c065', '#88a6fe', '#d99efc', '#58dce5', '#ef93b5', '#b6d975', '#f9a774', '#dce2ef'];
const tone = v => v > 0 ? GREEN : v < 0 ? RED : MUTED;
const fmtPct = v => (v >= 0 ? '+' : '') + v.toFixed(2) + '%';
const fmtUsd = (v, d = 2) => (v >= 0 ? '+' : '') + v.toFixed(d);
const pCls = v => v > 0 ? 'green' : v < 0 ? 'red' : 'dim';

let DB = null;
const S = {
  days: 365, rule: 'dh', exit: 'reverse', tf: '4h', feed: 'spot', size: 'min', feeBp: 5,
  triMode: 'all', showFills: true, maOn: [true, true, true, true, true, true, true, true],
  tLeft: 0, tRight: 1,
  sim: null, hoverIdx: -1, hoverTrade: -1, selTrade: -1,
  drag: null, hitTris: [], hitMarkers: [], geom: null
};

function fmtKST(relMin, withSec = false) {
  const d = new Date((DB.base_min + relMin + 540) * 60000);
  const p = n => String(n).padStart(2, '0');
  return `${d.getUTCFullYear()}-${p(d.getUTCMonth()+1)}-${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}` + (withSec ? ':00' : '');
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
  return JSON.parse(await new Response(stream).text());
}

// Exact integer-thousandth-ETH ledger matching mdh_eth.py & swing-ma-crosses/check.py.
// Entry signals (sigs) are strictly independent of exit rule and open position.
function simulate(feed, tf, rule, days, sizeMode, feeBp, exitMode = 'reverse') {
  const fr = DB.frames[`${feed}_${tf}`];
  const pfr = DB.frames[`perp_${tf}`];
  const sigs = DB.signals[`${feed}_${tf}_${rule}`] || [];
  const end = DB.end_min;
  const start = end - days * 1440;
  const feeRate = feeBp / 10000;
  const needMA = exitMode === 'ma8' || exitMode === 'ma16';
  const mas = needMA ? ensureMAs(fr) : null;
  const maIdx = exitMode === 'ma8' ? 2 : 3;

  const carry = DB.carry;
  let ci = 0;
  while (ci < carry.length && carry[ci][0] < start) ci++;

  let si = 0;
  while (si < sigs.length && sigs[si][0] < start) si++;

  let cash = 1000.0, high = 1000.0, dd = 0.0, paid = 0.0, fees = 0.0, fund = 0.0;
  let held = 0, gross = 0, peakLong = 0, peakShort = 0;
  let pos = null; // {h, entry, cost, sigM, execM, pkH, streak}
  let nl = 0, ns = 0, nc = 0, wins = 0, blocked = 0;
  let longNet = 0, shortNet = 0, winSum = 0, lossSum = 0;
  let dead = false;
  const trades = [];
  const sigUp = sigs.filter(x => x[0] >= start && x[1] > 0).length;
  const sigDn = sigs.filter(x => x[0] >= start && x[1] < 0).length;

  function mark(px) {
    const eq = cash + held * px / 1000;
    if (eq > high) high = eq;
    const cdd = high > 0 ? 100 * (eq / high - 1) : -100;
    if (cdd < dd) dd = cdd;
    return eq;
  }

  function applyFundingUpTo(upToM) {
    while (ci < carry.length && carry[ci][0] <= upToM && carry[ci][0] < end) {
      const r = carry[ci][1];
      paid += r;
      if (held !== 0) {
        cash -= held * r / 1000;
        fund -= held * r / 1000;
      }
      ci++;
    }
  }

  function closePos(m, op, reason) {
    if (!pos || op <= 0 || dead) return;
    applyFundingUpTo(m);
    const fee = Math.abs(pos.h) * op * feeRate / 1000;
    const fndLot = -pos.h * (paid - pos.cost) / 1000;
    const entryFee = Math.abs(pos.h) * pos.entry * feeRate / 1000;
    const pnl = pos.h * (op - pos.entry - paid + pos.cost) / 1000 - entryFee - fee;
    nc++;
    if (pnl > 0) { wins++; winSum += pnl; } else { lossSum += pnl; }
    if (pos.h > 0) longNet += pnl; else shortNet += pnl;
    trades.push({
      id: trades.length + 1, side: pos.h > 0 ? 1 : -1, qty: Math.abs(pos.h) / 1000,
      sigM: pos.sigM, entryM: pos.execM, entryPx: pos.entry,
      exitSigM: m, exitM: m + 1, exitPx: op,
      fees: entryFee + fee, funding: fndLot, net: pnl, closed: true, reason
    });
    held -= pos.h; gross -= Math.abs(pos.h);
    cash += pos.h * op / 1000 - fee; fees += fee;
    pos = null;
    if (mark(op) <= 0) { dead = true; cash = 0; dd = -100; }
  }

  const n = fr.t.length;
  const eqArr = new Float64Array(n);
  const posArr = new Float64Array(n);

  function processSignal(sig) {
    const [m, d, op, s0, s1] = sig;
    if (m >= end || op <= 0 || dead) return;
    applyFundingUpTo(m);
    const execM = m + 1;
    if (pos !== null) {
      if (pos.h * d < 0) {
        closePos(m, op, 'reverse');
        if (dead) return;
      } else {
        return;
      }
    }
    let sz = 0;
    const eqNow = cash + held * op / 1000;
    if (eqNow <= 0) { dead = true; cash = 0; dd = -100; return; }
    if (sizeMode === 'min') {
      sz = s0;
      const fee = sz * op * feeRate / 1000;
      if (sz < s1 || (gross + sz) * op / 1000 > 5 * (eqNow - fee)) { blocked++; return; }
    } else {
      const lev = Number(sizeMode);
      sz = Math.floor((eqNow * lev / op) * 1000);
      if (sz * op / 1000 < 20) { blocked++; return; }
      let fee = sz * op * feeRate / 1000;
      if ((gross + sz) * op / 1000 > 5 * (eqNow - fee)) {
        sz = Math.floor((5 * eqNow / (op * (1 + 5 * feeRate))) * 1000) - gross;
        if (sz * op / 1000 < 20) { blocked++; return; }
      }
    }
    if (sz <= 0) { blocked++; return; }
    const fee = sz * op * feeRate / 1000;
    const h = sz * d;
    if (d > 0) nl++; else ns++;
    pos = { h, entry: op, cost: paid, sigM: m, execM, pkH: 0.0, streak: 0 };
    cash -= h * op / 1000 + fee; fees += fee;
    gross += sz; held += h;
    if (held > peakLong) peakLong = held;
    if (-held > peakShort) peakShort = -held;
    if (mark(op) <= 0) { dead = true; cash = 0; held = 0; pos = null; dd = -100; }
  }

  for (let i = 0; i < n; i++) {
    const bm = fr.t[i];
    if (bm < start) { eqArr[i] = 1000; posArr[i] = 0; continue; }
    while (si < sigs.length && sigs[si][0] < bm) {
      processSignal(sigs[si++]);
    }
    applyFundingUpTo(bm);
    const markPx = pfr.c[i];
    const eq = dead ? 0 : mark(markPx);
    if (eq <= 0 && !dead) { dead = true; cash = 0; held = 0; pos = null; dd = -100; }
    eqArr[i] = dead ? 0 : eq;
    posArr[i] = held / 1000;

    // Check early exit on completed bar bm (only for bars strictly after entry signal, executes at bm+1)
    if (pos !== null && !dead && exitMode !== 'reverse' && bm > pos.sigM && bm < end) {
      const side = pos.h > 0 ? 1 : -1;
      const hv = fr.hist[i], dv = fr.dh[i];
      let want = false;
      if (exitMode === 'dh_flip') {
        if (side * dv < 0) want = true;
      } else if (exitMode === 'dh_2') {
        pos.streak = (side * dv < 0) ? pos.streak + 1 : 0;
        if (pos.streak >= 2) want = true;
      } else if (exitMode === 'h_half') {
        if (side * hv > 0 && Math.abs(hv) > pos.pkH) pos.pkH = Math.abs(hv);
        if (pos.pkH > 0 && side * hv < 0.5 * pos.pkH) want = true;
      } else if (exitMode === 'h_zero') {
        if (side * hv < 0) want = true;
      } else if (needMA) {
        const mv = mas[maIdx][i];
        if (Number.isFinite(mv) && side * (fr.c[i] - mv) < 0) want = true;
      }
      if (want) {
        const op = fr.xo[i];
        if (op > 0) closePos(bm, op, exitMode);
      }
    }

    while (si < sigs.length && sigs[si][0] === bm) {
      processSignal(sigs[si++]);
    }
  }
  while (si < sigs.length && sigs[si][0] < end) processSignal(sigs[si++]);
  applyFundingUpTo(end);

  const finalPx = DB.final_perp;
  let ending = dead ? 0 : mark(finalPx);
  if (ending <= 0) { ending = 0; dead = true; dd = -100; }
  if (pos !== null && !dead) {
    const entryFee = Math.abs(pos.h) * pos.entry * feeRate / 1000;
    const fndLot = -pos.h * (paid - pos.cost) / 1000;
    const pnlOpen = pos.h * (finalPx - pos.entry - paid + pos.cost) / 1000 - entryFee;
    if (pos.h > 0) longNet += pnlOpen; else shortNet += pnlOpen;
    trades.push({
      id: trades.length + 1, side: pos.h > 0 ? 1 : -1, qty: Math.abs(pos.h) / 1000,
      sigM: pos.sigM, entryM: pos.execM, entryPx: pos.entry,
      exitSigM: end, exitM: end, exitPx: finalPx,
      fees: entryFee, funding: fndLot, net: pnlOpen, closed: false
    });
  }
  const grossPrice = (ending - 1000) + fees - fund;
  return {
    start, end, ending, netPct: (ending / 1000 - 1) * 100, dd,
    fees, fund, grossPrice, nl, ns, nc, wins, winRate: nc ? (100 * wins / nc) : 0,
    blocked, longNet, shortNet, winSum, lossSum,
    sigUp, sigDn, peakLong: peakLong / 1000, peakShort: peakShort / 1000, endPos: held / 1000,
    trades, eqArr, posArr, dead,
    visibleSigs: sigs.filter(x => x[0] >= start && x[0] <= end)
  };
}

function renderCompare() {
  const tfs = ['1h','4h','1D'], rules = ['dh','dh_turn','hzero'];
  const sLbl = S.size === 'min' ? '~20 USDT' : `${S.size}× all-in`;
  document.getElementById('cmpSub').textContent = `${S.feed === 'spot' ? 'Spot' : 'Perp'} · ${S.days} days · ${sLbl} · ${S.feeBp} bp · exit ${S.exit}`;
  let html = `<div class="cmp-lbl"><div>TF / Rule</div><div>Net return</div><div>Gross $</div><div>Signals</div><div>Closed</div><div>Win rate</div><div>Drawdown</div></div>`;
  for (const tf of tfs) for (const r of rules) {
    const res = (tf === S.tf && r === S.rule) ? S.sim : simulate(S.feed, tf, r, S.days, S.size, S.feeBp, S.exit);
    const act = tf === S.tf && r === S.rule;
    html += `<div class="cmp-col ${act?'active':''}" data-tf="${tf}" data-r="${r}">
      <div class="hd">${tf} ${r}</div>
      <div class="${pCls(res.netPct)}" style="font-weight:600">${fmtPct(res.netPct)}</div>
      <div class="${pCls(res.grossPrice)}">${fmtUsd(res.grossPrice, 1)}</div>
      <div>${res.sigUp + res.sigDn}</div>
      <div>${res.nc}</div>
      <div>${res.winRate.toFixed(1)}%</div>
      <div class="red">${res.dd.toFixed(2)}%</div>
    </div>`;
  }
  const grid = document.getElementById('cmpGrid');
  grid.innerHTML = html;
  grid.querySelectorAll('.cmp-col').forEach(el => el.addEventListener('click', () => {
    const tfChanged = el.dataset.tf !== S.tf;
    S.tf = el.dataset.tf; S.rule = el.dataset.r;
    document.getElementById('selTf').value = S.tf;
    document.getElementById('selRule').value = S.rule;
    recompute(tfChanged);
  }));
  const r = S.sim;
  document.getElementById('cmp-foot').textContent =
    `${S.tf} ${S.rule} · ${r.nl.toLocaleString()} long / ${r.ns.toLocaleString()} short entries · ${r.fees.toFixed(2)} USDT fees · ${fmtUsd(r.fund)} USDT funding · ${r.blocked} blocked`;
}

function renderStats() {
  const r = S.sim;
  document.getElementById('stats').innerHTML = `
    <div><small>${S.tf} ${S.rule} · Net return</small><b class="${pCls(r.netPct)}">${fmtPct(r.netPct)}</b><span class="sub">Gross price ${fmtUsd(r.grossPrice)} · Fees −${r.fees.toFixed(2)}</span></div>
    <div><small>Ending USDT</small><b>${r.ending.toFixed(2)}</b><span class="sub">Long ${fmtUsd(r.longNet)} · Short ${fmtUsd(r.shortNet)}</span></div>
    <div><small>Closed lots won</small><b>${r.winRate.toFixed(1)}%</b><span class="sub">${r.wins} wins / ${r.nc - r.wins} losses (${r.nc} closed)</span></div>
    <div><small>Max drawdown (bar-marked)</small><b class="red">${r.dd.toFixed(2)}%</b><span class="sub">Peak gross ${S.size==='min'?'~0.02×':S.size+'×'}</span></div>
  `;
  document.getElementById('expTitle').textContent = `${S.tf} ${S.rule} · exit ${S.exit} · Signals & positions`;
  document.getElementById('expRange').textContent = `${S.days} days · ${fmtKST(r.start).slice(0,10)} – ${fmtKST(r.end).slice(0,10)} KST`;
  document.getElementById('chips').innerHTML = `
    <span class="chip g">Peak long ${r.peakLong.toFixed(3)} ETH</span>
    <span class="chip r">Peak short ${r.peakShort.toFixed(3)} ETH</span>
    <span class="chip">End ${fmtUsd(r.endPos, 3)} ETH</span>
  `;
}

function ensureMAs(fr) {
  if (fr.mas) return fr.mas;
  const warm = fr.warm || [], c = fr.c, wl = warm.length, n = c.length;
  const all = new Float64Array(wl + n);
  for (let i = 0; i < wl; i++) all[i] = warm[i];
  for (let i = 0; i < n; i++) all[wl + i] = c[i];
  fr.mas = MA_SLOTS.map(p => {
    const out = new Float64Array(n);
    out.fill(NaN);
    let sum = 0;
    for (let i = 0; i < all.length; i++) {
      sum += all[i];
      if (i >= p) sum -= all[i - p];
      if (i >= p - 1 && i >= wl) out[i - wl] = sum / p;
    }
    return out;
  });
  return fr.mas;
}

const maButtons = [];
function initMAKey() {
  const box = document.getElementById('avgKey');
  box.innerHTML = '';
  maButtons.length = 0;
  MA_SLOTS.forEach((p, j) => {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'ma-btn';
    b.style.color = MA_COLORS[j];
    b.setAttribute('aria-pressed', String(S.maOn[j]));
    b.innerHTML = `MA${p} <b>—</b>`;
    b.onclick = () => {
      S.maOn[j] = !S.maOn[j];
      b.setAttribute('aria-pressed', String(S.maOn[j]));
      toggle.textContent = S.maOn.some(Boolean) ? 'Hide all' : 'Show all';
      draw();
    };
    box.appendChild(b);
    maButtons.push(b);
  });
  const toggle = document.createElement('button');
  toggle.type = 'button'; toggle.className = 'ma-all';
  toggle.textContent = 'Hide all';
  toggle.onclick = () => {
    const anyOn = S.maOn.some(Boolean);
    S.maOn.fill(!anyOn);
    maButtons.forEach((b, j) => b.setAttribute('aria-pressed', String(S.maOn[j])));
    toggle.textContent = anyOn ? 'Show all' : 'Hide all';
    draw();
  };
  box.appendChild(toggle);
}

function updateMALegend(fr, idx) {
  if (!maButtons.length || !fr || idx < 0 || idx >= fr.t.length) return;
  const mas = ensureMAs(fr);
  for (let j = 0; j < MA_SLOTS.length; j++) {
    const v = mas[j][idx];
    maButtons[j].querySelector('b').textContent = Number.isFinite(v) ? v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '—';
  }
}

function setZoomDays(days) {
  const end = DB.end_min;
  const start = Math.max(S.sim.start, end - days * 1440);
  S.tLeft = start; S.tRight = end;
  ['30','90'].forEach(d => document.getElementById('z'+d).setAttribute('aria-pressed', String(days === Number(d))));
  document.getElementById('zAll').setAttribute('aria-pressed', String(days >= S.days));
  draw();
}

function draw() {
  if (!DB || !S.sim) return;
  const cv = document.getElementById('expCanvas');
  const dpr = window.devicePixelRatio || 1;
  const rect = cv.getBoundingClientRect();
  if (!rect.width) return;
  cv.width = Math.round(rect.width * dpr);
  cv.height = Math.round(rect.height * dpr);
  const ctx = cv.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const W = rect.width, H = rect.height;
  ctx.clearRect(0, 0, W, H);

  const fr = DB.frames[`${S.feed}_${S.tf}`];
  const step = fr.step;
  const sim = S.sim;
  const padL = 62, padR = 54, pW = W - padL - padR;
  const top = 16, gap = 12, bot = 24, avail = H - top - bot - gap * 4;
  // 5 panes: Price (45%), MACD (16%), dH (13%), Equity (15%), Position (11%)
  const pH = avail * 0.45, hH = avail * 0.16, dH_H = avail * 0.13, eH = avail * 0.15, posH = avail * 0.11;
  const yP = top, yH = yP + pH + gap, yD = yH + hH + gap, yE = yD + dH_H + gap, yPos = yE + eH + gap;

  const tL = S.tLeft, tR = S.tRight, spanM = Math.max(step * 4, tR - tL);
  const xOf = m => padL + ((m - tL) / spanM) * pW;
  const mOf = x => tL + ((x - padL) / pW) * spanM;

  // Visible bar index range: candle i covers [fr.t[i] - step, fr.t[i]]
  let i0 = 0;
  while (i0 < fr.t.length - 1 && fr.t[i0] < tL - step) i0++;
  let i1 = i0;
  while (i1 < fr.t.length - 1 && fr.t[i1] - step <= tR) i1++;

  const mas = ensureMAs(fr);
  let pMin = Infinity, pMax = -Infinity, hMax = 1e-6, dMax = 1e-6, eMin = Infinity, eMax = -Infinity, posMax = 0.001;
  for (let i = i0; i <= i1; i++) {
    if (fr.t[i] < sim.start) continue;
    if (fr.l[i] < pMin) pMin = fr.l[i];
    if (fr.h[i] > pMax) pMax = fr.h[i];
    for (let j = 0; j < MA_SLOTS.length; j++) {
      if (!S.maOn[j]) continue;
      const mv = mas[j][i];
      if (Number.isFinite(mv)) { if (mv < pMin) pMin = mv; if (mv > pMax) pMax = mv; }
    }
    hMax = Math.max(hMax, Math.abs(fr.hist[i]), Math.abs(fr.m[i]), Math.abs(fr.s[i]));
    dMax = Math.max(dMax, Math.abs(fr.dh[i]));
    eMin = Math.min(eMin, sim.eqArr[i]);
    eMax = Math.max(eMax, sim.eqArr[i]);
    posMax = Math.max(posMax, Math.abs(sim.posArr[i]));
  }
  if (!Number.isFinite(pMin)) { pMin = 0; pMax = 100; eMin = 990; eMax = 1010; }
  const pPad = (pMax - pMin) * 0.08 || 1; pMin -= pPad; pMax += pPad;
  const ePad = (eMax - eMin) * 0.12 || 2; eMin -= ePad; eMax += ePad;
  const py = v => yP + pH - ((v - pMin) / (pMax - pMin)) * pH;
  const hy = v => yH + hH / 2 - (v / (hMax * 1.12)) * (hH / 2);
  const dy = v => yD + dH_H / 2 - (v / (dMax * 1.12)) * (dH_H / 2);
  const ey = v => yE + eH - ((v - eMin) / (eMax - eMin)) * eH;
  const qy = v => yPos + posH / 2 - (v / (posMax * 1.15)) * (posH / 2);

  S.geom = { padL, pW, yP, pH, yPos, posH, xOf, mOf, py, i0, i1, step, fr };

  ctx.font = '11px -apple-system,BlinkMacSystemFont,system-ui,sans-serif';
  const drawPane = (yy, hh, label, topTxt, midTxt, botTxt, zeroY) => {
    ctx.strokeStyle = '#18273a'; ctx.lineWidth = 1;
    ctx.strokeRect(padL, yy, pW, hh);
    ctx.fillStyle = '#9bb2cc'; ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    ctx.fillText(label, padL + 6, yy + 3);
    ctx.fillStyle = '#7f97b4'; ctx.textAlign = 'left';
    ctx.fillText(topTxt, padL + pW + 5, yy + 1);
    if (midTxt !== null) { ctx.textBaseline = 'middle'; ctx.fillText(midTxt, padL + pW + 5, yy + hh / 2); }
    ctx.textBaseline = 'bottom'; ctx.fillText(botTxt, padL + pW + 5, yy + hh);
    if (zeroY !== null) {
      ctx.save(); ctx.setLineDash([3,3]); ctx.strokeStyle = '#2c415c';
      ctx.beginPath(); ctx.moveTo(padL, zeroY); ctx.lineTo(padL + pW, zeroY); ctx.stroke();
      ctx.restore();
    }
  };
  drawPane(yP, pH, `ETH ${S.feed} · ${S.tf}`, pMax.toFixed(0), ((pMin+pMax)/2).toFixed(0), pMin.toFixed(0), null);
  drawPane(yH, hH, '', hMax.toFixed(1), '0', (-hMax).toFixed(1), hy(0));
  drawPane(yD, dH_H, '', dMax.toFixed(1), '0', (-dMax).toFixed(1), dy(0));
  // Colored live MACD / S / H / State & dH readouts in pane headers
  const ri = (S.hoverIdx >= i0 && S.hoverIdx <= i1) ? S.hoverIdx : i1;
  updateMALegend(fr, ri);
  const drawSegments = (xStart, yTop, segs) => {
    let cx = xStart;
    ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    for (const [txt, col] of segs) {
      ctx.fillStyle = col;
      ctx.fillText(txt, cx, yTop);
      cx += ctx.measureText(txt).width + 8;
    }
  };
  if (ri >= 0 && ri < fr.t.length) {
    drawSegments(padL + 6, yH + 3, [
      ['MACD · 12/26/9', '#9bb2cc'],
      [`Value ${fmtUsd(fr.m[ri], 3)}`, '#6fcffe'],
      [`S ${fmtUsd(fr.s[ri], 3)}`, '#ffb565'],
      [`H ${fmtUsd(fr.hist[ri], 3)}`, tone(fr.hist[ri])],
      [`S${fr.st[ri]}`, '#c7d9ec']
    ]);
    drawSegments(padL + 6, yD + 3, [
      ['Hist Diff · dH = H[t] − H[t−1]', '#9bb2cc'],
      [`dH ${fmtUsd(fr.dh[ri], 3)}`, fr.dh[ri] >= 0 ? '#6fcffe' : AMBER]
    ]);
  }
  drawPane(yE, eH, `Net equity · ${sim.ending.toFixed(2)} USDT (${fmtPct(sim.netPct)})`, eMax.toFixed(1), null, eMin.toFixed(1), (1000>=eMin&&1000<=eMax)?ey(1000):null);
  drawPane(yPos, posH, `Net position · ${fmtUsd(sim.endPos, 3)} ETH`, '+'+posMax.toFixed(3), '0', '-'+posMax.toFixed(3), qy(0));

  // Clip helper
  const clipPane = (yy, hh) => { ctx.save(); ctx.beginPath(); ctx.rect(padL, yy, pW, hh); ctx.clip(); };

  // 1. Candles: each covers [m - step, m], wick at center m - step/2
  const pxPerBar = (step / spanM) * pW;
  const cw = Math.max(1, pxPerBar * 0.72);
  clipPane(yP, pH);
  for (let i = i0; i <= i1; i++) {
    const m = fr.t[i];
    if (m < sim.start) continue;
    const xc = xOf(m - step / 2);
    const up = fr.c[i] >= fr.o[i];
    ctx.strokeStyle = up ? '#2eb886' : '#e05a68';
    ctx.fillStyle = up ? '#2eb886' : '#e05a68';
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(xc, py(fr.h[i])); ctx.lineTo(xc, py(fr.l[i])); ctx.stroke();
    const yt = py(Math.max(fr.o[i], fr.c[i])), yb = py(Math.min(fr.o[i], fr.c[i]));
    ctx.fillRect(xc - cw / 2, yt, cw, Math.max(1, yb - yt));
  }

  // 1b. Simple moving average overlays (MA2..MA256, exact swing-ma-crosses palette)
  for (let j = 0; j < MA_SLOTS.length; j++) {
    if (!S.maOn[j]) continue;
    const arr = mas[j];
    ctx.strokeStyle = MA_COLORS[j];
    ctx.lineWidth = 1.1;
    ctx.beginPath();
    let on = false;
    for (let i = i0; i <= i1; i++) {
      const m = fr.t[i]; if (m < sim.start) continue;
      const mv = arr[i];
      if (!Number.isFinite(mv)) { on = false; continue; }
      const xc = xOf(m - step / 2), yv = py(mv);
      if (!on) { ctx.moveTo(xc, yv); on = true; } else ctx.lineTo(xc, yv);
    }
    ctx.stroke();
  }

  // 2. Shaded P&L right-triangles (exact swing-ma-crosses geometry, x0 = entryM = m+1, x1 = exitM = exit_m+1!)
  S.hitTris = [];
  const drawTri = (tr, fillA, strokeA, lw) => {
    const x0 = xOf(tr.entryM), x1 = xOf(tr.exitM), y0 = py(tr.entryPx), y1 = py(tr.exitPx);
    const col = tone(tr.net);
    ctx.lineJoin = 'round';
    ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y0); ctx.lineTo(x1, y1); ctx.closePath();
    ctx.globalAlpha = fillA; ctx.fillStyle = col; ctx.fill();
    ctx.globalAlpha = strokeA; ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.stroke();
    ctx.globalAlpha = 1;
  };
  for (let ti = 0; ti < sim.trades.length; ti++) {
    const tr = sim.trades[ti];
    if (tr.exitM < tL || tr.entryM > tR) continue;
    S.hitTris.push({ ti, tr, x0: xOf(tr.entryM), x1: xOf(tr.exitM), y0: py(tr.entryPx), y1: py(tr.exitPx) });
    if (S.triMode === 'all' && tr.closed) {
      drawTri(tr, 0.13, 0.42, 0.85);
    }
  }
  const activeTi = S.hoverTrade >= 0 ? S.hoverTrade : S.selTrade;
  if (activeTi >= 0 && S.triMode !== 'off') {
    const tr = sim.trades[activeTi];
    if (tr && tr.exitM >= tL && tr.entryM <= tR) {
      drawTri(tr, 0.28, 0.96, 1.35);
      // On-chart pill label (before fee & after fee) anchored to the triangle's vertical edge
      const x1 = xOf(tr.exitM), y0 = py(tr.entryPx), y1 = py(tr.exitPx);
      const preFee = tr.net + tr.fees;
      const lbl = `Pre ${fmtUsd(preFee, 2)} · Net ${fmtUsd(tr.net, 2)} USDT`;
      ctx.font = '600 11px -apple-system,BlinkMacSystemFont,system-ui,sans-serif';
      const tw = ctx.measureText(lbl).width + 12, th = 20;
      const lx = Math.max(padL + 4, Math.min(padL + pW - tw - 4, (x1 + 8 + tw <= padL + pW) ? x1 + 8 : x1 - tw - 8));
      const ly = Math.max(yP + 18, Math.min(yP + pH - th - 4, (y0 + y1) / 2 - th / 2));
      ctx.fillStyle = 'rgba(10,18,30,0.92)';
      ctx.strokeStyle = tone(tr.net);
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.roundRect(lx, ly, tw, th, 4); ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#e6eef9'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
      ctx.fillText(lbl, lx + 6, ly + th / 2);
      ctx.font = '11px -apple-system,BlinkMacSystemFont,system-ui,sans-serif';
    }
  }

  // 3. Signal triangles ▲ / ▼ at EXACT confirming close m
  for (const sig of sim.visibleSigs) {
    const m = sig[0], d = sig[1];
    if (m < tL || m > tR) continue;
    const bi = Math.round((m - fr.t[0]) / step);
    if (bi < 0 || bi >= fr.t.length) continue;
    const x = xOf(m);
    ctx.fillStyle = d > 0 ? GREEN : RED;
    const r = Math.min(4.2, Math.max(2.4, pxPerBar * 0.28));
    ctx.beginPath();
    if (d > 0) {
      const y = py(fr.l[bi]) + r + 3;
      ctx.moveTo(x, y - r); ctx.lineTo(x + r * 0.85, y + r * 0.65); ctx.lineTo(x - r * 0.85, y + r * 0.65);
    } else {
      const y = py(fr.h[bi]) - r - 3;
      ctx.moveTo(x, y + r); ctx.lineTo(x + r * 0.85, y - r * 0.65); ctx.lineTo(x - r * 0.85, y - r * 0.65);
    }
    ctx.closePath(); ctx.fill();
  }

  // 4. Fill outline arrows ▷ (entry) / ◁ (exit) at EXACT execution minute m + 1
  S.hitMarkers = [];
  const drawArrow = (x, y, isEntry, color, r, lw) => {
    const tail = x + (isEntry ? -r : r);
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(tail, y - r * 0.66); ctx.lineTo(tail, y + r * 0.66); ctx.closePath();
    ctx.strokeStyle = '#06101e'; ctx.lineWidth = lw + 1.2; ctx.stroke();
    ctx.strokeStyle = color; ctx.lineWidth = lw; ctx.stroke();
  };
  if (S.showFills) {
    const baseR = Math.min(7.2, Math.max(4.5, pxPerBar * 0.35));
    for (let ti = 0; ti < sim.trades.length; ti++) {
      const tr = sim.trades[ti];
      const strong = ti === activeTi;
      const rr = strong ? baseR + 2.4 : baseR;
      const lw = strong ? 1.45 : 1.0;
      if (tr.entryM >= tL && tr.entryM <= tR) {
        const xe = xOf(tr.entryM), ye = py(tr.entryPx);
        drawArrow(xe, ye, true, tone(tr.side), rr, lw);
        S.hitMarkers.push({ ti, tr, x: xe, y: ye, isEntry: true });
      }
      if (tr.closed && tr.exitM >= tL && tr.exitM <= tR) {
        const xx = xOf(tr.exitM), yx = py(tr.exitPx);
        drawArrow(xx, yx, false, tone(-tr.side), rr, lw);
        S.hitMarkers.push({ ti, tr, x: xx, y: yx, isEntry: false });
      }
    }
  }
  ctx.restore(); // end price clip

  // 5. MACD H bars + Value (MACD) line + Signal (S) line
  const bw = Math.max(1, pxPerBar * 0.72);
  clipPane(yH, hH);
  for (let i = i0; i <= i1; i++) {
    const m = fr.t[i]; if (m < sim.start) continue;
    const xc = xOf(m - step / 2), hv = fr.hist[i], dv = fr.dh[i];
    ctx.fillStyle = hv >= 0 ? (dv >= 0 ? 'rgba(76,222,172,0.72)' : 'rgba(76,222,172,0.28)') : (dv <= 0 ? 'rgba(255,130,145,0.72)' : 'rgba(255,130,145,0.28)');
    const y0 = hy(0), y1 = hy(hv);
    ctx.fillRect(xc - bw / 2, Math.min(y0, y1), bw, Math.max(1, Math.abs(y1 - y0)));
  }
  const strokeSeries = (arr, color, lw) => {
    ctx.strokeStyle = color; ctx.lineWidth = lw;
    ctx.beginPath();
    let on = false;
    for (let i = i0; i <= i1; i++) {
      const m = fr.t[i]; if (m < sim.start) continue;
      const xc = xOf(m - step / 2), yv = hy(arr[i]);
      if (!on) { ctx.moveTo(xc, yv); on = true; } else ctx.lineTo(xc, yv);
    }
    ctx.stroke();
  };
  strokeSeries(fr.m, '#6fcffe', 1.35);
  strokeSeries(fr.s, '#ffb565', 1.35);
  ctx.restore();

  clipPane(yD, dH_H);
  for (let i = i0; i <= i1; i++) {
    const m = fr.t[i]; if (m < sim.start) continue;
    const xc = xOf(m - step / 2), dv = fr.dh[i];
    ctx.fillStyle = dv >= 0 ? BLUE : AMBER;
    const y0 = dy(0), y1 = dy(dv);
    ctx.fillRect(xc - bw / 2, Math.min(y0, y1), bw, Math.max(1, Math.abs(y1 - y0)));
  }
  ctx.restore();

  // 6. Bar-marked Net Equity
  clipPane(yE, eH);
  ctx.strokeStyle = BLUE; ctx.lineWidth = 1.6;
  ctx.beginPath();
  let started = false;
  for (let i = i0; i <= i1; i++) {
    const m = fr.t[i]; if (m < sim.start) continue;
    const x = xOf(m), y = ey(sim.eqArr[i]);
    if (!started) { ctx.moveTo(x, y); started = true; } else ctx.lineTo(x, y);
  }
  ctx.stroke();
  ctx.restore();

  // 7. Net Position (step fill)
  clipPane(yPos, posH);
  const q0 = qy(0);
  for (let i = i0; i <= i1; i++) {
    const m = fr.t[i]; if (m < sim.start) continue;
    const pv = sim.posArr[i]; if (pv === 0) continue;
    const x0 = xOf(m - step), x1 = xOf(m), y1 = qy(pv);
    ctx.fillStyle = pv > 0 ? 'rgba(76,222,172,0.45)' : 'rgba(255,130,145,0.45)';
    ctx.fillRect(x0, Math.min(q0, y1), Math.max(1, x1 - x0), Math.max(1, Math.abs(y1 - q0)));
  }
  ctx.restore();

  // Vertical time crosshair
  if (S.hoverIdx >= 0 && S.hoverIdx < fr.t.length) {
    const x = xOf(fr.t[S.hoverIdx]);
    if (x >= padL && x <= padL + pW) {
      ctx.save(); ctx.setLineDash([2,2]); ctx.strokeStyle = 'rgba(200,225,250,0.4)';
      ctx.beginPath(); ctx.moveTo(x, yP); ctx.lineTo(x, yPos + posH); ctx.stroke();
      ctx.restore();
    }
  }

  // X-axis ticks (exact KST)
  ctx.fillStyle = '#8fa6c2'; ctx.textBaseline = 'top';
  for (let k = 0; k <= 6; k++) {
    const tm = tL + (k / 6) * spanM;
    ctx.textAlign = k === 0 ? 'left' : k === 6 ? 'right' : 'center';
    ctx.fillText(spanM < 10 * 1440 ? fmtShort(tm) : fmtKST(tm).slice(0, 10), xOf(tm), H - bot + 6);
  }
}

function drawHistogram() {
  const closed = S.sim.trades.filter(t => t.closed);
  const ds = document.getElementById('distSummary');
  const cv = document.getElementById('histCanvas');
  const dpr = window.devicePixelRatio || 1;
  const rect = cv.getBoundingClientRect();
  if (!rect.width) return;
  cv.width = Math.round(rect.width * dpr);
  cv.height = Math.round(rect.height * dpr);
  const ctx = cv.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const W = rect.width, H = rect.height;
  ctx.clearRect(0, 0, W, H);

  if (!closed.length) {
    ds.innerHTML = '<span>No closed trades in this window.</span>';
    return;
  }
  const nets = closed.map(t => t.net);
  const avgW = S.sim.wins ? S.sim.winSum / S.sim.wins : 0;
  const losses = closed.length - S.sim.wins;
  const avgL = losses ? S.sim.lossSum / losses : 0;
  ds.innerHTML = `
    <span>Closed <strong>${closed.length}</strong></span>
    <span>Wins <strong class="green">${S.sim.wins}</strong> (${fmtUsd(S.sim.winSum)} USDT · avg ${fmtUsd(avgW)})</span>
    <span>Losses <strong class="red">${losses}</strong> (${fmtUsd(S.sim.lossSum)} USDT · avg ${fmtUsd(avgL)})</span>
    <span>Best <strong class="green">${fmtUsd(Math.max(...nets))}</strong></span>
    <span>Worst <strong class="red">${fmtUsd(Math.min(...nets))}</strong></span>
  `;

  // Symmetric bins around 0
  const maxAbs = Math.max(0.01, ...nets.map(Math.abs));
  const halfBins = 16;
  const counts = new Int32Array(halfBins * 2);
  for (const v of nets) {
    let b = Math.floor((v / maxAbs) * halfBins) + halfBins;
    if (b < 0) b = 0; if (b >= halfBins * 2) b = halfBins * 2 - 1;
    counts[b]++;
  }
  const maxC = Math.max(1, ...counts);
  const padL = 36, padR = 12, padT = 10, padB = 22, pW = W - padL - padR, pH = H - padT - padB;
  const bw = pW / (halfBins * 2);
  for (let b = 0; b < halfBins * 2; b++) {
    const c = counts[b]; if (!c) continue;
    const bh = (c / maxC) * pH;
    ctx.fillStyle = b >= halfBins ? 'rgba(76,222,172,0.78)' : 'rgba(255,130,145,0.78)';
    ctx.fillRect(padL + b * bw + 1, padT + pH - bh, Math.max(1, bw - 2), bh);
  }
  // Zero line
  const xz = padL + halfBins * bw;
  ctx.strokeStyle = '#6f87a6'; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(xz, padT); ctx.lineTo(xz, padT + pH); ctx.stroke();
  ctx.fillStyle = '#8fa6c2'; ctx.font = '11px -apple-system,BlinkMacSystemFont,system-ui,sans-serif';
  ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillText(`-${maxAbs.toFixed(1)}`, padL, padT + pH + 5);
  ctx.textAlign = 'center'; ctx.fillText('0', xz, padT + pH + 5);
  ctx.textAlign = 'right'; ctx.fillText(`+${maxAbs.toFixed(1)} USDT`, padL + pW, padT + pH + 5);
  ctx.textAlign = 'right'; ctx.textBaseline = 'top'; ctx.fillText(String(maxC), padL - 5, padT);
  ctx.textBaseline = 'bottom'; ctx.fillText('0', padL - 5, padT + pH);
}

function renderTradeTable() {
  const trs = S.sim.trades;
  document.getElementById('trCount').textContent = trs.length;
  const rows = trs.slice().reverse().slice(0, 600).map(tr => `
    <tr class="click ${tr.id-1===S.selTrade?'sel':''}" data-ti="${tr.id-1}">
      <td>#${tr.id}</td>
      <td class="l ${tr.side>0?'green':'red'}">${tr.side>0?'Long':'Short'}</td>
      <td class="l">${fmtKST(tr.entryM)}</td>
      <td>${tr.entryPx.toFixed(2)}</td>
      <td class="l">${tr.closed ? fmtKST(tr.exitM) : 'OPEN'}</td>
      <td>${tr.exitPx.toFixed(2)}</td>
      <td>${tr.qty.toFixed(3)}</td>
      <td class="red">-${tr.fees.toFixed(3)}</td>
      <td class="${pCls(tr.net)}">${fmtUsd(tr.net, 3)}</td>
    </tr>
  `).join('');
  document.getElementById('tblTrades').innerHTML = `<thead><tr><th>#</th><th class="l">Side</th><th class="l">Entry (m+1 KST)</th><th>Entry</th><th class="l">Exit (m+1 KST)</th><th>Exit</th><th>ETH</th><th>Fees</th><th>Net USDT</th></tr></thead><tbody>${rows}</tbody>`;
  document.querySelectorAll('#tblTrades tr.click').forEach(tr => tr.addEventListener('click', () => {
    focusTrade(Number(tr.dataset.ti));
  }));
}

function renderRefTables() {
  const tfs = ['5m','15m','1h','4h','1D'], rules = ['dh','dh_turn','hzero'];
  const erows = [];
  for (const tf of tfs) for (const r of rules) {
    const x = ETH_ROWS.find(q => q.feed === S.feed && q.tf === tf && q.rule === r && q.days === 365);
    const x7 = ETH_ROWS.find(q => q.feed === S.feed && q.tf === tf && q.rule === r && q.days === 700);
    if (!x) continue;
    const gross = (x.ending - 1000) + x.fees - x.funding;
    erows.push(`<tr><td class="l">${tf} ${r}</td><td class="${pCls(x.net_pct)}">${fmtPct(x.net_pct)}</td><td class="${pCls(x7.net_pct)}">${fmtPct(x7.net_pct)}</td><td class="${pCls(gross)}">${fmtUsd(gross)}</td><td class="red">-${x.fees.toFixed(1)}</td><td>${x.closed}</td><td>${x.win_rate.toFixed(1)}%</td></tr>`);
  }
  document.getElementById('tblEth5').innerHTML = `<thead><tr><th class="l">TF Rule</th><th>365d %</th><th>700d %</th><th>Gross $</th><th>Fees $</th><th>Closed</th><th>Win %</th></tr></thead><tbody>${erows.join('')}</tbody>`;

  const bMap = Object.fromEntries(BOUNDS.map(b => [b.rule, b]));
  const prows = PORT_ROWS.filter(r => r.rule.endsWith('_g1')).sort((a,b) => a.month_loss - b.month_loss).map(r => {
    const br = bMap[r.rule.replace(/_g1$/, '')];
    return `<tr><td class="l">${r.rule}</td><td class="${pCls(r.older)}">${r.older.toFixed(1)}%</td><td class="${pCls(r.middle)}">${r.middle.toFixed(1)}%</td><td class="${pCls(r.recent)}">${r.recent.toFixed(1)}%</td><td class="red">${r.worst_dd.toFixed(1)}%</td><td>${r.month_loss}</td><td class="${br&&br.excluded?'red':'green'}">${br?br.limit.toFixed(0)+(br.excluded?' ✗':' ✓'):'—'}</td></tr>`;
  }).join('');
  document.getElementById('tblPort').innerHTML = `<thead><tr><th class="l">Rule (1× g1)</th><th>Older</th><th>Middle</th><th>Recent</th><th>DD</th><th>Loss mo</th><th>B22 cap</th></tr></thead><tbody>${prows}</tbody>`;
}

function showTip(tr, mx, my) {
  const box = document.getElementById('tradeTip');
  if (!tr) { box.hidden = true; return; }
  const preFee = tr.net + tr.fees;
  const notional = tr.qty * tr.entryPx;
  const prePct = notional > 0 ? (preFee / notional) * 100 : 0;
  const netPct = notional > 0 ? (tr.net / notional) * 100 : 0;
  box.hidden = false;
  box.innerHTML = `
    <strong class="${tr.side>0?'green':'red'}">${tr.side>0?'Long':'Short'} #${tr.id}</strong> · ${tr.qty.toFixed(3)} ETH (${notional.toFixed(1)} USDT)<br>
    <span class="dim">Signal close:</span> ${fmtKST(tr.sigM)} KST<br>
    <span class="dim">Entry (m+1):</span> <b>${fmtKST(tr.entryM)}</b> @ ${tr.entryPx.toFixed(2)}<br>
    <span class="dim">${tr.closed ? `Exit (${tr.reason || 'reverse'}, m+1):` : 'Open mark:'}</span> ${tr.closed ? `<b>${fmtKST(tr.exitM)}</b> @ ${tr.exitPx.toFixed(2)}` : `${tr.exitPx.toFixed(2)}`}<br>
    <div style="margin-top:4px;padding-top:4px;border-top:1px solid #263b54">
      <span class="dim">Before fee:</span> <b class="${pCls(preFee)}">${fmtUsd(preFee, 3)} USDT</b> <span class="dim">(${fmtPct(prePct)})</span><br>
      <span class="dim">Fees:</span> <span class="red">−${tr.fees.toFixed(3)}</span> · <span class="dim">Fund:</span> ${fmtUsd(tr.funding, 3)}<br>
      <span class="dim">After fee (net):</span> <b class="${pCls(tr.net)}">${fmtUsd(tr.net, 3)} USDT</b> <span class="dim">(${fmtPct(netPct)})</span>
    </div>
  `;
  const wrap = document.getElementById('canvasWrap').getBoundingClientRect();
  box.style.left = Math.min(wrap.width - 286, Math.max(8, mx + 14)) + 'px';
  box.style.top = Math.max(8, Math.min(wrap.height - 165, my - 135)) + 'px';
}

function pointInTri(px, py, x0, y0, x1, y1) {
  const d1 = (px - x1) * (y0 - y0) - (x0 - x1) * (py - y0);
  const d2 = (px - x1) * (y0 - y1) - (x1 - x1) * (py - y1);
  const d3 = (px - x0) * (y1 - y0) - (x1 - x0) * (py - y0);
  const hasNeg = (d1 < 0) || (d2 < 0) || (d3 < 0);
  const hasPos = (d1 > 0) || (d2 > 0) || (d3 > 0);
  return !(hasNeg && hasPos);
}

function focusTrade(ti) {
  const trs = S.sim.trades;
  if (!trs.length || ti < 0 || ti >= trs.length) return;
  S.selTrade = ti;
  const tr = trs[ti];
  const half = Math.max((tr.exitM - tr.entryM) * 3, S.geom ? S.geom.step * 24 : 240 * 24);
  const mid = (tr.entryM + tr.exitM) / 2;
  S.tLeft = Math.max(S.sim.start, mid - half);
  S.tRight = Math.min(S.sim.end, S.tLeft + half * 2);
  const preFee = tr.net + tr.fees;
  document.getElementById('selLine').innerHTML =
    `Selected <b>#${tr.id}</b> · <span class="${tr.side>0?'green':'red'}">${tr.side>0?'Long':'Short'}</span> ${tr.qty.toFixed(3)} ETH · Entry <b>${fmtKST(tr.entryM)} KST</b> @ ${tr.entryPx.toFixed(2)} → ${tr.closed?`Exit <b>${fmtKST(tr.exitM)} KST</b> @ ${tr.exitPx.toFixed(2)}`:'Open'} · Pre-fee <b class="${pCls(preFee)}">${fmtUsd(preFee,3)}</b> · Net <b class="${pCls(tr.net)}">${fmtUsd(tr.net,3)} USDT</b>`;
  ['30','90','All'].forEach(k => document.getElementById('z'+k).setAttribute('aria-pressed','false'));
  draw();
  renderTradeTable();
}

function recompute(resetZoom) {
  S.sim = simulate(S.feed, S.tf, S.rule, S.days, S.size, S.feeBp, S.exit);
  S.selTrade = -1; S.hoverTrade = -1;
  renderStats();
  renderCompare();
  drawHistogram();
  renderTradeTable();
  renderRefTables();
  if (resetZoom) setZoomDays(Math.min(90, S.days)); else {
    S.tLeft = Math.max(S.sim.start, S.tLeft);
    S.tRight = Math.min(S.sim.end, Math.max(S.tRight, S.tLeft + 240 * 10));
    draw();
  }
}

// Mouse interactions
const cv = document.getElementById('expCanvas');
cv.addEventListener('wheel', ev => {
  ev.preventDefault();
  if (!S.geom) return;
  const rect = cv.getBoundingClientRect();
  const frac = Math.max(0, Math.min(1, (ev.clientX - rect.left - S.geom.padL) / S.geom.pW));
  const span = S.tRight - S.tLeft;
  const nspan = Math.max(S.geom.step * 8, Math.min(S.sim.end - S.sim.start, span * (ev.deltaY > 0 ? 1.22 : 0.8)));
  const mid = S.tLeft + frac * span;
  S.tLeft = Math.max(S.sim.start, mid - frac * nspan);
  S.tRight = Math.min(S.sim.end, S.tLeft + nspan);
  ['30','90','All'].forEach(k => document.getElementById('z'+k).setAttribute('aria-pressed','false'));
  draw();
}, { passive: false });

cv.addEventListener('mousedown', ev => { S.drag = { x: ev.clientX, tL: S.tLeft, tR: S.tRight, moved: false }; });
window.addEventListener('mouseup', () => { S.drag = null; });
cv.addEventListener('mousemove', ev => {
  if (!S.geom) return;
  const rect = cv.getBoundingClientRect();
  const mx = ev.clientX - rect.left, my = ev.clientY - rect.top;
  if (S.drag) {
    const dx = ev.clientX - S.drag.x;
    if (Math.abs(dx) > 3) S.drag.moved = true;
    const span = S.drag.tR - S.drag.tL;
    const shift = -(dx / S.geom.pW) * span;
    S.tLeft = Math.max(S.sim.start, Math.min(S.sim.end - span, S.drag.tL + shift));
    S.tRight = S.tLeft + span;
    showTip(null);
    draw();
    return;
  }
  const m = S.geom.mOf(mx);
  const bi = Math.round((m + S.geom.step / 2 - S.geom.fr.t[0]) / S.geom.step);
  S.hoverIdx = (bi >= 0 && bi < S.geom.fr.t.length) ? bi : -1;
  if (S.hoverIdx >= 0) {
    const f = S.geom.fr;
    document.getElementById('selLine').textContent =
      `Closed bar ending ${fmtKST(f.t[bi])} KST · O ${f.o[bi]} H ${f.h[bi]} L ${f.l[bi]} C ${f.c[bi]} · MACD ${fmtUsd(f.m[bi],3)} · S ${fmtUsd(f.s[bi],3)} · H ${fmtUsd(f.hist[bi],3)} · dH ${fmtUsd(f.dh[bi],3)} · S${f.st[bi]} · Eq ${S.sim.eqArr[bi].toFixed(2)} · Pos ${fmtUsd(S.sim.posArr[bi],3)} ETH`;
  }
  // Hit-test fill markers first, then P&L triangles, then fallback to thin/flat triangle under cursor
  let hit = -1;
  let bestD = 12;
  for (const mk of S.hitMarkers) {
    const d = Math.hypot(mk.x - mx, mk.y - my);
    if (d < bestD) { bestD = d; hit = mk.ti; }
  }
  if (hit < 0 && my >= S.geom.yP && my <= S.geom.yP + S.geom.pH) {
    for (let k = S.hitTris.length - 1; k >= 0; k--) {
      const t = S.hitTris[k];
      if (mx >= t.x0 - 2 && mx <= t.x1 + 2 && pointInTri(mx, my, t.x0, t.y0, t.x1, t.y1)) {
        hit = t.ti; break;
      }
    }
    if (hit < 0) {
      let bestY = 18;
      for (let k = S.hitTris.length - 1; k >= 0; k--) {
        const t = S.hitTris[k];
        if (mx >= t.x0 - 3 && mx <= t.x1 + 3) {
          const lo = Math.min(t.y0, t.y1), hi = Math.max(t.y0, t.y1);
          const dy = my < lo ? lo - my : my > hi ? my - hi : 0;
          if (dy < bestY) { bestY = dy; hit = t.ti; }
        }
      }
    }
  }
  S.hoverTrade = hit;
  showTip(hit >= 0 ? S.sim.trades[hit] : null, mx, my);
  draw();
});
cv.addEventListener('click', () => {
  if (S.drag && S.drag.moved) return;
  if (S.hoverTrade >= 0) { S.selTrade = S.hoverTrade; renderTradeTable(); draw(); }
});
cv.addEventListener('mouseleave', () => { S.hoverIdx = -1; S.hoverTrade = -1; showTip(null); draw(); });
cv.addEventListener('dblclick', () => setZoomDays(S.days));

// Control listeners
document.getElementById('period').addEventListener('change', e => { S.days = Number(e.target.value); recompute(true); });
document.getElementById('selRule').addEventListener('change', e => { S.rule = e.target.value; recompute(false); });
document.getElementById('selExit').addEventListener('change', e => { S.exit = e.target.value; recompute(false); });
document.getElementById('selSize').addEventListener('change', e => { S.size = e.target.value; recompute(false); });
document.getElementById('selFee').addEventListener('change', e => { S.feeBp = Number(e.target.value); recompute(false); });
document.getElementById('selFeed').addEventListener('change', e => { S.feed = e.target.value; recompute(false); });
document.getElementById('selTf').addEventListener('change', e => { S.tf = e.target.value; recompute(true); });
document.getElementById('selTri').addEventListener('change', e => { S.triMode = e.target.value; draw(); });
document.getElementById('selFills').addEventListener('change', e => { S.showFills = e.target.value === 'all'; draw(); });
document.getElementById('z30').addEventListener('click', () => setZoomDays(30));
document.getElementById('z90').addEventListener('click', () => setZoomDays(90));
document.getElementById('zAll').addEventListener('click', () => setZoomDays(S.days));
document.getElementById('tPrev').addEventListener('click', () => {
  const n = S.sim.trades.length; if (!n) return;
  focusTrade(S.selTrade <= 0 ? n - 1 : S.selTrade - 1);
});
document.getElementById('tNext').addEventListener('click', () => {
  const n = S.sim.trades.length; if (!n) return;
  focusTrade(S.selTrade < 0 ? 0 : (S.selTrade + 1) % n);
});
document.getElementById('tLatest').addEventListener('click', () => {
  const n = S.sim.trades.length; if (n) focusTrade(n - 1);
});
window.addEventListener('resize', () => { draw(); drawHistogram(); });

unpackData().then(data => {
  DB = data;
  initMAKey();
  document.getElementById('loading').style.display = 'none';
  cv.style.display = 'block';
  recompute(true);
});
</script>
</body>
</html>
"""

out = (
    HTML.replace("__B64__", b64_data, 1)
    .replace("__ETH_JSON__", eth_json, 1)
    .replace("__PORT_JSON__", port_base, 1)
    .replace("__BOUNDS_JSON__", bounds_json, 1)
)
(BASE / "replay.html").write_text(out, encoding="utf-8")
js = out.rsplit("<script>", 1)[1].split("</script>", 1)[0]
(BASE / "_check_replay.js").write_text(js, encoding="utf-8")
print("Wrote replay.html:", len(out), "bytes")
