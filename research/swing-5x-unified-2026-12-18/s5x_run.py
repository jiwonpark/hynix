"""5x leverage feasibility audit inside strict trim.so (lev=5): 20 rules x 4 cases x 3 windows, 60 audited base accounts."""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
for sub in ["swing-dd-anatomy-2026-12-18", "swing-oracle-iter5-2026-12-18", "swing-oracle-iter4-2026-12-18", "swing-oracle-iter3-2026-12-18", "swing-oracle-iter2-2026-12-18", "swing-oracle-iter1-2026-12-18"]:
    p = str(BASE.parent / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

import soi_run as soi
import soi3_run as soi3

s = soi.s
baseline = soi.baseline
engine = soi.engine
cap_strict = soi.cap_strict
intervals = soi.intervals
COINS = soi.COINS
CASES = soi.CASES


def build_window_panels(w, first, z, b, bt, vol_ann, z24h):
    n = len(z) - 1
    t4, r4, v4 = cap_strict.sample(w, first, z, b, False)
    h_end4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "endpoint", "risk", "wait"))

    ix4_1 = bt.searchsorted(first + t4, "right") - 1
    z24_4 = z24h[ix4_1]
    va4_coin = np.maximum(0.15, vol_ann[ix4_1])  # (T, 6)
    va4_avg = va4_coin.mean(axis=1)              # (T,)

    rm4_s = v4["room"][:, :, 1].astype("i1")
    ag4_s = v4["agree"][:, :, 1].astype("i1")
    nc4_rm = np.where(np.isfinite(z24_4) & ((rm4_s * z24_4) > 1.0), 0, rm4_s)
    h_rm4_c_nc = soi3.wait_schedule_cont(rm4_s, r4, 6, allowed=nc4_rm, clip_mult=1.5)
    h_ag4_c = soi3.wait_schedule_cont(ag4_s, r4, 6, clip_mult=1.5, mask_to_votes=True)

    cap = lambda x, c=4.5: soi.cap_gross(x, c)
    h_orth = cap(h_rm4_c_nc + h_end4, 4.5)
    h_tri_c = cap(0.75 * h_rm4_c_nc + 0.75 * h_ag4_c + 0.75 * h_end4, 4.5)
    gsoft = np.clip(np.abs(h_orth).sum(axis=1, keepdims=True) / 0.80, 0.0, 1.0)

    def vt_avg(base, tgt, lo=0.25, hi=1.5, c=4.5):
        return cap(base * np.clip(tgt / va4_avg, lo, hi)[:, None], c)

    def vt_coin(base, tgt, lo=0.25, hi=1.5, c=4.5):
        return cap(base * np.clip(tgt / va4_coin, lo, hi), c)

    h_vt65 = vt_avg(h_orth, 0.65, 0.25, 1.5, 4.0)
    h_vt65_gs = cap(h_vt65 * gsoft, 4.5)

    wpanels = {
        "vt65_025x": (t4, cap(0.25 * h_vt65, 4.5)),
        "vt65_050x": (t4, cap(0.50 * h_vt65, 4.5)),
        "vt65_075x": (t4, cap(0.75 * h_vt65, 4.5)),
        "vt65_100x": (t4, h_vt65),
        "vt65_125x_cap45": (t4, cap(1.25 * h_vt65, 4.5)),
        "vt65_150x_cap45": (t4, cap(1.50 * h_vt65, 4.5)),
        "vt65_150x_cap48": (t4, cap(1.50 * h_vt65, 4.8)),
        "vt65_200x_cap45": (t4, cap(2.00 * h_vt65, 4.5)),
        "vt65_200x_cap48": (t4, cap(2.00 * h_vt65, 4.8)),
        "vt80_cap45": (t4, vt_avg(h_orth, 0.80, 0.25, 1.5, 4.5)),
        "vt100_cap45": (t4, vt_avg(h_orth, 1.00, 0.25, 2.0, 4.5)),
        "vt120_cap45": (t4, vt_avg(h_orth, 1.20, 0.25, 2.5, 4.5)),
        "vt65_hi20_cap45": (t4, vt_avg(h_orth, 0.65, 0.25, 2.0, 4.5)),
        "vt_coin_65_cap45": (t4, vt_coin(h_orth, 0.65, 0.25, 1.5, 4.5)),
        "vt_coin_100_cap40": (t4, vt_coin(h_orth, 1.00, 0.25, 2.0, 4.0)),
        "vt_coin_100_cap45": (t4, vt_coin(h_orth, 1.00, 0.25, 2.0, 4.5)),
        "vt65_gsoft_100_cap45": (t4, h_vt65_gs),
        "vt65_gsoft_150_cap45": (t4, cap(1.50 * h_vt65_gs, 4.5)),
        "tri_c_vt65_cap45": (t4, vt_avg(h_tri_c, 0.65, 0.25, 1.5, 4.5)),
        "tri_c_vt100_cap45": (t4, vt_avg(h_tri_c, 1.00, 0.25, 2.0, 4.5)),
    }
    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
    ix1 = bt.searchsorted(first + t1, "right") - 1
    return t1, t4, ix1, wpanels


def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()
    print(f"loaded 6-coin 1h data ({len(bt)} bars, digests OK, {time.time()-t0:.1f}s)", flush=True)

    oracle_lg = {}
    for w in s.fixed:
        first, days = s.windows[w]
        t1 = np.arange((-first) % 60, days * 1440 - 6, 60, dtype="i8")
        ix1 = bt.searchsorted(first + t1, "right") - 1
        cw = CL[ix1]
        oracle_lg[w] = float(np.mean([soi.zigzag_dir_arr(cw[:, j], 0.02)[1] for j in range(6)]))
    tot_oracle_lg = sum(oracle_lg.values())

    rows, parts, checks, legs = [], [], [], []
    pain = {}
    verifier = FunctionType(engine.verify.__code__, dict(engine.verify.__globals__, schedule=soi.schedule, execute=soi.execute_any))

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z); calendar = s.cuts(first, n)
        for k in ("month", "block"):
            np.testing.assert_array_equal(calendar[k], intervals(w, n, first)[k])
        t1, t4, ix1, wpanels = build_window_panels(w, first, z, b, bt, vol_ann, z24h)
        t_day = np.arange(0, n + 1, 1440, dtype="i8")

        def run_one(key):
            ts, h = wpanels[key]; rr, rp = [], []; di = None
            tgr = np.abs(h).sum(axis=1)
            for case in CASES:
                eq, stats, _ = soi.execute_any(z, ts, h, mark, b, 25, case)
                p = []
                info = dict(window=w, rule=key, hold=1.0, mode="targets", case=case, signals=int(np.count_nonzero(h)), **stats)
                rr.append(s.summarize(eq, calendar, info, p)); rp.extend(p)
                if case == "base":
                    eq_d = eq[t_day]; pk = np.maximum.accumulate(np.maximum(eq_d, 1e-6))
                    dd = (eq_d / pk - 1.0) * 100.0
                    mx = 0; cur = 0
                    for v in (dd < 0): cur = cur + 1 if v else 0; mx = max(mx, cur)
                    di = (dd, mx, tgr)
            return key, rr, rp, di

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(run_one, list(wpanels.keys())))

        for key, rr, rp, di in res:
            rows.extend(rr); parts.extend(rp)
            st = pain.setdefault(key, {"dds": [], "mx": 0, "grs": []})
            st["dds"].extend(di[0].tolist()); st["mx"] = max(st["mx"], di[1]); st["grs"].extend(di[2].tolist())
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

    tables = baseline.summarize(rows, parts)
    a = tables["accounts"]; q = tables["summary"]
    for k, src in [("invalid_sum", "invalid"), ("forced_sum", "forced")]:
        q[k] = [int(a.loc[(a.rule == r.rule) & (a.case == r.case), src].sum()) for r in q.itertuples()]
    q["dead_cnt"] = [int((a.loc[(a.rule == r.rule) & (a.case == r.case), "dead"] >= 0).sum()) for r in q.itertuples()]
    prod = np.maximum(1e-6, (1 + q.older / 100) * (1 + q.middle / 100) * (1 + q.recent / 100))
    q["cagr"] = prod ** (365 / 1395) * 100 - 100
    q["calmar"] = np.where(q.worst_dd.abs() > 0.1, q.cagr / q.worst_dd.abs(), 0.0)
    q["tot_log"] = np.log(prod)
    q["cap_all_pct"] = 100.0 * q["tot_log"] / tot_oracle_lg
    q["cap_rec_pct"] = 100.0 * np.log(np.maximum(1e-6, 1 + q.recent / 100)) / oracle_lg["recent"]
    agg = a.groupby(["rule", "case"])[["fills", "turnover", "pnl", "funding", "grossMax", "peakEntry", "peakBound"]].agg({
        "fills": "sum", "turnover": "sum", "pnl": "sum", "funding": "sum",
        "grossMax": "max", "peakEntry": "max", "peakBound": "max",
    }).reset_index()
    agg["be_bp"] = np.where(agg["turnover"] > 0, (agg["pnl"] + agg["funding"]) / agg["turnover"] * 1e4, 0.0)
    q = q.merge(agg[["rule", "case", "fills", "be_bp", "grossMax", "peakEntry", "peakBound"]], on=["rule", "case"], how="left")
    q["ulcer"] = q.rule.map(lambda k: float(np.sqrt((np.array(pain[k]["dds"]) ** 2).mean())))
    q["max_uw_d"] = q.rule.map(lambda k: int(pain[k]["mx"]))
    q["avg_gross"] = q.rule.map(lambda k: float(np.mean(pain[k]["grs"])))
    q["p95_gross"] = q.rule.map(lambda k: float(np.percentile(pain[k]["grs"], 95)))
    q["pct_gt3x"] = q.rule.map(lambda k: float((np.array(pain[k]["grs"]) >= 3.0).mean() * 100.0))
    tables["summary"] = q

    for name, df in tables.items():
        df.to_csv(BASE / f"{name}.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(checks).to_csv(BASE / "audit.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(legs).to_csv(BASE / "legs.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    piv = q.pivot(index="rule", columns="case", values="cagr")[CASES]
    binfo = q[q.case == "base"].set_index("rule")[["cap_rec_pct", "older", "middle", "recent", "cagr", "worst_dd", "calmar", "ulcer", "max_uw_d", "avg_gross", "p95_gross", "grossMax", "peakBound", "invalid_sum", "forced_sum", "dead_cnt", "be_bp"]]
    binfo["joint"] = piv["joint"]
    print("\n=== ALL 20 5X-FEASIBILITY RULES (SORTED BY CALMAR) ===")
    print(binfo.sort_values("calmar", ascending=False).round(2).to_string())

    au = pd.DataFrame(checks); qb = q[q.case == "base"]
    print(f"\nPositive all 3 (base): {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)} | Dead: {int(qb.dead_cnt.sum())} | Invalid: {int(qb.invalid_sum.sum())}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)


if __name__ == "__main__":
    main()
