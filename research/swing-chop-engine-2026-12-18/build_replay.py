"""Build unified replay.html for swing-chop-engine-2026-12-18 reusing the verified swing-5x-unified template."""
import base64, gzip, json, re, sys, time
from pathlib import Path
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
U5X = BASE.parent / "swing-5x-unified-2026-12-18"
sys.path.insert(0, str(BASE))
import carry_blend as cb
sys.path.insert(0, str(BASE.parent / "swing-dd-anatomy-2026-12-18"))
import build_replay as dd_br

soi = cb.soi; s = soi.s; sdr = cb.sdr


def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()
    er168, _ = sdr.compute_regime_features(CL)

    picks = [
        ("kel20_c14_033", "Cleanest 3-Engine · kel20_c14_033 (Calmar 5.67 · +161.8% · DD -28.5%)"),
        ("kel20_c21_050", "#1 Calmar · kel20_c21_050 (Calmar 6.01 · +173.9% · DD -28.9%)"),
        ("vter_c14_050", "Best DD Cut · vter_c14_050 (DD -25.9% · Ulcer 7.69 · Calmar 5.19)"),
        ("kel20_c14_050_half", "Low-DD 0.5× · kel20_c14_050_half (DD -16.5% · Max UW 154d · Calmar 4.20)"),
        ("kel20_c14_050", "14d Carry 0.5 · kel20_c14_050 (Calmar 5.52 · +171.0% · 14 lose blk)"),
        ("kel20_c14_050_iv", "Inv-Vol Carry · kel20_c14_050_iv (Calmar 5.45 · Ulcer 8.70)"),
        ("kel20_c7_033", "7d Carry 0.33 · kel20_c7_033 (Mid +57.5% · Calmar 5.02)"),
        ("kelly_p20", "2-Engine Baseline · kelly_p20 (Calmar 4.82 · +137.6% · DD -28.5%)"),
    ]
    data = {k: {"label": lbl, "daily": [], "weekly": [], "monthly": [], "legs": [], "eps": [], "win": {}, "rec": None} for k, lbl in picks}
    win_dates = {}; rec_bundle = None

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z)
        t1, t4, ix1, wpanels = cb.build_blend_panels(w, first, z, b, bt, CL, vol_ann, z24h, er168)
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
            avg_gross=round(float(r.avg_gross), 2), p95_gross=0.0,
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
    sum_cols = ["rule", "avg_gross", "grossMax", "cap_rec_pct", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "ulcer", "max_uw_d", "month_loss", "be_bp", "joint"]
    sum_json = sb.sort_values("calmar", ascending=False)[sum_cols].round(2).to_json(orient="records")

    src_py = (U5X / "build_replay.py").read_text(encoding="utf-8")
    m = re.search(r'html = r"""(.*?)"""', src_py, re.S)
    assert m is not None
    html = m.group(1)
    repls = [
        ("5× Leverage Unified Replay &amp; Win/Loss Distribution", "3-Engine (Room + Endpoint + Funding Carry) · Unified Replay"),
        ("0 liquidations · 0 invalid · 0 forced trims · Calmar 4.60 (vt65_100x)", "Calmar 6.01 @ 4.15× · Max UW 154d @ 0.5× · 20/20 strict <5×"),
        (
            "<code>vt65_100x</code> averages just <code>0.72×</code> gross (<code>p95 = 1.73×</code>) and peaks at <code>4.07×</code> (<code>0.93×</code> headroom below <code>5×</code>). <code>vt65_125x_cap45</code> crosses <b>10.15%</b> recent oracle capture while staying strictly <code>&lt; 5×</code> (<code>4.67×</code> peak).",
            "Adding <b>dollar-neutral cross-sectional funding-rate carry</b> (<code>corr = 0.14</code>, zero ML, zero BTC beta, <code>+27.0%</code> across the 4 worst DD spans). <code>kel20_c14_033</code> shrinks all 4 worst DD spans (<b>Calmar 5.67</b>, <code>+161.8%</code> CAGR, <code>−28.5%</code> DD); <code>kel20_c21_050</code> hits <b>Calmar 6.01</b>; <code>kel20_c14_050_half</code> cuts max underwater to <b>154d</b> (<code>−16.5%</code> DD).",
        ),
        ("All 20 Rules · 5× Leverage Feasibility Frontier (Sorted by Calmar)", "All 20 3-Engine Carry Blends (Sorted by Calmar)"),
        ("max err 1.68e-09 USDT", "max err 2.62e-09 USDT"),
        ("Compare baseline (<code>vt65_100x</code>)", "Compare baseline (<code>kelly_p20</code>)"),
        ("strat: 'vt65_100x'", "strat: 'kel20_c14_033'"),
        ("DB.strats['vt65_100x']", "DB.strats['kelly_p20']"),
        ("S.strat !== 'vt65_100x'", "S.strat !== 'kelly_p20'"),
        ("vs vt65_100x", "vs kelly_p20"),
        ("vt65_100x ${cd.eq", "kelly_p20 ${cd.eq"),
        ("5× Gross (Avg / p95 / Peak)", "5× Gross (Avg / Peak)"),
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
