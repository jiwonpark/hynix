"""Compare:
  1. Dropping XRP (5-coin: BTC, ETH, SOL, BNB, DOGE) vs 6-coin on BOTH zero-ML (5-yr) and ML (4-yr OOS).
  2. 1 Model Per Coin (trained strictly on each coin's own history) vs Pooled-5 (trained on all 5 coins)
     across LogReg, HistGB, and MLP_NN (strict expanding walk-forward 2023-2026, 48h purge gap).
"""
import gc, json, sys, time, warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

warnings.filterwarnings("ignore")

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
sys.path.insert(0, str(BASE.parent / "swing-directionality-regime-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-hyperion-ma-align-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-burst-nochase-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-final-suite-2026-12-18"))
import train_nn_wf as tw
import dir_oos as do
import ma_align_oos as mo
import ma_align_scan as ms
import nc_oos as no
br = no.br; oos = no.oos; soi = no.soi; s = no.s; cs = no.cs
COINS = list(soi.COINS)  # BTC(0), ETH(1), SOL(2), XRP(3), BNB(4), DOGE(5)
XRP_IDX = COINS.index("XRP")
KEEP5 = [j for j in range(6) if j != XRP_IDX]
KEEP5_NAMES = [COINS[j] for j in KEEP5]
PURGE = tw.PURGE_MIN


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
    d = dict(np.load(BASE / "dataset.npz"))
    w_order = ["oos22", "older", "middle", "recent"]
    first_older = int(d["older__first"])
    cut_24 = first_older + 365 * 1440

    def load_all(sfx):
        return np.concatenate([d[f"{w}__{sfx}"] for w in w_order], axis=0)
    def make_wtag(sfx):
        return np.concatenate([np.full(len(d[f"{w}__{sfx}"]), wi, dtype="i1") for wi, w in enumerate(w_order)])

    Xa = load_all("Xa"); da = load_all("da"); ya_r48 = load_all("ya_r48"); ya_tb = load_all("ya_tb")
    isa_tp8 = load_all("isa_tp8"); ta_m = load_all("ta_m"); ja_c = load_all("ja_c")
    abs_a = load_all("abs_a"); wa = make_wtag("Xa")
    Xb = load_all("Xb"); yb3 = load_all("yb3"); tb_m = load_all("tb_m"); jb_c = load_all("jb_c")
    abs_b = load_all("abs_b"); wb = make_wtag("Xb")
    del d; gc.collect()

    folds_a = [
        ("2023", (wa == 1) & (abs_a < cut_24)),
        ("2024", (wa == 1) & (abs_a >= cut_24)),
        ("2025", (wa == 2)),
        ("2026", (wa == 3)),
    ]
    folds_b = [
        ("2023", (wb == 1) & (abs_b < cut_24)),
        ("2024", (wb == 1) & (abs_b >= cut_24)),
        ("2025", (wb == 2)),
        ("2026", (wb == 3)),
    ]

    # Store OOF predictions: mode in ('pool5', 'percoin')
    pa = {}
    for ln, yv in [("r48", ya_r48), ("tb", ya_tb)]:
        for mode in ("pool5", "percoin"):
            oof = {m: np.full(len(Xa), np.nan) for m in ("lr", "gb", "mlp", "ens")}
            for fn, te_all in folds_a:
                te_5 = te_all & (ja_c != XRP_IDX)
                te_start = int(abs_a[te_5].min())
                if mode == "pool5":
                    tr_m = (abs_a < te_start - PURGE) & (yv >= 0) & (ja_c != XRP_IDX)
                    pr, _ = tw.fit_predict_binary(Xa[tr_m], yv[tr_m], Xa[te_5])
                    for m in oof: oof[m][te_5] = pr[m]
                else:
                    for j in KEEP5:
                        te_j = te_all & (ja_c == j)
                        tr_j = (abs_a < te_start - PURGE) & (yv >= 0) & (ja_c == j)
                        if te_j.sum() == 0 or tr_j.sum() < 100 or len(np.unique(yv[tr_j])) < 2:
                            continue
                        pr, _ = tw.fit_predict_binary(Xa[tr_j], yv[tr_j], Xa[te_j])
                        for m in oof: oof[m][te_j] = pr[m]
            pa[(ln, mode)] = oof
            print(f"Task A [{ln} | {mode:7s}] trained ({time.time()-t0:.1f}s)", flush=True)

    # Task B (every 4h, 3-class)
    pb_oof = {}
    for mode in ("pool5", "percoin"):
        oof = {m: np.full(len(Xb), np.nan) for m in ("lr", "gb", "mlp", "ens")}
        for fn, te_all in folds_b:
            te_5 = te_all & (jb_c != XRP_IDX)
            te_start = int(abs_b[te_5].min())
            if mode == "pool5":
                tr_m = (abs_b < te_start - PURGE) & (jb_c != XRP_IDX)
                pr = tw.fit_predict_multi(Xb[tr_m], yb3[tr_m], Xb[te_5])
                for m in oof: oof[m][te_5] = pr[m]
            else:
                for j in KEEP5:
                    te_j = te_all & (jb_c == j)
                    tr_j = (abs_b < te_start - PURGE) & (jb_c == j)
                    if te_j.sum() == 0 or tr_j.sum() < 200 or len(np.unique(yb3[tr_j])) < 3:
                        continue
                    pr = tw.fit_predict_multi(Xb[tr_j], yb3[tr_j], Xb[te_j])
                    for m in oof: oof[m][te_j] = pr[m]
        pb_oof[mode] = oof
        print(f"Task B [3cls | {mode:7s}] trained ({time.time()-t0:.1f}s)", flush=True)

    # Compare per-coin OOS AUC: Pooled-5 vs Per-Coin (2023-2026)
    print("\n=== PER-COIN OOS AUC (2023-2026): POOLED-5 (no XRP) vs 1-MODEL-PER-COIN ===")
    for ln, yv in [("r48", ya_r48), ("tb", ya_tb)]:
        print(f"\n--- Task A [{ln}] ---")
        print(f"  {'Coin':6s} | {'LR p5':>6s} {'LR 1c':>6s} | {'GB p5':>6s} {'GB 1c':>6s} | {'MLP p5':>6s} {'MLP 1c':>6s} | {'ENS p5':>6s} {'ENS 1c':>6s} | {'N':>5s}")
        for j in KEEP5 + [-1]:
            mask = (wa >= 1) & (yv >= 0) & (ja_c != XRP_IDX) if j == -1 else (wa >= 1) & (yv >= 0) & (ja_c == j)
            lbl = "ALL_5" if j == -1 else COINS[j]
            vals = []
            for m in ("lr", "gb", "mlp", "ens"):
                p5 = pa[(ln, "pool5")][m][mask]; p1 = pa[(ln, "percoin")][m][mask]; yy = yv[mask]
                v5 = roc_auc_score(yy[np.isfinite(p5)], p5[np.isfinite(p5)])
                v1 = roc_auc_score(yy[np.isfinite(p1)], p1[np.isfinite(p1)])
                vals.append(f"{v5:6.4f} {v1:6.4f}")
            print(f"  {lbl:6s} | " + " | ".join(vals) + f" | {mask.sum():5d}")

    print("\n--- Task B [Every-4h UP vs DOWN] ---")
    print(f"  {'Coin':6s} | {'LR p5':>6s} {'LR 1c':>6s} | {'GB p5':>6s} {'GB 1c':>6s} | {'MLP p5':>6s} {'MLP 1c':>6s} | {'ENS p5':>6s} {'ENS 1c':>6s} | {'N':>5s}")
    for j in KEEP5 + [-1]:
        mask = (wb >= 1) & (yb3 != 0) & (jb_c != XRP_IDX) if j == -1 else (wb >= 1) & (yb3 != 0) & (jb_c == j)
        lbl = "ALL_5" if j == -1 else COINS[j]
        yy = (yb3[mask] == 1).astype(int)
        vals = []
        for m in ("lr", "gb", "mlp", "ens"):
            p5 = pb_oof["pool5"][m][mask]; p1 = pb_oof["percoin"][m][mask]
            v5 = roc_auc_score(yy[np.isfinite(p5)], p5[np.isfinite(p5)])
            v1 = roc_auc_score(yy[np.isfinite(p1)], p1[np.isfinite(p1)])
            vals.append(f"{v5:6.4f} {v1:6.4f}")
        print(f"  {lbl:6s} | " + " | ".join(vals) + f" | {mask.sum():5d}")

    # Now run exact trim.so portfolio simulation (5-coin no XRP vs 6-coin, AND pool5 vs percoin)!
    _, _, _, slip = s.cases["base"]
    res5 = {}; res4 = {}
    def zero_xrp(ts, h):
        hc = h.copy(); hc[:, XRP_IDX] = 0.0
        return ts, np.ascontiguousarray(hc, dtype="f8")

    def iter_w():
        f22, z22, b22, m22, pz22, pb22 = oos.load_archive_slice("2022-01-01", 365, 29)
        yield "2022", 0, f22, z22, b22, m22, pz22, pb22
        del z22, b22, m22, pz22, pb22; gc.collect()
        for wi, (w, first, z) in enumerate(s.accounts(), 1):
            mark = s.prices(w, len(z)-1); b = s.tape(w, z); pz, pb, _ = cs.prefix(w, first, z)
            yield w, wi, first, z, b, mark, pz, pb
            del z, mark, b, pz, pb; gc.collect()

    for w, wi, first, z, b, mark, pz, pb in iter_w():
        n = len(z) - 1; warm = len(pb); off1 = 672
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
        va = np.maximum(0.15, v1[:, KEEP5] * np.sqrt(8760.0)).mean(axis=1)
        kel1 = np.clip((0.65 / va) ** 2.0, 0.10, 2.0)[off1:]
        kel_l, kel_s = r1_l * 2.5 * kel1[:, None], r1_s * 2.5 * kel1[:, None]
        ret4 = np.vstack([np.zeros((4, 6)), c1[4:]/c1[:-4]-1.0])
        z4 = ret4 / (v1 * 2.0); qm1 = pd.DataFrame(qv1).rolling(168, min_periods=24).median().to_numpy()
        qr4 = pd.DataFrame(qv1).rolling(4, min_periods=1).sum().to_numpy() / np.maximum(4.0 * qm1, 1e-6)
        tp8_d = np.where((np.abs(z4) > 2.0) & (qr4 > 2.0), np.sign(ret4), 0)[off1:].astype("i1")
        tp8_d = np.where(tp8_d == room1, tp8_d, 0).astype("i1")
        tp8_d5 = tp8_d.copy(); tp8_d5[:, XRP_IDX] = 0
        bofi = btc_ofi4_on_t1(b, pb, t1)[:, None] * np.sign(tp8_d5)
        scl = np.clip(1.0 + 3.0 * bofi, 0.35, 1.50)

        def sim1(tr, sc=None):
            wm = np.where(tr > 0, kel_l, kel_s)
            if sc is not None: wm = wm * np.nan_to_num(sc, nan=1.0)
            return mo.hold_fixed_1m_tp(t1, tr, wm, 48, z, tp_pct=0.08, cap=2.5)

        wp_z = {
            "tp_8p_1m (6c)":     wp_do["tp_8p_1m"],
            "tp_8p_1m (noXRP)":  sim1(tp8_d5),
            "tp8_ofi (noXRP)":   sim1(tp8_d5, scl),
            "hyb_5w (6c)":       wp_do["hyb_5way_trio"],
            "hyb_5w (noXRP)":    zero_xrp(*wp_do["hyb_5way_trio"]),
            "hyb_5w_noX_1.2x":   (wp_do["hyb_5way_trio"][0], np.ascontiguousarray(soi.cap_gross(zero_xrp(*wp_do["hyb_5way_trio"])[1] * 1.2, 3.0))),
        }
        for k, (ts, h) in wp_z.items():
            eq, st = br.exec_fee(z, ts, h, mark, b, 25, 5, lag=1, slip=slip)
            y23 = float((eq[365*1440]/eq[0]-1)*100) if w == "older" else np.nan
            y24 = float((eq[-1]/eq[365*1440]-1)*100) if w == "older" else np.nan
            res5.setdefault(k, {})[w] = ((eq[-1]/1000-1)*100, float(st["stressDD"]), st["turnover"], st["pnl"]+st["funding"], float(st["grossMax"]), int(st.get("forced",0)), y23, y24)

        if wi >= 1:
            ma = (wa == wi) & (ja_c != XRP_IDX)
            idx_a = np.where(ma)[0]
            grids_a = {}
            for ln in ("r48", "tb"):
                for mode in ("pool5", "percoin"):
                    for m in ("lr", "gb", "mlp"):
                        g = np.full((Mw, 6), np.nan)
                        arr = pa[(ln, mode)][m]
                        for ii_raw in idx_a:
                            ii = t1_map.get(int(ta_m[ii_raw]))
                            if ii is not None: g[ii, int(ja_c[ii_raw])] = arr[ii_raw]
                        grids_a[(ln, mode, m)] = g
            mb = (wb == wi) & (jb_c != XRP_IDX)
            idx_b = np.where(mb)[0]
            grids_b = {}
            for mode in ("pool5", "percoin"):
                for m in ("lr", "gb", "mlp"):
                    g = np.full((Mw, 6), np.nan)
                    arr = pb_oof[mode][m]
                    for ii_raw in idx_b:
                        ii = t1_map.get(int(tb_m[ii_raw]))
                        if ii is not None: g[ii, int(jb_c[ii_raw])] = arr[ii_raw]
                    grids_b[(mode, m)] = g

            wp_m = {"tp8_noXRP (0 ML)": sim1(tp8_d5), "tp8_ofi_noXRP (0 ML)": sim1(tp8_d5, scl)}
            for mode in ("pool5", "percoin"):
                for m in ("lr", "mlp"):
                    wp_m[f"sz_r48_{m}_{mode}"] = sim1(tp8_d5, np.clip((grids_a[("r48", mode, m)] - 0.36)/0.18, 0.25, 1.55))
                wp_m[f"sz_tb_lr_{mode}"] = sim1(tp8_d5, np.clip((grids_a[("tb", mode, "lr")] - 0.32)/0.20, 0.25, 1.55))
                wp_m[f"f48_mlp_{mode}"] = sim1(np.where(grids_a[("r48", mode, "mlp")] >= 0.48, tp8_d5, 0).astype("i1"))
                gb = grids_b[(mode, "gb")]
                tgb = np.where(np.abs(gb) >= 0.12, np.sign(gb), 0).astype("i1")
                wp_m[f"b4h_gb_{mode}"] = mo.hold_fixed_1m_tp(t1, tgb, np.where(tgb>0, kel_l*0.6, kel_s*0.6), 48, z, tp_pct=0.08, cap=2.5)
                ml = grids_b[(mode, "mlp")]
                tml = np.where(np.abs(ml) >= 0.12, np.sign(ml), 0).astype("i1")
                wp_m[f"b4h_mlp_{mode}"] = mo.hold_fixed_1m_tp(t1, tml, np.where(tml>0, kel_l*0.6, kel_s*0.6), 48, z, tp_pct=0.08, cap=2.5)

            for k, (ts, h) in wp_m.items():
                eq, st = br.exec_fee(z, ts, h, mark, b, 25, 5, lag=1, slip=slip)
                y23 = float((eq[365*1440]/eq[0]-1)*100) if w == "older" else np.nan
                y24 = float((eq[-1]/eq[365*1440]-1)*100) if w == "older" else np.nan
                res4.setdefault(k, {})[w] = ((eq[-1]/1000-1)*100, float(st["stressDD"]), st["turnover"], st["pnl"]+st["funding"], float(st["grossMax"]), int(st.get("forced",0)), y23, y24)
        print(f"SIM {w} done ({time.time()-t0:.1f}s)", flush=True)

    print("\n=== ZERO-ML 5-YR (2022-2026): 6-COIN vs 5-COIN (NO XRP), 5 bp ===")
    for k, rw in res5.items():
        p = 1.0
        for w in ("2022","older","middle","recent"): p *= max(1e-6, 1+rw[w][0]/100)
        c5 = (p**(365/1760)-1)*100; wdd = min(rw[w][1] for w in rw)
        be = sum(rw[w][3] for w in rw)/max(1e-12, sum(rw[w][2] for w in rw))*1e4
        gm = max(rw[w][4] for w in rw); fr = sum(rw[w][5] for w in rw)
        print(f"  {k:20s}: 2022={rw['2022'][0]:+5.0f}% | 23={rw['older'][6]:+4.0f}% 24={rw['older'][7]:+4.0f}% 25={rw['middle'][0]:+4.0f}% 26={rw['recent'][0]:+4.0f}% | 5yr={c5:+6.1f}% | DD={wdd:+5.1f}% | Cal={c5/abs(wdd):.2f} | BE={be:4.1f} | pk={gm:.2f}x | frc={fr}")

    print("\n=== ML 4-YR STRICT OOS (2023-2026, NO XRP): POOLED-5 vs 1-MODEL-PER-COIN, 5 bp ===")
    rows = []
    for k, rw in res4.items():
        p = 1.0
        for w in ("older","middle","recent"): p *= max(1e-6, 1+rw[w][0]/100)
        c4 = (p**(365/1395)-1)*100; wdd = min(rw[w][1] for w in rw)
        be = sum(rw[w][3] for w in rw)/max(1e-12, sum(rw[w][2] for w in rw))*1e4
        gm = max(rw[w][4] for w in rw); fr = sum(rw[w][5] for w in rw)
        rows.append((c4/abs(wdd), k, rw['older'][6], rw['older'][7], rw['middle'][0], rw['recent'][0], c4, wdd, be, gm, fr))
    rows.sort(reverse=True)
    for cal, k, y23, y24, y25, y26, c4, wdd, be, gm, fr in rows:
        print(f"  {k:22s}: 23={y23:+4.0f}% 24={y24:+4.0f}% 25={y25:+4.0f}% 26={y26:+4.0f}% | 4yr={c4:+6.1f}% | DD={wdd:+5.1f}% | Cal={cal:.2f} | BE={be:4.1f} | pk={gm:.2f}x | frc={fr}")
    print(f"TOTAL: {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
