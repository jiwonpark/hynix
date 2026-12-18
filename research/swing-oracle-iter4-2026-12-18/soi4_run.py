"""Iteration 4: Orthogonal blends (corr ~ 0.09-0.14) and ag4h_cont + rm4h_cont_nc (24 rules x 4 cases x 3 windows)."""
import gc
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
ITER1 = BASE.parent / "swing-oracle-iter1-2026-12-18"
ITER2 = BASE.parent / "swing-oracle-iter2-2026-12-18"
ITER3 = BASE.parent / "swing-oracle-iter3-2026-12-18"
sys.path.insert(0, str(ITER3))
sys.path.insert(0, str(ITER2))
sys.path.insert(0, str(ITER1))
import soi_run as soi
import soi2_run as soi2
import soi3_run as soi3

s = soi.s
baseline = soi.baseline
engine = soi.engine
cap_strict = soi.cap_strict
intervals = soi.intervals
COINS = soi.COINS
CASES = soi.CASES


def build_window_panels(w, first, z, b, bt, z24h):
    n = len(z) - 1
    t4, r4, v4 = cap_strict.sample(w, first, z, b, False)
    h_agree4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "agree", "risk", "wait"))
    h_mkt4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "market", "risk", "wait"))
    h_tog4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "together", "risk", "wait"))
    h_end4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "endpoint", "risk", "wait"))

    ix4_1 = bt.searchsorted(first + t4, "right") - 1
    z24_4 = z24h[ix4_1]
    rm4_s = v4["room"][:, :, 1].astype("i1")
    ag4_s = v4["agree"][:, :, 1].astype("i1")
    nc4_rm = np.where(np.isfinite(z24_4) & ((rm4_s * z24_4) > 1.0), 0, rm4_s)
    nc4_ag = np.where(np.isfinite(z24_4) & ((ag4_s * z24_4) > 1.0), 0, ag4_s)

    h_rm4_c = soi3.wait_schedule_cont(rm4_s, r4, 6, clip_mult=1.5)
    h_rm4_c_nc = soi3.wait_schedule_cont(rm4_s, r4, 6, allowed=nc4_rm, clip_mult=1.5)
    h_rm4_c20_nc = soi3.wait_schedule_cont(rm4_s, r4, 6, allowed=nc4_rm, clip_mult=2.0)
    h_ag4_c = soi3.wait_schedule_cont(ag4_s, r4, 6, clip_mult=1.5, mask_to_votes=True)
    h_ag4_c_nc = soi3.wait_schedule_cont(ag4_s, r4, 6, allowed=nc4_ag, clip_mult=1.5, mask_to_votes=True)

    cap = lambda x, c=4.0: soi.cap_gross(x, c)

    wpanels = {
        "rm4h_cont_nc": (t4, h_rm4_c_nc),
        "ag4h_cont": (t4, h_ag4_c),
        "blend_ag4_rm4c_add": (t4, cap(h_agree4 + 0.5 * h_rm4_c, 3.5)),
        "rm4h_cont_nc_125x": (t4, cap(1.25 * h_rm4_c_nc, 4.0)),
        "rm4h_cont_nc_15x": (t4, cap(1.50 * h_rm4_c_nc, 4.0)),
        "rm4h_cont_nc_2x": (t4, cap(2.00 * h_rm4_c_nc, 4.0)),
        "rm4h_cont_clip20_nc": (t4, h_rm4_c20_nc),
        "orth_rm4c_end_50": (t4, cap(h_rm4_c_nc + 0.5 * h_end4, 4.0)),
        "orth_rm4c_end_100": (t4, cap(h_rm4_c_nc + 1.0 * h_end4, 4.0)),
        "orth_rm4c_tog_50": (t4, cap(h_rm4_c_nc + 0.5 * h_tog4, 4.0)),
        "orth_rm4c_tog_100": (t4, cap(h_rm4_c_nc + 1.0 * h_tog4, 4.0)),
        "orth_rm4c_mkt_50": (t4, cap(h_rm4_c_nc + 0.5 * h_mkt4, 4.0)),
        "orth_rm4c_mkt_100": (t4, cap(h_rm4_c_nc + 1.0 * h_mkt4, 4.0)),
        "ag4c_2x": (t4, cap(2.0 * h_ag4_c, 4.0)),
        "ag4c_nc": (t4, h_ag4_c_nc),
        "blend_ag4c_rm4c_50": (t4, cap(h_ag4_c + 0.5 * h_rm4_c_nc, 4.0)),
        "blend_ag4c_rm4c_75": (t4, cap(h_ag4_c + 0.75 * h_rm4_c_nc, 4.0)),
        "blend_ag4c_rm4c_100": (t4, cap(h_ag4_c + 1.0 * h_rm4_c_nc, 4.0)),
        "tri_rm4c_ag4c_end": (t4, cap(0.75 * h_rm4_c_nc + 0.75 * h_ag4_c + 0.75 * h_end4, 4.0)),
        "tri_rm4c_ag4c_tog": (t4, cap(0.75 * h_rm4_c_nc + 0.75 * h_ag4_c + 0.75 * h_tog4, 4.0)),
        "tri_rm4c_ag4_end": (t4, cap(0.75 * h_rm4_c_nc + 0.75 * h_agree4 + 0.75 * h_end4, 4.0)),
        "tri_rm4c_ag4_tog": (t4, cap(0.75 * h_rm4_c_nc + 0.75 * h_agree4 + 0.75 * h_tog4, 4.0)),
        "tri_rm4c_ag4c_mkt": (t4, cap(0.75 * h_rm4_c_nc + 0.75 * h_ag4_c + 0.5 * h_mkt4, 4.0)),
        "tri_rm4c_ag4_end_hi": (t4, cap(1.0 * h_rm4_c_nc + 1.0 * h_agree4 + 1.0 * h_end4, 4.0)),
    }
    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
    ix1 = bt.searchsorted(first + t1, "right") - 1
    return t1, t4, ix1, wpanels


def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()
    print(f"loaded 6-coin 1h data ({len(bt)} bars, digests OK, {time.time()-t0:.1f}s)", flush=True)

    oracle_lg = {}
    rec_odir = None; rec_cl = None
    for w in s.fixed:
        first, days = s.windows[w]
        t1 = np.arange((-first) % 60, days * 1440 - 6, 60, dtype="i8")
        ix1 = bt.searchsorted(first + t1, "right") - 1
        cw = CL[ix1]
        lgs = []
        od = np.zeros_like(cw, dtype="i1")
        for j in range(6):
            od[:, j], lg5, _ = soi.zigzag_dir_arr(cw[:, j], 0.02)
            lgs.append(lg5)
        oracle_lg[w] = float(np.mean(lgs))
        if w == "recent":
            rec_odir = od; rec_cl = cw
    tot_oracle_lg = sum(oracle_lg.values())

    rows, parts, checks, legs, gap_rows = [], [], [], [], []
    long_fracs = {}
    verifier = FunctionType(engine.verify.__code__, dict(engine.verify.__globals__, schedule=soi.schedule, execute=soi.execute_any))

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z); calendar = s.cuts(first, n)
        for k in ("month", "block"):
            np.testing.assert_array_equal(calendar[k], intervals(w, n, first)[k])

        t1, t4, ix1, wpanels = build_window_panels(w, first, z, b, bt, z24h)
        assert len(wpanels) == 24

        for k, (_, hk) in wpanels.items():
            long_fracs.setdefault(k, []).append(float((hk > 0).sum() / max(1, (hk != 0).sum())))

        if w == "recent":
            hr = np.diff(np.log(rec_cl), axis=0)
            od = rec_odir[:-1]
            ora_tot = float((od * hr).sum())
            for nm in ["rm4h_cont_nc", "ag4h_cont", "orth_rm4c_end_50", "orth_rm4c_end_100", "orth_rm4c_tog_50", "orth_rm4c_mkt_50", "blend_ag4c_rm4c_75", "tri_rm4c_ag4c_end", "tri_rm4c_ag4_end", "tri_rm4c_ag4c_tog", "tri_rm4c_ag4c_mkt"]:
                ts_k, h_k = wpanels[nm]
                sg_mat = np.sign(soi.align_ffill(ts_k, h_k, t1))[:-1]
                right = (sg_mat == od) & (od != 0)
                wrong = (sg_mat == -od) & (od != 0)
                flat = (sg_mat == 0) & (od != 0)
                n_act = max(1, int((od != 0).sum()))
                net_dir = float((sg_mat * hr).sum())
                gap_rows.append(dict(
                    signal=nm,
                    right_hrs_pct=round(100 * right.sum() / n_act, 1),
                    wrong_hrs_pct=round(100 * wrong.sum() / n_act, 1),
                    flat_hrs_pct=round(100 * flat.sum() / n_act, 1),
                    hit_rate_when_active=round(100 * right.sum() / max(1, right.sum() + wrong.sum()), 1),
                    net_log_pct_of_oracle=round(100 * net_dir / ora_tot, 2),
                ))

        def run_one(key):
            ts, h = wpanels[key]; rr, rp = [], []
            for case in CASES:
                eq, stats, _ = soi.execute_any(z, ts, h, mark, b, 25, case)
                p = []
                info = dict(window=w, rule=key, hold=1.0, mode="targets", case=case, signals=int(np.count_nonzero(h)), **stats)
                rr.append(s.summarize(eq, calendar, info, p))
                rp.extend(p)
            return rr, rp

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(run_one, list(wpanels.keys())))

        for rr, rp in res:
            rows.extend(rr); parts.extend(rp)
            for row in rr:
                if row["case"] == "base" and row["dead"] < 0:
                    ts, h = wpanels[row["rule"]]
                    cp = [x for x in rp if x[6] == "base"]
                    item = SimpleNamespace(**row, sizing="targets", action="joint", share=25, id=f"{row['rule']}/base")
                    cuts_df = pd.DataFrame(cp, columns="step window coins rule hours mode case unit i j initial final net".split())
                    chk, cnt = verifier(w, z, mark, b, (ts, {row["rule"]: h}, ts), item, cuts_df)
                    checks.append(chk); legs.extend(cnt)

        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, wpanels; gc.collect()

    gdf = pd.DataFrame(gap_rows).sort_values("net_log_pct_of_oracle", ascending=False)
    gdf.to_csv(BASE / "gap_decomp.csv", index=False)
    print("\n=== PART A: ORACLE GAP DECOMPOSITION (RECENT 360D, 6 COINS, ZIGZAG 2% BARS) ===")
    print(gdf.to_string(index=False))

    tables = baseline.summarize(rows, parts)
    a = tables["accounts"]; q = tables["summary"]
    for k, src in [("rejected", "invalid"), ("depleted", "dead")]:
        q[k] = [int((a.loc[(a.rule == r.rule) & (a.case == r.case), src] >= (1 if k == "rejected" else 0)).sum()) for r in q.itertuples()]
    q["pass"] &= (q.rejected == 0) & (q.depleted == 0)
    q["cagr"] = ((1 + q.older / 100) * (1 + q.middle / 100) * (1 + q.recent / 100)) ** (365 / 1395) * 100 - 100
    q["calmar"] = np.where(q.worst_dd.abs() > 0.1, q.cagr / q.worst_dd.abs(), 0.0)
    q["tot_log"] = np.log(1 + q.older / 100) + np.log(1 + q.middle / 100) + np.log(1 + q.recent / 100)
    q["cap_all_pct"] = 100.0 * q["tot_log"] / tot_oracle_lg
    q["cap_rec_pct"] = 100.0 * np.log(1 + q.recent / 100) / oracle_lg["recent"]
    agg = a.groupby(["rule", "case"])[["fills", "turnover", "commissions", "pnl", "funding", "ending", "grossMax"]].agg({
        "fills": "sum", "turnover": "sum", "commissions": "sum", "pnl": "sum", "funding": "sum", "ending": "sum", "grossMax": "max"
    }).reset_index()
    agg["be_bp"] = np.where(agg["turnover"] > 0, (agg["pnl"] + agg["funding"]) / agg["turnover"] * 1e4, 0.0)
    q = q.merge(agg[["rule", "case", "fills", "be_bp", "grossMax"]], on=["rule", "case"], how="left")
    q["long_pct"] = q["rule"].map(lambda k: round(100.0 * float(np.mean(long_fracs.get(k, [0.5]))), 1))
    tables["summary"] = q

    for name, df in tables.items():
        df.to_csv(BASE / f"{name}.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(checks).to_csv(BASE / "audit.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(legs).to_csv(BASE / "legs.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    piv = q.pivot(index="rule", columns="case", values="cagr")[CASES]
    binfo = q[q.case == "base"].set_index("rule")[["cap_all_pct", "cap_rec_pct", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "month_loss", "long_pct", "be_bp", "grossMax"]]
    binfo["joint"] = piv["joint"]
    print("\n=== PART B: ALL 24 RULES (SORTED BY CALMAR) ===")
    print(binfo.sort_values("calmar", ascending=False).round(2).to_string())

    # Print per-window stressDD for top 8
    ab = a[a.case == "base"].pivot(index="rule", columns="window", values="stressDD")[["older", "middle", "recent"]]
    print("\n=== PER-WINDOW STRESS DD (TOP 10 BY CALMAR) ===")
    print(ab.loc[binfo.sort_values("calmar", ascending=False).head(10).index].round(2).to_string())

    au = pd.DataFrame(checks); qb = q[q.case == "base"]
    print(f"\nPassed: {int(q['pass'].sum())}/{len(q)} | Positive all 3 (base): {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)


if __name__ == "__main__":
    main()
