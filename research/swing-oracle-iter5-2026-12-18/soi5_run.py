"""Iteration 5: Robustness, de-levering, leave-one-coin-out, delay/liquidity & zero-parameter ablation audit."""
import gc
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
for sub in ["swing-oracle-iter4-2026-12-18", "swing-oracle-iter3-2026-12-18", "swing-oracle-iter2-2026-12-18", "swing-oracle-iter1-2026-12-18"]:
    p = str(BASE.parent / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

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


def exec_custom_fee(z, t, h, mark, b, share, fee_bp, lag=1, slip=0.0):
    """Direct trim.so call with custom fee (bp/side) for fee-stress ladder."""
    n = len(z) - 1
    tm = np.ascontiguousarray(t, dtype="i")
    e = np.zeros(n + 1); a = np.zeros(len(s.names))
    addr = lambda v: v.ctypes.data
    rc = s.lib(
        addr(z), n, addr(tm), int(tm.searchsorted(n - lag)), addr(h),
        addr(s.bounds), addr(mark), addr(b), lag, fee_bp * 1e-4, slip, share / 100.0,
        addr(e), addr(a), None,
    )
    assert not rc, f"trim.so rc={rc}"
    r = dict(zip(s.names, a))
    return e, r


def build_window_panels(w, first, z, b, bt, z24h, ema4, ema12):
    n = len(z) - 1
    t4, r4, v4 = cap_strict.sample(w, first, z, b, False)
    h_room4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "room", "risk", "wait"))
    h_agree4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "agree", "risk", "wait"))
    h_end4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "endpoint", "risk", "wait"))

    ix4_1 = bt.searchsorted(first + t4, "right") - 1
    z24_4 = z24h[ix4_1]
    ema_dir4 = np.where(ema4[ix4_1] > ema12[ix4_1], 1, np.where(ema4[ix4_1] < ema12[ix4_1], -1, 0)).astype("i1")
    rm4_s = v4["room"][:, :, 1].astype("i1")
    ag4_s = v4["agree"][:, :, 1].astype("i1")
    nc4_rm = np.where(np.isfinite(z24_4) & ((rm4_s * z24_4) > 1.0), 0, rm4_s)
    ema_nc4_rm = np.where(ema_dir4 == nc4_rm, nc4_rm, 0)

    h_rm4_en = soi2.gate_only(h_room4, ema_nc4_rm)
    h_rm4_c_nc = soi3.wait_schedule_cont(rm4_s, r4, 6, allowed=nc4_rm, clip_mult=1.5)
    h_ag4_c = soi3.wait_schedule_cont(ag4_s, r4, 6, clip_mult=1.5, mask_to_votes=True)

    cap = lambda x, c=4.0: soi.cap_gross(x, c)

    h_orth = cap(h_rm4_c_nc + h_end4, 4.0)
    h_tri_c = cap(0.75 * h_rm4_c_nc + 0.75 * h_ag4_c + 0.75 * h_end4, 4.0)
    h_tri_hi = cap(h_rm4_c_nc + h_agree4 + h_end4, 4.0)

    # Extra +4h delay (shift decision timestamps forward by 240 min, drop any past n - 6)
    keep_d = (t4 + 240) < (n - 6)
    t4_del = (t4[keep_d] + 240).astype("i8")
    h_orth_del = np.ascontiguousarray(h_orth[keep_d])

    # Entries: (ts, h, share_pct)
    wpanels = {
        "room_plus_end_050x": (t4, cap(0.5 * (h_room4 + h_end4), 4.0), 25),
        "room_plus_end_raw": (t4, cap(h_room4 + h_end4, 4.0), 25),
        "room_ag_end_raw": (t4, cap(h_room4 + h_agree4 + h_end4, 4.0), 25),
        "rm4en_plus_end": (t4, cap(h_rm4_en + h_end4, 4.0), 25),
        "orth_033x": (t4, cap(h_orth / 3.0, 4.0), 25),
        "orth_050x": (t4, cap(0.5 * h_orth, 4.0), 25),
        "orth_067x": (t4, cap(2.0 * h_orth / 3.0, 4.0), 25),
        "orth_100x": (t4, h_orth, 25),
        "tri_c_033x": (t4, cap(h_tri_c / 3.0, 4.0), 25),
        "tri_c_050x": (t4, cap(0.5 * h_tri_c, 4.0), 25),
        "tri_c_067x": (t4, cap(2.0 * h_tri_c / 3.0, 4.0), 25),
        "tri_c_100x": (t4, h_tri_c, 25),
        "tri_hi_050x": (t4, cap(0.5 * h_tri_hi, 4.0), 25),
        "tri_hi_067x": (t4, cap(2.0 * h_tri_hi / 3.0, 4.0), 25),
        "tri_hi_100x": (t4, h_tri_hi, 25),
        "orth_delay4h": (t4_del, h_orth_del, 25),
        "orth_share10": (t4, h_orth, 10),
        "orth_share5": (t4, h_orth, 5),
    }
    for j, coin in enumerate(COINS):
        hd = h_orth.copy()
        hd[:, j] = 0.0
        hd = cap(hd * (6.0 / 5.0), 4.0)
        wpanels[f"orth_drop_{coin}"] = (t4, hd, 25)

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
    fee_rows = {}
    verifier = FunctionType(engine.verify.__code__, dict(engine.verify.__globals__, schedule=soi.schedule, execute=soi.execute_any))
    _, _, _, base_slip = s.cases["base"]

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z); calendar = s.cuts(first, n)
        for k in ("month", "block"):
            np.testing.assert_array_equal(calendar[k], intervals(w, n, first)[k])

        t1, t4, ix1, wpanels = build_window_panels(w, first, z, b, bt, z24h, ema4, ema12)
        assert len(wpanels) == 24

        if w == "recent":
            hr = np.diff(np.log(rec_cl), axis=0)
            od = rec_odir[:-1]
            ora_tot = float((od * hr).sum())
            for nm in ["room_plus_end_050x", "rm4en_plus_end", "orth_100x", "tri_c_100x", "tri_hi_100x", "orth_delay4h"]:
                ts_k, h_k, _ = wpanels[nm]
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
            ts, h, sh = wpanels[key]; rr, rp = [], []
            for case in CASES:
                eq, stats, _ = soi.execute_any(z, ts, h, mark, b, sh, case)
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
                    ts, h, sh = wpanels[row["rule"]]
                    cp = [x for x in rp if x[6] == "base"]
                    item = SimpleNamespace(**row, sizing="targets", action="joint", share=sh, id=f"{row['rule']}/base")
                    cuts_df = pd.DataFrame(cp, columns="step window coins rule hours mode case unit i j initial final net".split())
                    chk, cnt = verifier(w, z, mark, b, (ts, {row["rule"]: h}, ts), item, cuts_df)
                    checks.append(chk); legs.extend(cnt)

        # Fee-stress ladder (5, 10, 15, 20, 30 bp/side)
        for fk in ["room_plus_end_050x", "room_plus_end_raw", "orth_050x", "orth_100x", "tri_c_100x", "tri_hi_100x"]:
            ts, h, sh = wpanels[fk]
            for fbp in [5, 10, 15, 20, 30]:
                eq, st = exec_custom_fee(z, ts, h, mark, b, sh, fbp, lag=1, slip=base_slip)
                fee_rows.setdefault((fk, fbp), {})[w] = (float(eq[-1] / 1000.0 - 1.0) * 100.0, float(st["stressDD"]))

        print(f"{w} done ({time.time()-t0:.1f}s)", flush=True)
        del z, mark, b, wpanels; gc.collect()

    gdf = pd.DataFrame(gap_rows).sort_values("net_log_pct_of_oracle", ascending=False)
    gdf.to_csv(BASE / "gap_decomp.csv", index=False)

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
    tables["summary"] = q

    for name, df in tables.items():
        df.to_csv(BASE / f"{name}.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(checks).to_csv(BASE / "audit.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(legs).to_csv(BASE / "legs.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    piv = q.pivot(index="rule", columns="case", values="cagr")[CASES]
    binfo = q[q.case == "base"].set_index("rule")[["cap_all_pct", "cap_rec_pct", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "month_loss", "be_bp", "grossMax"]]
    binfo["joint"] = piv["joint"]
    print("\n=== ALL 24 RULES (SORTED BY CALMAR) ===")
    print(binfo.sort_values("calmar", ascending=False).round(2).to_string())

    # Fee-stress ladder table
    fl = []
    for (fk, fbp), d in sorted(fee_rows.items()):
        o, m, r = d["older"][0], d["middle"][0], d["recent"][0]
        wdd = min(d["older"][1], d["middle"][1], d["recent"][1])
        cagr = ((1 + o / 100) * (1 + m / 100) * (1 + r / 100)) ** (365 / 1395) * 100 - 100
        fl.append(dict(rule=fk, fee_bp=fbp, older=o, middle=m, recent=r, cagr=cagr, worst_dd=wdd, calmar=cagr / max(0.1, abs(wdd))))
    fdf = pd.DataFrame(fl).round(2)
    fdf.to_csv(BASE / "fee_stress.csv", index=False)
    print("\n=== FEE STRESS LADDER (CAGR % / CALMAR) ===")
    print(fdf.pivot(index="rule", columns="fee_bp", values="cagr").to_string())

    au = pd.DataFrame(checks); qb = q[q.case == "base"]
    print(f"\nPassed: {int(q['pass'].sum())}/{len(q)} | Positive all 3 (base): {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)


if __name__ == "__main__":
    main()
