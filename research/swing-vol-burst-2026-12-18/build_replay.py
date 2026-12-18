"""Build Short-Burst Volatility Sniper Unified Replay (FULL default element set:
all 6 coins, PnL triangles, 5 zero-warmup MAs, rebalance ticks, ▲/▼/◆ markers,
ZigZag(2%) oracle, before/after-fee hover tooltips, clickable All Trade Legs table,
Win/Loss histograms across all 5 years, 4-window Equity & Underwater DD including
blind 2022 OOS, Top Worst DD Episodes, and the full 5-year + fee-ladder table).
"""
import base64, gc, gzip, importlib.util, json, re, sys, time
from pathlib import Path
import numpy as np
import pandas as pd

def _load(name, path):
    sp = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m

BASE = Path(__file__).resolve().parent
TMPL = BASE.parent / "swing-chop-engine-2026-12-18"
sys.path.insert(0, str(BASE))
import burst_risk_sized as brs
import burst_oos as bo
canon_br = _load("canon_br", TMPL / "build_replay.py")
dd_br = _load("dd_br", BASE.parent / "swing-dd-anatomy-2026-12-18" / "build_replay.py")

oos = brs.oos; soi = brs.soi; s = brs.s; cs = brs.cap_strict
COINS = soi.COINS; SCALES = canon_br.SCALES


def max_uw_days(eq_d):
    pk = -1.0; cur = 0; best = 0
    for v in eq_d:
        if v >= pk:
            pk = float(v); cur = 0
        else:
            cur += 1
            if cur > best: best = cur
    return best


def main():
    t0 = time.time()
    bt, CL, dboth_h, _, _, _, _, _ = soi.load_hourly()
    step = s.bounds[:, 0]

    # Map display key -> internal rule name in burst_5yr_oos_summary.csv / add_derived_panels
    picks = [
        ("rb_b4rm_48h_kel", "rb_b4rm_48h_kel", "#1 Pure Short-Burst · 0 ML · 48h (2022 OOS +113.7% · 5yr +167.0% · Calmar 3.91)"),
        ("rb_b4rm_48h_kel_05x", "rb_b4rm_48h_kel_05x", "Low-DD 0.5× Burst · 0 ML · 48h (DD -22.3% · 1.40× peak · 5yr +72.0% · Calmar 3.23)"),
        ("hybrid_burst_kel50", "hybrid_burst_kel50", "50/50 Hybrid (Burst + kelly_p20) · (5yr +130.9% · DD -27.4% · Calmar 4.78)"),
        ("rb_b4rm_24h_kel", "rb_b4rm_24h_kel", "Crisp 24h Burst · 0 ML · 78% coin-flat (2022 OOS +59.5% · 5yr +77.3% · 2bp +105.6%)"),
        ("rb_blend_rm_s5_k", "rb_blend_rm_s5_k", "Burst + Dip-Fade Blend · 48h (5yr +111.2% · DD -36.2% · Calmar 3.07)"),
        ("rb_b4rm_48h_vt", "rb_b4rm_48h_vt", "VolTarget 1/σ Burst · 0 ML · 48h (5yr +118.3% · BE 43.5 bp · Calmar 2.76)"),
        ("rb_b4rm_48h_2x", "rb_b4rm_48h_2x", "No-Kelly Base Burst · 0 ML · 48h (2022 OOS +36.5% · 5yr +73.7%)"),
        ("kelly_p20", "kelly_p20_ref", "Multi-Week Benchmark · kelly_p20 (2022 OOS +43.6% · 5yr +89.2% · Calmar 3.12)"),
    ]

    data = {dk: {"src": sk, "label": lbl, "daily": [], "weekly": [], "monthly": [], "legs_h": [], "eps": [], "win": {}, "rec": None, "dd_all": [], "uw_all": []}
            for dk, sk, lbl in picks}
    win_dates = {}; rec_bundle = None; oracle_rec = 1.0

    def process_window(wk, first, z, b, mark, pz, pb, btf, dbf):
        nonlocal rec_bundle, oracle_rec
        n = len(z) - 1
        t1, wp = brs.build_risk_burst_panels(first, z, b, pz, pb, btf, dbf)
        wp_k = oos.build_frozen_from_archive(first, z, b, pz, pb, None, None, None, None, None)[1]
        wp = bo.add_derived_panels(wp, wp_k)

        t_day = np.arange(0, n + 1, 1440, dtype="i8")
        win_dates[wk] = [pd.Timestamp((first + int(m) + 540) * 60, unit="s").strftime("%Y-%m-%d") for m in t_day]
        m_cuts = s.cuts(first, n)["month"]

        if wk == "recent":
            ix1 = bt.searchsorted(first + t1, "right") - 1
            coins_pack = {}
            for j, c in enumerate(COINS):
                sc = SCALES[c]
                cc = z[t1, j, 3]
                hh = np.array([float(z[max(0, m - 59) : m + 1, j, 1].max()) for m in t1])
                ll = np.array([float(z[max(0, m - 59) : m + 1, j, 2].min()) for m in t1])
                oo = np.r_[cc[0], cc[:-1]]
                _, _, zz_legs = soi.zigzag_dir_arr(cc, 0.02)
                p_start = max(0, int(ix1[0]) - 768)
                pre_c = CL[p_start : int(ix1[0]), j]
                coins_pack[c] = {
                    "sc": sc,
                    "pre": [int(round(v * sc)) for v in pre_c],
                    "o": [int(round(v * sc)) for v in oo],
                    "h": [int(round(v * sc)) for v in hh],
                    "l": [int(round(v * sc)) for v in ll],
                    "c": [int(round(v * sc)) for v in cc],
                    "zz": [[int(d), int(a), int(bi), int(round(p0 * sc)), int(round(p1 * sc))] for d, a, bi, p0, p1 in zz_legs],
                }
            oracle_rec = float(np.mean([soi.zigzag_dir_arr(z[t1, j, 3], 0.02)[1] for j in range(6)]))
            rec_bundle = {"base_min": int(first), "t": [int(v) for v in t1], "coins": coins_pack}

        for dk, sk, _ in picks:
            ts, h = wp[sk]
            eq, stats, tr = soi.execute_any(z, ts, h, mark, b, 25, "base", log=True)
            eq_d = eq[t_day]; pk_d = np.maximum.accumulate(eq_d); dd_d = (eq_d / pk_d - 1.0) * 100.0
            data[dk]["win"][wk] = {
                "eq": [round(float(v), 1) for v in eq_d], "dd": [round(float(v), 2) for v in dd_d],
                "stress_dd": round(float(stats["stressDD"]), 2), "net": round(float(eq[-1] / 1000.0 - 1.0) * 100.0, 2),
            }
            data[dk]["dd_all"].extend(dd_d.tolist())
            data[dk]["uw_all"].append(max_uw_days(eq_d))
            data[dk]["daily"].extend(((eq_d[1:] / eq_d[:-1] - 1.0) * 100.0).tolist())
            tw = np.arange(0, len(eq_d), 7)
            if len(tw) > 1:
                data[dk]["weekly"].extend(((eq_d[tw[1:]] / eq_d[tw[:-1]] - 1.0) * 100.0).tolist())
            for a_m, b_m in zip(m_cuts[:-1], m_cuts[1:]):
                a_m, b_m = int(a_m), int(b_m)
                if b_m > a_m and b_m < len(eq):
                    data[dk]["monthly"].append(float(eq[b_m] / eq[a_m] - 1.0) * 100.0)

            held_h = tr[np.maximum(0, t1 - 1), :6] * step
            px_h = z[t1, :, 3]; eq_h = eq[t1]
            wt_h = (held_h * px_h) / np.maximum(1.0, eq_h[:, None])

            if wk == "recent":
                wt_map = {c: [int(round(v * 1000)) for v in wt_h[:, j]] for j, c in enumerate(COINS)}
                legs_map = {c: canon_br.extract_coin_legs(z, tr, eq, step, j, 0.0005) for j, c in enumerate(COINS)}
                data[dk]["rec"] = {
                    "eq": [int(round(v * 10)) for v in eq_h],
                    "w": wt_map,
                    "gr": [int(round(v * 100)) for v in np.abs(wt_h).sum(axis=1)],
                    "legs": legs_map,
                    "net": round(float(eq[-1] / 1000.0 - 1.0) * 100.0, 2),
                    "fills": int(stats["fills"]),
                }
                if dk == "rb_b4rm_48h_kel":
                    tot_l = sum(len(v) for v in legs_map.values())
                    sf = sum(x[6] for v in legs_map.values() for x in v)
                    sc_ = sum(x[7] for v in legs_map.values() for x in v)
                    durs = [(x[2] - x[1]) / 60.0 for v in legs_map.values() for x in v if x[11] == 0]
                    wins = sum(1 for v in legs_map.values() for x in v if (x[5] + x[6] - x[7]) > 0)
                    print(f"  {dk} recent legs: {tot_l} (win {wins}/{tot_l} = {100*wins/max(1,tot_l):.1f}%, med hold {np.median(durs):.1f}h, mean {np.mean(durs):.1f}h) | fund={sf:.2f} (stats={stats['funding']:.2f}) | fee={sc_:.2f} (stats={stats['commissions']:.2f})", flush=True)

            held_d = tr[np.maximum(0, t_day - 1), :6] * step
            px_d = z[t_day, :, 3]; wt_d = (held_d * px_d) / np.maximum(1.0, eq_d[:, None])
            wlbl = "2022_OOS" if wk == "oos22" else wk
            data[dk]["eps"].extend(dd_br.dd_episodes(eq_d, first, wlbl, wt_d, px_d, top_k=4))
            for j in range(6):
                sg = np.sign(wt_h[:, j]).astype("i1"); i = 0; m = len(sg)
                while i < m:
                    if sg[i] != 0:
                        d0 = sg[i]; st_i = i
                        while i < m and sg[i] == d0: i += 1
                        en_i = i - 1
                        if en_i > st_i:
                            rc = px_h[st_i+1:en_i+1, j] / px_h[st_i:en_i, j] - 1.0
                            data[dk]["legs_h"].append(float((wt_h[st_i:en_i, j] * rc).sum()) * 100.0)
                    else: i += 1
        print(f"packed {wk} ({time.time()-t0:.1f}s)", flush=True)

    # 1. Blind 2022 OOS
    f22, z22, b22, m22, pz22, pb22 = oos.load_archive_slice("2022-01-01", 365, 29)
    process_window("oos22", f22, z22, b22, m22, pz22, pb22, None, None)
    del z22, b22, m22, pz22, pb22; gc.collect()

    # 2. Official 3 windows with true 29d warmup
    for w, first, z in s.accounts():
        mark = s.prices(w, len(z) - 1); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        process_window(w, first, z, b, mark, pz, pb, bt, dboth_h)
        del z, mark, b, pz, pb; gc.collect()

    sdf = pd.read_csv(BASE / "burst_5yr_oos_summary.csv").set_index("rule")
    strats = {}
    for dk, sk, _ in picks:
        d = data[dk]; d["eps"].sort(key=lambda x: x["depth"])
        row = sdf.loc[sk]
        rec_net = float(d["rec"]["net"])
        ulcer = float(np.sqrt(np.mean(np.array(d["dd_all"]) ** 2)))
        strats[dk] = {
            "label": d["label"],
            "meta": {
                "cap_rec": round(100.0 * np.log(max(1e-6, 1.0 + rec_net / 100.0)) / oracle_rec, 2),
                "recent": round(float(row["y22_OOS"]), 2),  # display Blind 2022 OOS in top KPI card!
                "cagr": round(float(row["c5_5bp"]), 2),
                "worst_dd": round(float(row["wdd5"]), 2),
                "calmar": round(float(row["cal5_5bp"]), 2),
                "ulcer": round(ulcer, 2),
                "max_uw_d": int(max(d["uw_all"])),
                "avg_gross": round(float(row["avg_g"]), 2),
                "grossMax": round(float(row["gmax"]), 2),
                "month_loss": int(sum(x < 0 for x in d["monthly"])),
                "be_bp": round(float(row["be_bp"]), 1),
                "joint": round(float(row["c5_10bp"]), 2),
            },
            "rec": d["rec"],
            "win": d["win"],
            "eps": d["eps"][:10],
            "hist": {
                "daily": dd_br.make_hist(d["daily"], 36),
                "weekly": dd_br.make_hist(d["weekly"], 24),
                "monthly": dd_br.make_hist(d["monthly"], 14),
                "legs": dd_br.make_hist(d["legs_h"], 36),
            },
        }

    bundle = {"rec": rec_bundle, "dates": win_dates, "strats": strats}
    b64 = base64.b64encode(gzip.compress(json.dumps(bundle, separators=(",", ":")).encode(), compresslevel=6, mtime=0)).decode("ascii")
    sum_df = pd.read_csv(BASE / "burst_5yr_oos_summary.csv").sort_values("cal5_5bp", ascending=False)
    sum_json = sum_df.round(2).to_json(orient="records")

    src_py = (TMPL / "build_replay.py").read_text(encoding="utf-8")
    m = re.search(r'html = r"""(.*?)"""', src_py, re.S)
    assert m is not None
    html = m.group(1)

    repls = [
        ("Crypto · 3-Engine Unified Replay &amp; PnL Triangles", "Crypto · Short-Burst Volatility Sniper (5× · Zero ML) &amp; Blind 2022 OOS"),
        ("3-Engine Unified Replay &nbsp; · &nbsp; All 6 Coins &nbsp; · &nbsp; Exact <code>trim.so</code> (<code>lev = 5</code>) &nbsp; · &nbsp; 60 Audited Accounts", "Short-Burst Volatility Sniper &nbsp; · &nbsp; Zero ML &nbsp; · &nbsp; 24h–48h Holds &nbsp; · &nbsp; <code>lev = 5</code> &nbsp; · &nbsp; True 29d Warmup &nbsp; · &nbsp; Blind 2022 OOS"),
        ("Calmar 6.01 @ 4.15× · Max UW 154d @ 0.5× · 20/20 strict &lt;5×", "2022 OOS +113.7% · 5-yr +167.0% · Calmar 3.91 (Hybrid 4.78) · 0 Dead"),
        ("3-Engine (Room + Endpoint + Funding Carry) · Unified Replay", "Short-Burst Volatility Sniper · Unified Replay (24h–48h Holds)"),
        (
            "Every contiguous directional trade leg is drawn with a <b>shaded PnL triangle</b> anchored to its exact entry/exit minute (green = net profit after fee, red = net loss after fee). Hover any triangle for the exact <b>Before Fee</b> (<code>Price + Fund</code>) and <b>After Fee</b> breakdown, or click any row in the <b>All Trade Legs</b> table to zoom right to it.\n    <i>Offline research only; all 3 windows are in-sample.</i>",
            "<b>True short-burst trading (ZERO ML):</b> <code>rb_b4rm_48h_kel</code> stays flat <b>65.4% of the time per coin</b> and enters only on a <code>4h &gt; 2.0σ</code> move with <code>4h vol &gt; 2.0×</code> 7d median aligned with causal <code>room_1h</code>, holding an exact <b>48h</b> (locked risk-size <code>baskets.risks × 2.5 × Kelly 1/σ²</code>, cap <code>2.5×</code>). Every leg renders with a <b>shaded PnL triangle</b>, <b>5 zero-warmup MAs</b>, <b>rebalance ticks</b>, <b><code>▲/▼/◆</code> markers</b>, <b><code>ZigZag(2%)</code> oracle</b> (ex-post), and exact <b>Before/After-Fee</b> hover tooltip. <i>Offline research only; 2022 is blind OOS, 2023–2026 are in-sample with true 29d warmup.</i>",
        ),
        ("All 20 3-Engine Carry Blends (Sorted by Calmar)", "All 19 Frozen Short-Burst Strategies &amp; Benchmarks (5-Year True Warmup + Blind 2022 OOS)"),
        ("60 audited <code>base</code> accounts · max err 2.62e-09 USDT · 20/20 all-3-pos · <code>grossMax &lt; 5.0×</code> = strict margin headroom", "16/19 positive in blind 2022 OOS · 15/19 positive in 5/5 years · 57/57 audited (max err 1.10e-09) · 0 dead · 0 forced trims"),
        ("Recent 360d &amp; 3-Win CAGR", "Blind 2022 OOS &amp; 5-Yr CAGR"),
        ("CAGR <strong style=\"color:#ebeff9\">${fmtP(m.cagr)}</strong>", "5-yr CAGR <strong style=\"color:#ebeff9\">${fmtP(m.cagr)}</strong>"),
        ("Worst Stress DD &amp; Calmar", "Worst 5-Yr DD &amp; Calmar"),
        ("3-Window Equity &amp; Underwater Drawdown", "4-Window Equity &amp; Underwater Drawdown (incl. Blind 2022 OOS)"),
        ('<button data-wk="older" aria-pressed="false">Older 700d</button>', '<button data-wk="oos22" aria-pressed="false">2022 OOS</button>\n          <button data-wk="older" aria-pressed="false">Older 700d</button>'),
        ("Top Worst Drawdown Episodes (Selected Strategy · Daily MTM, All 3 Windows)", "Top Worst Drawdown Episodes (Selected Strategy · Daily MTM, All 4 Windows)"),
        ("strat: 'kel20_c14_033'", "strat: 'rb_b4rm_48h_kel'"),
        ("setZoom(90);", "setZoom(30);"),
    ]
    for old, new in repls:
        assert old in html, f"missing substring: {old!r}"
        html = html.replace(old, new)

    old_rs = re.search(r"function renderSum\(\) \{.*?\n\}", html, re.S).group(0)
    new_rs = r"""function renderSum() {
  document.getElementById('tblSum').innerHTML = `<thead><tr><th class="l">Rule</th><th>Coin Flat</th><th>Tr/yr</th><th>Avg/Peak</th><th>2022 OOS</th><th>22 DD</th><th>2023</th><th>2024</th><th>2025</th><th>2026</th><th>5y @2bp</th><th>5y @5bp</th><th>5y @10bp</th><th>Worst DD</th><th>5y Cal</th><th>BE bp</th></tr></thead><tbody>` +
    SUM.map(r => `<tr><td class="l"><code>${r.rule}</code></td><td>${r.cflat.toFixed(0)}%</td><td>${r.tr_yr}</td><td class="blue">${r.avg_g.toFixed(2)}/${r.gmax.toFixed(2)}×</td><td class="${cls(r.y22_OOS)}"><b>${fmtP(r.y22_OOS,1)}</b></td><td class="red">${r.dd22.toFixed(1)}%</td><td class="${cls(r.y23)}">${fmtP(r.y23,1)}</td><td class="${cls(r.y24)}">${fmtP(r.y24,1)}</td><td class="${cls(r.y25)}">${fmtP(r.y25,1)}</td><td class="${cls(r.y26)}">${fmtP(r.y26,1)}</td><td class="${cls(r.c5_2bp)}">${fmtP(r.c5_2bp,1)}</td><td class="${cls(r.c5_5bp)}"><b>${fmtP(r.c5_5bp,1)}</b></td><td class="${cls(r.c5_10bp)}">${fmtP(r.c5_10bp,1)}</td><td class="red">${r.wdd5.toFixed(1)}%</td><td><b>${r.cal5_5bp.toFixed(2)}</b></td><td>${r.be_bp.toFixed(1)}</td></tr>`).join('') + '</tbody>';
}"""
    html = html.replace(old_rs, new_rs, 1)

    out = html.replace("__B64__", b64, 1).replace("__SUM__", sum_json, 1)
    (BASE / "replay.html").write_text(out, encoding="utf-8")
    js = out.rsplit("<script>", 1)[1].split("</script>", 1)[0]
    (BASE / "_check_replay.js").write_text(js, encoding="utf-8")
    print(f"Wrote replay.html: {len(out)} bytes (b64={len(b64)}) in {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
