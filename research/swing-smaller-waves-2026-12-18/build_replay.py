"""Build self-contained offline replay.html for swing-donchian-1h matching
swing-ma-crosses styling, with Donchian entry/exit channel bands, Daily SMA16/SMA32
regime shading, toggleable MA2-MA256, shaded P&L right-triangles at exact m+lag,
before/after-fee hover labels, live 1m/5m delay & fee & sizing controls, and the
audited 6-coin portfolio summary + 43-month heatmap.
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

# Import verified data loaders
RESEARCH_ROOT = os.environ.get("RESEARCH_ROOT", "/private/tmp/macd-spans-20261214.zRxTUU/transitions/pivots/capture/predictors/research")
os.chdir(RESEARCH_ROOT)
dirs = "joint-scenarios balanced-execution signal-capacity trim-floor persistence barrier-time side-prints inventory-cost market-curvature step-orders volume-balance alignment-effect spot-leads activity-exit broad-transfer turnover-transfer cash-direction peer-disagreement pressure-return thresholds phases reversal defaults exposure prints exercise bursts decision extremes reserve race ladder roundtrip taker footprint fill-risk eth quick scale approach magnitude recurrent policy rebalance confirmation crossings duration defer cash-cost retrace activity tail capacity days discovery cascades offsets matching ranks order cadence resting attribution denominations clock exits slices events".split()
sys.path[:0] = [f"{STUDY_ROOT}/swing-{d}" for d in dirs] + [f"{STUDY_ROOT}/swing", "."]

import safety as s
import four_state as raw
import travel

COINS = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE"]
STEPS = [0.001, 0.001, 0.01, 0.1, 0.01, 1.0]
DECIMALS = [2, 2, 3, 4, 2, 5]

# Extract recent 360d window minute tape for exact m+1 and m+5 opens & funding
first_r, days_r = s.windows["recent"]
z_rec = None
for w, first, z in s.accounts():
    if w == "recent":
        z_rec = z
        break
    del z
assert z_rec is not None
n_min = len(z_rec) - 1
ts_rec = np.arange((-first_r) % 60, n_min - 5, 60, dtype="i8")  # 8640 hourly decisions
_tr_ts, _, _tr_risk = travel.data("recent")
_ir = _tr_ts.searchsorted(ts_rec, side="right") - 1
r1_rec = np.zeros((len(ts_rec), 6, 2), dtype="f8")
_ok_r = _ir >= 0; r1_rec[_ok_r] = _tr_risk[_ir[_ok_r]]

coin_frames = {}
for j, coin in enumerate(COINS):
    dec = DECIMALS[j]
    a, x = raw.perp(coin, True)
    b, y = raw.perp(coin, False)
    times = np.r_[a, b]
    vals = np.r_[x, y]
    ei = np.flatnonzero(times % 60 == 0)
    ei = ei[ei >= 11]
    ut = times[ei]
    mat = vals[ei[:, None] - np.arange(11, -1, -1)]
    hi = mat.max(axis=1)
    lo = mat.min(axis=1)
    cl = vals[ei]
    # Open of hour = close of previous 5m bar (12 steps back)
    op = vals[ei - 12]

    # Daily SMA16 & SMA32 on exact completed UTC daily closes
    dm = ut % 1440 == 0
    dt = ut[dm]; dc = cl[dm]
    sma16 = pd.DataFrame(dc).rolling(16).mean().to_numpy().ravel()
    sma32 = pd.DataFrame(dc).rolling(32).mean().to_numpy().ravel()
    ix_d = np.maximum(dt.searchsorted(ut, "right") - 1, 0)
    d_c_h = dc[ix_d]; d_16_h = sma16[ix_d]; d_32_h = sma32[ix_d]

    ix = ut.searchsorted(first_r + ts_rec, "right") - 1
    assert np.array_equal(ut[ix], first_r + ts_rec)

    # Warmup tail (256 preceding 1h hi/lo/cl for exact Donchian, vol, and MA256)
    i0 = int(ix[0])
    w_cl = [round(float(v), dec) for v in cl[i0 - 256 : i0]]
    w_hi = [round(float(v), dec) for v in hi[i0 - 64 : i0]]
    w_lo = [round(float(v), dec) for v in lo[i0 - 64 : i0]]

    # Exact m+1 and m+5 opens from z_rec (z[ts+1+lag, j, 0])
    op1 = z_rec[ts_rec + 2, j, 0]
    op5 = z_rec[ts_rec + 6, j, 0]
    # Funding summed over (ts[k-1], ts[k]]
    fcum = np.r_[0.0, np.cumsum(z_rec[1:, j, 4], dtype="f8")]
    prev_ts = np.r_[ts_rec[0], ts_rec[:-1]]
    bfund = fcum[ts_rec] - fcum[prev_ts]

    # Store compact integer-scaled prices (by 10**dec) to halve JSON size
    scale = 10 ** dec
    enc = lambda arr: [int(round(float(v) * scale)) for v in arr]
    coin_frames[coin] = {
        "dec": dec, "step_qty": STEPS[j],
        "o": enc(op[ix]), "h": enc(hi[ix]), "l": enc(lo[ix]), "c": enc(cl[ix]),
        "o1": enc(op1), "o5": enc(op5),
        "f": [round(float(v), 6) for v in bfund],
        "dc": enc(d_c_h[ix]), "d16": enc(d_16_h[ix]), "d32": enc(d_32_h[ix]),
        "wc": [int(round(v * scale)) for v in w_cl],
        "wh": [int(round(v * scale)) for v in w_hi],
        "wl": [int(round(v * scale)) for v in w_lo],
        "rl": [int(round(float(v) * 1000)) for v in r1_rec[:, j, 0]],
        "rs": [int(round(float(v) * 1000)) for v in r1_rec[:, j, 1]],
    }
    print(f"packed {coin}: {len(ix)} 1h bars", flush=True)

bundle = {
    "base_min": int(first_r),
    "end_min": int(n_min),
    "t": [int(v) for v in ts_rec],
    "coins": coin_frames,
}
b64_data = base64.b64encode(
    gzip.compress(json.dumps(bundle, separators=(",", ":")).encode("utf-8"), compresslevel=6, mtime=0)
).decode("ascii")
print("Compressed b64 bytes:", len(b64_data), flush=True)

sum_df = pd.read_csv(BASE / "summary.csv.gz")
sum_base = sum_df[sum_df.case == "base"].sort_values("calmar", ascending=False).round(2).to_json(orient="records")
sum_delay = sum_df[sum_df.case == "delay"].sort_values("calmar", ascending=False).round(2).to_json(orient="records")

per_df = pd.read_csv(BASE / "periods.csv.gz")
pm = per_df[(per_df.case == "base") & (per_df.unit == "month")].copy()
pm["ym"] = pm.start.str.slice(0, 7)
yms = sorted(pm.ym.unique().tolist())
hm_rules = {}
for r in ["wave_roll_ema_tsl15_rsize", "atsl_20_cd24_nc24_rsize", "atsl_20_cd24_nc24", "atsl_15_cd12_nc24", "atsl_10_cd12_nc24", "don_nc1h15", "wave_roll_ema_only"]:
    gv = pm[pm.rule == r].set_index("ym").net.to_dict()
    hm_rules[r] = [round(gv[m], 2) if m in gv else None for m in yms]
hm_json = json.dumps({"yms": yms, "rules": hm_rules}, separators=(",", ":"))

piv_c = sum_df.pivot(index="rule", columns="case", values="cagr").round(2)
diag_rows = []
for r in sum_df[sum_df.case == "base"].sort_values("calmar", ascending=False).itertuples():
    diag_rows.append({
        "rule": r.rule, "tr_yr": round(float(r.tr_yr), 1), "hold_h": round(float(r.hold_h), 1),
        "be_bp": round(float(r.be_bp), 2),
        "c0": float(piv_c.loc[r.rule, "noCommission"]), "c2": float(piv_c.loc[r.rule, "maker2"]),
        "c5": round(float(r.cagr), 2), "cd": float(piv_c.loc[r.rule, "delay"]), "c10": float(piv_c.loc[r.rule, "joint"]),
        "dd": round(float(r.worst_dd), 2), "calmar": round(float(r.calmar), 2),
    })
diag_json = json.dumps(diag_rows, separators=(",", ":"))

HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Crypto · Smaller Waves (11h–128h) Replay</title>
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
  #selLine{font-size:12px;color:#b7cae0;margin:6px 0}
  #avgKey{display:flex;align-items:center;gap:4px 11px;flex-wrap:wrap;margin:4px 0 2px;font-size:12px}
  #avgKey button.ma-btn{font-size:12px;padding:1px 0;border:0;background:none;white-space:nowrap;cursor:pointer}
  #avgKey button.ma-btn b{font-weight:550}
  #avgKey button.ma-btn[aria-pressed=false]{opacity:.45;text-decoration:line-through}
  #avgKey button.ma-all{font-size:11px;padding:1px 6px;margin-left:4px;color:#93a9c3}
  #canvasWrap{position:relative;margin-top:6px;border-radius:6px;overflow:hidden;background:#09111e;border:1px solid #1b2a3e}
  #expCanvas{display:block;width:100%;height:700px;cursor:crosshair}
  #tradeTip{position:absolute;z-index:10;pointer-events:none;background:rgba(10,18,30,.96);border:1px solid #355070;border-radius:7px;padding:7px 10px;font-size:12px;line-height:1.45;color:#e5eef9;box-shadow:0 6px 20px rgba(0,0,0,.45);max-width:300px}
  #expHint{font-size:11.5px;color:#8fa6c2;margin:8px 0 0}
  .card{background:#0e192a;border:1px solid #203149;border-radius:10px;padding:12px 15px;margin:14px 0}
  .card h2{margin:0;font-size:16px;letter-spacing:-.25px}
  #distSummary{display:flex;gap:6px 19px;flex-wrap:wrap;font-size:12px;align-items:center;margin-top:8px;color:#a7bcd4}
  #distSummary strong{font-weight:600;color:#dfeaf7}
  #histCanvas{display:block;width:100%;height:130px;margin-top:8px}
  .hm-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(68px,1fr));gap:4px;margin-top:8px;font-size:11px}
  .hm-cell{border:1px solid #203149;border-radius:5px;padding:3px 4px;text-align:center}
  details.box{background:#0e1827;border:1px solid #213247;border-radius:10px;padding:10px 14px;margin:12px 0}
  details.box summary{cursor:pointer;font-weight:600;font-size:13px;color:#dfeaf7}
  .tbl-wrap{overflow-x:auto;margin-top:8px;max-height:360px;overflow-y:auto}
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
    <div class="label">6 USDT Perpetuals &nbsp; / &nbsp; Historical replay &nbsp; · &nbsp; Smaller Waves (11h–128h) &nbsp; · &nbsp; Audited <code>trim.so</code></div>
    <span class="chip g">14 / 20 positive all 3 windows · EMA4/12 + TSL1.5: Calmar 1.12 (−8.85% DD)</span>
  </div>

  <h1>Smaller Waves (11h–128h) replay</h1>
  <p id="intro">
    <b>Fixed rules · No RL, NN, or ML/ridge</b> &nbsp; Strictly completed <code>1h</code> &amp; <code>1D</code> candles · <code>recent</code> 360-day window (2025-12-14 – 2026-12-09 KST). Compare the full wave-size spectrum from <b>11h</b> (<code>EMA4/12</code> cross, <code>316 tr/yr</code>, <b>+18.27% @ 0 bp</b>) to <b>89h</b> (<code>EMA4/12 + 1.5σ TSL</code>, <b>Calmar 1.12, −8.85% DD</b>) to <b>128h</b> (<code>Calmar 1.14</code>).<br>
    <span class="green"><b>▲</b></span>/<span class="red"><b>▼</b></span> = entry signals · <span class="red"><b>◆</b></span>/<span class="blue"><b>◆</b></span>/<b>◆</b> = exit signals (stop / regime / donchian) · <span class="amber"><b>×</b></span> = delayed/skipped chase entries. <b>Note:</b> in-sample; evaluate on untouched forward data before live use.
  </p>

  <div id="plan">
    <div class="row">
      <label class="row" style="gap:6px">Coin
        <select id="selCoin">
          <option value="ETH" selected>ETHUSDT</option>
          <option value="BTC">BTCUSDT</option>
          <option value="SOL">SOLUSDT</option>
          <option value="DOGE">DOGEUSDT</option>
          <option value="BNB">BNBUSDT</option>
          <option value="XRP">XRPUSDT</option>
        </select>
      </label>
      <label class="row" style="gap:6px">Rule
        <select id="selRule">
          <option value="wave_roll_ema_tsl15" selected>EMA4/12 + 1.5σ TSL (89h hold · Calmar 1.12, −8.85% DD w/ rsize)</option>
          <option value="wave_roll_ema_only">EMA4/12 cross only (11h hold · 316 tr/yr · +18.3% @ 0bp, +2.9% @ 5bp)</option>
          <option value="atsl_20_cd24_nc24">Always + 2.0σ TSL (128h hold · Calmar 1.14 w/ rsize, 1.10 w/ v10)</option>
          <option value="atsl_15_cd12_nc24">Always + 1.5σ TSL · 12h cd (85h hold · +12.34% @ 5bp)</option>
          <option value="atsl_10_cd12_nc24">Always + 1.0σ TSL · 12h cd (48h hold · 116 tr/yr · +10.87%)</option>
          <option value="wave_roll_tsl15_pb0">Bounce-rollover + 1.5σ TSL (81h hold · 82 tr/yr · +10.79%)</option>
          <option value="don_nc1h15">Don(24/12h) + Skip 1h &gt; 1.5σ (25h hold · Calmar 0.86, 17L mo)</option>
          <option value="don_16_8_nc1h15">Don(16/8h) + Skip 1h &gt; 1.5σ (18h hold · 123 tr/yr)</option>
        </select>
      </label>
      <label class="row" style="gap:6px">Size
        <select id="selSize">
          <option value="rsize" selected>Tail-risk allowance (rsize · Calmar 1.12 / 1.14, lowest DD)</option>
          <option value="v10">10% vol target (1/√6 portfolio sleeve)</option>
          <option value="v15">15% vol target (1/√6 sleeve)</option>
          <option value="v05">5% vol target (minimal DD)</option>
          <option value="1x">1× all-in (single coin, no vol target)</option>
        </select>
      </label>
      <label class="row" style="gap:6px">Delay
        <select id="selLag">
          <option value="1">1 min (m + 1)</option>
          <option value="5" selected>5 min (m + 5, beats 1m)</option>
        </select>
      </label>
      <label class="row" style="gap:6px">Fee / side
        <select id="selFee">
          <option value="0">0 bp</option>
          <option value="2">2 bp</option>
          <option value="5" selected>5 bp (taker)</option>
          <option value="10">10 bp (stress)</option>
        </select>
      </label>
    </div>
    <p>Background tint shows the completed <b>Daily regime</b> (<span class="green">green</span> = bull, <span class="red">red</span> = bear, dark = mixed/flat). Dashed outer lines = entry Donchian channel; dotted inner lines = exit Donchian channel; thick white = Daily SMA32, pink = Daily SMA16.</p>
  </div>

  <div class="stats" id="stats"></div>

  <section id="explorer">
    <div class="row wide" style="margin-bottom:8px">
      <div class="row">
        <h2 id="expTitle">ETH · Don(24/12h) + dMA32g</h2>
        <span class="dim" style="font-size:12px">360 days · 2025-12-14 – 2026-12-09 KST</span>
      </div>
      <div class="row" style="gap:6px">
        <button id="z7">7d</button>
        <button id="z30">30d</button>
        <button id="z90" aria-pressed="true">90d</button>
        <button id="zAll">Full</button>
        <button id="tPrev">◀</button>
        <button id="tNext">▶</button>
        <button id="tLatest">Latest</button>
      </div>
    </div>

    <div class="row" style="margin-bottom:4px;font-size:12px">
      <select id="selTri" style="font-size:12px;padding:4px 8px">
        <option value="all" selected>P&amp;L triangles: All shaded</option>
        <option value="hover">P&amp;L triangles: Hover only</option>
        <option value="off">P&amp;L triangles: Off</option>
      </select>
      <label class="row" style="gap:4px;font-size:12px;color:#9db4ce"><input type="checkbox" id="chkChan" checked /> Donchian bands</label>
      <label class="row" style="gap:4px;font-size:12px;color:#9db4ce"><input type="checkbox" id="chkReg" checked /> Daily regime tint</label>
      <label class="row" style="gap:4px;font-size:12px;color:#9db4ce"><input type="checkbox" id="chkSig" checked /> Signals (<span class="green">▲</span>/<span class="red">▼</span> entry · <span class="blue">◆</span> exit)</label>
      <span style="font-size:12px;color:#9db4ce"><span class="green">▷</span><span class="red">▷</span> Fill in · ◁ Fill out</span>
      <span style="margin-left:auto" class="row" id="chips"></span>
    </div>

    <div id="selLine">Hover or click any candle, fill marker, or P&amp;L triangle to inspect.</div>
    <div id="avgKey" role="group" aria-label="1h Simple moving averages"></div>

    <div id="canvasWrap">
      <div id="loading">Decompressing 6-coin 1h replay data…</div>
      <canvas id="expCanvas" style="display:none"></canvas>
      <div id="tradeTip" hidden></div>
    </div>

    <p id="expHint">Wheel to zoom at cursor · Drag to pan · Double-click to reset 360d · Hover any P&amp;L triangle for exact before-fee and after-fee P&amp;L.</p>
  </section>

  <section class="card">
    <div class="row wide">
      <h2>Net P&amp;L distribution (selected coin sleeve, 360d)</h2>
      <span class="dim" style="font-size:12px">Closed trades · USDT</span>
    </div>
    <div id="distSummary"></div>
    <canvas id="histCanvas"></canvas>
  </section>

  <section class="card">
    <div class="row wide">
      <h2>Audited 6-coin portfolio · 43 complete KST months (base 1m / 5 bp, <code>trim.so</code>)</h2>
      <select id="selHm" style="font-size:12px;padding:3px 8px">
        <option value="wave_roll_ema_tsl15_rsize" selected>wave_roll_ema_tsl15_rsize (89h · Calmar 1.12 · −8.85% DD)</option>
        <option value="atsl_20_cd24_nc24_rsize">atsl_20_cd24_nc24_rsize (128h · Calmar 1.14 · −9.90% DD)</option>
        <option value="atsl_20_cd24_nc24">atsl_20_cd24_nc24 (128h · Calmar 1.10 · +15.45%)</option>
        <option value="atsl_15_cd12_nc24">atsl_15_cd12_nc24 (85h · +12.34%)</option>
        <option value="atsl_10_cd12_nc24">atsl_10_cd12_nc24 (48h · +10.87%)</option>
        <option value="don_nc1h15">don_nc1h15 (25h · Calmar 0.86 · 17L mo)</option>
        <option value="wave_roll_ema_only">wave_roll_ema_only (11h · +18.27% @ 0bp)</option>
      </select>
    </div>
    <p class="dim" style="font-size:12px;margin:4px 0 0">
      <code>wave_roll_ema_tsl15_rsize</code> trades <b>40% more often</b> with <b>31% shorter holds</b> (89h vs 128h) and <b>lower DD (−8.85% vs −9.90%)</b> at <b>Calmar 1.12</b>. Even 11h waves (<code>wave_roll_ema_only</code>) earn <b>+18.27%</b> at 0 bp and <b>+12.13%</b> at 2 bp*, dropping to +2.87% at 5 bp taker.
    </p>
    <div class="hm-grid" id="hmGrid"></div>
  </section>

  <section class="card">
    <div class="row wide">
      <h2>Wave-size fee frontier · All 20 rules (0 bp → 10 bp)</h2>
      <span class="dim" style="font-size:12px">2 bp* = optimistic maker proxy (instant fill)</span>
    </div>
    <div class="tbl-wrap"><table id="tblDiag"></table></div>
  </section>

  <details class="box">
    <summary>All entry &amp; exit signals · <span id="sigCount">0</span> <span class="dim" style="font-weight:400;font-size:12px">(pre-account, click any row to jump)</span></summary>
    <div class="tbl-wrap"><table id="tblSigs"></table></div>
  </details>

  <details class="box">
    <summary>Trade history · <span id="trCount">0</span></summary>
    <div class="tbl-wrap"><table id="tblTrades"></table></div>
  </details>

  <details class="box" open>
    <summary>Full 20-rule audited 6-coin portfolio summary (<code>trim.so</code>, 40.2M audited minutes, max err 6.10e-10)</summary>
    <div class="row" style="margin-top:8px;font-size:12px">
      <button id="pcBase" aria-pressed="true">Base (1m / 5 bp)</button>
      <button id="pcDelay" aria-pressed="false">Delay (5m / 5 bp)</button>
    </div>
    <div class="tbl-wrap"><table id="tblPort"></table></div>
  </details>
</main>

<script>
const B64 = "__B64__";
const SUM_BASE = __SUM_BASE__;
const SUM_DELAY = __SUM_DELAY__;
const HM_DATA = __HM_JSON__;
const DIAG_DATA = __DIAG_JSON__;

const GREEN = '#4cdeac', RED = '#ff8291', BLUE = '#6fcffe', AMBER = '#f5b041', MUTED = '#8fa6c2';
const MA_SLOTS = [2, 4, 8, 16, 32, 64, 128, 256];
const MA_COLORS = ['#e7c065', '#88a6fe', '#d99efc', '#58dce5', '#ef93b5', '#b6d975', '#f9a774', '#dce2ef'];
const tone = v => v > 0 ? GREEN : v < 0 ? RED : MUTED;
const fmtPct = v => (v >= 0 ? '+' : '') + v.toFixed(2) + '%';
const fmtUsd = (v, d = 2) => (v >= 0 ? '+' : '') + v.toFixed(d);
const pCls = v => v > 0 ? 'green' : v < 0 ? 'red' : 'dim';

let DB = null;
const S = {
  coin: 'ETH', rule: 'wave_roll_ema_tsl15', size: 'rsize', lag: 5, feeBp: 5,
  triMode: 'all', showChan: true, showReg: true, showSig: true,
  maOn: [false, false, false, false, false, false, false, false], // off by default so Donchian + dMA32 stand out clearly
  tLeft: 0, tRight: 1, sim: null, hoverIdx: -1, hoverTrade: -1, hoverSig: null, selTrade: -1,
  drag: null, hitTris: [], hitMarkers: [], hitSigs: [], geom: null, portCase: 'base'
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
  for (const [coin, cf] of Object.entries(raw.coins)) {
    const inv = 1 / Math.pow(10, cf.dec);
    for (const k of ['o','h','l','c','o1','o5','dc','d16','d32','wc','wh','wl']) {
      cf[k] = cf[k].map(v => v * inv);
    }
    cf.rl = cf.rl.map(v => v * 0.001);
    cf.rs = cf.rs.map(v => v * 0.001);
  }
  return raw;
}

function ensureMAs(cf) {
  if (cf.mas) return cf.mas;
  const wl = cf.wc.length, n = cf.c.length;
  const all = new Float64Array(wl + n);
  for (let i = 0; i < wl; i++) all[i] = cf.wc[i];
  for (let i = 0; i < n; i++) all[wl + i] = cf.c[i];
  cf.mas = MA_SLOTS.map(p => {
    const out = new Float64Array(n).fill(NaN);
    let sum = 0;
    for (let i = 0; i < all.length; i++) {
      sum += all[i]; if (i >= p) sum -= all[i - p];
      if (i >= p - 1 && i >= wl) out[i - wl] = sum / p;
    }
    return out;
  });
  return cf.mas;
}

function ensureVol(cf) {
  if (cf.vol) return cf.vol;
  const wl = cf.wc.length, n = cf.c.length;
  const all = new Float64Array(wl + n);
  for (let i = 0; i < wl; i++) all[i] = cf.wc[i];
  for (let i = 0; i < n; i++) all[wl + i] = cf.c[i];
  const ret = new Float64Array(wl + n);
  for (let i = 1; i < all.length; i++) ret[i] = all[i] / all[i - 1] - 1;
  const sdAll = new Float64Array(wl + n).fill(0.005);
  const win = 168;
  for (let k = win; k < all.length; k++) {
    let sum = 0, sum2 = 0;
    for (let j = k - win + 1; j <= k; j++) { const r = ret[j]; sum += r; sum2 += r * r; }
    const mean = sum / win;
    sdAll[k] = Math.sqrt(Math.max(0, (sum2 - win * mean * mean) / (win - 1)));
  }
  const out = new Float64Array(n), vol24 = new Float64Array(n), z1h = new Float64Array(n), zret24 = new Float64Array(n);
  const ema4 = new Float64Array(n), ema12 = new Float64Array(n);
  const a4 = 2 / 5, a12 = 2 / 13;
  let e4 = all[0], e12 = all[0];
  for (let k = 1; k < all.length; k++) {
    e4 = a4 * all[k] + (1 - a4) * e4;
    e12 = a12 * all[k] + (1 - a12) * e12;
    if (k >= wl) { ema4[k - wl] = e4; ema12[k - wl] = e12; }
  }
  for (let i = 0; i < n; i++) {
    const k = wl + i, sd = sdAll[k];
    out[i] = Math.max(0.15, sd * Math.sqrt(8760));
    vol24[i] = Math.max(0.005, sd * Math.sqrt(24));
    z1h[i] = (all[k] / all[k - 1] - 1) / Math.max(0.0005, sdAll[k - 1]);
    zret24[i] = (all[k] / all[k - 24] - 1) / vol24[i];
  }
  cf.vol = out; cf.vol24 = vol24; cf.z1h = z1h; cf.zret24 = zret24; cf.ema4 = ema4; cf.ema12 = ema12;
  return out;
}

const RULE_META = {
  wave_roll_ema_tsl15: { label: 'EMA4/12 + 1.5σ TSL (89h hold · Calmar 1.12 w/ rsize)', kind: 'ema', ne: 24, nx: 12, slSig: 1.5, trailing: true, zTf: '24h', zcap: 1.0 },
  wave_roll_ema_only:  { label: 'EMA4/12 cross only (11h hold · 316 tr/yr)', kind: 'ema', ne: 24, nx: 12, slSig: null, trailing: false, zTf: '24h', zcap: 1.0 },
  atsl_20_cd24_nc24:   { label: 'Always + 2.0σ TSL (128h hold · Calmar 1.14 w/ rsize)', kind: 'always', ne: 24, nx: 12, slSig: 2.0, trailing: true, cd: 24, zTf: '24h', zcap: 1.0 },
  atsl_15_cd12_nc24:   { label: 'Always + 1.5σ TSL · 12h cd (85h hold)', kind: 'always', ne: 24, nx: 12, slSig: 1.5, trailing: true, cd: 12, zTf: '24h', zcap: 1.0 },
  atsl_10_cd12_nc24:   { label: 'Always + 1.0σ TSL · 12h cd (48h hold)', kind: 'always', ne: 24, nx: 12, slSig: 1.0, trailing: true, cd: 12, zTf: '24h', zcap: 1.0 },
  wave_roll_tsl15_pb0: { label: 'Bounce-rollover + 1.5σ TSL (81h hold)', kind: 'roll', ne: 24, nx: 12, slSig: 1.5, trailing: true, zTf: '24h', zcap: 1.0 },
  don_nc1h15:          { label: 'Don(24/12h) + Skip 1h > 1.5σ (25h hold · Calmar 0.86)', kind: 'don', ne: 24, nx: 12, slSig: null, trailing: false, zTf: '1h', cap1h: 1.5, cap24h: 1e9 },
  don_16_8_nc1h15:     { label: 'Don(16/8h) + Skip 1h > 1.5σ (18h hold)', kind: 'don', ne: 16, nx: 8, slSig: null, trailing: false, zTf: '1h', cap1h: 1.5, cap24h: 1e9 },
};

function simulateCoin() {
  const cf = DB.coins[S.coin];
  const t = DB.t, n = t.length;
  const meta = RULE_META[S.rule] || RULE_META.wave_roll_ema_tsl15;
  const ne = meta.ne || 24, nx = meta.nx || 12, regMode = 'dboth';
  const feeRate = S.feeBp / 10000;
  const lag = S.lag;
  const opens = lag === 1 ? cf.o1 : cf.o5;
  const vol = ensureVol(cf);
  const vol24 = cf.vol24, z1h = cf.z1h, zret24 = cf.zret24, ema4 = cf.ema4, ema12 = cf.ema12;
  const sq = cf.step_qty;

  // Build rolling Donchian channels (strictly prior bars [i-ne .. i-1])
  const wh = cf.wh, wl = cf.wl, wlen = wh.length;
  const hhArr = new Float64Array(n), llArr = new Float64Array(n);
  const ehArr = new Float64Array(n), elArr = new Float64Array(n);
  const getH = idx => idx < 0 ? wh[wlen + idx] : cf.h[idx];
  const getL = idx => idx < 0 ? wl[wlen + idx] : cf.l[idx];
  for (let i = 0; i < n; i++) {
    let hh = -Infinity, ll = Infinity, eh = -Infinity, el = Infinity;
    for (let k = i - ne; k < i; k++) { const hv = getH(k), lv = getL(k); if (hv > hh) hh = hv; if (lv < ll) ll = lv; }
    for (let k = i - nx; k < i; k++) { const hv = getH(k), lv = getL(k); if (hv > eh) eh = hv; if (lv < el) el = lv; }
    hhArr[i] = hh; llArr[i] = ll; ehArr[i] = eh; elArr[i] = el;
  }

  // Daily regime per hour
  const reg = new Int8Array(n);
  for (let i = 0; i < n; i++) {
    const r32 = cf.dc[i] > cf.d32[i] ? 1 : cf.dc[i] < cf.d32[i] ? -1 : 0;
    const r16 = cf.d16[i] > cf.d32[i] ? 1 : cf.d16[i] < cf.d32[i] ? -1 : 0;
    if (regMode === 'none') reg[i] = 0;
    else if (regMode === 'dboth') reg[i] = (r32 === 1 && r16 === 1) ? 1 : (r32 === -1 && r16 === -1) ? -1 : 0;
    else reg[i] = r32;
  }

  let cash = 1000.0, high = 1000.0, dd = 0.0, fees = 0.0, fund = 0.0;
  let pos = null; // {qty, side, entry, sigM, execM, entryFee, fnd}
  let wins = 0, nc = 0, winSum = 0, lossSum = 0, longNet = 0, shortNet = 0;
  const trades = [], sigs = [], exitSigs = [], skips = [], stops = [];
  const eqArr = new Float64Array(n), posArr = new Float64Array(n), wtArr = new Float64Array(n);
  const stopLine = new Float64Array(n).fill(NaN), ddSig = new Float64Array(n).fill(NaN);
  let curSig = 0, rawSig = 0, cd = 0, seenPb = true, needReset = false, prevRg = 0, refPx = 0, dist = 0, entV24 = 0.03;
  const isHard = true;

  for (let i = 0; i < n; i++) {
    const bm = t[i], cl = cf.c[i];
    if (pos) {
      const fnd = -pos.qty * pos.side * cf.f[i];
      cash += fnd; fund += fnd; pos.fnd += fnd;
      const eq = cash + pos.qty * pos.side * cl;
      if (eq > high) high = eq;
      dd = Math.min(dd, 100 * (eq / high - 1));
      eqArr[i] = eq; posArr[i] = pos.qty * pos.side;
      wtArr[i] = (pos.qty * pos.side * cl) / Math.max(1, eq);
    } else {
      eqArr[i] = cash; posArr[i] = 0; wtArr[i] = 0;
    }

    // Raw signal state (strictly independent of open position)
    const rg = reg[i], z1 = z1h[i], z24 = zret24[i], v24 = vol24[i];
    const beforeSig = curSig;
    let nextSig = curSig, hitStop = false;
    if (meta.kind === 'always') {
      if (rg !== prevRg) { cd = 0; if (curSig !== rg) curSig = 0; }
      prevRg = rg;
      if (cd > 0) { cd--; nextSig = 0; }
      else if (curSig !== 0 && curSig === rg && meta.slSig !== null) {
        if (curSig === 1 && cl > refPx) refPx = cl;
        else if (curSig === -1 && cl < refPx) refPx = cl;
        const dFrom = curSig * (cl / refPx - 1);
        ddSig[i] = dFrom / entV24;
        stopLine[i] = curSig === 1 ? refPx * (1 - dist) : refPx * (1 + dist);
        if (dFrom <= -dist) {
          nextSig = 0; hitStop = true; stops.push([bm, cl, curSig]);
          cd = meta.cd || 24;
        } else { nextSig = curSig; }
      } else if (curSig === 0 && rg !== 0) {
        const zv = meta.zTf === '1h' ? z1 : z24;
        if (meta.zcap < 100 && rg * zv > meta.zcap) {
          nextSig = 0;
          skips.push([bm, cl, rg, zv]);
        } else {
          nextSig = rg; refPx = cl; entV24 = v24; dist = meta.slSig !== null ? meta.slSig * v24 : 0;
          if (meta.slSig !== null) { ddSig[i] = 0; stopLine[i] = rg === 1 ? refPx * (1 - dist) : refPx * (1 + dist); }
        }
      } else { nextSig = 0; }
    } else if (meta.kind === 'ema') {
      const ed = ema4[i] > ema12[i] ? 1 : (ema4[i] < ema12[i] ? -1 : 0);
      if (rg !== prevRg) { needReset = false; if (curSig !== rg) curSig = 0; }
      prevRg = rg;
      if (needReset && ed !== rg) needReset = false;
      nextSig = curSig;
      if (curSig !== 0 && curSig === rg) {
        if (meta.slSig !== null) {
          if (curSig === 1 && cl > refPx) refPx = cl;
          else if (curSig === -1 && cl < refPx) refPx = cl;
          const dFrom = curSig * (cl / refPx - 1);
          ddSig[i] = dFrom / entV24;
          stopLine[i] = curSig === 1 ? refPx * (1 - dist) : refPx * (1 + dist);
          if (dFrom <= -dist) { nextSig = 0; hitStop = true; needReset = true; stops.push([bm, cl, curSig]); }
        } else if (ed !== curSig) { nextSig = 0; }
      }
      if (nextSig === 0 && rg !== 0 && !needReset && ed === rg) {
        if (rg * z24 > meta.zcap) { skips.push([bm, cl, rg, z24]); }
        else {
          nextSig = rg; refPx = cl; entV24 = v24; dist = meta.slSig !== null ? meta.slSig * v24 : 0;
          if (meta.slSig !== null) { ddSig[i] = 0; stopLine[i] = rg === 1 ? refPx * (1 - dist) : refPx * (1 + dist); }
        }
      } else if (rg === 0) { nextSig = 0; }
    } else if (meta.kind === 'roll') {
      if (rg !== prevRg) { seenPb = true; if (curSig !== rg) curSig = 0; }
      prevRg = rg;
      nextSig = curSig;
      if (curSig !== 0 && curSig === rg) {
        if (curSig === 1 && cl > refPx) refPx = cl;
        else if (curSig === -1 && cl < refPx) refPx = cl;
        const dFrom = curSig * (cl / refPx - 1);
        ddSig[i] = dFrom / entV24;
        stopLine[i] = curSig === 1 ? refPx * (1 - dist) : refPx * (1 + dist);
        if (dFrom <= -dist) { nextSig = 0; hitStop = true; seenPb = false; stops.push([bm, cl, curSig]); }
      } else if (curSig === 0 && rg !== 0) {
        if (!seenPb) { if (rg * z1 < 0) seenPb = true; }
        else if (rg * z1 > 0) {
          if (rg * z24 > meta.zcap) skips.push([bm, cl, rg, z24]);
          else {
            nextSig = rg; refPx = cl; entV24 = v24; dist = meta.slSig * v24;
            ddSig[i] = 0; stopLine[i] = rg === 1 ? refPx * (1 - dist) : refPx * (1 + dist);
          }
        }
      } else { nextSig = 0; }
    } else {
      const prevEff = (rawSig !== 0 && rawSig === rg) ? rawSig : 0;
      let nr = rawSig;
      if (nr === 1 && cl < elArr[i]) nr = 0;
      else if (nr === -1 && cl > ehArr[i]) nr = 0;
      if (prevEff !== 0 && nr === prevEff && meta.slSig !== null) {
        const dFrom = prevEff * (cl / refPx - 1);
        ddSig[i] = dFrom / entV24;
        stopLine[i] = prevEff === 1 ? refPx * (1 - dist) : refPx * (1 + dist);
        if (dFrom <= -dist) { nr = 0; hitStop = true; stops.push([bm, cl, prevEff]); }
      } else if (nr === 0 && prevEff === 0) {
        const cand = cl > hhArr[i] ? 1 : (cl < llArr[i] ? -1 : 0);
        if (cand !== 0) {
          const ok1 = cand * z1 <= meta.cap1h;
          const ok24 = cand * z24 <= meta.cap24h;
          if (ok1 && ok24) {
            nr = cand; refPx = cl; entV24 = v24; dist = meta.slSig !== null ? meta.slSig * v24 : 0;
          } else if (cand === rg) {
            skips.push([bm, cl, cand, ok1 ? z24 : z1]);
          }
        }
      }
      rawSig = nr;
      nextSig = (nr !== 0 && nr === rg) ? nr : 0;
      if (nextSig !== 0 && !Number.isFinite(stopLine[i]) && meta.slSig !== null) {
        ddSig[i] = nextSig * (cl / refPx - 1) / entV24;
        stopLine[i] = nextSig === 1 ? refPx * (1 - dist) : refPx * (1 + dist);
      }
    }
    if (beforeSig !== 0 && nextSig !== beforeSig) {
      const exReason = hitStop ? 'stop' : (rg !== beforeSig ? 'regime' : (meta.kind === 'ema' ? 'ema' : 'donchian'));
      exitSigs.push({ m: bm, i, kind: 'exit', side: beforeSig, px: cl, reason: exReason, z1, z24, rg });
    }
    if (nextSig !== 0 && nextSig !== beforeSig) {
      const entReason = meta.kind === 'always' ? 'regime' : (meta.kind === 'ema' ? 'ema4/12' : meta.kind === 'roll' ? 'rollover' : 'breakout');
      sigs.push({ m: bm, i, kind: 'entry', side: nextSig, px: cl, reason: entReason, z1, z24, rg });
    }
    curSig = nextSig;

    if (i >= n - 1) continue;
    const op = opens[i];
    if (op <= 0) continue;

    // Execute exit if pos != null and nextSig != pos.side
    if (pos && nextSig !== pos.side) {
      const fee = pos.qty * op * feeRate;
      const pnl = pos.qty * pos.side * (op - pos.entry) + pos.fnd - pos.entryFee - fee;
      nc++; if (pnl > 0) { wins++; winSum += pnl; } else { lossSum += pnl; }
      if (pos.side > 0) longNet += pnl; else shortNet += pnl;
      const reason = hitStop ? 'stop' : (isHard && rg !== pos.side) ? 'regime' : (meta.kind === 'ema' ? 'ema' : 'donchian');
      trades.push({
        id: trades.length + 1, side: pos.side, qty: pos.qty,
        sigM: pos.sigM, entryM: pos.execM, entryPx: pos.entry,
        exitSigM: bm, exitM: bm + lag, exitPx: op,
        fees: pos.entryFee + fee, funding: pos.fnd, net: pnl, closed: true, reason
      });
      cash += pos.qty * pos.side * op - fee; fees += fee; pos = null;
      if (cash > high) high = cash;
      dd = Math.min(dd, 100 * (cash / high - 1));
    }

    // Execute entry if flat and nextSig != 0 (frozen weight at entry)
    if (!pos && nextSig !== 0 && cash > 0) {
      let wt = 1.0;
      if (S.size === 'v10') wt = 0.10 / (vol[i] * Math.sqrt(6));
      else if (S.size === 'rsize') wt = (nextSig > 0 ? cf.rl[i] : cf.rs[i]) / 3.0;
      else if (S.size === 'v15') wt = 0.15 / (vol[i] * Math.sqrt(6));
      else if (S.size === 'v05') wt = 0.05 / (vol[i] * Math.sqrt(6));
      wt = Math.min(wt, 2.0);
      const qty = Math.floor((cash * wt / op) / sq) * sq;
      if (qty * op >= 20) {
        const fee = qty * op * feeRate;
        pos = { qty, side: nextSig, entry: op, sigM: bm, execM: bm + lag, entryFee: fee, fnd: 0 };
        cash -= qty * nextSig * op + fee; fees += fee;
      }
    }
  }

  const lastPx = cf.c[n - 1];
  const ending = pos ? cash + pos.qty * pos.side * lastPx : cash;
  if (pos) {
    const pnl = pos.qty * pos.side * (lastPx - pos.entry) + pos.fnd - pos.entryFee;
    if (pos.side > 0) longNet += pnl; else shortNet += pnl;
    trades.push({
      id: trades.length + 1, side: pos.side, qty: pos.qty,
      sigM: pos.sigM, entryM: pos.execM, entryPx: pos.entry,
      exitSigM: t[n - 1], exitM: t[n - 1], exitPx: lastPx,
      fees: pos.entryFee, funding: pos.fnd, net: pnl, closed: false, reason: 'open'
    });
  }
  return {
    cf, t, ne, nx, regMode, meta, hhArr, llArr, ehArr, elArr, reg, vol, vol24, z1h, zret24, skips, stops, stopLine, ddSig,
    ending, netPct: (ending / 1000 - 1) * 100, dd, fees, fund,
    grossPrice: (ending - 1000) + fees - fund,
    nc, wins, winRate: nc ? 100 * wins / nc : 0, winSum, lossSum, longNet, shortNet,
    trades, sigs, exitSigs, eqArr, posArr, wtArr,
    endPos: pos ? pos.qty * pos.side : 0
  };
}

const maButtons = [];
function initMAKey() {
  const box = document.getElementById('avgKey');
  box.innerHTML = ''; maButtons.length = 0;
  const toggle = document.createElement('button');
  MA_SLOTS.forEach((p, j) => {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'ma-btn'; b.style.color = MA_COLORS[j];
    b.setAttribute('aria-pressed', String(S.maOn[j]));
    b.innerHTML = `MA${p} <b>—</b>`;
    b.onclick = () => {
      S.maOn[j] = !S.maOn[j];
      b.setAttribute('aria-pressed', String(S.maOn[j]));
      toggle.textContent = S.maOn.some(Boolean) ? 'Hide 1h MAs' : 'Show 1h MAs';
      draw();
    };
    box.appendChild(b); maButtons.push(b);
  });
  toggle.type = 'button'; toggle.className = 'ma-all';
  toggle.textContent = 'Show 1h MAs';
  toggle.onclick = () => {
    const anyOn = S.maOn.some(Boolean);
    S.maOn.fill(!anyOn);
    maButtons.forEach((b, j) => b.setAttribute('aria-pressed', String(S.maOn[j])));
    toggle.textContent = anyOn ? 'Show 1h MAs' : 'Hide 1h MAs';
    draw();
  };
  box.appendChild(toggle);
}

function renderStats() {
  const r = S.sim, dec = r.cf.dec;
  const avgHold = r.nc ? (r.trades.filter(x => x.closed).reduce((a, b) => a + (b.exitM - b.entryM), 0) / r.nc / 60) : 0;
  document.getElementById('stats').innerHTML = `
    <div><small>${S.coin} · Net return (360d)</small><b class="${pCls(r.netPct)}">${fmtPct(r.netPct)}</b><span class="sub">Gross ${fmtUsd(r.grossPrice)} · Fees −${r.fees.toFixed(2)} · Fund ${fmtUsd(r.fund)}</span></div>
    <div><small>Ending USDT</small><b>${r.ending.toFixed(2)}</b><span class="sub">Long ${fmtUsd(r.longNet)} · Short ${fmtUsd(r.shortNet)}</span></div>
    <div><small>Closed trades won</small><b>${r.winRate.toFixed(1)}%</b><span class="sub">${r.wins}W / ${r.nc - r.wins}L (${r.nc} closed · avg ${avgHold.toFixed(1)}h)</span></div>
    <div><small>Max drawdown (1h marked)</small><b class="red">${r.dd.toFixed(2)}%</b><span class="sub">Delay m+${S.lag} · ${(r.nc / 360).toFixed(2)} trades/day</span></div>
  `;
  document.getElementById('expTitle').textContent = `${S.coin} · ${r.meta.label}`;
  const maxWt = Math.max(...Array.from(r.wtArr, Math.abs)) * 100;
  document.getElementById('chips').innerHTML = `
    <span class="chip">Peak weight ${maxWt.toFixed(1)}%</span>
    ${r.stops.length ? `<span class="chip r">✖ Stop exits ${r.stops.length}</span>` : ''}
    ${r.skips.length ? `<span class="chip" style="border-color:#7a5a1e;color:#f5b041">× Delayed/skipped ${r.skips.length}</span>` : ''}
    <span class="chip g">▲ Entries ${r.sigs.length}</span>
    <span class="chip" style="border-color:#2c5e7a;color:#6fcffe">◆ Exits ${r.exitSigs.length}</span>
    <span class="chip">End ${fmtUsd(r.endPos, dec > 3 ? 1 : 3)} ${S.coin}</span>
  `;
}

function setZoomDays(days) {
  const t = DB.t, end = t[t.length - 1], start = Math.max(t[0], end - days * 1440);
  S.tLeft = start; S.tRight = end;
  ['7','30','90'].forEach(d => document.getElementById('z'+d).setAttribute('aria-pressed', String(days === Number(d))));
  document.getElementById('zAll').setAttribute('aria-pressed', String(days >= 360));
  draw();
}

function draw() {
  if (!DB || !S.sim) return;
  const cv = document.getElementById('expCanvas');
  const dpr = window.devicePixelRatio || 1;
  const rect = cv.getBoundingClientRect();
  if (!rect.width) return;
  cv.width = Math.round(rect.width * dpr); cv.height = Math.round(rect.height * dpr);
  const ctx = cv.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const W = rect.width, H = rect.height;
  ctx.clearRect(0, 0, W, H);

  const sim = S.sim, cf = sim.cf, t = sim.t, step = 60, dec = cf.dec;
  const padL = 14, padR = 64, pW = W - padL - padR;
  const top = 16, gap = 12, bot = 24, avail = H - top - bot - gap * 3;
  // 4 panes: Price (58%), Vol & Regime (14%), Equity (16%), Weight/Pos (12%)
  const pH = avail * 0.58, vH = avail * 0.14, eH = avail * 0.16, qH = avail * 0.12;
  const yP = top, yV = yP + pH + gap, yE = yV + vH + gap, yQ = yE + eH + gap;

  const tL = S.tLeft, tR = S.tRight, spanM = Math.max(step * 12, tR - tL);
  const xOf = m => padL + ((m - tL) / spanM) * pW;
  const mOf = x => tL + ((x - padL) / pW) * spanM;

  let i0 = 0; while (i0 < t.length - 1 && t[i0] < tL - step) i0++;
  let i1 = i0; while (i1 < t.length - 1 && t[i1] - step <= tR) i1++;

  const mas = ensureMAs(cf);
  let pMin = Infinity, pMax = -Infinity, vMax = 20, eMin = Infinity, eMax = -Infinity, wMax = 0.05;
  for (let i = i0; i <= i1; i++) {
    pMin = Math.min(pMin, cf.l[i]); pMax = Math.max(pMax, cf.h[i]);
    if (S.showChan) { pMin = Math.min(pMin, sim.llArr[i]); pMax = Math.max(pMax, sim.hhArr[i]); }
    pMin = Math.min(pMin, cf.d32[i]); pMax = Math.max(pMax, cf.d32[i]);
    for (let j = 0; j < MA_SLOTS.length; j++) if (S.maOn[j]) { const mv = mas[j][i]; if (mv < pMin) pMin = mv; if (mv > pMax) pMax = mv; }
    const slv = sim.stopLine[i]; if (Number.isFinite(slv)) { if (slv < pMin) pMin = slv; if (slv > pMax) pMax = slv; }
    const dv = sim.meta.zTf === '1h' ? sim.z1h[i] : sim.zret24[i];
    if (Number.isFinite(dv)) vMax = Math.max(vMax, Math.abs(dv));
    eMin = Math.min(eMin, sim.eqArr[i]); eMax = Math.max(eMax, sim.eqArr[i]);
    wMax = Math.max(wMax, Math.abs(sim.wtArr[i]));
  }
  const pPad = (pMax - pMin) * 0.07 || 1; pMin -= pPad; pMax += pPad;
  const ePad = (eMax - eMin) * 0.12 || 2; eMin -= ePad; eMax += ePad;
  const py = v => yP + pH - ((v - pMin) / (pMax - pMin)) * pH;
  const zSpan = Math.max(2.8, Math.min(5.5, vMax * 1.15));
  const vy = v => yV + vH / 2 - (v / zSpan) * (vH / 2);
  const ey = v => yE + eH - ((v - eMin) / (eMax - eMin)) * eH;
  const qy = v => yQ + qH / 2 - (v / (wMax * 1.15)) * (qH / 2);

  S.geom = { padL, pW, yP, pH, yQ, qH, xOf, mOf, py, i0, i1, step, t };

  // Update MA legend
  const ri = (S.hoverIdx >= i0 && S.hoverIdx <= i1) ? S.hoverIdx : i1;
  maButtons.forEach((b, j) => { const v = mas[j][ri]; b.querySelector('b').textContent = Number.isFinite(v) ? v.toFixed(dec) : '—'; });

  const clip = (yy, hh) => { ctx.save(); ctx.beginPath(); ctx.rect(padL, yy, pW, hh); ctx.clip(); };

  // Price background regime tint
  clip(yP, pH);
  if (S.showReg && sim.regMode !== 'none') {
    for (let i = i0; i <= i1; i++) {
      const rg = sim.reg[i]; if (!rg) continue;
      ctx.fillStyle = rg > 0 ? 'rgba(76,222,172,0.045)' : 'rgba(255,130,145,0.045)';
      ctx.fillRect(xOf(t[i] - step), yP, Math.max(1, xOf(t[i]) - xOf(t[i] - step) + 0.5), pH);
    }
  }

  // Donchian channels
  if (S.showChan) {
    const strokeArr = (arr, col, dash, lw) => {
      ctx.save(); ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.setLineDash(dash); ctx.beginPath();
      for (let i = i0; i <= i1; i++) { const x = xOf(t[i] - step / 2), y = py(arr[i]); i === i0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y); }
      ctx.stroke(); ctx.restore();
    };
    strokeArr(sim.hhArr, 'rgba(111,207,254,0.65)', [4, 3], 1.1);
    strokeArr(sim.llArr, 'rgba(245,176,65,0.65)', [4, 3], 1.1);
    strokeArr(sim.ehArr, 'rgba(111,207,254,0.28)', [2, 3], 0.9);
    strokeArr(sim.elArr, 'rgba(245,176,65,0.28)', [2, 3], 0.9);
  }

  // Daily SMA32 & SMA16
  const strokeLine = (arr, col, lw) => {
    ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.beginPath();
    for (let i = i0; i <= i1; i++) { const x = xOf(t[i] - step / 2), y = py(arr[i]); i === i0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y); }
    ctx.stroke();
  };
  strokeLine(cf.d32, 'rgba(220,226,239,0.75)', 1.5);
  strokeLine(cf.d16, 'rgba(239,147,181,0.55)', 1.1);
  if (sim.meta.kind === 'ema') {
    strokeLine(cf.ema4, 'rgba(111,207,254,0.85)', 1.1);
    strokeLine(cf.ema12, 'rgba(249,167,116,0.85)', 1.1);
  }

  // Optional 1h MAs
  for (let j = 0; j < MA_SLOTS.length; j++) if (S.maOn[j]) strokeLine(mas[j], MA_COLORS[j], 1.0);

  // Candles [m - 60, m]
  const pxPerBar = (step / spanM) * pW, cw = Math.max(1, pxPerBar * 0.72);
  for (let i = i0; i <= i1; i++) {
    const xc = xOf(t[i] - step / 2), up = cf.c[i] >= cf.o[i];
    ctx.strokeStyle = up ? '#2eb886' : '#e05a68'; ctx.fillStyle = up ? '#2eb886' : '#e05a68'; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(xc, py(cf.h[i])); ctx.lineTo(xc, py(cf.l[i])); ctx.stroke();
    const yt = py(Math.max(cf.o[i], cf.c[i])), yb = py(Math.min(cf.o[i], cf.c[i]));
    ctx.fillRect(xc - cw / 2, yt, cw, Math.max(1, yb - yt));
  }

  // Shaded P&L right-triangles at exact m + lag
  S.hitTris = [];
  const drawTri = (tr, fa, sa, lw) => {
    const x0 = xOf(tr.entryM), x1 = xOf(tr.exitM), y0 = py(tr.entryPx), y1 = py(tr.exitPx), col = tone(tr.net);
    ctx.lineJoin = 'round';
    ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y0); ctx.lineTo(x1, y1); ctx.closePath();
    ctx.globalAlpha = fa; ctx.fillStyle = col; ctx.fill();
    ctx.globalAlpha = sa; ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.stroke();
    ctx.globalAlpha = 1;
  };
  for (let ti = 0; ti < sim.trades.length; ti++) {
    const tr = sim.trades[ti];
    if (tr.exitM < tL || tr.entryM > tR) continue;
    S.hitTris.push({ ti, tr, x0: xOf(tr.entryM), x1: xOf(tr.exitM), y0: py(tr.entryPx), y1: py(tr.exitPx) });
    if (S.triMode === 'all' && tr.closed) drawTri(tr, 0.14, 0.45, 0.85);
  }
  const activeTi = S.hoverTrade >= 0 ? S.hoverTrade : S.selTrade;
  if (activeTi >= 0 && S.triMode !== 'off') {
    const tr = sim.trades[activeTi];
    if (tr && tr.exitM >= tL && tr.entryM <= tR) {
      drawTri(tr, 0.28, 0.96, 1.35);
      const x1 = xOf(tr.exitM), y0 = py(tr.entryPx), y1 = py(tr.exitPx), preFee = tr.net + tr.fees;
      const lbl = `Pre ${fmtUsd(preFee, 2)} · Net ${fmtUsd(tr.net, 2)} USDT`;
      ctx.font = '600 11px -apple-system,BlinkMacSystemFont,system-ui,sans-serif';
      const tw = ctx.measureText(lbl).width + 12, th = 20;
      const lx = Math.max(padL + 4, Math.min(padL + pW - tw - 4, (x1 + 8 + tw <= padL + pW) ? x1 + 8 : x1 - tw - 8));
      const ly = Math.max(yP + 18, Math.min(yP + pH - th - 4, (y0 + y1) / 2 - th / 2));
      ctx.fillStyle = 'rgba(10,18,30,0.92)'; ctx.strokeStyle = tone(tr.net); ctx.lineWidth = 1;
      ctx.beginPath(); ctx.roundRect(lx, ly, tw, th, 4); ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#e6eef9'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
      ctx.fillText(lbl, lx + 6, ly + th / 2);
    }
  }

  // Entry (▲/▼) and Exit (◆) pre-account signal markers at exact close m (with dark halo)
  S.hitSigs = [];
  if (S.showSig) {
    const rE = Math.min(7.0, Math.max(5.0, pxPerBar * 0.45));
    for (const sg of sim.sigs) {
      if (sg.m < tL || sg.m > tR) continue;
      const x = xOf(sg.m);
      const y = sg.side > 0 ? py(cf.l[sg.i]) + rE + 5 : py(cf.h[sg.i]) - rE - 5;
      ctx.beginPath();
      if (sg.side > 0) { ctx.moveTo(x, y - rE); ctx.lineTo(x + rE * 0.9, y + rE * 0.72); ctx.lineTo(x - rE * 0.9, y + rE * 0.72); }
      else { ctx.moveTo(x, y + rE); ctx.lineTo(x + rE * 0.9, y - rE * 0.72); ctx.lineTo(x - rE * 0.9, y - rE * 0.72); }
      ctx.closePath();
      ctx.strokeStyle = '#06101e'; ctx.lineWidth = 2.0; ctx.stroke();
      ctx.fillStyle = sg.side > 0 ? GREEN : RED; ctx.fill();
      S.hitSigs.push({ sg, x, y });
    }
    const rX = Math.min(6.0, Math.max(4.4, pxPerBar * 0.38));
    for (const sg of sim.exitSigs) {
      if (sg.m < tL || sg.m > tR) continue;
      const x = xOf(sg.m);
      const y = sg.side > 0 ? py(cf.h[sg.i]) - rX - 5 : py(cf.l[sg.i]) + rX + 5;
      const col = sg.reason === 'stop' ? RED : sg.reason === 'regime' ? BLUE : '#dce2ef';
      ctx.beginPath();
      ctx.moveTo(x, y - rX); ctx.lineTo(x + rX, y); ctx.lineTo(x, y + rX); ctx.lineTo(x - rX, y);
      ctx.closePath();
      ctx.strokeStyle = '#06101e'; ctx.lineWidth = 2.0; ctx.stroke();
      ctx.fillStyle = col; ctx.fill();
      S.hitSigs.push({ sg, x, y });
    }
  }

  // Fill outline arrows ▷ / ◁ at exact m + lag
  S.hitMarkers = [];
  const drawArrow = (x, y, isEntry, col, r, lw) => {
    const tail = x + (isEntry ? -r : r);
    ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(tail, y - r * 0.66); ctx.lineTo(tail, y + r * 0.66); ctx.closePath();
    ctx.strokeStyle = '#06101e'; ctx.lineWidth = lw + 1.2; ctx.stroke();
    ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.stroke();
  };
  const baseR = Math.min(7, Math.max(4.2, pxPerBar * 0.34));
  for (let ti = 0; ti < sim.trades.length; ti++) {
    const tr = sim.trades[ti], strong = ti === activeTi, rr = strong ? baseR + 2.4 : baseR, lw = strong ? 1.45 : 1.0;
    if (tr.entryM >= tL && tr.entryM <= tR) {
      const xe = xOf(tr.entryM), ye = py(tr.entryPx);
      drawArrow(xe, ye, true, tone(tr.side), rr, lw);
      S.hitMarkers.push({ ti, tr, x: xe, y: ye });
    }
    if (tr.closed && tr.exitM >= tL && tr.exitM <= tR) {
      const xx = xOf(tr.exitM), yx = py(tr.exitPx);
      drawArrow(xx, yx, false, tone(-tr.side), rr, lw);
      S.hitMarkers.push({ ti, tr, x: xx, y: yx });
    }
  }
  // Live dashed red stop-loss / trailing-stop line
  if (sim.meta.slSig !== null) {
    ctx.save(); ctx.strokeStyle = 'rgba(255,100,120,0.85)'; ctx.lineWidth = 1.4; ctx.setLineDash([4, 3]);
    ctx.beginPath(); let open = false;
    for (let i = i0; i <= i1; i++) {
      const sv = sim.stopLine[i];
      if (!Number.isFinite(sv) || (i > i0 && Math.sign(sim.posArr[i]) !== Math.sign(sim.posArr[i - 1]) && sim.posArr[i - 1] !== 0)) {
        open = false;
      }
      if (Number.isFinite(sv)) {
        const x = xOf(t[i]), y = py(sv);
        if (!open) { ctx.moveTo(x, y); open = true; } else ctx.lineTo(x, y);
      } else { open = false; }
    }
    ctx.stroke(); ctx.restore();
  }
  // Red ✖ markers for stop-loss exits (only when signals toggle is off; otherwise ◆ marks all exits cleanly)
  if (!S.showSig && sim.stops.length) {
    ctx.fillStyle = RED; ctx.font = 'bold 12px system-ui'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    for (const [sm, spx] of sim.stops) {
      if (sm < tL || sm > tR) continue;
      ctx.fillText('✖', xOf(sm), py(spx) - 8);
    }
  }
  if (sim.skips.length) {
    ctx.strokeStyle = AMBER; ctx.lineWidth = 1.6;
    for (const [sm, spx] of sim.skips) {
      if (sm < tL || sm > tR) continue;
      const sx = xOf(sm), sy = py(spx), d = 3.5;
      ctx.beginPath(); ctx.moveTo(sx - d, sy - d); ctx.lineTo(sx + d, sy + d); ctx.moveTo(sx + d, sy - d); ctx.lineTo(sx - d, sy + d); ctx.stroke();
    }
  }
  ctx.restore();

  // Pane 2: Entry-filter Z-score (24h or 1h) & dashed amber ±cap lines + regime strip
  const zArr = sim.meta.zTf === '1h' ? sim.z1h : sim.zret24;
  const zLabel = sim.meta.zTf === '1h' ? '1h Candle Z-score (lagged vol)' : 'Trailing 24h Ret Z-score';
  const rawCap = (sim.meta.kind === 'always' || sim.meta.kind === 'ema' || sim.meta.kind === 'roll') ? sim.meta.zcap : (sim.meta.zTf === '1h' ? sim.meta.cap1h : sim.meta.cap24h);
  const zThr = rawCap < 100 ? rawCap : 1.5;
  clip(yV, vH);
  for (let i = i0; i <= i1; i++) {
    const rg = sim.reg[i]; if (!rg) continue;
    ctx.fillStyle = rg > 0 ? 'rgba(76,222,172,0.35)' : 'rgba(255,130,145,0.35)';
    ctx.fillRect(xOf(t[i] - step), yV + vH - 5, Math.max(1, xOf(t[i]) - xOf(t[i] - step) + 0.5), 5);
  }
  ctx.save(); ctx.setLineDash([3, 3]); ctx.strokeStyle = 'rgba(245,176,65,0.65)';
  (zThr > 0 ? [zThr, -zThr] : [0]).forEach(lv => { const yl = vy(lv); ctx.beginPath(); ctx.moveTo(padL, yl); ctx.lineTo(padL + pW, yl); ctx.stroke(); });
  ctx.restore();
  ctx.strokeStyle = '#d99efc'; ctx.lineWidth = 1.3; ctx.beginPath();
  let zOpen = false;
  for (let i = i0; i <= i1; i++) {
    const v = zArr[i];
    if (Number.isFinite(v)) {
      const x = xOf(t[i]), y = vy(v);
      if (!zOpen) { ctx.moveTo(x, y); zOpen = true; } else ctx.lineTo(x, y);
    } else { zOpen = false; }
  }
  ctx.stroke();
  ctx.restore();

  // Pane 3: Equity
  clip(yE, eH);
  ctx.strokeStyle = BLUE; ctx.lineWidth = 1.6; ctx.beginPath();
  for (let i = i0; i <= i1; i++) { const x = xOf(t[i]), y = ey(sim.eqArr[i]); i === i0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y); }
  ctx.stroke();
  ctx.restore();

  // Pane 4: Position weight %
  clip(yQ, qH);
  const q0 = qy(0);
  for (let i = i0; i <= i1; i++) {
    const wv = sim.wtArr[i]; if (wv === 0) continue;
    const x0 = xOf(t[i] - step), x1 = xOf(t[i]), y1 = qy(wv);
    ctx.fillStyle = wv > 0 ? 'rgba(76,222,172,0.48)' : 'rgba(255,130,145,0.48)';
    ctx.fillRect(x0, Math.min(q0, y1), Math.max(1, x1 - x0), Math.max(1, Math.abs(y1 - q0)));
  }
  ctx.restore();

  // Pane frames & labels
  ctx.font = '11px -apple-system,BlinkMacSystemFont,system-ui,sans-serif';
  const box = (yy, hh, topT, midT, botT, zeroY) => {
    ctx.strokeStyle = '#18273a'; ctx.lineWidth = 1; ctx.strokeRect(padL, yy, pW, hh);
    ctx.fillStyle = '#7f97b4'; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillText(topT, padL + pW + 5, yy + 1);
    if (midT !== null) { ctx.textBaseline = 'middle'; ctx.fillText(midT, padL + pW + 5, yy + hh / 2); }
    ctx.textBaseline = 'bottom'; ctx.fillText(botT, padL + pW + 5, yy + hh);
    if (zeroY !== null) { ctx.save(); ctx.setLineDash([3,3]); ctx.strokeStyle = '#2c415c'; ctx.beginPath(); ctx.moveTo(padL, zeroY); ctx.lineTo(padL + pW, zeroY); ctx.stroke(); ctx.restore(); }
  };
  const fp = v => v.toFixed(dec);
  box(yP, pH, fp(pMax), fp((pMin + pMax) / 2), fp(pMin), null);
  box(yV, vH, `+${zSpan.toFixed(1)}σ`, '0', `-${zSpan.toFixed(1)}σ`, vy(0));
  box(yE, eH, eMax.toFixed(1), null, eMin.toFixed(1), (1000 >= eMin && 1000 <= eMax) ? ey(1000) : null);
  box(yQ, qH, `+${(wMax * 100).toFixed(0)}%`, '0%', `-${(wMax * 100).toFixed(0)}%`, q0);

  const drawSegs = (yy, segs) => {
    let cx = padL + 6, totalW = 0;
    for (const [txt] of segs) totalW += ctx.measureText(txt).width + 8;
    ctx.fillStyle = 'rgba(10,17,29,0.78)';
    ctx.fillRect(padL + 2, yy + 1, totalW + 2, 15);
    ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    for (const [txt, col] of segs) { ctx.fillStyle = col; ctx.fillText(txt, cx, yy + 3); cx += ctx.measureText(txt).width + 8; }
  };
  const rgTxt = sim.reg[ri] > 0 ? 'BULL' : sim.reg[ri] < 0 ? 'BEAR' : (sim.regMode === 'none' ? 'OFF' : 'MIXED');
  drawSegs(yP, [
    [`${S.coin} perp · 1h`, '#9bb2cc'],
    [`HH${sim.ne} ${fp(sim.hhArr[ri])}`, BLUE],
    [`LL${sim.ne} ${fp(sim.llArr[ri])}`, AMBER],
    [`dSMA32 ${fp(cf.d32[ri])}`, '#dce2ef'],
    [`dSMA16 ${fp(cf.d16[ri])}`, '#ef93b5'],
  ]);
  drawSegs(yV, [
    [zLabel, '#9bb2cc'],
    [Number.isFinite(zArr[ri]) ? `${zArr[ri] >= 0 ? '+' : ''}${zArr[ri].toFixed(2)}σ` : '—', Number.isFinite(zArr[ri]) && Math.abs(zArr[ri]) > zThr ? AMBER : '#d99efc'],
    [rawCap < 100 ? `cap ≤${zThr.toFixed(1)}σ` : 'no cap', AMBER],
    [`Daily regime: ${rgTxt}`, tone(sim.reg[ri])]
  ]);
  drawSegs(yE, [[`Net equity · ${sim.ending.toFixed(2)} USDT (${fmtPct(sim.netPct)})`, '#9bb2cc']]);
  drawSegs(yQ, [[`Target sleeve weight · ${(sim.wtArr[ri] * 100).toFixed(1)}%`, '#9bb2cc']]);

  if (S.hoverIdx >= 0 && S.hoverIdx < t.length) {
    const x = xOf(t[S.hoverIdx]);
    if (x >= padL && x <= padL + pW) {
      ctx.save(); ctx.setLineDash([2,2]); ctx.strokeStyle = 'rgba(200,225,250,0.4)';
      ctx.beginPath(); ctx.moveTo(x, yP); ctx.lineTo(x, yQ + qH); ctx.stroke(); ctx.restore();
    }
  }
  ctx.fillStyle = '#8fa6c2'; ctx.textBaseline = 'top';
  for (let k = 0; k <= 6; k++) {
    const tm = tL + (k / 6) * spanM;
    ctx.textAlign = k === 0 ? 'left' : k === 6 ? 'right' : 'center';
    ctx.fillText(spanM < 10 * 1440 ? fmtShort(tm) : fmtKST(tm).slice(0, 10), xOf(tm), H - bot + 6);
  }
}

function drawHistogram() {
  const closed = S.sim.trades.filter(t => t.closed);
  const ds = document.getElementById('distSummary'), cv = document.getElementById('histCanvas');
  const dpr = window.devicePixelRatio || 1, rect = cv.getBoundingClientRect();
  if (!rect.width) return;
  cv.width = Math.round(rect.width * dpr); cv.height = Math.round(rect.height * dpr);
  const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const W = rect.width, H = rect.height; ctx.clearRect(0, 0, W, H);
  if (!closed.length) { ds.innerHTML = '<span>No closed trades.</span>'; return; }
  const nets = closed.map(t => t.net), losses = closed.length - S.sim.wins;
  ds.innerHTML = `
    <span>Closed <strong>${closed.length}</strong></span>
    <span>Wins <strong class="green">${S.sim.wins}</strong> (${fmtUsd(S.sim.winSum)} · avg ${fmtUsd(S.sim.wins ? S.sim.winSum / S.sim.wins : 0)})</span>
    <span>Losses <strong class="red">${losses}</strong> (${fmtUsd(S.sim.lossSum)} · avg ${fmtUsd(losses ? S.sim.lossSum / losses : 0)})</span>
    <span>Best <strong class="green">${fmtUsd(Math.max(...nets))}</strong></span>
    <span>Worst <strong class="red">${fmtUsd(Math.min(...nets))}</strong></span>
  `;
  const maxAbs = Math.max(0.01, ...nets.map(Math.abs)), hb = 16, cnt = new Int32Array(hb * 2);
  for (const v of nets) { const b = Math.max(0, Math.min(hb * 2 - 1, Math.floor((v / maxAbs) * hb) + hb)); cnt[b]++; }
  const maxC = Math.max(1, ...cnt), pL = 32, pR = 12, pT = 8, pB = 20, pW = W - pL - pR, pH = H - pT - pB, bw = pW / (hb * 2);
  for (let b = 0; b < hb * 2; b++) if (cnt[b]) {
    const bh = (cnt[b] / maxC) * pH;
    ctx.fillStyle = b >= hb ? 'rgba(76,222,172,0.78)' : 'rgba(255,130,145,0.78)';
    ctx.fillRect(pL + b * bw + 1, pT + pH - bh, Math.max(1, bw - 2), bh);
  }
  const xz = pL + hb * bw; ctx.strokeStyle = '#6f87a6'; ctx.beginPath(); ctx.moveTo(xz, pT); ctx.lineTo(xz, pT + pH); ctx.stroke();
  ctx.fillStyle = '#8fa6c2'; ctx.font = '11px system-ui'; ctx.textBaseline = 'top';
  ctx.textAlign = 'left'; ctx.fillText(`-${maxAbs.toFixed(1)}`, pL, pT + pH + 4);
  ctx.textAlign = 'center'; ctx.fillText('0', xz, pT + pH + 4);
  ctx.textAlign = 'right'; ctx.fillText(`+${maxAbs.toFixed(1)} USDT`, pL + pW, pT + pH + 4);
}

function fmtQty(q) { return q >= 100 ? q.toFixed(0) : q >= 10 ? q.toFixed(1) : q.toFixed(3); }

function renderSigTable() {
  const dec = S.sim.cf.dec;
  const all = [...S.sim.sigs, ...S.sim.exitSigs].sort((a, b) => b.m - a.m || (a.kind === 'entry' ? -1 : 1));
  document.getElementById('sigCount').textContent = all.length;
  document.getElementById('tblSigs').innerHTML = `<thead><tr><th class="l">Signal</th><th class="l">Reason</th><th class="l">Close (KST)</th><th>Price</th><th>z1h</th><th>z24h</th><th class="l">Regime</th></tr></thead><tbody>` +
    all.slice(0, 600).map((sg, idx) => {
      const lbl = sg.kind === 'entry' ? (sg.side > 0 ? '▲ ENTRY LONG' : '▼ ENTRY SHORT') : (sg.side > 0 ? '◆ EXIT LONG' : '◆ EXIT SHORT');
      const cls = sg.kind === 'entry' ? (sg.side > 0 ? 'green' : 'red') : (sg.reason === 'stop' ? 'red' : sg.reason === 'regime' ? 'blue' : '');
      const rgT = sg.rg > 0 ? 'BULL' : sg.rg < 0 ? 'BEAR' : 'MIXED';
      return `<tr class="click" data-sm="${sg.m}">
        <td class="l ${cls}"><b>${lbl}</b></td>
        <td class="l">${sg.reason}</td>
        <td class="l">${fmtKST(sg.m)}</td>
        <td>${sg.px.toFixed(dec)}</td>
        <td>${sg.z1>=0?'+':''}${sg.z1.toFixed(2)}σ</td>
        <td>${sg.z24>=0?'+':''}${sg.z24.toFixed(2)}σ</td>
        <td class="l ${pCls(sg.rg)}">${rgT}</td>
      </tr>`;
    }).join('') + '</tbody>';
  document.querySelectorAll('#tblSigs tr.click').forEach(tr => tr.addEventListener('click', () => {
    const sm = Number(tr.dataset.sm), half = 60 * 72;
    S.tLeft = Math.max(DB.t[0], sm - half); S.tRight = Math.min(DB.t[DB.t.length - 1], S.tLeft + half * 2);
    ['7','30','90','All'].forEach(k => document.getElementById('z'+k).setAttribute('aria-pressed','false'));
    draw(); document.getElementById('explorer').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }));
}

function renderTradeTable() {
  const trs = S.sim.trades, dec = S.sim.cf.dec;
  document.getElementById('trCount').textContent = trs.length;
  document.getElementById('tblTrades').innerHTML = `<thead><tr><th>#</th><th class="l">Side</th><th class="l">Entry (KST)</th><th>Entry</th><th class="l">Exit (KST)</th><th>Exit</th><th>Qty</th><th>Pre-fee</th><th>Fees</th><th>Net USDT</th></tr></thead><tbody>` +
    trs.slice().reverse().slice(0, 500).map(tr => {
      const pre = tr.net + tr.fees;
      return `<tr class="click ${tr.id-1===S.selTrade?'sel':''}" data-ti="${tr.id-1}">
        <td>#${tr.id}</td><td class="l ${tr.side>0?'green':'red'}">${tr.side>0?'Long':'Short'}</td>
        <td class="l">${fmtKST(tr.entryM)}</td><td>${tr.entryPx.toFixed(dec)}</td>
        <td class="l">${tr.closed?fmtKST(tr.exitM)+' ('+tr.reason+')':'OPEN'}</td><td>${tr.exitPx.toFixed(dec)}</td>
        <td>${fmtQty(tr.qty)}</td><td class="${pCls(pre)}">${fmtUsd(pre,2)}</td>
        <td class="red">−${tr.fees.toFixed(2)}</td><td class="${pCls(tr.net)}">${fmtUsd(tr.net,2)}</td>
      </tr>`;
    }).join('') + '</tbody>';
  document.querySelectorAll('#tblTrades tr.click').forEach(tr => tr.addEventListener('click', () => focusTrade(Number(tr.dataset.ti))));
}

function renderHeatmap() {
  const r = document.getElementById('selHm').value;
  const vals = HM_DATA.rules[r] || [];
  document.getElementById('hmGrid').innerHTML = HM_DATA.yms.map((ym, i) => {
    const v = vals[i];
    const a = Math.min(0.55, 0.1 + Math.abs(v || 0) / 14);
    const bg = v > 0 ? `rgba(76,222,172,${a.toFixed(2)})` : v < 0 ? `rgba(255,130,145,${a.toFixed(2)})` : '#0a111d';
    return `<div class="hm-cell" style="background:${bg}"><div class="dim">${ym.slice(2)}</div><div class="${pCls(v)}" style="font-weight:600">${v===null?'—':fmtPct(v)}</div></div>`;
  }).join('');
}

function renderDiagTable() {
  document.getElementById('tblDiag').innerHTML = `<thead><tr><th class="l">Rule</th><th>tr/yr</th><th>Hold (h)</th><th>BE bp</th><th>0 bp</th><th>2 bp*</th><th>Base (5bp)</th><th>Delay</th><th>Joint (10bp)</th><th>Worst DD</th><th>Calmar</th></tr></thead><tbody>` +
    DIAG_DATA.map(d => `<tr>
      <td class="l"><code>${d.rule}</code></td>
      <td>${d.tr_yr.toFixed(1)}</td>
      <td>${d.hold_h.toFixed(1)}h</td>
      <td><b>${d.be_bp.toFixed(1)}</b></td>
      <td class="${pCls(d.c0)}">${fmtPct(d.c0)}</td>
      <td class="${pCls(d.c2)}">${fmtPct(d.c2)}</td>
      <td class="${pCls(d.c5)}"><b>${fmtPct(d.c5)}</b></td>
      <td class="${pCls(d.cd)}">${fmtPct(d.cd)}</td>
      <td class="${pCls(d.c10)}">${fmtPct(d.c10)}</td>
      <td class="red">${d.dd.toFixed(2)}%</td>
      <td><b>${d.calmar.toFixed(2)}</b></td>
    </tr>`).join('') + '</tbody>';
}

function renderPortTable() {
  const rows = S.portCase === 'base' ? SUM_BASE : SUM_DELAY;
  document.getElementById('tblPort').innerHTML = `<thead><tr><th class="l">Rule (6 coins)</th><th>Older</th><th>Middle</th><th>Recent</th><th>CAGR</th><th>Worst DD</th><th>Calmar</th><th>Lose mo</th><th>Worst mo</th></tr></thead><tbody>` +
    rows.map(r => `<tr>
      <td class="l">${r.rule}</td>
      <td class="${pCls(r.older)}">${fmtPct(r.older)}</td>
      <td class="${pCls(r.middle)}">${fmtPct(r.middle)}</td>
      <td class="${pCls(r.recent)}">${fmtPct(r.recent)}</td>
      <td class="${pCls(r.cagr)}" style="font-weight:600">${fmtPct(r.cagr)}</td>
      <td class="red">${r.worst_dd.toFixed(2)}%</td>
      <td>${r.calmar.toFixed(2)}</td>
      <td>${r.month_loss}</td>
      <td class="red">${r.month_min.toFixed(2)}%</td>
    </tr>`).join('') + '</tbody>';
}

function showTip(tr, mx, my) {
  const box = document.getElementById('tradeTip');
  if (!tr) { box.hidden = true; return; }
  const pre = tr.net + tr.fees, pxPnl = pre - tr.funding, notional = tr.qty * tr.entryPx, dec = S.sim.cf.dec;
  box.hidden = false;
  box.innerHTML = `
    <strong class="${tr.side>0?'green':'red'}">${tr.side>0?'Long':'Short'} #${tr.id}</strong> · ${fmtQty(tr.qty)} ${S.coin} (${notional.toFixed(1)} USDT)<br>
    <span class="dim">Signal close:</span> ${fmtKST(tr.sigM)} KST<br>
    <span class="dim">Entry (m+${S.lag}):</span> <b>${fmtKST(tr.entryM)}</b> @ ${tr.entryPx.toFixed(dec)}<br>
    <span class="dim">${tr.closed?`Exit (${tr.reason}, m+${S.lag}):`:'Open mark:'}</span> ${tr.closed?`<b>${fmtKST(tr.exitM)}</b> @ ${tr.exitPx.toFixed(dec)}`:tr.exitPx.toFixed(dec)}<br>
    <div style="margin-top:4px;padding-top:4px;border-top:1px solid #263b54">
      <span class="dim">Before fee:</span> <b class="${pCls(pre)}">${fmtUsd(pre,2)} USDT</b> <span class="dim">(${fmtPct(notional?pre/notional*100:0)})</span><br>
      <span class="dim" style="font-size:11px">Price ${fmtUsd(pxPnl,2)} · Fund ${fmtUsd(tr.funding,2)} · Fees</span> <span class="red" style="font-size:11px">−${tr.fees.toFixed(2)}</span><br>
      <span class="dim">After fee (net):</span> <b class="${pCls(tr.net)}">${fmtUsd(tr.net,2)} USDT</b> <span class="dim">(${fmtPct(notional?tr.net/notional*100:0)})</span>
    </div>
  `;
  const wrap = document.getElementById('canvasWrap').getBoundingClientRect();
  box.style.left = Math.min(wrap.width - 295, Math.max(8, mx + 14)) + 'px';
  const topAbove = my - 155;
  box.style.top = (topAbove >= 26 ? topAbove : Math.min(wrap.height - 170, my + 20)) + 'px';
}

function pointInTri(px, py, x0, y0, x1, y1) {
  const d1 = -(x0 - x1) * (py - y0), d2 = (px - x1) * (y0 - y1), d3 = (px - x0) * (y1 - y0) - (x1 - x0) * (py - y0);
  return !(((d1 < 0) || (d2 < 0) || (d3 < 0)) && ((d1 > 0) || (d2 > 0) || (d3 > 0)));
}

function focusTrade(ti) {
  const trs = S.sim.trades; if (!trs.length || ti < 0 || ti >= trs.length) return;
  S.selTrade = ti; const tr = trs[ti], pre = tr.net + tr.fees;
  const half = Math.max((tr.exitM - tr.entryM) * 3, 60 * 48), mid = (tr.entryM + tr.exitM) / 2;
  S.tLeft = Math.max(DB.t[0], mid - half); S.tRight = Math.min(DB.t[DB.t.length - 1], S.tLeft + half * 2);
  document.getElementById('selLine').innerHTML =
    `Selected <b>#${tr.id}</b> · <span class="${tr.side>0?'green':'red'}">${tr.side>0?'Long':'Short'}</span> ${fmtQty(tr.qty)} ${S.coin} · Entry <b>${fmtKST(tr.entryM)}</b> → ${tr.closed?`Exit <b>${fmtKST(tr.exitM)}</b> (${tr.reason})`:'Open'} · Pre <b class="${pCls(pre)}">${fmtUsd(pre,2)}</b> · Net <b class="${pCls(tr.net)}">${fmtUsd(tr.net,2)} USDT</b>`;
  ['7','30','90','All'].forEach(k => document.getElementById('z'+k).setAttribute('aria-pressed','false'));
  draw(); renderTradeTable();
}

function recompute(resetZoom) {
  S.sim = simulateCoin();
  S.selTrade = -1; S.hoverTrade = -1;
  renderStats(); drawHistogram(); renderSigTable(); renderTradeTable();
  if (resetZoom) setZoomDays(90); else draw();
}

const cv = document.getElementById('expCanvas');
cv.addEventListener('wheel', ev => {
  ev.preventDefault(); if (!S.geom) return;
  const rect = cv.getBoundingClientRect(), frac = Math.max(0, Math.min(1, (ev.clientX - rect.left - S.geom.padL) / S.geom.pW));
  const span = S.tRight - S.tLeft, nspan = Math.max(60 * 16, Math.min(DB.t[DB.t.length - 1] - DB.t[0], span * (ev.deltaY > 0 ? 1.22 : 0.8)));
  const mid = S.tLeft + frac * span;
  S.tLeft = Math.max(DB.t[0], mid - frac * nspan); S.tRight = Math.min(DB.t[DB.t.length - 1], S.tLeft + nspan);
  ['7','30','90','All'].forEach(k => document.getElementById('z'+k).setAttribute('aria-pressed','false'));
  draw();
}, { passive: false });
cv.addEventListener('mousedown', ev => { S.drag = { x: ev.clientX, tL: S.tLeft, tR: S.tRight, moved: false }; });
window.addEventListener('mouseup', () => { S.drag = null; });
cv.addEventListener('mousemove', ev => {
  if (!S.geom) return;
  const rect = cv.getBoundingClientRect(), mx = ev.clientX - rect.left, my = ev.clientY - rect.top;
  if (S.drag) {
    const dx = ev.clientX - S.drag.x; if (Math.abs(dx) > 3) S.drag.moved = true;
    const span = S.drag.tR - S.drag.tL, shift = -(dx / S.geom.pW) * span;
    S.tLeft = Math.max(DB.t[0], Math.min(DB.t[DB.t.length - 1] - span, S.drag.tL + shift)); S.tRight = S.tLeft + span;
    showTip(null); draw(); return;
  }
  const m = S.geom.mOf(mx), bi = Math.round((m + 30 - DB.t[0]) / 60);
  S.hoverIdx = (bi >= 0 && bi < DB.t.length) ? bi : -1;
  if (S.hoverIdx >= 0) {
    const cf = S.sim.cf, dec = cf.dec;
    document.getElementById('selLine').textContent =
      `Closed 1h bar ending ${fmtKST(DB.t[bi])} KST · O ${cf.o[bi].toFixed(dec)} H ${cf.h[bi].toFixed(dec)} L ${cf.l[bi].toFixed(dec)} C ${cf.c[bi].toFixed(dec)} · z24 ${S.sim.zret24[bi]>=0?'+':''}${S.sim.zret24[bi].toFixed(2)}σ · Eq ${S.sim.eqArr[bi].toFixed(2)} USDT · Wt ${(S.sim.wtArr[bi]*100).toFixed(1)}%`;
  }
  let hitSg = null, bestSgD = 10;
  for (const mk of S.hitSigs) { const d = Math.hypot(mk.x - mx, mk.y - my); if (d < bestSgD) { bestSgD = d; hitSg = mk.sg; } }
  let hit = -1, bestD = 12;
  if (!hitSg) {
    for (const mk of S.hitMarkers) { const d = Math.hypot(mk.x - mx, mk.y - my); if (d < bestD) { bestD = d; hit = mk.ti; } }
  }
  if (hit < 0 && my >= S.geom.yP && my <= S.geom.yP + S.geom.pH) {
    for (let k = S.hitTris.length - 1; k >= 0; k--) {
      const t = S.hitTris[k];
      if (mx >= t.x0 - 2 && mx <= t.x1 + 2 && pointInTri(mx, my, t.x0, t.y0, t.x1, t.y1)) { hit = t.ti; break; }
    }
    if (hit < 0) {
      let bestY = 18;
      for (let k = S.hitTris.length - 1; k >= 0; k--) {
        const t = S.hitTris[k];
        if (mx >= t.x0 - 3 && mx <= t.x1 + 3) {
          const lo = Math.min(t.y0, t.y1), hi = Math.max(t.y0, t.y1), dy = my < lo ? lo - my : my > hi ? my - hi : 0;
          if (dy < bestY) { bestY = dy; hit = t.ti; }
        }
      }
    }
  }
  if (hitSg) {
    S.hoverTrade = -1;
    const box = document.getElementById('tradeTip'), dec = S.sim.cf.dec;
    const lbl = hitSg.kind === 'entry' ? (hitSg.side > 0 ? '▲ ENTRY SIGNAL · LONG' : '▼ ENTRY SIGNAL · SHORT') : (hitSg.side > 0 ? '◆ EXIT SIGNAL · LONG' : '◆ EXIT SIGNAL · SHORT');
    const cls = hitSg.kind === 'entry' ? (hitSg.side > 0 ? 'green' : 'red') : (hitSg.reason === 'stop' ? 'red' : hitSg.reason === 'regime' ? 'blue' : '');
    const rgT = hitSg.rg > 0 ? 'BULL' : hitSg.rg < 0 ? 'BEAR' : 'MIXED';
    box.hidden = false;
    box.innerHTML = `<strong class="${cls}">${lbl}</strong><br>` +
      `<span class="dim">Reason:</span> <b>${hitSg.reason}</b> · <span class="dim">Regime:</span> <b class="${pCls(hitSg.rg)}">${rgT}</b><br>` +
      `<span class="dim">Signal close:</span> <b>${fmtKST(hitSg.m)} KST</b> @ ${hitSg.px.toFixed(dec)}<br>` +
      `<span class="dim">z1h:</span> ${hitSg.z1>=0?'+':''}${hitSg.z1.toFixed(2)}σ · <span class="dim">z24h:</span> ${hitSg.z24>=0?'+':''}${hitSg.z24.toFixed(2)}σ`;
    const wrap = document.getElementById('canvasWrap').getBoundingClientRect();
    box.style.left = Math.min(wrap.width - 280, Math.max(8, mx + 14)) + 'px';
    box.style.top = (my - 110 >= 26 ? my - 110 : my + 18) + 'px';
    draw();
  } else {
    S.hoverTrade = hit; showTip(hit >= 0 ? S.sim.trades[hit] : null, mx, my); draw();
  }
});
cv.addEventListener('click', () => { if (S.drag && S.drag.moved) return; if (S.hoverTrade >= 0) { S.selTrade = S.hoverTrade; renderTradeTable(); draw(); } });
cv.addEventListener('mouseleave', () => { S.hoverIdx = -1; S.hoverTrade = -1; showTip(null); draw(); });
cv.addEventListener('dblclick', () => setZoomDays(360));

document.getElementById('selCoin').addEventListener('change', e => { S.coin = e.target.value; recompute(false); });
document.getElementById('selRule').addEventListener('change', e => { S.rule = e.target.value; recompute(false); });
document.getElementById('selSize').addEventListener('change', e => { S.size = e.target.value; recompute(false); });
document.getElementById('selLag').addEventListener('change', e => { S.lag = Number(e.target.value); recompute(false); });
document.getElementById('selFee').addEventListener('change', e => { S.feeBp = Number(e.target.value); recompute(false); });
document.getElementById('selTri').addEventListener('change', e => { S.triMode = e.target.value; draw(); });
document.getElementById('chkChan').addEventListener('change', e => { S.showChan = e.target.checked; draw(); });
document.getElementById('chkReg').addEventListener('change', e => { S.showReg = e.target.checked; draw(); });
document.getElementById('chkSig').addEventListener('change', e => { S.showSig = e.target.checked; draw(); });
document.getElementById('selHm').addEventListener('change', renderHeatmap);
document.getElementById('z7').addEventListener('click', () => setZoomDays(7));
document.getElementById('z30').addEventListener('click', () => setZoomDays(30));
document.getElementById('z90').addEventListener('click', () => setZoomDays(90));
document.getElementById('zAll').addEventListener('click', () => setZoomDays(360));
document.getElementById('tPrev').addEventListener('click', () => { const n = S.sim.trades.length; if (n) focusTrade(S.selTrade <= 0 ? n - 1 : S.selTrade - 1); });
document.getElementById('tNext').addEventListener('click', () => { const n = S.sim.trades.length; if (n) focusTrade(S.selTrade < 0 ? 0 : (S.selTrade + 1) % n); });
document.getElementById('tLatest').addEventListener('click', () => { const n = S.sim.trades.length; if (n) focusTrade(n - 1); });
document.getElementById('pcBase').addEventListener('click', () => { S.portCase = 'base'; document.getElementById('pcBase').setAttribute('aria-pressed','true'); document.getElementById('pcDelay').setAttribute('aria-pressed','false'); renderPortTable(); });
document.getElementById('pcDelay').addEventListener('click', () => { S.portCase = 'delay'; document.getElementById('pcDelay').setAttribute('aria-pressed','true'); document.getElementById('pcBase').setAttribute('aria-pressed','false'); renderPortTable(); });
window.addEventListener('resize', () => { draw(); drawHistogram(); });

unpackData().then(data => {
  DB = data;
  initMAKey();
  renderHeatmap();
  renderDiagTable();
  renderPortTable();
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
    .replace("__SUM_BASE__", sum_base, 1)
    .replace("__SUM_DELAY__", sum_delay, 1)
    .replace("__HM_JSON__", hm_json, 1)
    .replace("__DIAG_JSON__", diag_json, 1)
)
(BASE / "replay.html").write_text(out, encoding="utf-8")
js = out.rsplit("<script>", 1)[1].split("</script>", 1)[0]
(BASE / "_check_replay.js").write_text(js, encoding="utf-8")
print("Wrote replay.html:", len(out), "bytes", flush=True)
