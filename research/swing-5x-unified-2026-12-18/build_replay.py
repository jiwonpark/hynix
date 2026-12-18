"""Build unified self-contained replay.html combining:
1. Original 3-pane interactive replay chart (ETH 1h candles, ZigZag(2%) oracle, ▲/▼/◆ markers, alignment strips, ETH weight, exact trim.so 6-coin equity)
2. Integrated Win/Loss Distribution histograms (Daily / Weekly / Monthly / Per-Coin Legs)
3. 3-window Equity & Underwater Drawdown curve
4. Top worst drawdown episodes & full 20-rule 5x feasibility table
"""
import base64, gzip, json, sys, time
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import s5x_run as s5x
sys.path.insert(0, str(BASE.parent / "swing-dd-anatomy-2026-12-18"))
import build_replay as dd_br

soi = s5x.soi; s = soi.s; COINS = soi.COINS


def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()

    picks = [
        ("vt65_100x", "Gold 5× · vt65_100x (peak 4.07× · DD -28.6% · Calmar 4.60 · +131.4%)"),
        ("vt65_075x", "Conserv 5× · vt65_075x (peak 3.02× · DD -21.9% · Calmar 4.09 · +89.5%)"),
        ("vt65_050x", "Low-DD 5× · vt65_050x (peak 2.01× · DD -15.0% · Calmar 3.61 · +54.2%)"),
        ("vt65_025x", "Ultra-Low · vt65_025x (peak 0.96× · DD -7.5% · Calmar 3.25 · +24.2%)"),
        ("vt65_125x_cap45", "Max Strict <5× · vt65_125x_cap45 (peak 4.67× · 10.2% cap · Calmar 5.02)"),
        ("vt65_gsoft_100_cap45", "Soft-Ramp 5× · vt65_gsoft_100 (peak 4.06× · DD -25.9% · Calmar 4.87)"),
        ("tri_c_vt65_cap45", "3-Engine 5× · tri_c_vt65_cap45 (peak 4.64× · DD -31.4% · Calmar 4.75)"),
        ("vt65_150x_cap45", "Tight (5.01×) · vt65_150x_cap45 (12.0% cap · DD -40.3% · Calmar 5.55)"),
    ]
    data = {k: {"label": lbl, "daily": [], "weekly": [], "monthly": [], "legs": [], "eps": [], "win": {}, "rec": None} for k, lbl in picks}
    win_dates = {}
    rec_bundle = None

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z)
        t1, t4, ix1, wpanels = s5x.build_window_panels(w, first, z, b, bt, vol_ann, z24h)
        t_day = np.arange(0, n + 1, 1440, dtype="i8")
        win_dates[w] = [pd.Timestamp((first + int(m) + 540) * 60, unit="s").strftime("%Y-%m-%d") for m in t_day]
        m_cuts = s.cuts(first, n)["month"]

        if w == "recent":
            eth_c = CL[ix1, 1]
            eth_h = np.array([float(z[max(0, m - 59) : m + 1, 1, 1].max()) for m in t1])
            eth_l = np.array([float(z[max(0, m - 59) : m + 1, 1, 2].min()) for m in t1])
            eth_o = np.r_[eth_c[0], eth_c[:-1]]
            _, eth_ora_lg, zz_legs = soi.zigzag_dir_arr(eth_c, 0.02)
            rec_bundle = {
                "base_min": int(first),
                "t": [int(v) for v in t1],
                "eth": {
                    "o": [int(round(v * 100)) for v in eth_o],
                    "h": [int(round(v * 100)) for v in eth_h],
                    "l": [int(round(v * 100)) for v in eth_l],
                    "c": [int(round(v * 100)) for v in eth_c],
                    "zz": [[int(d), int(a), int(bi), int(round(p0 * 100)), int(round(p1 * 100))] for d, a, bi, p0, p1 in zz_legs],
                },
            }

        for k, _ in picks:
            ts, h = wpanels[k]
            eq, stats, tr = soi.execute_any(z, ts, h, mark, b, 25, "base", log=True)
            eq_d = eq[t_day]
            pk_d = np.maximum.accumulate(eq_d)
            dd_d = (eq_d / pk_d - 1.0) * 100.0
            data[k]["win"][w] = {
                "eq": [round(float(v), 1) for v in eq_d],
                "dd": [round(float(v), 2) for v in dd_d],
                "stress_dd": round(float(stats["stressDD"]), 2),
                "net": round(float(eq[-1] / 1000.0 - 1.0) * 100.0, 2),
            }
            data[k]["daily"].extend(((eq_d[1:] / eq_d[:-1] - 1.0) * 100.0).tolist())
            tw = np.arange(0, len(eq_d), 7)
            if len(tw) > 1:
                data[k]["weekly"].extend(((eq_d[tw[1:]] / eq_d[tw[:-1]] - 1.0) * 100.0).tolist())
            for a_m, b_m in zip(m_cuts[:-1], m_cuts[1:]):
                a_m, b_m = int(a_m), int(b_m)
                if b_m > a_m and b_m < len(eq):
                    data[k]["monthly"].append(float(eq[b_m] / eq[a_m] - 1.0) * 100.0)

            held_h = tr[np.maximum(0, t1 - 1), :6] * s.bounds[:, 0]
            px_h = z[t1, :, 3]
            eq_h = eq[t1]
            wt_h = (held_h * px_h) / np.maximum(1.0, eq_h[:, None])

            if w == "recent":
                gross_h = np.abs(wt_h).sum(axis=1)
                data[k]["rec"] = {
                    "eq": [int(round(v * 10)) for v in eq_h],
                    "ew": [int(round(v * 1000)) for v in wt_h[:, 1]],
                    "gr": [int(round(v * 100)) for v in gross_h],
                    "net": round(float(eq[-1] / 1000.0 - 1.0) * 100.0, 2),
                    "fills": int(stats["fills"]),
                }

            held_d = tr[np.maximum(0, t_day - 1), :6] * s.bounds[:, 0]
            px_d = z[t_day, :, 3]
            wt_d = (held_d * px_d) / np.maximum(1.0, eq_d[:, None])
            data[k]["eps"].extend(dd_br.dd_episodes(eq_d, first, w, wt_d, px_d, top_k=4))

            for j in range(6):
                sg = np.sign(wt_h[:, j]).astype("i1")
                i = 0; m = len(sg)
                while i < m:
                    if sg[i] != 0:
                        d0 = sg[i]; st_i = i
                        while i < m and sg[i] == d0: i += 1
                        en_i = i - 1
                        if en_i > st_i:
                            rc = px_h[st_i+1:en_i+1, j] / px_h[st_i:en_i, j] - 1.0
                            data[k]["legs"].append(float((wt_h[st_i:en_i, j] * rc).sum()) * 100.0)
                    else:
                        i += 1
        print(f"packed {w} ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b

    s_df = pd.read_csv(BASE / "summary.csv.gz")
    sb = s_df[s_df.case == "base"].copy()
    sb["joint"] = sb.rule.map(s_df[s_df.case == "joint"].set_index("rule")["cagr"])
    meta_map = {}
    for r in sb.itertuples():
        meta_map[r.rule] = dict(
            cap_rec=round(float(r.cap_rec_pct), 2), older=round(float(r.older), 2), middle=round(float(r.middle), 2),
            recent=round(float(r.recent), 2), cagr=round(float(r.cagr), 2), worst_dd=round(float(r.worst_dd), 2),
            calmar=round(float(r.calmar), 2), ulcer=round(float(r.ulcer), 2), max_uw_d=int(r.max_uw_d),
            avg_gross=round(float(r.avg_gross), 2), p95_gross=round(float(r.p95_gross), 2),
            grossMax=round(float(r.grossMax), 2), peakBound=round(float(r.peakBound), 2),
            invalid=int(r.invalid_sum), forced=int(r.forced_sum), dead=int(r.dead_cnt),
            month_loss=int(r.month_loss), be_bp=round(float(r.be_bp), 1), joint=round(float(r.joint), 2),
        )

    strats = {}
    for k, _ in picks:
        d = data[k]; d["eps"].sort(key=lambda x: x["depth"])
        strats[k] = {
            "label": d["label"], "meta": meta_map[k], "rec": d["rec"], "win": d["win"], "eps": d["eps"][:8],
            "hist": {
                "daily": dd_br.make_hist(d["daily"], 38),
                "weekly": dd_br.make_hist(d["weekly"], 30),
                "monthly": dd_br.make_hist(d["monthly"], 20),
                "legs": dd_br.make_hist(d["legs"], 38),
            },
        }

    bundle = {"rec": rec_bundle, "dates": win_dates, "strats": strats}
    b64 = base64.b64encode(gzip.compress(json.dumps(bundle, separators=(",", ":")).encode(), compresslevel=6, mtime=0)).decode("ascii")
    sum_cols = ["rule", "avg_gross", "p95_gross", "grossMax", "peakBound", "invalid_sum", "forced_sum", "dead_cnt", "cap_rec_pct", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "ulcer", "max_uw_d", "month_loss", "be_bp", "joint"]
    sum_json = sb.sort_values("calmar", ascending=False)[sum_cols].round(2).to_json(orient="records")

    html = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Crypto · 5× Unified Replay &amp; Win/Loss Distribution</title>
<style>
  *{box-sizing:border-box}
  body{margin:0;background:#0a111d;color:#ebeff9;font:14px/1.55 -apple-system,BlinkMacSystemFont,system-ui,sans-serif;font-variant-numeric:tabular-nums}
  main{width:min(1560px,100%);padding:18px clamp(14px,2.4vw,38px) 44px;margin:0 auto}
  .row{display:flex;align-items:center;gap:8px 12px;flex-wrap:wrap}
  .row.wide{justify-content:space-between}
  .label{font-size:12px;color:#8fa6c2;letter-spacing:.03em;text-transform:uppercase}
  h1{margin:5px 0 4px;font-size:24px;font-weight:700}
  #intro{margin:0 0 12px;color:#a8bdd6;max-width:1180px;font-size:13.5px}
  code{background:#132035;padding:1px 5px;border-radius:4px;font-size:12px;color:#9ed4ff}
  .chip{padding:3px 10px;border-radius:999px;font-size:12px;font-weight:600;border:1px solid #26415f;background:#102033;color:#9ec5eb}
  .chip.g{background:#0d2c26;border-color:#1f6f5b;color:#4cdeac}
  .chip.a{background:#33240d;border-color:#7a551a;color:#f5b041}
  select,button{background:#111e33;color:#ebeff9;border:1px solid #283c59;border-radius:7px;padding:6px 10px;font-size:12.5px;cursor:pointer}
  button[aria-pressed="true"]{background:#1f3b61;border-color:#5393d4;color:#fff;font-weight:600}
  #plan{background:#0e192a;border:1px solid #203149;border-radius:10px;padding:9px 14px;margin-bottom:10px}
  .stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:10px 0}
  @media(max-width:900px){.stats{grid-template-columns:repeat(2,minmax(0,1fr))}}
  .stats>div{background:#0e192a;border:1px solid #203149;border-radius:10px;padding:10px 14px}
  .stats small{display:block;font-size:11.5px;color:#8fa6c2}
  .stats b{display:block;font-size:21px;margin:2px 0}
  .stats .sub{display:block;font-size:11.5px;color:#8fa6c2}
  .green{color:#4cdeac}.red{color:#ff8291}.amber{color:#f5b041}.blue{color:#6fcffe}.dim{color:#8fa6c2}
  .card{background:#0e192a;border:1px solid #203149;border-radius:10px;padding:12px 15px;margin:14px 0}
  .card h2{margin:0;font-size:15.5px}
  canvas{width:100%;display:block;border-radius:6px}
  #expCanvas{height:580px;margin-top:8px;cursor:crosshair}
  #histCanvas{height:240px;margin-top:6px}
  #eqCanvas{height:325px;margin-top:6px}
  .grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:14px 0}
  @media(max-width:1050px){.grid2{grid-template-columns:1fr}}
  .hstrip{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:6px;margin-top:8px}
  @media(max-width:900px){.hstrip{grid-template-columns:repeat(2,minmax(0,1fr))}}
  .hstrip>div{background:#0a1322;border:1px solid #1b2c43;border-radius:6px;padding:5px 8px;font-size:11.5px}
  .hstrip small{display:block;color:#8fa6c2;font-size:10.5px}
  .hstrip strong{font-size:12.5px;color:#ebeff9}
  .tbl-wrap{overflow-x:auto;margin-top:8px;max-height:380px;overflow-y:auto}
  table{width:100%;border-collapse:collapse;font-size:12px}
  th,td{padding:5px 8px;border-bottom:1px solid #18273b;text-align:right;white-space:nowrap}
  th:first-child,td:first-child,th.l,td.l{text-align:left}
  th{color:#8fa6c2;font-weight:500;position:sticky;top:0;background:#0e1827}
  .badge{padding:1px 6px;border-radius:4px;font-size:11px;font-weight:600}
  .b-ok{background:#0d2c26;color:#4cdeac;border:1px solid #1f6f5b}
  .b-warn{background:#33240d;color:#f5b041;border:1px solid #7a551a}
</style>
</head>
<body>
<main>
  <div class="row wide">
    <div class="label">Unified 5× Replay &amp; Distribution &nbsp; · &nbsp; Exact <code>trim.so</code> (<code>lev = 5</code>) &nbsp; · &nbsp; 60 Audited Accounts</div>
    <span class="chip g">0 liquidations · 0 invalid · 0 forced trims · Calmar 4.60 (vt65_100x)</span>
  </div>
  <h1>5× Leverage Unified Replay &amp; Win/Loss Distribution</h1>
  <p id="intro">
    Full <b>3-pane Oracle-vs-Strategy replay</b> (ETH 1h candles, ex-post <code>ZigZag(2%)</code> oracle, <code>▲/▼/◆</code> ETH direction-change markers, alignment strips, ETH weight, exact <code>trim.so</code> 6-coin equity) paired directly with the <b>Win/Loss Distribution histograms</b> and <b>3-window Underwater Drawdown</b>.
    <code>vt65_100x</code> averages just <code>0.72×</code> gross (<code>p95 = 1.73×</code>) and peaks at <code>4.07×</code> (<code>0.93×</code> headroom below <code>5×</code>). <code>vt65_125x_cap45</code> crosses <b>10.15%</b> recent oracle capture while staying strictly <code>&lt; 5×</code> (<code>4.67×</code> peak).
    <i>Offline research only; all 3 windows are in-sample.</i>
  </p>

  <div id="plan" class="row">
    <label class="row" style="gap:6px">Strategy (exact <code>trim.so</code>)
      <select id="selStrat"></select>
    </label>
    <label class="row" style="gap:4px;font-size:12px;color:#9db4ce"><input type="checkbox" id="chkZZ" checked /> Show ZigZag(2%) oracle waves</label>
    <label class="row" style="gap:4px;font-size:12px;color:#9db4ce"><input type="checkbox" id="chkCmp" checked /> Compare baseline (<code>vt65_100x</code>)</label>
  </div>

  <div class="stats" id="stats"></div>

  <section class="card" style="margin-top:10px">
    <div class="row wide">
      <div class="row" style="gap:10px">
        <h2 id="expTitle">ETH · Replay</h2>
        <span id="expTip" class="dim" style="font-size:12px">Hover chart for exact KST bar, ETH price, weight, live gross leverage, and equity. Drag to pan, wheel to zoom.</span>
      </div>
      <div class="row" style="gap:5px">
        <button id="z14" aria-pressed="false">14d</button>
        <button id="z30" aria-pressed="false">30d</button>
        <button id="z90" aria-pressed="true">90d</button>
        <button id="zAll" aria-pressed="false">Full</button>
      </div>
    </div>
    <canvas id="expCanvas"></canvas>
  </section>

  <div class="grid2">
    <section class="card" style="margin:0">
      <div class="row wide">
        <h2>Win / Loss Distribution (%)</h2>
        <div class="row" style="gap:4px">
          <button data-hk="daily" aria-pressed="true">Daily</button>
          <button data-hk="weekly" aria-pressed="false">Weekly</button>
          <button data-hk="monthly" aria-pressed="false">Monthly</button>
          <button data-hk="legs" aria-pressed="false">Per-Coin Legs</button>
        </div>
      </div>
      <div id="histTip" class="dim" style="font-size:11.5px;margin-top:3px">Hover any bar for exact bin count &amp; share. Extremes clipped to p0.5–p99.5 edge bins.</div>
      <canvas id="histCanvas"></canvas>
      <div class="hstrip" id="hstrip"></div>
    </section>

    <section class="card" style="margin:0">
      <div class="row wide">
        <h2>3-Window Equity &amp; Underwater Drawdown</h2>
        <div class="row" style="gap:4px">
          <button data-wk="older" aria-pressed="false">Older 700d</button>
          <button data-wk="middle" aria-pressed="false">Middle 335d</button>
          <button data-wk="recent" aria-pressed="true">Recent 360d</button>
        </div>
      </div>
      <div id="eqTip" class="dim" style="font-size:11.5px;margin-top:3px">Hover for exact date, equity (USDT), and drawdown (%).</div>
      <canvas id="eqCanvas"></canvas>
    </section>
  </div>

  <section class="card">
    <div class="row wide">
      <h2>Top Worst Drawdown Episodes (Selected Strategy · Daily MTM, All 3 Windows)</h2>
      <span class="dim" style="font-size:12px">Peak / trough / recovery in KST · worst coin = approx weighted mark-to-market contribution</span>
    </div>
    <div class="tbl-wrap"><table id="tblEps"></table></div>
  </section>

  <section class="card">
    <div class="row wide">
      <h2>All 20 Rules · 5× Leverage Feasibility Frontier (Sorted by Calmar)</h2>
      <span class="dim" style="font-size:12px">60 audited <code>base</code> accounts · max err 1.68e-09 USDT · 20/20 all-3-pos · <code>grossMax &lt; 5.0×</code> = strict margin headroom</span>
    </div>
    <div class="tbl-wrap"><table id="tblSum"></table></div>
  </section>
</main>

<script>
const B64 = "__B64__";
const SUM = __SUM__;
const GREEN = '#4cdeac', RED = '#ff8291', BLUE = '#6fcffe', AMBER = '#f5b041';
const fmtP = (v, d = 2) => (v >= 0 ? '+' : '') + v.toFixed(d) + '%';
const cls = v => v > 0 ? 'green' : v < 0 ? 'red' : 'dim';

let DB = null;
const S = { strat: 'vt65_100x', showZZ: true, cmp: true, tL: 0, tR: 1, drag: null, geom: null, rHover: -1, hk: 'daily', wk: 'recent', hHover: -1, eHover: -1 };

function fmtKST(rm) {
  const d = new Date((DB.rec.base_min + rm + 540) * 60000), p = n => String(n).padStart(2, '0');
  return `${d.getUTCFullYear()}-${p(d.getUTCMonth()+1)}-${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`;
}

async function unpack() {
  const bin = atob(B64), bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const raw = JSON.parse(await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).text());
  for (const k of ['o','h','l','c']) raw.rec.eth[k] = raw.rec.eth[k].map(v => v * 0.01);
  for (const st of Object.values(raw.strats)) {
    st.rec.eq = st.rec.eq.map(v => v * 0.1);
    st.rec.ew = st.rec.ew.map(v => v * 0.001);
    st.rec.gr = st.rec.gr.map(v => v * 0.01);
  }
  const odir = new Int8Array(raw.rec.t.length);
  for (const [d, a, b] of raw.rec.eth.zz) for (let i = a; i < b; i++) odir[i] = d;
  raw.rec.eth.odir = odir;
  return raw;
}

function renderKPI() {
  const st = DB.strats[S.strat], m = st.meta;
  const ok5 = m.grossMax < 5.0;
  document.getElementById('stats').innerHTML = `
    <div><small>Recent 360d &amp; 3-Win CAGR</small><b class="${cls(m.recent)}">${fmtP(m.recent)}</b><span class="sub">CAGR <strong style="color:#ebeff9">${fmtP(m.cagr)}</strong> · Rec cap ${m.cap_rec.toFixed(2)}% · ${st.rec.fills.toLocaleString()} fills</span></div>
    <div><small>Worst Stress DD &amp; Calmar</small><b class="red">${m.worst_dd.toFixed(2)}%</b><span class="sub">Calmar <strong style="color:#ebeff9">${m.calmar.toFixed(2)}</strong> · Ulcer ${m.ulcer.toFixed(2)} · Max UW ${m.max_uw_d}d</span></div>
    <div><small>5× Gross (Avg / p95 / Peak)</small><b class="${ok5?'blue':'amber'}">${m.grossMax.toFixed(2)}×</b><span class="sub">Avg ${m.avg_gross.toFixed(2)}× · p95 ${m.p95_gross.toFixed(2)}× · <strong style="color:${ok5?GREEN:AMBER}">${ok5?'Strict <5×':'Grazes 5×'}</strong></span></div>
    <div><small>BE Fee &amp; 10 bp Stress</small><b class="green">${m.be_bp.toFixed(1)} bp</b><span class="sub">Joint 5m/10bp <strong style="color:#ebeff9">${fmtP(m.joint)}</strong> · ${m.month_loss} lose mo · 0 dead</span></div>
  `;
  document.getElementById('expTitle').textContent = `ETH · ${st.label}`;
}

function setZoom(days) {
  const t = DB.rec.t, end = t[t.length - 1];
  S.tR = end; S.tL = Math.max(t[0], end - days * 1440);
  [['z14',14],['z30',30],['z90',90],['zAll',360]].forEach(([id, d]) => document.getElementById(id).setAttribute('aria-pressed', String(d === days)));
  drawReplay();
}

function drawReplay() {
  const cv = document.getElementById('expCanvas'), rect = cv.getBoundingClientRect();
  if (!rect.width || !DB) return;
  const dpr = window.devicePixelRatio || 1;
  cv.width = Math.round(rect.width * dpr); cv.height = Math.round(rect.height * dpr);
  const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const W = rect.width, H = rect.height; ctx.clearRect(0, 0, W, H);

  const t = DB.rec.t, eth = DB.rec.eth, st = DB.strats[S.strat].rec, cmp = DB.strats['vt65_100x'].rec, step = 60;
  const padL = 10, padR = 64, top = 8, bot = 22, gap = 8;
  const pW = W - padL - padR, pH = 310, aH = 74, eH = H - top - pH - aH - 2 * gap - bot;
  const yP = top, yA = yP + pH + gap, yE = yA + aH + gap;
  const tL = S.tL, tR = S.tR, span = Math.max(60, tR - tL);
  const xOf = m => padL + ((m - tL) / span) * pW, mOf = x => tL + ((x - padL) / pW) * span;
  const i0 = Math.max(0, Math.floor((tL - t[0]) / step) - 1), i1 = Math.min(t.length - 1, Math.ceil((tR - t[0]) / step) + 1);
  S.geom = { padL, pW, xOf, mOf };

  let pMin = Infinity, pMax = -Infinity, eMin = Infinity, eMax = -Infinity, wMax = 0.25;
  for (let i = i0; i <= i1; i++) {
    if (eth.l[i] < pMin) pMin = eth.l[i]; if (eth.h[i] > pMax) pMax = eth.h[i];
    if (st.eq[i] < eMin) eMin = st.eq[i]; if (st.eq[i] > eMax) eMax = st.eq[i];
    if (S.cmp && S.strat !== 'vt65_100x') { if (cmp.eq[i] < eMin) eMin = cmp.eq[i]; if (cmp.eq[i] > eMax) eMax = cmp.eq[i]; }
    wMax = Math.max(wMax, Math.abs(st.ew[i]));
  }
  const pPad = (pMax - pMin) * 0.08 || 1; pMin -= pPad; pMax += pPad;
  const ePad = (eMax - eMin) * 0.08 || 10; eMin -= ePad; eMax += ePad;
  const py = v => yP + pH - ((v - pMin) / (pMax - pMin)) * pH;
  const ay = v => yA + aH / 2 - (v / (wMax * 1.25)) * (aH / 2 - 9);
  const ey = v => yE + eH - ((v - eMin) / (eMax - eMin)) * eH;
  const clip = (yy, hh) => { ctx.save(); ctx.beginPath(); ctx.rect(padL, yy, pW, hh); ctx.clip(); };

  // Pane 1: ETH candles + tint + ZigZag(2%) + ▲/▼/◆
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
    ctx.save(); ctx.lineWidth = 1.5; ctx.setLineDash([4, 3]);
    for (const [d, a, b, p0, p1] of eth.zz) {
      if (t[b] < tL || t[a] > tR) continue;
      ctx.strokeStyle = d > 0 ? 'rgba(76,222,172,0.72)' : 'rgba(255,130,145,0.72)';
      ctx.beginPath(); ctx.moveTo(xOf(t[a]), py(p0 * 0.01)); ctx.lineTo(xOf(t[b]), py(p1 * 0.01)); ctx.stroke();
    }
    ctx.restore();
  }
  {
    const ms = (i1 - i0 + 1) > 3500 ? 3.5 : (i1 - i0 + 1) > 1200 ? 4.5 : 5.5;
    ctx.save(); ctx.lineWidth = 1; ctx.strokeStyle = '#070e18';
    for (let i = Math.max(1, i0); i <= i1; i++) {
      const prev = Math.sign(st.ew[i - 1]), cur = Math.sign(st.ew[i]);
      if (cur === prev) continue;
      const xm = xOf(t[i]); ctx.beginPath();
      if (cur > 0) {
        const ym = Math.min(yP + pH - 6, py(eth.l[i]) + ms + 3);
        ctx.fillStyle = GREEN; ctx.moveTo(xm, ym - ms); ctx.lineTo(xm - ms, ym + ms); ctx.lineTo(xm + ms, ym + ms);
      } else if (cur < 0) {
        const ym = Math.max(yP + 18, py(eth.h[i]) - ms - 3);
        ctx.fillStyle = RED; ctx.moveTo(xm, ym + ms); ctx.lineTo(xm - ms, ym - ms); ctx.lineTo(xm + ms, ym - ms);
      } else {
        const ym = py(eth.c[i]);
        ctx.fillStyle = AMBER; ctx.moveTo(xm, ym - ms * 0.85); ctx.lineTo(xm + ms * 0.85, ym); ctx.lineTo(xm, ym + ms * 0.85); ctx.lineTo(xm - ms * 0.85, ym);
      }
      ctx.closePath(); ctx.fill(); ctx.stroke();
    }
    ctx.restore();
  }
  ctx.restore();

  // Pane 2: Alignment strips + ETH weight
  clip(yA, aH);
  const a0 = ay(0);
  for (let i = i0; i <= i1; i++) {
    const x0 = xOf(t[i] - step), bw = Math.max(1, xOf(t[i]) - x0 + 0.5);
    const od = eth.odir[i], sd = Math.sign(st.ew[i]);
    if (od) { ctx.fillStyle = od > 0 ? GREEN : RED; ctx.fillRect(x0, yA + 1, bw, 4); }
    if (sd) { ctx.fillStyle = sd > 0 ? GREEN : RED; ctx.fillRect(x0, yA + aH - 5, bw, 4); }
    if (st.ew[i]) {
      const y1 = ay(st.ew[i]);
      ctx.fillStyle = sd === od ? 'rgba(76,222,172,0.55)' : 'rgba(255,130,145,0.45)';
      ctx.fillRect(x0, Math.min(a0, y1), bw, Math.max(1, Math.abs(y1 - a0)));
    }
  }
  ctx.restore();

  // Pane 3: Equity curve
  clip(yE, eH);
  if (S.cmp && S.strat !== 'vt65_100x') {
    ctx.strokeStyle = 'rgba(147,169,195,0.55)'; ctx.lineWidth = 1.2; ctx.setLineDash([4, 3]); ctx.beginPath();
    for (let i = i0; i <= i1; i++) i === i0 ? ctx.moveTo(xOf(t[i]), ey(cmp.eq[i])) : ctx.lineTo(xOf(t[i]), ey(cmp.eq[i]));
    ctx.stroke(); ctx.setLineDash([]);
  }
  ctx.strokeStyle = BLUE; ctx.lineWidth = 1.8; ctx.beginPath();
  for (let i = i0; i <= i1; i++) i === i0 ? ctx.moveTo(xOf(t[i]), ey(st.eq[i])) : ctx.lineTo(xOf(t[i]), ey(st.eq[i]));
  ctx.stroke();
  ctx.restore();

  // Frames & labels
  ctx.font = '10.5px system-ui';
  const box = (yy, hh, tT, mT, bT, zY) => {
    ctx.strokeStyle = '#18273a'; ctx.lineWidth = 1; ctx.strokeRect(padL, yy, pW, hh);
    ctx.fillStyle = '#7f97b4'; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillText(tT, padL + pW + 4, yy + 1);
    if (mT) { ctx.textBaseline = 'middle'; ctx.fillText(mT, padL + pW + 4, yy + hh / 2); }
    ctx.textBaseline = 'bottom'; ctx.fillText(bT, padL + pW + 4, yy + hh);
    if (zY !== null) { ctx.save(); ctx.setLineDash([3,3]); ctx.strokeStyle = '#2c415c'; ctx.beginPath(); ctx.moveTo(padL, zY); ctx.lineTo(padL + pW, zY); ctx.stroke(); ctx.restore(); }
  };
  box(yP, pH, pMax.toFixed(0), ((pMin + pMax) / 2).toFixed(0), pMin.toFixed(0), null);
  box(yA, aH, `+${(wMax*100).toFixed(0)}%`, '0%', `-${(wMax*100).toFixed(0)}%`, a0);
  box(yE, eH, eMax.toFixed(0), null, eMin.toFixed(0), (1000 >= eMin && 1000 <= eMax) ? ey(1000) : null);

  const lbl = (yy, txt) => { ctx.fillStyle = 'rgba(10,17,29,0.8)'; ctx.fillRect(padL + 2, yy + 6, ctx.measureText(txt).width + 8, 13); ctx.fillStyle = '#9bb2cc'; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillText(txt, padL + 6, yy + 7); };
  lbl(yP - 4, 'ETHUSDT · 1h candles · dashed = ZigZag(2%) oracle (ex-post) · ▲/▼/◆ = ETH direction change · tint = held side');
  lbl(yA, 'Top strip = Oracle dir · Bottom strip = Strategy dir · Bars = ETH weight (green = aligned, red = opposite)');
  lbl(yE - 4, `Exact trim.so 6-coin equity (blue) vs vt65_100x (dashed) · End ${st.eq[i1].toFixed(1)} USDT`);

  ctx.fillStyle = '#8fa6c2'; ctx.textBaseline = 'top';
  for (let k = 0; k <= 6; k++) {
    const tm = tL + (k / 6) * span;
    ctx.textAlign = k === 0 ? 'left' : k === 6 ? 'right' : 'center';
    ctx.fillText(fmtKST(tm).slice(0, 10), xOf(tm), H - bot + 5);
  }
  if (S.rHover >= i0 && S.rHover <= i1) {
    const i = S.rHover, x = xOf(t[i]);
    ctx.save(); ctx.strokeStyle = 'rgba(255,255,255,0.25)'; ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(x, yP); ctx.lineTo(x, yE + eH); ctx.stroke(); ctx.restore();
    document.getElementById('expTip').innerHTML = `<b>${fmtKST(t[i])} KST</b> · ETH ${eth.c[i].toFixed(2)} · Wt <b class="${cls(st.ew[i])}">${fmtP(st.ew[i]*100,1)}</b> · Gross <b class="${st.gr[i]>=4?'amber':'blue'}">${st.gr[i].toFixed(2)}×</b> · Eq <b class="blue">${st.eq[i].toFixed(1)} USDT</b>`;
  }
}

function drawHist() {
  const h = DB.strats[S.strat].hist[S.hk];
  document.getElementById('hstrip').innerHTML = `
    <div><small>Win Rate (n=${h.n})</small><strong class="${h.win_pct>=50?'green':'amber'}">${h.win_pct.toFixed(1)}%</strong></div>
    <div><small>Avg Win / Loss</small><strong><span class="green">${fmtP(h.avg_win)}</span> / <span class="red">${fmtP(h.avg_loss)}</span></strong></div>
    <div><small>Payoff · PF</small><strong class="blue">${h.payoff.toFixed(2)}:1 · ${h.pf.toFixed(2)}</strong></div>
    <div><small>p1/p5 · p95/p99</small><strong>${fmtP(h.p1,1)}/${fmtP(h.p5,1)} · ${fmtP(h.p95,1)}/${fmtP(h.p99,1)}</strong></div>
    <div><small>Min/Max · Skew</small><strong>${fmtP(h.min,1)}/${fmtP(h.max,1)} · ${h.skew.toFixed(2)}</strong></div>
  `;
  const cv = document.getElementById('histCanvas'), rect = cv.getBoundingClientRect();
  if (!rect.width) return;
  const dpr = window.devicePixelRatio || 1;
  cv.width = Math.round(rect.width * dpr); cv.height = Math.round(rect.height * dpr);
  const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const W = rect.width, H = rect.height, pL = 36, pR = 12, pT = 18, pB = 24, cw = W - pL - pR, ch = H - pT - pB;
  ctx.clearRect(0, 0, W, H);
  const edges = h.edges, cnts = h.counts, nb = cnts.length, lo = edges[0], hi = edges[nb], span = Math.max(1e-6, hi - lo);
  const maxC = Math.max(1, ...cnts);
  const xOf = v => pL + ((v - lo) / span) * cw, yOf = c => pT + ch - (c / maxC) * ch;

  ctx.strokeStyle = '#18273a'; ctx.lineWidth = 1; ctx.strokeRect(pL, pT, cw, ch);
  ctx.fillStyle = '#7f97b4'; ctx.font = '10.5px system-ui'; ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
  for (let g = 0; g <= 3; g++) {
    const c = Math.round(maxC * g / 3), y = yOf(c);
    ctx.beginPath(); ctx.moveTo(pL, y); ctx.lineTo(pL + cw, y); ctx.stroke();
    ctx.fillText(String(c), pL - 5, y);
  }
  for (let i = 0; i < nb; i++) {
    const mid = 0.5 * (edges[i] + edges[i + 1]);
    const x0 = xOf(edges[i]) + 1, bw = Math.max(1, xOf(edges[i + 1]) - x0 - 1), y = yOf(cnts[i]);
    ctx.fillStyle = mid >= 0 ? (i === S.hHover ? GREEN : 'rgba(76,222,172,0.72)') : (i === S.hHover ? RED : 'rgba(255,130,145,0.72)');
    ctx.fillRect(x0, y, bw, pT + ch - y);
  }
  const vline = (val, col, dash, lbl, align) => {
    if (val < lo || val > hi) return;
    const x = xOf(val);
    ctx.save(); ctx.strokeStyle = col; ctx.lineWidth = 1.4; ctx.setLineDash(dash);
    ctx.beginPath(); ctx.moveTo(x, pT); ctx.lineTo(x, pT + ch); ctx.stroke();
    if (lbl) {
      ctx.setLineDash([]); ctx.fillStyle = col; ctx.font = '10.5px system-ui'; ctx.textAlign = align; ctx.textBaseline = 'bottom';
      ctx.fillText(lbl, x + (align === 'left' ? 4 : -4), pT - 2);
    }
    ctx.restore();
  };
  vline(0, '#5a7394', [2, 2], null, 'center');
  vline(Math.max(lo, Math.min(hi, h.med)), AMBER, [4, 3], `Med ${fmtP(h.med)}`, 'right');
  vline(Math.max(lo, Math.min(hi, h.mean)), BLUE, [4, 3], `Mean ${fmtP(h.mean)}`, 'left');

  ctx.fillStyle = '#8fa6c2'; ctx.font = '10.5px system-ui'; ctx.textBaseline = 'top';
  for (let t = 0; t <= 4; t++) {
    const v = lo + (t / 4) * span;
    ctx.textAlign = t === 0 ? 'left' : t === 4 ? 'right' : 'center';
    ctx.fillText(fmtP(v, 1), xOf(v), pT + ch + 5);
  }
  if (S.hHover >= 0 && S.hHover < nb) {
    const c = cnts[S.hHover];
    document.getElementById('histTip').innerHTML = `Bin <b>[${fmtP(edges[S.hHover])}, ${fmtP(edges[S.hHover+1])}]</b>: <b>${c}</b> (${(100*c/h.n).toFixed(1)}% of ${h.n})`;
  }
}

function drawEq() {
  const cv = document.getElementById('eqCanvas'), rect = cv.getBoundingClientRect();
  if (!rect.width) return;
  const dpr = window.devicePixelRatio || 1;
  cv.width = Math.round(rect.width * dpr); cv.height = Math.round(rect.height * dpr);
  const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const W = rect.width, H = rect.height, pL = 10, pR = 54, pT = 8, pB = 20, gap = 8;
  const cw = W - pL - pR, eH = Math.round((H - pT - pB - gap) * 0.60), dH = H - pT - pB - gap - eH;
  const yE = pT, yD = yE + eH + gap;
  ctx.clearRect(0, 0, W, H);

  const wd = DB.strats[S.strat].win[S.wk], dates = DB.dates[S.wk], n = wd.eq.length;
  const cd = (S.cmp && S.strat !== 'vt65_100x') ? DB.strats['vt65_100x'].win[S.wk] : null;
  let eMin = Math.min(...wd.eq), eMax = Math.max(...wd.eq), dMin = Math.min(-5, ...wd.dd);
  if (cd) { eMin = Math.min(eMin, ...cd.eq); eMax = Math.max(eMax, ...cd.eq); dMin = Math.min(dMin, ...cd.dd); }
  const ePad = (eMax - eMin) * 0.08 || 10; eMin -= ePad; eMax += ePad; dMin *= 1.08;
  const xOf = i => pL + (i / Math.max(1, n - 1)) * cw;
  const ey = v => yE + eH - ((v - eMin) / (eMax - eMin)) * eH;
  const dy = v => yD + (-v / Math.abs(dMin)) * dH;

  ctx.strokeStyle = '#18273a'; ctx.lineWidth = 1; ctx.strokeRect(pL, yE, cw, eH); ctx.strokeRect(pL, yD, cw, dH);
  if (cd) {
    ctx.save(); ctx.strokeStyle = 'rgba(147,169,195,0.5)'; ctx.lineWidth = 1.2; ctx.setLineDash([4, 3]);
    ctx.beginPath(); for (let i = 0; i < n; i++) i ? ctx.lineTo(xOf(i), ey(cd.eq[i])) : ctx.moveTo(xOf(i), ey(cd.eq[i])); ctx.stroke();
    ctx.beginPath(); for (let i = 0; i < n; i++) i ? ctx.lineTo(xOf(i), dy(cd.dd[i])) : ctx.moveTo(xOf(i), dy(cd.dd[i])); ctx.stroke();
    ctx.restore();
  }
  ctx.strokeStyle = BLUE; ctx.lineWidth = 1.8; ctx.beginPath();
  for (let i = 0; i < n; i++) i ? ctx.lineTo(xOf(i), ey(wd.eq[i])) : ctx.moveTo(xOf(i), ey(wd.eq[i])); ctx.stroke();

  ctx.fillStyle = 'rgba(255,130,145,0.22)'; ctx.beginPath(); ctx.moveTo(xOf(0), yD);
  for (let i = 0; i < n; i++) ctx.lineTo(xOf(i), dy(wd.dd[i]));
  ctx.lineTo(xOf(n - 1), yD); ctx.closePath(); ctx.fill();
  ctx.strokeStyle = RED; ctx.lineWidth = 1.3; ctx.beginPath();
  for (let i = 0; i < n; i++) i ? ctx.lineTo(xOf(i), dy(wd.dd[i])) : ctx.moveTo(xOf(i), dy(wd.dd[i])); ctx.stroke();

  ctx.fillStyle = '#7f97b4'; ctx.font = '10.5px system-ui'; ctx.textAlign = 'left';
  ctx.textBaseline = 'top'; ctx.fillText(eMax.toFixed(0), pL + cw + 4, yE); ctx.fillText('0%', pL + cw + 4, yD);
  ctx.textBaseline = 'bottom'; ctx.fillText(eMin.toFixed(0), pL + cw + 4, yE + eH); ctx.fillText(dMin.toFixed(0) + '%', pL + cw + 4, yD + dH);
  ctx.textBaseline = 'top'; ctx.fillStyle = '#9bb2cc';
  ctx.fillText(`Equity (${fmtP(wd.net)})` + (cd ? ' vs vt65_100x dashed' : ''), pL + 6, yE + 3);
  ctx.fillText(`Underwater DD (stress ${wd.stress_dd.toFixed(2)}%)`, pL + 6, yD + 3);
  ctx.fillStyle = '#8fa6c2';
  for (let t = 0; t <= 4; t++) {
    const idx = Math.round(t * (n - 1) / 4);
    ctx.textAlign = t === 0 ? 'left' : t === 4 ? 'right' : 'center';
    ctx.fillText(dates[idx], xOf(idx), H - pB + 4);
  }
  if (S.eHover >= 0 && S.eHover < n) {
    const i = S.eHover, x = xOf(i);
    ctx.save(); ctx.strokeStyle = 'rgba(255,255,255,0.28)'; ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(x, yE); ctx.lineTo(x, yD + dH); ctx.stroke(); ctx.restore();
    document.getElementById('eqTip').innerHTML = `<b>${dates[i]}</b> · Equity <b class="blue">${wd.eq[i].toFixed(1)} USDT</b> · DD <b class="red">${wd.dd[i].toFixed(2)}%</b>` + (cd ? ` · vt65_100x ${cd.eq[i].toFixed(1)} (${cd.dd[i].toFixed(1)}%)` : '');
  }
}

function renderEps() {
  const eps = DB.strats[S.strat].eps;
  document.getElementById('tblEps').innerHTML = `<thead><tr><th class="l">Window</th><th class="l">Peak Date</th><th class="l">Trough Date</th><th class="l">Recovery</th><th>Depth (daily)</th><th>To Trough (d)</th><th>Total Dur (d)</th><th class="l">Worst Coin</th></tr></thead><tbody>` +
    eps.map(e => `<tr><td class="l"><code>${e.w}</code></td><td class="l">${e.start}</td><td class="l">${e.trough}</td><td class="l">${e.end}</td><td class="red"><b>${e.depth.toFixed(2)}%</b></td><td>${e.to_tr}</td><td>${e.dur}</td><td class="l">${e.worst_coin}</td></tr>`).join('') + '</tbody>';
}

function renderSum() {
  document.getElementById('tblSum').innerHTML = `<thead><tr><th class="l">Rule</th><th>Avg Gr</th><th>p95 Gr</th><th>Peak Gr</th><th class="l">5× Status</th><th>Rec Cap%</th><th>Older</th><th>Middle</th><th>Recent</th><th>CAGR</th><th>Worst DD</th><th>Calmar</th><th>Ulcer</th><th>Max UW</th><th>BE bp</th><th>Joint 10bp</th></tr></thead><tbody>` +
    SUM.map(r => {
      const ok = r.grossMax < 5.0;
      return `<tr><td class="l"><code>${r.rule}</code></td><td>${r.avg_gross.toFixed(2)}×</td><td>${r.p95_gross.toFixed(2)}×</td><td class="${ok?'blue':'amber'}"><b>${r.grossMax.toFixed(2)}×</b></td><td class="l"><span class="badge ${ok?'b-ok':'b-warn'}">${ok?'Strict <5×':'Grazes 5×'}</span></td><td class="amber">${r.cap_rec_pct.toFixed(2)}%</td><td class="${cls(r.older)}">${fmtP(r.older,1)}</td><td class="${cls(r.middle)}">${fmtP(r.middle,1)}</td><td class="${cls(r.recent)}">${fmtP(r.recent,1)}</td><td class="${cls(r.cagr)}"><b>${fmtP(r.cagr)}</b></td><td class="red">${r.worst_dd.toFixed(2)}%</td><td><b>${r.calmar.toFixed(2)}</b></td><td>${r.ulcer.toFixed(2)}</td><td>${r.max_uw_d}d</td><td>${r.be_bp.toFixed(1)}</td><td class="${cls(r.joint)}">${fmtP(r.joint)}</td></tr>`;
    }).join('') + '</tbody>';
}

function updateAll() { renderKPI(); drawReplay(); drawHist(); drawEq(); renderEps(); }

document.getElementById('selStrat').addEventListener('change', e => { S.strat = e.target.value; updateAll(); });
document.getElementById('chkZZ').addEventListener('change', e => { S.showZZ = e.target.checked; drawReplay(); });
document.getElementById('chkCmp').addEventListener('change', e => { S.cmp = e.target.checked; drawReplay(); drawEq(); });
[['z14',14],['z30',30],['z90',90],['zAll',360]].forEach(([id, d]) => document.getElementById(id).addEventListener('click', () => setZoom(d)));

const expCv = document.getElementById('expCanvas');
expCv.addEventListener('mousemove', e => {
  if (!DB || !S.geom) return;
  const r = expCv.getBoundingClientRect(), x = e.clientX - r.left;
  if (S.drag) {
    const dx = x - S.drag.x, dm = -(dx / S.geom.pW) * (S.drag.tR - S.drag.tL);
    const t = DB.rec.t, lo = t[0], hi = t[t.length - 1], w = S.drag.tR - S.drag.tL;
    S.tL = Math.max(lo, Math.min(hi - w, S.drag.tL + dm)); S.tR = S.tL + w;
  } else {
    const m = S.geom.mOf(x), t = DB.rec.t;
    S.rHover = (x >= S.geom.padL && x <= S.geom.padL + S.geom.pW) ? Math.min(t.length - 1, Math.max(0, Math.round((m - t[0]) / 60))) : -1;
  }
  drawReplay();
});
expCv.addEventListener('mousedown', e => { S.drag = { x: e.clientX - expCv.getBoundingClientRect().left, tL: S.tL, tR: S.tR }; });
window.addEventListener('mouseup', () => { S.drag = null; });
expCv.addEventListener('mouseleave', () => { S.rHover = -1; drawReplay(); });
expCv.addEventListener('wheel', e => {
  if (!DB || !S.geom) return; e.preventDefault();
  const r = expCv.getBoundingClientRect(), m = S.geom.mOf(e.clientX - r.left);
  const f = e.deltaY > 0 ? 1.25 : 0.8, t = DB.rec.t, lo = t[0], hi = t[t.length - 1];
  const nL = Math.max(lo, m - (m - S.tL) * f), nR = Math.min(hi, m + (S.tR - m) * f);
  if (nR - nL >= 48 * 60) { S.tL = nL; S.tR = nR; drawReplay(); }
}, { passive: false });

document.querySelectorAll('button[data-hk]').forEach(b => b.addEventListener('click', () => {
  S.hk = b.dataset.hk; S.hHover = -1;
  document.querySelectorAll('button[data-hk]').forEach(x => x.setAttribute('aria-pressed', String(x.dataset.hk === S.hk)));
  drawHist();
}));
document.querySelectorAll('button[data-wk]').forEach(b => b.addEventListener('click', () => {
  S.wk = b.dataset.wk; S.eHover = -1;
  document.querySelectorAll('button[data-wk]').forEach(x => x.setAttribute('aria-pressed', String(x.dataset.wk === S.wk)));
  drawEq();
}));
document.getElementById('histCanvas').addEventListener('mousemove', e => {
  if (!DB) return;
  const r = e.target.getBoundingClientRect(), x = e.clientX - r.left, pL = 36, cw = r.width - 48;
  const nb = DB.strats[S.strat].hist[S.hk].counts.length;
  S.hHover = (x >= pL && x <= pL + cw) ? Math.min(nb - 1, Math.max(0, Math.floor((x - pL) / cw * nb))) : -1;
  drawHist();
});
document.getElementById('histCanvas').addEventListener('mouseleave', () => { S.hHover = -1; drawHist(); });
document.getElementById('eqCanvas').addEventListener('mousemove', e => {
  if (!DB) return;
  const r = e.target.getBoundingClientRect(), x = e.clientX - r.left, pL = 10, cw = r.width - 64;
  const n = DB.dates[S.wk].length;
  S.eHover = (x >= pL && x <= pL + cw) ? Math.min(n - 1, Math.max(0, Math.round((x - pL) / cw * (n - 1)))) : -1;
  drawEq();
});
document.getElementById('eqCanvas').addEventListener('mouseleave', () => { S.eHover = -1; drawEq(); });
window.addEventListener('resize', () => { if (DB) updateAll(); });

unpack().then(d => {
  DB = d;
  const sel = document.getElementById('selStrat');
  for (const [k, v] of Object.entries(DB.strats)) {
    const o = document.createElement('option'); o.value = k; o.textContent = v.label; if (k === S.strat) o.selected = true; sel.appendChild(o);
  }
  renderSum(); setZoom(90); updateAll();
});
</script>
</body>
</html>
"""
    out = html.replace("__B64__", b64, 1).replace("__SUM__", sum_json, 1)
    (BASE / "replay.html").write_text(out, encoding="utf-8")
    js = out.rsplit("<script>", 1)[1].split("</script>", 1)[0]
    (BASE / "_check_replay.js").write_text(js, encoding="utf-8")
    print(f"Wrote replay.html: {len(out)} bytes (b64={len(b64)}) in {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
