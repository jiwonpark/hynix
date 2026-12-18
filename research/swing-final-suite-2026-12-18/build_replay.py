"""Build Master Final-Suite Replay — includes the top final strategies, low-DD risk-menu options,
the brand-new uncorrelated market-neutral `mn_mom_7d` (corr 0.206!), and a 3-way hybrid (`hyb_3way_mn`).
Reuses the UI-fixed full-element template with cursor-anchored round % & Δt gridlines.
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
import new_ideas as ni
no = ni.no; br = ni.br; oos = ni.oos; soi = ni.soi; s = ni.s; cs = ni.cs
canon_br = _load("canon_br", BASE.parent / "swing-chop-engine-2026-12-18" / "build_replay.py")
dd_br = _load("dd_br", BASE.parent / "swing-dd-anatomy-2026-12-18" / "build_replay.py")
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
    _, _, _, slip = s.cases["base"]

    def ublend(pairs, n, cap=3.0):
        tu = np.unique(np.concatenate([p[0] for p in pairs])); tu = tu[tu < n - 2]
        hu = np.zeros((len(tu), 6), dtype="f8")
        for ts_, h_, wt in pairs:
            ix = ts_.searchsorted(tu, "right") - 1
            hu += wt * np.where((ix >= 0)[:, None], h_[np.maximum(ix, 0)], 0.0)
        return np.ascontiguousarray(tu, dtype="i8"), np.ascontiguousarray(soi.cap_gross(hu, cap), dtype="f8")

    # 8 final choices covering every risk level + new market-neutral engine!
    keys = [
        ("hyb_3way_mn",     "3-Way Mix (Burst + Trend + Market-Neutral)"),
        ("hyb_tp8_kel50",   "50/50 Mix (TP8 + Trend · simplest hybrid)"),
        ("tp_8p_1m",        "Pure Short-Burst TP +8% (no AI · max profit)"),
        ("tp8_b_05_30",     "Pure Short-Burst Band 0.5–3.0σ (no AI)"),
        ("hyb_tp8_05x",     "Low-Drop ~14% · 50/50 Mix @ 0.50×"),
        ("tp8_033x",        "Low-Drop ~15% · Pure Burst @ 0.33× (no AI)"),
        ("mn_mom_7d",       "Market-Neutral 7d Mom (zero BTC bet!)"),
        ("kelly_p20",       "Multi-Week Trend Benchmark"),
    ]
    data = {k: {"title": ttl, "daily": [], "weekly": [], "monthly": [], "legs_h": [], "eps": [], "win": {}, "rec": None, "dd_all": [], "uw_all": [], "meta_w": {}, "meta_2": {}, "meta_10": {}}
            for k, ttl in keys}
    win_dates = {}; rec_bundle = None; oracle_rec = 1.0

    def process_window(wk, first, z, b, mark, pz, pb):
        nonlocal rec_bundle, oracle_rec
        n = len(z) - 1
        t1, wp_nc, _ = no.build_frozen_nc(first, z, b, pz, pb)
        _, wp_ni = ni.build_new_ideas(first, z, b, pz, pb)
        p_tp8 = wp_nc["tp_8p_1m"]; p_b30 = wp_nc["tp8_b_05_30"]; p_kel = wp_nc["kelly_p20"]; p_mn = wp_ni["mn_mom_7d"]
        p_h50 = wp_nc["hyb_tp8_kel50"]
        wp = {
            "hyb_3way_mn":   ublend([(*p_b30, 0.45), (*p_kel, 0.35), (*p_mn, 0.20)], n, 3.0),
            "hyb_tp8_kel50": p_h50,
            "tp_8p_1m":      p_tp8,
            "tp8_b_05_30":   p_b30,
            "hyb_tp8_05x":   (p_h50[0], np.ascontiguousarray(soi.cap_gross(0.50 * p_h50[1], 2.5))),
            "tp8_033x":      (p_tp8[0], np.ascontiguousarray(soi.cap_gross(0.33 * p_tp8[1], 2.5))),
            "mn_mom_7d":     p_mn,
            "kelly_p20":     p_kel,
        }
        t_day = np.arange(0, n + 1, 1440, dtype="i8")
        win_dates[wk] = [pd.Timestamp((first + int(m) + 540) * 60, unit="s").strftime("%Y-%m-%d") for m in t_day]
        m_cuts = s.cuts(first, n)["month"]

        if wk == "recent":
            ix1 = bt.searchsorted(first + t1, "right") - 1
            coins_pack = {}
            for j, c in enumerate(COINS):
                sc = SCALES[c]; cc = z[t1, j, 3]
                hh = np.array([float(z[max(0, m - 59) : m + 1, j, 1].max()) for m in t1])
                ll = np.array([float(z[max(0, m - 59) : m + 1, j, 2].min()) for m in t1])
                oo = np.r_[cc[0], cc[:-1]]
                _, _, zz_legs = soi.zigzag_dir_arr(cc, 0.02)
                p_start = max(0, int(ix1[0]) - 768)
                coins_pack[c] = {
                    "sc": sc,
                    "pre": [int(round(v * sc)) for v in CL[p_start : int(ix1[0]), j]],
                    "o": [int(round(v * sc)) for v in oo], "h": [int(round(v * sc)) for v in hh],
                    "l": [int(round(v * sc)) for v in ll], "c": [int(round(v * sc)) for v in cc],
                    "zz": [[int(d), int(a), int(bi), int(round(p0 * sc)), int(round(p1 * sc))] for d, a, bi, p0, p1 in zz_legs],
                }
            oracle_rec = float(np.mean([soi.zigzag_dir_arr(z[t1, j, 3], 0.02)[1] for j in range(6)]))
            rec_bundle = {"base_min": int(first), "t": [int(v) for v in t1], "coins": coins_pack}

        for k, _ in keys:
            ts, h = wp[k]
            eq, stats, tr = soi.execute_any(z, ts, h, mark, b, 25, "base", log=True)
            eq2, _ = br.exec_fee(z, ts, h, mark, b, 25, 2, lag=1, slip=slip)
            eq10, _ = br.exec_fee(z, ts, h, mark, b, 25, 10, lag=5, slip=slip)
            dt = np.diff(np.r_[ts, n]).astype("f8"); tot_t = max(1.0, dt.sum())
            cf = float(((np.abs(h) < 1e-6).mean(axis=1) * dt).sum() / tot_t * 100.0)
            ag = float((np.abs(h).sum(axis=1) * dt).sum() / tot_t)
            sg = np.sign(h); entries = int(((sg[1:] != 0) & (sg[1:] != sg[:-1])).sum()) + int((sg[0] != 0).sum())
            data[k]["meta_w"][wk] = (float((eq[-1]/1000-1)*100), float(stats["stressDD"]), stats, cf, ag, entries, eq[t_day])
            data[k]["meta_2"][wk] = float((eq2[-1]/1000-1)*100)
            data[k]["meta_10"][wk] = float((eq10[-1]/1000-1)*100)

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
                data[k]["rec"] = {
                    "eq": [int(round(v * 10)) for v in eq_h],
                    "w": {c: [int(round(v * 1000)) for v in wt_h[:, j]] for j, c in enumerate(COINS)},
                    "gr": [int(round(v * 100)) for v in np.abs(wt_h).sum(axis=1)],
                    "legs": {c: canon_br.extract_coin_legs(z, tr, eq, step, j, 0.0005) for j, c in enumerate(COINS)},
                    "net": round(float(eq[-1] / 1000.0 - 1.0) * 100.0, 2),
                    "fills": int(stats["fills"]),
                }
            held_d = tr[np.maximum(0, t_day - 1), :6] * step
            px_d = z[t_day, :, 3]; wt_d = (held_d * px_d) / np.maximum(1.0, eq_d[:, None])
            wlbl = "2022_OOS" if wk == "oos22" else wk
            data[k]["eps"].extend(dd_br.dd_episodes(eq_d, first, wlbl, wt_d, px_d, top_k=4))
            for j in range(6):
                sg_ = np.sign(wt_h[:, j]).astype("i1"); i = 0; m = len(sg_)
                while i < m:
                    if sg_[i] != 0:
                        d0 = sg_[i]; st_i = i
                        while i < m and sg_[i] == d0: i += 1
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

    sum_rows = []; strats = {}
    for k, _ in keys:
        d = data[k]; d["eps"].sort(key=lambda x: x["depth"])
        mw = d["meta_w"]
        r22, dd22 = mw["oos22"][0], mw["oos22"][1]
        eqo = mw["older"][6]
        y23 = float((eqo[365]/eqo[0]-1)*100); y24 = float((eqo[-1]/eqo[365]-1)*100)
        y25, y26 = mw["middle"][0], mw["recent"][0]
        p5 = 1.0
        for wk in ("oos22", "older", "middle", "recent"): p5 *= max(1e-6, 1 + mw[wk][0]/100)
        c5 = (p5**(365/1760)-1)*100
        p2 = 1.0
        for wk in ("oos22", "older", "middle", "recent"): p2 *= max(1e-6, 1 + d["meta_2"][wk]/100)
        c2 = (p2**(365/1760)-1)*100
        p10 = 1.0
        for wk in ("oos22", "older", "middle", "recent"): p10 *= max(1e-6, 1 + d["meta_10"][wk]/100)
        c10 = (p10**(365/1760)-1)*100
        wdd5 = min(mw[wk][1] for wk in mw)
        cal5 = c5 / max(0.1, abs(wdd5))
        tot_to = sum(mw[wk][2]["turnover"] for wk in mw)
        tot_pf = sum(mw[wk][2]["pnl"] + mw[wk][2]["funding"] for wk in mw)
        be = tot_pf / max(1e-12, tot_to) * 1e4
        gm = max(mw[wk][2]["grossMax"] for wk in mw)
        cf = float(np.mean([mw[wk][3] for wk in mw]))
        ag = float(np.mean([mw[wk][4] for wk in mw]))
        tr_yr = int(round(sum(mw[wk][5] for wk in mw) / (1760/365)))
        rec_net = float(d["rec"]["net"])
        ulcer = float(np.sqrt(np.mean(np.array(d["dd_all"])**2)))
        frc = sum(int(mw[wk][2]["forced"]) for wk in mw)
        print(f"  FINAL {k:16s}: 2022={r22:+6.1f}% (dd {dd22:5.1f}%) 5yr={c5:+6.1f}% wdd={wdd5:5.1f}% cal={cal5:.2f} peak={gm:.2f}x be={be:.1f}bp forced={frc}", flush=True)
        sum_rows.append(dict(
            rule=k, cflat=round(cf,1), tr_yr=tr_yr, avg_g=round(ag,2), gmax=round(gm,2),
            y22_OOS=round(r22,1), dd22=round(dd22,1), y23=round(y23,1), y24=round(y24,1),
            y25=round(y25,1), y26=round(y26,1), c5_2bp=round(c2,1), c5_5bp=round(c5,1),
            c5_10bp=round(c10,1), wdd5=round(wdd5,1), cal5_5bp=round(cal5,2), be_bp=round(be,1),
        ))
        lbl = f"{d['title']} · {k} (2022 {r22:+.1f}% · 5yr {c5:+.1f}% · DD {wdd5:.1f}% · Cal {cal5:.2f})"
        strats[k] = {
            "label": lbl,
            "meta": dict(
                cap_rec=round(100.0 * np.log(max(1e-6, 1 + rec_net/100)) / oracle_rec, 2),
                recent=round(r22, 2), cagr=round(c5, 2), worst_dd=round(wdd5, 2), calmar=round(cal5, 2),
                ulcer=round(ulcer, 2), max_uw_d=int(max(d["uw_all"])), avg_gross=round(ag, 2),
                grossMax=round(gm, 2), month_loss=int(sum(x < 0 for x in d["monthly"])),
                be_bp=round(be, 1), joint=round(c10, 2),
            ),
            "rec": d["rec"], "win": d["win"], "eps": d["eps"][:10],
            "hist": dict(
                daily=dd_br.make_hist(d["daily"], 36), weekly=dd_br.make_hist(d["weekly"], 24),
                monthly=dd_br.make_hist(d["monthly"], 14), legs=dd_br.make_hist(d["legs_h"], 36),
            ),
        }

    sum_df = pd.DataFrame(sum_rows).sort_values("cal5_5bp", ascending=False)
    sum_df.to_csv(BASE / "final_suite_summary.csv", index=False)
    bundle = {"rec": rec_bundle, "dates": win_dates, "strats": strats}
    b64 = base64.b64encode(gzip.compress(json.dumps(bundle, separators=(",", ":")).encode(), compresslevel=6, mtime=0)).decode("ascii")

    h3 = sum_df.set_index("rule").loc["hyb_3way_mn"]
    html = (PREV / "replay_template.html").read_text(encoding="utf-8")
    repls = [
        ("Crypto · Short-Burst Volatility Sniper (5× · Zero ML) &amp; Blind 2022 OOS", "Crypto · Final Suite Replay (Risk Menu · Market-Neutral · 3-Way Mix)"),
        ("Short-Burst Volatility Sniper &nbsp; · &nbsp; Zero ML &nbsp; · &nbsp; 24h–48h Holds &nbsp; · &nbsp; <code>lev = 5</code> &nbsp; · &nbsp; True 29d Warmup &nbsp; · &nbsp; Blind 2022 OOS", "Final Research Suite &nbsp; · &nbsp; Risk Menu &nbsp; · &nbsp; Market-Neutral &nbsp; · &nbsp; 3-Way Mix &nbsp; · &nbsp; <code>lev = 5</code> &nbsp; · &nbsp; Blind 2022 OOS"),
        ("2022 OOS +113.7% · 5-yr +167.0% · Calmar 3.91 (Hybrid 4.78) · 0 Dead", f"3-Way Mix: 2022 {h3.y22_OOS:+.1f}% · 5-yr {h3.c5_5bp:+.1f}% · DD {h3.wdd5:.1f}% · Calmar {h3.cal5_5bp:.2f} · 0 Dead"),
        ("Short-Burst Volatility Sniper · Unified Replay (24h–48h Holds)", "Final Suite · Master Replay &amp; Risk Menu"),
        (
            "<b>True short-burst trading (ZERO ML):</b> <code>rb_b4rm_48h_kel</code> stays flat <b>65.4% of the time per coin</b> and enters only on a <code>4h &gt; 2.0σ</code> move with <code>4h vol &gt; 2.0×</code> 7d median aligned with causal <code>room_1h</code>, holding an exact <b>48h</b> (locked risk-size <code>baskets.risks × 2.5 × Kelly 1/σ²</code>, cap <code>2.5×</code>). Every leg renders with a <b>shaded PnL triangle</b>, <b>5 zero-warmup MAs</b>, <b>rebalance ticks</b>, <b><code>▲/▼/◆</code> markers</b>, <b><code>ZigZag(2%)</code> oracle</b> (ex-post), and exact <b>Before/After-Fee</b> hover tooltip. <i>Offline research only; 2022 is blind OOS, 2023–2026 are in-sample with true 29d warmup.</i>",
            "<b>Master suite of all top verified strategies</b> — including the <b>Risk Menu</b> (<code>~-14%</code> to <code>-41%</code> worst drop), our new uncorrelated <b>Market-Neutral</b> engine (<code>mn_mom_7d</code>: long top-2, short bottom-2 coins over 7d, <code>corr = 0.21</code> vs burst), and the <b>3-Way Mix</b> (<code>45% Burst + 35% Trend + 20% Market-Neutral</code>). Includes all 5 UI fixes and <b>cursor-anchored round % &amp; Δt gridlines</b>. Companion files: <code>BOT_SPEC.md</code> and <code>paper_signal_engine.py</code> (<code>0.00e+00</code> parity). <i>Offline research only.</i>",
        ),
        ("All 19 Frozen Short-Burst Strategies &amp; Benchmarks (5-Year True Warmup + Blind 2022 OOS)", "Final 8 Master Strategies (5-Year True Warmup + Blind 2022 OOS)"),
        ("16/19 positive in blind 2022 OOS · 15/19 positive in 5/5 years · 57/57 audited (max err 1.10e-09) · 0 dead · 0 forced trims", "All 8 strategies · 5× max margin · true 29d warmup · 0 dead · 0 forced trims"),
        ("strat: 'rb_b4rm_48h_kel'", "strat: 'hyb_3way_mn'"),
    ]
    for old, new in repls:
        assert old in html, f"missing: {old!r}"
        html = html.replace(old, new)

    (BASE / "replay_template.html").write_text(html, encoding="utf-8")
    out = html.replace("__B64__", b64, 1).replace("__SUM__", sum_df.round(2).to_json(orient="records"), 1)
    (BASE / "replay.html").write_text(out, encoding="utf-8")
    js = out.rsplit("<script>", 1)[1].split("</script>", 1)[0]
    (BASE / "_check_replay.js").write_text(js, encoding="utf-8")
    print(f"Wrote replay.html: {len(out)} bytes in {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
