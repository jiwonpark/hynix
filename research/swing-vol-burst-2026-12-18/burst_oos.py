"""Step 3: TRUE BLIND 2022 OUT-OF-SAMPLE VERIFICATION & 5-YEAR TRUE-WARMUP AUDIT
for the FROZEN risk-sized short-burst volatility snipers (zero parameter changes!).

Also compares against the multi-week `kelly_p20` core (from swing-oos-2022-2026-12-18),
checks daily return correlation, tests linear 0.5x de-levering (risk budgeting, no tuning),
and tests a 50/50 hybrid (short-burst sniper + kelly_p20 core).
Runs full reconcile_trim.verify on all frozen 2023-2026 `base` accounts.
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import burst_risk_sized as brs
br = brs.br; oos = brs.oos; soi = brs.soi; s = brs.s; cap_strict = brs.cap_strict

FROZEN_KEYS = [
    "rb_b4rm_48h_kel",
    "rb_b4rm_48h_kel_05x",
    "rb_blend_rm_s5_k",
    "rb_blend_rm_s5_k_05x",
    "rb_blend_all4_k",
    "rb_b4rm_48h_vt",
    "rb_b4rm_48h_2x",
    "rb_b4rm_48h_1x",
    "rb_b4rm_48h_ref",
    "rb_b4rm_48h_iv",
    "rb_b4rm_24h_kel",
    "rb_b4rm_24h",
    "rb_b4rm_12h",
    "rb_b4rm_72h",
    "rb_b4db_48h",
    "rb_s5db_48h",
    "rb_re_db_48h",
    "kelly_p20_ref",
    "hybrid_burst_kel50",
]


def add_derived_panels(wp, wp_kel=None):
    out = dict(wp)
    cap = soi.cap_gross
    t1, hk = wp["rb_b4rm_48h_kel"]
    _, hb = wp["rb_blend_rm_s5_k"]
    out["rb_b4rm_48h_kel_05x"] = (t1, cap(0.50 * hk, 2.5))
    out["rb_blend_rm_s5_k_05x"] = (t1, cap(0.50 * hb, 2.5))
    if wp_kel is not None:
        t4, h4 = wp_kel["kelly_p20"]
        out["kelly_p20_ref"] = (t4, h4)
        # Forward-fill kelly_p20 (4h) onto t1 (1h) grid strictly causally
        ix = t4.searchsorted(t1, "right") - 1
        h4_1h = np.where((ix >= 0)[:, None], h4[np.maximum(ix, 0)], 0.0)
        out["hybrid_burst_kel50"] = (t1, cap(0.50 * hk + 0.50 * h4_1h, 3.0))
    return out


def eval_window(w, first, z, b, mark, pre_z, pre_b, bt_full, dboth_full, base_slip, do_audit=False, verifier=None):
    t1, wp = brs.build_risk_burst_panels(first, z, b, pre_z, pre_b, bt_full, dboth_full)
    wp_kel = oos.build_frozen_from_archive(first, z, b, pre_z, pre_b, None, None, None, None, None)[1]
    wp = add_derived_panels(wp, wp_kel)

    calendar = s.cuts(first, len(z) - 1) if do_audit else None
    t_day = np.arange(0, len(z), 1440, dtype="i8")

    def run_one(key):
        ts, h = wp[key]
        out = {}
        for fbp in [0, 2, 5, 10]:
            lag = 5 if fbp == 10 else 1
            eq, st = br.exec_fee(z, ts, h, mark, b, 25, fbp, lag=lag, slip=base_slip)
            out[fbp] = (float((eq[-1] / 1000.0 - 1.0) * 100.0), float(st["stressDD"]), st, eq[t_day], eq if (fbp == 5 and do_audit) else None)
        sg = np.sign(h)
        entries = int(((sg[1:] != 0) & (sg[1:] != sg[:-1])).sum()) + int((sg[0] != 0).sum())
        port_flat = float((np.abs(h).sum(axis=1) < 1e-6).mean() * 100.0)
        coin_flat = float((np.abs(h) < 1e-6).mean() * 100.0)
        avg_gr = float(np.abs(h).sum(axis=1).mean())
        return key, out, (port_flat, coin_flat, entries, avg_gr)

    with ThreadPoolExecutor(max_workers=3) as pool:
        res = list(pool.map(run_one, FROZEN_KEYS))

    checks = []
    out_map = {}
    for key, out, fs in res:
        out_map[key] = (out, fs)
        if do_audit and verifier is not None:
            _, _, st5, _, eq5 = out[5]
            if st5["dead"] < 0 and eq5 is not None:
                p = []
                ts, h = wp[key]
                info = dict(window=w, rule=key, hold=1.0 if len(ts) == len(t1) else 4.0, mode="targets", case="base", signals=int(np.count_nonzero(h)), **st5)
                row = s.summarize(eq5, calendar, info, p)
                item = SimpleNamespace(**row, sizing="targets", action="joint", share=25, id=f"{key}/base")
                cuts_df = pd.DataFrame(p, columns="step window coins rule hours mode case unit i j initial final net".split())
                chk, _ = verifier(w, z, mark, b, (ts, {key: h}, ts), item, cuts_df)
                checks.append(chk)
    return out_map, checks


def main():
    t0 = time.time()
    print("trim.so stat names:", list(s.names), flush=True)
    bt_full, _, dboth_full, _, _, _, _, _ = soi.load_hourly()
    _, _, _, base_slip = s.cases["base"]
    verifier = FunctionType(soi.engine.verify.__code__, dict(soi.engine.verify.__globals__, schedule=soi.schedule, execute=soi.execute_any))

    all_res = {}  # w -> {key: (out, fs)}
    all_checks = []

    # 1. BLIND 2022 OOS (365d, 29d Dec 2021 warmup)
    f22, z22, b22, m22, pz22, pb22 = oos.load_archive_slice("2022-01-01", 365, 29)
    all_res["2022"], _ = eval_window("2022", f22, z22, b22, m22, pz22, pb22, None, None, base_slip, do_audit=False)
    del z22, b22, m22, pz22, pb22; gc.collect()
    print(f"2022 BLIND OOS done ({time.time()-t0:.1f}s)", flush=True)

    # 2. older (700d), middle (335d), recent (360d) with TRUE 29d warmup + full verify audit!
    for w, first, z in s.accounts():
        mark = s.prices(w, len(z) - 1); b = s.tape(w, z)
        pz, pb, _ = cap_strict.prefix(w, first, z)
        om, chks = eval_window(w, first, z, b, mark, pz, pb, bt_full, dboth_full, base_slip, do_audit=True, verifier=verifier)
        all_res[w] = om
        all_checks.extend(chks)
        del z, mark, b, pz, pb; gc.collect()
        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)

    # Correlation between rb_b4rm_48h_kel and kelly_p20_ref daily returns (5 bp) across all 4 windows
    dr_b, dr_k, dr_s5 = [], [], []
    for w in ("2022", "older", "middle", "recent"):
        eb = all_res[w]["rb_b4rm_48h_kel"][0][5][3]
        ek = all_res[w]["kelly_p20_ref"][0][5][3]
        es = all_res[w]["rb_s5db_48h"][0][5][3]
        dr_b.append(eb[1:] / eb[:-1] - 1.0)
        dr_k.append(ek[1:] / ek[:-1] - 1.0)
        dr_s5.append(es[1:] / es[:-1] - 1.0)
    dr_b = np.concatenate(dr_b); dr_k = np.concatenate(dr_k); dr_s5 = np.concatenate(dr_s5)
    print(f"\nDaily return corr (2022-2026, n={len(dr_b)}d, 5bp):")
    print(f"  corr(rb_b4rm_48h_kel, kelly_p20_ref) = {np.corrcoef(dr_b, dr_k)[0,1]:.3f}")
    print(f"  corr(rb_b4rm_48h_kel, rb_s5db_48h)   = {np.corrcoef(dr_b, dr_s5)[0,1]:.3f}")
    print(f"  corr(rb_s5db_48h,     kelly_p20_ref) = {np.corrcoef(dr_s5, dr_k)[0,1]:.3f}")

    # Build 5-year summary table
    trim_key = "forced" if "forced" in s.names else ("trimmed" if "trimmed" in s.names else None)
    rows = []
    for k in FROZEN_KEYS:
        def get5(w): return all_res[w][k][0][5]
        r22, dd22, st22, eq22, _ = get5("2022")
        ro, ddo, sto, eqo, _ = get5("older")
        rm, ddm, stm, eqm, _ = get5("middle")
        rr, ddr, str_, eqr, _ = get5("recent")
        y23 = float((eqo[365] / eqo[0] - 1.0) * 100.0)
        y24 = float((eqo[-1] / eqo[365] - 1.0) * 100.0)
        y25 = rm; y26 = rr

        def cagr5(fbp):
            p = 1.0
            for w in ("2022", "older", "middle", "recent"):
                p *= max(1e-6, 1.0 + all_res[w][k][0][fbp][0] / 100.0)
            return (p ** (365.0 / 1760.0) - 1.0) * 100.0

        def cagr4(fbp):
            p = 1.0
            for w in ("older", "middle", "recent"):
                p *= max(1e-6, 1.0 + all_res[w][k][0][fbp][0] / 100.0)
            return (p ** (365.0 / 1395.0) - 1.0) * 100.0

        c5_5 = cagr5(5); c5_2 = cagr5(2); c5_0 = cagr5(0); c5_10 = cagr5(10)
        wdd5 = min(dd22, ddo, ddm, ddr)
        sts = [st22, sto, stm, str_]
        tot_to = sum(x["turnover"] for x in sts)
        tot_pf = sum(x["pnl"] + x["funding"] for x in sts)
        gmax = max(x["grossMax"] for x in sts)
        dead = sum(int(x["dead"] >= 0) for x in sts)
        trims = sum(int(x[trim_key]) for x in sts) if trim_key else -1
        fss = [all_res[w][k][1] for w in ("2022", "older", "middle", "recent")]
        pflat = float(np.mean([x[0] for x in fss]))
        cflat = float(np.mean([x[1] for x in fss]))
        tr_yr = sum(x[2] for x in fss) / (1760.0 / 365.0)
        ag = float(np.mean([x[3] for x in fss]))
        r22_2 = all_res["2022"][k][0][2][0]
        r22_10 = all_res["2022"][k][0][10][0]
        rows.append(dict(
            rule=k, pflat=round(pflat, 1), cflat=round(cflat, 1), tr_yr=int(round(tr_yr)),
            avg_g=round(ag, 2), gmax=round(gmax, 2),
            y22_OOS=round(r22, 1), y22_2bp=round(r22_2, 1), y22_10bp=round(r22_10, 1), dd22=round(dd22, 1),
            y23=round(y23, 1), y24=round(y24, 1), y25=round(y25, 1), y26=round(y26, 1),
            c5_0bp=round(c5_0, 1), c5_2bp=round(c5_2, 1), c5_5bp=round(c5_5, 1), c5_10bp=round(c5_10, 1),
            c4_5bp=round(cagr4(5), 1), wdd5=round(wdd5, 1),
            cal5_5bp=round(c5_5 / max(0.1, abs(wdd5)), 2),
            cal5_2bp=round(c5_2 / max(0.1, abs(wdd5)), 2),
            be_bp=round(tot_pf / max(1e-12, tot_to) * 1e4, 1),
            trims=trims, dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("cal5_5bp", ascending=False)
    df.to_csv(BASE / "burst_5yr_oos_summary.csv", index=False)
    au = pd.DataFrame(all_checks)
    au.to_csv(BASE / "audit_frozen.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    print("\n=== 5-YEAR TRUE-WARMUP + BLIND 2022 OOS TABLE (BASE 1m/5bp %, SORTED BY 5-YR CALMAR) ===")
    cols = ["rule", "pflat", "cflat", "tr_yr", "avg_g", "gmax", "y22_OOS", "dd22", "y23", "y24", "y25", "y26", "c5_2bp", "c5_5bp", "c5_10bp", "wdd5", "cal5_5bp", "be_bp", "trims", "dead"]
    print(df[cols].to_string(index=False))
    print(f"\nBlind 2022 OOS positive @ 5bp: {int((df.y22_OOS > 0).sum())}/{len(df)} | 5/5 yrs pos: {int(((df.y22_OOS>0)&(df.y23>0)&(df.y24>0)&(df.y25>0)&(df.y26>0)).sum())}/{len(df)} | Dead: {int(df.dead.sum())}")
    print(f"Audited {len(au)} accounts (2023-2026 base), max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}")


if __name__ == "__main__":
    main()
