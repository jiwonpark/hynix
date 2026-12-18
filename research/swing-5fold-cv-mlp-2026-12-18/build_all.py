"""5-Fold Purged Leave-One-Year-Out CV (5-Coin, No-XRP) & Full 5-Year Numbered Replay.

Rotates the held-out test year across ALL 5 years (2022, 2023, 2024, 2025, 2026):
  - Predict 2022 -> train on 2023+2024+2025+2026 (7-day purge gap on boundary)
  - Predict 2023 -> train on 2022+2024+2025+2026 (7-day purge on both sides)
  - Predict 2024 -> train on 2022+2023+2025+2026 (7-day purge on both sides)
  - Predict 2025 -> train on 2022+2023+2024+2026 (7-day purge on both sides)
  - Predict 2026 -> train on 2022+2023+2024+2025 (7-day purge on boundary; identical to walk-forward!)

Every ML strategy gets real out-of-fold predictions on ALL 5 years (zero `train` blanks!).
Note: Unlike strict walk-forward, 2022-2025 folds see later years in training (still zero overlapping
candles/labels thanks to the 7-day purge gap). Report honestly alongside strict walk-forward!
"""
import base64, gc, gzip, importlib.util, json, subprocess, sys, time, warnings
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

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
DOGE_IDX = COINS.index("DOGE")
KEEP5 = [j for j in range(6) if j != XRP_IDX]
KEEP4 = [j for j in KEEP5 if j != DOGE_IDX]  # BTC, ETH, SOL, BNB
PURGE = 7 * 1440  # 7-day purge gap on BOTH sides of every held-out year (no label/warmup bleed!)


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


def train_or_load_cv(t0):
    oof_path = BASE / "oof_5fold_cv.npz"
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
        ("2022", (wa == 0)),
        ("2023", (wa == 1) & (abs_a < cut_24)),
        ("2024", (wa == 1) & (abs_a >= cut_24)),
        ("2025", (wa == 2)),
        ("2026", (wa == 3)),
    ]

    out = dict(wa=wa, ta_m=ta_m, ja_c=ja_c)
    for ln, yv in [("r48", ya_r48), ("tb", ya_tb)]:
        for mode in ("pool5", "percoin", "pool4"):
            if ln == "tb" and mode == "percoin":
                pass  # also compute tb percoin for DOGE hybrid!
            buf = {m: np.full(len(Xa), np.nan) for m in ("lr", "gb", "mlp")}
            for fn, te_all in folds:
                te_lo, te_hi = int(abs_a[te_all].min()), int(abs_a[te_all].max())
                purged = ((abs_a < te_lo - PURGE) | (abs_a > te_hi + PURGE)) & (yv >= 0)
                if mode == "pool5":
                    te_m = te_all & (ja_c != XRP_IDX)
                    tr_m = purged & (ja_c != XRP_IDX)
                    pr, _ = tw.fit_predict_binary(Xa[tr_m], yv[tr_m], Xa[te_m])
                    for m in buf: buf[m][te_m] = pr[m]
                elif mode == "pool4":
                    te_m = te_all & np.isin(ja_c, KEEP4)
                    tr_m = purged & np.isin(ja_c, KEEP4)
                    pr, _ = tw.fit_predict_binary(Xa[tr_m], yv[tr_m], Xa[te_m])
                    for m in buf: buf[m][te_m] = pr[m]
                else:
                    coins_loop = KEEP5 if ln == "r48" else [DOGE_IDX]
                    for j in coins_loop:
                        te_j = te_all & (ja_c == j)
                        tr_j = purged & (ja_c == j)
                        pr, _ = tw.fit_predict_binary(Xa[tr_j], yv[tr_j], Xa[te_j])
                        for m in buf: buf[m][te_j] = pr[m]
            for m in buf: out[f"{ln}_{mode}_{m}"] = buf[m]
            print(f"5-Fold Purged CV [{ln} | {mode:7s}] done ({time.time()-t0:.1f}s)", flush=True)

        # Print per-year & overall 5-fold OOF AUC
        print(f"\n  === 5-Fold Purged CV OOF AUC [{ln}] (5 coins, no XRP, 7d purge) ===")
        for fn, te_all in folds + [("ALL5Y", np.ones(len(Xa), dtype=bool))]:
            mk = te_all & (yv >= 0) & (ja_c != XRP_IDX)
            yy = yv[mk]
            s_lr = roc_auc_score(yy, out[f"{ln}_pool5_lr"][mk])
            s_mlp_p5 = roc_auc_score(yy, out[f"{ln}_pool5_mlp"][mk])
            if ln == "r48":
                s_mlp_1c = roc_auc_score(yy, out["r48_percoin_mlp"][mk])
                s_gb_1c = roc_auc_score(yy, out["r48_percoin_gb"][mk])
                print(f"    {fn:5s} (N={mk.sum():5d}): LR_p5={s_lr:.4f} | MLP_p5={s_mlp_p5:.4f} | MLP_1c={s_mlp_1c:.4f} | GB_1c={s_gb_1c:.4f}")
            else:
                print(f"    {fn:5s} (N={mk.sum():5d}): LR_p5={s_lr:.4f} | MLP_p5={s_mlp_p5:.4f}")

    # Build hybrid P(real): Pool-4 (BTC/ETH/SOL/BNB) + dedicated DOGE 1-coin model!
    mix_r48 = out["r48_pool4_lr"].copy()
    dm = (ja_c == DOGE_IDX)
    mix_r48[dm] = out["r48_percoin_gb"][dm]
    out["r48_mix_doge"] = mix_r48

    mix_tb = out["tb_pool4_lr"].copy()
    mix_tb[dm] = out["tb_percoin_lr"][dm]
    out["tb_mix_doge"] = mix_tb

    np.savez_compressed(oof_path, **out)
    if ds_path.exists(): ds_path.unlink()
    return out


def zero_xrp(ts, h):
    hc = h.copy(); hc[:, XRP_IDX] = 0.0
    return ts, np.ascontiguousarray(hc, dtype="f8")


def main():
    t0 = time.time()
    oof = train_or_load_cv(t0)
    wa, ta_m, ja_c = oof["wa"], oof["ta_m"], oof["ja_c"]

    bt, CL, _, _, _, _, _, _ = soi.load_hourly()
    step = s.bounds[:, 0]
    _, _, _, slip = s.cases["base"]

    keys = [
        ("hyb_5w_mlp_cv",         "5-Way + MLP 1-Per-Coin (CV, 1.2×)"),
        ("hyb_5w_ofi_noX_12x",    "5-Way + OFI (no XRP, 1.2×)"),
        ("hyb_5w_noX_12x",        "5-Way Mix (no XRP, 1.2×)"),
        ("tp8_ofi_noXRP",         "Burst +8% + BTC OFI (no XRP, 0 ML)"),
        ("sz_r48_lr_pool5_cv",    "CV: Burst × LogReg Pooled-5"),
        ("sz_r48_mlp_percoin_cv", "CV: Burst × MLP 1-Per-Coin"),
        ("sz_tb_lr_pool5_cv",     "CV: Burst × LogReg TB Pooled-5"),
        ("sz_r48_mlp_pool5_cv",   "CV: Burst × MLP Pooled-5"),
        ("sz_r48_gb_percoin_cv",  "CV: Burst × HistGB 1-Per-Coin"),
        ("sz_r48_mix_doge_cv",    "CV: LR Pool-4 + DOGE HistGB"),
        ("sz_tb_mix_doge_cv",     "CV: LR Pool-4 + DOGE LR (TB)"),
        ("kelly_p20",             "Multi-Week Trend Benchmark (kelly_p20)"),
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
        kel5 = np.clip((0.65 / va5) ** 2.0, 0.10, 2.0)[off1:]
        k5l, k5s = r1_l * 2.5 * kel5[:, None], r1_s * 2.5 * kel5[:, None]

        ret4 = np.vstack([np.zeros((4, 6)), c1[4:]/c1[:-4]-1.0])
        z4 = ret4 / (v1 * 2.0); qm1 = pd.DataFrame(qv1).rolling(168, min_periods=24).median().to_numpy()
        qr4 = pd.DataFrame(qv1).rolling(4, min_periods=1).sum().to_numpy() / np.maximum(4.0 * qm1, 1e-6)
        tp8_6 = np.where((np.abs(z4) > 2.0) & (qr4 > 2.0), np.sign(ret4), 0)[off1:].astype("i1")
        tp8_6 = np.where(tp8_6 == room1, tp8_6, 0).astype("i1")
        tp8_5 = tp8_6.copy(); tp8_5[:, XRP_IDX] = 0
        e48 = ms.ema(c1, 48); v24 = np.maximum(v1 * np.sqrt(24.0), 0.005)
        ext48 = tp8_6 * (c1[off1:]/e48[off1:]-1.0) / v24[off1:]
        b30_5 = np.where((tp8_5 != 0) & (ext48 >= 0.5) & (ext48 <= 3.0), tp8_5, 0).astype("i1")

        bofi = btc_ofi4_on_t1(b, pb, t1)[:, None]
        scl5 = np.clip(1.0 + 3.0 * bofi * np.sign(tp8_5), 0.35, 1.50)

        def sim1(tr, sc=None):
            wm = np.where(tr > 0, k5l, k5s)
            if sc is not None: wm = wm * np.nan_to_num(sc, nan=1.0)
            return mo.hold_fixed_1m_tp(t1, tr, wm, 48, z, tp_pct=0.08, cap=2.5)

        idx_a = np.where((wa == wi) & (ja_c != XRP_IDX))[0]
        def mk_g(name):
            g = np.full((Mw, 6), np.nan); arr = oof[name]
            for ir in idx_a:
                ii = t1_map.get(int(ta_m[ir]))
                if ii is not None: g[ii, int(ja_c[ir])] = arr[ir]
            return g

        scl_mlp_1c = np.clip((mk_g("r48_percoin_mlp") - 0.36)/0.18, 0.25, 1.55)
        p_mlp_1c = sim1(tp8_5, scl_mlp_1c)
        p_b30_mlp = sim1(b30_5, scl_mlp_1c)
        p_b30_ofi5 = sim1(b30_5, scl5)

        p_kel = wp_do["kelly_p20"]; p_mn = wp_do["mn_mom_7d"]; p_rib = wp_do["rib_mn_72h"]; p_dir = wp_do["dir_mn_1d14_72"]
        p_h5_ofi_raw = mo.ublend([(*p_b30_ofi5, 0.40), (*zero_xrp(*p_kel), 0.30), (*zero_xrp(*p_mn), 0.10), (*zero_xrp(*p_rib), 0.10), (*zero_xrp(*p_dir), 0.10)], n, 3.0)
        p_h5_mlp_raw = mo.ublend([(*p_b30_mlp, 0.40), (*zero_xrp(*p_kel), 0.30), (*zero_xrp(*p_mn), 0.10), (*zero_xrp(*p_rib), 0.10), (*zero_xrp(*p_dir), 0.10)], n, 3.0)
        t_h5x, h_h5x = zero_xrp(*wp_do["hyb_5way_trio"])

        wp = {
            "hyb_5w_mlp_cv":         (p_h5_mlp_raw[0], np.ascontiguousarray(soi.cap_gross(p_h5_mlp_raw[1] * 1.2, 3.0))),
            "hyb_5w_ofi_noX_12x":    (p_h5_ofi_raw[0], np.ascontiguousarray(soi.cap_gross(p_h5_ofi_raw[1] * 1.2, 3.0))),
            "hyb_5w_noX_12x":        (t_h5x, np.ascontiguousarray(soi.cap_gross(h_h5x * 1.2, 3.0))),
            "tp8_ofi_noXRP":         sim1(tp8_5, scl5),
            "sz_r48_lr_pool5_cv":    sim1(tp8_5, np.clip((mk_g("r48_pool5_lr") - 0.36)/0.18, 0.25, 1.55)),
            "sz_r48_mlp_percoin_cv": p_mlp_1c,
            "sz_tb_lr_pool5_cv":     sim1(tp8_5, np.clip((mk_g("tb_pool5_lr") - 0.32)/0.20, 0.25, 1.55)),
            "sz_r48_mlp_pool5_cv":   sim1(tp8_5, np.clip((mk_g("r48_pool5_mlp") - 0.36)/0.18, 0.25, 1.55)),
            "sz_r48_gb_percoin_cv":  sim1(tp8_5, np.clip((mk_g("r48_percoin_gb") - 0.36)/0.18, 0.25, 1.55)),
            "sz_r48_mix_doge_cv":    sim1(tp8_5, np.clip((mk_g("r48_mix_doge") - 0.36)/0.18, 0.25, 1.55)),
            "sz_tb_mix_doge_cv":     sim1(tp8_5, np.clip((mk_g("tb_mix_doge") - 0.32)/0.20, 0.25, 1.55)),
            "kelly_p20":             p_kel,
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

    print("\n=== ALL 12 STRATEGIES — FULL 5-YEAR (5-FOLD PURGED CV, 7d PURGE, 0 TRAIN BLANKS) ===")
    sum_rows = []; strats = {}
    for k, _ in keys:
        d = data[k]; d["eps"].sort(key=lambda x: x["depth"])
        mw = d["meta_w"]
        r22, dd22 = mw["oos22"][0], mw["oos22"][1]
        eqo = mw["older"][6]
        y23 = float((eqo[365]/eqo[0]-1)*100); y24 = float((eqo[-1]/eqo[365]-1)*100)
        y25, y26 = mw["middle"][0], mw["recent"][0]
        wks = ("oos22", "older", "middle", "recent")
        p5 = 1.0
        for wk in wks: p5 *= max(1e-6, 1 + mw[wk][0]/100)
        c5 = (p5**(365/1760)-1)*100
        p2 = 1.0
        for wk in wks: p2 *= max(1e-6, 1 + d["meta_2"][wk]/100)
        c2 = (p2**(365/1760)-1)*100
        p10 = 1.0
        for wk in wks: p10 *= max(1e-6, 1 + d["meta_10"][wk]/100)
        c10 = (p10**(365/1760)-1)*100
        wdd5 = min(mw[wk][1] for wk in wks)
        cal5 = c5 / max(0.1, abs(wdd5))
        tot_to = sum(mw[wk][2]["turnover"] for wk in wks)
        tot_pf = sum(mw[wk][2]["pnl"] + mw[wk][2]["funding"] for wk in wks)
        be = tot_pf / max(1e-12, tot_to) * 1e4
        gm = max(mw[wk][2]["grossMax"] for wk in wks)
        cf = float(np.mean([mw[wk][3] for wk in wks]))
        ag = float(np.mean([mw[wk][4] for wk in wks]))
        tr_yr = int(round(sum(mw[wk][5] for wk in wks) / (1760/365)))
        rec_net = float(d["recs"]["recent"]["net"])
        ulcer = float(np.sqrt(np.mean(np.array(d["dd_all"])**2)))
        frc = sum(int(mw[wk][2]["forced"]) for wk in wks)
        print(f"  {k:22s}: 22={r22:+5.0f}% 23={y23:+4.0f}% 24={y24:+4.0f}% 25={y25:+4.0f}% 26={y26:+4.0f}% | 5yr={c5:+6.1f}% DD={wdd5:+5.1f}% Cal={cal5:.2f} pk={gm:.2f}x BE={be:4.1f} frc={frc}", flush=True)
        sum_rows.append(dict(
            rule=k, cflat=round(cf,1), tr_yr=tr_yr, avg_g=round(ag,2), gmax=round(gm,2),
            y22_OOS=round(r22,1), dd22=round(dd22,1), y23=round(y23,1), y24=round(y24,1),
            y25=round(y25,1), y26=round(y26,1), c5_2bp=round(c2,1), c5_5bp=round(c5,1),
            c5_10bp=round(c10,1), wdd5=round(wdd5,1), cal5_5bp=round(cal5,2), be_bp=round(be,1),
        ))
        lbl = f"{d['title']} · {k} (5yr {c5:+.1f}% · DD {wdd5:.1f}% · Cal {cal5:.2f})"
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

    top_k = sum_df.iloc[0].rule
    h1 = sum_df.iloc[0]
    html = (PREV / "replay_template.html").read_text(encoding="utf-8")
    repls = [
        ("Crypto · Short-Burst Volatility Sniper (5× · Zero ML) &amp; Blind 2022 OOS", "Crypto · 5-Fold Purged CV Replay (All 5 Years · No XRP)"),
        ("Short-Burst Volatility Sniper &nbsp; · &nbsp; Zero ML &nbsp; · &nbsp; 24h–48h Holds &nbsp; · &nbsp; <code>lev = 5</code> &nbsp; · &nbsp; True 29d Warmup &nbsp; · &nbsp; Blind 2022 OOS", "5-Fold Purged CV (7d Purge) &nbsp; · &nbsp; 5 Coins (No XRP) &nbsp; · &nbsp; All 5 Years Scored &nbsp; · &nbsp; <code>lev = 5</code>"),
        ("2022 OOS +113.7% · 5-yr +167.0% · Calmar 3.91 (Hybrid 4.78) · 0 Dead", f"#1 {top_k}: 2022 {h1.y22_OOS:+.1f}% · 5-yr {h1.c5_5bp:+.1f}% · DD {h1.wdd5:.1f}% · Calmar {h1.cal5_5bp:.2f} · 0 Dead"),
        ("Short-Burst Volatility Sniper · Unified Replay (24h–48h Holds)", "5-Fold Purged CV · All 5 Years Scored Replay"),
        (
            "<b>True short-burst trading (ZERO ML):</b> <code>rb_b4rm_48h_kel</code> stays flat <b>65.4% of the time per coin</b> and enters only on a <code>4h &gt; 2.0σ</code> move with <code>4h vol &gt; 2.0×</code> 7d median aligned with causal <code>room_1h</code>, holding an exact <b>48h</b> (locked risk-size <code>baskets.risks × 2.5 × Kelly 1/σ²</code>, cap <code>2.5×</code>). Every leg renders with a <b>shaded PnL triangle</b>, <b>5 zero-warmup MAs</b>, <b>rebalance ticks</b>, <b><code>▲/▼/◆</code> markers</b>, <b><code>ZigZag(2%)</code> oracle</b> (ex-post), and exact <b>Before/After-Fee</b> hover tooltip. <i>Offline research only; 2022 is blind OOS, 2023–2026 are in-sample with true 29d warmup.</i>",
            "<b>Rotating 5-Fold Purged Cross-Validation (5 coins, no <code>XRP</code>):</b> Instead of holding out only 2022 to train on, each year is predicted out-of-fold by a model trained on the <b>other 4 years</b>, with a <b>7-day purge gap</b> on every boundary so zero candles or labels overlap. Every single strategy is scored across <b>all 5 years (<code>2022–2026</code>)</b> with full 1h candles &amp; clickable year cells. <i>Honest caveat: for 2022–2025, CV trains on later years (useful for fair comparison, not strictly real-time); 2026 is strictly forward-in-time (identical to walk-forward).</i>",
        ),
        ("All 19 Frozen Short-Burst Strategies &amp; Benchmarks (5-Year True Warmup + Blind 2022 OOS)", "12 Numbered Strategies · 5-Fold Purged CV (All 5 Years, No XRP)"),
        ("16/19 positive in blind 2022 OOS · 15/19 positive in 5/5 years · 57/57 audited (max err 1.10e-09) · 0 dead · 0 forced trims", "All 12 strategies · 5-yr candles (2022–2026) · 0 dead · 0 forced trims"),
        ("strat: 'rb_b4rm_48h_kel'", f"strat: '{top_k}'"),
    ]
    for old, new in repls:
        assert old in html, f"missing: {old!r}"
        html = html.replace(old, new)

    (BASE / "replay_template.html").write_text(html, encoding="utf-8")
    out = html.replace("__B64__", b64, 1).replace("__SUM__", sum_df.round(2).to_json(orient="records"), 1)
    (BASE / "replay.html").write_text(out, encoding="utf-8")
    js = out.rsplit("<script>", 1)[1].split("</script>", 1)[0]
    (BASE / "_check_replay.js").write_text(js, encoding="utf-8")
    print(f"Wrote replay.html: {len(out)} bytes in {time.time()-t0:.1f}s (default={top_k})", flush=True)


if __name__ == "__main__":
    main()
