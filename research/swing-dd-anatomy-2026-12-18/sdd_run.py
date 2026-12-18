"""Targeted DD-minimization audit (20 rules x 4 cases x 3 windows, 60 audited base accounts)."""
import gc, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import FunctionType, SimpleNamespace
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
for sub in ["swing-oracle-iter5-2026-12-18", "swing-oracle-iter4-2026-12-18", "swing-oracle-iter3-2026-12-18", "swing-oracle-iter2-2026-12-18", "swing-oracle-iter1-2026-12-18"]:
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


def build_window_panels(w, first, z, b, bt, vol_ann, z24h):
    n = len(z) - 1
    t4, r4, v4 = cap_strict.sample(w, first, z, b, False)
    h_end4 = np.ascontiguousarray(cap_strict.schedule(v4, r4, "endpoint", "risk", "wait"))

    ix4_1 = bt.searchsorted(first + t4, "right") - 1
    z24_4 = z24h[ix4_1]
    va4 = vol_ann[ix4_1].mean(axis=1)
    vmed4 = pd.Series(va4).rolling(180, min_periods=6).median().to_numpy()  # 180 * 4h = 30d
    vr4 = va4 / np.maximum(0.1, vmed4)

    rm4_s = v4["room"][:, :, 1].astype("i1")
    en4_s = v4["endpoint"][:, :, 1].astype("i1")
    nc4_rm = np.where(np.isfinite(z24_4) & ((rm4_s * z24_4) > 1.0), 0, rm4_s)
    h_rm4_c_nc = soi3.wait_schedule_cont(rm4_s, r4, 6, allowed=nc4_rm, clip_mult=1.5)

    cap = lambda x, c=4.0: soi.cap_gross(x, c)
    h_orth = cap(h_rm4_c_nc + h_end4, 4.0)
    gr = np.abs(h_orth).sum(axis=1, keepdims=True)
    ag_coin = (np.sign(h_rm4_c_nc) == np.sign(h_end4)) & (h_rm4_c_nc != 0) & (h_end4 != 0)
    dis_coin = (np.sign(h_rm4_c_nc) * np.sign(h_end4)) < 0
    ag_frac = (np.sign(rm4_s) == np.sign(en4_s)).mean(axis=1)

    # Smooth conviction ramp
    gsoft = np.clip(gr / 0.80, 0.0, 1.0)
    h_gsoft = cap(h_orth * gsoft)
    h_adamp = np.where(dis_coin, 0.5 * h_orth, h_orth)
    h_hvd = np.where(((vr4 > 1.5) & (ag_frac < 0.5))[:, None], 0.5 * h_orth, h_orth)
    h_hvd0 = np.where(((vr4 > 1.5) & (ag_frac < 0.5))[:, None], 0.0, h_orth)

    # Naive vol targeting
    vt_mult = np.clip(0.65 / np.maximum(0.15, va4), 0.25, 1.5)[:, None]
    h_vt = cap(h_orth * vt_mult)

    # 5-coin (no XRP) un-rescaled
    h_noxrp = h_orth.copy(); h_noxrp[:, 3] = 0.0

    # Combined clean DD-reducer
    h_combo = h_orth * gsoft
    h_combo = np.where(dis_coin, 0.5 * h_combo, h_combo)
    h_combo = np.clip(h_combo, -0.40, 0.40)
    h_combo = np.where(((vr4 > 1.5) & (ag_frac < 0.5))[:, None], 0.5 * h_combo, h_combo)

    wpanels = {
        "orth_033x": (t4, cap(h_orth / 3.0)),
        "orth_050x": (t4, cap(0.5 * h_orth)),
        "orth_100x": (t4, h_orth),
        "orth_gmin_05": (t4, cap(np.where(gr >= 0.50, h_orth, 0.0))),
        "orth_gmin_07": (t4, cap(np.where(gr >= 0.70, h_orth, 0.0))),
        "orth_gmin_09": (t4, cap(np.where(gr >= 0.90, h_orth, 0.0))),
        "orth_gsoft_08": (t4, h_gsoft),
        "orth_wmin_010": (t4, cap(np.where(np.abs(h_orth) >= 0.10, h_orth, 0.0))),
        "orth_wmin_015": (t4, cap(np.where(np.abs(h_orth) >= 0.15, h_orth, 0.0))),
        "orth_agree_coin": (t4, cap(np.where(ag_coin, h_orth, 0.0))),
        "orth_agree_damp50": (t4, cap(h_adamp)),
        "orth_agree_cnt3": (t4, cap(np.where((ag_frac >= 0.5)[:, None], h_orth, 0.5 * h_orth))),
        "orth_agree_cnt4": (t4, cap(np.where((ag_frac >= 4/6)[:, None], h_orth, 0.25 * h_orth))),
        "orth_hivol_dis": (t4, cap(h_hvd)),
        "orth_hivol_dis0": (t4, cap(h_hvd0)),
        "orth_vtarget_naive": (t4, h_vt),
        "orth_ccap_040": (t4, cap(np.clip(h_orth, -0.40, 0.40))),
        "orth_ccap_030": (t4, cap(np.clip(h_orth, -0.30, 0.30))),
        "orth_5coin_noxrp": (t4, cap(h_noxrp)),
        "orth_combo_clean": (t4, cap(h_combo)),
    }
    t1 = np.arange((-first) % 60, n - 6, 60, dtype="i8")
    ix1 = bt.searchsorted(first + t1, "right") - 1
    return t1, t4, ix1, wpanels


def main():
    t0 = time.time()
    bt, CL, dboth_h, vol_ann, vol_24, z24h, ema4, ema12 = soi.load_hourly()
    print(f"loaded 6-coin 1h data ({len(bt)} bars, {time.time()-t0:.1f}s)", flush=True)

    rows, parts, checks, legs = [], [], [], []
    pain = {}  # rule -> dict of daily stats (ulcer, max_dur_d, pct_uw10, sortino)
    verifier = FunctionType(engine.verify.__code__, dict(engine.verify.__globals__, schedule=soi.schedule, execute=soi.execute_any))

    for w, first, z in s.accounts():
        n = len(z) - 1
        mark = s.prices(w, n); b = s.tape(w, z); calendar = s.cuts(first, n)
        for k in ("month", "block"):
            np.testing.assert_array_equal(calendar[k], intervals(w, n, first)[k])
        t1, t4, ix1, wpanels = build_window_panels(w, first, z, b, bt, vol_ann, z24h)
        t_day = np.arange(0, n + 1, 1440, dtype="i8")

        def run_one(key):
            ts, h = wpanels[key]; rr, rp = [], []; d_info = None
            for case in CASES:
                eq, stats, _ = soi.execute_any(z, ts, h, mark, b, 25, case)
                p = []
                info = dict(window=w, rule=key, hold=1.0, mode="targets", case=case, signals=int(np.count_nonzero(h)), **stats)
                rr.append(s.summarize(eq, calendar, info, p))
                rp.extend(p)
                if case == "base":
                    eq_d = eq[t_day]
                    pk = np.maximum.accumulate(eq_d)
                    dd = (eq_d / pk - 1.0) * 100.0
                    # Max consecutive underwater days
                    uw = (dd < 0).astype(int)
                    mx = 0; cur = 0
                    for v in uw:
                        cur = cur + 1 if v else 0
                        if cur > mx: mx = cur
                    dr = (eq_d[1:] / eq_d[:-1] - 1.0)
                    d_info = (dd, dr, mx)
            return key, rr, rp, d_info

        with ThreadPoolExecutor(max_workers=3) as pool:
            res = list(pool.map(run_one, list(wpanels.keys())))

        for key, rr, rp, d_info in res:
            rows.extend(rr); parts.extend(rp)
            dd, dr, mx = d_info
            st = pain.setdefault(key, {"dds": [], "drs": [], "max_dur": 0})
            st["dds"].extend(dd.tolist())
            st["drs"].extend(dr.tolist())
            st["max_dur"] = max(st["max_dur"], mx)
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
    for k, src in [("rejected", "invalid"), ("depleted", "dead")]:
        q[k] = [int((a.loc[(a.rule == r.rule) & (a.case == r.case), src] >= (1 if k == "rejected" else 0)).sum()) for r in q.itertuples()]
    q["cagr"] = ((1 + q.older / 100) * (1 + q.middle / 100) * (1 + q.recent / 100)) ** (365 / 1395) * 100 - 100
    q["calmar"] = np.where(q.worst_dd.abs() > 0.1, q.cagr / q.worst_dd.abs(), 0.0)
    agg = a.groupby(["rule", "case"])[["fills", "turnover", "pnl", "funding", "grossMax"]].agg({
        "fills": "sum", "turnover": "sum", "pnl": "sum", "funding": "sum", "grossMax": "max"
    }).reset_index()
    agg["be_bp"] = np.where(agg["turnover"] > 0, (agg["pnl"] + agg["funding"]) / agg["turnover"] * 1e4, 0.0)
    q = q.merge(agg[["rule", "case", "fills", "be_bp", "grossMax"]], on=["rule", "case"], how="left")

    # Add Ulcer index, max underwater duration, daily win%, avg_gross approx, sortino
    ulc, mdur, uw10, sort = {}, {}, {}, {}
    for k, st in pain.items():
        dda = np.array(st["dds"]); dra = np.array(st["drs"])
        ulc[k] = float(np.sqrt((dda ** 2).mean()))
        mdur[k] = int(st["max_dur"])
        uw10[k] = float((dda <= -10.0).mean() * 100.0)
        dn = dra[dra < 0]
        sort[k] = float((dra.mean() * 365.0) / (np.sqrt((dn ** 2).mean()) * np.sqrt(365.0))) if len(dn) else 0.0
    q["ulcer"] = q.rule.map(ulc)
    q["upi"] = np.where(q.ulcer > 0.1, q.cagr / q.ulcer, 0.0)
    q["max_uw_d"] = q.rule.map(mdur)
    q["pct_uw10"] = q.rule.map(uw10)
    q["sortino"] = q.rule.map(sort)
    tables["summary"] = q

    for name, df in tables.items():
        df.to_csv(BASE / f"{name}.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(checks).to_csv(BASE / "audit.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})
    pd.DataFrame(legs).to_csv(BASE / "legs.csv.gz", index=False, compression={"method": "gzip", "mtime": 0, "compresslevel": 5})

    piv = q.pivot(index="rule", columns="case", values="cagr")[CASES]
    binfo = q[q.case == "base"].set_index("rule")[["older", "middle", "recent", "cagr", "worst_dd", "calmar", "ulcer", "upi", "max_uw_d", "pct_uw10", "sortino", "month_loss", "be_bp", "grossMax"]]
    binfo["joint"] = piv["joint"]
    print("\n=== ALL 20 DD-MINIMIZATION RULES (SORTED BY CALMAR) ===")
    print(binfo.sort_values("calmar", ascending=False).round(2).to_string())

    au = pd.DataFrame(checks); qb = q[q.case == "base"]
    print(f"\nPositive all 3 (base): {len(qb[(qb.older>0)&(qb.middle>0)&(qb.recent>0)])}/{len(qb)}")
    print(f"Audited {len(au)} accounts, {int(au.minutes.sum())} mins, {int(au.fills.sum())} fills, max_err={au.error.max():.2e}, max_inv={int(au.invalid.max())}", flush=True)


if __name__ == "__main__":
    main()
