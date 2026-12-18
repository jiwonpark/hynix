"""Build TP/SL Experiment Unified Replay — reuses the full-element template WITH
cursor-anchored dynamic % & Δt gridlines from swing-vol-burst-2026-12-18/replay_template.html.
"""
import base64, gc, gzip, importlib.util, json, sys, time
from pathlib import Path
import numpy as np
import pandas as pd

def _load(name, path):
    sp = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m

BASE = Path(__file__).resolve().parent
PREV = BASE.parent / "swing-vol-burst-2026-12-18"
sys.path.insert(0, str(BASE))
import tpsl_oos as to
canon_br = _load("canon_br", BASE.parent / "swing-chop-engine-2026-12-18" / "build_replay.py")
dd_br = _load("dd_br", BASE.parent / "swing-dd-anatomy-2026-12-18" / "build_replay.py")
oos = to.oos; soi = to.soi; s = to.s; cs = to.cs
COINS = soi.COINS; SCALES = canon_br.SCALES


def max_uw_days(eq_d):
    pk = -1.0; cur = 0; best = 0
    for v in eq_d:
        if v >= pk: pk = float(v); cur = 0
        else:
            cur += 1
            if cur > best: best = cur
    return best


def main():
    t0 = time.time()
    bt, CL, _, _, _, _, _, _ = soi.load_hourly()
    step = s.bounds[:, 0]

    picks = [
        ("tp_8p_1m", "#1 TP +8% (re-entry) · 0 ML (2022 OOS +145.9% · 5yr +236.4% · Calmar 5.70)"),
        ("tp_5.0s_1m", "Vol-Scaled TP +5σ (re-entry) · 0 ML (5yr +221.6% · BE 49.1 bp · Calmar 5.49)"),
        ("tp_12p_1m", "TP +12% (re-entry) · 0 ML (2022 OOS +132.5% · 5yr +219.0% · DD -40.3% · Calmar 5.43)"),
        ("hyb_tp12h6_kel50", "50/50 Hybrid (TP12+Half6h + kelly_p20) · (DD -26.0% · 5yr +138.1% · Calmar 5.32)"),
        ("tp_10p_1m_lock", "Pure TP +10% (No Re-entry Lock) · 0 ML (2022 OOS +85.3% · 5yr +199.8% · Calmar 4.98)"),
        ("tp12_half6_05x", "Low-DD 0.5× (TP12+Half6h) · 0 ML (DD -20.5% · 1.57× peak · Calmar 3.71)"),
        ("base_48h", "Sparse 48h Baseline (No TP/SL) · 0 ML (2022 OOS +120.0% · 5yr +181.3% · Calmar 4.34)"),
        ("kelly_p20", "Multi-Week Benchmark · kelly_p20 (2022 OOS +43.6% · 5yr +89.2% · Calmar 3.12)"),
    ]

    data = {k: {"label": lbl, "daily": [], "weekly": [], "monthly": [], "legs_h": [], "eps": [], "win": {}, "rec": None, "dd_all": [], "uw_all": []}
            for k, lbl in picks}
    win_dates = {}; rec_bundle = None; oracle_rec = 1.0

    def process_window(wk, first, z, b, mark, pz, pb):
        nonlocal rec_bundle, oracle_rec
        n = len(z) - 1
        t1, wp = to.build_all_panels(first, z, b, pz, pb)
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

        for k, _ in picks:
            ts, h = wp[k]
            eq, stats, tr = soi.execute_any(z, ts, h, mark, b, 25, "base", log=True)
            eq_d = eq[t_day]; pk_d = np.maximum.accumulate(eq_d); dd_d = (eq_d / pk_d - 1.0) * 100.0
            data[k]["win"][wk] = {
                "eq": [round(float(v), 1) for v in eq_d], "dd": [round(float(v), 2) for v in dd_d],
                "stress_dd": round(float(stats["stressDD"]), 2), "net": round(float(eq[-1] / 1000.0 - 1.0) * 100.0, 2),
            }
            data[k]["dd_all"].extend(dd_d.tolist())
            data[k]["uw_all"].append(max_uw_days(eq_d))
            data[k]["daily"].extend(((eq_d[1:] / eq_d[:-1] - 1.0) * 100.0).tolist())
            tw = np.arange(0, len(eq_d), 7)
            if len(tw) > 1:
                data[k]["weekly"].extend(((eq_d[tw[1:]] / eq_d[tw[:-1]] - 1.0) * 100.0).tolist())
            for a_m, b_m in zip(m_cuts[:-1], m_cuts[1:]):
                a_m, b_m = int(a_m), int(b_m)
                if b_m > a_m and b_m < len(eq):
                    data[k]["monthly"].append(float(eq[b_m] / eq[a_m] - 1.0) * 100.0)

            held_h = tr[np.maximum(0, t1 - 1), :6] * step
            px_h = z[t1, :, 3]; eq_h = eq[t1]
            wt_h = (held_h * px_h) / np.maximum(1.0, eq_h[:, None])

            if wk == "recent":
                wt_map = {c: [int(round(v * 1000)) for v in wt_h[:, j]] for j, c in enumerate(COINS)}
                legs_map = {c: canon_br.extract_coin_legs(z, tr, eq, step, j, 0.0005) for j, c in enumerate(COINS)}
                data[k]["rec"] = {
                    "eq": [int(round(v * 10)) for v in eq_h],
                    "w": wt_map,
                    "gr": [int(round(v * 100)) for v in np.abs(wt_h).sum(axis=1)],
                    "legs": legs_map,
                    "net": round(float(eq[-1] / 1000.0 - 1.0) * 100.0, 2),
                    "fills": int(stats["fills"]),
                }
                if k in ("tp_8p_1m", "base_48h"):
                    tot_l = sum(len(v) for v in legs_map.values())
                    sf = sum(x[6] for v in legs_map.values() for x in v)
                    sc_ = sum(x[7] for v in legs_map.values() for x in v)
                    durs = [(x[2] - x[1]) / 60.0 for v in legs_map.values() for x in v if x[11] == 0]
                    wins = sum(1 for v in legs_map.values() for x in v if (x[5] + x[6] - x[7]) > 0)
                    print(f"  {k:12s} recent legs: {tot_l} (win {wins}/{tot_l}={100*wins/max(1,tot_l):.1f}%, med {np.median(durs):.1f}h, mean {np.mean(durs):.1f}h) | fund={sf:.2f} (stats={stats['funding']:.2f}) | fee={sc_:.2f} (stats={stats['commissions']:.2f})", flush=True)

            held_d = tr[np.maximum(0, t_day - 1), :6] * step
            px_d = z[t_day, :, 3]; wt_d = (held_d * px_d) / np.maximum(1.0, eq_d[:, None])
            wlbl = "2022_OOS" if wk == "oos22" else wk
            data[k]["eps"].extend(dd_br.dd_episodes(eq_d, first, wlbl, wt_d, px_d, top_k=4))
            for j in range(6):
                sg = np.sign(wt_h[:, j]).astype("i1"); i = 0; m = len(sg)
                while i < m:
                    if sg[i] != 0:
                        d0 = sg[i]; st_i = i
                        while i < m and sg[i] == d0: i += 1
                        en_i = i - 1
                        if en_i > st_i:
                            rc = px_h[st_i+1:en_i+1, j] / px_h[st_i:en_i, j] - 1.0
                            data[k]["legs_h"].append(float((wt_h[st_i:en_i, j] * rc).sum()) * 100.0)
                    else: i += 1
        print(f"packed {wk} ({time.time()-t0:.1f}s)", flush=True)

    f22, z22, b22, m22, pz22, pb22 = oos.load_archive_slice("2022-01-01", 365, 29)
    process_window("oos22", f22, z22, b22, m22, pz22, pb22)
    del z22, b22, m22, pz22, pb22; gc.collect()

    for w, first, z in s.accounts():
        mark = s.prices(w, len(z) - 1); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        process_window(w, first, z, b, mark, pz, pb)
        del z, mark, b, pz, pb; gc.collect()

    sdf = pd.read_csv(BASE / "tpsl_5yr_oos_summary.csv").set_index("rule")
    strats = {}
    for k, _ in picks:
        d = data[k]; d["eps"].sort(key=lambda x: x["depth"])
        row = sdf.loc[k]
        rec_net = float(d["rec"]["net"])
        ulcer = float(np.sqrt(np.mean(np.array(d["dd_all"]) ** 2)))
        strats[k] = {
            "label": d["label"],
            "meta": {
                "cap_rec": round(100.0 * np.log(max(1e-6, 1.0 + rec_net / 100.0)) / oracle_rec, 2),
                "recent": round(float(row["y22_OOS"]), 2),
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
    sum_df = pd.read_csv(BASE / "tpsl_5yr_oos_summary.csv").sort_values("cal5_5bp", ascending=False)
    sum_json = sum_df.round(2).to_json(orient="records")

    html = (PREV / "replay_template.html").read_text(encoding="utf-8")
    repls = [
        ("Crypto · Short-Burst Volatility Sniper (5× · Zero ML) &amp; Blind 2022 OOS", "Crypto · Short-Burst TP/SL &amp; MAE/MFE Study (5× · Zero ML · Blind 2022 OOS)"),
        ("Short-Burst Volatility Sniper &nbsp; · &nbsp; Zero ML &nbsp; · &nbsp; 24h–48h Holds &nbsp; · &nbsp; <code>lev = 5</code> &nbsp; · &nbsp; True 29d Warmup &nbsp; · &nbsp; Blind 2022 OOS", "MAE/MFE Data-Driven TP/SL Study &nbsp; · &nbsp; Zero ML &nbsp; · &nbsp; Sparse Holds (No Drift Rebal) &nbsp; · &nbsp; <code>lev = 5</code> &nbsp; · &nbsp; Blind 2022 OOS"),
        ("2022 OOS +113.7% · 5-yr +167.0% · Calmar 3.91 (Hybrid 4.78) · 0 Dead", "2022 OOS +145.9% · 5-yr +236.4% · Calmar 5.70 · 27/27 5/5 Yrs Pos · 0 Dead"),
        ("Short-Burst Volatility Sniper · Unified Replay (24h–48h Holds)", "Short-Burst TP / SL &amp; MAE/MFE Experiment · Unified Replay"),
        (
            "<b>True short-burst trading (ZERO ML):</b> <code>rb_b4rm_48h_kel</code> stays flat <b>65.4% of the time per coin</b> and enters only on a <code>4h &gt; 2.0σ</code> move with <code>4h vol &gt; 2.0×</code> 7d median aligned with causal <code>room_1h</code>, holding an exact <b>48h</b> (locked risk-size <code>baskets.risks × 2.5 × Kelly 1/σ²</code>, cap <code>2.5×</code>). Every leg renders with a <b>shaded PnL triangle</b>, <b>5 zero-warmup MAs</b>, <b>rebalance ticks</b>, <b><code>▲/▼/◆</code> markers</b>, <b><code>ZigZag(2%)</code> oracle</b> (ex-post), and exact <b>Before/After-Fee</b> hover tooltip. <i>Offline research only; 2022 is blind OOS, 2023–2026 are in-sample with true 29d warmup.</i>",
            "<b>Data-driven TP/SL from 1,458 1-minute leg paths (2023–2026, ZERO ML):</b> Two real gains survived blind 2022 OOS: (1) <b>sparse event-only holds</b> (no hourly drift-rebalancing) lifted <code>base_48h</code> Calmar <code>3.91 → 4.34</code> (<code>BE 41.1 → 48.2 bp</code>); (2) <b>blow-off TP (+8% / +10% / +12% / +5σ) + fresh re-entry</b> locks profit on dead spikes and refreshes the 48h clock on real cascades, hitting <b>Calmar 5.70</b> (<code>+236.4%</code> 5-yr CAGR, <code>+145.9%</code> blind 2022 OOS). Standalone SLs and trailing stops hurt Calmar because stopped legs bounce back (<code>E[rem] &gt; 0</code>). Hover any chart for <b>cursor-anchored round % &amp; Δt gridlines</b>. <i>Offline research only; 2022 is blind OOS, 2023–2026 in-sample.</i>",
        ),
        ("All 19 Frozen Short-Burst Strategies &amp; Benchmarks (5-Year True Warmup + Blind 2022 OOS)", "All 27 Frozen TP/SL/TSL/Time-Stop Rules &amp; Benchmarks (5-Year True Warmup + Blind 2022 OOS)"),
        ("16/19 positive in blind 2022 OOS · 15/19 positive in 5/5 years · 57/57 audited (max err 1.10e-09) · 0 dead · 0 forced trims", "27/27 positive in blind 2022 OOS · 27/27 positive in 5/5 years · 81/81 audited (max err 1.54e-09) · 0 dead · 0 forced · 0 brakes"),
        ("strat: 'rb_b4rm_48h_kel'", "strat: 'tp_8p_1m'"),
    ]
    for old, new in repls:
        assert old in html, f"missing: {old!r}"
        html = html.replace(old, new)

    (BASE / "replay_template.html").write_text(html, encoding="utf-8")
    out = html.replace("__B64__", b64, 1).replace("__SUM__", sum_json, 1)
    (BASE / "replay.html").write_text(out, encoding="utf-8")
    js = out.rsplit("<script>", 1)[1].split("</script>", 1)[0]
    (BASE / "_check_replay.js").write_text(js, encoding="utf-8")
    print(f"Wrote replay.html: {len(out)} bytes (b64={len(b64)}) in {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
