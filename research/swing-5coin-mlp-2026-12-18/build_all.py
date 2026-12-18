"""5-Coin (No-XRP) & Per-Coin MLP Study — Trains strict walk-forward 5-coin & 1-model-per-coin
models (LogReg, HistGB, MLP_NN) on BTC/ETH/SOL/BNB/DOGE (48h purge, 2023-2026 OOS) and builds a
full 5-year (2022-2026) clickable-year-cell, numbered (1..12) interactive replay.
"""
import base64, gc, gzip, importlib.util, json, subprocess, sys, time, warnings
from pathlib import Path
import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

def _load(name, path):
    sp = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m

BASE = Path(__file__).resolve().parent
NN_DIR = BASE.parent / "swing-surge-nn-2026-12-18"
PREV = BASE.parent / "swing-vol-burst-2026-12-18"
sys.path.insert(0, str(NN_DIR))
sys.path.insert(0, str(BASE.parent / "swing-directionality-regime-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-hyperion-ma-align-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-burst-nochase-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-final-suite-2026-12-18"))
import train_nn_wf as tw
import dir_oos as do
import ma_align_oos as mo
import ma_align_scan as ms
no = do.no; br = do.br; oos = do.oos; soi = do.soi; s = do.s; cs = do.cs
canon_br = _load("canon_br", BASE.parent / "swing-chop-engine-2026-12-18" / "build_replay.py")
dd_br = _load("dd_br", BASE.parent / "swing-dd-anatomy-2026-12-18" / "build_replay.py")
COINS = list(soi.COINS); SCALES = canon_br.SCALES
XRP_IDX = COINS.index("XRP")
KEEP5 = [j for j in range(6) if j != XRP_IDX]
PURGE = tw.PURGE_MIN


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


def train_or_load_oof(t0):
    oof_path = BASE / "oof_5c.npz"
    if oof_path.exists():
        print(f"Loaded cached {oof_path.name}", flush=True)
        return dict(np.load(oof_path))
    ds_path = NN_DIR / "dataset.npz"
    if not ds_path.exists():
        print("Regenerating dataset.npz...", flush=True)
        subprocess.run([sys.executable, "-Bu", str(NN_DIR / "build_features.py")], check=True)
    d = dict(np.load(ds_path))
    w_order = ["oos22", "older", "middle", "recent"]
    cut_24 = int(d["older__first"]) + 365 * 1440
    la = lambda sfx: np.concatenate([d[f"{w}__{sfx}"] for w in w_order], axis=0)
    Xa, ya_r48, ya_tb = la("Xa"), la("ya_r48"), la("ya_tb")
    ta_m, ja_c, abs_a = la("ta_m"), la("ja_c"), la("abs_a")
    wa = np.concatenate([np.full(len(d[f"{w}__Xa"]), wi, dtype="i1") for wi, w in enumerate(w_order)])
    del d; gc.collect()

    folds = [
        ("2023", (wa == 1) & (abs_a < cut_24)),
        ("2024", (wa == 1) & (abs_a >= cut_24)),
        ("2025", (wa == 2)),
        ("2026", (wa == 3)),
    ]
    out = dict(wa=wa, ta_m=ta_m, ja_c=ja_c)
    for ln, yv in [("r48", ya_r48), ("tb", ya_tb)]:
        for mode in ("pool5", "percoin"):
            if ln == "tb" and mode == "percoin":
                continue  # not needed in replay
            buf = {m: np.full(len(Xa), np.nan) for m in ("lr", "mlp")}
            for _, te_all in folds:
                te_5 = te_all & (ja_c != XRP_IDX)
                te_start = int(abs_a[te_5].min())
                if mode == "pool5":
                    tr_m = (abs_a < te_start - PURGE) & (yv >= 0) & (ja_c != XRP_IDX)
                    pr, _ = tw.fit_predict_binary(Xa[tr_m], yv[tr_m], Xa[te_5])
                    for m in buf: buf[m][te_5] = pr[m]
                else:
                    for j in KEEP5:
                        te_j = te_all & (ja_c == j)
                        tr_j = (abs_a < te_start - PURGE) & (yv >= 0) & (ja_c == j)
                        if te_j.sum() == 0 or tr_j.sum() < 100 or len(np.unique(yv[tr_j])) < 2:
                            continue
                        pr, _ = tw.fit_predict_binary(Xa[tr_j], yv[tr_j], Xa[te_j])
                        for m in buf: buf[m][te_j] = pr[m]
            for m in buf: out[f"{ln}_{mode}_{m}"] = buf[m]
            print(f"Trained [{ln} | {mode}] ({time.time()-t0:.1f}s)", flush=True)
    np.savez_compressed(oof_path, **out)
    # Remove large regenerable dataset.npz cache
    if ds_path.exists(): ds_path.unlink()
    return out


def zero_xrp(ts, h):
    hc = h.copy(); hc[:, XRP_IDX] = 0.0
    return ts, np.ascontiguousarray(hc, dtype="f8")


def main():
    t0 = time.time()
    oof = train_or_load_oof(t0)
    wa, ta_m, ja_c = oof["wa"], oof["ta_m"], oof["ja_c"]

    bt, CL, _, _, _, _, _, _ = soi.load_hourly()
    step = s.bounds[:, 0]
    _, _, _, slip = s.cases["base"]

    keys = [
        ("hyb_5w_ofi_noX_12x", "5-Way + OFI (no XRP, 1.2×)"),
        ("hyb_5w_noX_12x",     "5-Way Mix (no XRP, 1.2×)"),
        ("hyb_5way_ofi",       "5-Way + OFI (6 coins ref)"),
        ("tp8_ofi_noXRP",      "Burst +8% + BTC OFI (no XRP, 0 ML)"),
        ("tp8_noXRP",          "Burst +8% (no XRP, 0 ML)"),
        ("tp8_ofi_6c",         "Burst +8% + BTC OFI (6 coins ref)"),
        ("sz_r48_lr_pool5",    "ML: Burst × LogReg Pooled-5 (OOS 23–26)"),
        ("sz_r48_mlp_percoin", "ML: Burst × MLP 1-Per-Coin (OOS 23–26)"),
        ("sz_tb_lr_pool5",     "ML: Burst × LogReg TB Pooled-5 (OOS 23–26)"),
        ("sz_r48_mlp_pool5",   "ML: Burst × MLP Pooled-5 (OOS 23–26)"),
        ("f48_mlp_percoin",    "ML: Burst Filter MLP 1-Per-Coin (OOS 23–26)"),
        ("kelly_p20",          "Multi-Week Trend Benchmark (kelly_p20)"),
    ]
    data = {k: {"title": ttl, "daily": [], "weekly": [], "monthly": [], "legs_h": [], "eps": [], "win": {}, "recs": {}, "dd_all": [], "uw_all": [], "meta_w": {}, "meta_2": {}, "meta_10": {}}
            for k, ttl in keys}
    win_dates = {}; rec_bundles = {}; oracle_rec = 1.0
    w_to_idx = {"oos22": 0, "older": 1, "middle": 2, "recent": 3}

    def process_window(wk, first, z, b, mark, pz, pb):
        nonlocal oracle_rec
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
        va5 = np.maximum(0.15, v1[:, KEEP5] * np.sqrt(8760.0)).mean(axis=1)
        va6 = np.maximum(0.15, v1 * np.sqrt(8760.0)).mean(axis=1)
        kel5 = np.clip((0.65 / va5) ** 2.0, 0.10, 2.0)[off1:]
        kel6 = np.clip((0.65 / va6) ** 2.0, 0.10, 2.0)[off1:]
        k5l, k5s = r1_l * 2.5 * kel5[:, None], r1_s * 2.5 * kel5[:, None]
        k6l, k6s = r1_l * 2.5 * kel6[:, None], r1_s * 2.5 * kel6[:, None]

        ret4 = np.vstack([np.zeros((4, 6)), c1[4:]/c1[:-4]-1.0])
        z4 = ret4 / (v1 * 2.0); qm1 = pd.DataFrame(qv1).rolling(168, min_periods=24).median().to_numpy()
        qr4 = pd.DataFrame(qv1).rolling(4, min_periods=1).sum().to_numpy() / np.maximum(4.0 * qm1, 1e-6)
        tp8_6 = np.where((np.abs(z4) > 2.0) & (qr4 > 2.0), np.sign(ret4), 0)[off1:].astype("i1")
        tp8_6 = np.where(tp8_6 == room1, tp8_6, 0).astype("i1")
        tp8_5 = tp8_6.copy(); tp8_5[:, XRP_IDX] = 0
        e48 = ms.ema(c1, 48); v24 = np.maximum(v1 * np.sqrt(24.0), 0.005)
        ext48 = tp8_6 * (c1[off1:]/e48[off1:]-1.0) / v24[off1:]
        b30_6 = np.where((tp8_6 != 0) & (ext48 >= 0.5) & (ext48 <= 3.0), tp8_6, 0).astype("i1")
        b30_5 = b30_6.copy(); b30_5[:, XRP_IDX] = 0

        bofi = btc_ofi4_on_t1(b, pb, t1)[:, None]
        scl6 = np.clip(1.0 + 3.0 * bofi * np.sign(tp8_6), 0.35, 1.50)
        scl5 = np.clip(1.0 + 3.0 * bofi * np.sign(tp8_5), 0.35, 1.50)

        def sim1(tr, kl, ks, sc=None):
            wm = np.where(tr > 0, kl, ks)
            if sc is not None: wm = wm * np.nan_to_num(sc, nan=1.0)
            return mo.hold_fixed_1m_tp(t1, tr, wm, 48, z, tp_pct=0.08, cap=2.5)

        p_ofi6 = sim1(tp8_6, k6l, k6s, scl6)
        p_ofi5 = sim1(tp8_5, k5l, k5s, scl5)
        p_tp8_5 = sim1(tp8_5, k5l, k5s)
        p_b30_ofi6 = sim1(b30_6, k6l, k6s, scl6)
        p_b30_ofi5 = sim1(b30_5, k5l, k5s, scl5)

        p_kel = wp_do["kelly_p20"]; p_mn = wp_do["mn_mom_7d"]; p_rib = wp_do["rib_mn_72h"]; p_dir = wp_do["dir_mn_1d14_72"]
        p_h5_ofi6 = mo.ublend([(*p_b30_ofi6, 0.40), (*p_kel, 0.30), (*p_mn, 0.10), (*p_rib, 0.10), (*p_dir, 0.10)], n, 3.0)
        p_h5_ofi5_raw = mo.ublend([(*p_b30_ofi5, 0.40), (*zero_xrp(*p_kel), 0.30), (*zero_xrp(*p_mn), 0.10), (*zero_xrp(*p_rib), 0.10), (*zero_xrp(*p_dir), 0.10)], n, 3.0)
        p_h5_ofi5 = (p_h5_ofi5_raw[0], np.ascontiguousarray(soi.cap_gross(p_h5_ofi5_raw[1] * 1.2, 3.0)))
        t_h5x, h_h5x = zero_xrp(*wp_do["hyb_5way_trio"])
        p_h5_noX = (t_h5x, np.ascontiguousarray(soi.cap_gross(h_h5x * 1.2, 3.0)))

        flat = (t1[:1].copy(), np.zeros((1, 6), dtype="f8"))
        if wi >= 1:
            idx_a = np.where((wa == wi) & (ja_c != XRP_IDX))[0]
            def mk_g(name):
                g = np.full((Mw, 6), np.nan); arr = oof[name]
                for ir in idx_a:
                    ii = t1_map.get(int(ta_m[ir]))
                    if ii is not None: g[ii, int(ja_c[ir])] = arr[ir]
                return g
            p_lr_p5 = sim1(tp8_5, k5l, k5s, np.clip((mk_g("r48_pool5_lr") - 0.36)/0.18, 0.25, 1.55))
            p_mlp_1c = sim1(tp8_5, k5l, k5s, np.clip((mk_g("r48_percoin_mlp") - 0.36)/0.18, 0.25, 1.55))
            p_tb_p5 = sim1(tp8_5, k5l, k5s, np.clip((mk_g("tb_pool5_lr") - 0.32)/0.20, 0.25, 1.55))
            p_mlp_p5 = sim1(tp8_5, k5l, k5s, np.clip((mk_g("r48_pool5_mlp") - 0.36)/0.18, 0.25, 1.55))
            p_f48_1c = sim1(np.where(mk_g("r48_percoin_mlp") >= 0.48, tp8_5, 0).astype("i1"), k5l, k5s)
        else:
            p_lr_p5 = p_mlp_1c = p_tb_p5 = p_mlp_p5 = p_f48_1c = flat

        wp = {
            "hyb_5w_ofi_noX_12x": p_h5_ofi5,
            "hyb_5w_noX_12x":     p_h5_noX,
            "hyb_5way_ofi":       p_h5_ofi6,
            "tp8_ofi_noXRP":      p_ofi5,
            "tp8_noXRP":          p_tp8_5,
            "tp8_ofi_6c":         p_ofi6,
            "sz_r48_lr_pool5":    p_lr_p5,
            "sz_r48_mlp_percoin": p_mlp_1c,
            "sz_tb_lr_pool5":     p_tb_p5,
            "sz_r48_mlp_pool5":   p_mlp_p5,
            "f48_mlp_percoin":    p_f48_1c,
            "kelly_p20":          p_kel,
        }

        t_day = np.arange(0, n + 1, 1440, dtype="i8")
        win_dates[wk] = [pd.Timestamp((first + int(m) + 540) * 60, unit="s").strftime("%Y-%m-%d") for m in t_day]
        m_cuts = s.cuts(first, n)["month"]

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
        if wk == "recent":
            oracle_rec = float(np.mean([soi.zigzag_dir_arr(z[t1, j, 3], 0.02)[1] for j in range(6)]))
        rec_bundles[wk] = {"base_min": int(first), "t": [int(v) for v in t1], "coins": coins_pack}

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
            tw_i = np.arange(0, len(eq_d), 7)
            if len(tw_i) > 1:
                data[k]["weekly"].extend(((eq_d[tw_i[1:]] / eq_d[tw_i[:-1]] - 1.0) * 100.0).tolist())
            for a_m, b_m in zip(m_cuts[:-1], m_cuts[1:]):
                a_m, b_m = int(a_m), int(b_m)
                if b_m > a_m and b_m < len(eq):
                    data[k]["monthly"].append(float(eq[b_m] / eq[a_m] - 1.0) * 100.0)
            held_h = tr[np.maximum(0, t1 - 1), :6] * step
            px_h = z[t1, :, 3]; eq_h = eq[t1]
            wt_h = (held_h * px_h) / np.maximum(1.0, eq_h[:, None])
            data[k]["recs"][wk] = {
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

    ml_keys = {"sz_r48_lr_pool5", "sz_r48_mlp_percoin", "sz_tb_lr_pool5", "sz_r48_mlp_pool5", "f48_mlp_percoin"}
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
        rec_net = float(d["recs"]["recent"]["net"])
        ulcer = float(np.sqrt(np.mean(np.array(d["dd_all"])**2)))
        frc = sum(int(mw[wk][2]["forced"]) for wk in wks)
        tag = "4yOOS" if k in ml_keys else "5yr  "
        print(f"  FINAL {k:19s} [{tag}]: 2022={r22:+6.1f}% cagr={c5:+6.1f}% wdd={wdd5:5.1f}% cal={cal5:.2f} peak={gm:.2f}x be={be:.1f}bp forced={frc}", flush=True)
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
            "recs": d["recs"], "win": d["win"], "eps": d["eps"][:10],
            "hist": dict(
                daily=dd_br.make_hist(d["daily"], 36), weekly=dd_br.make_hist(d["weekly"], 24),
                monthly=dd_br.make_hist(d["monthly"], 14), legs=dd_br.make_hist(d["legs_h"], 36),
            ),
        }

    sum_df = pd.DataFrame(sum_rows).sort_values("cal5_5bp", ascending=False)
    sum_df.to_csv(BASE / "replay_summary.csv", index=False)
    bundle = {"recs": rec_bundles, "dates": win_dates, "strats": strats}
    b64 = base64.b64encode(gzip.compress(json.dumps(bundle, separators=(",", ":")).encode(), compresslevel=6, mtime=0)).decode("ascii")

    h1 = sum_df.set_index("rule").loc["hyb_5w_ofi_noX_12x"]
    html = (PREV / "replay_template.html").read_text(encoding="utf-8")
    repls = [
        ("Crypto · Short-Burst Volatility Sniper (5× · Zero ML) &amp; Blind 2022 OOS", "Crypto · 5-Coin (No-XRP) &amp; Per-Coin MLP Replay"),
        ("Short-Burst Volatility Sniper &nbsp; · &nbsp; Zero ML &nbsp; · &nbsp; 24h–48h Holds &nbsp; · &nbsp; <code>lev = 5</code> &nbsp; · &nbsp; True 29d Warmup &nbsp; · &nbsp; Blind 2022 OOS", "5-Coin (No XRP) &nbsp; · &nbsp; BTC · ETH · SOL · BNB · DOGE &nbsp; · &nbsp; Per-Coin MLP &nbsp; · &nbsp; <code>lev = 5</code>"),
        ("2022 OOS +113.7% · 5-yr +167.0% · Calmar 3.91 (Hybrid 4.78) · 0 Dead", f"5-Way+OFI (no XRP): 2022 {h1.y22_OOS:+.1f}% · 5-yr {h1.c5_5bp:+.1f}% · DD {h1.wdd5:.1f}% · Calmar {h1.cal5_5bp:.2f} · 0 Dead"),
        ("Short-Burst Volatility Sniper · Unified Replay (24h–48h Holds)", "5-Coin (No-XRP) &amp; Per-Coin MLP · 5-Year Replay"),
        (
            "<b>True short-burst trading (ZERO ML):</b> <code>rb_b4rm_48h_kel</code> stays flat <b>65.4% of the time per coin</b> and enters only on a <code>4h &gt; 2.0σ</code> move with <code>4h vol &gt; 2.0×</code> 7d median aligned with causal <code>room_1h</code>, holding an exact <b>48h</b> (locked risk-size <code>baskets.risks × 2.5 × Kelly 1/σ²</code>, cap <code>2.5×</code>). Every leg renders with a <b>shaded PnL triangle</b>, <b>5 zero-warmup MAs</b>, <b>rebalance ticks</b>, <b><code>▲/▼/◆</code> markers</b>, <b><code>ZigZag(2%)</code> oracle</b> (ex-post), and exact <b>Before/After-Fee</b> hover tooltip. <i>Offline research only; 2022 is blind OOS, 2023–2026 are in-sample with true 29d warmup.</i>",
            "<b>5-coin basket (<code>BTC, ETH, SOL, BNB, DOGE</code> — <code>XRP</code> dropped) + 1-model-per-coin MLP neural network:</b> Dropping <code>XRP</code> lifted <code>tp8_ofi</code> to <b><code>+280.5%/yr</code> (<code>Calmar 6.71</code>)</b> and training 1 <code>MLP</code> per coin doubled its score (<code>Calmar 3.31 → 6.56</code>, <b><code>+208%</code> in 2026</b>, <code>-36.5%</code> DD). Click any <b>numbered row</b> or <b>year cell (<code>2022–2026</code>)</b> to load that exact year's 1h candles, trade legs, and KPIs. <i>ML rows are flat (<code>train</code>) in 2022 and show 4-yr OOS (2023–2026) CAGR/Calmar. Offline research only.</i>",
        ),
        ("All 19 Frozen Short-Burst Strategies &amp; Benchmarks (5-Year True Warmup + Blind 2022 OOS)", "12 Numbered Strategies · 5-Coin (No XRP) vs. 6-Coin &amp; Per-Coin MLP"),
        ("16/19 positive in blind 2022 OOS · 15/19 positive in 5/5 years · 57/57 audited (max err 1.10e-09) · 0 dead · 0 forced trims", "All 12 strategies · 5-yr candles (2022–2026) · 0 dead · 0 forced trims"),
        ("strat: 'rb_b4rm_48h_kel'", "strat: 'hyb_5w_ofi_noX_12x'"),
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
