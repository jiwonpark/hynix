"""Step 2: Blind 2022 OOS + 5-year audit on 18 frozen no-chase / EMA48-extension filters,
plus hybrids with kelly_p20, and exact check of ETH Nov 21 2026 entry (#81).
"""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import nc_scan as ns
br = ns.br; oos = ns.oos; soi = ns.soi; s = ns.s; cs = ns.cs
SPEC_MAP = dict(ns.SPECS)

FROZEN = [
    "tp8_b_05_30",
    "tp8_b_05_25",
    "tp8_min05",
    "tp8_min05_hgt2",
    "tp8_s7_max25",
    "tp8_cd12h",
    "tp8_b_1_8p",
    "tp8_half_gt2",
    "tp8_max30",
    "tp8_max25",
    "tp8_b_05_20",
    "tp8_max20",
    "tp_8p_1m",
    "base_48h",
    "kelly_p20",
    "tp8_b0530_05x",
    "hyb_tp8_kel50",
    "hyb_b0530_kel50",
    "hyb_b0525_kel50",
    "hyb_m05h2_kel50",
]


def build_frozen_nc(first, z, b, pz, pb):
    n = len(z) - 1
    t1, trig, rmag, v24w, e48s, e48p, e168s, room_w = ns.get_nc_inputs(first, z, b, pz, pb)
    p_kel = oos.build_frozen_from_archive(first, z, b, pz, pb, None, None, None, None, None)[1]["kelly_p20"]
    out = {}
    for k in FROZEN:
        if k == "kelly_p20": out[k] = p_kel
        elif k in SPEC_MAP: out[k] = ns.build_nc_schedule(z, t1, trig, rmag, e48s, e48p, e168s, room_w, **SPEC_MAP[k])

    def ublend(pa, pb_, wa, wb, cap=3.0):
        tu = np.unique(np.r_[pa[0], pb_[0]]); tu = tu[tu < n - 2]
        ia = pa[0].searchsorted(tu, "right") - 1; ib = pb_[0].searchsorted(tu, "right") - 1
        ha = np.where((ia >= 0)[:, None], pa[1][np.maximum(ia, 0)], 0.0)
        hb = np.where((ib >= 0)[:, None], pb_[1][np.maximum(ib, 0)], 0.0)
        return np.ascontiguousarray(tu, dtype="i8"), np.ascontiguousarray(soi.cap_gross(wa * ha + wb * hb, cap), dtype="f8")

    tb, hb = out["tp8_b_05_30"]
    out["tp8_b0530_05x"] = (tb, np.ascontiguousarray(soi.cap_gross(0.50 * hb, 2.5)))
    out["hyb_tp8_kel50"] = ublend(out["tp_8p_1m"], p_kel, 0.50, 0.50, 3.0)
    out["hyb_b0530_kel50"] = ublend(out["tp8_b_05_30"], p_kel, 0.50, 0.50, 3.0)
    out["hyb_b0525_kel50"] = ublend(out["tp8_b_05_25"], p_kel, 0.50, 0.50, 3.0)
    out["hyb_m05h2_kel50"] = ublend(out["tp8_min05_hgt2"], p_kel, 0.50, 0.50, 3.0)
    return t1, out, (e48s, e48p)


def main():
    t0 = time.time()
    _, _, _, base_slip = s.cases["base"]
    verifier = FunctionType(soi.engine.verify.__code__, dict(soi.engine.verify.__globals__, schedule=soi.schedule, execute=soi.execute_any))
    all_res = {}; all_checks = []

    def run_win(w, first, z, b, mark, pz, pb, do_audit):
        n = len(z) - 1
        t1, wp, (e48s, e48p) = build_frozen_nc(first, z, b, pz, pb)
        if w == "recent":
            # Check ETH (j=1) around 2026-11-21 14:00 KST (= 05:00 UTC)
            target_m = int((pd.Timestamp("2026-11-21 05:00:00") - pd.Timestamp("1970-01-01")).total_seconds() // 60) - first
            ix = int(np.argmin(np.abs(t1 - target_m)))
            print(f"\n[ETH 2026-11-21 14:00 KST check] px={z[t1[ix],1,3]:.2f}, ext48_sig={e48s[ix,1]:+.2f}σ, ext48_pct={e48p[ix,1]:+.2f}%", flush=True)
            for ck in ["tp_8p_1m", "tp8_b_05_30", "tp8_b_05_25", "tp8_min05_hgt2", "tp8_b_1_8p"]:
                ts_, h_ = wp[ck]
                j_ = int(ts_.searchsorted(t1[ix], "right") - 1)
                wt = h_[j_, 1] if j_ >= 0 else 0.0
                print(f"  {ck:16s}: ETH target wt = {wt*100:+6.1f}%", flush=True)

        t_day = np.arange(0, len(z), 1440, dtype="i8")
        calendar = s.cuts(first, n) if do_audit else None

        def run_one(k):
            ts, h = wp[k]
            out = {}
            for fbp in [2, 5, 10]:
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
            res = list(pool.map(run_one, FROZEN))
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

    f22, z22, b22, m22, pz22, pb22 = oos.load_archive_slice("2022-01-01", 365, 29)
    all_res["2022"], _ = run_win("2022", f22, z22, b22, m22, pz22, pb22, False)
    del z22, b22, m22, pz22, pb22; gc.collect()
    print(f"2022 BLIND OOS done ({time.time()-t0:.1f}s)", flush=True)

    for w, first, z in s.accounts():
        mark = s.prices(w, len(z) - 1); b = s.tape(w, z)
        pz, pb, _ = cs.prefix(w, first, z)
        om, chks = run_win(w, first, z, b, mark, pz, pb, True)
        all_res[w] = om; all_checks.extend(chks)
        del z, mark, b, pz, pb; gc.collect()
        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)

    rows = []
    for k in FROZEN:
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
        c5_5 = cagr5(5)
        wdd5 = min(dd22, ddo, ddm, ddr)
        sts = [st22, sto, stm, str_]
        tot_to = sum(x["turnover"] for x in sts)
        tot_pf = sum(x["pnl"] + x["funding"] for x in sts)
        gmax = max(x["grossMax"] for x in sts)
        forced = sum(int(x["forced"]) for x in sts)
        dead = sum(int(x["dead"] >= 0) for x in sts)
        mss = [all_res[w][k][1] for w in ("2022", "older", "middle", "recent")]
        cf = float(np.mean([x[0] for x in mss]))
        tr_yr = sum(x[1] for x in mss) / (1760.0 / 365.0)
        ag = float(np.mean([x[2] for x in mss]))
        rows.append(dict(
            rule=k, cflat=round(cf, 1), tr_yr=int(round(tr_yr)), avg_g=round(ag, 2), gmax=round(gmax, 2),
            y22_OOS=round(r22, 1), dd22=round(dd22, 1), y23=round(y23, 1), y24=round(y24, 1),
            y25=round(rm, 1), y26=round(rr, 1),
            c5_2bp=round(cagr5(2), 1), c5_5bp=round(c5_5, 1), c5_10bp=round(cagr5(10), 1),
            wdd5=round(wdd5, 1), cal5_5bp=round(c5_5 / max(0.1, abs(wdd5)), 2),
            be_bp=round(tot_pf / max(1e-12, tot_to) * 1e4, 1), forced=forced, dead=dead,
        ))
    df = pd.DataFrame(rows).sort_values("cal5_5bp", ascending=False)
    df.to_csv(BASE / "nc_5yr_oos_summary.csv", index=False)
    au = pd.DataFrame(all_checks)
    au.to_csv(BASE / "audit_frozen.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    print("\n=== 20 FROZEN NO-CHASE / EMA48-EXTENSION FILTERS (5-YR TRUE WARMUP + BLIND 2022 OOS) ===")
    print(df.to_string(index=False))
    print(f"\nBlind 2022 pos: {int((df.y22_OOS>0).sum())}/{len(df)} | 5/5 pos: {int(((df.y22_OOS>0)&(df.y23>0)&(df.y24>0)&(df.y25>0)&(df.y26>0)).sum())}/{len(df)} | Forced: {int(df.forced.sum())} | Dead: {int(df.dead.sum())}")
    print(f"Audited {len(au)} accounts, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}")


if __name__ == "__main__":
    main()
