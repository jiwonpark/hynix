"""Build Surge/Purge NN & BTC Order-Flow Replay — includes the new #1 all-time 5-Way Mix + BTC
Order-Flow (`hyb_5way_ofi`: Calmar 6.45, +132.4%/yr), the new #1 pure zero-ML standalone
(`tp8_btcofi_scl`: +263.8%/yr, Calmar 6.29, +169.6% in 2022), plus the best strict walk-forward
ML models (`tp8_sz_r48_lr`, `tp8_sz_tb_lr`, `b4h_dir_gb`; flat 0% in 2022 training fold, 100% OOS
in 2023-2026). Reuses the canonical template WITH the compounding bar chart & all 5 UI fixes.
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
sys.path.insert(0, str(BASE.parent / "swing-directionality-regime-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-hyperion-ma-align-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-burst-nochase-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-final-suite-2026-12-18"))
import dir_oos as do
import ma_align_oos as mo
import ma_align_scan as ms
no = do.no; br = do.br; oos = do.oos; soi = do.soi; s = do.s; cs = do.cs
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


def btc_ofi4_on_t1(b, pb, t1):
    warm = len(pb); off1 = 672
    b_all = np.concatenate((pb, b))
    t1a = np.arange(int(t1[0]) + warm - off1 * 60, int(t1[-1]) + warm + 1, 60, dtype="i8")
    st1 = int(t1a[0]) - 59
    bb = b_all[st1 - 1 : st1 - 1 + len(t1a) * 60].reshape(len(t1a), 60, 6, 4)
    sqv = (bb[:, :, 0, 0] * bb[:, :, 0, 1]).sum(axis=1)
    bqv = (bb[:, :, 0, 2] * bb[:, :, 0, 3]).sum(axis=1)
    b4 = pd.Series(bqv).rolling(4, min_periods=1).sum().to_numpy()
    s4 = pd.Series(sqv).rolling(4, min_periods=1).sum().to_numpy()
    return ((b4 - s4) / np.maximum(b4 + s4, 1e-6))[off1:]


def main():
    t0 = time.time()
    bt, CL, _, _, _, _, _, _ = soi.load_hourly()
    step = s.bounds[:, 0]
    _, _, _, slip = s.cases["base"]

    oof = dict(np.load(BASE / "oof_preds.npz"))
    wa, ta_m, ja_c = oof["wa"], oof["ta_m"], oof["ja_c"]
    a_r48_lr, a_tb_lr = oof["a_r48_lr"], oof["a_tb_lr"]
    wb, tb_m, jb_c, b_gb = oof["wb"], oof["tb_m"], oof["jb_c"], oof["b_gb"]

    keys = [
        ("hyb_5way_ofi",    "5-Way Mix + BTC Order-Flow (#1 Calmar 6.45)"),
        ("hyb_5way_trio",   "Prior #1 · 5-Way Mix (-19.6% DD · Cal 6.42)"),
        ("tp8_btcofi_scl",  "Burst +8% + BTC Order-Flow Scale (#1 Pure · 0 ML)"),
        ("tp8_btcofi_pos",  "Burst +8% + BTC Order-Flow > 0 (0-param · 0 ML)"),
        ("tp_8p_1m",        "Prior Pure Burst +8% (0 ML)"),
        ("b4_sh_brd_1m",    "Burst +8% + 6-Coin Breadth Size (0 ML)"),
        ("tp8_sz_r48_lr",   "ML: Burst × LogReg 48h Prob (OOS 23–26; 22=flat)"),
        ("tp8_sz_tb_lr",    "ML: Burst × LogReg TB 0.576 AUC (OOS 23–26; 22=flat)"),
        ("b4h_dir_gb",      "ML: Every-4h 3-Class HistGB (OOS 23–26; 22=flat)"),
        ("kelly_p20",       "Multi-Week Trend Benchmark (kelly_p20)"),
    ]
    data = {k: {"title": ttl, "daily": [], "weekly": [], "monthly": [], "legs_h": [], "eps": [], "win": {}, "rec": None, "dd_all": [], "uw_all": [], "meta_w": {}, "meta_2": {}, "meta_10": {}}
            for k, ttl in keys}
    win_dates = {}; rec_bundle = None; oracle_rec = 1.0
    w_to_idx = {"oos22": 0, "older": 1, "middle": 2, "recent": 3}

    def process_window(wk, first, z, b, mark, pz, pb):
        nonlocal rec_bundle, oracle_rec
        wi = w_to_idx[wk]; n = len(z) - 1; warm = len(pb); off1 = 672
        t1, wp_do = do.build_frozen(first, z, b, pz, pb)
        t1_map = {int(m): i for i, m in enumerate(t1)}; Mw = len(t1)

        z_all = np.concatenate((pz[:-1], z))
        t1a = np.arange(int(t1[0]) + warm - off1 * 60, int(t1[-1]) + warm + 1, 60, dtype="i8")
        st1 = int(t1a[0]) - 59
        zb = z_all[st1:st1+len(t1a)*60].reshape(len(t1a), 60, 6, 6)
        c1 = zb[:, -1, :, 3]; qv1 = zb[:, :, :, 5].sum(axis=1); del zb
        r1_all = oos.calc_risks_exact(z_all, t1a); del z_all
        r1_l, r1_s = r1_all[off1:, :, 0], r1_all[off1:, :, 1]
        room1 = np.sign(np.round(r1_l - r1_s, 10)).astype("i1")
        ret1 = np.vstack([np.zeros((1, 6)), c1[1:]/c1[:-1]-1.0])
        v1 = np.maximum(pd.DataFrame(ret1).rolling(168, min_periods=24).std().to_numpy(), 0.001)
        va = np.maximum(0.15, v1 * np.sqrt(8760.0)).mean(axis=1)
        kel1 = np.clip((0.65 / va) ** 2.0, 0.10, 2.0)[off1:]
        kel_l, kel_s = r1_l * 2.5 * kel1[:, None], r1_s * 2.5 * kel1[:, None]
        ret4 = np.vstack([np.zeros((4, 6)), c1[4:]/c1[:-4]-1.0])
        z4 = ret4 / (v1 * 2.0); qm1 = pd.DataFrame(qv1).rolling(168, min_periods=24).median().to_numpy()
        qr4 = pd.DataFrame(qv1).rolling(4, min_periods=1).sum().to_numpy() / np.maximum(4.0 * qm1, 1e-6)
        b_raw = np.where((np.abs(z4) > 2.0) & (qr4 > 2.0), np.sign(ret4), 0)[off1:].astype("i1")
        tp8_d = np.where(b_raw == room1, b_raw, 0).astype("i1")
        e48 = ms.ema(c1, 48); v24 = np.maximum(v1 * np.sqrt(24.0), 0.005)
        ext48 = tp8_d * (c1[off1:]/e48[off1:]-1.0) / v24[off1:]
        b30_d = np.where((tp8_d != 0) & (ext48 >= 0.5) & (ext48 <= 3.0), tp8_d, 0).astype("i1")

        bofi = btc_ofi4_on_t1(b, pb, t1)[:, None]
        bofi_al = bofi * np.sign(tp8_d)
        scl = np.clip(1.0 + 3.0 * bofi_al, 0.35, 1.50)

        def sim1(tr, sc=None):
            wm = np.where(tr > 0, kel_l, kel_s)
            if sc is not None: wm = wm * sc
            return mo.hold_fixed_1m_tp(t1, tr, wm, 48, z, tp_pct=0.08, cap=2.5)

        p_ofi = sim1(tp8_d, scl)
        p_pos = sim1(np.where(bofi_al > 0, tp8_d, 0).astype("i1"))
        p_b30_ofi = sim1(b30_d, scl)
        p_kel = wp_do["kelly_p20"]; p_mn = wp_do["mn_mom_7d"]; p_rib = wp_do["rib_mn_72h"]; p_dir = wp_do["dir_mn_1d14_72"]

        flat = (t1[:1].copy(), np.zeros((1, 6), dtype="f8"))
        if wi >= 1:
            pr_lr = np.full((Mw, 6), np.nan); ptb_lr = np.full((Mw, 6), np.nan)
            for idx in np.where(wa == wi)[0]:
                ii = t1_map.get(int(ta_m[idx]))
                if ii is not None:
                    jj = int(ja_c[idx]); pr_lr[ii, jj] = a_r48_lr[idx]; ptb_lr[ii, jj] = a_tb_lr[idx]
            gb_b = np.full((Mw, 6), np.nan)
            for idx in np.where(wb == wi)[0]:
                ii = t1_map.get(int(tb_m[idx]))
                if ii is not None: gb_b[ii, int(jb_c[idx])] = b_gb[idx]
            tb_tr = np.where(np.abs(gb_b) >= 0.12, np.sign(gb_b), 0).astype("i1")
            p_lr48 = sim1(tp8_d, np.nan_to_num(np.clip((pr_lr - 0.36)/0.18, 0.25, 1.55), nan=1.0))
            p_lrtb = sim1(tp8_d, np.nan_to_num(np.clip((ptb_lr - 0.32)/0.20, 0.25, 1.55), nan=1.0))
            p_gb = mo.hold_fixed_1m_tp(t1, tb_tr, np.where(tb_tr > 0, kel_l*0.6, kel_s*0.6), 48, z, tp_pct=0.08, cap=2.5)
        else:
            p_lr48 = p_lrtb = p_gb = flat

        wp = {
            "hyb_5way_ofi":   mo.ublend([(*p_b30_ofi, 0.40), (*p_kel, 0.30), (*p_mn, 0.10), (*p_rib, 0.10), (*p_dir, 0.10)], n, 3.0),
            "hyb_5way_trio":  wp_do["hyb_5way_trio"],
            "tp8_btcofi_scl": p_ofi,
            "tp8_btcofi_pos": p_pos,
            "tp_8p_1m":       wp_do["tp_8p_1m"],
            "b4_sh_brd_1m":   wp_do["b4_sh_brd_1m"],
            "tp8_sz_r48_lr":  p_lr48,
            "tp8_sz_tb_lr":   p_lrtb,
            "b4h_dir_gb":     p_gb,
            "kelly_p20":      p_kel,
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

    ml_keys = {"tp8_sz_r48_lr", "tp8_sz_tb_lr", "b4h_dir_gb"}
    sum_rows = []; strats = {}
    for k, _ in keys:
        d = data[k]; d["eps"].sort(key=lambda x: x["depth"])
        mw = d["meta_w"]
        r22, dd22 = mw["oos22"][0], mw["oos22"][1]
        eqo = mw["older"][6]
        y23 = float((eqo[365]/eqo[0]-1)*100); y24 = float((eqo[-1]/eqo[365]-1)*100)
        y25, y26 = mw["middle"][0], mw["recent"][0]
        wks = ("older", "middle", "recent") if k in ml_keys else ("oos22", "older", "middle", "recent")
        span_d = 1395.0 if k in ml_keys else 1760.0
        p5 = 1.0
        for wk in wks: p5 *= max(1e-6, 1 + mw[wk][0]/100)
        c5 = (p5**(365/span_d)-1)*100
        p2 = 1.0
        for wk in wks: p2 *= max(1e-6, 1 + d["meta_2"][wk]/100)
        c2 = (p2**(365/span_d)-1)*100
        p10 = 1.0
        for wk in wks: p10 *= max(1e-6, 1 + d["meta_10"][wk]/100)
        c10 = (p10**(365/span_d)-1)*100
        wdd5 = min(mw[wk][1] for wk in wks)
        cal5 = c5 / max(0.1, abs(wdd5))
        tot_to = sum(mw[wk][2]["turnover"] for wk in wks)
        tot_pf = sum(mw[wk][2]["pnl"] + mw[wk][2]["funding"] for wk in wks)
        be = tot_pf / max(1e-12, tot_to) * 1e4
        gm = max(mw[wk][2]["grossMax"] for wk in wks)
        cf = float(np.mean([mw[wk][3] for wk in wks]))
        ag = float(np.mean([mw[wk][4] for wk in wks]))
        tr_yr = int(round(sum(mw[wk][5] for wk in wks) / (span_d/365)))
        rec_net = float(d["rec"]["net"])
        ulcer = float(np.sqrt(np.mean(np.array(d["dd_all"])**2)))
        frc = sum(int(mw[wk][2]["forced"]) for wk in wks)
        tag = "4yOOS" if k in ml_keys else "5yr  "
        print(f"  FINAL {k:16s} [{tag}]: 2022={r22:+6.1f}% cagr={c5:+6.1f}% wdd={wdd5:5.1f}% cal={cal5:.2f} peak={gm:.2f}x be={be:.1f}bp forced={frc}", flush=True)
        sum_rows.append(dict(
            rule=k, cflat=round(cf,1), tr_yr=tr_yr, avg_g=round(ag,2), gmax=round(gm,2),
            y22_OOS=round(r22,1), dd22=round(dd22,1), y23=round(y23,1), y24=round(y24,1),
            y25=round(y25,1), y26=round(y26,1), c5_2bp=round(c2,1), c5_5bp=round(c5,1),
            c5_10bp=round(c10,1), wdd5=round(wdd5,1), cal5_5bp=round(cal5,2), be_bp=round(be,1),
        ))
        lbl = f"{d['title']} · {k} ({'4yOOS' if k in ml_keys else '5yr'} {c5:+.1f}% · DD {wdd5:.1f}% · Cal {cal5:.2f})"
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
    sum_df.to_csv(BASE / "replay_summary.csv", index=False)
    bundle = {"rec": rec_bundle, "dates": win_dates, "strats": strats}
    b64 = base64.b64encode(gzip.compress(json.dumps(bundle, separators=(",", ":")).encode(), compresslevel=6, mtime=0)).decode("ascii")

    ho = sum_df.set_index("rule").loc["hyb_5way_ofi"]
    html = (PREV / "replay_template.html").read_text(encoding="utf-8")
    repls = [
        ("Crypto · Short-Burst Volatility Sniper (5× · Zero ML) &amp; Blind 2022 OOS", "Crypto · Surge NN &amp; BTC Order-Flow Replay (Calmar 6.45)"),
        ("Short-Burst Volatility Sniper &nbsp; · &nbsp; Zero ML &nbsp; · &nbsp; 24h–48h Holds &nbsp; · &nbsp; <code>lev = 5</code> &nbsp; · &nbsp; True 29d Warmup &nbsp; · &nbsp; Blind 2022 OOS", "Surge NN &amp; Order Flow &nbsp; · &nbsp; 55 Features &nbsp; · &nbsp; Walk-Forward OOS &nbsp; · &nbsp; <code>lev = 5</code>"),
        ("2022 OOS +113.7% · 5-yr +167.0% · Calmar 3.91 (Hybrid 4.78) · 0 Dead", f"5-Way + OFI: 2022 {ho.y22_OOS:+.1f}% · 5-yr {ho.c5_5bp:+.1f}% · DD {ho.wdd5:.1f}% · Calmar {ho.cal5_5bp:.2f} · 0 Dead"),
        ("Short-Burst Volatility Sniper · Unified Replay (24h–48h Holds)", "Surge/Purge NN &amp; Order-Flow · Unified Replay"),
        (
            "<b>True short-burst trading (ZERO ML):</b> <code>rb_b4rm_48h_kel</code> stays flat <b>65.4% of the time per coin</b> and enters only on a <code>4h &gt; 2.0σ</code> move with <code>4h vol &gt; 2.0×</code> 7d median aligned with causal <code>room_1h</code>, holding an exact <b>48h</b> (locked risk-size <code>baskets.risks × 2.5 × Kelly 1/σ²</code>, cap <code>2.5×</code>). Every leg renders with a <b>shaded PnL triangle</b>, <b>5 zero-warmup MAs</b>, <b>rebalance ticks</b>, <b><code>▲/▼/◆</code> markers</b>, <b><code>ZigZag(2%)</code> oracle</b> (ex-post), and exact <b>Before/After-Fee</b> hover tooltip. <i>Offline research only; 2022 is blind OOS, 2023–2026 are in-sample with true 29d warmup.</i>",
            "<b>55-feature surge/purge NN study (1m order flow, volume, candle shape, funding &amp; regime; strict expanding walk-forward):</b> Biggest discovery was a <b>1-line zero-ML rule</b> — scaling bursts by Bitcoin's 4h aggressive taker buy–sell imbalance (<code>btc_ofi4</code>): <b><code>tp8_btcofi_scl</code> hit <code>+263.8%/yr</code> (<code>Calmar 6.29</code>, <code>2022 +169.6%</code>)</b>, and <b><code>hyb_5way_ofi</code> hit <code>Calmar 6.45</code> (<code>+132.4%/yr</code>, <code>-20.5%</code> DD, <code>2.13×</code> peak)</b>. Among ML models, <code>LogReg</code> beat the <code>MLP</code> neural net (<code>0.576</code> OOS AUC on triple-barrier). <i>Note: ML rows (<code>tp8_sz_*</code>, <code>b4h_dir_gb</code>) are flat <code>0%</code> in 2022 (initial train fold) and show 4-yr OOS (2023–2026) CAGR/Calmar.</i>",
        ),
        ("All 19 Frozen Short-Burst Strategies &amp; Benchmarks (5-Year True Warmup + Blind 2022 OOS)", "Top 10 Order-Flow &amp; ML Strategies (5-Yr; ML rows = 4-Yr OOS 2023–2026)"),
        ("16/19 positive in blind 2022 OOS · 15/19 positive in 5/5 years · 57/57 audited (max err 1.10e-09) · 0 dead · 0 forced trims", "All 10 strategies · 5× max margin · true 29d warmup · 0 dead · 0 forced trims"),
        ("strat: 'rb_b4rm_48h_kel'", "strat: 'hyb_5way_ofi'"),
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
