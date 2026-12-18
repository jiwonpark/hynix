"""Step 3: TRUE BLIND 2022 OOS VERIFICATION & 5-YEAR TRUE-WARMUP AUDIT
for 24 FROZEN TP/SL/TSL/Time-Stop variants (zero parameter tuning on 2022!).

Separates:
  (A) Original dense 1h-rebalanced rb_b4rm_48h_kel vs sparse no-drift-rebal base_48h
  (B) Pure exit effect (lock_until_hold=True) vs allow-reentry (lock_until_hold=False)
  (C) Blow-off TP (+8/10/12/15%, +4σ/+5σ, 1m vs 1h close)
  (D) Standalone SL (-10% 1h, -8% 1m, -2σ 1h) & TSL (arm_3s_tsl_1.5s) & Partial TP (part50_10p_1m)
  (E) Asymmetric time-stop (half_neg_6h, win_run_60h, tp12_halfneg6h, tp12_halfneg6h_lock, tp12_sl8_lock)
  (F) 0.5x linear de-levering (risk budgeting) & 50/50 hybrid with kelly_p20
Runs full reconcile_trim.verify on all 2023-2026 `base` accounts.
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import tpsl_sweep as ts_mod
br = ts_mod.br; oos = ts_mod.oos; soi = ts_mod.soi; s = ts_mod.s; cs = ts_mod.cs

FROZEN = [
    ("base_48h_dense", "DENSE", {}),
    ("base_48h", "SPARSE", dict(hold_h=48)),
    ("tp_8p_1m", "SPARSE", dict(tp_pct=0.08, intrabar_1m=True)),
    ("tp_8p_1m_lock", "SPARSE", dict(tp_pct=0.08, intrabar_1m=True, lock_until_hold=True)),
    ("tp_10p_1m", "SPARSE", dict(tp_pct=0.10, intrabar_1m=True)),
    ("tp_10p_1m_lock", "SPARSE", dict(tp_pct=0.10, intrabar_1m=True, lock_until_hold=True)),
    ("tp_12p_1m", "SPARSE", dict(tp_pct=0.12, intrabar_1m=True)),
    ("tp_12p_1m_lock", "SPARSE", dict(tp_pct=0.12, intrabar_1m=True, lock_until_hold=True)),
    ("tp_12p_1h", "SPARSE", dict(tp_pct=0.12)),
    ("tp_15p_1m", "SPARSE", dict(tp_pct=0.15, intrabar_1m=True)),
    ("tp_4.0s_1m", "SPARSE", dict(tp_sig=4.0, intrabar_1m=True)),
    ("tp_5.0s_1m", "SPARSE", dict(tp_sig=5.0, intrabar_1m=True)),
    ("tp_5.0s_1m_lock", "SPARSE", dict(tp_sig=5.0, intrabar_1m=True, lock_until_hold=True)),
    ("half_neg_6h", "SPARSE", dict(cut_h=6, cut_thr_sig=0.0, cut_frac=0.5)),
    ("win_run_60h", "SPARSE", dict(hold_h=48, win_ext_h=60, win_ext_thr=0.0)),
    ("tp12_halfneg6h", "SPARSE", dict(tp_pct=0.12, intrabar_1m=True, cut_h=6, cut_thr_sig=0.0, cut_frac=0.5)),
    ("tp12_half6_lock", "SPARSE", dict(tp_pct=0.12, intrabar_1m=True, cut_h=6, cut_thr_sig=0.0, cut_frac=0.5, lock_until_hold=True)),
    ("tp5s_half6_lock", "SPARSE", dict(tp_sig=5.0, intrabar_1m=True, cut_h=6, cut_thr_sig=0.0, cut_frac=0.5, lock_until_hold=True)),
    ("tp12_sl8_lock", "SPARSE", dict(tp_pct=0.12, sl_pct=0.08, intrabar_1m=True, lock_until_hold=True)),
    ("sl_10p_1h", "SPARSE", dict(sl_pct=0.10)),
    ("sl_8p_1m", "SPARSE", dict(sl_pct=0.08, intrabar_1m=True)),
    ("sl_2.0s_1h", "SPARSE", dict(sl_sig=2.0)),
    ("arm_3s_tsl_1.5s", "SPARSE", dict(arm_sig=3.0, tsl_sig=1.5)),
    ("part50_10p_1m", "SPARSE", dict(part_pct=0.10, part_frac=0.5, intrabar_1m=True)),
    ("tp12_half6_05x", "HALF_OF_tp12_halfneg6h", {}),
    ("kelly_p20", "KELLY", {}),
    ("hyb_tp12h6_kel50", "HYB_tp12_halfneg6h", {}),
]


def build_all_panels(first, z, b, pz, pb):
    t1, trig, rmag, v24 = ts_mod.get_base_inputs(first, z, b, pz, pb)
    wp_k = oos.build_frozen_from_archive(first, z, b, pz, pb, None, None, None, None, None)[1]
    t4_k, h4_k = wp_k["kelly_p20"]
    out = {}
    for name, kind, kw in FROZEN:
        if kind == "DENSE":
            # Original rb_b4rm_48h_kel on dense 1h t1 grid (rebalances drift every hour)
            _, wp_r = ts_mod.brs.build_risk_burst_panels(first, z, b, pz, pb, None, None)
            out[name] = wp_r["rb_b4rm_48h_kel"]
        elif kind == "SPARSE":
            out[name] = ts_mod.build_schedule(z, t1, trig, rmag, v24, **kw)
        elif kind == "KELLY":
            out[name] = (t4_k, h4_k)
    # Derived panels (0.5x & 50/50 hybrid)
    tb, hb = out["tp12_halfneg6h"]
    out["tp12_half6_05x"] = (tb, np.ascontiguousarray(soi.cap_gross(0.50 * hb, 2.5)))
    # Union timestamp grid of tb (sparse) and t4_k (4h)
    tu = np.unique(np.r_[tb, t4_k])
    tu = tu[tu < len(z) - 2]
    ib = tb.searchsorted(tu, "right") - 1
    ik = t4_k.searchsorted(tu, "right") - 1
    hb_u = np.where((ib >= 0)[:, None], hb[np.maximum(ib, 0)], 0.0)
    hk_u = np.where((ik >= 0)[:, None], h4_k[np.maximum(ik, 0)], 0.0)
    out["hyb_tp12h6_kel50"] = (tu, np.ascontiguousarray(soi.cap_gross(0.50 * hb_u + 0.50 * hk_u, 3.0)))
    return t1, out


def main():
    t0 = time.time()
    _, _, _, base_slip = s.cases["base"]
    verifier = FunctionType(soi.engine.verify.__code__, dict(soi.engine.verify.__globals__, schedule=soi.schedule, execute=soi.execute_any))
    all_res = {}; all_checks = []
    keys = [x[0] for x in FROZEN]

    def run_win(w, first, z, b, mark, pz, pb, do_audit):
        n = len(z) - 1
        t1, wp = build_all_panels(first, z, b, pz, pb)
        t_day = np.arange(0, len(z), 1440, dtype="i8")
        calendar = s.cuts(first, n) if do_audit else None

        def run_one(k):
            ts, h = wp[k]
            out = {}
            for fbp in [0, 2, 5, 10]:
                lag = 5 if fbp == 10 else 1
                eq, st = br.exec_fee(z, ts, h, mark, b, 25, fbp, lag=lag, slip=base_slip)
                out[fbp] = (float((eq[-1] / 1000.0 - 1.0) * 100.0), float(st["stressDD"]), st, eq[t_day], eq if (fbp == 5 and do_audit) else None)
            dt = np.diff(np.r_[ts, n]).astype("f8")
            tot_t = max(1.0, dt.sum())
            cflat = float(((np.abs(h) < 1e-6).mean(axis=1) * dt).sum() / tot_t * 100.0)
            avg_g = float((np.abs(h).sum(axis=1) * dt).sum() / tot_t)
            sg = np.sign(h)
            entries = int(((sg[1:] != 0) & (sg[1:] != sg[:-1])).sum()) + int((sg[0] != 0).sum())
            return k, out, (cflat, entries, avg_g)

        with ThreadPoolExecutor(max_workers=4) as pool:
            res = list(pool.map(run_one, keys))
        om = {}; chks = []
        for k, out, ms in res:
            om[k] = (out, ms)
            if do_audit:
                _, _, st5, _, eq5 = out[5]
                if st5["dead"] < 0 and eq5 is not None:
                    ts, h = wp[k]; p = []
                    info = dict(window=w, rule=k, hold=1.0, mode="targets", case="base", signals=int(np.count_nonzero(h)), **st5)
                    row = s.summarize(eq5, calendar, info, p)
                    item = SimpleNamespace(**row, sizing="targets", action="joint", share=25, id=f"{k}/base")
                    cuts_df = pd.DataFrame(p, columns="step window coins rule hours mode case unit i j initial final net".split())
                    chk, _ = verifier(w, z, mark, b, (ts, {k: h}, ts), item, cuts_df)
                    chks.append(chk)
        return om, chks

    # 1. BLIND 2022 OOS
    f22, z22, b22, m22, pz22, pb22 = oos.load_archive_slice("2022-01-01", 365, 29)
    all_res["2022"], _ = run_win("2022", f22, z22, b22, m22, pz22, pb22, False)
    del z22, b22, m22, pz22, pb22; gc.collect()
    print(f"2022 BLIND OOS done ({time.time()-t0:.1f}s)", flush=True)

    # 2. older, middle, recent (true 29d warmup + full verify audit)
    for w, first, z in s.accounts():
        mark = s.prices(w, len(z) - 1); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        om, chks = run_win(w, first, z, b, mark, pz, pb, True)
        all_res[w] = om; all_checks.extend(chks)
        del z, mark, b, pz, pb; gc.collect()
        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)

    rows = []
    for k in keys:
        def get5(w): return all_res[w][k][0][5]
        r22, dd22, st22, _, _ = get5("2022")
        ro, ddo, sto, eqo, _ = get5("older")
        rm, ddm, stm, _, _ = get5("middle")
        rr, ddr, str_, _, _ = get5("recent")
        y23 = float((eqo[365] / eqo[0] - 1.0) * 100.0)
        y24 = float((eqo[-1] / eqo[365] - 1.0) * 100.0)
        def cagr5(fbp):
            p = 1.0
            for w in ("2022", "older", "middle", "recent"):
                p *= max(1e-6, 1.0 + all_res[w][k][0][fbp][0] / 100.0)
            return (p ** (365.0 / 1760.0) - 1.0) * 100.0
        c5_5 = cagr5(5); c5_2 = cagr5(2); c5_0 = cagr5(0); c5_10 = cagr5(10)
        wdd5 = min(dd22, ddo, ddm, ddr)
        sts = [st22, sto, stm, str_]
        tot_to = sum(x["turnover"] for x in sts)
        tot_pf = sum(x["pnl"] + x["funding"] for x in sts)
        gmax = max(x["grossMax"] for x in sts)
        forced = sum(int(x["forced"]) for x in sts)
        brakes = sum(int(x["brakes"]) for x in sts)
        inv = sum(int(x["invalid"]) for x in sts)
        dead = sum(int(x["dead"] >= 0) for x in sts)
        mss = [all_res[w][k][1] for w in ("2022", "older", "middle", "recent")]
        cf = float(np.mean([x[0] for x in mss]))
        tr_yr = sum(x[1] for x in mss) / (1760.0 / 365.0)
        ag = float(np.mean([x[2] for x in mss]))
        rows.append(dict(
            rule=k, cflat=round(cf, 1), tr_yr=int(round(tr_yr)), avg_g=round(ag, 2), gmax=round(gmax, 2),
            y22_OOS=round(r22, 1), dd22=round(dd22, 1), y23=round(y23, 1), y24=round(y24, 1),
            y25=round(rm, 1), y26=round(rr, 1),
            c5_0bp=round(c5_0, 1), c5_2bp=round(c5_2, 1), c5_5bp=round(c5_5, 1), c5_10bp=round(c5_10, 1),
            wdd5=round(wdd5, 1), cal5_5bp=round(c5_5 / max(0.1, abs(wdd5)), 2),
            be_bp=round(tot_pf / max(1e-12, tot_to) * 1e4, 1),
            forced=forced, brakes=brakes, invalid=inv, dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("cal5_5bp", ascending=False)
    df.to_csv(BASE / "tpsl_5yr_oos_summary.csv", index=False)
    au = pd.DataFrame(all_checks)
    au.to_csv(BASE / "audit_frozen.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    print(f"\n=== ALL {len(FROZEN)} FROZEN TP/SL RULES: 5-YEAR TRUE WARMUP + BLIND 2022 OOS (SORTED BY 5-YR CALMAR) ===")
    cols = ["rule", "cflat", "tr_yr", "avg_g", "gmax", "y22_OOS", "dd22", "y23", "y24", "y25", "y26", "c5_2bp", "c5_5bp", "c5_10bp", "wdd5", "cal5_5bp", "be_bp", "forced", "dead"]
    print(df[cols].to_string(index=False))
    print(f"\nBlind 2022 OOS pos: {int((df.y22_OOS>0).sum())}/{len(df)} | 5/5 yrs pos: {int(((df.y22_OOS>0)&(df.y23>0)&(df.y24>0)&(df.y25>0)&(df.y26>0)).sum())}/{len(df)} | Forced: {int(df.forced.sum())} | Brakes: {int(df.brakes.sum())} | Dead: {int(df.dead.sum())}")
    print(f"Audited {len(au)} accounts (2023-2026 base), max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}")


if __name__ == "__main__":
    main()
