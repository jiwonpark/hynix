"""Build self-contained interactive Win/Loss Distribution & Drawdown Anatomy dashboard (replay.html)."""
import base64, gzip, json, sys, time
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import sdd_run as sdd
soi = sdd.soi; s = soi.s; cap_strict = soi.cap_strict; soi3 = sdd.soi3
COINS = soi.COINS


def make_hist(arr, nbins=36):
    a = np.asarray(arr, dtype="f8")
    a = a[np.isfinite(a)]
    if len(a) == 0:
        return {"edges": [0, 1], "counts": [0], "n": 0}
    lo = float(np.percentile(a, 0.5))
    hi = float(np.percentile(a, 99.5))
    span = max(hi - lo, 0.5)
    lo -= span * 0.04; hi += span * 0.04
    # Clip extremes into edge bins so one +90% tail doesn't squash the whole histogram
    ac = np.clip(a, lo, hi)
    counts, edges = np.histogram(ac, bins=nbins, range=(lo, hi))
    w = a[a > 0]; l = a[a < 0]
    pf = float(w.sum() / max(1e-12, abs(l.sum())))
    return {
        "edges": [round(float(x), 3) for x in edges],
        "counts": [int(c) for c in counts],
        "n": int(len(a)),
        "win_pct": round(100.0 * len(w) / len(a), 1),
        "mean": round(float(a.mean()), 2),
        "med": round(float(np.median(a)), 2),
        "avg_win": round(float(w.mean()) if len(w) else 0.0, 2),
        "avg_loss": round(float(l.mean()) if len(l) else 0.0, 2),
        "payoff": round(float(w.mean() / abs(l.mean())) if len(w) and len(l) else 0.0, 2),
        "pf": round(pf, 2),
        "p1": round(float(np.percentile(a, 1)), 2),
        "p5": round(float(np.percentile(a, 5)), 2),
        "p95": round(float(np.percentile(a, 95)), 2),
        "p99": round(float(np.percentile(a, 99)), 2),
        "min": round(float(a.min()), 2),
        "max": round(float(a.max()), 2),
        "skew": round(float(pd.Series(a).skew()), 2),
    }


def dd_episodes(eq_d, first_min, wname, wt_d=None, px_d=None, top_k=6):
    pk = np.maximum.accumulate(eq_d)
    dd = (eq_d / pk - 1.0) * 100.0
    eps = []
    i = 0; n = len(dd)
    while i < n:
        if dd[i] < 0:
            pk_i = max(0, i - 1); j = i
            while j < n and dd[j] < 0: j += 1
            tr_i = pk_i + int(np.argmin(dd[pk_i:j]))
            rec_i = j if j < n else -1
            wc = "-"
            if wt_d is not None and px_d is not None and tr_i > pk_i:
                cs = []
                for cj, c in enumerate(COINS):
                    rc = px_d[pk_i+1:tr_i+1, cj] / px_d[pk_i:tr_i, cj] - 1.0
                    cs.append((c, float((wt_d[pk_i:tr_i, cj] * rc).sum()) * 100.0))
                cn, cv = min(cs, key=lambda x: x[1])
                wc = f"{cn} ({cv:+.1f}%)"
            fmt = lambda d: pd.Timestamp((first_min + d * 1440 + 540) * 60, unit="s").strftime("%Y-%m-%d")
            eps.append(dict(
                w=wname, start=fmt(pk_i), trough=fmt(tr_i), end=fmt(rec_i) if rec_i >= 0 else "unrec",
                depth=round(float(dd[tr_i]), 2), to_tr=int(tr_i - pk_i),
                dur=int((rec_i if rec_i >= 0 else n - 1) - pk_i), worst_coin=wc,
            ))
            i = j
        else:
            i += 1
    eps.sort(key=lambda x: x["depth"])
    return eps[:top_k]


def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()
    picks = [
        ("vt65_050x", "VolTarget 0.50× (DD -15.0% · Calmar 3.61 · +54.2% CAGR)"),
        ("vt65_025x", "VolTarget 0.25× (DD -7.5% · 0.96× gross · Calmar 3.25)"),
        ("vt65_033x", "VolTarget 0.33× (DD -10.8% · 1.32× gross · Calmar 3.11)"),
        ("vt65_100x", "VolTarget 1.00× (DD -28.6% · Calmar 4.60 · +131.4% CAGR)"),
        ("vt65_100x_gsoft", "VolTarget 1.00× + SoftRamp (DD -25.9% · Calmar 4.87)"),
        ("vt80_100x", "VolTarget 0.80 (DD -33.2% · Calmar 4.66 · +154.6% CAGR)"),
        ("orth_050x", "Baseline Orth 0.50× (pre-VT · DD -14.8% · Calmar 3.06)"),
        ("orth_100x", "Baseline Orth 1.00× (pre-VT · DD -28.9% · Calmar 3.61)"),
    ]
    data = {k: {"label": lbl, "daily": [], "weekly": [], "monthly": [], "legs": [], "eps": [], "win": {}} for k, lbl in picks}
    win_dates = {}

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z)
        t4, r4, v4 = cap_strict.sample(w, first, z, b, False)
        h_end4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "endpoint", "risk", "wait"))
        ix4_1 = bt.searchsorted(first + t4, "right") - 1
        z24_4 = z24h[ix4_1]
        va4 = vol_ann[ix4_1].mean(axis=1)
        rm4_s = v4["room"][:, :, 1].astype("i1")
        nc4_rm = np.where(np.isfinite(z24_4) & ((rm4_s * z24_4) > 1.0), 0, rm4_s)
        h_rm4_c_nc = soi3.wait_schedule_cont(rm4_s, r4, 6, allowed=nc4_rm, clip_mult=1.5)
        cap = lambda x, c=4.0: soi.cap_gross(x, c)
        h_orth = cap(h_rm4_c_nc + h_end4, 4.0)
        h_vt65 = cap(h_orth * np.clip(0.65 / np.maximum(0.15, va4), 0.25, 1.5)[:, None], 4.0)
        h_vt80 = cap(h_orth * np.clip(0.80 / np.maximum(0.15, va4), 0.25, 1.5)[:, None], 4.0)
        h_gsoft = cap(h_vt65 * np.clip(np.abs(h_orth).sum(1, keepdims=True) / 0.80, 0.0, 1.0), 4.0)

        hmap = {
            "vt65_025x": cap(0.25 * h_vt65),
            "vt65_033x": cap(h_vt65 / 3.0),
            "vt65_050x": cap(0.50 * h_vt65),
            "vt65_100x": h_vt65,
            "vt65_100x_gsoft": h_gsoft,
            "vt80_100x": h_vt80,
            "orth_050x": cap(0.50 * h_orth),
            "orth_100x": h_orth,
        }
        t_day = np.arange(0, n + 1, 1440, dtype="i8")
        t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
        win_dates[w] = [pd.Timestamp((first + int(m) + 540) * 60, unit="s").strftime("%Y-%m-%d") for m in t_day]
        calendar = s.cuts(first, n)
        m_cuts = calendar["month"]

        for k, _ in picks:
            eq, stats, tr = soi.execute_any(z, t4, hmap[k], mark, b, 25, "base", log=True)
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
            wt_h = (held_h * px_h) / np.maximum(1.0, eq[t1, None])
            # Daily snapshot for worst-coin attribution during DD episodes
            held_d = tr[np.maximum(0, t_day - 1), :6] * s.bounds[:, 0]
            px_d = z[t_day, :, 3]
            wt_d = (held_d * px_d) / np.maximum(1.0, eq_d[:, None])
            data[k]["eps"].extend(dd_episodes(eq_d, first, w, wt_d, px_d, top_k=4))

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
        print(f"packed window {w} ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b

    # Load summary tables
    s_df = pd.read_csv(BASE / "summary.csv.gz")
    v_df = pd.read_csv(BASE / "vt_scale.csv.gz")
    sb = s_df[s_df.case == "base"].copy()
    sb["joint"] = sb.rule.map(s_df[s_df.case == "joint"].set_index("rule")["cagr"])
    vb = v_df[v_df.case == "base"].copy()
    vb["joint"] = vb.rule.map(v_df[v_df.case == "joint"].set_index("rule")["cagr"])
    meta_map = {}
    for df in (sb, vb):
        for r in df.itertuples():
            meta_map[r.rule] = dict(
                older=round(float(r.older), 2), middle=round(float(r.middle), 2), recent=round(float(r.recent), 2),
                cagr=round(float(r.cagr), 2), worst_dd=round(float(r.worst_dd), 2), calmar=round(float(r.calmar), 2),
                ulcer=round(float(r.ulcer), 2), max_uw_d=int(r.max_uw_d), month_loss=int(r.month_loss),
                be_bp=round(float(r.be_bp), 1), grossMax=round(float(r.grossMax), 2), joint=round(float(r.joint), 2),
            )

    strats = {}
    for k, _ in picks:
        d = data[k]
        d["eps"].sort(key=lambda x: x["depth"])
        strats[k] = {
            "label": d["label"],
            "meta": meta_map[k],
            "hist": {
                "daily": make_hist(d["daily"], 38),
                "weekly": make_hist(d["weekly"], 30),
                "monthly": make_hist(d["monthly"], 20),
                "legs": make_hist(d["legs"], 38),
            },
            "eps": d["eps"][:8],
            "win": d["win"],
        }

    bundle = {"dates": win_dates, "strats": strats}
    b64 = base64.b64encode(gzip.compress(json.dumps(bundle, separators=(",", ":")).encode(), compresslevel=6, mtime=0)).decode("ascii")
    vt_json = vb.sort_values("calmar", ascending=False)[["rule", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "ulcer", "max_uw_d", "month_loss", "be_bp", "grossMax", "joint"]].round(2).to_json(orient="records")
    dd_json = sb.sort_values("calmar", ascending=False)[["rule", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "ulcer", "upi", "max_uw_d", "pct_uw10", "sortino", "month_loss", "be_bp", "grossMax", "joint"]].round(2).to_json(orient="records")

    html = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Crypto · Win/Loss Distribution &amp; Drawdown Anatomy</title>
<style>
  *{box-sizing:border-box}
  body{margin:0;background:#0a111d;color:#ebeff9;font:14px/1.55 -apple-system,BlinkMacSystemFont,system-ui,sans-serif;font-variant-numeric:tabular-nums}
  main{width:min(1560px,100%);padding:20px clamp(14px,2.6vw,40px) 44px;margin:0 auto}
  .row{display:flex;align-items:center;gap:8px 12px;flex-wrap:wrap}
  .row.wide{justify-content:space-between}
  .label{font-size:12px;color:#8fa6c2;letter-spacing:.03em;text-transform:uppercase}
  h1{margin:6px 0 4px;font-size:24px;font-weight:700}
  #intro{margin:0 0 14px;color:#a8bdd6;max-width:1100px;font-size:13.5px}
  code{background:#132035;padding:1px 5px;border-radius:4px;font-size:12px;color:#9ed4ff}
  .chip{padding:3px 10px;border-radius:999px;font-size:12px;font-weight:600;border:1px solid #26415f;background:#102033;color:#9ec5eb}
  .chip.g{background:#0d2c26;border-color:#1f6f5b;color:#4cdeac}
  select,button{background:#111e33;color:#ebeff9;border:1px solid #283c59;border-radius:7px;padding:6px 10px;font-size:13px;cursor:pointer}
  button[aria-pressed="true"]{background:#1f3b61;border-color:#5393d4;color:#fff;font-weight:600}
  #plan{background:#0e192a;border:1px solid #203149;border-radius:10px;padding:10px 14px;margin-bottom:12px}
  .stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:12px 0}
  @media(max-width:900px){.stats{grid-template-columns:repeat(2,minmax(0,1fr))}}
  .stats>div{background:#0e192a;border:1px solid #203149;border-radius:10px;padding:10px 14px}
  .stats small{display:block;font-size:11.5px;color:#8fa6c2}
  .stats b{display:block;font-size:22px;margin:2px 0}
  .stats .sub{display:block;font-size:11.5px;color:#8fa6c2}
  .green{color:#4cdeac}.red{color:#ff8291}.amber{color:#f5b041}.blue{color:#6fcffe}.dim{color:#8fa6c2}
  .card{background:#0e192a;border:1px solid #203149;border-radius:10px;padding:12px 15px;margin:14px 0}
  .card h2{margin:0;font-size:16px}
  .hstrip{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:8px;margin-top:10px}
  @media(max-width:900px){.hstrip{grid-template-columns:repeat(2,minmax(0,1fr))}}
  .hstrip>div{background:#0a1322;border:1px solid #1b2c43;border-radius:7px;padding:6px 10px;font-size:12px}
  .hstrip small{display:block;color:#8fa6c2;font-size:11px}
  .hstrip strong{font-size:14px;color:#ebeff9}
  canvas{width:100%;display:block;border-radius:6px}
  #histCanvas{height:270px;margin-top:8px}
  #eqCanvas{height:380px;margin-top:8px}
  .tbl-wrap{overflow-x:auto;margin-top:8px;max-height:380px;overflow-y:auto}
  table{width:100%;border-collapse:collapse;font-size:12px}
  th,td{padding:5px 8px;border-bottom:1px solid #18273b;text-align:right;white-space:nowrap}
  th:first-child,td:first-child,th.l,td.l{text-align:left}
  th{color:#8fa6c2;font-weight:500;position:sticky;top:0;background:#0e1827}
  .grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
  @media(max-width:1050px){.grid2{grid-template-columns:1fr}}
</style>
</head>
<body>
<main>
  <div class="row wide">
    <div class="label">Drawdown Anatomy &amp; Win/Loss Distribution &nbsp; · &nbsp; Exact <code>trim.so</code> 6-Coin Portfolio &nbsp; · &nbsp; 1,395 Days</div>
    <span class="chip g">Vol-Targeting: Calmar 3.61 → 4.60 · -7.5% DD @ 0.25× (Calmar 3.25)</span>
  </div>
  <h1>Win/Loss Distribution &amp; Drawdown Minimization</h1>
  <p id="intro">
    Inspect exact <b>win/loss histograms</b> (daily, weekly, monthly, and per-coin directional legs), <b>equity vs underwater drawdown curves</b> across all 3 windows (<code>older</code> 700d · <code>middle</code> 335d · <code>recent</code> 360d), and the <b>worst drawdown episodes</b>.
    Key discovery: classic <b>volatility targeting</b> (<code>clip(0.65 / vol_ann_avg, 0.25, 1.5)</code>) jumped <code>Calmar</code> from <code>3.61 → 4.60</code> (<code>+131.4%</code> CAGR, <code>−28.6%</code> DD) by sizing up during quiet trend starts and shrinking before post-spike reversals.
    <i>Offline research only; all 3 windows are in-sample.</i>
  </p>

  <div id="plan" class="row">
    <label class="row" style="gap:6px">Strategy (exact <code>trim.so</code>)
      <select id="selStrat"></select>
    </label>
    <label class="row" style="gap:4px;font-size:12px;color:#9db4ce"><input type="checkbox" id="chkCmp" checked /> Compare pre-VT baseline (<code>orth_050x</code> / <code>orth_100x</code>)</label>
  </div>

  <div class="stats" id="stats"></div>

  <div class="grid2">
    <section class="card" style="margin:0">
      <div class="row wide">
        <h2>Win / Loss Distribution (%)</h2>
        <div class="row" style="gap:5px">
          <button data-hk="daily" aria-pressed="true">Daily</button>
          <button data-hk="weekly" aria-pressed="false">Weekly</button>
          <button data-hk="monthly" aria-pressed="false">Monthly</button>
          <button data-hk="legs" aria-pressed="false">Per-Coin Legs</button>
        </div>
      </div>
      <div id="histTip" class="dim" style="font-size:12px;margin-top:4px">Hover any bar for exact bin count &amp; share. Extremes clipped to p0.5–p99.5 edge bins.</div>
      <canvas id="histCanvas"></canvas>
      <div class="hstrip" id="hstrip"></div>
    </section>

    <section class="card" style="margin:0">
      <div class="row wide">
        <h2>Equity &amp; Underwater Drawdown</h2>
        <div class="row" style="gap:5px">
          <button data-wk="older" aria-pressed="false">Older 700d</button>
          <button data-wk="middle" aria-pressed="false">Middle 335d</button>
          <button data-wk="recent" aria-pressed="true">Recent 360d</button>
        </div>
      </div>
      <div id="eqTip" class="dim" style="font-size:12px;margin-top:4px">Hover chart for exact date, equity (USDT), and drawdown (%).</div>
      <canvas id="eqCanvas"></canvas>
    </section>
  </div>

  <section class="card">
    <div class="row wide">
      <h2>Top Worst Drawdown Episodes (Selected Strategy · Daily MTM, All 3 Windows)</h2>
      <span class="dim" style="font-size:12px">Start / trough / recovery in KST · worst coin = approx weighted mark-to-market contribution</span>
    </div>
    <div class="tbl-wrap"><table id="tblEps"></table></div>
  </section>

  <section class="card">
    <div class="row wide">
      <h2>Part A · Vol-Targeting DD-vs-CAGR Dial &amp; Sensitivity (12 Rules, 36 Audited Accounts)</h2>
      <span class="dim" style="font-size:12px">max err 8.27e-10 USDT · 12/12 all-3-pos</span>
    </div>
    <div class="tbl-wrap"><table id="tblVt"></table></div>
  </section>

  <section class="card">
    <div class="row wide">
      <h2>Part B · All 20 DD-Minimization Rules (Sorted by Calmar, 60 Audited Accounts)</h2>
      <span class="dim" style="font-size:12px">max err 7.37e-10 USDT · 19/20 all-3-pos · UPI = CAGR / Ulcer</span>
    </div>
    <div class="tbl-wrap"><table id="tblDd"></table></div>
  </section>
</main>

<script>
const B64 = "__B64__";
const VT = __VT__;
const DD = __DD__;
const GREEN = '#4cdeac', RED = '#ff8291', BLUE = '#6fcffe', AMBER = '#f5b041';
const fmtP = (v, d = 2) => (v >= 0 ? '+' : '') + v.toFixed(d) + '%';
const cls = v => v > 0 ? 'green' : v < 0 ? 'red' : 'dim';

let DB = null;
const S = { strat: 'vt65_050x', hk: 'daily', wk: 'recent', cmp: true, hHover: -1, eHover: -1 };

async function unpack() {
  const bin = atob(B64), bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return JSON.parse(await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).text());
}

function renderKPI() {
  const m = DB.strats[S.strat].meta;
  const hd = DB.strats[S.strat].hist.daily;
  document.getElementById('stats').innerHTML = `
    <div><small>Base CAGR (3-window · 1,395d)</small><b class="${cls(m.cagr)}">${fmtP(m.cagr)}</b><span class="sub">Older ${fmtP(m.older,1)} · Mid ${fmtP(m.middle,1)} · Rec ${fmtP(m.recent,1)}</span></div>
    <div><small>Worst Stress DD &amp; Calmar</small><b class="red">${m.worst_dd.toFixed(2)}%</b><span class="sub">Calmar <strong style="color:#ebeff9">${m.calmar.toFixed(2)}</strong> · ${m.month_loss} losing mo</span></div>
    <div><small>Ulcer Index &amp; Max Underwater</small><b class="amber">${m.ulcer.toFixed(2)}</b><span class="sub">Max UW <strong style="color:#ebeff9">${m.max_uw_d}d</strong> · Daily win ${hd.win_pct}%</span></div>
    <div><small>Peak Gross &amp; 10 bp Stress</small><b class="blue">${m.grossMax.toFixed(2)}×</b><span class="sub">BE fee ${m.be_bp.toFixed(1)} bp · Joint ${fmtP(m.joint)}</span></div>
  `;
}

function renderHist() {
  const h = DB.strats[S.strat].hist[S.hk];
  document.getElementById('hstrip').innerHTML = `
    <div><small>Win Rate (n=${h.n})</small><strong class="${h.win_pct>=50?'green':'amber'}">${h.win_pct.toFixed(1)}%</strong></div>
    <div><small>Avg Win / Avg Loss</small><strong><span class="green">${fmtP(h.avg_win)}</span> / <span class="red">${fmtP(h.avg_loss)}</span></strong></div>
    <div><small>Payoff / Profit Factor</small><strong class="blue">${h.payoff.toFixed(2)}:1 · PF ${h.pf.toFixed(2)}</strong></div>
    <div><small>p1 / p5 · p95 / p99</small><strong>${fmtP(h.p1,1)} / ${fmtP(h.p5,1)} · ${fmtP(h.p95,1)} / ${fmtP(h.p99,1)}</strong></div>
    <div><small>Min / Max · Skew</small><strong>${fmtP(h.min,1)} / ${fmtP(h.max,1)} · ${h.skew.toFixed(2)}</strong></div>
  `;
  const cv = document.getElementById('histCanvas'), rect = cv.getBoundingClientRect();
  if (!rect.width) return;
  const dpr = window.devicePixelRatio || 1;
  cv.width = Math.round(rect.width * dpr); cv.height = Math.round(rect.height * dpr);
  const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const W = rect.width, H = rect.height, pL = 38, pR = 14, pT = 18, pB = 26, cw = W - pL - pR, ch = H - pT - pB;
  ctx.clearRect(0, 0, W, H);
  const edges = h.edges, cnts = h.counts, nb = cnts.length, lo = edges[0], hi = edges[nb], span = Math.max(1e-6, hi - lo);
  const maxC = Math.max(1, ...cnts);
  const xOf = v => pL + ((v - lo) / span) * cw;
  const yOf = c => pT + ch - (c / maxC) * ch;

  // Grid
  ctx.strokeStyle = '#18273a'; ctx.lineWidth = 1;
  ctx.strokeRect(pL, pT, cw, ch);
  ctx.fillStyle = '#7f97b4'; ctx.font = '11px system-ui'; ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
  for (let g = 0; g <= 3; g++) {
    const c = Math.round(maxC * g / 3), y = yOf(c);
    ctx.beginPath(); ctx.moveTo(pL, y); ctx.lineTo(pL + cw, y); ctx.stroke();
    ctx.fillText(String(c), pL - 5, y);
  }
  // Bars
  for (let i = 0; i < nb; i++) {
    const mid = 0.5 * (edges[i] + edges[i + 1]);
    const x0 = xOf(edges[i]) + 1, x1 = xOf(edges[i + 1]) - 1, bw = Math.max(1, x1 - x0);
    const y = yOf(cnts[i]);
    const hiBar = (i === S.hHover);
    ctx.fillStyle = mid >= 0 ? (hiBar ? GREEN : 'rgba(76,222,172,0.72)') : (hiBar ? RED : 'rgba(255,130,145,0.72)');
    ctx.fillRect(x0, y, bw, pT + ch - y);
  }
  // Zero line, mean, median
  const vline = (val, col, dash, lbl, align) => {
    if (val < lo || val > hi) return;
    const x = xOf(val);
    ctx.save(); ctx.strokeStyle = col; ctx.lineWidth = 1.4; ctx.setLineDash(dash);
    ctx.beginPath(); ctx.moveTo(x, pT); ctx.lineTo(x, pT + ch); ctx.stroke();
    ctx.setLineDash([]); ctx.fillStyle = col; ctx.font = '10.5px system-ui'; ctx.textAlign = align; ctx.textBaseline = 'bottom';
    ctx.fillText(lbl, x + (align === 'left' ? 3 : -3), pT - 2); ctx.restore();
  };
  vline(0, '#5a7394', [2, 2], '0%', 'center');
  vline(Math.max(lo, Math.min(hi, h.mean)), BLUE, [4, 3], `Mean ${fmtP(h.mean)}`, 'left');
  vline(Math.max(lo, Math.min(hi, h.med)), AMBER, [4, 3], `Med ${fmtP(h.med)}`, 'right');

  // X ticks
  ctx.fillStyle = '#8fa6c2'; ctx.font = '11px system-ui'; ctx.textBaseline = 'top';
  for (let t = 0; t <= 4; t++) {
    const v = lo + (t / 4) * span;
    ctx.textAlign = t === 0 ? 'left' : t === 4 ? 'right' : 'center';
    ctx.fillText(fmtP(v, 1), xOf(v), pT + ch + 6);
  }
  if (S.hHover >= 0 && S.hHover < nb) {
    const c = cnts[S.hHover];
    document.getElementById('histTip').innerHTML = `Bin <b>[${fmtP(edges[S.hHover])}, ${fmtP(edges[S.hHover+1])}]</b>: <b>${c}</b> (${(100*c/h.n).toFixed(1)}% of ${h.n})`;
  }
}

function renderEq() {
  const cv = document.getElementById('eqCanvas'), rect = cv.getBoundingClientRect();
  if (!rect.width) return;
  const dpr = window.devicePixelRatio || 1;
  cv.width = Math.round(rect.width * dpr); cv.height = Math.round(rect.height * dpr);
  const ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const W = rect.width, H = rect.height, pL = 10, pR = 58, pT = 10, pB = 22, gap = 10;
  const cw = W - pL - pR, eH = Math.round((H - pT - pB - gap) * 0.62), dH = H - pT - pB - gap - eH;
  const yE = pT, yD = yE + eH + gap;
  ctx.clearRect(0, 0, W, H);

  const wd = DB.strats[S.strat].win[S.wk], dates = DB.dates[S.wk], n = wd.eq.length;
  const cmpKey = S.strat.includes('025') || S.strat.includes('033') || S.strat.includes('050') ? 'orth_050x' : 'orth_100x';
  const cd = (S.cmp && cmpKey !== S.strat) ? DB.strats[cmpKey].win[S.wk] : null;
  let eMin = Math.min(...wd.eq), eMax = Math.max(...wd.eq), dMin = Math.min(-5, ...wd.dd);
  if (cd) { eMin = Math.min(eMin, ...cd.eq); eMax = Math.max(eMax, ...cd.eq); dMin = Math.min(dMin, ...cd.dd); }
  const ePad = (eMax - eMin) * 0.08 || 10; eMin -= ePad; eMax += ePad; dMin *= 1.08;
  const xOf = i => pL + (i / Math.max(1, n - 1)) * cw;
  const ey = v => yE + eH - ((v - eMin) / (eMax - eMin)) * eH;
  const dy = v => yD + (-v / Math.abs(dMin)) * dH;

  // Equity pane
  ctx.strokeStyle = '#18273a'; ctx.lineWidth = 1; ctx.strokeRect(pL, yE, cw, eH);
  if (cd) {
    ctx.save(); ctx.strokeStyle = 'rgba(147,169,195,0.55)'; ctx.lineWidth = 1.2; ctx.setLineDash([4, 3]); ctx.beginPath();
    for (let i = 0; i < n; i++) i ? ctx.lineTo(xOf(i), ey(cd.eq[i])) : ctx.moveTo(xOf(i), ey(cd.eq[i]));
    ctx.stroke(); ctx.restore();
  }
  ctx.strokeStyle = BLUE; ctx.lineWidth = 1.9; ctx.beginPath();
  for (let i = 0; i < n; i++) i ? ctx.lineTo(xOf(i), ey(wd.eq[i])) : ctx.moveTo(xOf(i), ey(wd.eq[i]));
  ctx.stroke();

  // Underwater DD pane
  ctx.strokeStyle = '#18273a'; ctx.strokeRect(pL, yD, cw, dH);
  if (cd) {
    ctx.save(); ctx.strokeStyle = 'rgba(147,169,195,0.45)'; ctx.lineWidth = 1.1; ctx.setLineDash([4, 3]); ctx.beginPath();
    for (let i = 0; i < n; i++) i ? ctx.lineTo(xOf(i), dy(cd.dd[i])) : ctx.moveTo(xOf(i), dy(cd.dd[i]));
    ctx.stroke(); ctx.restore();
  }
  ctx.fillStyle = 'rgba(255,130,145,0.22)'; ctx.beginPath(); ctx.moveTo(xOf(0), yD);
  for (let i = 0; i < n; i++) ctx.lineTo(xOf(i), dy(wd.dd[i]));
  ctx.lineTo(xOf(n - 1), yD); ctx.closePath(); ctx.fill();
  ctx.strokeStyle = RED; ctx.lineWidth = 1.4; ctx.beginPath();
  for (let i = 0; i < n; i++) i ? ctx.lineTo(xOf(i), dy(wd.dd[i])) : ctx.moveTo(xOf(i), dy(wd.dd[i]));
  ctx.stroke();

  // Labels
  ctx.fillStyle = '#7f97b4'; ctx.font = '10.5px system-ui'; ctx.textAlign = 'left';
  ctx.textBaseline = 'top'; ctx.fillText(eMax.toFixed(0), pL + cw + 4, yE); ctx.fillText('0%', pL + cw + 4, yD);
  ctx.textBaseline = 'bottom'; ctx.fillText(eMin.toFixed(0), pL + cw + 4, yE + eH); ctx.fillText(dMin.toFixed(0) + '%', pL + cw + 4, yD + dH);
  ctx.textBaseline = 'top'; ctx.fillStyle = '#9bb2cc';
  ctx.fillText(`Equity (${fmtP(wd.net)})` + (cd ? ` vs ${cmpKey} dashed` : ''), pL + 6, yE + 4);
  ctx.fillText(`Underwater DD (stress ${wd.stress_dd.toFixed(2)}%)`, pL + 6, yD + 4);
  ctx.fillStyle = '#8fa6c2';
  for (let t = 0; t <= 4; t++) {
    const idx = Math.round(t * (n - 1) / 4);
    ctx.textAlign = t === 0 ? 'left' : t === 4 ? 'right' : 'center';
    ctx.fillText(dates[idx], xOf(idx), H - pB + 5);
  }
  if (S.eHover >= 0 && S.eHover < n) {
    const i = S.eHover, x = xOf(i);
    ctx.save(); ctx.strokeStyle = 'rgba(255,255,255,0.28)'; ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(x, yE); ctx.lineTo(x, yD + dH); ctx.stroke(); ctx.restore();
    document.getElementById('eqTip').innerHTML = `<b>${dates[i]}</b> · Equity <b class="blue">${wd.eq[i].toFixed(1)} USDT</b> · DD <b class="red">${wd.dd[i].toFixed(2)}%</b>` + (cd ? ` · ${cmpKey} ${cd.eq[i].toFixed(1)} (${cd.dd[i].toFixed(1)}%)` : '');
  }
}

function renderEps() {
  const eps = DB.strats[S.strat].eps;
  document.getElementById('tblEps').innerHTML = `<thead><tr><th class="l">Window</th><th class="l">Peak Date</th><th class="l">Trough Date</th><th class="l">Recovery</th><th>Depth (daily)</th><th>To Trough (d)</th><th>Total Dur (d)</th><th class="l">Worst Coin</th></tr></thead><tbody>` +
    eps.map(e => `<tr><td class="l"><code>${e.w}</code></td><td class="l">${e.start}</td><td class="l">${e.trough}</td><td class="l">${e.end}</td><td class="red"><b>${e.depth.toFixed(2)}%</b></td><td>${e.to_tr}</td><td>${e.dur}</td><td class="l">${e.worst_coin}</td></tr>`).join('') + '</tbody>';
}

function renderTables() {
  document.getElementById('tblVt').innerHTML = `<thead><tr><th class="l">Rule</th><th>Older</th><th>Middle</th><th>Recent</th><th>CAGR</th><th>Worst DD</th><th>Calmar</th><th>Ulcer</th><th>Max UW (d)</th><th>Lose mo</th><th>BE bp</th><th>Gross max</th><th>Joint 10bp</th></tr></thead><tbody>` +
    VT.map(r => `<tr><td class="l"><code>${r.rule}</code></td><td class="${cls(r.older)}">${fmtP(r.older)}</td><td class="${cls(r.middle)}">${fmtP(r.middle)}</td><td class="${cls(r.recent)}">${fmtP(r.recent)}</td><td class="${cls(r.cagr)}"><b>${fmtP(r.cagr)}</b></td><td class="red">${r.worst_dd.toFixed(2)}%</td><td><b>${r.calmar.toFixed(2)}</b></td><td>${r.ulcer.toFixed(2)}</td><td>${r.max_uw_d}</td><td>${r.month_loss}</td><td>${r.be_bp.toFixed(1)}</td><td>${r.grossMax.toFixed(2)}×</td><td class="${cls(r.joint)}">${fmtP(r.joint)}</td></tr>`).join('') + '</tbody>';
  document.getElementById('tblDd').innerHTML = `<thead><tr><th class="l">Rule</th><th>Older</th><th>Middle</th><th>Recent</th><th>CAGR</th><th>Worst DD</th><th>Calmar</th><th>Ulcer</th><th>UPI</th><th>Max UW (d)</th><th>% UW&gt;10%</th><th>Sortino</th><th>Lose mo</th><th>BE bp</th><th>Gross max</th><th>Joint 10bp</th></tr></thead><tbody>` +
    DD.map(r => `<tr><td class="l"><code>${r.rule}</code></td><td class="${cls(r.older)}">${fmtP(r.older)}</td><td class="${cls(r.middle)}">${fmtP(r.middle)}</td><td class="${cls(r.recent)}">${fmtP(r.recent)}</td><td class="${cls(r.cagr)}"><b>${fmtP(r.cagr)}</b></td><td class="red">${r.worst_dd.toFixed(2)}%</td><td><b>${r.calmar.toFixed(2)}</b></td><td>${r.ulcer.toFixed(2)}</td><td>${r.upi.toFixed(2)}</td><td>${r.max_uw_d}</td><td>${r.pct_uw10.toFixed(1)}%</td><td>${r.sortino.toFixed(2)}</td><td>${r.month_loss}</td><td>${r.be_bp.toFixed(1)}</td><td>${r.grossMax.toFixed(2)}×</td><td class="${cls(r.joint)}">${fmtP(r.joint)}</td></tr>`).join('') + '</tbody>';
}

function updateAll() { renderKPI(); renderHist(); renderEq(); renderEps(); }

document.getElementById('selStrat').addEventListener('change', e => { S.strat = e.target.value; updateAll(); });
document.getElementById('chkCmp').addEventListener('change', e => { S.cmp = e.target.checked; renderEq(); });
document.querySelectorAll('button[data-hk]').forEach(b => b.addEventListener('click', () => {
  S.hk = b.dataset.hk; S.hHover = -1;
  document.querySelectorAll('button[data-hk]').forEach(x => x.setAttribute('aria-pressed', String(x.dataset.hk === S.hk)));
  renderHist();
}));
document.querySelectorAll('button[data-wk]').forEach(b => b.addEventListener('click', () => {
  S.wk = b.dataset.wk; S.eHover = -1;
  document.querySelectorAll('button[data-wk]').forEach(x => x.setAttribute('aria-pressed', String(x.dataset.wk === S.wk)));
  renderEq();
}));
document.getElementById('histCanvas').addEventListener('mousemove', e => {
  if (!DB) return;
  const r = e.target.getBoundingClientRect(), x = e.clientX - r.left, pL = 38, cw = r.width - 52;
  const nb = DB.strats[S.strat].hist[S.hk].counts.length;
  S.hHover = (x >= pL && x <= pL + cw) ? Math.min(nb - 1, Math.max(0, Math.floor((x - pL) / cw * nb))) : -1;
  renderHist();
});
document.getElementById('histCanvas').addEventListener('mouseleave', () => { S.hHover = -1; renderHist(); });
document.getElementById('eqCanvas').addEventListener('mousemove', e => {
  if (!DB) return;
  const r = e.target.getBoundingClientRect(), x = e.clientX - r.left, pL = 10, cw = r.width - 68;
  const n = DB.dates[S.wk].length;
  S.eHover = (x >= pL && x <= pL + cw) ? Math.min(n - 1, Math.max(0, Math.round((x - pL) / cw * (n - 1)))) : -1;
  renderEq();
});
document.getElementById('eqCanvas').addEventListener('mouseleave', () => { S.eHover = -1; renderEq(); });
window.addEventListener('resize', () => { if (DB) { renderHist(); renderEq(); } });

unpack().then(d => {
  DB = d;
  const sel = document.getElementById('selStrat');
  for (const [k, v] of Object.entries(DB.strats)) {
    const o = document.createElement('option'); o.value = k; o.textContent = v.label; if (k === S.strat) o.selected = true; sel.appendChild(o);
  }
  renderTables(); updateAll();
});
</script>
</body>
</html>
"""
    out = html.replace("__B64__", b64, 1).replace("__VT__", vt_json, 1).replace("__DD__", dd_json, 1)
    (BASE / "replay.html").write_text(out, encoding="utf-8")
    js = out.rsplit("<script>", 1)[1].split("</script>", 1)[0]
    (BASE / "_check_replay.js").write_text(js, encoding="utf-8")
    print(f"Wrote replay.html: {len(out)} bytes (b64={len(b64)}) in {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
