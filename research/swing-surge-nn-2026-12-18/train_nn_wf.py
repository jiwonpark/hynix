"""Surge/Purge Pattern & NN Classification — Step 2: Strict Expanding Walk-Forward Training & OOS Sim.

Strictly forward-in-time (48h purge gap before every test boundary; StandardScaler fit on TRAIN only):
  Fold 1: Train 2022             -> Predict 2023 (older first 365d)
  Fold 2: Train 2022 + 2023      -> Predict 2024 (older last 335d)
  Fold 3: Train 2022 + 2023-24   -> Predict 2025 (middle 335d)
  Fold 4: Train 2022 + 2023-25   -> Predict 2026 (recent 360d)

Models:
  - LogReg: L2 logistic regression (linear baseline)
  - HistGB: histogram gradient-boosted trees (tabular benchmark)
  - MLP_NN: 3-seed feedforward neural network (64, 32) ReLU, Adam, strong L2 alpha=0.5, early stopping
  - ENS:    equal 1/3 average of LogReg + HistGB + MLP_NN

Tasks:
  - Task A: Binary "Real surge vs fake-out" on all |z4|>1.5 & qr4>1.5 bursts (labels: y_ret48 & y_tb)
  - Task B: 3-class "UP surge / FLAT / DOWN purge" on every 4h bar (next 24h)
"""
import gc, json, sys, time, warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss, roc_auc_score
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler

warnings.filterwarnings("ignore")

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE.parent / "swing-directionality-regime-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-hyperion-ma-align-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-burst-nochase-2026-12-18"))
sys.path.insert(0, str(BASE.parent / "swing-final-suite-2026-12-18"))
import dir_oos as do
import ma_align_oos as mo
import nc_oos as no
import new_ideas as ni
br = no.br; oos = no.oos; soi = no.soi; s = no.s; cs = no.cs
COINS = soi.COINS

PURGE_MIN = 48 * 60  # 48-hour purge gap between train and test


def fit_predict_binary(X_tr, y_tr, X_te, seeds=(7, 42, 99)):
    sc = StandardScaler()
    Xtr = np.clip(sc.fit_transform(X_tr), -5.0, 5.0)
    Xte = np.clip(sc.transform(X_te), -5.0, 5.0)

    lr = LogisticRegression(C=0.02, max_iter=400, random_state=42)
    lr.fit(Xtr, y_tr)
    p_lr = lr.predict_proba(Xte)[:, 1]

    gb = HistGradientBoostingClassifier(
        max_iter=200, max_depth=4, learning_rate=0.03, min_samples_leaf=100,
        l2_regularization=10.0, early_stopping=True, validation_fraction=0.15,
        n_iter_no_change=15, random_state=42,
    )
    gb.fit(Xtr, y_tr)
    p_gb = gb.predict_proba(Xte)[:, 1]

    p_mlp = np.zeros(len(Xte), dtype="f8")
    for sd in seeds:
        mlp = MLPClassifier(
            hidden_layer_sizes=(64, 32), activation="relu", alpha=1.0,
            batch_size=256, learning_rate_init=1e-3, max_iter=60,
            early_stopping=True, validation_fraction=0.15, n_iter_no_change=8,
            random_state=sd,
        )
        mlp.fit(Xtr, y_tr)
        p_mlp += mlp.predict_proba(Xte)[:, 1] / len(seeds)

    p_ens = (p_lr + p_gb + p_mlp) / 3.0
    return dict(lr=p_lr, gb=p_gb, mlp=p_mlp, ens=p_ens), lr.coef_[0]


def fit_predict_multi(X_tr, y_tr, X_te, seeds=(7, 42)):
    """3-class y in {-1, 0, +1} -> returns signed score P(+1) - P(-1) and probs (N, 3)."""
    sc = StandardScaler()
    Xtr = np.clip(sc.fit_transform(X_tr), -5.0, 5.0)
    Xte = np.clip(sc.transform(X_te), -5.0, 5.0)

    def run_m(clf):
        clf.fit(Xtr, y_tr)
        pr = clf.predict_proba(Xte)
        cls_ = list(clf.classes_)
        return pr[:, cls_.index(1)] - pr[:, cls_.index(-1)], pr

    s_lr, _ = run_m(LogisticRegression(C=0.02, max_iter=400, random_state=42))
    s_gb, _ = run_m(HistGradientBoostingClassifier(
        max_iter=180, max_depth=4, learning_rate=0.03, min_samples_leaf=150,
        l2_regularization=10.0, early_stopping=True, validation_fraction=0.15,
        n_iter_no_change=12, random_state=42,
    ))
    s_mlp = np.zeros(len(Xte), dtype="f8")
    for sd in seeds:
        sm, _ = run_m(MLPClassifier(
            hidden_layer_sizes=(64, 32), activation="relu", alpha=1.0,
            batch_size=512, learning_rate_init=1e-3, max_iter=50,
            early_stopping=True, validation_fraction=0.15, n_iter_no_change=8,
            random_state=sd,
        ))
        s_mlp += sm / len(seeds)
    return dict(lr=s_lr, gb=s_gb, mlp=s_mlp, ens=(s_lr + s_gb + s_mlp) / 3.0)


def main():
    t0 = time.time()
    d = np.load(BASE / "dataset.npz")
    fnames = json.loads((BASE / "fnames.json").read_text())

    # Concatenate all windows with window tag
    w_order = ["oos22", "older", "middle", "recent"]
    first_older = int(d["older__first"])
    cut_24 = first_older + 365 * 1440

    def load_all(suffix):
        return np.concatenate([d[f"{w}__{suffix}"] for w in w_order], axis=0)

    def make_wtag(suffix_len_key):
        return np.concatenate([np.full(len(d[f"{w}__{suffix_len_key}"]), wi, dtype="i1") for wi, w in enumerate(w_order)])

    # --- Task A ---
    Xa = load_all("Xa"); da = load_all("da"); ya_r48 = load_all("ya_r48"); ya_tb = load_all("ya_tb")
    ra_48 = load_all("ra_48"); isa_tp8 = load_all("isa_tp8"); ta_m = load_all("ta_m")
    ja_c = load_all("ja_c"); abs_a = load_all("abs_a"); wa = make_wtag("Xa")

    # 4 chronological OOS folds
    folds_a = [
        ("2023", (wa == 1) & (abs_a < cut_24)),
        ("2024", (wa == 1) & (abs_a >= cut_24)),
        ("2025", (wa == 2)),
        ("2026", (wa == 3)),
    ]

    print("=== TASK A: REAL SURGE vs. FAKE-OUT (Strict Expanding Walk-Forward, 48h purge) ===", flush=True)
    preds_a = {}
    for lbl_name, y_vec in [("r48", ya_r48), ("tb", ya_tb)]:
        oof = {m: np.full(len(Xa), np.nan) for m in ("lr", "gb", "mlp", "ens")}
        coefs = []
        for fn, te_mask in folds_a:
            te_start = int(abs_a[te_mask].min())
            tr_mask = (abs_a < te_start - PURGE_MIN) & (y_vec >= 0)
            pr, cf = fit_predict_binary(Xa[tr_mask], y_vec[tr_mask], Xa[te_mask])
            for m in oof: oof[m][te_mask] = pr[m]
            coefs.append(cf)
            if lbl_name == "r48":
                aucs = " ".join(f"{m}={roc_auc_score(y_vec[te_mask], pr[m]):.4f}" for m in ("lr", "gb", "mlp", "ens"))
                print(f"  [{lbl_name}] {fn} (tr={tr_mask.sum():,}, te={te_mask.sum():,}): {aucs} ({time.time()-t0:.1f}s)", flush=True)
        preds_a[lbl_name] = oof

        # Pooled OOS metrics (2023-2026)
        vm = (wa >= 1) & (y_vec >= 0) & np.isfinite(oof["ens"])
        print(f"  --> POOLED OOS [{lbl_name}] (N={vm.sum():,}, base={y_vec[vm].mean()*100:.1f}%):")
        for m in ("lr", "gb", "mlp", "ens"):
            p = oof[m][vm]; y = y_vec[vm]; rr = ra_48[vm]
            q30, q70 = np.quantile(p, 0.30), np.quantile(p, 0.70)
            auc = roc_auc_score(y, p); ll = log_loss(y, np.clip(p, 1e-4, 1 - 1e-4))
            print(f"      {m:4s}: AUC={auc:.4f} ll={ll:.4f} | top30% win={y[p>=q70].mean()*100:4.1f}% avg48h={rr[p>=q70].mean()*100:+.2f}% | bot30% win={y[p<=q30].mean()*100:4.1f}% avg48h={rr[p<=q30].mean()*100:+.2f}%")
        if lbl_name == "r48":
            # Also check exact tp_8p_1m subset!
            vtp = (wa >= 1) & (isa_tp8 == 1) & np.isfinite(oof["ens"])
            print(f"  --> ON EXACT tp_8p_1m SUBSET (N={vtp.sum():,}, base win48={ya_r48[vtp].mean()*100:.1f}%, avg48h={ra_48[vtp].mean()*100:+.2f}%):")
            for m in ("lr", "gb", "mlp", "ens"):
                p = oof[m][vtp]; y = ya_r48[vtp]; rr = ra_48[vtp]
                q30, q70 = np.quantile(p, 0.30), np.quantile(p, 0.70)
                print(f"      {m:4s}: AUC={roc_auc_score(y, p):.4f} | top30% win={y[p>=q70].mean()*100:4.1f}% avg48h={rr[p>=q70].mean()*100:+.2f}% | bot30% win={y[p<=q30].mean()*100:4.1f}% avg48h={rr[p<=q30].mean()*100:+.2f}%")
            # Print top learned LR weights (standardized)
            mc = np.mean(coefs, axis=0)
            ord_c = np.argsort(-np.abs(mc))
            print("  --> Top 12 learned standardized LR weights (r48):")
            for fi in ord_c[:12]:
                print(f"      {fnames[fi]:14s}: {mc[fi]:+.4f}")

    # --- Task B: Every 4h bar, 3-class ---
    print("\n=== TASK B: EVERY-4H 3-CLASS UP/FLAT/DOWN (Strict Expanding Walk-Forward) ===", flush=True)
    Xb = load_all("Xb"); yb3 = load_all("yb3"); tb_m = load_all("tb_m"); jb_c = load_all("jb_c")
    abs_b = load_all("abs_b"); wb = make_wtag("Xb")
    folds_b = [
        ("2023", (wb == 1) & (abs_b < cut_24)),
        ("2024", (wb == 1) & (abs_b >= cut_24)),
        ("2025", (wb == 2)),
        ("2026", (wb == 3)),
    ]
    oof_b = {m: np.full(len(Xb), np.nan) for m in ("lr", "gb", "mlp", "ens")}
    for fn, te_mask in folds_b:
        te_start = int(abs_b[te_mask].min())
        tr_mask = (abs_b < te_start - PURGE_MIN)
        pr = fit_predict_multi(Xb[tr_mask], yb3[tr_mask], Xb[te_mask])
        for m in oof_b: oof_b[m][te_mask] = pr[m]
        # AUC on non-flat bars (UP vs DOWN)
        nf = te_mask & (yb3 != 0)
        aucs = " ".join(f"{m}={roc_auc_score((yb3[nf]==1).astype(int), pr[m][yb3[te_mask]!=0]):.4f}" for m in ("lr", "gb", "mlp", "ens"))
        print(f"  [3cls] {fn} (tr={tr_mask.sum():,}, te={te_mask.sum():,}, nonflat={nf.sum():,}): UP/DN AUC {aucs} ({time.time()-t0:.1f}s)", flush=True)
    nfa = (wb >= 1) & (yb3 != 0) & np.isfinite(oof_b["ens"])
    print(f"  --> POOLED OOS Task B UP-vs-DOWN (N={nfa.sum():,}, up={(yb3[nfa]==1).mean()*100:.1f}%):")
    for m in ("lr", "gb", "mlp", "ens"):
        p = oof_b[m][nfa]; y = (yb3[nfa] == 1).astype(int)
        q20, q80 = np.quantile(p, 0.20), np.quantile(p, 0.80)
        print(f"      {m:4s}: AUC={roc_auc_score(y, p):.4f} | top20% UP={y[p>=q80].mean()*100:4.1f}% | bot20% UP={y[p<=q20].mean()*100:4.1f}%")

    # Save OOF predictions for build_replay.py
    np.savez_compressed(
        BASE / "oof_preds.npz",
        wa=wa, ta_m=ta_m, ja_c=ja_c, da=da, isa_tp8=isa_tp8,
        **{f"a_r48_{m}": preds_a["r48"][m] for m in ("lr", "gb", "mlp", "ens")},
        **{f"a_tb_{m}": preds_a["tb"][m] for m in ("lr", "gb", "mlp", "ens")},
        wb=wb, tb_m=tb_m, jb_c=jb_c,
        **{f"b_{m}": oof_b[m] for m in ("lr", "gb", "mlp", "ens")},
    )

    # --- Simulate OOS strategies on 2023-2026 (older, middle, recent) ---
    print("\n=== REAL trim.so OOS SIMULATION (2023-2026 = 3.82 yrs, 100% STRICTLY OOS, 5 bp/side) ===", flush=True)
    _, _, _, slip = s.cases["base"]
    all_res = {}; meta = {}
    keys = None
    w_to_idx = {"older": 1, "middle": 2, "recent": 3}

    for w, first, z in s.accounts():
        wi = w_to_idx[w]; n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z); pz, pb, _ = cs.prefix(w, first, z)
        t1, wp_do = do.build_frozen(first, z, b, pz, pb)
        t1_map = {int(m): i for i, m in enumerate(t1)}
        Mw = len(t1)

        # Risks & kelly on t1 for exact apples-to-apples sizing
        z_all = np.concatenate((pz[:-1], z))
        warm = len(pb); off1 = 672
        t1a = np.arange(int(t1[0]) + warm - off1 * 60, int(t1[-1]) + warm + 1, 60, dtype="i8")
        c1 = z_all[t1a, :, 3]
        r1_all = oos.calc_risks_exact(z_all, t1a)
        del z_all
        r1_l = r1_all[off1:, :, 0]; r1_s = r1_all[off1:, :, 1]
        ret1 = np.vstack([np.zeros((1, 6)), c1[1:] / c1[:-1] - 1.0])
        v1 = np.maximum(pd.DataFrame(ret1).rolling(168, min_periods=24).std().to_numpy(), 0.001)
        va_avg = np.maximum(0.15, v1 * np.sqrt(8760.0)).mean(axis=1)
        kel1 = np.clip((0.65 / va_avg) ** 2.0, 0.10, 2.0)[off1:]
        kel_l = r1_l * 2.5 * kel1[:, None]; kel_s = r1_s * 2.5 * kel1[:, None]

        # Build dense (Mw, 6) grids for Task A predictions
        ma = (wa == wi)
        cand_d = np.zeros((Mw, 6), dtype="i1")
        tp8_d = np.zeros((Mw, 6), dtype="i1")
        p_grid = {f"{ln}_{m}": np.full((Mw, 6), np.nan) for ln in ("r48", "tb") for m in ("lr", "gb", "mlp", "ens")}
        btc_ofi_g = np.zeros((Mw, 6), dtype="f8")
        ofi_idx = fnames.index("btc_ofi4")
        for idx in np.where(ma)[0]:
            ii = t1_map.get(int(ta_m[idx]))
            if ii is None: continue
            jj = int(ja_c[idx])
            cand_d[ii, jj] = da[idx]
            if isa_tp8[idx]: tp8_d[ii, jj] = da[idx]
            btc_ofi_g[ii, jj] = Xa[idx, ofi_idx]
            for ln in ("r48", "tb"):
                for m in ("lr", "gb", "mlp", "ens"):
                    p_grid[f"{ln}_{m}"][ii, jj] = preds_a[ln][m][idx]

        # Build dense (Mw, 6) grid for Task B predictions (ffill across 4h)
        mb = (wb == wi)
        b_grid = {m: np.full((Mw, 6), np.nan) for m in ("lr", "gb", "mlp", "ens")}
        for idx in np.where(mb)[0]:
            ii = t1_map.get(int(tb_m[idx]))
            if ii is None: continue
            jj = int(jb_c[idx])
            for m in ("lr", "gb", "mlp", "ens"):
                b_grid[m][ii, jj] = oof_b[m][idx]

        def sim_a(trig, scale=None):
            wm = np.where(trig > 0, kel_l, kel_s)
            if scale is not None: wm = wm * np.nan_to_num(scale, nan=1.0)
            return mo.hold_fixed_1m_tp(t1, trig, wm, 48, z, tp_pct=0.08, cap=2.5)

        wp = {
            # Benchmarks (exact same 2023-2026 span)
            "tp_8p_1m":       wp_do["tp_8p_1m"],
            "b4_sh_brd_1m":   wp_do["b4_sh_brd_1m"],
            "hyb_5way_trio":  wp_do["hyb_5way_trio"],
            "hyb_3way_mn":    wp_do["hyb_3way_mn"],
            "kelly_p20":      wp_do["kelly_p20"],
            # Simple 1-line btc_ofi4 order-flow sanity check (0 ML!)
            "tp8_btcofi_pos": sim_a(np.where(btc_ofi_g > 0, tp8_d, 0).astype("i1")),
            "tp8_btcofi_scl": sim_a(tp8_d, scale=np.clip(1.0 + 3.0 * btc_ofi_g, 0.35, 1.50)),
        }
        # Mode 1: NN filtering & continuous sizing on exact tp_8p_1m
        for m in ("lr", "gb", "mlp", "ens"):
            pr = p_grid[f"r48_{m}"]
            wp[f"tp8_f48_{m}"] = sim_a(np.where(pr >= 0.48, tp8_d, 0).astype("i1"))
            wp[f"tp8_f50_{m}"] = sim_a(np.where(pr >= 0.50, tp8_d, 0).astype("i1"))
            wp[f"tp8_sz_{m}"]  = sim_a(tp8_d, scale=np.clip((pr - 0.36) / 0.18, 0.25, 1.55))
        # Mode 2: NN picking from WIDER |z4|>1.5 universe (NO room_1h hard gate!)
        for m in ("lr", "gb", "mlp", "ens"):
            pr = p_grid[f"r48_{m}"]
            wp[f"wide_52_{m}"] = sim_a(np.where(pr >= 0.52, cand_d, 0).astype("i1"))
            wp[f"wide_55_{m}"] = sim_a(np.where(pr >= 0.55, cand_d, 0).astype("i1"))
            pt = p_grid[f"tb_{m}"]
            wp[f"wide_tb_{m}"] = sim_a(np.where(pt >= 0.48, cand_d, 0).astype("i1"))
        # Mode 3: Task B every-4h 3-class NN (directional + market-neutral!)
        for m in ("lr", "gb", "mlp", "ens"):
            scb = b_grid[m]
            trig_b = np.where(np.abs(scb) >= 0.12, np.sign(scb), 0).astype("i1")
            wp[f"b4h_dir_{m}"] = mo.hold_fixed_1m_tp(t1, trig_b, np.where(trig_b > 0, kel_l * 0.6, kel_s * 0.6), 48, z, tp_pct=0.08, cap=2.5)
            wp[f"b4h_mn72_{m}"] = ni.to_sparse(t1, ni.cs_top_bot(scb, 1.5, 2, 72), n, cap=2.5)

        if keys is None: keys = list(wp.keys())
        t_day = np.arange(0, len(z), 1440, dtype="i8")

        def run_one(k):
            ts, h = wp[k]
            out = {}
            for fbp in [2, 5, 10]:
                eq, st = br.exec_fee(z, ts, h, mark, b, 25, fbp, lag=1, slip=slip)
                y23 = float((eq[365*1440]/eq[0]-1)*100) if w == "older" else np.nan
                y24 = float((eq[-1]/eq[365*1440]-1)*100) if w == "older" else np.nan
                out[fbp] = (float((eq[-1]/1000-1)*100), float(st["stressDD"]), st, eq[t_day], y23, y24)
            sg = np.sign(h)
            entries = int(((sg[1:] != 0) & (sg[1:] != sg[:-1])).sum()) + int((sg[0] != 0).sum())
            return k, out, entries

        with ThreadPoolExecutor(max_workers=6) as pool:
            for k, out, ent in pool.map(run_one, keys):
                all_res.setdefault(w, {})[k] = out
                meta.setdefault(k, []).append(ent)
        print(f"  SIM {w} done ({len(keys)} rules, {time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, pz, pb, wp; gc.collect()

    def dret(k):
        return np.concatenate([all_res[w][k][5][3][1:] / all_res[w][k][5][3][:-1] - 1.0 for w in ("older", "middle", "recent")])
    rt = dret("tp_8p_1m"); rh = dret("hyb_5way_trio")
    oos_days = 1395.0

    rows = []
    for k in keys:
        def cagr4(fbp):
            p = 1.0
            for w in ("older", "middle", "recent"):
                p *= max(1e-6, 1.0 + all_res[w][k][fbp][0] / 100.0)
            return (p ** (365.0 / oos_days) - 1.0) * 100.0
        d5 = {w: all_res[w][k][5] for w in ("older", "middle", "recent")}
        c2, c5, c10 = cagr4(2), cagr4(5), cagr4(10)
        wdd = min(d5[w][1] for w in d5)
        tot_to = sum(d5[w][2]["turnover"] for w in d5)
        tot_pf = sum(d5[w][2]["pnl"] + d5[w][2]["funding"] for w in d5)
        gm = max(d5[w][2]["grossMax"] for w in d5)
        frc = sum(int(d5[w][2].get("forced", 0)) for w in d5)
        dead = sum(1 for w in d5 if int(d5[w][2].get("dead", -1)) >= 0)
        tr_yr = sum(meta[k]) / (oos_days / 365.0)
        dr = dret(k)
        ct = float(np.corrcoef(dr, rt)[0, 1]) if dr.std() > 1e-12 else 0.0
        ch = float(np.corrcoef(dr, rh)[0, 1]) if dr.std() > 1e-12 else 0.0
        yrs = [d5["older"][4], d5["older"][5], d5["middle"][0], d5["recent"][0]]
        rows.append(dict(
            rule=k, tr_yr=int(round(tr_yr)), gmax=round(gm, 2),
            c2=round(c2, 1), c5=round(c5, 1), c10=round(c10, 1),
            y23=round(yrs[0], 1), y24=round(yrs[1], 1), y25=round(yrs[2], 1), y26=round(yrs[3], 1),
            pos4=f"{sum(y > 0 for y in yrs)}/4", wdd=round(wdd, 1),
            cal=round(c5 / max(0.1, abs(wdd)), 2),
            be_bp=round(tot_pf / max(1e-12, tot_to) * 1e4, 1),
            c_tp8=round(ct, 2), c_h5=round(ch, 2), frc=frc, dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("cal", ascending=False)
    df.to_csv(BASE / "nn_oos_4yr.csv", index=False)
    print(f"\n=== SURGE NN STRICT WALK-FORWARD OOS (2023-2026 = 3.82 yrs, {len(df)} rules) ===")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
