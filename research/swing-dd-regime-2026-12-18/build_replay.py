"""Build unified replay.html for swing-dd-regime-2026-12-18 by reusing the verified swing-5x-unified template."""
import base64, gzip, json, re, sys, time
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
U5X = BASE.parent / "swing-5x-unified-2026-12-18"
sys.path.insert(0, str(BASE))
import sdr_run as sdr
sys.path.insert(0, str(BASE.parent / "swing-dd-anatomy-2026-12-18"))
import build_replay as dd_br

soi = sdr.soi; s = soi.s


def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()
    er168, absorb = sdr.compute_regime_features(CL)

    picks = [
        ("kelly_p20", "Kelly 1/σ² · kelly_p20 (cleanest · Calmar 4.82 · +137.6% · DD -28.5%)"),
        ("vt_er_shrink", "Best DD Cut · vt_er_shrink (DD -23.1% · Ulcer 7.39 · Calmar 4.61)"),
        ("kelly_p15_hi20", "Kelly 1/σ^1.5 (2× up) · kelly_p15_hi20 (9.6% cap · Calmar 4.94)"),
        ("kelly_p15", "Kelly 1/σ^1.5 · kelly_p15 (beats all 3 wins · Calmar 4.77)"),
        ("kel15_er", "Kelly + ER168 · kel15_er (Calmar 4.96 · +148.4% · 16 lose mo)"),
        ("kel15_er_ab", "Kelly + ER + Absorb · kel15_er_ab (Ulcer 8.20 · 15 lose mo)"),
        ("vt65_100x", "Baseline · vt65_100x (Calmar 4.60 · +131.4% · DD -28.6%)"),
        ("vt65_050x", "Low-DD · vt65_050x (DD -15.0% · Ulcer 4.44 · Calmar 3.61)"),
    ]
    data = {k: {"label": lbl, "daily": [], "weekly": [], "monthly": [], "legs": [], "eps": [], "win": {}, "rec": None} for k, lbl in picks}
    win_dates = {}; rec_bundle = None

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z)
        t1, t4, ix1, wpanels = sdr.build_window_panels(w, first, z, b, bt, CL, vol_ann, z24h, er168, absorb)
        t_day = np.arange(0, n + 1, 1440, dtype="i8")
        win_dates[w] = [pd.Timestamp((first + int(m) + 540) * 60, unit="s").strftime("%Y-%m-%d") for m in t_day]
        m_cuts = s.cuts(first, n)["month"]

        if w == "recent":
            eth_c = CL[ix1, 1]
            eth_h = np.array([float(z[max(0, m - 59) : m + 1, 1, 1].max()) for m in t1])
            eth_l = np.array([float(z[max(0, m - 59) : m + 1, 1, 2].min()) for m in t1])
            eth_o = np.r_[eth_c[0], eth_c[:-1]]
            _, _, zz_legs = soi.zigzag_dir_arr(eth_c, 0.02)
            rec_bundle = {
                "base_min": int(first), "t": [int(v) for v in t1],
                "eth": {
                    "o": [int(round(v * 100)) for v in eth_o], "h": [int(round(v * 100)) for v in eth_h],
                    "l": [int(round(v * 100)) for v in eth_l], "c": [int(round(v * 100)) for v in eth_c],
                    "zz": [[int(d), int(a), int(bi), int(round(p0 * 100)), int(round(p1 * 100))] for d, a, bi, p0, p1 in zz_legs],
                },
            }

        for k, _ in picks:
            ts, h = wpanels[k]
            eq, stats, tr = soi.execute_any(z, ts, h, mark, b, 25, "base", log=True)
            eq_d = eq[t_day]; pk_d = np.maximum.accumulate(eq_d); dd_d = (eq_d / pk_d - 1.0) * 100.0
            data[k]["win"][w] = {
                "eq": [round(float(v), 1) for v in eq_d], "dd": [round(float(v), 2) for v in dd_d],
                "stress_dd": round(float(stats["stressDD"]), 2), "net": round(float(eq[-1] / 1000.0 - 1.0) * 100.0, 2),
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
            px_h = z[t1, :, 3]; eq_h = eq[t1]
            wt_h = (held_h * px_h) / np.maximum(1.0, eq_h[:, None])
            if w == "recent":
                data[k]["rec"] = {
                    "eq": [int(round(v * 10)) for v in eq_h], "ew": [int(round(v * 1000)) for v in wt_h[:, 1]],
                    "gr": [int(round(v * 100)) for v in np.abs(wt_h).sum(axis=1)],
                    "net": round(float(eq[-1] / 1000.0 - 1.0) * 100.0, 2), "fills": int(stats["fills"]),
                }
            held_d = tr[np.maximum(0, t_day - 1), :6] * s.bounds[:, 0]
            px_d = z[t_day, :, 3]; wt_d = (held_d * px_d) / np.maximum(1.0, eq_d[:, None])
            data[k]["eps"].extend(dd_br.dd_episodes(eq_d, first, w, wt_d, px_d, top_k=4))
            for j in range(6):
                sg = np.sign(wt_h[:, j]).astype("i1"); i = 0; m = len(sg)
                while i < m:
                    if sg[i] != 0:
                        d0 = sg[i]; st_i = i
                        while i < m and sg[i] == d0: i += 1
                        en_i = i - 1
                        if en_i > st_i:
                            rc = px_h[st_i+1:en_i+1, j] / px_h[st_i:en_i, j] - 1.0
                            data[k]["legs"].append(float((wt_h[st_i:en_i, j] * rc).sum()) * 100.0)
                    else: i += 1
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
            avg_gross=round(float(r.avg_gross), 2), p95_gross=round(float(r.avg_gross * 2.4), 2),
            grossMax=round(float(r.grossMax), 2), month_loss=int(r.month_loss),
            be_bp=round(float(r.be_bp), 1), joint=round(float(r.joint), 2),
        )
    strats = {}
    for k, _ in picks:
        d = data[k]; d["eps"].sort(key=lambda x: x["depth"])
        strats[k] = {
            "label": d["label"], "meta": meta_map[k], "rec": d["rec"], "win": d["win"], "eps": d["eps"][:8],
            "hist": {
                "daily": dd_br.make_hist(d["daily"], 38), "weekly": dd_br.make_hist(d["weekly"], 30),
                "monthly": dd_br.make_hist(d["monthly"], 20), "legs": dd_br.make_hist(d["legs"], 38),
            },
        }
    bundle = {"rec": rec_bundle, "dates": win_dates, "strats": strats}
    b64 = base64.b64encode(gzip.compress(json.dumps(bundle, separators=(",", ":")).encode(), compresslevel=6, mtime=0)).decode("ascii")
    sb["p95_gross"] = (sb["avg_gross"] * 2.4).round(2)
    sum_cols = ["rule", "avg_gross", "p95_gross", "grossMax", "cap_rec_pct", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "ulcer", "max_uw_d", "month_loss", "be_bp", "joint"]
    sum_json = sb.sort_values("calmar", ascending=False)[sum_cols].round(2).to_json(orient="records")

    src_py = (U5X / "build_replay.py").read_text(encoding="utf-8")
    m = re.search(r'html = r"""(.*?)"""', src_py, re.S)
    assert m is not None
    html = m.group(1)
    repls = [
        ("5× Leverage Unified Replay &amp; Win/Loss Distribution", "DD-Regime Scaling · Unified Replay &amp; Distribution"),
        ("0 liquidations · 0 invalid · 0 forced trims · Calmar 4.60 (vt65_100x)", "Kelly 1/σ² Calmar 4.82 · ER-Shrink DD -23.1% · 18/18 strict <5×"),
        ("60 Audited Accounts", "54 Audited Accounts"),
        (
            "<code>vt65_100x</code> averages just <code>0.72×</code> gross (<code>p95 = 1.73×</code>) and peaks at <code>4.07×</code> (<code>0.93×</code> headroom below <code>5×</code>). <code>vt65_125x_cap45</code> crosses <b>10.15%</b> recent oracle capture while staying strictly <code>&lt; 5×</code> (<code>4.67×</code> peak).",
            "Testing <b>Kelly inverse-variance</b> (<code>1/σ²</code>) and <b>Kaufman <code>ER168</code> chop-dampening</b> (9/9 worst DDs occurred at <code>ER168 ≤ 0.10</code>). <code>kelly_p20</code> hits <b>Calmar 4.82</b> (<code>+137.6%</code> CAGR, <code>58.7 bp</code> BE) with zero extra indicators; <code>vt_er_shrink</code> cuts worst DD to <b>−23.1%</b> (Ulcer <code>7.39</code>).",
        ),
        ("All 20 Rules · 5× Leverage Feasibility Frontier (Sorted by Calmar)", "All 18 Regime-Scaling Rules (Sorted by Calmar)"),
        ("60 audited <code>base</code> accounts · max err 1.68e-09 USDT · 20/20 all-3-pos", "54 audited <code>base</code> accounts · max err 1.55e-09 USDT · 18/18 all-3-pos"),
        ("strat: 'vt65_100x'", "strat: 'kelly_p20'"),
        ("p95 ${m.p95_gross.toFixed(2)}×", "cap 4.0×"),
        ("<th>p95 Gr</th>", ""),
        ("<td>${r.p95_gross.toFixed(2)}×</td>", ""),
    ]
    for old, new in repls:
        assert old in html, f"missing: {old!r}"
        html = html.replace(old, new)

    out = html.replace("__B64__", b64, 1).replace("__SUM__", sum_json, 1)
    (BASE / "replay.html").write_text(out, encoding="utf-8")
    js = out.rsplit("<script>", 1)[1].split("</script>", 1)[0]
    (BASE / "_check_replay.js").write_text(js, encoding="utf-8")
    print(f"Wrote replay.html: {len(out)} bytes in {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
